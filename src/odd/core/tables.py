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

__all__ = ["TABLES_SCHEMA_VERSION", "footnote_ids", "section_tables"]

TABLES_SCHEMA_VERSION = "odd-section-tables/1.0.0"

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

    The source's ``ID`` attribute when it states one; otherwise ``fn-N``, N being
    the 1-based position of that footnote among all footnotes of the document.
    """

    names: dict[ElementTree.Element, str] = {}
    for number, element in enumerate(
        (e for e in root.iter() if _local(e.tag) == "footnote"), start=1
    ):
        stated = (element.attrib.get("ID") or "").strip()
        names[element] = stated or f"fn-{number}"
    return names


def _cell_text(cell: ElementTree.Element) -> str:
    """The cell's characters in source order, without footnote content."""

    pieces: list[str] = []

    def walk(element: ElementTree.Element) -> None:
        if element.text:
            pieces.append(element.text)
        for child in element:
            if _local(child.tag) != "footnote":
                walk(child)
            if child.tail:
                pieces.append(child.tail)

    walk(cell)
    return _collapse("".join(pieces))


def _span(cell: ElementTree.Element, name: str) -> int:
    value = (cell.attrib.get(name) or "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else 1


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


def _one_table(
    table: ElementTree.Element,
    index: int,
    parents: dict[ElementTree.Element, ElementTree.Element],
    names: dict[ElementTree.Element, str],
) -> dict[str, Any]:
    caption = next((c for c in table if _local(c.tag) == "caption"), None)
    rows: list[dict[str, Any]] = []
    where: dict[ElementTree.Element, tuple[int, int]] = {}
    for row_number, row in enumerate(_rows(table)):
        holder = _local(parents[row].tag)
        cells: list[dict[str, Any]] = []
        for col_number, cell in enumerate(c for c in row if _local(c.tag) in ("td", "th")):
            notes = [e for e in cell.iter() if _local(e.tag) == "footnote"]
            for note in notes:
                where[note] = (row_number, col_number)
            cells.append(
                {
                    "text": _cell_text(cell),
                    "colspan": _span(cell, "colspan"),
                    "rowspan": _span(cell, "rowspan"),
                    "footnote_ids": [names[note] for note in notes],
                }
            )
        rows.append({"part": holder if holder in _PARTS else "tbody", "cells": cells})
    footnotes = [
        {
            "id": names[note],
            "text": _collapse("".join(note.itertext())),
            "row": where[note][0] if note in where else None,
            "col": where[note][1] if note in where else None,
        }
        for note in table.iter()
        if _local(note.tag) == "footnote"
    ]
    return {
        "table_index": index,
        "caption": _collapse("".join(caption.itertext())) if caption is not None else "",
        "rows": rows,
        "footnotes": footnotes,
    }


def section_tables(
    section: ElementTree.Element,
    *,
    parents: dict[ElementTree.Element, ElementTree.Element],
    names: dict[ElementTree.Element, str],
) -> list[dict[str, Any]]:
    """Every ``<table>`` under the section's own ``<text>``, in document order.

    Tables of child sections are not included: they belong to those sections.
    """

    text = next((c for c in section if _local(c.tag) == "text"), None)
    if text is None:
        return []
    return [
        _one_table(table, index, parents, names)
        for index, table in enumerate(e for e in text.iter() if _local(e.tag) == "table")
    ]
