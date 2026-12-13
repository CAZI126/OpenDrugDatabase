"""A slice whose application-number filter matched nothing is not a success (audit #54, K3).

``--slice --include-drugsfda --application-number NDA999999`` on a label that
names a different application returned a slice with no FDA source in it, and a
pinned ``run`` called that ``verified`` and SUCCESS. It is the same kind of
answer as a section filter that matched nothing, so it gets the same kind of
outcome: its own status, exit 2, and TRANSPORT_ONLY (outcome table v3, amended
2026-12-13 with the PO's approval, 「表を直す」).
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from odd.core.cli import main
from odd.core.outcome import TransportOutcome, outcome_for_result
from tests.core.test_active_ingredient_unii import OTHER_UNII
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, _Transport, pipeline
from tests.core.test_drugsfda import archive_bytes, install_fixture_archive, spl_with_application
from tests.core.test_transport_outcome import PINNED, TABLE, _run_cli

ABSENT_CODE = "00000-0"
PRESENT_CODE = "34067-9"
LABEL_NUMBER = "NDA202155"
OTHER_NUMBER = "NDA999999"
SLICE_FDA = ("--slice", "--include-drugsfda")


def _run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    extra: tuple[str, ...],
    *,
    pinned: list[str] = PINNED,
    xml_body: bytes | None = None,
) -> tuple[int, dict[str, object]]:
    install_fixture_archive(monkeypatch, archive_bytes())
    body = spl_with_application(LABEL_NUMBER) if xml_body is None else xml_body
    return _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", *pinned, *extra],
        _Transport(xml_body=body),
    )


def _extract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> tuple[int, dict[str, object]]:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = pipeline(tmp_path, xml_body=spl_with_application(LABEL_NUMBER))
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    out = io.StringIO()
    code = main(
        [
            "--data-dir", str(tmp_path / "data"),
            "extract", "--set-id", ELIQUIS_SET_ID, "--source-version", ELIQUIS_VERSION,
            *extra,
        ],
        stream=out,
    )
    return code, json.loads(out.getvalue())


# --- the table ---------------------------------------------------------------


def test_the_table_has_a_row_for_an_application_filter_that_matched_nothing() -> None:
    text = TABLE.read_text(encoding="utf-8")
    assert "| run | `no_matching_applications`" in text


@pytest.mark.parametrize("pinned", [True, False])
def test_the_outcome_for_no_matching_applications_is_transport_only(pinned: bool) -> None:
    outcome = outcome_for_result(
        "run", "no_matching_applications", set_id_pinned=pinned, version_pinned=pinned
    )
    assert outcome is TransportOutcome.TRANSPORT_ONLY


# --- matched nothing ---------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        (*SLICE_FDA, "--application-number", OTHER_NUMBER),
        # Sections came back; the FDA half the caller asked for did not.
        (*SLICE_FDA, "--section-code", PRESENT_CODE, "--application-number", OTHER_NUMBER),
        # A prefix or a bare number is a different application (exact identity only).
        (*SLICE_FDA, "--application-number", "202155"),
    ],
)
def test_a_pinned_run_whose_application_filter_matches_nothing_is_not_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, out = _run(monkeypatch, tmp_path, extra)

    assert out["status"] == "no_matching_applications"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2, "not 1, which means an error, and not 0"
    assert Path(str(out["evidence_path"])).is_file(), "the slice is still written"
    assert out["verification"]["ok"] is True, "the checks still ran, passed and are reported"
    assert out["evidence"]["regulatory_evidence"] == []


def test_a_label_that_names_no_application_matches_no_requested_number(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from tests.core.test_core_pipeline import ELIQUIS_XML

    code, out = _run(
        monkeypatch,
        tmp_path,
        (*SLICE_FDA, "--application-number", LABEL_NUMBER),
        xml_body=ELIQUIS_XML.read_bytes(),
    )

    assert out["status"] == "no_matching_applications"
    assert code == 2


@pytest.mark.xfail(strict=True, reason="fixed in the next commit")
@pytest.mark.parametrize("number", ["UNKNOWN", "unknown"])
def test_the_placeholder_for_a_label_with_no_application_is_not_a_match(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, number: str
) -> None:
    # For such a label ODD keeps one row whose number reads UNKNOWN. An index
    # lists that as its application number, so a caller may pass it back.
    from tests.core.test_core_pipeline import ELIQUIS_XML

    code, out = _run(
        monkeypatch,
        tmp_path,
        (*SLICE_FDA, "--application-number", number),
        xml_body=ELIQUIS_XML.read_bytes(),
    )

    assert out["status"] == "no_matching_applications"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2


def test_a_latest_mode_run_that_matched_no_application_also_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        (*SLICE_FDA, "--application-number", OTHER_NUMBER),
        pinned=["--set-id", ELIQUIS_SET_ID],
    )

    assert out["status"] == "no_matching_applications"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 2


def test_no_section_wins_over_no_application(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        (*SLICE_FDA, "--section-code", ABSENT_CODE, "--application-number", OTHER_NUMBER),
    )

    assert out["status"] == "no_matching_sections"
    assert code == 2


def test_a_run_whose_checks_failed_stays_verification_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run(
        monkeypatch,
        tmp_path,
        (*SLICE_FDA, "--application-number", OTHER_NUMBER, "--unii", OTHER_UNII),
    )

    assert out["status"] == "verification_failed", "the stronger answer wins"
    assert out["transport_outcome"] == "FAIL"
    assert code == 1


def test_extract_whose_application_filter_matches_nothing_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _extract(
        monkeypatch, tmp_path, (*SLICE_FDA, "--application-number", OTHER_NUMBER)
    )

    assert out["status"] == "no_matching_applications"
    assert code == 2
    assert Path(str(out["evidence_path"])).is_file()


# --- matched something: unchanged --------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        (*SLICE_FDA, "--application-number", LABEL_NUMBER),
        (*SLICE_FDA, "--application-number", LABEL_NUMBER.lower()),
        # One of two numbers is in the label: something matched (same rule as codes).
        (*SLICE_FDA, "--application-number", LABEL_NUMBER, "--application-number", OTHER_NUMBER),
        SLICE_FDA,
        (*SLICE_FDA, "--section-code", PRESENT_CODE),
    ],
)
def test_a_pinned_run_whose_application_filter_matches_something_is_still_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, out = _run(monkeypatch, tmp_path, extra)

    assert out["status"] == "verified"
    assert out["transport_outcome"] == "SUCCESS"
    assert code == 0


def test_extract_whose_application_filter_matches_something_is_still_extracted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _extract(
        monkeypatch, tmp_path, (*SLICE_FDA, "--application-number", LABEL_NUMBER)
    )

    assert out["status"] == "extracted"
    assert code == 0
