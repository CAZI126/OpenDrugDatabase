"""Return a section's tables as rows and cells, the way the source lays them out.

A section's ``text`` is one flat string. Flattening a table loses which value
belongs to which row, and an in-cell ``<footnote>`` lands in the middle of the
row it annotates (gabapentin TABLE 1: ``15For patients with ... 100 to 300``).
This module reads the same preserved bytes again and reports each ``<table>``
under the section's own ``<text>`` as rows of cells. Footnote content is taken
out of the cell and listed once beside the table, with the id and the
``(row, col)`` of the cell that carries it.

Nothing here changes ``text``. Nothing is inferred: spans are the attributes the
source states, an empty cell stays empty, and a table with no caption has the
caption ``""``.
"""

from __future__ import annotations

import re
from typing import Any
from xml.etree import ElementTree

from odd.core.markup import plain_text, render_marked
from odd.errors import ProvenanceValidationFailure

__all__ = [
    "TABLES_SCHEMA_VERSION",
    "footnote_ids",
    "media_by_id",
    "section_highlights",
    "section_images",
    "section_layout",
    "section_tables",
]

TABLES_SCHEMA_VERSION = "odd-section-tables/1.6.0"

_WS = re.compile(r"\s+")
_PARTS = ("thead", "tbody", "tfoot")


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _collapse(value: str) -> str:
    return _WS.sub(" ", value).strip()


def footnote_ids(root: ElementTree.Element) -> dict[ElementTree.Element, str]:
    """Name every ``<footnote>`` of the document once.

    The source's ``ID`` attribute when it states one; otherwise ``fn:N``, N being
    the 1-based position of that footnote among all footnotes of the document.
    A colon can never appear in an XML ID, so a made-up name cannot equal a
    stated one. Two footnotes can still share a stated ID in a malformed source;
    ``section_layout`` refuses to build a section that carries such a name.
    """

    names: dict[ElementTree.Element, str] = {}
    for number, element in enumerate(
        (e for e in root.iter() if _local(e.tag) == "footnote"), start=1
    ):
        stated = (element.attrib.get("ID") or "").strip()
        names[element] = stated or f"fn:{number}"
    return names


def _cell_text(cell: ElementTree.Element) -> str:
    """The cell's characters in source order, without footnote content.

    A space separates block elements (br, paragraph, list, ...), the same rule
    the section ``text`` uses, so "Any dose<br/>N=8755" reads "Any dose N=8755"
    (1.0.0 glued it into "Any doseN=8755").
    """

    return plain_text(cell, drop_footnotes=True)


def _span(cell: ElementTree.Element, name: str) -> tuple[int, str | None]:
    """The span the source states, and the stated value when it is not a span.

    A missing attribute is 1. A positive whole number (surrounding whitespace
    allowed) is that number. Anything else ("100%", "0", "") is also 1, as
    HTML treats it, and the value exactly as stated is returned so it is kept.
    """

    stated = cell.attrib.get(name)
    if stated is None:
        return 1, None
    value = stated.strip()
    if value and value.isascii() and value.isdigit() and int(value) > 0:
        return int(value), None
    return 1, stated


def _rows(table: ElementTree.Element) -> list[ElementTree.Element]:
    """Every ``<tr>`` of this table in document order, not those of nested tables."""

    found: list[ElementTree.Element] = []

    def walk(element: ElementTree.Element) -> None:
        for child in element:
            name = _local(child.tag)
            if name == "tr":
                found.append(child)
            elif name != "table":
                walk(child)

    walk(table)
    return found


def _owner(
    node: ElementTree.Element, parents: dict[ElementTree.Element, ElementTree.Element]
) -> ElementTree.Element | None:
    """The nearest ``<table>`` above ``node``: the only table that holds it."""

    while node in parents:
        node = parents[node]
        if _local(node.tag) == "table":
            return node
    return None


def _inside_footnote(
    node: ElementTree.Element,
    cell: ElementTree.Element,
    parents: dict[ElementTree.Element, ElementTree.Element],
) -> bool:
    """True when a ``<footnote>`` stands between ``node`` and ``cell``."""

    while node in parents and node is not cell:
        node = parents[node]
        if node is not cell and _local(node.tag) == "footnote":
            return True
    return False


