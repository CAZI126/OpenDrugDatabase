"""odd-tracker #41: active ingredient names from ACTIR and the older SPL shape.

`_extract_active_ingredients` reads names only from ingredient classCode ACTIB/ACTIM.
#35 made the UNII reader also accept ACTIR and the older
activeIngredient/activeIngredientSubstance shape; the name reader still does not, so
levothyroxine (Gold V2 S1-03) and a famotidine Dev label come back with no active
ingredient name (UNKNOWN in the catalog). The defect is pinned here as strict xfail
before any fix; how to version the fix is a PO decision on #41.
"""

from __future__ import annotations

from xml.etree import ElementTree

import pytest

from odd.parsers.spl.parser import (
    _extract_active_ingredients,
    extract_active_ingredient_unii,
    parse_document_root,
)

UNII = 'codeSystem="2.16.840.1.113883.4.9"'


def _root(body: str) -> ElementTree.Element:
    return parse_document_root(
        (
            '<document xmlns="urn:hl7-org:v3"><component><structuredBody/></component>'
            f"<subject>{body}</subject></document>"
        ).encode()
    )


ACTIR = (
    '<ingredient classCode="ACTIR"><ingredientSubstance>'
    f'<code code="9J765S329G" {UNII}/><name>LEVOTHYROXINE SODIUM ANHYDROUS</name>'
    "<activeMoiety><activeMoiety>"
    f'<code code="Q51BO43MG4" {UNII}/><name>LEVOTHYROXINE</name>'
    "</activeMoiety></activeMoiety></ingredientSubstance></ingredient>"
)
# Placeholder codes: only the shape matters here.
OLDER = (
    "<activeIngredient><activeIngredientSubstance>"
    f'<code code="AAAAAAAAAA" {UNII}/><name>FAMOTIDINE</name>'
    "</activeIngredientSubstance></activeIngredient>"
    "<inactiveIngredient><inactiveIngredientSubstance>"
    f'<code code="BBBBBBBBBB" {UNII}/><name>MAGNESIUM STEARATE</name>'
    "</inactiveIngredientSubstance></inactiveIngredient>"
)


def test_actib_names_are_read_today() -> None:
    body = ACTIR.replace('classCode="ACTIR"', 'classCode="ACTIB"')
    assert _extract_active_ingredients(_root(body)) == ("LEVOTHYROXINE SODIUM ANHYDROUS",)


def test_the_unii_reader_already_reads_both_shapes() -> None:
    assert extract_active_ingredient_unii(_root(ACTIR)).substances == ("9J765S329G",)
    assert extract_active_ingredient_unii(_root(OLDER)).substances == ("AAAAAAAAAA",)


@pytest.mark.xfail(strict=True, reason="#41: ACTIR ingredient names are not read")
def test_actir_ingredient_name_is_read() -> None:
    assert _extract_active_ingredients(_root(ACTIR)) == ("LEVOTHYROXINE SODIUM ANHYDROUS",)


@pytest.mark.xfail(strict=True, reason="#41: the older activeIngredient shape is not read")
def test_older_active_ingredient_name_is_read() -> None:
    assert _extract_active_ingredients(_root(OLDER)) == ("FAMOTIDINE",)


def test_inactive_ingredient_names_stay_out() -> None:
    body = ACTIR.replace('classCode="ACTIR"', 'classCode="IACT"')
    assert _extract_active_ingredients(_root(body)) == ()
    assert "MAGNESIUM STEARATE" not in _extract_active_ingredients(_root(OLDER))
