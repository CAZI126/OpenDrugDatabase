"""odd_verify_document must not paper over a damaged stored bundle (#54 K4).

Before, any failure to load the written evidence.json (truncated, not JSON,
not an object) made the tool rebuild a bundle in memory, verify that, and
answer VERIFIED with verified_artifact "evidence.json"; the core CLI's verify
failed on the same file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION
from tests.mcp.test_tools import tools


def _written(tmp_path: Path):
    surface = tools(tmp_path)
    evidence = surface.pipeline.extract(ELIQUIS_SET_ID, ELIQUIS_VERSION, offline=True)
    assert evidence.path.exists()
    return surface, evidence.path


@pytest.mark.xfail(strict=True, reason="#54 K4: verified_source not reported")
def test_an_intact_stored_bundle_is_verified_from_the_file(tmp_path: Path) -> None:
    surface, _path = _written(tmp_path)
    result = surface.verify_document(ELIQUIS_SET_ID)
    assert result["result"] == "VERIFIED"
    assert result["verified_source"] == "stored_file"


@pytest.mark.xfail(strict=True, reason="#54 K4: damaged bundle replaced by a rebuilt one")
@pytest.mark.parametrize(
    "damage",
    [
        lambda raw: raw[: len(raw) // 2],
        lambda raw: b"not json at all",
        lambda raw: b"[1, 2]",
    ],
    ids=["truncated", "not-json", "not-an-object"],
)
def test_a_damaged_stored_bundle_is_failed_not_rebuilt(tmp_path: Path, damage) -> None:
    surface, path = _written(tmp_path)
    path.write_bytes(damage(path.read_bytes()))
    result = surface.verify_document(ELIQUIS_SET_ID)
    assert result["result"] == "FAILED"
    assert result["failure_reasons"]
    assert result["verified_source"] == "stored_file"


@pytest.mark.xfail(strict=True, reason="#54 K4: verified_source not reported")
def test_with_no_stored_bundle_the_rebuild_is_named_as_such(tmp_path: Path) -> None:
    surface = tools(tmp_path)
    result = surface.verify_document(ELIQUIS_SET_ID)
    assert result["result"] == "VERIFIED"
    assert result["verified_source"] == "rebuilt_in_memory"
