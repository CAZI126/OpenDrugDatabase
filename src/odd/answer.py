"""Answer shape for PBI #40: the whole label, inserted by ODD, never cut by the AI.

The rules are sealed in odd-tracker seals/pbi40/PREREG_40.md:

- ODD inserts every text unit of the label itself (rule A); the AI only adds a summary.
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
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from xml.etree import ElementTree

from odd.errors import ErrorCategory, ODDError

ANSWER_SCHEMA_VERSION = "odd-answer/1.0.0"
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
        yield "unit", "".join(element.itertext())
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


def _render_section(section: ElementTree.Element) -> list[str]:
    lines: list[str] = []
    for kind, value in _units_and_media(section):
        text = value if kind == "media" else normalize(value)
        if text:
            lines.append(text)
    return lines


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
    # The last heading: a summary that repeats the heading cannot move the body's start.
    starts = [i for i, line in enumerate(lines) if line == BODY_HEADING]
    if not starts:
        return None
    start = starts[-1]
    body = lines[start + 1 :]
    return [normalize(line) for line in body if normalize(line)]


def check_answer(raw_xml: bytes, answer_text: str) -> CheckReport:
    """Rule A, checked more strictly than sealed, on the body alone.

    Every unit, every piece of loose text and every image marker of the raw label must be
    a whole line of the body, as many times as it occurs. The summary and the top block do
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
    summary: str = "",
    header: str = "",
    max_chars: int | None = None,
) -> Answer:
    """Build the answer. Raises AnswerIncomplete instead of ever returning a cut or partial one."""

    parts = parse_label(raw_xml)
    top = tuple(dict.fromkeys(u for u in parts.units if _PHRASE_RE.search(u)))
    lines: list[str] = []
    if header:
        lines += [header, ""]
    lines += [
        "## Summary (written by the AI; every claim must be backed by the original text below)",
        summary.strip() or "(no summary)",
        "",
        f"## {TOP_BLOCK_HEADING}",
        *top,
        "",
        BODY_HEADING,
    ]
    for section in order_sections(parts.sections, question_type):
        lines += _render_section(section)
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
    )
