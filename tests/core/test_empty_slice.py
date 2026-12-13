"""A --slice that asks for nothing is refused as an input error (audit #54, K3).

``--slice`` returns only what it is asked for: the named ``--section-code``
sections and, with ``--include-drugsfda``, the FDA rows. Asked for neither,
it returned an empty slice that ``run`` called ``verified`` and SUCCESS. The
command line now stops before anything is read or written. A slice that asks
for FDA rows only, or for sections, goes on as before. No version or stored
data change. (A ``--section-name`` with a slice and no code is answered
``no_matching_sections`` by #59, and is left to that answer here.)
"""

from __future__ import annotations

from pathlib import Path

import pytest

from odd.core import cli
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION

PINNED = ["--set-id", ELIQUIS_SET_ID, "--source-version", ELIQUIS_VERSION]
MESSAGE = "--slice needs --section-code or --include-drugsfda"
XFAIL = pytest.mark.xfail(strict=True, reason="a slice that asks for nothing is not refused")


class _WentOn(Exception):
    """Raised by the stand-in pipeline: the command got past its input checks."""


def _main(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str, extra: tuple[str, ...]
) -> None:
    def stand_in(**_kwargs: object) -> None:
        raise _WentOn

    monkeypatch.setattr(cli, "CorePipeline", stand_in)
    drug = ["--drug", "apixaban"] if command == "run" else []
    cli.main(["--data-dir", str(tmp_path / "data"), command, *drug, *PINNED, *extra])


@XFAIL
@pytest.mark.parametrize("command", ["extract", "run"])
@pytest.mark.parametrize(
    "extra",
    [
        ("--slice",),
        ("--slice", "--include-subsections"),
        # FDA rows come only with --include-drugsfda; a number alone asks for none.
        ("--slice", "--application-number", "NDA202155"),
    ],
)
def test_a_slice_that_asks_for_nothing_is_an_input_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    command: str,
    extra: tuple[str, ...],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        _main(monkeypatch, tmp_path, command, extra)

    assert stopped.value.code == 2
    assert MESSAGE in capsys.readouterr().err
    assert not (tmp_path / "data").exists(), "nothing is written"


@pytest.mark.parametrize("command", ["extract", "run"])
@pytest.mark.parametrize(
    "extra",
    [
        ("--slice", "--section-code", "34067-9"),
        ("--slice", "--include-drugsfda"),
        ("--slice", "--include-drugsfda", "--application-number", "NDA202155"),
        ("--slice", "--section-name", "INDICATIONS"),
        ("--index-only",),
        (),
    ],
)
def test_a_request_that_asks_for_something_goes_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str, extra: tuple[str, ...]
) -> None:
    with pytest.raises(_WentOn):
        _main(monkeypatch, tmp_path, command, extra)
