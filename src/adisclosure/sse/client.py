"""SSE（上海证券交易所）公告客户端。"""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from ssl import SSLContext
from types import TracebackType
from typing import cast

import httpx2
from pydantic import JsonValue

from adisclosure._internal.downloads import (
    AnnouncementDownloadContext,
    bind_download_context,
)
from adisclosure._internal.mapping import AnnouncementAccumulator, validate_wire
from adisclosure._internal.params import (
    normalize_search_terms,
    validate_date_range,
    validate_limit,
)
from adisclosure._internal.session import (
    DEFAULT_INTER_PAGE_DELAY_SECONDS,
    DEFAULT_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    Session,
    build_http_client,
    resolve_operation_retries,
    resolve_operation_timeout,
    resolve_user_agent,
    validate_inter_page_delay,
    validate_retries,
    validate_timeout,
)
from adisclosure._options import UNSET, TimeoutArg, Unset
from adisclosure.errors import RateLimitError, ResponseError
from adisclosure.models import AnnouncementQueryResult, AnnouncementSource
from adisclosure.sse.challenge import SseChallengeSolver
from adisclosure.sse.endpoints import (
    BUILTIN_USER_AGENT,
    DEFAULT_HEADERS,
    MAX_KEYWORD_ONLY_DAYS,
    PAGE_SIZE,
    PDF_HEADERS,
    QUERY_URL,
)
from adisclosure.sse.mapping import map_group, split_group
from adisclosure.sse.models import SseBulletinFile, SseQueryResponse


