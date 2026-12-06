"""PBI #40: the whole label, inserted by ODD and checked on every answer."""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.answer import (
    PHRASES,
    TOP_BLOCK_HEADING,
    AnswerIncomplete,
    check_answer,
    compose_answer,
    normalize,
    parse_label,
)
from odd.mcp.tools import OddTools, ToolError
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, ELIQUIS_XML, pipeline

RAW = ELIQUIS_XML.read_bytes()


def _label(body: str) -> bytes:
    return (
        '<document xmlns="urn:hl7-org:v3"><component><structuredBody>'
        f"{body}</structuredBody></component></document>"
    ).encode()


def _section(code: str, title: str, inner: str) -> str:
    return (
        f'<component><section><code code="{code}"/><title>{title}</title>'
        f"<text>{inner}</text></section></component>"
    )


SMALL = _label(
    _section("34067-9", "INDICATIONS", "<paragraph>Used for pain.</paragraph>")
    + _section(
        "34081-0",
        "Pediatric Use",
        "<paragraph>Accidental ingestion by a child   caused death within 1 hour.</paragraph>"
        "<list><item>Keep out of the reach of children.</item></list>"
        "<table><tr><td>2 to 5 years</td><td>5 mg</td></tr></table>"
        '<renderMultiMedia referencedObject="M1"/>',
    )
    + '<component><section><code code="34069-5"/><title>HOW SUPPLIED</title>'
    '<component><observationMedia ID="M1"><text>Carton  label</text>'
    '<value><reference value="carton.jpg"/></value></observationMedia></component>'
    "</section></component>"
)


def test_every_unit_and_image_is_in_the_answer() -> None:
    answer = compose_answer(SMALL)
    assert answer.check.ok
    for unit in parse_label(SMALL).units:
        assert unit in normalize(answer.text)
    assert "[image not read: carton.jpg | image description: Carton label]" in answer.text


def test_the_question_type_only_reorders() -> None:
    label = _label(
        _section("34069-5", "HOW SUPPLIED", "<paragraph>Bottles of 30.</paragraph>")
        + _section("34081-0", "Pediatric Use", "<paragraph>Not for infants.</paragraph>")
    )
    plain = compose_answer(label).text
    pediatric = compose_answer(label, question_type="pediatric").text
    body = pediatric.split("inserted by ODD")[1]
    assert body.index("Pediatric Use") < body.index("HOW SUPPLIED")
    plain_body = plain.split("inserted by ODD")[1]
    assert plain_body.index("HOW SUPPLIED") < plain_body.index("Pediatric Use")
    assert sorted(plain.splitlines()) == sorted(pediatric.splitlines())


def test_highlights_excerpt_text_is_returned() -> None:
    label = _label(
        '<component><section><code code="34067-9"/><title>1 INDICATIONS</title>'
        "<excerpt><highlight><text><paragraph>Highlight: fatal bleeding risk.</paragraph>"
        "</text></highlight></excerpt><text><paragraph>Full text.</paragraph></text>"
        "</section></component>"
    )
    answer = compose_answer(label)
    assert "Highlight: fatal bleeding risk." in answer.text.split("inserted by ODD")[1]
    assert "Highlight: fatal bleeding risk." in answer.top_block


def test_strong_warnings_are_copied_to_a_top_block_that_says_it_is_not_complete() -> None:
    answer = compose_answer(SMALL)
    assert TOP_BLOCK_HEADING in answer.text
    assert any("death within 1 hour" in unit for unit in answer.top_block)
    assert any("reach of children" in unit for unit in answer.top_block)
    assert not any("Used for pain" in unit for unit in answer.top_block)


def test_a_deleted_unit_fails_the_check() -> None:
    text = compose_answer(SMALL).text
    cut = text.replace("Keep out of the reach of children.", "")
    report = check_answer(SMALL, cut)
    assert not report.ok
    assert report.units_missing == ("Keep out of the reach of children.",)


def test_a_missing_image_marker_fails_the_check() -> None:
    text = compose_answer(SMALL).text
    report = check_answer(SMALL, text.replace("[image not read", "[image"))
    assert not report.ok
    assert report.media_missing


def test_a_unit_that_occurs_twice_must_appear_twice() -> None:
    twice = _label(
        _section("34067-9", "A", "<paragraph>Same words.</paragraph>")
        + _section("34068-7", "B", "<paragraph>Same words.</paragraph>")
    )
    text = compose_answer(twice).text
    once = text.replace("Same words.", "", 1)
    assert not check_answer(twice, once).ok


def test_an_answer_too_large_fails_instead_of_being_cut() -> None:
    with pytest.raises(AnswerIncomplete):
        compose_answer(RAW, max_chars=1000)


def test_the_real_eliquis_label_passes() -> None:
    answer = compose_answer(RAW, question_type="pediatric")
    assert answer.check.ok
    assert answer.check.units_expected == len(parse_label(RAW).units) > 50


def test_the_phrase_list_is_the_sealed_one() -> None:
    assert len(PHRASES) == 24
    assert "reach of children" in PHRASES and "avoid" in PHRASES


def test_mcp_compose_answer(tmp_path: Path) -> None:
    pipeline(tmp_path).run("apixaban", set_id=ELIQUIS_SET_ID, source_version=ELIQUIS_VERSION)
    tools = OddTools(data_root=tmp_path / "data")
    result = tools.compose_answer(ELIQUIS_SET_ID, question_type="interactions", summary="S.")
    assert result["status"] == "ok"
    assert result["check"]["ok"] is True
    assert result["answer"].startswith("Source: DailyMed (US FDA) | set_id " + ELIQUIS_SET_ID)
    with pytest.raises(ToolError) as error:
        tools.compose_answer(ELIQUIS_SET_ID, max_chars=10)
    assert error.value.as_dict()["error"]["code"] == "ANSWER_INCOMPLETE"
