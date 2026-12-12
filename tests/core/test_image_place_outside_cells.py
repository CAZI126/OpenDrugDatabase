"""An image's place names the field that shows its mark (audit D9 review).

Since odd-markup/1.3.0, what a table holds outside its caption and cells follows
the ``[table: N]`` mark, so an image placed there shows where the table mark
shows. ``images[].place`` said ``tables`` for any image under a table, though no
field of that table shows it (odd-section-tables/1.6.0).
"""

from __future__ import annotations

import pytest

from odd.core import tables
from tests.core.test_marked_lists_and_tables import _layout
from tests.core.test_section_images import _images, _media


def _place(text: str) -> dict:
    images = _images(f"<section><text>{text}</text></section>", _media("i", "I"))
    return images[0]["place"]


def test_an_image_outside_the_cells_of_a_table_is_placed_in_the_text() -> None:
    place = _place(
        "<table><tbody><tr><td>c</td></tr></tbody>"
        '<renderMultiMedia referencedObject="i"/></table>'
    )
    assert place == {"in": "text"}


def test_an_image_in_a_row_but_outside_its_cells_is_placed_in_the_text() -> None:
    place = _place(
        '<table><tbody><tr><renderMultiMedia referencedObject="i"/><td>c</td></tr>'
        "</tbody></table>"
    )
    assert place == {"in": "text"}


def test_an_image_outside_the_cells_of_a_table_nested_in_a_cell_is_placed_in_that_cell() -> None:
    place = _place(
        "<table><tbody><tr><td><table><tbody><tr><td>n</td></tr></tbody>"
        '<renderMultiMedia referencedObject="i"/></table></td></tr></tbody></table>'
    )
    assert place == {"in": "tables", "index": 0}


def test_an_image_in_a_cell_of_a_nested_table_is_placed_in_that_table() -> None:
    place = _place(
        "<table><tbody><tr><td><table><tbody><tr><td>"
        '<renderMultiMedia referencedObject="i"/></td></tr></tbody></table>'
        "</td></tr></tbody></table>"
    )
    assert place == {"in": "tables", "index": 1}


def test_an_image_in_a_table_caption_or_footnote_stays_in_the_table() -> None:
    caption = _place(
        '<table><caption><renderMultiMedia referencedObject="i"/></caption>'
        "<tbody><tr><td>c</td></tr></tbody></table>"
    )
    footnote = _place(
        '<table><tbody><tr><td>c</td></tr></tbody><footnote ID="f1">'
        '<renderMultiMedia referencedObject="i"/></footnote></table>'
    )
    assert caption == footnote == {"in": "tables", "index": 0}


def test_an_image_in_a_list_caption_inside_a_cell_stays_in_the_table() -> None:
    place = _place(
        "<table><tbody><tr><td><list><item><caption>"
        '<renderMultiMedia referencedObject="i"/></caption>x</item></list>'
        "</td></tr></tbody></table>"
    )
    assert place == {"in": "tables", "index": 0}


def test_the_mark_shows_in_the_field_the_place_names() -> None:
    layout_xml = (
        "<table><tbody><tr><td>c</td></tr></tbody>"
        '<renderMultiMedia referencedObject="i"/></table>'
    )
    assert "[image: i]" in _layout(layout_xml)["text_marked"]


def test_the_version_says_the_output_changed() -> None:
    assert tables.TABLES_SCHEMA_VERSION == "odd-section-tables/1.6.0"


def _fields_showing(layout: dict, ident: str) -> list[dict]:
    mark = f"[image: {ident}]"
    found = [{"in": "text"}] * layout["text_marked"].count(mark)
    for table in layout["tables"]:
        here = {"in": "tables", "index": table["table_index"]}
        texts = [table["caption_marked"]]
        texts += [c["text_marked"] for r in table["rows"] for c in r["cells"]]
        texts += [f["text_marked"] for f in table["footnotes"]]
        found += [here] * sum(t.count(mark) for t in texts)
    return found


SHAPES = [
    '<table><tbody><tr><td><renderMultiMedia referencedObject="i"/></td></tr></tbody></table>',
    '<table><caption><renderMultiMedia referencedObject="i"/></caption>'
    "<tbody><tr><td>c</td></tr></tbody></table>",
    "<table><tbody><tr><td>c</td></tr></tbody>"
    '<renderMultiMedia referencedObject="i"/></table>',
    '<table><tbody><tr><renderMultiMedia referencedObject="i"/><td>c</td></tr></tbody></table>',
    "<table><tbody><tr><td><table><tbody><tr><td>n</td></tr></tbody>"
    '<renderMultiMedia referencedObject="i"/></table></td></tr></tbody></table>',
    "<table><tbody><tr><td>c</td></tr></tbody><table><tbody><tr><td>n</td></tr></tbody>"
    '<renderMultiMedia referencedObject="i"/></table></table>',
    "<table><caption><table><tbody><tr><td>n</td></tr></tbody>"
    '<renderMultiMedia referencedObject="i"/></table></caption>'
    "<tbody><tr><td>c</td></tr></tbody></table>",
    '<table><tbody><tr><td>c</td></tr></tbody><footnote ID="f1">'
    '<renderMultiMedia referencedObject="i"/></footnote></table>',
    pytest.param(
        "<table><tbody><tr><td>c</td></tr></tbody><list><item><caption>"
        '<renderMultiMedia referencedObject="i"/></caption>body</item></list></table>',
        marks=pytest.mark.xfail(strict=True, reason="caption outside cells"),
    ),
    '<footnote ID="f1"><table><tbody><tr><td>c</td></tr></tbody>'
    '<renderMultiMedia referencedObject="i"/></table></footnote>',
]


@pytest.mark.parametrize("shape", SHAPES)
def test_the_place_is_the_one_field_that_shows_the_mark(shape: str) -> None:
    assert _fields_showing(_layout(shape), "i") == [_place(shape)]


@pytest.mark.xfail(strict=True, reason="caption outside cells")
def test_a_list_caption_outside_the_cells_is_kept_with_its_list() -> None:
    layout = _layout(
        "<table><tbody><tr><td>c</td></tr></tbody><list><item><caption>Cap</caption>"
        "body</item><item>two</item></list></table>"
    )
    assert layout["text_marked"] == "[table: 0]\n- Cap body\n- two"
