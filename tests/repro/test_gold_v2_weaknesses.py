"""Reproductions of the three weaknesses Gold V2 exposed (investigation only, no fix).

Each test reproduces one failure on material that is NOT a Gold V2 case (the
Eliquis fixtures already in this repository; apixaban is not one of the ten Gold
V2 ingredients). Each is marked ``xfail(strict=True)``: today it fails, which is
the recorded failure; once a fix lands it starts passing, strict mode turns that
into an error, and the marker must be removed in the same change. The pass
criteria (物差し) were written before any fix, in
``docs/repro/GOLD_V2_WEAKNESSES.md``.

Offline: no network, fixtures only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest

from odd.catalog import build_document_catalog
from odd.core.direct import fetch_by_set_id
from odd.mcp.tools import OddTools, ToolError
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, pipeline
from tests.mcp.test_codeless_section_slice import codeless_xml

V29_XML = (
    Path(__file__).resolve().parents[1]
    / "fixtures" / "dailymed" / "history" / "apixaban_eliquis_v29.xml"
)
HL7 = "{urn:hl7-org:v3}"


def _tools(tmp_path: Path, xml: bytes) -> OddTools:
    core = pipeline(tmp_path, xml_body=xml)
    fetch_by_set_id(core.connector, core.raw_store, ELIQUIS_SET_ID)
    build_document_catalog(core.data_root, parser=core.parser, clock=core.clock)
    return OddTools(core)


def _whole_document(tools: OddTools) -> dict[str, Any]:
    index = tools.get_section_index(ELIQUIS_SET_ID)["sections"]
    return tools.get_evidence_slice(
        ELIQUIS_SET_ID, section_locators=[e["evidence_locator"] for e in index]
    )


def _flat(element: ElementTree.Element) -> str:
    return " ".join("".join(element.itertext()).split())


# R1 -- S1-02 type (retrieval). The index shows a codeless section as
# section_code "UNKNOWN". A client that asks for that code, as the Gold V1 run
# did, gets section_codes_not_found and nothing that leads it to the locator.
def test_r1_asking_for_the_unknown_code_points_to_the_codeless_sections(
    tmp_path: Path,
) -> None:
    tools = _tools(tmp_path, codeless_xml())
    index = tools.get_section_index(ELIQUIS_SET_ID)["sections"]
    codeless = [e["evidence_locator"] for e in index if e["section_code"] == "UNKNOWN"]
    assert len(codeless) >= 2

    try:
        answer: Any = tools.get_evidence_slice(ELIQUIS_SET_ID, section_codes=["UNKNOWN"])
    except ToolError as error:
        answer = error.as_dict()
    said = json.dumps(answer, ensure_ascii=False)

    missing = [locator for locator in codeless if locator not in said]
    assert missing == [], f"no way to reach {len(missing)} codeless section(s)"


# R2 -- S1-09 type (answer side). A table section's `text` carries every cell
# flattened, rows joined by the same single space as cells. That is the shape
# the AI dropped rows from. `tables` keeps the rows, but nothing in the section
# itself tells the reader that `text` is not the place to read rows from.
def test_r2_a_table_section_says_its_text_flattens_the_rows(tmp_path: Path) -> None:
    result = _whole_document(_tools(tmp_path, V29_XML.read_bytes()))
    with_tables = [s for s in result["sections"] if s["tables"]]
    assert with_tables, "the fixture must carry tables"

    # the hazard, shown: two consecutive body rows read as one run of words
    table = with_tables[0]["tables"][0]
    body = [r for r in table["rows"] if r["part"] == "tbody"]
    joined = " ".join(c["text"] for r in body[:2] for c in r["cells"] if c["text"])
    assert joined in with_tables[0]["text"], "precondition: rows run together in text"

    unflagged = [
        s["section_title"] for s in with_tables if s.get("text_flattens_tables") is not True
    ]
    assert unflagged == [], f"{len(unflagged)} table section(s) give no warning"


# R3 -- Highlights. Every Highlights excerpt in the label must reach the caller
# somewhere in a whole-document slice. Today none of the 9 comes back as written;
# only the opening words of the boxed-warning one appear, because the body
# section repeats them.
#
# 2026-12-04, after the fix: all 9 come back in `highlights` and match the source
# character for character once whitespace is ignored, but 7 differ in spacing:
# ODD puts a space at every block boundary ("EVENTS(B)" -> "EVENTS (B)"), as it
# does in every `text`. The yardstick compares spacing too, so it still fails.
# The yardstick is not changed without the PO.
#
# 2026-12-04 14:00, PO approved: the yardstick becomes "the same characters once
# whitespace is ignored". The first yardstick (whitespace included) and why it
# was changed are kept in docs/repro/GOLD_V2_WEAKNESSES.md.
def test_r3_every_highlights_excerpt_reaches_the_caller(tmp_path: Path) -> None:
    xml = V29_XML.read_bytes()
    excerpts = [_flat(e) for e in ElementTree.fromstring(xml).iter(f"{HL7}excerpt")]
    assert len(excerpts) == 9

    def bare(value: str) -> str:
        return "".join(value.split())

    said = bare(json.dumps(_whole_document(_tools(tmp_path, xml)), ensure_ascii=False))
    dropped = [text[:60] for text in excerpts if bare(text) not in said]
    assert dropped == [], f"{len(dropped)} of {len(excerpts)} excerpts dropped: {dropped}"
