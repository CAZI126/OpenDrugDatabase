"""Audit D8: source versions are not compared across different labels.

DailyMed numbers versions per set_id. Version 4 of one label is not newer than
version 3 of another label from a different labeler. When the top candidates
come from different set_ids, the selection is left for manual review.
"""

from __future__ import annotations

from dataclasses import replace

from odd.connectors.dailymed import batch_selection
from odd.connectors.dailymed.batch_selection import classify_and_select_candidates
from odd.constants import BATCH_SELECTION_RULE_VERSION
from odd.models import CandidateClassification, CandidateLookup, DailyMedCandidate, SelectionStatus
from odd.provenance.canonical import canonical_json_bytes
from odd.utilization import ingredient_identity, load_utilization_list
from tests.connectors.test_dailymed_batch_selection import _selection
from tests.odd_support import FixedClock

OTHER_LABEL = "22222222-2222-4222-8222-222222222221"
LABEL = "22222222-2222-4222-8222-222222222222"


def _metformin_lookup(*, same_label: bool, reverse: bool = False) -> CandidateLookup:
    """The two metformin fixture candidates (versions 3 and 4 of one label).

    With ``same_label=False`` version 3 is moved to its own set_id, so the two
    candidates come from different labels.
    """

    base = _selection("metformin")
    candidates = []
    for item in sorted(base.candidates, key=lambda c: c.source_version or ""):
        metadata = dict(item.raw_metadata)
        if not same_label and metadata["spl_version"] == "3":
            metadata["setid"] = OTHER_LABEL
            metadata["labeler"] = "Validation Manufacturer B"
        candidates.append(
            DailyMedCandidate(
                set_id=str(metadata["setid"]),
                source_version=str(metadata["spl_version"]),
                title=str(metadata["title"]),
                published_date=str(metadata["published_date"]),
                metadata=metadata,
            )
        )
    if reverse:
        candidates.reverse()
    payload = {"data": [candidate.metadata for candidate in candidates]}
    return CandidateLookup(
        candidates=tuple(candidates),
        source_url="https://dailymed.example/metformin",
        retrieved_at=FixedClock()(),
        raw_body=canonical_json_bytes(payload),
        payload=payload,
    )


def _decide(lookup: CandidateLookup):
    entries = {entry.ingredient_name: entry for entry in load_utilization_list().entries}
    return classify_and_select_candidates(
        lookup,
        ingredient_identity(entries["metformin"]),
        utilization_list_id="us-top10-2023",
    )


def test_two_labels_are_not_ranked_by_their_version_numbers() -> None:
    decision = _decide(_metformin_lookup(same_label=False))

    assert {item.set_id for item in decision.candidates} == {OTHER_LABEL, LABEL}
    assert decision.selection_status is SelectionStatus.MULTIPLE_EQUIVALENT_CANDIDATES
    assert decision.selected_set_id is None
    assert decision.selected_source_version is None
    assert decision.manual_review_required is True
    assert "set_id" in decision.selection_reason


def test_the_answer_does_not_depend_on_response_order() -> None:
    first = _decide(_metformin_lookup(same_label=False))
    second = _decide(_metformin_lookup(same_label=False, reverse=True))

    assert first.selection_status is second.selection_status
    assert first.selection_status is SelectionStatus.MULTIPLE_EQUIVALENT_CANDIDATES


def test_two_versions_of_one_label_still_pick_the_higher_version() -> None:
    decision = _decide(_metformin_lookup(same_label=True))

    assert decision.selection_status is SelectionStatus.SELECTED
    assert decision.selected_set_id == LABEL
    assert decision.selected_source_version == "4"


def test_an_exact_name_match_still_wins_over_another_label() -> None:
    """The exact-name class is compared across labels; only versions are not."""

    lookup = _metformin_lookup(same_label=False)
    first, second = lookup.candidates
    # Version 4 names its ingredient in full-width letters: a normalized match only.
    renamed = dict(second.metadata, active_ingredients=["ＭＥＴＦＯＲＭＩＮ"])
    lookup = replace(lookup, candidates=(first, replace(second, metadata=renamed)))

    decision = _decide(lookup)

    assert decision.selection_status is SelectionStatus.SELECTED
    assert decision.selected_set_id == first.set_id
    assert decision.selected_source_version == "3"