def _where(
    note: ElementTree.Element,
    table: ElementTree.Element,
    parents: dict[ElementTree.Element, ElementTree.Element],
) -> str:
    """``cell``, ``caption`` or ``table``: what part of its own table carries a footnote."""

    node = note
    found = "table"
    while node in parents and parents[node] is not table:
        node = parents[node]
        name = _local(node.tag)
        if name in ("td", "th"):
            return "cell"
        if name == "caption":
            found = "caption"
    return found


def _one_table(
    table: ElementTree.Element,
    index: int,
    parents: dict[ElementTree.Element, ElementTree.Element],
    names: dict[ElementTree.Element, str],
    marked: Any,
) -> dict[str, Any]:
    caption = next((c for c in table if _local(c.tag) == "caption"), None)
    own = [
        e for e in table.iter() if _local(e.tag) == "footnote" and _owner(e, parents) is table
    ]
    rows: list[dict[str, Any]] = []
    where: dict[ElementTree.Element, tuple[int, int]] = {}
    for row_number, row in enumerate(_rows(table)):
        holder = _local(parents[row].tag)
        cells: list[dict[str, Any]] = []
        for col_number, cell in enumerate(c for c in row if _local(c.tag) in ("td", "th")):
            notes = [
                e
                for e in cell.iter()
                if _local(e.tag) == "footnote" and _owner(e, parents) is table
            ]
            refs = [
                e.attrib.get("IDREF") or ""
                for e in cell.iter()
                if _local(e.tag) == "footnoteRef"
                and _owner(e, parents) is table
                and not _inside_footnote(e, cell, parents)
            ]
            for note in notes:
                where[note] = (row_number, col_number)
            colspan, colspan_stated = _span(cell, "colspan")
            rowspan, rowspan_stated = _span(cell, "rowspan")
            entry: dict[str, Any] = {
                "text": plain_text(cell, drop_footnotes=True, drop_tables=True),
                "text_marked": marked(cell),
                "colspan": colspan,
                "rowspan": rowspan,
                "footnote_ids": [names[note] for note in notes],
                # The footnotes this cell points at with <footnoteRef IDREF=...>,
                # in source order and as stated; "" for a reference that names
                # nothing. A reference inside a footnote's own body is that
                # footnote's, not the cell's (D1).
                "footnote_refs": refs,
            }
            stated = {
                key: value
                for key, value in (("colspan", colspan_stated), ("rowspan", rowspan_stated))
                if value is not None
            }
            if stated:
                entry["spans_as_stated"] = stated
            cells.append(entry)
        rows.append({"part": holder if holder in _PARTS else "tbody", "cells": cells})
    footnotes = [
        {
            "id": names[note],
            "text": plain_text(note, drop_footnotes=False),
            "text_marked": marked(note),
            "row": where[note][0] if note in where else None,
            "col": where[note][1] if note in where else None,
            "where": _where(note, table, parents),
        }
        for note in own
    ]
    return {
        "table_index": index,
        "caption": plain_text(caption, drop_footnotes=True) if caption is not None else "",
        "caption_marked": marked(caption) if caption is not None else "",
        "rows": rows,
        "footnotes": footnotes,
    }


def _refuse_shared_names(
    section: ElementTree.Element, names: dict[ElementTree.Element, str]
) -> None:
    """A name that points at two footnotes cannot be returned for either."""

    counts: dict[str, int] = {}
    for name in names.values():
        counts[name] = counts.get(name, 0) + 1
    for part in section:
        if _local(part.tag) not in ("text", "title"):
            continue
        for note in part.iter():
            if _local(note.tag) == "footnote" and counts.get(names[note], 0) > 1:
                raise ProvenanceValidationFailure(
                    f"duplicate footnote name {names[note]!r}: two footnotes of this "
                    "document share it, so neither can be named",
                    details={"footnote_name": names[note]},
                )


