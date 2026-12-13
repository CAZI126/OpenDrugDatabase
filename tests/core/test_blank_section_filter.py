"""A blank section filter value is refused as an input error (audit #54, K3).

``--section-code ""`` or ``--section-name " "`` used to reach the bundle
builder, which matched no section with it but recorded the filter as empty.
``extract`` then answered ``extracted`` for a bundle with no section, and
``run`` failed its own re-check because the rebuilt bundle held every section.
The command line now stops before anything is read or written, the way a blank
``--application-number`` is refused (#37). Stored data and versions are unchanged.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.core import cli
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION

PINNED = ["--set-id", ELIQUIS_SET_ID, "--source-version", ELIQUIS_VERSION]
XFAIL = pytest.mark.xfail(strict=True, reason="a blank section filter is not refused")

BLANKS = [
    ("--section-code", ""),
    ("--section-code", "   "),
    ("--section-name", ""),
    ("--section-name", " \t"),
    ("--section-code", "34067-9", "--section-code", ""),
    ("--section-name", "INDICATIONS", "--section-name", " "),
    ("--slice", "--section-code", ""),
]


@XFAIL
@pytest.mark.parametrize("command", ["extract", "run"])
@pytest.mark.parametrize("extra", BLANKS)
def test_a_blank_section_filter_is_an_input_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    extra: tuple[str, ...],
) -> None:
    def no_pipeline(**_kwargs: object) -> None:
        raise AssertionError("the command went on to read or fetch")

    monkeypatch.setattr(cli, "CorePipeline", no_pipeline)
    drug = ["--drug", "apixaban"] if command == "run" else []
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--data-dir", str(tmp_path / "data"), command, *drug, *PINNED, *extra])

    assert stopped.value.code == 2
    assert "--section-code and --section-name must not be blank" in capsys.readouterr().err
    assert not (tmp_path / "data").exists(), "nothing is written"
