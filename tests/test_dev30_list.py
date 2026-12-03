"""PBI #6: the Dev list is loadable, complete, and carries its source and licence."""

from odd.utilization import available_utilization_lists, load_utilization_list


def test_dev30_list_loads_with_contiguous_ranks_and_source_ranks() -> None:
    value = load_utilization_list("us-dev30-2024")

    assert len(value.entries) == 30
    assert [entry.rank for entry in value.entries] == list(range(1, 31))
    assert all(
        (entry.source_row_identifier or "").startswith("clincalc-top300-2024-rank-")
        for entry in value.entries
    )
    assert "CC BY-SA 4.0" in value.license_or_terms_status


def test_dev30_list_holds_no_gold_ingredient() -> None:
    gold = {
        "atorvastatin", "metformin", "levothyroxine", "lisinopril", "amlodipine",
        "metoprolol", "albuterol", "losartan", "gabapentin", "omeprazole", "apixaban",
    }
    names = {entry.ingredient_name for entry in load_utilization_list("us-dev30-2024").entries}

    assert not names & gold


def test_both_built_in_lists_are_available() -> None:
    ids = {value.utilization_list_id for value in available_utilization_lists()}

    assert {"us-top10-2023", "us-dev30-2024"} <= ids
