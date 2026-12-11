"""The MCP slice tool takes the #5 switch and says what it added."""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.catalog import build_document_catalog
from odd.core.direct import fetch_by_set_id
from odd.mcp.server import TOOL_DEFINITIONS
from odd.mcp.tools import OddTools
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, pipeline

PENDING = pytest.mark.xfail(strict=True, reason="#5: include_subsections is not built yet")


def _surface(tmp_path: Path) -> OddTools:
    core = pipeline(tmp_path)
    fetch_by_set_id(core.connector, core.raw_store, ELIQUIS_SET_ID)
    build_document_catalog(core.data_root, parser=core.parser, clock=core.clock)
    return OddTools(core)


def test_off_output_is_unchanged(tmp_path: Path) -> None:
    result = _surface(tmp_path).get_evidence_slice(ELIQUIS_SET_ID, ["34067-9"])
    assert "include_subsections" not in result
    assert all("returned_as_descendant_of" not in s for s in result["sections"])
    assert len(result["sections"]) == 1
    assert result["subsections_added_implicitly"] is False


@PENDING
def test_on_returns_children_marked_and_none_unexpected(tmp_path: Path) -> None:
    result = _surface(tmp_path).get_evidence_slice(
        ELIQUIS_SET_ID, ["43684-0"], include_subsections=True
    )
    parent = result["returned_section_locators"][0]
    assert len(result["sections"]) == 7
    assert result["include_subsections"] is True
    assert result["unexpected_section_codes"] == []
    assert result["subsections_added_implicitly"] is False
    assert "returned_as_descendant_of" not in result["sections"][0]
    assert {s["returned_as_descendant_of"] for s in result["sections"][1:]} == {parent}


@PENDING
def test_the_tool_schema_offers_the_switch_off_by_default() -> None:
    tool = next(t for t in TOOL_DEFINITIONS if t.name == "odd_get_evidence_slice")
    prop = tool.inputSchema["properties"]["include_subsections"]
    assert prop["type"] == "boolean"
    assert prop["default"] is False