class SseClient:
    """上交所公告同步客户端。

    Args:
        timeout: 网络超时；默认 10.0 秒，None 禁用网络超时。
        retries: 首次失败后的最大额外尝试次数；默认 2。
        inter_page_delay: 翻页与拆窗之间的间隔秒数；默认 0.2，0 关闭。
        user_agent: 显式 UA；None 使用源默认浏览器 UA，空白字符串非法。
        verify: TLS 校验配置；None 使用 HTTPX2 默认受信策略。
        proxy: 代理地址；None 不使用代理。
        limits: HTTPX2 连接限制；None 使用 HTTPX2 默认值。
        transport: 自定义 HTTPX2 transport；由本实例独占并在 close 时关闭。
    """

    def __init__(
        self,
        *,
        timeout: TimeoutArg = DEFAULT_TIMEOUT_SECONDS,
        retries: int = DEFAULT_RETRIES,
        inter_page_delay: float = DEFAULT_INTER_PAGE_DELAY_SECONDS,
        user_agent: str | None = None,
        verify: bool | SSLContext | Path | None = None,
        proxy: str | None = None,
        limits: httpx2.Limits | None = None,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        self.timeout = validate_timeout(timeout)
        self.retries = validate_retries(retries)
        self.inter_page_delay = validate_inter_page_delay(inter_page_delay)
        resolved_user_agent = resolve_user_agent(user_agent, default=BUILTIN_USER_AGENT)
        self.user_agent = resolved_user_agent
        request_headers = {**DEFAULT_HEADERS, "User-Agent": resolved_user_agent}

        if transport is not None:
            if verify is not None or proxy is not None or limits is not None:
                raise ValueError(
                    "自定义 transport 时不接受 verify/proxy/limits，"
                    "请交由 transport 决定"
                )
            http_client = build_http_client(
                headers=request_headers,
                timeout=self.timeout,
                transport=transport,
                follow_redirects=True,
            )
        else:
            http_client = build_http_client(
                headers=request_headers,
                timeout=self.timeout,
                verify=verify,
                proxy=proxy,
                limits=limits,
                follow_redirects=True,
            )

        self._session = Session(
            source=AnnouncementSource.SSE,
            client=http_client,
            retries=self.retries,
            inter_page_delay=self.inter_page_delay,
        )
        self._download_context = AnnouncementDownloadContext(
            session=self._session,
            default_timeout=self.timeout,
            pdf_headers=dict(PDF_HEADERS),
            challenge_solver=SseChallengeSolver(),
        )

    def close(self) -> None:
        """关闭连接；幂等。"""
        self._session.close()

    def __enter__(self) -> SseClient:
        self._session.ensure_open()
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _tb: TracebackType | None,
    ) -> None:
        self.close()

    def search(
        self,
        *,
        keyword: str | None = None,
        stock_code: str | None = None,
        start_date: date | str,
        end_date: date | str,
        limit: int | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> AnnouncementQueryResult:
        """按关键词与证券代码查询上交所公告。

        全市场查询（未指定 stock_code）会按 90 天拆窗，窗口首尾包含且相邻不重叠。

        Args:
            keyword: 标题关键词；None 或空白表示不按关键词筛选。
            stock_code: 单一证券代码（保留前导零）。
                keyword 与 stock_code 同时为空时查询全市场。
            start_date: 起始日期（含），date 或 YYYY-MM-DD。
            end_date: 结束日期（含），date 或 YYYY-MM-DD。
            limit: 去重后的最大公告数；None 表示尝试完整取回范围内数据。
            timeout: 本次操作的超时覆盖；未传继承实例，None 禁用超时。
            retries: 本次操作的额外重试次数覆盖；未传继承实例，0 禁用重试。

        Returns:
            按公告身份（组标识或正文 URL 摘要）去重后的查询结果。

        Raises:
            ValueError: 搜索条件、日期或 limit 非法。
            ClientClosedError: 原 client 已关闭。
            ResponseError: 上游响应不符合契约或分页无法推进。
            RateLimitError: 上游返回限流或括号包裹的错误响应。
        """
        self._session.ensure_open()
        keyword_value, stock_value = normalize_search_terms(keyword, stock_code)
        start, end = validate_date_range(start_date, end_date)
        limit_value = validate_limit(limit)
        effective_timeout = resolve_operation_timeout(timeout, instance=self.timeout)
        effective_retries = resolve_operation_retries(retries, instance=self.retries)

        windows = _iter_query_windows(start, end, split_windows=stock_value is None)
        accumulator = AnnouncementAccumulator(source=AnnouncementSource.SSE)
        raw_pages: list[dict[str, JsonValue]] = []
        has_more = False
        stopped_for_limit = False
        first_request = True
        for window_index, (window_start, window_end) in enumerate(windows):
            page_number = 1
            while True:
                if not first_request:
                    self._session.pause()
                first_request = False
                payload = self._session.request_json(
                    "GET",
                    QUERY_URL,
                    params=self._build_query_params(
                        keyword=keyword_value,
                        stock=stock_value,
                        start=window_start,
                        end=window_end,
                        page_number=page_number,
                    ),
                    timeout=effective_timeout,
                    retries=effective_retries,
                    parse=partial(_parse_query_json, source=AnnouncementSource.SSE),
                )
                wire = validate_wire(
                    SseQueryResponse, payload, source=AnnouncementSource.SSE
                )
                raw_pages.append(payload if isinstance(payload, dict) else {})
                units: list[tuple[list[SseBulletinFile], list[JsonValue]]] = []
                for index, group in enumerate(wire.result):
                    units.extend(split_group(group, _raw_group(payload, index)))
                new_identities = 0
                page_truncated = False
                for position, (files, raw_group) in enumerate(units):
                    if accumulator.add(map_group(files, raw_group)):
                        new_identities += 1
                    if (
                        limit_value is not None
                        and len(accumulator.items) >= limit_value
                    ):
                        page_truncated = position + 1 < len(units)
                        break
                if limit_value is not None and len(accumulator.items) >= limit_value:
                    has_more = (
                        page_truncated
                        or not _page_count_exhausted(wire)
                        or window_index + 1 < len(windows)
                    )
                    stopped_for_limit = True
                    break
                if _page_count_exhausted(wire):
                    break
                if new_identities == 0:
                    window_label = window_index + 1
                    raise ResponseError(
                        f"SSE 第 {window_label} 个窗口第 {page_number} 页"
                        "没有新增公告，但上游声明仍有后续页",
                        source=AnnouncementSource.SSE,
                    )
                page_number += 1
            if stopped_for_limit:
                break

        complete = not stopped_for_limit or not has_more
        items = (
            accumulator.items[:limit_value]
            if limit_value is not None
            else list(accumulator.items)
        )
        result = AnnouncementQueryResult(
            source=AnnouncementSource.SSE,
            items=items,
            total=len(accumulator.items) if complete else None,
            has_more=has_more,
            raw_pages=raw_pages,
        )
        bind_download_context(result.items, self._download_context)
        return result

    def _build_query_params(
        self,
        *,
        keyword: str | None,
        stock: str | None,
        start: date,
        end: date,
        page_number: int,
    ) -> dict[str, str]:
        params = {
            "START_DATE": start.isoformat(),
            "END_DATE": end.isoformat(),
            "TITLE": keyword or "",
            "isPagination": "true",
            "pageHelp.pageNo": str(page_number),
            "pageHelp.pageSize": str(PAGE_SIZE),
            "pageHelp.beginPage": str(page_number),
            "pageHelp.cacheSize": "1",
        }
        if stock is not None:
            params["SECURITY_CODE"] = stock
        return params


def _iter_query_windows(
    start: date, end: date, *, split_windows: bool
) -> list[tuple[date, date]]:
    """按 90 天拆窗；窗口首尾包含且相邻不重叠。"""
    if not split_windows:
        return [(start, end)]
    windows: list[tuple[date, date]] = []
    current_start = start
    while current_start <= end:
        current_end = min(
            current_start + timedelta(days=MAX_KEYWORD_ONLY_DAYS - 1), end
        )
        windows.append((current_start, current_end))
        current_start = current_end + timedelta(days=1)
    return windows


def _page_count_exhausted(response: SseQueryResponse) -> bool:
    """页计数是否已穷尽；pageCount 缺失时视为已穷尽。"""
    page_count = response.page_help.page_count or 0
    return response.page_help.page_no >= page_count


def _raw_group(payload: JsonValue, index: int) -> list[JsonValue]:
    if not isinstance(payload, dict):
        return []
    result = payload.get("result")
    if not isinstance(result, list) or index >= len(result):
        return []
    item = result[index]
    if isinstance(item, list):
        return item
    if isinstance(item, dict):
        return [item]
    return []


def _parse_query_json(
    response: httpx2.Response, *, source: AnnouncementSource
) -> JsonValue:
    """解析 SSE 查询响应；括号包裹的错误响应映射为 RateLimitError。"""
    text = response.text.strip()
    if text.startswith("("):
        try:
            payload = json.loads(text.strip("()"))
        except json.JSONDecodeError as exc:
            raise ResponseError(
                "SSE 返回被括号包裹的非 JSON 数据", source=source
            ) from exc
        if isinstance(payload, dict):
            mapping = cast("dict[str, object]", payload)
            detail = mapping.get("error") or mapping.get("errorType") or mapping
        else:
            detail = payload
        raise RateLimitError(f"SSE 返回被包裹的错误响应：{detail}", source=source)
    try:
        return response.json()
    except ValueError as exc:
        raise ResponseError("SSE 返回非 JSON 数据", source=source) from exc


__all__ = ["SseClient"]