def section_layout(
    section: ElementTree.Element,
    *,
    parents: dict[ElementTree.Element, ElementTree.Element],
    names: dict[ElementTree.Element, str],
) -> dict[str, Any]:
    """The section's tables, plus ``text_marked`` and ``heading_marked``.

    Tables are every ``<table>`` under the section's own ``<text>``, in document
    order. Tables of child sections are not included: they belong to those
    sections.
    """

    _refuse_shared_names(section, names)
    text = next((c for c in section if _local(c.tag) == "text"), None)
    title = next((c for c in section if _local(c.tag) == "title"), None)
    tables = [] if text is None else [e for e in text.iter() if _local(e.tag) == "table"]
    position = {table: i for i, table in enumerate(tables)}

    def in_table(node: ElementTree.Element) -> bool:
        while node in parents:
            node = parents[node]
            if _local(node.tag) == "table":
                return True
        return False

    def marked(node: ElementTree.Element) -> str:
        return render_marked(
            node,
            footnote_id=lambda n: names[n],
            table_index=position.get,
            in_table=in_table,
        )

    return {
        "text_marked": marked(text) if text is not None else "",
        "heading_marked": marked(title) if title is not None else "",
        "tables": [_one_table(t, i, parents, names, marked) for i, t in enumerate(tables)],
    }


def section_highlights(
    section: ElementTree.Element,
    *,
    locators: dict[ElementTree.Element, str],
    names: dict[ElementTree.Element, str],
) -> list[dict[str, Any]]:
    """The section's own Highlights excerpts, each with its position, in order.

    An ``<excerpt>`` is a direct child of the section, outside ``<text>``, so it is
    in neither ``text`` nor ``tables`` and never in the section hash. It is
    returned here, next to them, so it is not dropped silently. Excerpts of child
    sections belong to those sections.
    """

    def no_table(_node: ElementTree.Element) -> int | None:
        return None  # a table inside an excerpt is rendered in place, not indexed

    def not_in_table(_node: ElementTree.Element) -> bool:
        return False

    return [
        {
            "xml_locator": locators[excerpt],
            "text": plain_text(excerpt, drop_footnotes=False),
            "text_marked": render_marked(
                excerpt,
                footnote_id=lambda n: names[n],
                table_index=no_table,
                in_table=not_in_table,
            ),
        }
        for excerpt in section
        if _local(excerpt.tag) == "excerpt"
    ]


def media_by_id(root: ElementTree.Element) -> dict[str, list[ElementTree.Element]]:
    """Every ``<observationMedia>`` of the document, by its stated ``ID``.

    A list, so that two figures sharing one ID stay visible as two and neither
    is picked.
    """

    found: dict[str, list[ElementTree.Element]] = {}
    for element in root.iter():
        if _local(element.tag) == "observationMedia" and "ID" in element.attrib:
            found.setdefault(element.attrib["ID"], []).append(element)
    return found


def _image_marks(
    section: ElementTree.Element,
) -> list[tuple[ElementTree.Element, dict[str, Any]]]:
    """Every ``<renderMultiMedia>`` of the section's own content, with where it shows.

    Own content is the section's ``<title>``, Highlights ``<excerpt>`` and
    ``<text>`` children, read in document order. Child sections sit in
    ``<component>``, outside these, so their images belong to them. The place
    names the field whose ``*_marked`` shows the ``[image: ...]`` mark:
    ``heading``, ``highlights`` (with the excerpt's index), ``tables`` (with the
    index of the table whose cell, caption or footnote shows it, numbered as
    ``section_layout`` numbers them) or ``text``.
    """

    found: list[tuple[ElementTree.Element, dict[str, Any]]] = []
    excerpts = 0
    for part in section:
        name = _local(part.tag)
        if name == "title":
            found += [(m, {"in": "heading"}) for m in part.iter() if _is_mark(m)]
        elif name == "excerpt":
            place = {"in": "highlights", "index": excerpts}
            found += [(m, dict(place)) for m in part.iter() if _is_mark(m)]
            excerpts += 1
        elif name == "text":
            found += _text_marks(part)
    return found


def _text_marks(
    text: ElementTree.Element,
) -> list[tuple[ElementTree.Element, dict[str, Any]]]:
    """The marks under ``<text>``, each with the field that shows it.

    A mark in a cell, the caption or a footnote of a table shows in that table
    (nearest one, by index). A mark elsewhere in a table, outside its caption
    and cells, follows the table's own mark (odd-markup/1.3.0), so it shows
    where that table's mark shows: in the text, or in the cell, caption or
    footnote of an outer table that holds it
    (odd-section-tables/1.6.0).
    """

    index = {t: i for i, t in enumerate(e for e in text.iter() if _local(e.tag) == "table")}
    parents = {child: parent for parent in text.iter() for child in parent}

    def shown_in(mark: ElementTree.Element) -> dict[str, Any]:
        node = mark
        while node in parents:
            node = parents[node]
            name = _local(node.tag)
            owner: ElementTree.Element | None = None
            if name == "caption" and _local(parents[node].tag) == "table":
                owner = parents[node]
            elif name in ("td", "th", "footnote"):
                owner = _owner(node, parents)
            if owner is not None:
                return {"in": "tables", "index": index[owner]}
        return {"in": "text"}

    return [(mark, shown_in(mark)) for mark in text.iter() if _is_mark(mark)]


