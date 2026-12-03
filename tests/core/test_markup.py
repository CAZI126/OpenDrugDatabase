"""text_marked (odd-markup/1.0.0) and the cell-text boundary fix (tables 1.1.0)."""

from xml.etree import ElementTree

from odd.core.markup import plain_text, render_marked

NS = 'xmlns="urn:hl7-org:v3"'


def _marked(xml: str, in_table: bool = False) -> str:
    root = ElementTree.fromstring(f"<text {NS}>{xml}</text>")
    names = {
        e: (e.attrib.get("ID") or f"fn-{i}")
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
