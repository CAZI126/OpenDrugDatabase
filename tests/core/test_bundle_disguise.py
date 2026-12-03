"""PBI #23 review: a slice dressed as another kind, and fields added to bundles and indexes."""

import copy

import pytest

from odd.constants import CORE_EVIDENCE_SCHEMA_VERSION
from tests.core.test_selective import index_of, prepared, slice_of
from tests.core.test_slice_reverify import fda_slice, present_code


def test_a_slice_disguised_as_a_whole_bundle_fails(tmp_path):
    core = prepared(tmp_path)
    q = copy.deepcopy(slice_of(core, (present_code(core),)))
    q["schema_version"] = CORE_EVIDENCE_SCHEMA_VERSION
    q["sections"] = q.pop("label_evidence")
    q.pop("request")
    q["extraction"] = q.pop("completeness")
    q["sections"][0]["text_marked"] = "INVENTED safe in pregnancy"
    q["sections"][0]["tables"] = [{"fake": 1}]

    assert core.verify(q).ok is False


def test_a_field_added_to_a_whole_bundle_passage_fails(tmp_path):
    core = prepared(tmp_path)
    w = _whole(core)
    assert core.verify(w).ok
    w["sections"][0]["text_marked"] = "INVENTED"

    assert core.verify(w).ok is False


def test_a_whole_bundle_carrying_label_evidence_fails(tmp_path):
    core = prepared(tmp_path)
    w = _whole(core)
    w["label_evidence"] = []

    assert core.verify(w).ok is False


def test_an_index_renamed_to_a_whole_bundle_fails(tmp_path):
    core = prepared(tmp_path)
    i = copy.deepcopy(index_of(core))
    i["schema_version"] = CORE_EVIDENCE_SCHEMA_VERSION

    assert core.verify(i).ok is False


def test_a_field_added_to_an_index_entry_fails(tmp_path):
    core = prepared(tmp_path)
    i = copy.deepcopy(index_of(core))
    assert core.verify(i).ok
    i["sections"][0]["text_marked"] = "INVENTED"

    assert core.verify(i).ok is False


def test_a_slice_with_no_request_under_another_kind_fails(tmp_path):
    core = prepared(tmp_path)
    p = slice_of(core, (present_code(core),))
    p["schema_version"] = CORE_EVIDENCE_SCHEMA_VERSION
    p["request"] = None
    p["label_evidence"][0]["text_marked"] = "X"

    assert core.verify(p).ok is False


def test_genuine_slices_still_verify(tmp_path, monkeypatch):
    core, payload = fda_slice(tmp_path, monkeypatch)
    assert core.verify(payload).ok
    other = prepared(tmp_path / "b")
    assert other.verify(slice_of(other, (present_code(other),))).ok

def _whole(core):
    p = slice_of(core, ())
    return copy.deepcopy(
        core.extract(p["request"]["set_id"], p["request"]["source_version"],
                     offline=True, write=False).payload
    )


def _count(q, key):
    for block in ("extraction", "completeness"):
        if isinstance(q.get(block), dict) and key in q[block]:
            q[block][key] = len(q["sections"])


@pytest.mark.parametrize("kind", ["whole", "index"])
@pytest.mark.parametrize(
    "edit",
    [
        lambda q: q["sections"].pop(),
        lambda q: q["sections"].append(copy.deepcopy(q["sections"][0])),
        lambda q: q["sections"].reverse(),
    ],
)
def test_passages_cannot_be_dropped_repeated_or_reordered(tmp_path, kind, edit):
    core = prepared(tmp_path)
    q = _whole(core) if kind == "whole" else copy.deepcopy(index_of(core))
    edit(q)
    _count(q, "returned_section_count" if kind == "whole" else "section_count")

    assert core.verify(q).ok is False


def test_byte_decided_fields_of_a_whole_bundle_are_checked(tmp_path):
    core = prepared(tmp_path)
    q = _whole(core)
    q["label_source"]["publisher"] = "someone else"
    assert core.verify(q).ok is False
    q = _whole(core)
    q["drug"]["brand_names"] = ["Invented"]
    assert core.verify(q).ok is False


def test_byte_decided_fields_of_an_index_are_checked(tmp_path):
    core = prepared(tmp_path)
    q = copy.deepcopy(index_of(core))
    q["document"]["document_title"] = "Invented"

    assert core.verify(q).ok is False


def test_the_term_asked_for_is_a_record_of_the_request_not_of_the_bytes(tmp_path):
    # Documented limit: bytes cannot say what someone searched for.
    core = prepared(tmp_path)
    q = _whole(core)
    q["drug"]["requested_term"] = "something else"

    assert core.verify(q).ok is True
