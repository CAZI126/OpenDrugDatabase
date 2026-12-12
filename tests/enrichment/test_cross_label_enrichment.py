"""Audit D8 (ODD-005 part): enrichment does not compare versions across labels.

DailyMed numbers source versions per set_id. When the eligible candidates come
from different labels, ODD-005 leaves the choice to a reviewer, as ODD-004
3.0.0 does, instead of selecting the higher version number.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from odd.constants import ENRICHMENT_SELECTION_RULE_VERSION
from odd.enrichment.decision import revise_selection
from odd.enrichment.extractor import CandidateEvidenceExtractor
from odd.models import SelectionStatus
from odd.models.enrichment import EnrichmentCompleteness
from tests.enrichment.test_evidence_extraction import _candidate, _complete_assertions

XFAIL = pytest.mark.xfail(
    strict=True,
    reason="audit D8: ODD-005 still ranks versions across labels",
)


def _decide(*candidates):
    extractor = CandidateEvidenceExtractor()
    assertions = tuple(
        assertion
        for candidate in candidates
        for assertion in _complete_assertions(extractor, candidate)
    )
    return revise_selection(tuple(candidates), assertions)


@XFAIL
def test_two_labels_are_left_for_review() -> None:
    newer = _candidate("atorvastatin", suffix=1, version="2")
    other_label = _candidate("atorvastatin", suffix=2, version="1")

    result = _decide(newer, other_label)

    assert result.selection_status is SelectionStatus.MANUAL_REVIEW_REQUIRED
    assert result.completeness is EnrichmentCompleteness.COMPLETE
    assert result.selected_candidate is None
    assert result.manual_review_required is True
    assert "different set_ids" in result.reason


@XFAIL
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


@XFAIL
def test_the_rule_version_records_the_change() -> None:
    assert ENRICHMENT_SELECTION_RULE_VERSION == "dailymed-top10-enriched-selection/2.0.0"
