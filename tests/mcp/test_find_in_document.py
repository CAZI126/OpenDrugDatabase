"""Offline tests for odd_find_in_document (#6 fix 1): where a word occurs, no text, no ranking."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from odd.mcp.server import TOOL_DEFINITIONS, dispatch
from odd.mcp.tools import OddTools, ToolError
from tests.core.test_core_pipeline import ELIQUIS_SET_ID
from tests.mcp.test_tools import tools


def independent_count(title: str, text: str, term: str) -> int:
    """A second way to count: regex over the lower-cased, whitespace-collapsed haystack."""

    hay = " ".join(f"{title} {text}".lower().split())
    needle = " ".join(term.lower().split())
    return len(re.findall(re.escape(needle), hay))


def sections_with_text(surface: OddTools) -> list[dict[str, str]]:
    index = surface.get_section_index(ELIQUIS_SET_ID)["sections"]
    locators = [entry["evidence_locator"] for entry in index]
    piece = surface.get_evidence_slice(ELIQUIS_SET_ID, [], None, None, locators)
    return [
        {
            "locator": section["evidence"]["xml_locator"],
            "title": section["section_title"],
            "text": section["text"],
        }
        for section in piece["sections"]
    ]


@pytest.mark.parametrize("term", ["bleeding", "Renal", "mg", "dose"])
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
            "evidence_locator", "text_length", "hits",
        }


def test_matching_ignores_case_and_repeats_identically(tmp_path: Path) -> None:
    surface = tools(tmp_path)
    lower = surface.find_in_document(ELIQUIS_SET_ID, ["bleeding"])
    upper = surface.find_in_document(ELIQUIS_SET_ID, ["BLEEDING"])
    assert [s["evidence_locator"] for s in lower["sections"]] == [
        s["evidence_locator"] for s in upper["sections"]
    ]
    assert surface.find_in_document(ELIQUIS_SET_ID, ["bleeding"]) == lower


def test_sections_come_in_document_order(tmp_path: Path) -> None:
    result = tools(tmp_path).find_in_document(ELIQUIS_SET_ID, ["mg", "bleeding"])
    order = [int(s["sequence_index"]) for s in result["sections"]]
    assert order == sorted(order)


@pytest.mark.parametrize("terms", [[], [""], ["  "], ["bleeding", " "]])
def test_blank_terms_are_a_structured_error(tmp_path: Path, terms: list[str]) -> None:
    with pytest.raises(ToolError) as caught:
        tools(tmp_path).find_in_document(ELIQUIS_SET_ID, terms)
    assert caught.value.code == "BLANK_QUERY"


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
