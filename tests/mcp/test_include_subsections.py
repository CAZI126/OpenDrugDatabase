"""The MCP slice tool takes the #5 switch and says what it added."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from odd.catalog import build_document_catalog
from odd.core.direct import fetch_by_set_id
from odd.mcp.server import TOOL_DEFINITIONS, dispatch
from odd.mcp.tools import OddTools
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, pipeline
from tests.mcp.test_offline import forbid_network, tree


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


def test_the_tool_schema_offers_the_switch_off_by_default() -> None:
    tool = next(t for t in TOOL_DEFINITIONS if t.name == "odd_get_evidence_slice")
    prop = tool.inputSchema["properties"]["include_subsections"]
    assert prop["type"] == "boolean"
    assert prop["default"] is False


def test_on_reaches_nothing_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools = _surface(tmp_path)
    tools.get_evidence_slice(ELIQUIS_SET_ID, ["43684-0"], include_subsections=True)
    attempts = forbid_network(monkeypatch)
    before = tree(tools.pipeline.data_root)

    result = tools.get_evidence_slice(ELIQUIS_SET_ID, ["43684-0"], include_subsections=True)

    assert len(result["sections"]) == 7
    assert attempts == []
    assert tree(tools.pipeline.data_root) == before


@pytest.mark.parametrize("value", ["true", "false", 1, 0])
def test_a_switch_that_is_not_true_or_false_is_refused(tmp_path: Path, value: Any) -> None:
    tools = _surface(tmp_path)
    result = dispatch(
        tools,
        "odd_get_evidence_slice",
        {"set_id": ELIQUIS_SET_ID, "section_codes": ["43684-0"], "include_subsections": value},
    )
    assert result["status"] == "error"
    assert "include_subsections" in result["error"]["message"]


@pytest.mark.parametrize("value", [False, None])
def test_false_or_absent_through_the_server_is_off(tmp_path: Path, value: Any) -> None:
    tools = _surface(tmp_path)
    arguments: dict[str, Any] = {"set_id": ELIQUIS_SET_ID, "section_codes": ["43684-0"]}
    if value is not None:
        arguments["include_subsections"] = value
    result = dispatch(tools, "odd_get_evidence_slice", arguments)
    assert len(result["sections"]) == 1


def test_unexpected_codes_are_checked_by_position_not_by_the_mark(tmp_path: Path) -> None:
    import odd.core.selective as selective

    tools = _surface(tmp_path)
    marks = selective._with_descent_marks

    def mark_nothing(items: Any, selected: Any, descended: Any) -> Any:
        return marks(items, selected, {})

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(selective, "_with_descent_marks", mark_nothing)
        result = tools.get_evidence_slice(ELIQUIS_SET_ID, ["43684-0"], include_subsections=True)
    assert result["unexpected_section_codes"] == []
