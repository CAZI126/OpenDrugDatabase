"""PBI #40: the whole label, inserted by ODD and checked on every answer."""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.answer import (
    BODY_HEADING,
    END_PREFIX,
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


def _drop_body_line(text: str, line: str) -> str:
    head, body = text.rsplit(BODY_HEADING, 1)
    assert line in body
    return head + BODY_HEADING + body.replace("\n" + line + "\n", "\n", 1)


def test_a_unit_deleted_from_the_body_fails_even_if_the_top_block_has_it() -> None:
    text = compose_answer(SMALL).text
    cut = _drop_body_line(text, "Keep out of the reach of children.")
    assert "Keep out of the reach of children." in cut  # still in the top block
    report = check_answer(SMALL, cut)
    assert not report.ok
    assert report.units_missing == ("Keep out of the reach of children.",)


def test_a_quote_of_the_label_cannot_stand_in_for_the_body() -> None:
    text = compose_answer(SMALL, quotes=["Used for pain."]).text
    cut = _drop_body_line(text, "Used for pain.")
    assert not check_answer(SMALL, cut).ok


def test_a_short_cell_is_not_satisfied_by_a_longer_line() -> None:
    label = _label(
        _section("34068-7", "DOSE", "<table><tr><td>5</td><td>5 mg twice daily</td></tr></table>")
    )
    text = compose_answer(label).text
    assert not check_answer(label, _drop_body_line(text, "5")).ok


def test_a_cut_answer_is_visible_by_its_missing_end_line() -> None:
    text = compose_answer(SMALL).text
    assert text.splitlines()[-1].startswith(END_PREFIX)
    report = check_answer(SMALL, text.rsplit("\n", 1)[0])
    assert not report.ok and not report.end_marker_ok


def test_loose_text_outside_any_unit_is_counted() -> None:
    label = _label(_section("34068-7", "DOSE", "Take one tablet daily."))
    text = compose_answer(label).text
    assert not check_answer(label, _drop_body_line(text, "Take one tablet daily.")).ok


def test_a_missing_image_marker_fails_the_check() -> None:
    text = compose_answer(SMALL).text
    report = check_answer(SMALL, text.replace("[image not read", "[image"))  # every copy
    assert not report.ok
    assert report.media_missing


def test_a_unit_that_occurs_twice_must_appear_twice() -> None:
    twice = _label(
        _section("34067-9", "A", "<paragraph>Same words.</paragraph>")
        + _section("34068-7", "B", "<paragraph>Same words.</paragraph>")
    )
    text = compose_answer(twice).text
    head, body = text.rsplit(BODY_HEADING, 1)
    once = head + BODY_HEADING + body.replace("Same words.", "", 1)
    assert not check_answer(twice, once).ok


def test_an_answer_too_large_fails_instead_of_being_cut() -> None:
    with pytest.raises(AnswerIncomplete):
        compose_answer(RAW, max_chars=1000)


def test_the_real_eliquis_label_passes_and_a_body_deletion_fails() -> None:
    answer = compose_answer(RAW, question_type="pediatric")
    assert answer.check.ok
    assert answer.check.units_expected == len(parse_label(RAW).units) > 50
    some_unit = parse_label(RAW).units[10]
    assert not check_answer(RAW, _drop_body_line(answer.text, some_unit)).ok


def test_the_phrase_list_is_the_sealed_one() -> None:
    assert len(PHRASES) == 24
    assert "reach of children" in PHRASES and "avoid" in PHRASES


def test_mcp_compose_answer(tmp_path: Path) -> None:
    pipeline(tmp_path).run("apixaban", set_id=ELIQUIS_SET_ID, source_version=ELIQUIS_VERSION)
    tools = OddTools(data_root=tmp_path / "data")
    result = tools.compose_answer(ELIQUIS_SET_ID, question_type="interactions", quotes=[])
    assert result["status"] == "ok"
    assert result["check"]["ok"] is True
    assert result["answer"].startswith("Source: DailyMed (US FDA) | set_id " + ELIQUIS_SET_ID)
    with pytest.raises(ToolError) as error:
        tools.compose_answer(ELIQUIS_SET_ID, max_chars=10)
    assert error.value.as_dict()["error"]["code"] == "ANSWER_INCOMPLETE"


def test_one_body_line_cannot_stand_for_a_unit_and_loose_text_at_once() -> None:
    label = _label(
        _section("34068-7", "DOSE", "Budesonide<paragraph>Budesonide</paragraph>Budesonide")
    )
    text = compose_answer(label).text
    assert not check_answer(label, _drop_body_line(text, "Budesonide")).ok


# --- #40-B: quotes-only summary ---------------------------------------------

DOSE = _label(
    _section(
        "34081-0",
        "Pediatric Use",
        "<paragraph>Do not use in children under 2 years. "
        "Use with care in    older children.</paragraph>"
        "<paragraph>Hepatic failure may occur.</paragraph>",
    )
)


def test_whole_sentences_are_listed_with_the_section_odd_adds() -> None:
    quotes = ["Use with care in older children.", "Hepatic failure may occur."]
    answer = compose_answer(DOSE, quotes=quotes)
    assert answer.check.ok
    assert '- "Use with care in older children." (section: Pediatric Use)' in answer.text
    assert answer.meta["quotes"] == 2


@pytest.mark.parametrize(
    "quote",
    [
        "Do not use in children.",  # condition dropped: not in the label
        "Do not use in children",  # cut before the condition
        "children under 2 years.",  # starts mid-sentence
        "Do not use in children under 2 years. Use with care",  # ends mid-sentence
        "Use with care in older children. Hepatic failure may occur.",  # two units
        "",
    ],
)
def test_a_quote_that_is_not_whole_sentences_of_one_unit_fails(quote: str) -> None:
    with pytest.raises(AnswerIncomplete) as error:
        compose_answer(DOSE, quotes=[quote])
    assert error.value.details["bad_quotes"][0]["index"] == 0


def test_too_many_or_too_long_quotes_fail() -> None:
    with pytest.raises(AnswerIncomplete):
        compose_answer(DOSE, quotes=["Hepatic failure may occur."] * 13)
    with pytest.raises(AnswerIncomplete):
        long = "a" * 3001 + "."
        compose_answer(_label(_section("1", "T", f"<paragraph>{long}</paragraph>")), quotes=[long])


def _one(text: str) -> bytes:
    return _label(_section("34068-7", "DOSAGE", f"<paragraph>{text}</paragraph>"))


@pytest.mark.parametrize(
    ("label_text", "quote"),
    [
        # review of PR #19: each of these drops a condition and must fail
        ("Not approved in the U.S. for use in children.", "Not approved in the U.S."),
        ("Contraindicated in pts. with severe hepatic impairment.", "Contraindicated in pts."),
        (
            "Contraindicated in pts. with severe hepatic impairment.",
            "with severe hepatic impairment.",
        ),
        ("Use caution, e.g. in the elderly, if CrCl is below 30 mL/min.", "Use caution, e.g."),
        ("The usual dose is 5 mg. daily in adults over 65 years only.", "The usual dose is 5 mg."),
        ("Approx. 2% of patients died.", "2% of patients died."),
        ("In patients with hepatic impairment: reduce the dose by 50%.", "reduce the dose by 50%."),
        ("Take 5 mg (max 10 mg.) only with food.", "Take 5 mg (max 10 mg.)"),
        ("Adults: 2 tsp. 4 times a day only after meals.", "Adults: 2 tsp."),
        ("Give 20 mEq. 2 times daily if serum potassium is low.", "Give 20 mEq."),
        ("Infuse 10 mg/kg. 2 doses only in children over 2 years.", "Infuse 10 mg/kg."),
    ],
)
def test_abbreviations_colons_and_parentheses_are_not_sentence_ends(
    label_text: str, quote: str
) -> None:
    with pytest.raises(AnswerIncomplete):
        compose_answer(_one(label_text), quotes=[quote])


@pytest.mark.parametrize(
    ("label_text", "quote"),
    [
        ("Take 2.5 mg daily. Do not crush.", "Do not crush."),
        ("Take 2.5 mg daily. Do not crush.", "Take 2.5 mg daily."),
        ('Patients said "stop." Monitor INR weekly.', "Monitor INR weekly."),
        ("Is it safe? Yes, in adults.", "Is it safe?"),
    ],
)
def test_real_sentence_ends_still_pass(label_text: str, quote: str) -> None:
    assert compose_answer(_one(label_text), quotes=[quote]).check.ok


def test_a_sentence_in_two_chapters_names_both() -> None:
    label = _label(
        _section("34081-0", "Pediatric Use", "<paragraph>Not recommended.</paragraph>")
        + _section("88829-7", "Hepatic Impairment", "<paragraph>Not recommended.</paragraph>")
    )
    text = compose_answer(label, quotes=["Not recommended."]).text
    assert '(section: Pediatric Use; Hepatic Impairment)' in text


def test_mcp_quotes_must_be_a_list_of_text_and_summary_is_refused() -> None:
    from odd.mcp.server import dispatch

    for bad in ({"set_id": "x", "quotes": "Use."}, {"set_id": "x", "quotes": [None]},
                {"set_id": "x", "summary": "S."}, {"set_id": "x", "quotes": ""}):
        result = dispatch(OddTools(data_root=Path("/nonexistent")), "odd_compose_answer", bad)
        assert result["error"]["code"] == "BAD_QUOTES"


# --- #44: table rows rebuilt after the cells (Codex review D-01..D-07) -------------
from xml.etree import ElementTree  # noqa: E402

from odd.answer import TABLE_ROWS_HEADING, _table_row_lines, _units_and_media  # noqa: E402


def _rows(table_xml: str) -> list[str]:
    """The lines ODD adds after one table: its rebuilt rows, or the skip note (D3-02).

    The answer is composed and checked too; the rows are taken from the function that
    writes them, so a paragraph after the table is never counted as a row.
    """

    answer = compose_answer(_label(_section("34068-7", "DOSAGE", table_xml)))
    assert answer.check.ok
    lines = _table_row_lines(ElementTree.fromstring(table_xml))
    for line in lines:
        assert line in answer.text.splitlines()
    return lines[1:] if lines and lines[0] == TABLE_ROWS_HEADING else lines


RENAL_TABLE = (
    "<table>"
    "<tr><th>CrCl (mL/min)</th><th>Daily dose</th><th>Dose A</th><th>Dose B</th></tr>"
    "<tr><td>&gt;30 to 59</td><td>400 to 1400</td><td>200 BID</td><td>300 BID</td></tr>"
    '<tr><td>15<footnote>Reduce below 15.</footnote></td><td>100 to 300</td>'
    "<td>100 QD</td><td>125 QD</td></tr>"
    '<tr><td colspan="2">Hemodialysis</td><td>125</td><td>150</td></tr>'
    "</table>"
)


def test_a_renal_table_keeps_every_dose_in_its_row_and_column() -> None:
    # D-07: the whole block, in order, with empty cells; swapping Dose A and B must fail.
    assert _rows(RENAL_TABLE) == [
        "CrCl (mL/min) | Daily dose | Dose A | Dose B",
        ">30 to 59 | 400 to 1400 | 200 BID | 300 BID",
        "15 [Reduce below 15.] | 100 to 300 | 100 QD | 125 QD",
        "Hemodialysis |  | 125 | 150",
    ]


def test_a_cell_spanning_rows_and_columns_reserves_every_place() -> None:
    # D-01
    table = (
        '<table><tr><td rowspan="2" colspan="2">G</td><td>A</td></tr>'
        "<tr><td>B</td></tr></table>"
    )
    assert _rows(table) == ["G |  | A", "G |  | B"]


def test_a_row_with_no_cells_still_uses_up_a_spanning_cell() -> None:
    # D-02
    table = (
        '<table><tr><td>X</td><td rowspan="2">G</td></tr><tr/>'
        "<tr><td>B</td><td>C</td></tr></table>"
    )
    assert _rows(table) == ["X | G", " | G", "B | C"]


def test_a_table_inside_a_table_is_not_rebuilt() -> None:
    # D-03: 1 and 25 must never become 125
    table = (
        "<table><tr><td><table><tr><td>1</td><td>25</td></tr></table></td>"
        "<td>X</td></tr></table>"
    )
    rows = _rows(table)
    assert rows == ["[table rows not rebuilt by ODD: a table inside the table; "
                    "read the cells above]"]
    assert not any("125" in line for line in rows)


def test_a_footnote_never_joins_the_words_around_it() -> None:
    # D-04: 1 and 5 must never become 15
    rows = _rows("<table><tr><td>1<footnote>note</footnote>5</td><td>X</td></tr></table>")
    assert rows == ["1 [note] 5 | X"]


def test_a_footnote_pointed_to_is_written_out_and_one_outside_stops_the_rebuild() -> None:
    table = (
        '<table><tr><td>Dose<footnote ID="F1">After dialysis.</footnote></td><td>A</td></tr>'
        '<tr><td>HD</td><td>125<footnoteRef IDREF="F1"/></td></tr></table>'
    )
    assert _rows(table) == ["Dose [After dialysis.] | A", "HD | 125 [After dialysis.]"]
    rows = _rows('<table><tr><td>15<footnoteRef IDREF="F9"/></td><td>X</td></tr></table>')
    assert rows[0].startswith("[table rows not rebuilt by ODD:")


def test_a_span_that_leaves_its_row_group_stops_the_rebuild() -> None:
    # D-05
    table = (
        '<table><thead><tr><th rowspan="2">H</th><th>A</th></tr></thead>'
        "<tbody><tr><td>B</td></tr></tbody></table>"
    )
    assert _rows(table)[0].startswith("[table rows not rebuilt by ODD:")
    zero = '<table><tr><td rowspan="0">G</td><td>A</td></tr></table>'
    assert _rows(zero)[0].startswith("[table rows not rebuilt by ODD:")


def test_a_separator_in_a_cell_or_a_huge_span_stops_the_rebuild() -> None:
    # D-06
    assert _rows("<table><tr><td>a|b</td><td>c</td></tr></table>")[0].startswith(
        "[table rows not rebuilt by ODD:"
    )
    huge = '<table><tr><td colspan="100000">G</td><td>A</td></tr></table>'
    assert _rows(huge)[0].startswith("[table rows not rebuilt by ODD:")


def test_a_one_column_table_gets_no_rebuilt_lines() -> None:
    # a rebuilt line equal to a cell line could hide a missing cell from the count
    assert _rows("<table><tr><td>5 mg</td></tr><tr><td>10 mg</td></tr></table>") == []


def _old_render_section(section, label_lines=frozenset()):  # type: ignore[no-untyped-def]
    """The renderer before #44, kept here to compare whole answers (Codex D2-04)."""

    lines: list[str] = []
    for kind, value in _units_and_media(section):
        text = value if kind == "media" else normalize(value)
        if text:
            lines.append(text)
    return lines


def test_without_the_rebuilt_blocks_the_answer_is_the_same_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import odd.answer as answer_module

    label = _label(
        _section(
            "34068-7",
            "DOSAGE",
            "<paragraph>Before.</paragraph>"
            + RENAL_TABLE
            + "<paragraph>After the first table.</paragraph>"
            + "<table><tr><td>a|b</td><td>c</td></tr></table>"
            + "<paragraph>After the second table.</paragraph>",
        )
        + _section("34081-0", "PEDS", "<paragraph>Keep out of reach.</paragraph>")
    )
    with_rows = compose_answer(label).text
    assert TABLE_ROWS_HEADING in with_rows
    with monkeypatch.context() as patch:
        patch.setattr(answer_module, "_table_row_lines", lambda *args, **kwargs: [])
        rows_off = compose_answer(label).text
    with monkeypatch.context() as patch:
        patch.setattr(answer_module, "_render_section", _old_render_section)
        before = compose_answer(label).text
    assert rows_off == before


def test_a_line_break_or_two_paragraphs_in_a_cell_never_join_in_the_row() -> None:
    # D2-01, now by #45 E-01: the row breaks a cell exactly as its cell line does
    for cell in ("1<br/>5", "<paragraph>1</paragraph><paragraph>5</paragraph>"):
        assert _rows(f"<table><tr><td>{cell}</td><td>X</td></tr></table>") == ["1 5 | X"]
    note = '<table><tr><td>A<footnote ID="F">1<br/>5</footnote></td><td>X</td></tr></table>'
    assert _rows(note) == ["A [1 5] | X"]


def test_the_cell_line_and_the_rebuilt_row_read_the_same_numbers() -> None:
    # #45 E-01: cell line "1 5 mg" with a rebuilt row "15 mg | X" passed check_answer
    table = (
        "<table><tr><td><list><item><caption>1</caption>5 mg</item></list></td>"
        "<td>X</td></tr></table>"
    )
    answer = compose_answer(_label(_section("34068-7", "DOSAGE", table)))
    assert answer.check.ok
    lines = answer.text.splitlines()
    assert "1 5 mg" in lines
    assert "1 5 mg | X" in lines
    assert not any("15 mg" in line for line in lines)


def test_a_footnote_reference_and_an_image_description_never_join_numbers() -> None:
    # #45 E-02 and E-03
    ref = _label(
        _section(
            "34068-7",
            "DOSAGE",
            '<table><tr><td>H<footnote ID="F">note</footnote></td><td>Y</td></tr>'
            '<tr><td>1<footnoteRef IDREF="F"/>5</td><td>X</td></tr></table>',
        )
    )
    assert "1 5" in parse_label(ref).units
    assert "1 [note] 5 | X" in compose_answer(ref).text.splitlines()
    image = _label(
        _section("34068-7", "DOSAGE", '<renderMultiMedia referencedObject="M"/>')
        + '<component><section><component><observationMedia ID="M"><text>1<br/>5 mg</text>'
        '<value><reference value="x.jpg"/></value></observationMedia></component>'
        "</section></component>"
    )
    assert parse_label(image).media == ("[image not read: x.jpg | image description: 1 5 mg]",)


def test_a_footnote_with_a_reference_inside_or_a_shared_id_stops_the_rebuild() -> None:
    # D2-02
    inside = (
        '<table><tr><td>A<footnote ID="F">See<footnoteRef IDREF="out"/></footnote></td>'
        "<td>X</td></tr></table>"
    )
    assert _rows(inside)[0].startswith("[table rows not rebuilt by ODD:")
    twice = (
        '<table><tr><td>A<footnote ID="F">one</footnote></td>'
        '<td>B<footnote ID="F">two</footnote></td></tr></table>'
    )
    assert _rows(twice)[0].startswith("[table rows not rebuilt by ODD:")


def test_a_rebuilt_row_equal_to_a_label_line_stops_the_rebuild() -> None:
    # D2-03: deleting the paragraph "A | B" must not be hidden by a rebuilt row "A | B"
    label = _label(
        _section(
            "34068-7",
            "DOSAGE",
            "<paragraph>A | B</paragraph><table><tr><td>A</td><td>B</td></tr></table>",
        )
    )
    answer = compose_answer(label)
    assert "[table rows not rebuilt by ODD: a rebuilt row equals a line of the label" in answer.text
    cut = answer.text.replace("\nA | B\n", "\n", 1)
    assert not check_answer(label, cut).ok


def test_a_rebuilt_row_with_an_empty_end_cell_is_compared_as_check_answer_sees_it() -> None:
    # D3-01: "A | " and "| B" normalize to "A |" and "| B"
    cases = (("A |", "<tr><td>A</td><td/></tr>"), ("| B", "<tr><td/><td>B</td></tr>"))
    for paragraph, row in cases:
        label = _label(
            _section(
                "34068-7",
                "DOSAGE",
                f"<paragraph>{paragraph}</paragraph>"
                f"<table><tr><td>X</td><td>Y</td></tr>{row}</table>",
            )
        )
        answer = compose_answer(label)
        cut = answer.text.replace(f"\n{paragraph}\n", "\n", 1)
        assert not check_answer(label, cut).ok, paragraph


def test_a_footnote_between_a_line_break_does_not_stop_the_rebuild() -> None:
    # D3-03: shown as "1 [note] 5", the numbers never join
    rows = _rows("<table><tr><td>1<footnote>note</footnote><br/>5</td><td>X</td></tr></table>")
    assert rows == ["1 [note] 5 | X"]


def test_the_rebuilt_block_sits_right_after_its_table_in_order() -> None:
    # D4-01: the whole run "cells -> heading -> every row in order -> next paragraph"
    label = _label(
        _section(
            "34068-7",
            "DOSAGE",
            "<table><tr><td>H1</td><td>H2</td></tr><tr><td>A</td><td>B</td></tr>"
            "<tr><td>C</td><td>D</td></tr></table><paragraph>C | E</paragraph>",
        )
    )
    answer = compose_answer(label)
    assert answer.check.ok
    body = answer.text.split(BODY_HEADING, 1)[1].splitlines()
    start = body.index("H1")
    assert body[start : start + 10] == [
        "H1",
        "H2",
        "A",
        "B",
        "C",
        "D",
        TABLE_ROWS_HEADING,
        "H1 | H2",
        "A | B",
        "C | D",
    ]
    # The label's own paragraph comes next. It holds " | " too, so a reader that ends the
    # block at the first line without " | " would wrongly take it as a row. (A paragraph
    # equal to a rebuilt row stops the rebuild instead: D2-03.)
    assert body[start + 10] == "C | E"


# --- #45: a unit never joins words across a line break, a block or a footnote ------
@pytest.mark.parametrize(
    ("inner", "unit"),
    [
        ("<paragraph>Take 1<br/>5 mg</paragraph>", "Take 1 5 mg"),
        (
            "<table><tr><td><paragraph>1.73 m<sup>2</sup></paragraph>"
            "<paragraph>61 to 90 mL/min</paragraph></td></tr></table>",
            "1.73 m^{2} 61 to 90 mL/min",
        ),
        ("<table><tr><td>15<footnote>For x</footnote></td></tr></table>", "15 For x"),
        ("<list><item>6-7<br/>3 to 4 days</item></list>", "6-7 3 to 4 days"),
    ],
)
def test_a_unit_keeps_a_space_at_every_break(inner: str, unit: str) -> None:
    label = _label(_section("34068-7", "DOSAGE", inner))
    assert unit in parse_label(label).units
    answer = compose_answer(label)
    assert answer.check.ok
    assert unit in answer.text.splitlines()


# --- #53: a superscript or subscript never sticks to the number before it ----------
# Omeprazole v10 (0d3e1664-..., 14.1): the cell "41<sup>1</sup>" (41 %, footnote 1)
# came out as "411" in the cell line and in the rebuilt row.
_OMEPRAZOLE_LIKE = (
    "<table><tbody>"
    "<tr><td>Week 2</td><td>41<sup>1</sup></td><td>13</td></tr>"
    "<tr><td>Week 8</td><td>82.7<sup>1,2</sup></td><td>48.1</td></tr>"
    "</tbody></table>"
)


@pytest.mark.parametrize(
    ("inner", "unit"),
    [
        (_OMEPRAZOLE_LIKE, "41^{1}"),
        (_OMEPRAZOLE_LIKE, "82.7^{1,2}"),
        ("<table><tr><td>6-7<sup>1</sup></td><td>99.96</td></tr></table>", "6-7^{1}"),
        ("<paragraph>C<sub>21</sub>H<sub>31</sub>N<sub>3</sub>O<sub>5</sub>2H<sub>2</sub>O"
         "</paragraph>", "C_{21}H_{31}N_{3}O_{5}2H_{2}O"),
    ],
)
def test_a_superscript_or_subscript_is_marked_in_the_answer(inner: str, unit: str) -> None:
    label = _label(_section("34092-7", "CLINICAL STUDIES", inner))
    assert unit in parse_label(label).units
    answer = compose_answer(label)
    assert answer.check.ok
    assert unit in answer.text.splitlines()
    assert "411" not in answer.text and "82.71,2" not in answer.text


def test_the_rebuilt_row_marks_a_superscript_as_its_cell_line_does() -> None:
    answer = compose_answer(_label(_section("34092-7", "CLINICAL STUDIES", _OMEPRAZOLE_LIKE)))
    lines = answer.text.splitlines()
    assert "Week 2 | 41^{1} | 13" in lines
    assert "Week 8 | 82.7^{1,2} | 48.1" in lines


def test_the_answer_says_what_the_marks_mean() -> None:
    head = compose_answer(SMALL).text.split(BODY_HEADING, 1)[0]
    assert "^{" in head and "_{" in head


def test_mcp_compose_answer_refuses_an_unknown_question_type(tmp_path: Path) -> None:
    """A misspelt type would otherwise return label order as if it had been honoured."""

    pipeline(tmp_path).run("apixaban", set_id=ELIQUIS_SET_ID, source_version=ELIQUIS_VERSION)
    tools = OddTools(data_root=tmp_path / "data")
    with pytest.raises(ToolError) as error:
        tools.compose_answer(ELIQUIS_SET_ID, question_type="pregnancy")
    refused = error.value.as_dict()["error"]
    assert refused["code"] == "BAD_ARGUMENT"
    assert "preg_lact" in refused["message"]
    # Absent and blank still mean "label order".
    assert tools.compose_answer(ELIQUIS_SET_ID)["status"] == "ok"
    assert tools.compose_answer(ELIQUIS_SET_ID, question_type="")["status"] == "ok"
    assert tools.compose_answer(ELIQUIS_SET_ID, question_type="  ")["status"] == "ok"
    assert tools.compose_answer(ELIQUIS_SET_ID, question_type=" preg_lact ")["status"] == "ok"
    # A value that is not text is refused too, not used as a dictionary key.
    for value in (["preg_lact"], 0):
        with pytest.raises(ToolError) as wrong_type:
            tools.compose_answer(ELIQUIS_SET_ID, question_type=value)  # type: ignore[arg-type]
        assert wrong_type.value.as_dict()["error"]["code"] == "BAD_ARGUMENT"
