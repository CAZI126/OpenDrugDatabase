"""Whole bundles and indexes rebuild their FDA half and compare all of it (#30).

Before #30 the FDA half of a whole bundle (``regulatory_sources``) and of an
index (``regulatory_index``) was taken as given and only checked row by row, so
a forged key, a dropped row, a duplicated source or an edited archive record
still verified. Each test here makes one such forgery and expects it to fail.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline
from tests.core.test_drugsfda import archive_bytes, preserve_fixture_archive, spl_with_application

FORGERY = pytest.mark.xfail(
    strict=True, reason="#30: the FDA half of a whole bundle or index is not rebuilt yet"
)


def _core(tmp_path: Path) -> Any:
    core = pipeline(tmp_path, xml_body=spl_with_application())
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    preserve_fixture_archive(core, archive_bytes())
    return core


def _bundle(core: Any, **options: Any) -> dict[str, Any]:
    return core.extract(
        ELIQUIS_SET_ID, ELIQUIS_VERSION, include_drugsfda=True, offline=True, **options
    ).payload


def _index(core: Any) -> dict[str, Any]:
    return _bundle(core, index_only=True)


def _failed(core: Any, payload: dict[str, Any]) -> list[str]:
    report = core.verify(payload)
    assert report.ok is False
    return [check.name for check in report.checks if not check.ok]


# Real bundles and indexes stay VERIFIED.


def test_a_real_bundle_with_its_fda_half_verifies(tmp_path: Path) -> None:
    core = _core(tmp_path)
    assert core.verify(_bundle(core)).ok is True


def test_a_real_bundle_filtered_to_one_application_verifies(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core, application_numbers=("NDA202155",))
    assert [s["application_number"] for s in payload["regulatory_sources"]] == ["NDA202155"]
    assert core.verify(payload).ok is True


def test_a_real_bundle_whose_filter_matched_nothing_verifies(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core, application_numbers=("ANDA000001",))
    assert payload["regulatory_sources"] == []
    assert core.verify(payload).ok is True


def test_a_real_index_with_its_fda_half_verifies(tmp_path: Path) -> None:
    core = _core(tmp_path)
    assert core.verify(_index(core)).ok is True


def test_a_real_index_without_fda_verifies(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = core.extract(
        ELIQUIS_SET_ID, ELIQUIS_VERSION, index_only=True, offline=True
    ).payload
    assert core.verify(payload).ok is True


# Forged bundles.


@FORGERY
def test_an_unknown_key_added_to_a_source_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    payload["regulatory_sources"][0]["note"] = "FDA approved this for children"
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_a_dropped_fda_row_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    rows = payload["regulatory_sources"][0]["link"]["fda_evidence"]["rows"]
    del rows[-1]
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_a_duplicated_source_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    sources = payload["regulatory_sources"]
    sources.append(copy.deepcopy(sources[0]))
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_link_key_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    payload["regulatory_sources"][0]["link"]["key"] = "product_name"
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_archive_record_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    payload["regulatory_sources"][0]["archive"]["data_last_updated"] = "December 1st, 2026"
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_fda_fact_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    payload["regulatory_sources"][0]["fda_record"]["sponsor_name"] = "SOMEONE ELSE"
    assert "bundle_fields" in _failed(core, payload)


def test_sources_naming_two_archives_fail(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _bundle(core)
    sources = payload["regulatory_sources"]
    other = copy.deepcopy(sources[0])
    other["archive"]["raw_path"] = "raw/drugsfda/elsewhere/drugsatfda.zip"
    sources.append(other)
    assert core.verify(payload).ok is False


# Forged indexes.


@FORGERY
def test_an_unknown_key_added_to_the_index_fda_part_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _index(core)
    payload["regulatory_index"]["approval_status"] = "APPROVED"
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_row_count_in_the_index_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _index(core)
    payload["regulatory_index"]["matching_row_counts"]["NDA202155"]["Products.txt"] = 7
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_table_list_in_the_index_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _index(core)
    payload["regulatory_index"]["available_tables"].remove("Submissions.txt")
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_archive_digest_in_the_index_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _index(core)
    payload["regulatory_index"]["archive_sha256"] = "0" * 64
    assert "bundle_fields" in _failed(core, payload)


@FORGERY
def test_an_edited_fda_completeness_in_the_index_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _index(core)
    payload["completeness"]["regulatory_index"] = "PARTIAL"
    assert "bundle_fields" in _failed(core, payload)
