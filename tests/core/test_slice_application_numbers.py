"""Every application number a slice is asked for gets an answer (audit D5).

A requested section code that the label does not carry is reported as
``NOT_FOUND``. A requested application number that the label does not state
used to vanish from ``completeness.requested_application_numbers`` without a
word, so a caller could not tell "not in this label" from "never asked".

Such a number now reads ``NOT_IN_LABEL``. That is a different answer from the
FDA archive's ``NOT_FOUND`` (the archive was read and states no such
application): ODD links only the numbers the label itself states, so the
archive is never consulted for a number the label does not state.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.core import selective
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, pipeline
from tests.core.test_drugsfda import archive_bytes, install_fixture_archive, spl_with_application
from tests.core.test_selective import index_of, prepared, slice_of

IN_LABEL = "NDA202155"
NOT_IN_LABEL = "NDA000001"


def a_present_code(core) -> str:
    return next(
        entry["section_code"]
        for entry in index_of(core)["sections"]
        if entry["content_status"] == "present"
    )


def statuses(payload: dict) -> dict:
    return payload["completeness"]["requested_application_numbers"]


def test_a_number_the_label_does_not_state_reads_not_in_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)

    payload = slice_of(
        core, (), include_drugsfda=True, application_numbers=(NOT_IN_LABEL,)
    )

    assert payload["regulatory_evidence"] == []
    assert statuses(payload) == {NOT_IN_LABEL: "NOT_IN_LABEL"}


def test_each_requested_number_gets_its_own_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)

    payload = slice_of(
        core,
        (),
        include_drugsfda=True,
        application_numbers=(IN_LABEL, NOT_IN_LABEL),
    )

    assert [item["application_number"] for item in payload["regulatory_evidence"]] == [
        IN_LABEL
    ]
    assert statuses(payload) == {IN_LABEL: "EXACT", NOT_IN_LABEL: "NOT_IN_LABEL"}


def test_a_label_that_states_no_application_answers_not_in_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path)

    payload = slice_of(core, (), include_drugsfda=True, application_numbers=(IN_LABEL,))

    assert statuses(payload) == {IN_LABEL: "NOT_IN_LABEL"}


def test_without_drugsfda_a_stated_number_is_unknown_not_found(tmp_path: Path) -> None:
    """Not asking FDA is not FDA saying no; the label is still read for the number."""

    core = prepared(tmp_path, with_application=True)

    payload = slice_of(core, (), application_numbers=(IN_LABEL, NOT_IN_LABEL))

    assert payload["regulatory_evidence"] == []
    assert statuses(payload) == {IN_LABEL: "UNKNOWN", NOT_IN_LABEL: "NOT_IN_LABEL"}


def test_with_no_archive_preserved_a_stated_number_is_unknown(tmp_path: Path) -> None:
    core = prepared(tmp_path, with_application=True)

    payload = slice_of(
        core,
        (),
        include_drugsfda=True,
        offline=True,
        application_numbers=(IN_LABEL, NOT_IN_LABEL),
    )

    assert payload["regulatory_evidence"] == []
    assert statuses(payload) == {IN_LABEL: "UNKNOWN", NOT_IN_LABEL: "NOT_IN_LABEL"}


def test_a_number_asked_in_another_case_is_answered_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The match is case-blind, so the answer must not list the same number twice."""

    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)

    payload = slice_of(
        core, (), include_drugsfda=True, application_numbers=(IN_LABEL.lower(),)
    )

    assert statuses(payload) == {IN_LABEL: "EXACT"}


def test_asking_for_no_number_lists_what_the_label_states_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)

    payload = slice_of(core, (), include_drugsfda=True)

    assert statuses(payload) == {IN_LABEL: "EXACT"}


def test_a_slice_answering_not_in_label_still_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)
    code = a_present_code(core)

    payload = slice_of(
        core,
        (code,),
        include_drugsfda=True,
        application_numbers=(IN_LABEL, NOT_IN_LABEL),
    )
    report = core.verify(payload)

    assert statuses(payload)[NOT_IN_LABEL] == "NOT_IN_LABEL"
    assert report.ok is True, report.failures


def test_the_slice_version_goes_up_so_an_older_slice_reads_as_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)
    payload = slice_of(core, (a_present_code(core),), include_drugsfda=True)
    payload["schema_version"] = "odd-core-evidence-slice/1.5.0"

    report = core.verify(payload)

    assert selective.CORE_SLICE_SCHEMA_VERSION == "odd-core-evidence-slice/1.6.0"
    assert report.ok is False
    assert any(
        check.name == "slice_version" and not check.ok for check in report.checks
    )


# -- review of PR #53 --------------------------------------------------------
def test_a_stated_identifier_odd_does_not_link_is_unknown_not_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An OTC monograph ID is stated by the label even though ODD cannot link it."""

    install_fixture_archive(monkeypatch, archive_bytes())
    core = pipeline(tmp_path, xml_body=spl_with_application("M012"))
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)

    payload = slice_of(core, (), include_drugsfda=True, application_numbers=("M012",))

    assert statuses(payload) == {"M012": "UNKNOWN"}


@pytest.mark.parametrize("drugsfda", [True, False])
def test_asking_for_the_word_unknown_never_selects_the_placeholder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drugsfda: bool
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path)

    payload = slice_of(
        core, (), include_drugsfda=drugsfda, application_numbers=("UNKNOWN",)
    )

    assert payload["regulatory_evidence"] == []
    assert statuses(payload) == {"UNKNOWN": "NOT_IN_LABEL"}


def test_a_blank_request_names_nothing_and_the_slice_still_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)
    code = a_present_code(core)

    blank = slice_of(core, (code,), include_drugsfda=True, application_numbers=("  ",))
    unnamed = slice_of(core, (code,), include_drugsfda=True)

    assert blank == unnamed
    assert core.verify(blank).ok is True


def test_an_unstated_number_is_answered_in_upper_case(tmp_path: Path) -> None:
    core = prepared(tmp_path, with_application=True)

    payload = slice_of(core, (), application_numbers=("nda000001",))

    assert statuses(payload) == {"NDA000001": "NOT_IN_LABEL"}
