"""Render SPL content as `text_marked`: plain text that keeps what flat text loses.

`text` flattens a passage: a superscript footnote mark sticks to the number it
annotates ("200" + "a" -> "200a"), units lose their exponent ("m2"), line
breaks and list structure vanish, and an image leaves no trace. `text_marked`
is a second rendering of the same preserved bytes that keeps those things with
a small, unambiguous markup (odd-markup/1.0.0):

    ^{...}  superscript         _{...}  subscript
    newline line break / paragraph / list item
    "- " or "1. " at the start of a line: list item (indented 2 spaces per level)
    [table: N]  a table of this section (see the section's `tables`); what the
                table holds outside its caption and cells follows on the next
                line (odd-markup/1.3.0)
    [footnote: ID] / [footnote: ID: ...]  a footnote mark / an out-of-table footnote
    [footnote: IDREF] / [footnote]  a footnote reference (odd-markup/1.2.0); the
                                    IDREF is written only when it is a plain name
    [image: X]  an image (X = referencedObject)

Source characters that the markup uses (\\ ^ _ { } [ ]) are escaped with a
backslash, and a source line that would look like a list mark is escaped too.
`text` and the section hash are never affected.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from xml.etree import ElementTree

__all__ = ["MARKUP_VERSION", "plain_text", "render_marked"]

MARKUP_VERSION = "odd-markup/1.3.0"

_BOUNDARY = {
    "br", "caption", "item", "list", "paragraph", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr",
}
_ESCAPE = re.compile(r"([\\^_{}\[\]])")
_WS = re.compile(r"\s+")
_INDENT = "\x00"
_BULLET = "\x01"
_LEAD = re.compile(r"^(- |[0-9]+\. )")
# An XML name without a colon: the only IDREF text_marked writes out (audit D1).
_REF_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]*")


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def plain_text(
    element: ElementTree.Element, *, drop_footnotes: bool, drop_tables: bool = False
) -> str:
    """§2: characters in order, a space around block elements, whitespace collapsed.

    ``drop_tables`` leaves out every inner ``<table>`` (its content belongs to that
    table), keeping it as a block boundary. A ``<footnote>`` is a boundary too,
    whether it is dropped or kept, and so is a ``<footnoteRef>``, so the characters
    on their two sides never join: ``1<footnote>note</footnote>5`` reads "1 5"
    (dropped) or "1 note 5" (kept), not "15" or "1note5" (odd-tracker #46;
    compose_answer has treated both the same way since #45).
    """

    pieces: list[str] = []

    def walk(node: ElementTree.Element) -> None:
        if node.text:
            pieces.append(node.text)
        for child in node:
            name = _local(child.tag)
            if drop_tables and name == "table":
                pieces.append(" ")
            elif drop_footnotes and name == "footnote":
                pieces.append(" ")
            else:
                boundary = name in _BOUNDARY or name in ("footnote", "footnoteRef")
                if boundary:
                    pieces.append(" ")
                walk(child)
                if boundary:
                    pieces.append(" ")
            if child.tail:
                pieces.append(child.tail)

    walk(element)
    return _WS.sub(" ", "".join(pieces)).strip()


def _source(value: str | None) -> str:
    if not value:
        return ""
    return _ESCAPE.sub(r"\\\1", _WS.sub(" ", value))


def render_marked(
    element: ElementTree.Element,
    *,
    footnote_id: Callable[[ElementTree.Element], str],
    table_index: Callable[[ElementTree.Element], int | None],
    in_table: Callable[[ElementTree.Element], bool],
) -> str:
    """Render the content of ``element`` (not the element itself) as text_marked."""

    def content(node: ElementTree.Element, depth: int, skip_caption: bool = False) -> str:
        out = [_source(node.text)]
        for child in node:
            if not (skip_caption and _local(child.tag) == "caption"):
                out.append(one(child, depth))
            out.append(_source(child.tail))
        return "".join(out)

    def inline(node: ElementTree.Element, depth: int) -> str:
        inner = content(node, depth).replace(_INDENT, " ").replace(_BULLET, "")
        return re.sub(r" {2,}", " ", inner).strip(" ")

    def holds_cells(node: ElementTree.Element) -> bool:
        # Rows or cells of this table below ``node``, not counting those of a
        # nested table.
        for child in node:
            name = _local(child.tag)
            if name in ("tr", "td", "th"):
                return True
            if name != "table" and holds_cells(child):
                return True
        return False

    def outside_cells(node: ElementTree.Element, depth: int, top: bool = True) -> str:
        # Only a caption right under the table is the table's caption; one
        # further down (a list item's) is written with its parent.
        out = [_source(node.text)]
        for child in node:
            name = _local(child.tag)
            if name in ("td", "th", "col", "colgroup") or (top and name == "caption"):
                pass
            elif name != "table" and (
                name in ("thead", "tbody", "tfoot", "tr") or holds_cells(child)
            ):
                out.append(outside_cells(child, depth, top=False))
            else:
                out.append(one(child, depth))
            out.append(_source(child.tail))
        return "".join(out)

    def one(node: ElementTree.Element, depth: int) -> str:
        name = _local(node.tag)
        if name in ("sup", "sub"):
            inner = inline(node, depth)
            return f"{'^' if name == 'sup' else '_'}{{{inner}}}" if inner else ""
        if name == "br":
            return "\n"
        if name == "paragraph":
            return "\n" + content(node, depth) + "\n"
        if name == "list":
            ordered = node.attrib.get("listType") == "ordered"
            out = ["\n"]
            number = 0
            for child in node:
                if _local(child.tag) == "item":
                    number += 1
                    mark = f"{number}. " if ordered else "- "
                    caption = next((c for c in child if _local(c.tag) == "caption"), None)
                    head = (inline(caption, depth + 1) + " ") if caption is not None else ""
                    body = content(child, depth + 1, skip_caption=True)
                    # An item keeps the start of its content on the mark's line
                    # (audit D9); one that opens with a nested list keeps that
                    # list on its own lines.
                    opened = body.lstrip(" \n")
                    if not opened.startswith((_INDENT, _BULLET)):
                        body = opened
                    out.append("\n" + _INDENT * (2 * depth) + _BULLET + mark + head + body)
            out.append("\n")
            return "".join(out)
        if name == "table":
            index = table_index(node)
            if index is None:
                return content(node, depth)
            # What the table holds outside its caption and cells is written in
            # no cell or caption, so it follows the mark here (audit D9).
            rest = outside_cells(node, depth)
            tail = rest + "\n" if rest.strip() else ""
            return "\n" + f"[table: {index}]" + "\n" + tail
        if name == "footnote":
            ident = footnote_id(node)
            if in_table(node):
                return f"[footnote: {ident}]"
            return f"[footnote: {ident}: " + content(node, depth) + "]"
        if name == "footnoteRef":
            # A reference is a footnote mark as much as an in-table footnote is;
            # dropping it joined "1" and "5" into "15" (audit D1). Its target is
            # written only when it is a plain XML name: anything else (a colon, a
            # bracket, a line break) could read as other markup, so the mark then
            # stays without it; the cell's footnote_refs keep the value as stated.
            target = node.attrib.get("IDREF") or ""
            return f"[footnote: {target}]" if _REF_NAME.fullmatch(target) else "[footnote]"
        if name == "renderMultiMedia":
            ref = node.attrib.get("referencedObject")
            return f"[image: {ref}]" if ref is not None else "[image]"
        return content(node, depth)

    return _finish(content(element, 0))


def _finish(text: str) -> str:
    text = re.sub(r" {2,}", " ", text)                      # 1. collapse spaces (indent kept)
    text = re.sub(r" *\n *", "\n", text)                    # 2. no spaces around newlines
    text = re.sub(r"\n{2,}", "\n", text)                    # 3. one newline
    text = text.strip(" \n")                                # 4. trim
    lines = []
    for line in text.split("\n"):  # 5. escape source lines that look like list marks
        body = line.lstrip(_INDENT)
        indent = line[: len(line) - len(body)]
        if not body.startswith(_BULLET) and _LEAD.match(body):
            body = "\\" + body
        lines.append(indent + body)
    return "\n".join(lines).replace(_INDENT, " ").replace(_BULLET, "")
