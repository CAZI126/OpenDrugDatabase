"""Offline tests for odd_find_in_document (#6 fix 1): where a word occurs, no text, no ranking."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from odd.mcp.server import TOOL_DEFINITIONS, dispatch
from odd.mcp.tools import OddTools, ToolError
from tests.core.test_core_pipeline import ELIQUIS_SET_ID
from tests.mcp.test_tools import tools

HL7 = "{urn:hl7-org:v3}"


def independent_count(title: str, text: str, term: str) -> int:
    """A second way to count: regex, title and text counted apart, never joined."""

    def count(hay: str) -> int:
        flat = re.sub(r"\s+", " ", hay)
        pattern = r"\s+".join(re.escape(part) for part in term.split())
        return sum(1 for _ in re.finditer(pattern, flat, flags=re.IGNORECASE))

    return count(title) + count(text)


def raw_title(surface: OddTools, locator: str) -> str:
    """The heading as the preserved XML states it (empty when there is none)."""

    stored = surface._resolve(ELIQUIS_SET_ID, None)
    root = ET.parse(stored.raw.label_path).getroot()
    steps = [step for step in locator.split("/") if step][1:]
    path = "/".join(
        f"{HL7}{name}[{pos}" if "[" in step else f"{HL7}{step}"
        for step in steps
        for name, _, pos in [step.partition("[")]
    )
    element = root.find(path)
    assert element is not None, locator
    heading = element.find(f"{HL7}title")
    return "".join(heading.itertext()) if heading is not None else ""


def sections_with_text(surface: OddTools) -> list[dict[str, str]]:
    index = surface.get_section_index(ELIQUIS_SET_ID)["sections"]
    locators = [entry["evidence_locator"] for entry in index]
    piece = surface.get_evidence_slice(ELIQUIS_SET_ID, [], None, None, locators)
    return [
        {
            "locator": section["evidence"]["xml_locator"],
            "title": raw_title(surface, section["evidence"]["xml_locator"]),
            "text": section["text"],
        }
        for section in piece["sections"]
    ]


@pytest.mark.parametrize("term", ["bleeding", "Renal", "mg", "dose", "unknown"])
def test_hits_match_an_independent_count_for_every_section(tmp_path: Path, term: str) -> None:
    surface = tools(tmp_path)
    result = surface.find_in_document(ELIQUIS_SET_ID, [term])
    found = {s["evidence_locator"]: s for s in result["sections"]}
    checked = 0
    for section in sections_with_text(surface):
        expected = independent_count(section["title"], section["text"], term)
        if expected:
            assert found[section["locator"]]["hits"][term] == expected
            checked += 1
        else:
            assert section["locator"] not in found
    assert checked == len(found)


def test_no_section_text_is_returned(tmp_path: Path) -> None:
    surface = tools(tmp_path)
    result = surface.find_in_document(ELIQUIS_SET_ID, ["bleeding"])
    assert result["carries_section_text"] is False
    assert result["sections"], "the fixture must mention bleeding"
    payload = json.dumps(result)
    for section in sections_with_text(surface):
        if len(section["text"]) > 80:
            assert section["text"][:80] not in payload
    for entry in result["sections"]:
        assert set(entry) == {
            "sequence_index", "section_code", "section_title", "depth",
            "evidence_locator", "text_length", "hits", "highlights_hits",
        }


def test_matching_ignores_case_and_repeats_identically(tmp_path: Path) -> None:
    surface = tools(tmp_path)
    lower = surface.find_in_document(ELIQUIS_SET_ID, ["bleeding"])
    upper = surface.find_in_document(ELIQUIS_SET_ID, ["BLEEDING"])
    assert [(s["evidence_locator"], s["hits"]["bleeding"]) for s in lower["sections"]] == [
        (s["evidence_locator"], s["hits"]["BLEEDING"]) for s in upper["sections"]
    ]
    assert surface.find_in_document(ELIQUIS_SET_ID, ["bleeding"]) == lower


def test_sections_come_in_document_order(tmp_path: Path) -> None:
    result = tools(tmp_path).find_in_document(ELIQUIS_SET_ID, ["mg", "bleeding"])
    order = [int(s["sequence_index"]) for s in result["sections"]]
    assert order == sorted(order)


@pytest.mark.parametrize("terms", [[], [""], ["  "], ["bleeding", " "], [None], [5]])
def test_blank_terms_are_a_structured_error(tmp_path: Path, terms: list[str]) -> None:
    with pytest.raises(ToolError) as caught:
        tools(tmp_path).find_in_document(ELIQUIS_SET_ID, terms)
    assert caught.value.code == "BLANK_QUERY"


def test_a_placeholder_title_and_the_title_text_join_are_never_matched(tmp_path: Path) -> None:
    surface = tools(tmp_path)
    states_unknown = sum(
        independent_count(s["title"], s["text"], "unknown") for s in sections_with_text(surface)
    )
    result = surface.find_in_document(ELIQUIS_SET_ID, ["unknown"])
    assert sum(s["hits"]["unknown"] for s in result["sections"]) == states_unknown
    for section in sections_with_text(surface):
        if section["title"] and section["text"]:
            across = f"{section['title'].split()[-1]} {section['text'].split()[0]}"
            if independent_count(section["title"], section["text"], across) == 0:
                hits = surface.find_in_document(ELIQUIS_SET_ID, [across])["sections"]
                assert section["locator"] not in {s["evidence_locator"] for s in hits}
                return
    pytest.fail("the fixture must have a titled section with text")


def test_case_variants_of_one_term_are_one_term(tmp_path: Path) -> None:
    result = tools(tmp_path).find_in_document(ELIQUIS_SET_ID, ["Renal", "renal", " RENAL "])
    assert result["terms"] == ["Renal"]


def test_more_than_ten_terms_is_a_structured_error(tmp_path: Path) -> None:
    with pytest.raises(ToolError) as caught:
        tools(tmp_path).find_in_document(ELIQUIS_SET_ID, [f"term{i}" for i in range(11)])
    assert caught.value.code == "TOO_MANY_TERMS"


def test_the_tool_is_registered_read_only_and_dispatches(tmp_path: Path) -> None:
    definition = next(t for t in TOOL_DEFINITIONS if t.name == "odd_find_in_document")
    assert definition.annotations is not None and definition.annotations.readOnlyHint is True
    arguments = {"set_id": ELIQUIS_SET_ID, "terms": "bleeding"}
    result = dispatch(tools(tmp_path), "odd_find_in_document", arguments)
    assert result["status"] == "ok" and result["terms"] == ["bleeding"]