def test_the_fixture_holds_two_versions_of_one_metformin_label() -> None:
    decision = _selection("metformin")

    assert {item.set_id for item in decision.candidates} == {LABEL}
    assert decision.selection_status is SelectionStatus.SELECTED
    assert decision.selected_source_version == "4"


def test_the_rule_version_and_wording_record_the_change() -> None:
    assert BATCH_SELECTION_RULE_VERSION == "dailymed-top10-validation-selection/3.0.0"
    joined = " ".join(batch_selection.SELECTION_RULES)
    assert "within one set_id, then higher numeric source version" in joined
    assert "not compared across labels" in joined


def _lookup(rows: list[tuple[str, str]]) -> CandidateLookup:
    """Metformin candidates built from the fixture's version 4, one per (set_id, version)."""

    template = next(
        item for item in _selection("metformin").candidates if item.source_version == "4"
    )
    candidates = []
    for set_id, version in rows:
        metadata = dict(template.raw_metadata, setid=set_id, spl_version=version)
        candidates.append(
            DailyMedCandidate(
                set_id=set_id,
                source_version=version,
                title=str(metadata["title"]),
                published_date=str(metadata["published_date"]),
                metadata=metadata,
            )
        )
    payload = {"data": [candidate.metadata for candidate in candidates]}
    return CandidateLookup(
        candidates=tuple(candidates),
        source_url="https://dailymed.example/metformin",
        retrieved_at=FixedClock()(),
        raw_body=canonical_json_bytes(payload),
        payload=payload,
    )


def test_candidates_without_a_set_id_are_reported_as_different_labels() -> None:
    decision = _decide(_lookup([("", "3"), ("", "4")]))

    assert decision.selection_status is SelectionStatus.MULTIPLE_EQUIVALENT_CANDIDATES
    assert decision.selected_source_version is None
    assert "different set_ids" in decision.selection_reason


def test_spaces_around_a_set_id_do_not_split_one_label() -> None:
    decision = _decide(_lookup([(LABEL + " ", "3"), (LABEL, "4")]))

    assert decision.selection_status is SelectionStatus.SELECTED
    assert decision.selected_source_version == "4"


def test_only_the_newest_version_of_each_label_goes_to_review() -> None:
    decision = _decide(_lookup([(LABEL, "1"), (LABEL, "2"), (OTHER_LABEL, "1")]))

    assert decision.selection_status is SelectionStatus.MULTIPLE_EQUIVALENT_CANDIDATES
    assert decision.selection_reason.startswith("2 top-ranked candidates")
    flagged = [
        item
        for item in decision.candidates
        if CandidateClassification.AMBIGUOUS in item.classifications
    ]
    assert {(item.set_id, item.source_version) for item in flagged} == {
        (LABEL, "2"),
        (OTHER_LABEL, "1"),
    }
    assert {item.rejection_reasons[-1] for item in flagged} == {
        "top-ranked candidate from a different set_id than another; "
        "a reviewer chooses the validation label"
    }


def test_the_reason_does_not_depend_on_response_order() -> None:
    first = _decide(_metformin_lookup(same_label=False))
    second = _decide(_metformin_lookup(same_label=False, reverse=True))

    assert first.selection_reason == second.selection_reason


def test_a_tie_inside_one_label_still_asks_for_review() -> None:
    decision = _decide(_lookup([(LABEL, "04"), (LABEL, "4")]))

    assert decision.selection_status is SelectionStatus.AMBIGUOUS_REQUIRES_REVIEW
    assert "remained equal" in decision.selection_reason


def test_a_spaced_spelling_of_one_set_id_is_not_selected_by_sort_order() -> None:
    decision = _decide(_lookup([(" " + LABEL.upper() + " ", "4"), (LABEL, "4")]))

    assert decision.selection_status is SelectionStatus.AMBIGUOUS_REQUIRES_REVIEW
    assert decision.selected_set_id is None
