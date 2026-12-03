"""PBI #23: a slice is rebuilt from its request and the bytes it names, and compared whole.

Also the table definition gaps: caption footnotes, spans that are not numbers,
nested tables, footnote names that cannot collide, and a name two footnotes share.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from odd.core.tables import footnote_ids, section_layout
from odd.errors import ProvenanceValidationFailure
from odd.parsers.spl.parser import parse_document_root
from tests.core.test_drugsfda import (
    ELIQUIS_APPLICATION_ROW,
    archive_bytes,
    install_fixture_archive,
)
from tests.core.test_selective import index_of, prepared, slice_of

_HEAD = (
    '<?xml version="1.0" encoding="UTF-8"?><document xmlns="urn:hl7-org:v3"><component>'
    '<structuredBody><component><section ID="S1"><code code="34067-9"/>'
    "<title>Indications</title><text>"
)
_TAIL = "</text></section></component></structuredBody></component></document>"


def layout(body: str) -> dict:
    root = parse_document_root((_HEAD + body + _TAIL).encode("utf-8"))
    section = next(e for e in root.iter() if e.tag.endswith("}section"))
    parents = {child: parent for parent in root.iter() for child in parent}
    return section_layout(section, parents=parents, names=footnote_ids(root))


def present_code(core) -> str:
    return next(
        entry["section_code"]
        for entry in index_of(core)["sections"]
        if entry["content_status"] == "present"
    )


def checks(report) -> dict[str, bool]:
    return {check.name: check.ok for check in report.checks}


# -- tables ------------------------------------------------------------------


def test_a_caption_footnote_leaves_the_caption_and_says_where_it_was() -> None:
    table = layout(
        '<table><caption>Table 8 <footnote ID="c1">mean age 13</footnote>with T2DM'
        "</caption><tbody><tr><td>a</td></tr></tbody></table>"
    )["tables"][0]

    assert table["caption"] == "Table 8 with T2DM"
    assert table["caption_marked"] == "Table 8 [footnote: c1]with T2DM"
    assert table["footnotes"] == [
        {"id": "c1", "text": "mean age 13", "text_marked": "mean age 13",
         "row": None, "col": None, "where": "caption"}
    ]


def test_a_span_that_is_not_a_number_is_one_and_kept_as_stated() -> None:
    cells = layout(
        '<table><tbody><tr><td colspan="100%">a</td><td colspan=" 2 ">b</td>'
        '<td rowspan="0">c</td><td>d</td></tr></tbody></table>'
    )["tables"][0]["rows"][0]["cells"]

    assert [(c["colspan"], c["rowspan"]) for c in cells] == [(1, 1), (2, 1), (1, 1), (1, 1)]
    assert [c.get("spans_as_stated") for c in cells] == [
        {"colspan": "100%"}, None, {"rowspan": "0"}, None
    ]


def test_an_inner_table_owns_its_own_text_and_footnotes() -> None:
    result = layout(
        '<table><tbody><tr><td>A1<footnote ID="fa">outer</footnote><table><tbody><tr>'
        '<td>X<footnote ID="fx">inner</footnote></td></tr></tbody></table>tail</td></tr>'
        "</tbody></table>"
    )
    outer, inner = result["tables"]

    cell = outer["rows"][0]["cells"][0]
    assert cell["text"] == "A1 tail"
    assert cell["footnote_ids"] == ["fa"]
    assert "[table: 1]" in cell["text_marked"]
    assert [note["id"] for note in outer["footnotes"]] == ["fa"]
    assert [note["id"] for note in inner["footnotes"]] == ["fx"]


def test_a_footnote_outside_cells_and_caption_is_placed_on_the_table() -> None:
    table = layout(
        '<table><tbody><tr><td>a</td></tr></tbody><footnote ID="loose">n</footnote></table>'
    )["tables"][0]

    assert table["footnotes"][0]["where"] == "table"


def test_unnamed_footnotes_get_a_name_no_xml_id_can_take() -> None:
    result = layout("<paragraph>p<footnote>auto</footnote></paragraph>")

    assert "[footnote: fn:1: auto]" in result["text_marked"]


@pytest.mark.parametrize(
    "body",
    [
        '<table><tbody><tr><td>a<footnote ID="d1">one</footnote></td>'
        '<td>b<footnote ID="d1">two</footnote></td></tr></tbody></table>',
        '<paragraph>p<footnote>auto</footnote></paragraph>'
        '<table><tbody><tr><td>c<footnote ID="fn:1">stated</footnote></td></tr></tbody></table>',
    ],
)
def test_a_name_two_footnotes_share_is_refused(body: str) -> None:
    with pytest.raises(ProvenanceValidationFailure, match="duplicate footnote name"):
        layout(body)


# -- slices are rebuilt and compared whole -----------------------------------


def test_a_genuine_slice_rebuilds_identically(tmp_path: Path) -> None:
    core = prepared(tmp_path)
    report = core.verify(slice_of(core, (present_code(core),)))

    assert report.ok is True
    assert checks(report)["slice_recomputed"] is True


@pytest.mark.parametrize(
    "tamper",
    [
        lambda p: p["label_evidence"][0].__setitem__("text_marked", "invented"),
        lambda p: p["label_evidence"][0]["tables"].append({"table_index": 0, "rows": []}),
        lambda p: p["label_evidence"][0].__setitem__("safe_in_pregnancy", True),
        lambda p: p["label_source"].__setitem__("publisher", "someone else"),
        lambda p: p["completeness"].__setitem__("returned_section_count", 9),
        lambda p: p["label_evidence"].append(copy.deepcopy(p["label_evidence"][0])),
    ],
)
def test_any_change_anywhere_fails(tmp_path: Path, tamper) -> None:
    core = prepared(tmp_path)
    payload = slice_of(core, (present_code(core),))
    before = copy.deepcopy(payload)
    tamper(payload)
    assert payload != before

    report = core.verify(payload)

    assert report.ok is False
    assert checks(report)["slice_recomputed"] is False


@pytest.mark.parametrize(
    "key, value",
    [
        ("schema_version", "odd-core-evidence-slice/1.3.0"),
        ("markup_version", None),
        ("tables_schema_version", "odd-section-tables/1.1.0"),
    ],
)
def test_another_version_is_unverifiable_not_passed(tmp_path: Path, key, value) -> None:
    core = prepared(tmp_path)
    payload = slice_of(core, (present_code(core),))
    if value is None:
        payload.pop(key)
    else:
        payload[key] = value

    report = core.verify(payload)

    assert report.ok is False
    version = next(check for check in report.checks if check.name == "slice_version")
    assert version.message.startswith("unverifiable_version:")


def test_a_request_naming_another_document_fails(tmp_path: Path) -> None:
    core = prepared(tmp_path)
    payload = slice_of(core, (present_code(core),))
    payload["request"]["set_id"] = "00000000-0000-0000-0000-000000000000"

    report = core.verify(payload)

    assert report.ok is False
    assert checks(report)["slice_request"] is False


# -- the FDA half -------------------------------------------------------------


def fda_slice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, numbers=("NDA202155",)):
    install_fixture_archive(monkeypatch, archive_bytes())
    core = prepared(tmp_path, with_application=True)
    payload = slice_of(core, (), include_drugsfda=True, application_numbers=numbers)
    return core, payload


def test_an_fda_slice_names_its_archive_apart_from_its_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = fda_slice(tmp_path, monkeypatch)

    named = payload["completeness"]["regulatory_archive"]
    assert named == {
        "raw_path": payload["regulatory_evidence"][0]["archive"]["raw_path"],
        "raw_sha256": payload["regulatory_evidence"][0]["archive"]["raw_sha256"],
    }
    assert core.verify(payload).ok is True


def test_an_fda_slice_with_no_matching_row_still_names_and_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = fda_slice(tmp_path, monkeypatch, numbers=("NDA000001",))

    assert payload["regulatory_evidence"] == []
    assert payload["completeness"]["regulatory_archive"] is not None
    assert core.verify(payload).ok is True


def test_a_slice_without_fda_carries_no_archive_name(tmp_path: Path) -> None:
    core = prepared(tmp_path)

    assert "regulatory_archive" not in slice_of(core, (present_code(core),))["completeness"]


@pytest.mark.parametrize(
    "tamper",
    [
        lambda p: (p.__setitem__("regulatory_evidence", []),
                   p["completeness"].__setitem__("requested_application_numbers", {})),
        lambda p: p["completeness"].pop("regulatory_archive"),
        lambda p: p["regulatory_evidence"][0]["archive"].__setitem__("raw_sha256", "0" * 64),
    ],
)
def test_removing_or_redirecting_fda_evidence_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper
) -> None:
    core, payload = fda_slice(tmp_path, monkeypatch)
    before = copy.deepcopy(payload)
    tamper(payload)
    assert payload != before

    assert core.verify(payload).ok is False


def test_a_newer_archive_does_not_break_an_older_slice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = fda_slice(tmp_path, monkeypatch)
    # A second, different archive is preserved after the slice was made.
    install_fixture_archive(
        monkeypatch, archive_bytes(applications=(ELIQUIS_APPLICATION_ROW, ELIQUIS_APPLICATION_ROW))
    )
    newer = slice_of(core, (), include_drugsfda=True, application_numbers=("NDA202155",))
    assert (
        newer["completeness"]["regulatory_archive"]
        != payload["completeness"]["regulatory_archive"]
    )

    report = core.verify(payload)

    assert report.ok is True
    assert checks(report)["slice_recomputed"] is True


def test_a_missing_named_archive_is_unverifiable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = fda_slice(tmp_path, monkeypatch)
    (core.data_root / payload["completeness"]["regulatory_archive"]["raw_path"]).unlink()

    report = core.verify(payload)

    assert report.ok is False
    source = next(c for c in report.checks if c.name == "slice_regulatory_source")
    assert source.message.startswith("unverifiable_source:")


# -- review of #23: renaming the kind, and malformed slices -------------------


@pytest.mark.parametrize(
    "schema", ["x", "odd-core-evidence/1.0.0", "ODD-CORE-EVIDENCE-SLICE/1.4.0", None]
)
def test_renaming_the_kind_does_not_switch_the_rebuild_off(tmp_path: Path, schema) -> None:
    core = prepared(tmp_path)
    payload = slice_of(core, (present_code(core),))
    if schema is None:
        payload.pop("schema_version")
    else:
        payload["schema_version"] = schema
    payload["label_evidence"][0]["text_marked"] = "INVENTED: safe in pregnancy"

    report = core.verify(payload)

    assert report.ok is False
    assert checks(report)["slice_recomputed"] is False


@pytest.mark.parametrize(
    "tamper",
    [
        lambda p: p.__setitem__("request", []),
        lambda p: p["request"].pop("set_id"),
        lambda p: p["request"].__setitem__("set_id", 123),
        lambda p: p["label_source"].__setitem__("official_document_id", "x"),
        lambda p: p["label_source"].__setitem__("document_version", [1]),
        lambda p: p["request"].__setitem__("requested_section_codes", 5),
        lambda p: p["request"].__setitem__("requested_section_codes", None),
        lambda p: p["request"].__setitem__("requested_section_locators", [{"a": 1}]),
        lambda p: p["request"].__setitem__("requested_application_numbers", 7),
        lambda p: p["request"].__setitem__("include_drugsfda", "yes"),
        lambda p: p.__setitem__("completeness", []),
        lambda p: p.__setitem__("regulatory_evidence", "x"),
        lambda p: p.__setitem__("schema_version", ["odd-core-evidence-slice/1.4.0"]),
    ],
)
def test_a_malformed_slice_fails_and_never_crashes(tmp_path: Path, tamper) -> None:
    core = prepared(tmp_path)
    payload = slice_of(core, (present_code(core),))
    tamper(payload)

    assert core.verify(payload).ok is False


@pytest.mark.parametrize(
    "tamper",
    [
        lambda p: p["regulatory_evidence"][0].__setitem__("archive", "s"),
        lambda p: p["completeness"].__setitem__("regulatory_archive", []),
        lambda p: p["completeness"]["regulatory_archive"].__setitem__("raw_path", None),
        lambda p: p["completeness"]["regulatory_archive"].__setitem__("raw_path", "."),
        lambda p: p["regulatory_evidence"].append("x"),
        lambda p: p["request"].__setitem__("include_drugsfda", False),
    ],
)
def test_a_malformed_fda_half_fails_and_never_crashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper
) -> None:
    core, payload = fda_slice(tmp_path, monkeypatch)
    tamper(payload)

    assert core.verify(payload).ok is False


def test_a_tfoot_footnote_is_a_cell_footnote_of_its_own_table() -> None:
    tables = layout(
        '<table><tfoot><tr><td>f<footnote ID="t1">x</footnote></td></tr></tfoot><tbody><tr>'
        '<td>a<table><caption>c<footnote ID="ic">y</footnote></caption><tbody><tr><td>q</td>'
        "</tr></tbody></table></td></tr></tbody></table>"
    )["tables"]

    assert [(n["id"], n["where"], n["row"]) for n in tables[0]["footnotes"]] == [("t1", "cell", 0)]
    assert [(n["id"], n["where"]) for n in tables[1]["footnotes"]] == [("ic", "caption")]
