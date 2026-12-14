"""Audit D8 (ODD-005 part): enrichment does not compare versions across labels.

DailyMed numbers source versions per set_id. When the eligible candidates come
from different labels, ODD-005 leaves the choice to a reviewer, as ODD-004
3.0.0 does, instead of selecting the higher version number.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace

import pytest

from odd.constants import ENRICHMENT_SELECTION_RULE_VERSION
from odd.enrichment import service as enrichment_service
from odd.enrichment.decision import revise_selection
from odd.enrichment.extractor import CandidateEvidenceExtractor
from odd.errors import EnrichmentArtifactConflict
from odd.models import SelectionStatus
from odd.models.enrichment import EnrichmentCompleteness, EnrichmentRunStatus
from odd.provenance.hashing import sha256_file
from tests.enrichment.test_enrichment_execution import _budget
from tests.enrichment.test_evidence_extraction import _candidate, _complete_assertions
from tests.odd005_support import odd005_service


def _decide(*candidates):
    extractor = CandidateEvidenceExtractor()
    assertions = tuple(
        assertion
        for candidate in candidates
        for assertion in _complete_assertions(extractor, candidate)
    )
    return revise_selection(tuple(candidates), assertions)


def test_two_labels_are_left_for_review() -> None:
    newer = _candidate("atorvastatin", suffix=1, version="2")
    other_label = _candidate("atorvastatin", suffix=2, version="1")

    result = _decide(newer, other_label)

    assert result.selection_status is SelectionStatus.MANUAL_REVIEW_REQUIRED
    assert result.completeness is EnrichmentCompleteness.COMPLETE
    assert result.selected_candidate is None
    assert result.manual_review_required is True
    assert "different set_ids" in result.reason


def test_the_answer_does_not_depend_on_candidate_order() -> None:
    newer = _candidate("atorvastatin", suffix=1, version="2")
    other_label = _candidate("atorvastatin", suffix=2, version="1")

    forward = _decide(newer, other_label)
    reverse = _decide(other_label, newer)

    assert forward.selection_status is reverse.selection_status
    assert forward.reason == reverse.reason
    assert forward.selected_candidate is None


def test_two_versions_of_one_label_still_pick_the_higher_version() -> None:
    newer = _candidate("atorvastatin", suffix=1, version="2")
    older = replace(_candidate("atorvastatin", suffix=2, version="1"), set_id=newer.set_id)

    result = _decide(older, newer)

    assert result.selection_status is SelectionStatus.SELECTED
    assert result.selected_candidate == newer


def test_spaces_and_case_around_a_set_id_do_not_split_one_label() -> None:
    newer = _candidate("atorvastatin", suffix=1, version="2")
    spaced = " " + (newer.set_id or "").upper() + " "
    older = replace(_candidate("atorvastatin", suffix=2, version="1"), set_id=spaced)

    result = _decide(older, newer)

    assert result.selection_status is SelectionStatus.SELECTED
    assert result.selected_candidate == newer


def test_the_rule_version_records_the_change() -> None:
    assert ENRICHMENT_SELECTION_RULE_VERSION == "dailymed-top10-enriched-selection/2.0.0"


OLD_RULE = "dailymed-top10-enriched-selection/1.0.0"


def _old_rule_run(tmp_path, monkeypatch, *, ranks, budget):
    application, transport, parent_run_id = odd005_service(tmp_path)
    monkeypatch.setattr(enrichment_service, "ENRICHMENT_SELECTION_RULE_VERSION", OLD_RULE)
    run, _items = application.enrichment_new_observation(
        parent_run_id,
        ranks=ranks,
        parent_database_sha256=sha256_file(application.repository.path),
    )
    application.enrichment_execute(run.enrichment_run_id, budget=budget, allow_tier2=False)
    monkeypatch.undo()
    return application, transport, run


def test_a_run_started_under_the_old_rule_is_not_resumed_under_the_new_one(
    tmp_path, monkeypatch
) -> None:
    application, transport, run = _old_rule_run(
        tmp_path, monkeypatch, ranks=(1, 2), budget=_budget(max_requests=1, retry_limit=0)
    )
    partial, _items = application.enrichment_status(run.enrichment_run_id)
    assert partial.status is EnrichmentRunStatus.PARTIAL_BUDGET
    assert partial.selection_rule_version == OLD_RULE
    requests = len(transport.requests)
    database = _dump(application.repository.path)
    files = sorted(str(path) for path in tmp_path.rglob("*") if path.is_file())

    with pytest.raises(EnrichmentArtifactConflict, match="new observation") as refused:
        application.enrichment_execute(
            run.enrichment_run_id,
            budget=_budget(max_requests=1, retry_limit=0),
            allow_tier2=True,
        )

    after, _items = application.enrichment_status(run.enrichment_run_id)
    assert len(transport.requests) == requests
    assert after.status is EnrichmentRunStatus.PARTIAL_BUDGET
    assert _dump(application.repository.path) == database
    assert sorted(str(path) for path in tmp_path.rglob("*") if path.is_file()) == files
    assert refused.value.details == {
        "run_selection_rule_version": OLD_RULE,
        "current_selection_rule_version": ENRICHMENT_SELECTION_RULE_VERSION,
    }


def _dump(path) -> list[str]:
    connection = sqlite3.connect(path)
    try:
        return list(connection.iterdump())
    finally:
        connection.close()


def test_a_finished_old_rule_run_still_returns_its_report(tmp_path, monkeypatch) -> None:
    application, transport, run = _old_rule_run(
        tmp_path, monkeypatch, ranks=(1,), budget=_budget()
    )
    first = application.enrichment_report(run.enrichment_run_id)
    requests = len(transport.requests)

    repeated = application.enrichment_execute(
        run.enrichment_run_id, budget=_budget(), allow_tier2=False
    )

    assert len(transport.requests) == requests
    assert repeated.canonical_sha256 == first.canonical_sha256
