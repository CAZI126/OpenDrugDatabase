"""A figure's caption reaches the section that shows the figure (audit D2).

A section's text shows a figure only as ``[image: ID]`` in ``text_marked``. The
figure's own words (its ``<observationMedia>``, often in another part of the
document) were not returned with the section, so a reader of the slice saw a
figure with no name. Each returned section now carries ``images``: one entry per
image its own content shows, in order, with the caption read from the source.
``text`` and the section hash are not touched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest

from odd.core import tables
from odd.errors import ProvenanceValidationFailure
from odd.parsers.spl.parser import build_locator_map, parse_document_root
from tests.repro.test_gold_v2_weaknesses import _tools, _whole_document

V30_XML = (
    Path(__file__).resolve().parents[1]
    / "fixtures" / "dailymed" / "history" / "apixaban_eliquis_v30.xml"
)
HL7 = "{urn:hl7-org:v3}"


def _captions(xml: bytes) -> dict[str, str]:
    root = ElementTree.fromstring(xml)
    found: dict[str, str] = {}
    for media in root.iter(f"{HL7}observationMedia"):
        text = media.find(f"{HL7}text")
        words = "".join(text.itertext()) if text is not None else ""
        found[media.attrib["ID"]] = " ".join(words.split())
    return found


def test_every_image_a_section_shows_comes_with_its_caption(tmp_path: Path) -> None:
    xml = V30_XML.read_bytes()
    captions = _captions(xml)
    result = _whole_document(_tools(tmp_path, xml))

    images = [image for section in result["sections"] for image in section["images"]]

    assert len(images) == len(captions) == 62
    assert {image["referenced_object"] for image in images} == set(captions)
    for image in images:
        assert image["status"] == "found"
        assert image["caption"] == captions[image["referenced_object"]]
        assert image["xml_locator"]


def _images(body: str, media: str = "") -> list[dict[str, Any]]:
    xml = (
        '<document xmlns="urn:hl7-org:v3"><component><structuredBody>'
        f"<component>{body}</component>{media}"
        "</structuredBody></component></document>"
    )
    root = parse_document_root(xml.encode())
    section = next(e for e in root.iter() if e.tag == f"{HL7}section")
    # Read through the module, so this file is collected before the code exists.
    images: list[dict[str, Any]] = tables.section_images(
        section,
        locators=build_locator_map(root),
        names=tables.footnote_ids(root),
        media=tables.media_by_id(root),
    )
    return images


def _media(ident: str, caption: str) -> str:
    return (
        f'<component><section><observationMedia ID="{ident}"><text>{caption}</text>'
        '<value mediaType="image/jpeg"><reference value="fig.jpg"/></value>'
        "</observationMedia></section></component>"
    )


def test_an_image_names_what_it_found_and_never_guesses() -> None:
    images = _images(
        "<section><text><paragraph>"
        '<renderMultiMedia referencedObject="one"/>'
        '<renderMultiMedia referencedObject="gone"/>'
        '<renderMultiMedia referencedObject="twice"/>'
        "<renderMultiMedia/>"
        "</paragraph></text></section>",
        _media("one", "Figure 1: dose [mg]") + _media("twice", "A") + _media("twice", "B"),
    )

    assert [(i["referenced_object"], i["status"]) for i in images] == [
        ("one", "found"),
        ("gone", "not_found"),
        ("twice", "ambiguous"),
        (None, "not_found"),
    ]
    assert images[0]["caption"] == "Figure 1: dose [mg]"
    assert images[0]["caption_marked"] == "Figure 1: dose \\[mg\\]"
    assert images[0]["file"] == "fig.jpg"
    for missing in images[1:]:
        assert missing["caption"] is None
        assert missing["xml_locator"] is None


def test_a_section_lists_its_own_images_and_not_its_childrens() -> None:
    images = _images(
        "<section>"
        '<excerpt><text><renderMultiMedia referencedObject="hl"/></text></excerpt>'
        '<text><table><tbody><tr><td><renderMultiMedia referencedObject="cell"/>'
        "</td></tr></tbody></table></text>"
        '<component><section><text><renderMultiMedia referencedObject="child"/>'
        "</text></section></component>"
        "</section>",
        _media("hl", "H") + _media("cell", "C") + _media("child", "K"),
    )

    assert [(i["referenced_object"], i["place"]) for i in images] == [
        ("hl", {"in": "highlights", "index": 0}),
        ("cell", {"in": "tables", "index": 0}),
    ]


def test_each_image_says_which_field_shows_its_mark() -> None:
    images = _images(
        '<section><title>T <renderMultiMedia referencedObject="t"/></title>'
        "<excerpt><text>x</text></excerpt>"
        '<excerpt><text><renderMultiMedia referencedObject="h"/></text></excerpt>'
        '<text><paragraph><renderMultiMedia referencedObject="p1"/></paragraph>'
        "<table><caption>c</caption><tbody><tr><td>a</td></tr></tbody></table>"
        '<table><tbody><tr><td><renderMultiMedia referencedObject="c"/></td></tr></tbody>'
        "</table>"
        '<paragraph><renderMultiMedia referencedObject="p2"/></paragraph></text>'
        "</section>",
        "".join(_media(x, x) for x in ("t", "h", "p1", "c", "p2")),
    )

    assert [(i["referenced_object"], i["place"]) for i in images] == [
        ("t", {"in": "heading"}),
        ("h", {"in": "highlights", "index": 1}),
        ("p1", {"in": "text"}),
        ("c", {"in": "tables", "index": 1}),
        ("p2", {"in": "text"}),
    ]


def test_a_caption_with_a_shared_footnote_name_is_refused() -> None:
    with pytest.raises(ProvenanceValidationFailure):
        _images(
            '<section><text><renderMultiMedia referencedObject="a"/></text></section>',
            _media("a", 'A<footnote ID="f1">x</footnote>')
            + _media("b", 'B<footnote ID="f1">y</footnote>'),
        )


def test_the_file_is_the_one_the_figure_value_names() -> None:
    images = _images(
        '<section><text><renderMultiMedia referencedObject="a"/></text></section>',
        '<component><section><observationMedia ID="a">'
        '<text>A <reference value="not-this.jpg"/></text>'
        '<value mediaType="image/jpeg"><reference value="fig.jpg"/></value>'
        "</observationMedia></section></component>",
    )

    assert images[0]["file"] == "fig.jpg"


def test_a_figure_with_no_caption_has_an_empty_one() -> None:
    images = _images(
        '<section><text><renderMultiMedia referencedObject="a"/></text></section>',
        '<component><section><observationMedia ID="a"/></section></component>',
    )

    assert (images[0]["status"], images[0]["caption"], images[0]["file"]) == ("found", "", None)


def test_the_version_says_the_output_changed() -> None:
    version = tables.TABLES_SCHEMA_VERSION.rsplit("/", 1)[1]
    assert tuple(int(n) for n in version.split(".")) >= (1, 5, 0)
