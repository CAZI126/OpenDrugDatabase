"""#32 criterion 1 (#23 D7): a locator that does not resolve stops the slice.

A slice reads each returned section's tables again from the preserved bytes.
The section came from those same bytes, so its locator always resolves; if it
ever did not, an empty table list would be a silent false answer. This pins
that it is an error instead, naming the locator.
"""

from __future__ import annotations

from typing import Any

import pytest

from odd.core.selective import _with_tables
from odd.errors import ProvenanceValidationFailure
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline


def _returned_item(tmp_path: Any) -> tuple[Any, dict[str, Any]]:
    core = pipeline(tmp_path)
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    piece = core.extract(
        ELIQUIS_SET_ID,
        ELIQUIS_VERSION,
        slice_only=True,
        section_codes=("34067-9",),
        offline=True,
        write=False,
    ).payload
    raw = core.raw_store.resolve(ELIQUIS_SET_ID, ELIQUIS_VERSION)
    return raw, piece["label_evidence"][0]


def test_a_resolving_locator_gets_its_layout(tmp_path: Any) -> None:
    raw, item = _returned_item(tmp_path)
    fresh = {"evidence": {"xml_locator": item["evidence"]["xml_locator"]}}

    _with_tables([fresh], raw)

    assert fresh["tables"] == item["tables"]
    assert fresh["text_marked"] == item["text_marked"]


def test_a_locator_that_does_not_resolve_is_an_error_not_an_empty_answer(
    tmp_path: Any,
) -> None:
    raw, item = _returned_item(tmp_path)
    missing = item["evidence"]["xml_locator"] + "/section[999]"
    stray = {"evidence": {"xml_locator": missing}}

    with pytest.raises(ProvenanceValidationFailure) as stopped:
        _with_tables([stray], raw)

    assert stopped.value.details == {"xml_locator": missing}
    assert "tables" not in stray
