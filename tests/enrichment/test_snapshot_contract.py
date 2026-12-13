"""The offline ODD-005 check must detect loss of either ordered input."""

import runpy
from pathlib import Path

import pytest

from odd.provenance import identifiers

VERIFY = Path(__file__).resolve().parents[2] / "scripts" / "verify_odd005_enrichment_contract.py"


@pytest.mark.parametrize("fault", ["sort_responses", "sort_assertions", "omit_assertions"])
def test_snapshot_check_detects_one_lost_input_order(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    original = identifiers.enrichment_snapshot_id

    def faulty_snapshot(
        parent_snapshots: tuple[tuple[int, str], ...],
        response_hashes: tuple[tuple[str, str], ...],
        assertion_identities: tuple[str, ...],
        **versions: str,
    ) -> str:
        if fault == "sort_responses":
            response_hashes = tuple(sorted(response_hashes))
        elif fault == "sort_assertions":
            assertion_identities = tuple(sorted(assertion_identities))
        else:
            assertion_identities = ()
        return original(parent_snapshots, response_hashes, assertion_identities, **versions)

    monkeypatch.setattr(identifiers, "enrichment_snapshot_id", faulty_snapshot)
    with pytest.raises(SystemExit, match="ODD-005 snapshot identity"):
        runpy.run_path(str(VERIFY), run_name="__main__")
