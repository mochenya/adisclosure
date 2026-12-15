"""重试策略、Retry-After 解析与退避。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from adisclosure import (
    RateLimitError,
    ResponseError,
    ServerError,
    TransportError,
)
from adisclosure._internal.http import parse_retry_after_seconds, retry_delay_seconds
from adisclosure._internal.retry import retry_call
from adisclosure.models import AnnouncementSource


def test_retry_delay_prefers_retry_after() -> None:
    assert retry_delay_seconds(0, 2.0) == 2.0
    assert retry_delay_seconds(5, 2.0) == 2.0


def test_retry_delay_exponential_with_cap() -> None:
    assert retry_delay_seconds(0) == 0.5
    assert retry_delay_seconds(1) == 1.0
    assert retry_delay_seconds(2) == 2.0
    assert retry_delay_seconds(3) == 4.0
    assert retry_delay_seconds(10) == 4.0


def test_parse_retry_after_variants() -> None:
    assert parse_retry_after_seconds("5") == 5.0
    assert parse_retry_after_seconds("-3") == 0.0
    assert parse_retry_after_seconds("  ") is None
    assert parse_retry_after_seconds("garbage") is None
    assert parse_retry_after_seconds("999") == 60.0
    past = datetime.now(UTC) - timedelta(seconds=10)
    assert parse_retry_after_seconds(past.strftime("%a, %d %b %Y %H:%M:%S GMT")) == 0.0
    future = datetime.now(UTC) + timedelta(seconds=30)
    parsed = parse_retry_after_seconds(future.strftime("%a, %d %b %Y %H:%M:%S GMT"))
    assert parsed is not None and 25.0 <= parsed <= 31.0


def test_retry_call_retries_only_retryable_errors() -> None:
    sleeps: list[float] = []
    attempts = {"count": 0}

    def flaky() -> str:
        attempts["count"] += 1
        if attempts["count"] <= 2:
            raise TransportError("net", source=AnnouncementSource.CNINFO)
        return "ok"

    result = retry_call(
        flaky, retries=2, source=AnnouncementSource.CNINFO, sleeper=sleeps.append
    )
    assert result == "ok"
    assert attempts["count"] == 3
    assert sleeps == [0.5, 1.0]


def test_retry_call_exhausts_attempts() -> None:
    sleeps: list[float] = []

    def always_fail() -> str:
        raise ServerError("500", source=AnnouncementSource.SZSE)

    with pytest.raises(ServerError):
        retry_call(
            always_fail,
            retries=2,
            source=AnnouncementSource.SZSE,
            sleeper=sleeps.append,
        )
    assert sleeps == [0.5, 1.0]


def test_retry_call_does_not_retry_non_retryable() -> None:
    sleeps: list[float] = []
    attempts = {"count": 0}

    def fail() -> str:
        attempts["count"] += 1
        raise ResponseError("bad payload", source=AnnouncementSource.SSE)

    with pytest.raises(ResponseError):
        retry_call(
            fail, retries=2, source=AnnouncementSource.SSE, sleeper=sleeps.append
        )
    assert attempts["count"] == 1
    assert sleeps == []


def test_retry_call_respects_rate_limit_retry_after() -> None:
    sleeps: list[float] = []
    attempts = {"count": 0}

    def limited() -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RateLimitError("429", source=AnnouncementSource.SSE, retry_after=2.5)
        return "ok"

    assert (
        retry_call(
            limited, retries=1, source=AnnouncementSource.SSE, sleeper=sleeps.append
        )
        == "ok"
    )
    assert sleeps == [2.5]
