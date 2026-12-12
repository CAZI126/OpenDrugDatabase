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
from odd.models import CandidateLookup, DailyMedCandidate, SelectionStatus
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
