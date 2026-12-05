"""PBI #35 (A1): check the requested ingredient by UNII, as the label declares it."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pytest

from odd.core.pipeline import CorePipeline
from odd.mcp.tools import OddTools
from odd.parsers.spl.parser import extract_active_ingredient_unii, parse_document_root
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, ELIQUIS_XML, pipeline

APIXABAN_UNII = "3Z9Y7UWC1J"  # GSRS; written into a copy of the fixture below
OTHER_UNII = "WTT295HSY5"  # dulaglutide: a real UNII of a different ingredient


def _with_unii(substance: str, moiety: str) -> bytes:
    """The Eliquis fixture declares no UNII; give its ingredient one, SPL-shaped."""

    original = ELIQUIS_XML.read_bytes()
    plain = b"<ingredientSubstance><name>apixaban</name></ingredientSubstance>"
    assert original.count(plain) >= 1
    coded = (
        b"<ingredientSubstance>"
        b'<code code="' + substance.encode() + b'" codeSystem="2.16.840.1.113883.4.9"/>'
        b"<name>apixaban</name>"
        b"<activeMoiety><activeMoiety>"
        b'<code code="' + moiety.encode() + b'" codeSystem="2.16.840.1.113883.4.9"/>'
        b"<name>apixaban</name>"
        b"</activeMoiety></activeMoiety>"
        b"</ingredientSubstance>"
    )
    return original.replace(plain, coded)


def _verified(tmp_path: Path, xml: bytes, unii: str | None) -> dict[str, object]:
    core: CorePipeline = pipeline(tmp_path, xml_body=xml)
    return core.run(
        "apixaban",
        set_id=ELIQUIS_SET_ID,
        source_version=ELIQUIS_VERSION,
        expected_unii=unii,
    )


def _unii_check(run: dict[str, object]) -> dict[str, object]:
    verification = run["verification"]
    assert isinstance(verification, dict)
    found = [c for c in verification["checks"] if c["name"] == "active_ingredient_unii"]
    assert len(found) == 1
    check: dict[str, object] = found[0]
    return check


def test_extraction_reads_substance_and_moiety_codes() -> None:
    root = parse_document_root(_with_unii("SALT000001", APIXABAN_UNII))
    declared = extract_active_ingredient_unii(root)
    assert declared.substances == ("SALT000001",)
    assert declared.moieties == (APIXABAN_UNII,)
    assert declared.contains(APIXABAN_UNII)
    assert declared.contains("salt000001")
    assert not declared.contains(OTHER_UNII)


def test_a_matching_unii_passes(tmp_path: Path) -> None:
    run = _verified(tmp_path, _with_unii(APIXABAN_UNII, APIXABAN_UNII), APIXABAN_UNII)
    assert run["status"] == "verified"
    assert _unii_check(run)["ok"] is True


def test_a_moiety_match_passes_for_a_salt(tmp_path: Path) -> None:
    run = _verified(tmp_path, _with_unii("SALT000001", APIXABAN_UNII), APIXABAN_UNII)
    assert run["status"] == "verified"


def test_a_different_ingredient_fails(tmp_path: Path) -> None:
    run = _verified(tmp_path, _with_unii(APIXABAN_UNII, APIXABAN_UNII), OTHER_UNII)
    assert run["status"] == "verification_failed"
    assert _unii_check(run)["ok"] is False


def test_a_label_with_no_unii_is_unknown_and_never_a_match(tmp_path: Path) -> None:
    run = _verified(tmp_path, ELIQUIS_XML.read_bytes(), APIXABAN_UNII)
    assert run["status"] == "verification_failed"
    check = _unii_check(run)
    assert check["ok"] is False
    assert str(check["message"]).startswith("UNKNOWN")


def test_without_a_requested_unii_nothing_changes(tmp_path: Path) -> None:
    run = _verified(tmp_path, ELIQUIS_XML.read_bytes(), None)
    assert run["status"] == "verified"
    verification = run["verification"]
    assert isinstance(verification, dict)
    assert all(c["name"] != "active_ingredient_unii" for c in verification["checks"])


@pytest.mark.parametrize(
    ("unii", "expected"), [(APIXABAN_UNII, "VERIFIED"), (OTHER_UNII, "FAILED"), (None, None)]
)
def test_mcp_verify_document_reports_the_unii_check(
    tmp_path: Path, unii: str | None, expected: str | None
) -> None:
    _verified(tmp_path, _with_unii(APIXABAN_UNII, APIXABAN_UNII), None)
    tools = OddTools(data_root=tmp_path / "data")
    result = tools.verify_document(ELIQUIS_SET_ID, unii=unii)
    block = result["active_ingredient_unii"]
    assert block["requested_unii"] == unii
    if expected is None:
        assert block["message"] == "this check did not run"
        assert result["result"] == "VERIFIED"
    else:
        assert block["observed"] == expected
        assert result["result"] == expected


def test_unii_with_index_only_is_refused_not_silently_skipped(tmp_path: Path) -> None:
    from odd.core import cli

    with pytest.raises(SystemExit) as exit_info:
        cli.main(
            [
                "--data-dir",
                str(tmp_path / "data"),
                "run",
                "--drug",
                "apixaban",
                "--index-only",
                "--unii",
                APIXABAN_UNII,
            ]
        )
    assert exit_info.value.code == 2


def _root(body: str) -> ElementTree.Element:
    return parse_document_root(
        (
            '<document xmlns="urn:hl7-org:v3"><component><structuredBody/></component>'
            f"<subject>{body}</subject></document>"
        ).encode()
    )


def test_a_reference_strength_ingredient_actir_counts_as_active() -> None:
    # Levothyroxine labels state strength by a reference substance (ACTIR).
    declared = extract_active_ingredient_unii(
        _root(
            '<ingredient classCode="ACTIR"><ingredientSubstance>'
            '<code code="9J765S329G" codeSystem="2.16.840.1.113883.4.9"/>'
            "<activeMoiety><activeMoiety>"
            '<code code="Q51BO43MG4" codeSystem="2.16.840.1.113883.4.9"/>'
            "</activeMoiety></activeMoiety></ingredientSubstance></ingredient>"
        )
    )
    assert declared.substances == ("9J765S329G",)
    assert declared.moieties == ("Q51BO43MG4",)


def test_the_older_active_ingredient_shape_is_read() -> None:
    declared = extract_active_ingredient_unii(
        _root(
            "<activeIngredient><activeIngredientSubstance>"
            '<code code="AAAAAAAAAA" codeSystem="2.16.840.1.113883.4.9"/>'
            "</activeIngredientSubstance></activeIngredient>"
            "<inactiveIngredient><inactiveIngredientSubstance>"
            '<code code="BBBBBBBBBB" codeSystem="2.16.840.1.113883.4.9"/>'
            "</inactiveIngredientSubstance></inactiveIngredient>"
        )
    )
    assert declared.substances == ("AAAAAAAAAA",)


def test_inactive_ingredients_are_never_read() -> None:
    declared = extract_active_ingredient_unii(
        _root(
            '<ingredient classCode="IACT"><ingredientSubstance>'
            '<code code="BBBBBBBBBB" codeSystem="2.16.840.1.113883.4.9"/>'
            "</ingredientSubstance></ingredient>"
        )
    )
    assert not declared.declared


def test_a_blank_unii_on_mcp_fails_instead_of_being_ignored(tmp_path: Path) -> None:
    _verified(tmp_path, _with_unii(APIXABAN_UNII, APIXABAN_UNII), None)
    result = OddTools(data_root=tmp_path / "data").verify_document(ELIQUIS_SET_ID, unii="  ")
    assert result["result"] == "FAILED"
    assert result["active_ingredient_unii"]["observed"] == "FAILED"


def test_library_run_refuses_unii_with_index_only(tmp_path: Path) -> None:
    core = pipeline(tmp_path)
    with pytest.raises(ValueError):
        core.run(
            "apixaban",
            set_id=ELIQUIS_SET_ID,
            source_version=ELIQUIS_VERSION,
            index_only=True,
            expected_unii=APIXABAN_UNII,
        )


def test_a_unii_mismatch_makes_the_transport_outcome_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # #35 together with #37: a failed UNII check is a failed verification, so FAIL.
    from tests.core.test_transport_outcome import PINNED, _run_cli, _Transport

    xml = _with_unii(APIXABAN_UNII, APIXABAN_UNII)
    _run_cli(
        monkeypatch, tmp_path, ["run", "--drug", "apixaban", *PINNED], _Transport(xml_body=xml)
    )
    _code, matched = _run_cli(
        monkeypatch, tmp_path, ["verify", *PINNED, "--unii", APIXABAN_UNII], _Transport()
    )
    assert matched["status"] == "verified"
    assert matched["transport_outcome"] == "SUCCESS"
    _code, other = _run_cli(
        monkeypatch, tmp_path, ["verify", *PINNED, "--unii", OTHER_UNII], _Transport()
    )
    assert other["status"] == "verification_failed"
    assert other["transport_outcome"] == "FAIL"
