"""A whole bundle whose application-number filter matched nothing is not a success either.

PR #63 made ``--slice --include-drugsfda --application-number NDA999999`` on a
label that names another application answer ``no_matching_applications``.
Without ``--slice`` the same request built a whole bundle with no FDA source in
it, and a pinned ``run`` still called that ``verified`` and SUCCESS. It is the
same kind of empty answer, so it gets the same status, exit 2 and
TRANSPORT_ONLY (outcome table v3, amended 2026-12-13 with the PO's approval,
「直す」). An index is not covered: it is never SUCCESS, so the status would add
nothing there.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from odd.core.cli import _no_application_matched
from odd.core.outcome import TransportOutcome, outcome_for_result
from tests.core.test_active_ingredient_unii import OTHER_UNII
from tests.core.test_core_pipeline import ELIQUIS_SET_ID
from tests.core.test_transport_outcome import TABLE
from tests.core.test_unmatched_application import (
    ABSENT_CODE,
    LABEL_NUMBER,
    OTHER_NUMBER,
    PRESENT_CODE,
    _extract,
    _run,
)

FDA = ("--include-drugsfda",)


# --- the table ---------------------------------------------------------------


def test_the_table_row_covers_a_whole_bundle_too() -> None:
    text = TABLE.read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if "| run | `no_matching_applications`" in line)
    assert "with or without `--slice`" in row


@pytest.mark.parametrize("pinned", [True, False])
def test_the_outcome_for_no_matching_applications_is_still_transport_only(pinned: bool) -> None:
    outcome = outcome_for_result(
        "run", "no_matching_applications", set_id_pinned=pinned, version_pinned=pinned
    )
    assert outcome is TransportOutcome.TRANSPORT_ONLY


# --- matched nothing ---------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        (*FDA, "--application-number", OTHER_NUMBER),
        # Sections came back; the FDA half the caller asked for did not.
        (*FDA, "--section-code", PRESENT_CODE, "--application-number", OTHER_NUMBER),
        # A bare number is a different application (exact identity only).
        (*FDA, "--application-number", "202155"),
    ],
)
def test_a_pinned_whole_bundle_whose_application_filter_matches_nothing_is_not_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, out = _run(monkeypatch, tmp_path, extra)

    assert out["status"] == "no_matching_applications"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2, "not 1, which means an error, and not 0"
    assert Path(str(out["evidence_path"])).is_file(), "the bundle is still written"
    assert out["verification"]["ok"] is True, "the checks still ran, passed and are reported"
    assert out["evidence"]["regulatory_sources"] == []


@pytest.mark.parametrize("number", [LABEL_NUMBER, "UNKNOWN", "unknown"])
def test_a_label_that_names_no_application_matches_no_number_in_a_whole_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, number: str
) -> None:
    # For such a label ODD keeps one row whose number reads UNKNOWN, filter or not.
    from tests.core.test_core_pipeline import ELIQUIS_XML

    code, out = _run(
        monkeypatch,
        tmp_path,
        (*FDA, "--application-number", number),
        xml_body=ELIQUIS_XML.read_bytes(),
    )

    assert out["status"] == "no_matching_applications"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2


def test_a_latest_mode_whole_bundle_that_matched_no_application_also_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        (*FDA, "--application-number", OTHER_NUMBER),
        pinned=["--set-id", ELIQUIS_SET_ID],
    )

    assert out["status"] == "no_matching_applications"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2


def test_extract_of_a_whole_bundle_whose_application_filter_matches_nothing_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _extract(monkeypatch, tmp_path, (*FDA, "--application-number", OTHER_NUMBER))

    assert out["status"] == "no_matching_applications"
    assert code == 2
    assert Path(str(out["evidence_path"])).is_file()


def test_no_section_still_wins_over_no_application_in_a_whole_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        (*FDA, "--section-code", ABSENT_CODE, "--application-number", OTHER_NUMBER),
    )

    assert out["status"] == "no_matching_sections"
    assert code == 2


def test_a_whole_bundle_whose_checks_failed_stays_verification_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        (*FDA, "--application-number", OTHER_NUMBER, "--unii", OTHER_UNII),
    )

    assert out["status"] == "verification_failed", "the stronger answer wins"
    assert out["transport_outcome"] == "FAIL"
    assert code == 1


def test_an_index_is_not_changed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        ("--index-only", *FDA, "--application-number", OTHER_NUMBER),
    )

    assert out["status"] == "indexed"
    assert code == 0


@pytest.mark.parametrize("index_only", [True, False])
def test_the_check_itself_leaves_an_index_out(index_only: bool) -> None:
    # The run above would pass without the guard (an index answers "indexed", and
    # its payload has no regulatory_sources), so test the guard directly.
    arguments = argparse.Namespace(
        index_only=index_only,
        slice_only=False,
        include_drugsfda=True,
        application_number=[OTHER_NUMBER],
    )
    assert _no_application_matched(arguments, {"regulatory_sources": []}) is not index_only


# --- matched something, or asked nothing: unchanged ------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        (*FDA, "--application-number", LABEL_NUMBER),
        (*FDA, "--application-number", LABEL_NUMBER.lower()),
        # One of two numbers is in the label: something matched (same rule as codes).
        (*FDA, "--application-number", LABEL_NUMBER, "--application-number", OTHER_NUMBER),
        FDA,
        (*FDA, "--section-code", PRESENT_CODE),
        # Without --include-drugsfda no FDA half was asked for.
        ("--application-number", OTHER_NUMBER),
    ],
)
def test_a_pinned_whole_bundle_whose_application_filter_matches_something_is_still_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, out = _run(monkeypatch, tmp_path, extra)

    assert out["status"] == "verified"
    assert out["transport_outcome"] == "SUCCESS"
    assert code == 0


def test_extract_of_a_whole_bundle_whose_filter_matches_something_is_still_extracted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _extract(monkeypatch, tmp_path, (*FDA, "--application-number", LABEL_NUMBER))

    assert out["status"] == "extracted"
    assert code == 0
