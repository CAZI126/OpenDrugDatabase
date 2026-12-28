"""text_marked (odd-markup), cell-text boundaries, and footnote references (audit D1)."""

from xml.etree import ElementTree

from odd.core.markup import MARKUP_VERSION, plain_text, render_marked
from odd.core.tables import TABLES_SCHEMA_VERSION, footnote_ids, section_layout
from odd.parsers.spl.parser import parse_document_root

NS = 'xmlns="urn:hl7-org:v3"'


def _marked(xml: str, in_table: bool = False) -> str:
    root = ElementTree.fromstring(f"<text {NS}>{xml}</text>")
    names = {
        e: (e.attrib.get("ID") or f"fn:{i}")
        for i, e in enumerate((e for e in root.iter() if e.tag.endswith("footnote")), start=1)
    }
    return render_marked(
        root, footnote_id=names.__getitem__, table_index=lambda t: 0, in_table=lambda n: in_table
    )


def test_superscripts_and_subscripts_survive() -> None:
    assert _marked("200<sup>a</sup>") == "200^{a}"
    assert _marked("10 <sup>9</sup>/L") == "10 ^{9}/L"
    assert _marked("10<sup>9</sup>/L") == "10^{9}/L"
    assert _marked("mg/m<sup> 2 </sup>") == "mg/m^{2}"
    assert _marked("H<sub>2</sub>O") == "H_{2}O"
    assert _marked("x<sup> </sup>y") == "xy"


def test_breaks_lists_images_and_escapes() -> None:
    assert _marked("Any dose<br/>N=8755") == "Any dose\nN=8755"
    assert _marked("[see Warnings (5.1)]") == "\\[see Warnings (5.1)\\]"
    assert _marked('<list listType="ordered"><item>a</item><item>b</item></list>') == "1. a\n2. b"
    assert _marked("<list><item>a<list><item>b</item></list></item></list>") == "- a\n  - b"
    assert _marked('<renderMultiMedia referencedObject="MM1"/>') == "[image: MM1]"
    assert _marked("<paragraph>- dash</paragraph><paragraph>1.2 Angina</paragraph>") == (
        "\\- dash\n1.2 Angina"
    )


def test_footnotes_inside_and_outside_tables() -> None:
    assert _marked('15<footnote ID="a">x</footnote>', in_table=True) == "15[footnote: a]"
    assert _marked('15<footnote ID="a">x</footnote>') == "15[footnote: a: x]"


def test_cell_text_keeps_a_space_at_block_boundaries() -> None:
    cell = ElementTree.fromstring(f"<td {NS}>Any dose<br/>N=8755</td>")
    assert plain_text(cell, drop_footnotes=True) == "Any dose N=8755"


# odd-tracker #46: a footnote taken out of the text must not glue the characters
# on its two sides into a new number. The first three were pinned as strict xfail in
# 1377efe, then fixed; the footnoteRef test came with the fix (main read 15 there too).
_NOTE_BETWEEN = f"<td {NS}>1<footnote>note</footnote>5</td>"


def test_dropped_footnote_leaves_a_space() -> None:
    cell = ElementTree.fromstring(_NOTE_BETWEEN)
    assert plain_text(cell, drop_footnotes=True) == "1 5"


def test_kept_footnote_is_set_apart_by_spaces() -> None:
    cell = ElementTree.fromstring(_NOTE_BETWEEN)
    assert plain_text(cell, drop_footnotes=False) == "1 note 5"


def test_dropped_footnote_does_not_make_a_new_dose() -> None:
    paragraph = ElementTree.fromstring(
        f"<paragraph {NS}>Take 1<footnote>see 2.1</footnote>5 mg</paragraph>"
    )
    assert plain_text(paragraph, drop_footnotes=True) == "Take 1 5 mg"


def test_footnote_reference_leaves_a_space() -> None:
    cell = ElementTree.fromstring(f'<td {NS}>1<footnoteRef IDREF="a"/>5</td>')
    assert plain_text(cell, drop_footnotes=True) == "1 5"


