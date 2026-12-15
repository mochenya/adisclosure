"""公共错误契约与 HTTP 状态、传输异常映射。"""

from __future__ import annotations

import httpx2
import pytest

from adisclosure import (
    AmbiguousSecurityError,
    AnnouncementError,
    BlockedError,
    ChallengeError,
    ClientClosedError,
    DownloadError,
    RateLimitError,
    ResponseError,
    RetryableError,
    ServerError,
    TransportError,
    UnboundAnnouncementError,
    UnsupportedDocumentError,
)
from adisclosure._internal.http import map_request_error, raise_for_response_status
from adisclosure.models import AnnouncementSource


def _response(status: int, headers: dict[str, str] | None = None) -> httpx2.Response:
    return httpx2.Response(status, headers=headers)


def test_error_hierarchy() -> None:
    for error_type in (TransportError, RateLimitError, ServerError):
        assert issubclass(error_type, RetryableError)
    for error_type in (
        BlockedError,
        ChallengeError,
        ClientClosedError,
        ResponseError,
        AmbiguousSecurityError,
        UnboundAnnouncementError,
        UnsupportedDocumentError,
        DownloadError,
    ):
        assert issubclass(error_type, AnnouncementError)
    assert issubclass(ChallengeError, BlockedError)
    assert not issubclass(BlockedError, RetryableError)
    assert not issubclass(ResponseError, RetryableError)


def test_error_defaults() -> None:
    assert AnnouncementError("boom").source is None
    assert RetryableError("boom").retry_after is None
    error = RateLimitError("boom", source=AnnouncementSource.CNINFO, retry_after=1.5)
    assert error.source is AnnouncementSource.CNINFO
    assert error.retry_after == 1.5
    assert str(error) == "boom"


@pytest.mark.parametrize("status", [200, 204, 299])
def test_success_status_passes_through(status: int) -> None:
    raise_for_response_status(_response(status), source=AnnouncementSource.CNINFO)


def test_403_maps_to_blocked_error_with_ws_action() -> None:
    response = _response(403, {"Ws-Action": "login"})
    with pytest.raises(BlockedError) as excinfo:
        raise_for_response_status(response, source=AnnouncementSource.CNINFO)
    assert excinfo.value.source is AnnouncementSource.CNINFO
    assert "HTTP 403" in str(excinfo.value)
    assert "Ws-Action=login" in str(excinfo.value)
    assert not isinstance(excinfo.value, RetryableError)


def test_403_without_ws_action_omits_detail() -> None:
    with pytest.raises(BlockedError) as excinfo:
        raise_for_response_status(_response(403), source=AnnouncementSource.SSE)
    assert "Ws-Action" not in str(excinfo.value)
    assert excinfo.value.source is AnnouncementSource.SSE


def test_429_maps_to_retryable_rate_limit_with_retry_after() -> None:
    response = _response(429, {"Retry-After": "2.5"})
    with pytest.raises(RateLimitError) as excinfo:
        raise_for_response_status(response, source=AnnouncementSource.SZSE)
    assert isinstance(excinfo.value, RetryableError)
    assert excinfo.value.source is AnnouncementSource.SZSE
    assert excinfo.value.retry_after == 2.5


def test_429_clamps_retry_after_to_upper_bound() -> None:
    with pytest.raises(RateLimitError) as excinfo:
        raise_for_response_status(
            _response(429, {"Retry-After": "999"}), source=AnnouncementSource.CNINFO
        )
    assert excinfo.value.retry_after == 60.0


def test_5xx_maps_to_retryable_server_error() -> None:
    response = _response(503, {"Retry-After": "1"})
    with pytest.raises(ServerError) as excinfo:
        raise_for_response_status(response, source=AnnouncementSource.CNINFO)
    assert isinstance(excinfo.value, RetryableError)
    assert excinfo.value.retry_after == 1.0
    assert "503" in str(excinfo.value)


def test_other_status_maps_to_non_retryable_response_error() -> None:
    with pytest.raises(ResponseError) as excinfo:
        raise_for_response_status(_response(404), source=AnnouncementSource.SSE)
    assert "404" in str(excinfo.value)
    assert excinfo.value.source is AnnouncementSource.SSE
    assert not isinstance(excinfo.value, RetryableError)


@pytest.mark.parametrize(
    "exc_type",
    [httpx2.TimeoutException, httpx2.ConnectError, httpx2.ProxyError],
)
def test_transport_exceptions_map_to_transport_error(
    exc_type: type[httpx2.RequestError],
) -> None:
    original = exc_type("boom")
    mapped = map_request_error(original, source=AnnouncementSource.CNINFO)
    assert isinstance(mapped, TransportError)
    assert isinstance(mapped, RetryableError)
    assert mapped.source is AnnouncementSource.CNINFO
    assert "boom" in str(mapped)


def test_mapped_transport_error_keeps_cause_when_raised() -> None:
    original = httpx2.ConnectError("conn refused")
    mapped = map_request_error(original, source=AnnouncementSource.CNINFO)
    with pytest.raises(TransportError) as excinfo:
        raise mapped from original
    assert excinfo.value.__cause__ is original


def test_invalid_url_maps_to_value_error() -> None:
    mapped = map_request_error(
        httpx2.InvalidURL("bad url"), source=AnnouncementSource.SSE
    )
    assert isinstance(mapped, ValueError)
    assert not isinstance(mapped, AnnouncementError)
