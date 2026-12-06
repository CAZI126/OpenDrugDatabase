"""Answer shape for PBI #40: the whole label, inserted by ODD, never cut by the AI.

The rules are sealed in odd-tracker seals/pbi40/PREREG_40.md and PREREG_40B.md:

- ODD inserts every text unit of the label itself (rule A). The AI may only choose
  whole sentences of the label to list on top (40-B); it writes no words of its own.
- The question type only reorders chapters; nothing is left out because of it.
- Units that match the phrase list (rule B) are copied into a top block, headed
  "not complete".
- Every image is shown as a named marker.
- ``check_answer`` runs on every composed answer; a missing unit or marker is an error,
  and so is an answer larger than the caller's limit.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from xml.etree import ElementTree

from odd.errors import ErrorCategory, ODDError

ANSWER_SCHEMA_VERSION = "odd-answer/2.0.0"
_HL7 = "{urn:hl7-org:v3}"
UNIT_TAGS = frozenset({"paragraph", "item", "td", "th", "title", "caption"})
MEDIA_TAG = "observationMedia"
TOP_BLOCK_HEADING = (
    "機械で拾った強い注意（これで全部ではない） / Machine-found strong warnings (not complete)"
)

# Rule B, sealed: case-insensitive, word-start match.
PHRASES: tuple[str, ...] = (
    "death",
    "deaths",
    "died",
    "fatal",
    "fatalit",
    "reach of children",
    "accidental ingestion",
    "accidental exposure",
    "accidentally ingest",
    "overdos",
    "do not use",
    "should not be used",
    "must not be used",
    "life-threatening",
    "life threatening",
    "poison",
    "contraindicated",
    "fetal harm",
    "fetal toxicity",
    "anaphyla",
    "respiratory depression",
    "suicid",
    "hospitaliz",
    "avoid",
)
_PHRASE_RE = re.compile(r"\b(?:" + "|".join(re.escape(p) for p in PHRASES) + r")", re.IGNORECASE)

# Chapters moved to the top for each question type (order only; nothing is dropped).
# LOINC section codes, old-format equivalents included.
_BOXED, _INDIC, _DOSE, _CONTRA = "34066-1", "34067-9", "34068-7", "34070-3"
_WARN = ("43685-7", "34071-1", "42232-9")
_SPECIAL = ("43684-0", "34081-0", "34082-8", "42228-7", "77290-5", "34080-2")
_OVERDOSE = ("34088-5", "50741-8")
_PHARM, _INTERACT, _COUNSEL, _ABUSE = "34090-1", "34073-7", "34076-0", "42227-9"
TYPE_ORDER: dict[str, tuple[str, ...]] = {
    "pediatric": (_BOXED, _INDIC, _DOSE, _CONTRA, *_WARN, *_SPECIAL, *_OVERDOSE, _PHARM),
    "geriatric": (_BOXED, _INDIC, _DOSE, _CONTRA, *_WARN, *_SPECIAL, _PHARM),
    "interactions": (_BOXED, _DOSE, _CONTRA, *_WARN, _INTERACT, _PHARM),
    "preg_lact": (_BOXED, _INDIC, _CONTRA, *_WARN, *_SPECIAL, _COUNSEL),
    "hepatic": (_BOXED, _DOSE, _CONTRA, *_WARN, *_SPECIAL, _PHARM),
    "renal": (_BOXED, _DOSE, _CONTRA, *_WARN, *_SPECIAL, _PHARM),
    "abuse": (_BOXED, _ABUSE, *_WARN, *_OVERDOSE, _COUNSEL),
    "contra": (_BOXED, _CONTRA),
    "boxed": (_BOXED,),
}


class AnswerIncomplete(ODDError):
    category = ErrorCategory.VERIFICATION_FAILED


def normalize(text: str) -> str:
    """Rule A normalization: NFKC, whitespace runs to one space, trimmed. Nothing else."""

    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


@dataclass(frozen=True, slots=True)
class LabelParts:
    """What rule A counts in one raw label."""

    units: tuple[str, ...]  # normalized unit texts, document order, empties dropped
    media: tuple[str, ...]  # image markers, document order
    loose: tuple[str, ...]  # normalized text outside any unit (written straight into a section)
    sections: tuple[ElementTree.Element, ...]  # top-level sections of structuredBody


def _structured_body(root: ElementTree.Element) -> ElementTree.Element:
    for element in root.iter():
        if _local(element.tag) == "structuredBody":
            return element
    raise AnswerIncomplete("the label has no structuredBody", details={})


def _media_marker(media: ElementTree.Element) -> str:
    name = ""
    for child in media.iter():
        if _local(child.tag) == "reference":
            name = child.attrib.get("value", "")
            break
    description = "".join(
        piece for child in media if _local(child.tag) == "text" for piece in child.itertext()
    )
    label = name or media.attrib.get("ID", "unnamed")
    if normalize(description):
        # The label's own words describing the image are text: they are kept, not dropped.
        return normalize(f"[image not read: {label} | image description: {description}]")
    return normalize(f"[image not read: {label}]")


_BREAK_TAGS = UNIT_TAGS | {"br", "list", "table", "thead", "tbody", "tfoot", "tr", "footnote"}


def _unit_text(element: ElementTree.Element) -> str:
    """The element's words, with a space at every line break, block and footnote (#45).

    Joining the pieces with nothing between them turned "1<br/>5" into "15" and
    "1.73 m2" + "61 to 90 mL/min" into "...m261 to 90" (224 of 3,872 local labels).
    The evidence slice (core/markup.py plain_text) already separates them this way.
    """

    parts = [element.text or ""]
    for child in element:
        inner = _unit_text(child)
        parts.append(f" {inner} " if _local(child.tag) in _BREAK_TAGS else inner)
        parts.append(child.tail or "")
    return "".join(parts)


def _units_and_media(
    element: ElementTree.Element,
) -> Iterator[tuple[str, str]]:
    """Yield ("unit", text) / ("media", marker) / ("loose", text) in document order.

    A unit nested in another unit is part of the outer unit. Text outside any unit
    (rare: text written straight into a section) is yielded as "loose" so that
    nothing in the label is silently left out of the answer.
    """

    name = _local(element.tag)
    if name in UNIT_TAGS:
        yield "unit", _unit_text(element)
        return
    if name == MEDIA_TAG:
        yield "media", _media_marker(element)
        return
    if element.text and element.text.strip():
        yield "loose", element.text
    for child in element:
        yield from _units_and_media(child)
        if child.tail and child.tail.strip():
            yield "loose", child.tail


def parse_label(raw_xml: bytes) -> LabelParts:
    root = ElementTree.fromstring(raw_xml)
    body = _structured_body(root)
    sections = tuple(
        section
        for component in body
        if _local(component.tag) == "component"
        for section in component
        if _local(section.tag) == "section"
    )
    units: list[str] = []
    media: list[str] = []
    loose: list[str] = []
    for kind, value in _units_and_media(body):
        if kind == "media":
            media.append(value)
            continue
        text = normalize(value)
        if text:
            (units if kind == "unit" else loose).append(text)
    return LabelParts(units=tuple(units), media=tuple(media), loose=tuple(loose), sections=sections)


def _section_code(section: ElementTree.Element) -> str:
    for child in section:
        if _local(child.tag) == "code":
            return child.attrib.get("code", "")
    return ""


def order_sections(
    sections: Iterable[ElementTree.Element], question_type: str | None
) -> list[ElementTree.Element]:
    """Chapters for the question type first, in TYPE_ORDER order; the rest keep label order."""

    remaining = list(sections)
    wanted = TYPE_ORDER.get(question_type or "", ())
    first: list[ElementTree.Element] = []
    for code in wanted:
        for section in list(remaining):
            if _section_code(section) == code:
                first.append(section)
                remaining.remove(section)
    return first + remaining


TABLE_ROWS_HEADING = (
    "[table rows rebuilt by ODD from the cells above: ODD added only the | separators "
    "and the [ ] around a footnote where it sits or is pointed to; "
    "a cell spanning rows is repeated, a cell spanning columns leaves the next columns empty]"
)
TABLE_NOT_REBUILT = "[table rows not rebuilt by ODD: {reason}; read the cells above]"
MAX_SPAN = 50
_ROW_GROUPS = ("thead", "tbody", "tfoot")


class _Skip(Exception):
    """This table cannot be rebuilt safely; the cell lines above stay the only view."""


def _span(cell: ElementTree.Element, name: str) -> int:
    raw = cell.attrib.get(name)
    if raw is None:
        return 1
    try:
        value = int(raw.strip())
    except ValueError:
        raise _Skip(f"{name}={raw!r} is not a number") from None
    if value < 1 or value > MAX_SPAN:
        raise _Skip(f"{name}={value} is outside 1 to {MAX_SPAN}")
    return value


def _row_groups(table: ElementTree.Element) -> list[list[ElementTree.Element]]:
    """Rows of this table by group (thead / tbody / tfoot; bare rows form one group)."""

    groups: list[list[ElementTree.Element]] = []
    bare: list[ElementTree.Element] = []
    for child in table:
        name = _local(child.tag)
        if name == "tr":
            bare.append(child)
            continue
        if bare:
            groups.append(bare)
            bare = []
        if name in _ROW_GROUPS:
            rows = [r for r in child if _local(r.tag) == "tr"]
            if len(rows) != sum(1 for _ in child.iter() if _local(_.tag) == "tr"):
                raise _Skip("a row is not directly inside its row group")
            groups.append(rows)
        elif any(_local(e.tag) == "tr" for e in child.iter()):
            raise _Skip(f"rows inside <{name}>")
    if bare:
        groups.append(bare)
    return groups


_BLOCKS = ("paragraph", "item")


def _flat(element: ElementTree.Element, gap: str) -> str:
    """The element's words, with ``gap`` at each line break and around each paragraph or
    item; a footnote or a reference to one counts as a space, as it is shown."""

    parts = [element.text or ""]
    for child in element:
        name = _local(child.tag)
        if name == "br":
            parts.append(gap)
        elif name in _BLOCKS:
            parts += [gap, _flat(child, gap), gap]
        elif name in ("footnote", "footnoteRef"):
            parts.append(" ")  # shown as " [ ... ] ": it always separates (D3-03)
        else:
            parts.append(_flat(child, gap))
        parts.append(child.tail or "")
    return "".join(parts)


def _one_block(element: ElementTree.Element, what: str) -> None:
    """Skip when words meet across a line break or a paragraph with no space (D2-01).

    The cell lines above join such words today ("1<br/>5" becomes "15", #45); the
    rebuilt view must not show that joined text as a clean row. Blocks that already
    have space between them (most labels) read the same either way and are kept.
    """

    if normalize(_flat(element, "")) != normalize(_flat(element, " ")):
        raise _Skip(f"words meet across a line break or paragraph inside a {what}")


def _cell_text(cell: ElementTree.Element, notes: dict[str, str]) -> str:
    """A cell's words with each footnote kept in [ ] where it sits (#44, Codex D-04).

    Taking a footnote out could join the words around it into a new number, so it
    stays, marked. A reference to a footnote of the same table is written out the same
    way (its own words, in [ ]); a reference to anything else cannot be shown: skip.
    """

    def walk(element: ElementTree.Element) -> str:
        parts = [element.text or ""]
        for child in element:
            name = _local(child.tag)
            if name == "footnote":
                parts.append(f" [{normalize(_unit_text(child))}] ")
            elif name == "footnoteRef":
                target = notes.get(child.attrib.get("IDREF", ""))
                if target is None:
                    raise _Skip("a cell points to a footnote outside the table")
                parts.append(f" [{target}] ")
            else:
                parts.append(walk(child))
            parts.append(child.tail or "")
        return "".join(parts)

    _one_block(cell, "cell")
    text = normalize(walk(cell))
    if "|" in text:
        raise _Skip("a cell contains the | separator")
    return text


def _grid(table: ElementTree.Element) -> list[list[str]]:
    if any(_local(e.tag) == "table" for e in table.iter() if e is not table):
        raise _Skip("a table inside the table")
    notes: dict[str, str] = {}
    for note in (e for e in table.iter() if _local(e.tag) == "footnote"):
        if any(_local(e.tag) in ("footnote", "footnoteRef") for e in note.iter() if e is not note):
            raise _Skip("a footnote holds another footnote or a reference")  # D2-02
        _one_block(note, "footnote")
        key = note.attrib.get("ID")
        if key is None:
            continue
        if key in notes:
            raise _Skip("two footnotes share one ID")  # D2-02
        notes[key] = normalize(_unit_text(note))
    lines: list[list[str]] = []
    for group in _row_groups(table):
        taken: dict[tuple[int, int], str] = {}
        for r, row in enumerate(group):
            column = 0
            for cell in (c for c in row if _local(c.tag) in ("td", "th")):
                while (r, column) in taken:
                    column += 1
                text = _cell_text(cell, notes)
                colspan, rowspan = _span(cell, "colspan"), _span(cell, "rowspan")
                if r + rowspan > len(group):
                    raise _Skip("a cell spans past the end of its row group")
                for i in range(rowspan):
                    for j in range(colspan):
                        if (r + i, column + j) in taken:
                            raise _Skip("two cells claim the same place")
                        taken[(r + i, column + j)] = text if j == 0 else ""
                column += colspan
        width = 1 + max((c for _, c in taken), default=-1)
        for r in range(len(group)):
            lines.append([taken.get((r, c), "") for c in range(width)])
    return lines


def _table_row_lines(
    table: ElementTree.Element, label_lines: frozenset[str] = frozenset()
) -> list[str]:
    """#44: one line per table row, so a dose stays with its row and its column.

    The cells themselves are still written one per line above this block (sealed rule A);
    these lines are an extra view and never equal a cell line (they always hold " | ").
    Any table that cannot be laid out for certain is not rebuilt (Codex review D-01..D-06).
    """

    try:
        grid = _grid(table)
    except _Skip as reason:
        note = TABLE_NOT_REBUILT.format(reason=reason)
        return [] if normalize(note) in label_lines else [note]
    width = max((len(r) for r in grid), default=0)
    if width < 2:
        return []  # one column: nothing to keep together, and the line would equal a cell
    rows = [" | ".join(r + [""] * (width - len(r))) for r in grid if any(r)]
    if not rows:
        return []
    return _not_a_label_line([TABLE_ROWS_HEADING, *rows], label_lines)


def _not_a_label_line(lines: list[str], label_lines: frozenset[str]) -> list[str]:
    """D2-03 / D3-01: no added line may equal, once normalized as check_answer does, a
    line the label needs; it could stand in for that line in the count."""

    if not any(normalize(line) in label_lines for line in lines):
        return lines
    note = TABLE_NOT_REBUILT.format(reason="a rebuilt row equals a line of the label")
    return [] if normalize(note) in label_lines else [note]


def _render_lines(
    element: ElementTree.Element, label_lines: frozenset[str] = frozenset()
) -> Iterator[str]:
    """Like _units_and_media, but a table is followed by its rows rebuilt (#44)."""

    if _local(element.tag) == "table":
        for kind, value in _units_and_media(element):
            text = value if kind == "media" else normalize(value)
            if text:
                yield text
        yield from _table_row_lines(element, label_lines)
        return
    name = _local(element.tag)
    if name in UNIT_TAGS:
        text = normalize(_unit_text(element))
        if text:
            yield text
        return
    if name == MEDIA_TAG:
        yield _media_marker(element)
        return
    if element.text and element.text.strip() and normalize(element.text):
        yield normalize(element.text)
    for child in element:
        yield from _render_lines(child, label_lines)
        if child.tail and child.tail.strip() and normalize(child.tail):
            yield normalize(child.tail)


def _render_section(
    section: ElementTree.Element, label_lines: frozenset[str] = frozenset()
) -> list[str]:
    return list(_render_lines(section, label_lines))


# --- #40-B: quotes-only summary (PREREG_40B) ---------------------------------
MAX_QUOTES = 12
MAX_QUOTE_CHARS = 3000
QUOTES_HEADING = (
    "## Quotes chosen by the AI (whole sentences copied from the label; "
    "the AI wrote no words of its own; section names are added by ODD)"
)
_SENTENCE_END = ".!?"


def _section_title(section: ElementTree.Element) -> str:
    for child in section:
        if _local(child.tag) == "title":
            return normalize(_unit_text(child))
    return ""


def _units_with_titles(
    element: ElementTree.Element, title: str
) -> Iterator[tuple[str, str]]:
    """Yield (section title, normalized unit text) for every unit, nearest section title."""

    for child in element:
        if _local(child.tag) == "section":
            code = _section_code(child)
            inner = _section_title(child) or title or f"untitled section (code {code or 'none'})"
            yield from _units_with_titles(child, inner)
            continue
        name = _local(child.tag)
        if name in UNIT_TAGS:
            text = normalize(_unit_text(child))
            if text:
                yield title, text
        elif name != MEDIA_TAG:
            yield from _units_with_titles(child, title)


# Words that end with a period but do not end a sentence. A period after one of these, or
# after a single letter (an initial, "U.S."), is never a sentence boundary. This list is
# the recorded choice for PREREG_40B's "whole sentence" (review of PR #19, M1); it can only
# make a quote fail, never pass.
_ABBREVIATIONS = frozenset(
    "e.g i.e etc vs approx pts pt dr no fig mg mcg kg ml dl hr hrs min max cf al inc "
    "ca st mr mrs ms jr sr ref vol tab tabs cap caps sol susp inj oz lb".split()
)
_CLOSERS = "\"'\u201d\u2019"


def _boundary(unit: str, space: int) -> bool:
    """True if the space at ``unit[space]`` separates two sentences.

    The text before it must end in . ! or ? (closing quote marks allowed, a closing
    parenthesis is not), the word before the period must not be an abbreviation, and
    the next sentence must start with a capital letter or an opening quote.
    """

    if not (0 < space < len(unit) - 1) or unit[space] != " ":
        return False
    left = unit[:space].rstrip(_CLOSERS)
    if not left or left[-1] not in _SENTENCE_END:
        return False
    if left[-1] == ".":
        word = left[:-1].rsplit(" ", 1)[-1].lstrip("(\"'\u201c\u2018").lower()
        if word in _ABBREVIATIONS or (len(word) == 1 and word.isalpha()) or (
            len(word) >= 3 and word[-2] == "." and word.replace(".", "").isalpha()
        ):
            return False
    # Not a digit: "2 tsp. 4 times a day" would otherwise cut a dose in two (re-review M1').
    nxt = unit[space + 1]
    return nxt.isupper() or nxt in "\"'\u201c\u2018"


def _whole_sentences_at(unit: str, start: int, quote: str) -> bool:
    end = start + len(quote)
    start_ok = start == 0 or _boundary(unit, start - 1)
    end_ok = end == len(unit) or _boundary(unit, end)
    return start_ok and end_ok


def check_quotes(raw_xml: bytes, quotes: Sequence[str]) -> list[dict[str, object]]:
    """Return one placed item per quote, or raise AnswerIncomplete naming every bad quote."""

    if len(quotes) > MAX_QUOTES:
        raise AnswerIncomplete(
            "too many quotes", details={"quotes": len(quotes), "max_quotes": MAX_QUOTES}
        )
    normalized = [normalize(q) for q in quotes]
    total = sum(len(q) for q in normalized)
    if total > MAX_QUOTE_CHARS:
        raise AnswerIncomplete(
            "the quotes are too long", details={"characters": total, "max": MAX_QUOTE_CHARS}
        )
    body = _structured_body(ElementTree.fromstring(raw_xml))
    placed_units = list(_units_with_titles(body, ""))
    items: list[dict[str, object]] = []
    bad: list[dict[str, object]] = []
    for index, quote in enumerate(normalized):
        # Every section where the quote stands as whole sentences is named, so a sentence
        # that occurs in two chapters is never shown under only one of them (review S2).
        titles: list[str] = []
        if quote:
            for title, unit in placed_units:
                at = unit.find(quote)
                while at != -1:
                    if _whole_sentences_at(unit, at, quote):
                        name = title or "untitled section"
                        if name not in titles:
                            titles.append(name)
                        break
                    at = unit.find(quote, at + 1)
        if not titles:
            bad.append({"index": index, "quote": quote[:200]})
        else:
            items.append({"quote": quote, "section": "; ".join(titles)})
    if bad:
        raise AnswerIncomplete(
            "a quote is not one or more whole sentences inside one unit of the label",
            details={"bad_quotes": bad},
        )
    return items


BODY_HEADING = "## Original label text, inserted by ODD (every section; only the order changes)"
END_PREFIX = "## END OF LABEL"


@dataclass(frozen=True, slots=True)
class CheckReport:
    ok: bool
    units_expected: int
    units_missing: tuple[str, ...]
    media_missing: tuple[str, ...]
    loose_missing: tuple[str, ...]
    end_marker_ok: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "units_expected": self.units_expected,
            "units_missing": list(self.units_missing),
            "media_missing": list(self.media_missing),
            "loose_missing": list(self.loose_missing),
            "end_marker_ok": self.end_marker_ok,
        }


def end_marker(raw_xml: bytes) -> str:
    parts = parse_label(raw_xml)
    return (
        f"{END_PREFIX} | raw SHA-256 {hashlib.sha256(raw_xml).hexdigest()} | "
        f"{len(parts.units)} units, {len(parts.media)} images | "
        "if this line is missing, the answer was cut"
    )


def _body_lines(answer_text: str) -> list[str] | None:
    lines = answer_text.split("\n")
    # The last heading: a quote that repeats the heading cannot move the body's start.
    starts = [i for i, line in enumerate(lines) if line == BODY_HEADING]
    if not starts:
        return None
    start = starts[-1]
    body = lines[start + 1 :]
    return [normalize(line) for line in body if normalize(line)]


def check_answer(raw_xml: bytes, answer_text: str) -> CheckReport:
    """Rule A, checked more strictly than sealed, on the body alone.

    Every unit, every piece of loose text and every image marker of the raw label must be
    a whole line of the body, as many times as it occurs. The quotes and the top block do
    not count, and a unit is never satisfied by being part of a longer line. When this
    passes, sealed rule A (each unit a substring of the answer, as often as it occurs) holds.
    The body must also end with the END OF LABEL line, so a cut answer is visible.
    """

    parts = parse_label(raw_xml)
    body = _body_lines(answer_text)
    have = Counter(body or [])

    # One combined count: a body line can stand for only one thing the label needs.
    need = Counter(parts.units) + Counter(parts.loose) + Counter(parts.media)
    short = {t for t, n in need.items() if have[t] < n}
    units_missing = tuple(t for t in dict.fromkeys(parts.units) if t in short)
    loose_missing = tuple(t for t in dict.fromkeys(parts.loose) if t in short)
    media_missing = tuple(t for t in dict.fromkeys(parts.media) if t in short)
    end_ok = body is not None and bool(body) and body[-1] == normalize(end_marker(raw_xml))
    return CheckReport(
        ok=body is not None
        and not units_missing
        and not media_missing
        and not loose_missing
        and end_ok,
        units_expected=len(parts.units),
        units_missing=units_missing,
        media_missing=media_missing,
        loose_missing=loose_missing,
        end_marker_ok=end_ok,
    )


@dataclass(frozen=True, slots=True)
class Answer:
    text: str
    top_block: tuple[str, ...]
    check: CheckReport
    raw_sha256: str
    question_type: str | None
    meta: dict[str, object] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": ANSWER_SCHEMA_VERSION,
            "question_type": self.question_type,
            "raw_sha256": self.raw_sha256,
            "top_block_units": len(self.top_block),
            "check": self.check.as_dict(),
            "characters": len(self.text),
            "answer": self.text,
            **self.meta,
        }


