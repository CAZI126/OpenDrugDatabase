"""Tables come back as rows and cells, with in-cell footnotes lifted out (fix #1)."""

from xml.etree import ElementTree

import pytest

from odd.core.tables import footnote_ids, section_tables

SPL = """<document xmlns="urn:hl7-org:v3"><component><structuredBody><component><section>
<title>2.3 Renal</title><text><paragraph>Before 15For the table.</paragraph>
<table><caption>TABLE 1. Dose by CrCl</caption>
<thead><tr><th>CrCl</th><th colspan="2">Dose</th></tr></thead>
<tbody>
<tr><td>&gt;15 to 29</td><td>200 to 700</td><td>200 QD</td></tr>
<tr><td>15<footnote ID="fnA">For CrCl &lt;15 reduce in proportion.</footnote></td>
<td>100 to 300</td><td>100 QD</td></tr>
<tr><td rowspan="2">HD</td><td>125<footnote>after each 4 hours</footnote></td>
<td/></tr>
</tbody></table></text>
<component><section><text><table><tbody><tr><td>child</td></tr></tbody></table></text></section></component>
</section></component></structuredBody></component></document>"""


def _tables():
    root = ElementTree.fromstring(SPL)
    parents = {child: parent for parent in root.iter() for child in parent}
    section = next(e for e in root.iter() if e.tag.endswith("}section"))
    return section_tables(section, parents=parents, names=footnote_ids(root))


def test_rows_and_cells_keep_their_shape() -> None:
    (table,) = _tables()  # the child section's table is not this section's
    assert table["caption"] == "TABLE 1. Dose by CrCl"
    assert [row["part"] for row in table["rows"]] == ["thead", "tbody", "tbody", "tbody"]
    assert [c["text"] for c in table["rows"][2]["cells"]] == ["15", "100 to 300", "100 QD"]
    assert table["rows"][0]["cells"][1]["colspan"] == 2
    assert table["rows"][3]["cells"][0]["rowspan"] == 2
    assert table["rows"][3]["cells"][2]["text"] == ""


def test_footnotes_are_lifted_out_and_placed() -> None:
    (table,) = _tables()
    assert table["rows"][2]["cells"][0]["footnote_ids"] == ["fnA"]
    assert table["footnotes"] == [
        {"id": "fnA", "text": "For CrCl <15 reduce in proportion.",
         "text_marked": "For CrCl <15 reduce in proportion.", "row": 2, "col": 0, "where": "cell"},
        {"id": "fn:2", "text": "after each 4 hours",
         "text_marked": "after each 4 hours", "row": 3, "col": 1, "where": "cell"},
    ]


_GLUED = """<document xmlns="urn:hl7-org:v3"><component><structuredBody><component><section>
<title>14 Clinical Studies</title><text><table><tbody>
<tr><td>1<footnote ID="fnX">p &lt; 0.01</footnote>5</td><td>41</td></tr>
</tbody></table></text></section></component></structuredBody></component></document>"""


@pytest.mark.xfail(strict=True, reason="#46: the cell reads 15 once its footnote is lifted out")
def test_cell_text_does_not_join_across_a_lifted_footnote() -> None:
    root = ElementTree.fromstring(_GLUED)
    parents = {child: parent for parent in root.iter() for child in parent}
    section = next(e for e in root.iter() if e.tag.endswith("}section"))
    (table,) = section_tables(section, parents=parents, names=footnote_ids(root))
    assert table["rows"][0]["cells"][0]["text"] == "1 5"
    assert table["rows"][0]["cells"][0]["footnote_ids"] == ["fnX"]
