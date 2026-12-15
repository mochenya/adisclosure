"""HTTP 头、状态码与异常映射。"""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

import httpx2
from pydantic import JsonValue

from adisclosure.errors import (
    BlockedError,
    RateLimitError,
    ResponseError,
    ServerError,
    TransportError,
)

if TYPE_CHECKING:
    from adisclosure.models import AnnouncementSource

RETRY_BASE_DELAY_SECONDS = 0.5
RETRY_MAX_DELAY_SECONDS = 4.0
RETRY_AFTER_MAX_DELAY_SECONDS = 60.0


def parse_retry_after_seconds(value: str | None) -> float | None:
    """解析 Retry-After（秒值或 HTTP 日期），限制在 0—60 秒。"""
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    try:
        delay = float(normalized)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(normalized)
        except (TypeError, ValueError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        delay = (retry_at - datetime.now(UTC)).total_seconds()
    return min(max(delay, 0.0), RETRY_AFTER_MAX_DELAY_SECONDS)


def retry_delay_seconds(attempt: int, retry_after: float | None = None) -> float:
    """计算下一次尝试前的等待秒数；Retry-After 优先于指数退避。"""
    if retry_after is not None:
        return min(max(retry_after, 0.0), RETRY_AFTER_MAX_DELAY_SECONDS)
    return min(RETRY_BASE_DELAY_SECONDS * (2**attempt), RETRY_MAX_DELAY_SECONDS)


def raise_for_response_status(
    response: httpx2.Response, *, source: AnnouncementSource
) -> None:
    """把 429/5xx/403 等状态映射为公共错误；2xx 直接放行。"""
    status_code = response.status_code
    if 200 <= status_code < 300:
        return
    retry_after = parse_retry_after_seconds(response.headers.get("Retry-After"))
    if status_code == 403:
        ws_action = response.headers.get("Ws-Action")
        detail = f"，Ws-Action={ws_action}" if ws_action else ""
        raise BlockedError(f"请求被上游风控拦截（HTTP 403{detail}）", source=source)
    if status_code == 429:
        raise RateLimitError(
            "上游返回 HTTP 429 限流", source=source, retry_after=retry_after
        )
    if status_code >= 500:
        raise ServerError(
            f"上游返回 HTTP {status_code} 服务端错误",
            source=source,
            retry_after=retry_after,
        )
    raise ResponseError(f"上游返回非预期状态码 HTTP {status_code}", source=source)


def map_request_error(
    exc: httpx2.RequestError | httpx2.InvalidURL, *, source: AnnouncementSource
) -> Exception:
    """把 HTTPX2 传输异常映射为公共错误；保留底层 cause（由调用方 raise from）。"""
    if isinstance(exc, httpx2.InvalidURL):
        return ValueError(f"非法请求地址：{exc}")
    if isinstance(exc, httpx2.TimeoutException):
        return TransportError(f"网络请求超时：{exc}", source=source)
    return TransportError(f"网络请求失败：{exc}", source=source)


def parse_json_response(
    response: httpx2.Response, *, source: AnnouncementSource
) -> JsonValue:
    """解析响应 JSON；非 JSON 抛 ResponseError 并保留 cause。"""
    try:
        return response.json()
    except ValueError as exc:
        raise ResponseError("上游返回非 JSON 数据", source=source) from exc


__all__ = [
    "RETRY_AFTER_MAX_DELAY_SECONDS",
    "RETRY_BASE_DELAY_SECONDS",
    "RETRY_MAX_DELAY_SECONDS",
    "map_request_error",
    "parse_json_response",
    "parse_retry_after_seconds",
    "raise_for_response_status",
    "retry_delay_seconds",
]
