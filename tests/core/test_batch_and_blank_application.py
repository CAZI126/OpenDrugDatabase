"""Audit #54 K6, K7 and K11: batch isolation, offline re-checks, blank filters.

K6: ``batch --verify-only --include-drugsfda`` promised no network but asked the
FDA archive for a fresh copy. K7: a blank application number became an empty
filter and dropped every FDA row. K11: two versions of one set id collapsed into
one row, and an error that is not an ODDError stopped the whole batch.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from odd.core.batch import ERROR, ManifestEntry, run_batch
from odd.core.cli import main as cli_main
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline
from tests.core.test_drugsfda import (
    archive_bytes,
    preserve_fixture_archive,
    spl_with_application,
)
from tests.mcp.test_tools import code_present, tools

ABSENT_SET_ID = "00000000-0000-4000-8000-000000000000"


def _no_network(*_args: object, **_kwargs: object) -> object:
    raise AssertionError("verify-only must not reach the FDA archive")


def _prepared(tmp_path: Path) -> Any:
    core = pipeline(tmp_path, xml_body=spl_with_application())
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    return core


@pytest.mark.xfail(reason="#54 K6: verify-only asks for a fresh FDA archive", strict=True)
def test_verify_only_with_drugsfda_reaches_nothing_off_this_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _prepared(tmp_path)
    calls: list[str] = []

    def no_network(*_args: object, **_kwargs: object) -> object:
        calls.append("resolve_download")
        return _no_network()

    monkeypatch.setattr("odd.core.pipeline.resolve_download", no_network)
    report = run_batch(core, [ELIQUIS_SET_ID], verify_only=True, include_drugsfda=True)

    assert calls == []
    assert report["items"][0]["status"] != ERROR


@pytest.mark.xfail(reason="#54 K6: verify-only asks for a fresh FDA archive", strict=True)
def test_verify_only_with_drugsfda_cites_an_archive_already_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _prepared(tmp_path)
    preserve_fixture_archive(core, archive_bytes())
    monkeypatch.setattr("odd.core.pipeline.resolve_download", _no_network)

    report = run_batch(core, [ELIQUIS_SET_ID], verify_only=True, include_drugsfda=True)

    assert report["items"][0]["status"] != ERROR


@pytest.mark.xfail(
    reason="#54 K11: a second version of the same set id is dropped as a duplicate",
    strict=True,
)
def test_two_versions_of_one_set_id_are_two_rows(tmp_path: Path) -> None:
    core = _prepared(tmp_path)

    report = run_batch(
        core,
        [
            ManifestEntry(set_id=ELIQUIS_SET_ID, source_version=ELIQUIS_VERSION),
            ManifestEntry(set_id=ELIQUIS_SET_ID, source_version="29"),
        ],
        verify_only=True,
    )

    assert report["total"] == 2
    assert report["duplicates_ignored"] == 0
    assert [item["requested_source_version"] for item in report["items"]] == [
        ELIQUIS_VERSION,
        "29",
    ]


def test_the_same_version_twice_is_still_one_row(tmp_path: Path) -> None:
    core = _prepared(tmp_path)
    entry = ManifestEntry(set_id=ELIQUIS_SET_ID, source_version=ELIQUIS_VERSION)

    report = run_batch(core, [entry, entry], verify_only=True)

    assert report["total"] == 1
    assert report["duplicates_ignored"] == 1


@pytest.mark.xfail(
    reason="#54 K11: an error that is not an ODDError stops the whole batch", strict=True
)
def test_an_unexpected_error_costs_only_its_own_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _prepared(tmp_path)

    def unreadable(*_args: object, **_kwargs: object) -> object:
        raise OSError("preserved file unreadable")

    monkeypatch.setattr(type(core), "extract", unreadable)
    report = run_batch(core, [ELIQUIS_SET_ID, ABSENT_SET_ID], verify_only=True)

    assert report["total"] == 2
    first, second = report["items"]
    assert first["status"] == ERROR
    assert "preserved file unreadable" in first["error"]
    assert second["set_id"] == ABSENT_SET_ID


BLANK = pytest.mark.xfail(
    reason="#54 K7: a blank application number drops every FDA row", strict=True
)


@BLANK
@pytest.mark.parametrize("blank", [" ", ""])
def test_extract_refuses_a_blank_application_number(tmp_path: Path, blank: str) -> None:
    core = _prepared(tmp_path)
    with pytest.raises(ValueError, match="application number"):
        core.extract(
            ELIQUIS_SET_ID,
            ELIQUIS_VERSION,
            include_drugsfda=True,
            application_numbers=(blank,),
            offline=True,
            write=False,
        )


@BLANK
def test_the_cli_refuses_a_blank_application_number(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli_main(
            [
                "extract",
                "--set-id",
                ELIQUIS_SET_ID,
                "--include-drugsfda",
                "--application-number",
                "  ",
                "--data-dir",
                str(tmp_path / "data"),
            ]
        )
    assert exit_info.value.code == 2


@BLANK
def test_mcp_reads_a_blank_application_number_as_none_named(tmp_path: Path) -> None:
    surface = tools(tmp_path, with_application=True)
    preserve_fixture_archive(surface.pipeline, archive_bytes())
    code = code_present(surface)

    blank = surface.get_evidence_slice(ELIQUIS_SET_ID, [code], "   ")
    unnamed = surface.get_evidence_slice(ELIQUIS_SET_ID, [code])

    assert blank == unnamed
