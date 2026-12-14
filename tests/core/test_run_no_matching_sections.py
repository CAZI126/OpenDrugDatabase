"""odd run does not call a section filter that matched nothing a success (audit #54, K3).

``extract`` already answers ``no_matching_sections`` and exits 2 when a filter
matched nothing. ``run`` did not: with set_id and source version pinned it said
``verified`` and SUCCESS for a bundle with no sections. The outcome table v3
(approved by the PO on 2026-12-13) gives that case its own row: TRANSPORT_ONLY.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.core.outcome import TransportOutcome, outcome_for_result
from tests.core.test_active_ingredient_unii import OTHER_UNII
from tests.core.test_core_pipeline import _Transport
from tests.core.test_transport_outcome import PINNED, TABLE, _run_cli

ABSENT_CODE = "00000-0"
PRESENT_CODE = "34067-9"


def test_the_table_has_a_row_for_a_run_that_matched_nothing() -> None:
    text = TABLE.read_text(encoding="utf-8")
    assert "| run | `no_matching_sections`" in text
    assert "Version 3" in text


@pytest.mark.parametrize("pinned", [True, False])
def test_the_outcome_for_no_matching_sections_is_transport_only(pinned: bool) -> None:
    outcome = outcome_for_result(
        "run", "no_matching_sections", set_id_pinned=pinned, version_pinned=pinned
    )
    assert outcome is TransportOutcome.TRANSPORT_ONLY


@pytest.mark.parametrize(
    "extra",
    [
        ("--section-code", ABSENT_CODE),
        ("--section-name", "no heading has these words"),
        ("--slice", "--section-code", ABSENT_CODE),
        ("--slice", "--include-subsections", "--section-code", ABSENT_CODE),
    ],
)
def test_a_pinned_run_whose_filter_matches_nothing_is_not_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, out = _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED, *extra], _Transport()
    )

    assert out["status"] == "no_matching_sections"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2, "not 1, which means an error, and not 0"
    assert Path(str(out["evidence_path"])).is_file(), "the bundle is still written"
    assert out["verification"]["ok"] is True, "the checks still ran, passed and are reported"


@pytest.mark.parametrize(
    "extra",
    [
        (),
        ("--section-code", PRESENT_CODE),
        ("--section-code", PRESENT_CODE, "--section-code", ABSENT_CODE),
        ("--slice", "--section-code", PRESENT_CODE),
    ],
)
def test_a_pinned_run_whose_filter_matches_something_is_still_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, out = _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED, *extra], _Transport()
    )

    assert out["status"] == "verified"
    assert out["transport_outcome"] == "SUCCESS"
    assert code == 0


def test_an_index_only_run_is_still_indexed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED, "--index-only"], _Transport()
    )

    assert out["status"] == "indexed"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 0


def test_a_latest_mode_run_that_matched_nothing_also_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", "--set-id", PINNED[1], "--section-code", ABSENT_CODE],
        _Transport(),
    )

    assert out["status"] == "no_matching_sections"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2


def test_a_run_whose_checks_failed_stays_verification_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", *PINNED, "--section-code", ABSENT_CODE, "--unii", OTHER_UNII],
        _Transport(),
    )

    assert out["status"] == "verification_failed", "the stronger answer wins"
    assert out["transport_outcome"] == "FAIL"
    assert code == 1


def test_a_run_of_a_slice_with_a_heading_filter_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A slice takes codes only. Since PR #34 the parser refuses a heading filter
    # with --slice (exit 2) instead of answering no_matching_sections.
    with pytest.raises(SystemExit) as refused:
        _run_cli(
            monkeypatch,
            tmp_path,
            ["run", "--drug", "apixaban", *PINNED, "--slice", "--section-name", "INDICATIONS"],
            _Transport(),
        )

    assert refused.value.code == 2
