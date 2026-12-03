"""PBI #23 review: a slice dressed as another kind, and fields added to whole bundles and indexes."""

import copy

import pytest
from odd.constants import CORE_EVIDENCE_SCHEMA_VERSION
from odd.core.selective import CORE_INDEX_SCHEMA_VERSION
from tests.core.test_slice_reverify import present_code, fda_slice
from tests.core.test_selective import prepared, slice_of, index_of

def rep(r): return [(c.name, c.ok) for c in r.checks]

def whole(core, p):
    return core.extract(p["request"]["set_id"], p["request"]["source_version"], offline=True, write=False).payload

def test_slice_disguised_as_whole(tmp_path):
    core = prepared(tmp_path); p = slice_of(core, (present_code(core),))
    q = copy.deepcopy(p)
    q["schema_version"] = CORE_EVIDENCE_SCHEMA_VERSION
    q["sections"] = q.pop("label_evidence"); q.pop("request")
    q["extraction"] = q.pop("completeness")
    q["sections"][0]["text_marked"] = "INVENTED safe in pregnancy"
    q["sections"][0]["tables"] = [{"fake": 1}]
    r = core.verify(q); print("disguise", r.ok, rep(r)); assert r.ok is False

def test_whole_plus_fake_field(tmp_path):
    core = prepared(tmp_path); p = slice_of(core, ())
    w = copy.deepcopy(whole(core, p)); print(sorted(w))
    assert core.verify(w).ok
    w["sections"][0]["text_marked"] = "INVENTED"
    r = core.verify(w); print("wholefake", r.ok, rep(r)); assert r.ok is False

def test_whole_with_label_evidence(tmp_path):
    core = prepared(tmp_path); p = slice_of(core, ())
    w = copy.deepcopy(whole(core, p)); w["label_evidence"] = []
    r = core.verify(w); print("whole+le", r.ok, rep(r)); assert r.ok is False

def test_index_as_whole(tmp_path):
    core = prepared(tmp_path); i = copy.deepcopy(index_of(core))
    i["schema_version"] = CORE_EVIDENCE_SCHEMA_VERSION
    r = core.verify(i); print("idx->whole", r.ok, rep(r)); assert r.ok is False

def test_index_fake_field(tmp_path):
    core = prepared(tmp_path); i = copy.deepcopy(index_of(core))
    assert core.verify(i).ok
    i["sections"][0]["text_marked"] = "INVENTED"
    r = core.verify(i); print("idxfake", r.ok, rep(r)); assert r.ok is False

def test_slice_schema_whole_keep_request_none(tmp_path):
    core = prepared(tmp_path); p = slice_of(core, (present_code(core),))
    p["schema_version"] = CORE_EVIDENCE_SCHEMA_VERSION; p["request"] = None
    p["label_evidence"][0]["text_marked"] = "X"
    r = core.verify(p); print("req None", r.ok, rep(r)); assert r.ok is False

def test_genuine_still_ok(tmp_path, monkeypatch):
    core, p = fda_slice(tmp_path, monkeypatch); assert core.verify(p).ok
    core2 = prepared(tmp_path / "b"); assert core2.verify(slice_of(core2, (present_code(core2),))).ok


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
