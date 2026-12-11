"""odd_find_documents must not claim more than the catalog it read (#54 K8).

The tool reads the document catalog only and does not check it is fresh (by
design, docs/mcp.md). Its note said "Every preserved document whose own text
matched the query is listed here", so a document preserved after the catalog
was built came back as zero candidates under a sentence that ruled it out.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.catalog import build_document_catalog
from odd.core.direct import fetch_by_set_id
from odd.mcp.tools import OddTools
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_XML, pipeline

LATER_SET_ID = "aaaaaaaa-0000-4000-8000-00000000000b"

OVERCLAIM = pytest.mark.xfail(
    reason="#54 K8: the note and description say every preserved document is listed",
    strict=True,
)


@OVERCLAIM
def test_a_document_added_after_the_build_is_not_ruled_out(tmp_path: Path) -> None:
    core = pipeline(tmp_path)
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    build_document_catalog(core.data_root, parser=core.parser, clock=core.clock)
    later_xml = ELIQUIS_XML.read_bytes().replace(
        ELIQUIS_SET_ID.encode(), LATER_SET_ID.encode()
    )
    later = pipeline(tmp_path, xml_body=later_xml)
    fetch_by_set_id(later.connector, later.raw_store, LATER_SET_ID)

    found = OddTools(core).find_documents("apixaban")

    listed = {candidate["set_id"] for candidate in found["candidates"]}
    assert LATER_SET_ID not in listed, "the catalog is read as built, by design"
    note = found["note"]
    assert "Every preserved document" not in note
    assert "catalog" in note
    assert "odd catalog build" in note


@OVERCLAIM
def test_the_tool_description_names_the_catalog() -> None:
    from odd.mcp.server import TOOL_DEFINITIONS

    (definition,) = [tool for tool in TOOL_DEFINITIONS if tool.name == "odd_find_documents"]
    assert "catalog" in definition.description
