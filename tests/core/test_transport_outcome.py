"""PBI #37 (A5 + A6): one trust word per core result, as sealed in the table."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from odd.connectors.dailymed.client import DailyMedConnector, HTTPResponse
from odd.core import cli
from odd.core.outcome import (
    ERROR_OUTCOMES,
    TransportOutcome,
    outcome_for_error,
    outcome_for_result,
)
from odd.core.pipeline import CorePipeline
from odd.errors import ErrorCategory, NetworkFailure
from tests.core.test_core_pipeline import (
    BASE_URL,
    ELIQUIS_SET_ID,
    ELIQUIS_VERSION,
    NOW,
    _Transport,
)

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "docs" / "transport_outcome_table.md"
# Table v3 as amended 2026-12-13, resealed with PO approval (odd-tracker #54 K3). A change
# needs PO approval.
TABLE_SHA256 = "a27dd09a163631757dba47522f8710e509c809dea340fa9dc678f2b3c8a04e38"
ELIQUIS_XML = ROOT / "tests" / "fixtures" / "dailymed" / "apixaban_eliquis_v30.xml"
OTHER_SET_ID = "d0000000-0000-4000-8000-00000000000d"


# --- the table ---------------------------------------------------------------


def test_the_table_is_the_sealed_one() -> None:
    assert hashlib.sha256(TABLE.read_bytes()).hexdigest() == TABLE_SHA256


def test_every_error_category_has_a_decision_and_it_is_fail() -> None:
    assert set(ERROR_OUTCOMES) == set(ErrorCategory)
    for category in ErrorCategory:
        assert outcome_for_error(category) is TransportOutcome.FAIL


def test_the_document_names_every_error_category() -> None:
    text = TABLE.read_text(encoding="utf-8")
    for category in ErrorCategory:
        assert f"| `{category.value}` | FAIL |" in text


@pytest.mark.parametrize(
    ("command", "status", "pinned", "expected"),
    [
        ("fetch", "fetched", True, TransportOutcome.TRANSPORT_ONLY),
        ("fetch", "already_stored", True, TransportOutcome.TRANSPORT_ONLY),
        ("fetch", "ambiguous", False, TransportOutcome.FAIL),
        ("fetch", "unknown", False, TransportOutcome.FAIL),
        ("extract", "extracted", True, TransportOutcome.TRANSPORT_ONLY),
        ("verify", "verified", True, TransportOutcome.SUCCESS),
        ("verify", "verified", False, TransportOutcome.TRANSPORT_ONLY),
        ("verify", "verification_failed", True, TransportOutcome.FAIL),
        ("run", "verified", True, TransportOutcome.SUCCESS),
        ("run", "verified", False, TransportOutcome.TRANSPORT_ONLY),
        ("run", "indexed", True, TransportOutcome.TRANSPORT_ONLY),
        ("run", "no_matching_sections", True, TransportOutcome.TRANSPORT_ONLY),
        ("run", "no_matching_applications", True, TransportOutcome.TRANSPORT_ONLY),
        ("run", "verification_failed", True, TransportOutcome.FAIL),
        ("run", "something_new", True, TransportOutcome.FAIL),
    ],
)
def test_results_that_are_not_errors(
    command: str, status: str, pinned: bool, expected: TransportOutcome
) -> None:
    assert (
        outcome_for_result(command, status, set_id_pinned=pinned, version_pinned=pinned) is expected
    )


def test_latest_mode_is_never_success_even_with_a_set_id() -> None:
    assert (
        outcome_for_result("run", "verified", set_id_pinned=True, version_pinned=False)
        is TransportOutcome.TRANSPORT_ONLY
    )
    assert (
        outcome_for_result("run", "verified", set_id_pinned=False, version_pinned=True)
        is TransportOutcome.TRANSPORT_ONLY
    )


# --- the command line, against recorded responses ------------------------------


class _StatusTransport(_Transport):
    """Answer every request with one HTTP status, the way a throttled server does."""

    def __init__(self, status_code: int) -> None:
        super().__init__()
        self.status_code = status_code

    def get(
        self, url: str, *, headers: Mapping[str, str], timeout: float, max_bytes: int
    ) -> HTTPResponse:
        del headers, timeout, max_bytes
        body = b'{"error": "too many requests"}'
        return HTTPResponse(
            status_code=self.status_code,
            url=url,
            body=body,
            headers={"content-length": str(len(body)), "content-type": "application/json"},
        )


class _TimeoutTransport(_Transport):
    """Fail the way the real transport reports a socket timeout."""

    def get(
        self, url: str, *, headers: Mapping[str, str], timeout: float, max_bytes: int
    ) -> HTTPResponse:
        del headers, timeout, max_bytes
        raise NetworkFailure("DailyMed request failed: timed out", details={"url": url})


def _run_cli(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argv: list[str],
    transport: _Transport,
) -> tuple[int, dict[str, object]]:
    def make_pipeline(*, data_root: Path) -> CorePipeline:
        return CorePipeline(
            data_root=data_root,
            connector=DailyMedConnector(
                base_url=BASE_URL,
                user_agent="odd-core-test/1",
                transport=transport,
                clock=lambda: NOW,
                sleep=lambda _seconds: None,
                inter_request_delay_seconds=0,
            ),
            clock=lambda: NOW,
        )

    monkeypatch.setattr(cli, "CorePipeline", make_pipeline)
    stream = io.StringIO()
    code = cli.main(["--data-dir", str(tmp_path / "data"), *argv], stream=stream)
    return code, json.loads(stream.getvalue())


PINNED = ["--set-id", ELIQUIS_SET_ID, "--source-version", ELIQUIS_VERSION]


def test_a_pinned_verified_run_is_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, out = _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED], _Transport()
    )
    assert code == 0
    assert out["status"] == "verified"
    assert out["transport_outcome"] == "SUCCESS"


def test_a_verified_run_without_a_version_is_transport_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code, out = _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", "--set-id", ELIQUIS_SET_ID],
        _Transport(),
    )
    assert out["status"] == "verified"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"
    assert code == 0


def test_fetch_alone_is_transport_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _code, out = _run_cli(
        monkeypatch, tmp_path, ["fetch", "--drug", "apixaban", *PINNED], _Transport()
    )
    assert out["status"] == "fetched"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"


def test_a_200_carrying_a_different_document_is_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # HTTP 200 and valid SPL, but the document inside declares another set_id.
    other = ELIQUIS_XML.read_bytes().replace(
        f'<setId root="{ELIQUIS_SET_ID}"'.encode(), f'<setId root="{OTHER_SET_ID}"'.encode()
    )
    assert other != ELIQUIS_XML.read_bytes()
    transport = _Transport(xml_body=other)
    code, out = _run_cli(monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED], transport)
    assert code == 1
    assert out["status"] == "error"
    error = out["error"]
    assert isinstance(error, dict)
    assert error["category"] == "provenance_validation_failure"
    assert out["transport_outcome"] == "FAIL"


def test_a_timeout_is_fail(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, out = _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED], _TimeoutTransport()
    )
    assert code == 1
    error = out["error"]
    assert isinstance(error, dict)
    assert error["category"] == "network_failure"
    assert out["transport_outcome"] == "FAIL"


def test_an_exhausted_429_is_fail(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, out = _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED], _StatusTransport(429)
    )
    assert code == 1
    error = out["error"]
    assert isinstance(error, dict)
    assert error["category"] == "network_failure"
    # The retries were really used up: one first try plus DEFAULT_MAX_RETRIES (2).
    assert len(error["details"]["attempts"]) == 3
    assert out["transport_outcome"] == "FAIL"


def test_an_identity_the_source_does_not_have_is_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    unknown = "00000000-0000-4000-8000-000000000000"
    code, out = _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", "--set-id", unknown, "--source-version", "1"],
        _Transport(),
    )
    assert code == 1
    error = out["error"]
    assert isinstance(error, dict)
    assert error["category"] == "source_not_found"
    assert out["transport_outcome"] == "FAIL"


def test_a_blank_lookup_term_is_fail(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, out = _run_cli(monkeypatch, tmp_path, ["run", "--drug", "   "], _Transport())
    assert code == 1
    error = out["error"]
    assert isinstance(error, dict)
    assert error["category"] == "malformed_metadata"
    assert out["transport_outcome"] == "FAIL"


def test_verify_of_an_index_is_transport_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED, "--index-only"], _Transport()
    )
    _code, out = _run_cli(
        monkeypatch, tmp_path, ["verify", *PINNED, "--artifact", "index.json"], _Transport()
    )
    assert out["status"] == "verified"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"


def test_latest_mode_then_verify_without_a_version_stays_transport_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _code, first = _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", "--set-id", ELIQUIS_SET_ID],
        _Transport(),
    )
    assert first["transport_outcome"] == "TRANSPORT_ONLY"
    _code, out = _run_cli(
        monkeypatch, tmp_path, ["verify", "--set-id", ELIQUIS_SET_ID], _Transport()
    )
    assert out["status"] == "verified"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"


def test_verify_with_a_pinned_version_is_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _run_cli(monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED], _Transport())
    _code, out = _run_cli(monkeypatch, tmp_path, ["verify", *PINNED], _Transport())
    assert out["status"] == "verified"
    assert out["transport_outcome"] == "SUCCESS"


def test_a_200_carrying_a_different_document_is_fail_in_latest_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = ELIQUIS_XML.read_bytes().replace(
        f'<setId root="{ELIQUIS_SET_ID}"'.encode(), f'<setId root="{OTHER_SET_ID}"'.encode()
    )
    code, out = _run_cli(
        monkeypatch,
        tmp_path,
        ["run", "--drug", "apixaban", "--set-id", ELIQUIS_SET_ID],
        _Transport(xml_body=other),
    )
    assert code == 1
    error = out["error"]
    assert isinstance(error, dict)
    assert error["category"] == "provenance_validation_failure"
    assert out["transport_outcome"] == "FAIL"


@pytest.mark.parametrize("name", [" index.json", "index.json ", "copy-of-index.json"])
def test_an_index_is_known_by_its_content_not_its_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED, "--index-only"], _Transport()
    )
    if name.strip() != "index.json":
        folder = (
            tmp_path / "data" / "evidence" / "core" / "dailymed" / ELIQUIS_SET_ID / ELIQUIS_VERSION
        )
        (folder / name).write_bytes((folder / "index.json").read_bytes())
    _code, out = _run_cli(
        monkeypatch, tmp_path, ["verify", *PINNED, "--artifact", name], _Transport()
    )
    assert out["status"] == "verified"
    assert out["transport_outcome"] == "TRANSPORT_ONLY"


def test_verify_with_a_set_id_but_no_version_is_transport_only() -> None:
    assert (
        outcome_for_result("verify", "verified", set_id_pinned=True, version_pinned=False)
        is TransportOutcome.TRANSPORT_ONLY
    )


def test_a_run_without_a_set_id_delivers_nothing_and_is_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # With no set_id the core never picks a document, so a swapped body is never
    # even downloaded: the term matches two candidates and nothing is delivered.
    code, out = _run_cli(monkeypatch, tmp_path, ["run", "--drug", "apixaban"], _Transport())
    assert out["status"] == "ambiguous"
    assert out["transport_outcome"] == "FAIL"
    assert code == 2
