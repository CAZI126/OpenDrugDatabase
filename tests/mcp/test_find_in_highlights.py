"""odd_find_in_document must search Highlights too (odd-tracker #29, 2026-12-10).

Background: #29 decided on 2026-12-04 that Highlights (``<excerpt>``) are returned
and never dropped silently. The slice was fixed (``highlights`` field), but the
search tool still skipped them, so a caller who searched and found nothing could
say "the label does not state this" while the Highlights did state it.

These tests use the Eliquis v29 fixture, which carries 9 Highlights excerpts.
Offline: no network, fixtures only.
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

import pytest

from odd.mcp.server import TOOL_DEFINITIONS
from tests.core.test_core_pipeline import ELIQUIS_SET_ID
from tests.repro.test_gold_v2_weaknesses import V29_XML, _tools

HL7 = "{urn:hl7-org:v3}"

# Recorded failing first (before the fix), as the repro tests in this repo are.
pytestmark = pytest.mark.xfail(strict=True, reason="#29: find does not search Highlights yet")


def _element_at(root: ElementTree.Element, locator: str) -> ElementTree.Element:
    """Resolve an evidence locator on the raw XML, independently of ODD's code."""

    steps = [step for step in locator.split("/") if step][1:]
    path = "/".join(
        f"{HL7}{name}[{pos}" if "[" in step else f"{HL7}{step}"
        for step in steps
        for name, _, pos in [step.partition("[")]
    )
    element = root.find(path)
    assert element is not None, locator
    return element


def _own_excerpt_text(section: ElementTree.Element) -> str:
    """Text of the excerpts that are direct children of this section only."""

    return " ".join(
        "".join(child.itertext()) for child in section if child.tag == f"{HL7}excerpt"
    )


def _count(hay: str, term: str) -> int:
    flat = re.sub(r"\s+", " ", hay)
    pattern = r"\s+".join(re.escape(part) for part in term.split())
    return sum(1 for _ in re.finditer(pattern, flat, flags=re.IGNORECASE))


def test_a_word_stated_only_in_highlights_is_found(tmp_path: Path) -> None:
    # "Simultaneous use of combined P-gp and strong CYP3A4 inducers" is in the
    # Highlights of this fixture and in no section title or text.
    surface = _tools(tmp_path, V29_XML.read_bytes())
    result = surface.find_in_document(ELIQUIS_SET_ID, ["Simultaneous"])
    assert result["sections"], "a word stated only in Highlights must be found"
    assert sum(s["highlights_hits"]["Simultaneous"] for s in result["sections"]) >= 1
    assert sum(s["hits"]["Simultaneous"] for s in result["sections"]) == 0


def test_highlights_hits_match_an_independent_count_for_every_section(
    tmp_path: Path,
) -> None:
    xml = V29_XML.read_bytes()
    surface = _tools(tmp_path, xml)
    root = ElementTree.fromstring(xml)
    index = surface.get_section_index(ELIQUIS_SET_ID)["sections"]
    for term in ["bleeding", "nursing", "Simultaneous", "mg", "CYP3A4"]:
        found = {
            s["evidence_locator"]: s
            for s in surface.find_in_document(ELIQUIS_SET_ID, [term])["sections"]
        }
        checked = 0
        for entry in index:
            locator = entry["evidence_locator"]
            expected = _count(_own_excerpt_text(_element_at(root, locator)), term)
            if expected:
                assert found[locator]["highlights_hits"][term] == expected, (term, locator)
                checked += 1
            elif locator in found:
                assert found[locator]["highlights_hits"][term] == 0, (term, locator)
        total = sum(s["highlights_hits"][term] for s in found.values())
        assert total == sum(
            _count(_own_excerpt_text(_element_at(root, e["evidence_locator"])), term)
            for e in index
        ), term
        if term in {"nursing", "Simultaneous"}:
            assert checked >= 1, term


def test_every_highlights_excerpt_is_reachable_by_search(tmp_path: Path) -> None:
    xml = V29_XML.read_bytes()
    surface = _tools(tmp_path, xml)
    excerpts = [
        " ".join("".join(e.itertext()).split())
        for e in ElementTree.fromstring(xml).iter(f"{HL7}excerpt")
    ]
    assert len(excerpts) == 9
    for text in excerpts:
        words = re.findall(r"[A-Za-z]{4,}", text)
        assert words, text[:60]
        probe = words[0]
        result = surface.find_in_document(ELIQUIS_SET_ID, [probe])
        assert sum(s["highlights_hits"][probe] for s in result["sections"]) >= 1, probe


def test_the_result_says_what_was_and_was_not_searched(tmp_path: Path) -> None:
    surface = _tools(tmp_path, V29_XML.read_bytes())
    result = surface.find_in_document(ELIQUIS_SET_ID, ["bleeding"])
    assert "Highlights are not searched" not in result["note"]
    assert "highlights" in result["searched_parts"]
    assert any("image" in part for part in result["not_searched"])
    definition = next(t for t in TOOL_DEFINITIONS if t.name == "odd_find_in_document")
    assert "Highlights are not searched" not in (definition.description or "")
