"""Audit D9: two text_marked losses (odd-markup/1.3.0).

1. A list item whose content starts with a paragraph left its mark alone on a
   line ("-" then the text on the next line).
2. Characters inside a <table> but outside its caption and cells were written
   nowhere: the table became "[table: N]" and its record keeps only caption,
   cells and footnotes.
"""

from __future__ import annotations

from xml.etree import ElementTree

import pytest

from odd.core import tables
from odd.core.markup import MARKUP_VERSION, plain_text
from tests.core.test_markup import NS, _marked


def _layout(inner: str) -> dict:
    root = ElementTree.fromstring(f"<section {NS}><text>{inner}</text></section>")
    parents = {child: parent for parent in root.iter() for child in parent}
    return tables.section_layout(root, parents=parents, names=tables.footnote_ids(root))


def test_a_list_item_that_starts_with_a_paragraph_keeps_its_mark_on_the_same_line() -> None:
    xml = (
        "<list><item><paragraph>Take with food.</paragraph></item>"
        "<item>Plain item</item></list>"
    )
    assert _marked(xml) == "- Take with food.\n- Plain item"


def test_an_ordered_item_with_a_paragraph_keeps_its_number_on_the_same_line() -> None:
    xml = (
        '<list listType="ordered"><item><paragraph>First</paragraph>'
        "<paragraph>more</paragraph></item></list>"
    )
    assert _marked(xml) == "1. First\nmore"


def test_a_list_inside_a_table_cell_keeps_its_mark_on_the_same_line() -> None:
    layout = _layout(
        "<table><tbody><tr><td><list><item><paragraph>Take with food.</paragraph>"
        "</item></list></td></tr></tbody></table>"
    )
    assert layout["tables"][0]["rows"][0]["cells"][0]["text_marked"] == "- Take with food."


def test_an_item_that_starts_with_a_nested_list_still_puts_it_on_its_own_line() -> None:
    xml = "<list><item><list><item>Inner</item></list></item></list>"
    assert _marked(xml) == "-\n  - Inner"


def test_text_inside_a_table_but_outside_its_cells_is_kept_after_the_table_mark() -> None:
    layout = _layout(
        "<paragraph>Before.</paragraph><table><caption>Table 1</caption>"
        "<tbody><tr><td>Cell</td></tr></tbody>Note: values are means.</table>"
        "<paragraph>After.</paragraph>"
    )
    assert layout["text_marked"] == "Before.\n[table: 0]\nNote: values are means.\nAfter."
    assert layout["tables"][0]["rows"][0]["cells"][0]["text_marked"] == "Cell"
    assert layout["tables"][0]["caption_marked"] == "Table 1"


def test_text_in_a_row_but_outside_its_cells_is_kept_too() -> None:
    layout = _layout("<table><tbody><tr>Row note<td>Cell</td></tr></tbody></table>")
    assert layout["text_marked"] == "[table: 0]\nRow note"


def test_a_plain_table_still_reads_as_its_mark_alone() -> None:
    layout = _layout(
        "<table>\n  <caption>Table 1</caption>\n  <thead><tr><th>A</th></tr></thead>\n"
        "  <tbody>\n    <tr><td>1</td></tr>\n  </tbody>\n</table>"
    )
    assert layout["text_marked"] == "[table: 0]"


def test_plain_text_is_unchanged() -> None:
    root = ElementTree.fromstring(
        f"<text {NS}><list><item><paragraph>Take with food.</paragraph></item></list>"
        "<table><tbody><tr><td>Cell</td></tr></tbody>Note.</table></text>"
    )
    assert plain_text(root, drop_footnotes=True) == "Take with food. Cell Note."


def test_the_markup_version_records_the_change() -> None:
    assert MARKUP_VERSION == "odd-markup/1.3.0"


@pytest.mark.xfail(strict=True, reason="review of D9: a row inside an unlisted wrapper")
def test_a_cell_inside_an_unlisted_wrapper_is_not_written_twice() -> None:
    layout = _layout(
        "<table><tbody><content><tr><td>Cell</td></tr></content>Loose</tbody></table>"
    )
    assert layout["tables"][0]["rows"][0]["cells"][0]["text_marked"] == "Cell"
    assert layout["text_marked"] == "[table: 0]\nLoose"


def test_a_footnote_outside_the_cells_shows_its_mark_and_keeps_its_body_in_the_table() -> None:
    layout = _layout(
        '<table><tbody><tr><td>Cell</td></tr></tbody><footnote ID="f9">Means.</footnote></table>'
    )
    assert layout["text_marked"] == "[table: 0]\n[footnote: f9]"
    assert [f["text"] for f in layout["tables"][0]["footnotes"]] == ["Means."]