# -- a footnote reference is a mark too (audit #54 D1) ----------------------
# A <footnoteRef/> left no trace in text_marked, so "1<footnoteRef/>5" read "15"
# there while the cell text already reads "1 5" (#46). docs/mcp.md tells readers
# to take numbers next to a footnote from text_marked, so it must keep the mark.
def test_a_footnote_reference_is_marked_where_it_sits() -> None:
    assert _marked('Take 1<footnoteRef IDREF="f1"/>5 mg') == "Take 1[footnote: f1]5 mg"
    assert _marked('125<footnoteRef IDREF="f1"/>', in_table=True) == "125[footnote: f1]"
    # A reference that names nothing is still a mark, not nothing.
    assert _marked("1<footnoteRef/>5") == "1[footnote]5"


def _layout(body: str) -> dict:
    root = parse_document_root(
        (
            '<?xml version="1.0" encoding="UTF-8"?><document xmlns="urn:hl7-org:v3">'
            '<component><structuredBody><component><section ID="S1"><code code="34067-9"/>'
            f"<title>T</title><text>{body}</text></section></component></structuredBody>"
            "</component></document>"
        ).encode()
    )
    section = next(e for e in root.iter() if e.tag.endswith("}section"))
    parents = {child: parent for parent in root.iter() for child in parent}
    return section_layout(section, parents=parents, names=footnote_ids(root))


def test_a_cell_lists_the_footnotes_it_refers_to() -> None:
    layout = _layout(
        "<table><tbody><tr><td>1<footnoteRef IDREF=\"f1\"/>5</td><td>2</td></tr></tbody>"
        '<tfoot><tr><td><footnote ID="f1">note</footnote></td></tr></tfoot></table>'
    )
    first, second = layout["tables"][0]["rows"][0]["cells"]
    assert first["text"] == "1 5"
    assert first["text_marked"] == "1[footnote: f1]5"
    assert first["footnote_refs"] == ["f1"]
    assert second["footnote_refs"] == []


def test_the_versions_say_the_output_changed() -> None:
    # 1.2.0 added footnote references (D1); a later change may raise it again (D9: 1.3.0).
    markup = tuple(int(n) for n in MARKUP_VERSION.rsplit("/", 1)[1].split("."))
    assert markup >= (1, 2, 0)
    # 1.4.0 added footnote_refs (D1); a later change may raise it again (D2: 1.5.0).
    major, minor, _ = (int(n) for n in TABLES_SCHEMA_VERSION.rsplit("/", 1)[1].split("."))
    assert (major, minor) >= (1, 4)


def test_a_reference_that_is_not_a_plain_name_keeps_only_the_mark() -> None:
    """Review of D1: an IDREF written out raw could read as other markup."""

    # Would read exactly like the out-of-table footnote "a" whose body is "b".
    assert _marked('1<footnoteRef IDREF="a: b"/>5') == "1[footnote]5"
    assert _marked('1<footnoteRef IDREF="x]y"/>5') == "1[footnote]5"
    assert _marked('1<footnoteRef IDREF="x\\y"/>5') == "1[footnote]5"
    # The made-up name of an unnamed footnote must not be claimable by a reference.
    assert _marked('1<footnoteRef IDREF="fn:1"/>5') == "1[footnote]5"
    assert _marked('1<footnoteRef IDREF="a&#10;- b"/>5') == "1[footnote]5"
    assert _marked('1<footnoteRef IDREF="Ft-1.a_b"/>5') == "1[footnote: Ft-1.a_b]5"


def test_a_cell_keeps_the_stated_reference_and_not_one_inside_a_footnote() -> None:
    layout = _layout(
        "<table><tbody><tr>"
        '<td>A<footnote ID="f1">see<footnoteRef IDREF="f2"/></footnote></td>'
        '<td>1<footnoteRef IDREF="a: b"/>5</td>'
        "<td>x<table><tbody><tr><td>9<footnoteRef IDREF=\"f3\"/></td></tr></tbody></table></td>"
        "</tr></tbody></table>"
    )
    outer = layout["tables"][0]["rows"][0]["cells"]
    # The reference in f1's body belongs to f1, not to the cell.
    assert outer[0]["footnote_refs"] == []
    assert outer[0]["footnote_ids"] == ["f1"]
    # As stated, even when text_marked cannot write it out.
    assert outer[1]["footnote_refs"] == ["a: b"]
    assert outer[1]["text_marked"] == "1[footnote]5"
    # A nested table's reference belongs to the nested table's cell.
    assert outer[2]["footnote_refs"] == []
    inner = layout["tables"][1]["rows"][0]["cells"]
    assert inner[0]["footnote_refs"] == ["f3"]
