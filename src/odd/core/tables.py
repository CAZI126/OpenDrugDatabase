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

__all__ = ["TABLES_SCHEMA_VERSION", "footnote_ids", "section_layout", "section_tables"]

TABLES_SCHEMA_VERSION = "odd-section-tables/1.1.0"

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
    """The cell's characters in source order, without footnote content.

    A space separates block elements (br, paragraph, list, ...), the same rule
    the section ``text`` uses, so "Any dose<br/>N=8755" reads "Any dose N=8755"
    (1.0.0 glued it into "Any doseN=8755").
    """

    return plain_text(cell, drop_footnotes=True)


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
    marked: Any,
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
                    "text_marked": marked(cell),
                    "colspan": _span(cell, "colspan"),
                    "rowspan": _span(cell, "rowspan"),
                    "footnote_ids": [names[note] for note in notes],
                }
            )
        rows.append({"part": holder if holder in _PARTS else "tbody", "cells": cells})
    footnotes = [
        {
            "id": names[note],
            "text": plain_text(note, drop_footnotes=False),
            "text_marked": marked(note),
            "row": where[note][0] if note in where else None,
            "col": where[note][1] if note in where else None,
        }
        for note in table.iter()
        if _local(note.tag) == "footnote"
    ]
    return {
        "table_index": index,
        "caption": plain_text(caption, drop_footnotes=False) if caption is not None else "",
        "caption_marked": marked(caption) if caption is not None else "",
        "rows": rows,
        "footnotes": footnotes,
    }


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


def section_tables(
    section: ElementTree.Element,
    *,
    parents: dict[ElementTree.Element, ElementTree.Element],
    names: dict[ElementTree.Element, str],
) -> list[dict[str, Any]]:
    """Every ``<table>`` under the section's own ``<text>`` (see ``section_layout``)."""

    return section_layout(section, parents=parents, names=names)["tables"]
