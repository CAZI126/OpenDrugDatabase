"""A body that fails to read is a NetworkFailure, inside retry (#54 K13).

UrllibTransport read an HTTP error's body inside its ``except HTTPError``
branch, outside the try that turns OS errors into NetworkFailure. A reset or
timeout while reading that body escaped as a bare OSError, so the connector's
retry and attempt record never saw it. ``http.client.IncompleteRead`` is not an
OSError either, so a truncated success body escaped the same way.
"""

from __future__ import annotations

from email.message import Message
from http.client import IncompleteRead
from typing import Any

import pytest

from odd.connectors.dailymed.client import UrllibTransport
from odd.errors import NetworkFailure

URL = "https://dailymed.example/services/v2/spls.json"


class _Body:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    def read(self, *_args: Any) -> bytes:
        raise self.error

    def close(self) -> None:
        pass


class _Response(_Body):
    status = 200
    headers = Message()

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def geturl(self) -> str:
        return URL


class _Opener:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    def open(self, *_args: Any, **_kwargs: Any) -> Any:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _transport(outcome: Any) -> UrllibTransport:
    transport = UrllibTransport()
    transport._opener = _Opener(outcome)  # type: ignore[assignment]
    return transport


def _get(transport: UrllibTransport) -> Any:
    return transport.get(URL, headers={}, timeout=1.0, max_bytes=1024)


@pytest.mark.parametrize(
    "error", [ConnectionResetError("reset"), TimeoutError("slow"), IncompleteRead(b"")]
)
def test_an_error_body_that_fails_to_read_is_a_network_failure(error: BaseException) -> None:
    from urllib.error import HTTPError

    failing = HTTPError(URL, 503, "unavailable", Message(), _Body(error))  # type: ignore[arg-type]
    with pytest.raises(NetworkFailure) as raised:
        _get(_transport(failing))
    assert raised.value.details["status_code"] == 503


def test_a_truncated_success_body_is_a_network_failure() -> None:
    with pytest.raises(NetworkFailure):
        _get(_transport(_Response(IncompleteRead(b"partial"))))


def test_a_reset_while_reading_a_success_body_is_still_a_network_failure() -> None:
    with pytest.raises(NetworkFailure):
        _get(_transport(_Response(ConnectionResetError("reset"))))


class _CountingOpener(_Opener):
    calls = 0

    def open(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        return super().open(*args, **kwargs)


@pytest.mark.parametrize(
    ("status", "tries"),
    [
        pytest.param(
            404,
            1,
            marks=pytest.mark.xfail(strict=True, reason="K13 review: the 404 was retried"),
        ),
        (503, 3),
    ],
)
def test_a_failed_error_body_read_keeps_the_status_retry_rule(status: int, tries: int) -> None:
    # Found in review: a permanent status such as 404 was retried when its
    # body failed to read, because the failure carried no transient flag.
    from urllib.error import HTTPError

    from odd.connectors.dailymed.client import DailyMedConnector

    error = HTTPError(URL, status, "error", Message(), _Body(ConnectionResetError("reset")))  # type: ignore[arg-type]
    opener = _CountingOpener(error)
    transport = UrllibTransport()
    transport._opener = opener  # type: ignore[assignment]
    connector = DailyMedConnector(
        transport=transport, sleep=lambda _seconds: None, max_retries=2
    )
    with pytest.raises(NetworkFailure):
        connector.lookup("apixaban")
    assert opener.calls == tries
