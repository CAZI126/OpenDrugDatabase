"""A wrongly typed MCP argument is a structured error, never a crash (#54 K14).

dispatch passed arguments on without checking their type. A number where text
belongs raised TypeError or AttributeError out of the tool call, "abc" for
max_chars raised ValueError, and non-text list items were turned into text
("None", "5") and searched for.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from odd.mcp.server import dispatch
from tests.core.test_core_pipeline import ELIQUIS_SET_ID
from tests.mcp.test_tools import tools

CODE = "34067-9"

CRASH = pytest.mark.xfail(reason="#54 K14: argument types are not checked", strict=True)


@CRASH
@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("odd_get_section_index", {"set_id": ELIQUIS_SET_ID, "source_version": 3}),
        ("odd_get_section_index", {"set_id": ["a"]}),
        ("odd_compose_answer", {"set_id": ELIQUIS_SET_ID, "max_chars": "abc"}),
        ("odd_compose_answer", {"set_id": ELIQUIS_SET_ID, "max_chars": True}),
        ("odd_compose_answer", {"set_id": ELIQUIS_SET_ID, "question_type": 5}),
        ("odd_get_evidence_slice", {"set_id": ELIQUIS_SET_ID, "section_codes": [None, 5]}),
        ("odd_get_evidence_slice", {"set_id": ELIQUIS_SET_ID, "section_codes": {"a": 1}}),
        (
            "odd_get_evidence_slice",
            {"set_id": ELIQUIS_SET_ID, "section_codes": [CODE], "application_number": 123},
        ),
        ("odd_verify_document", {"set_id": ELIQUIS_SET_ID, "unii": 5}),
        ("odd_verify_document", {"set_id": ELIQUIS_SET_ID, "application_number": 5}),
        ("odd_find_documents", {"query": 5}),
    ],
)
def test_a_wrongly_typed_argument_is_a_structured_error(
    tmp_path: Path, name: str, arguments: dict[str, Any]
) -> None:
    result = dispatch(tools(tmp_path), name, arguments)
    assert result["status"] == "error"
    assert result["error"]["code"] == "BAD_ARGUMENT"


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("odd_get_section_index", {"set_id": ELIQUIS_SET_ID}),
        ("odd_get_section_index", {"set_id": ELIQUIS_SET_ID, "source_version": None}),
        ("odd_get_evidence_slice", {"set_id": ELIQUIS_SET_ID, "section_codes": CODE}),
        ("odd_compose_answer", {"set_id": ELIQUIS_SET_ID, "max_chars": 10_000_000}),
    ],
)
def test_well_typed_arguments_still_work(
    tmp_path: Path, name: str, arguments: dict[str, Any]
) -> None:
    assert dispatch(tools(tmp_path), name, arguments)["status"] == "ok"