def compose_answer(
    raw_xml: bytes,
    *,
    question_type: str | None = None,
    quotes: Sequence[str] = (),
    header: str = "",
    max_chars: int | None = None,
) -> Answer:
    """Build the answer. Raises AnswerIncomplete instead of ever returning a cut or partial one."""

    parts = parse_label(raw_xml)
    items = check_quotes(raw_xml, quotes)
    top = tuple(dict.fromkeys(u for u in parts.units if _PHRASE_RE.search(u)))
    lines: list[str] = []
    if header:
        lines += [header, ""]
    lines += [
        QUOTES_HEADING,
        *([f'- "{i['quote']}" (section: {i['section']})' for i in items] or ["(no quotes chosen)"]),
        "",
        f"## {TOP_BLOCK_HEADING}",
        *top,
        "",
        BODY_HEADING,
    ]
    label_lines = frozenset((*parts.units, *parts.loose, *(normalize(m) for m in parts.media)))
    for section in order_sections(parts.sections, question_type):
        lines += _render_section(section, label_lines)
        lines.append("")
    lines.append(end_marker(raw_xml))
    text = "\n".join(lines)
    if max_chars is not None and len(text) > max_chars:
        raise AnswerIncomplete(
            "the whole label does not fit; the answer is not cut, it fails",
            details={"characters": len(text), "max_chars": max_chars},
        )
    report = check_answer(raw_xml, text)
    if not report.ok:
        raise AnswerIncomplete(
            "the composed answer is missing original text",
            details=report.as_dict(),
        )
    return Answer(
        text=text,
        top_block=top,
        check=report,
        raw_sha256=hashlib.sha256(raw_xml).hexdigest(),
        question_type=question_type,
        meta={"quotes": len(items)},
    )