def _is_mark(node: ElementTree.Element) -> bool:
    return _local(node.tag) == "renderMultiMedia"


def _refuse_shared_names_in(
    node: ElementTree.Element, names: dict[ElementTree.Element, str]
) -> None:
    """A footnote name shared by two footnotes cannot be returned (as ``section_layout``)."""

    counts: dict[str, int] = {}
    for name in names.values():
        counts[name] = counts.get(name, 0) + 1
    for note in node.iter():
        if _local(note.tag) == "footnote" and counts.get(names[note], 0) > 1:
            raise ProvenanceValidationFailure(
                f"duplicate footnote name {names[note]!r}: two footnotes of this "
                "document share it, so neither can be named",
                details={"footnote_name": names[note]},
            )


def section_images(
    section: ElementTree.Element,
    *,
    locators: dict[ElementTree.Element, str],
    names: dict[ElementTree.Element, str],
    media: dict[str, list[ElementTree.Element]],
) -> list[dict[str, Any]]:
    """Each image the section's own content shows, with the figure's caption.

    One entry per ``<renderMultiMedia>`` in the section's own heading, Highlights
    excerpts and ``<text>``, in source order. ``place`` names the field whose
    marked form shows its ``[image: ...]`` mark (see ``_image_marks``); within
    one place the entries come in the order the marks appear there. The caption
    is the ``<text>`` of the ``<observationMedia>`` the mark names, wherever in
    the document that sits; it is outside the section's ``<text>``, so ``text``
    and the section hash never contain it. A figure with no ``<text>`` has the
    caption ``""``. The plain ``caption`` keeps a footnote's words in place,
    because a figure has no footnote list beside it as a table has. Nothing is
    guessed: a mark that names no figure is ``not_found`` and a name shared by
    two figures is ``ambiguous``; both carry no caption.
    """

    def no_table(_node: ElementTree.Element) -> int | None:
        return None  # a table inside a caption is rendered in place, not indexed

    def not_in_table(_node: ElementTree.Element) -> bool:
        return False

    images: list[dict[str, Any]] = []
    for mark, place in _image_marks(section):
        ref = mark.attrib.get("referencedObject")
        matches = media.get(ref, []) if ref else []
        if len(matches) == 1:
            status = "found"
        elif matches:
            status = "ambiguous"
        else:
            status = "not_found"
        entry: dict[str, Any] = {
            "referenced_object": ref,
            "place": place,
            "status": status,
            "xml_locator": None,
            "caption": None,
            "caption_marked": None,
            "file": None,
        }
        if len(matches) == 1:
            figure = matches[0]
            caption = next((c for c in figure if _local(c.tag) == "text"), None)
            value = next((c for c in figure if _local(c.tag) == "value"), None)
            reference = (
                None
                if value is None
                else next((c for c in value if _local(c.tag) == "reference"), None)
            )
            entry["xml_locator"] = locators[figure]
            if caption is None:
                entry["caption"] = entry["caption_marked"] = ""
            else:
                _refuse_shared_names_in(caption, names)
                entry["caption"] = plain_text(caption, drop_footnotes=False)
                entry["caption_marked"] = render_marked(
                    caption,
                    footnote_id=lambda n: names[n],
                    table_index=no_table,
                    in_table=not_in_table,
                )
            entry["file"] = None if reference is None else reference.attrib.get("value")
        images.append(entry)
    return images


def section_tables(
    section: ElementTree.Element,
    *,
    parents: dict[ElementTree.Element, ElementTree.Element],
    names: dict[ElementTree.Element, str],
) -> list[dict[str, Any]]:
    """Every ``<table>`` under the section's own ``<text>`` (see ``section_layout``)."""

    tables: list[dict[str, Any]] = section_layout(section, parents=parents, names=names)[
        "tables"
    ]
    return tables
