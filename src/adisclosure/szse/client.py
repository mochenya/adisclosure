"""SZSE（深圳证券交易所）公告客户端。"""

from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path
from ssl import SSLContext
from types import TracebackType
from typing import Any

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
from adisclosure.errors import ResponseError
from adisclosure.models import AnnouncementQueryResult, AnnouncementSource
from adisclosure.szse.endpoints import (
    BUILTIN_USER_AGENT,
    CHANNEL_CODE,
    DEFAULT_HEADERS,
    PAGE_SIZE,
    PDF_HEADERS,
    QUERY_URL,
)
from adisclosure.szse.mapping import map_record
from adisclosure.szse.models import SzseQueryResponse


class SzseClient:
    """深交所公告同步客户端。

    Args:
        timeout: 网络超时；默认 10.0 秒，None 禁用网络超时。
        retries: 首次失败后的最大额外尝试次数；默认 2。
        inter_page_delay: 翻页之间的间隔秒数；默认 0.2，0 关闭。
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
            source=AnnouncementSource.SZSE,
            client=http_client,
            retries=self.retries,
            inter_page_delay=self.inter_page_delay,
        )
        self._download_context = AnnouncementDownloadContext(
            session=self._session,
            default_timeout=self.timeout,
            pdf_headers=dict(PDF_HEADERS),
        )

    def close(self) -> None:
        """关闭连接；幂等。"""
        self._session.close()

    def __enter__(self) -> SzseClient:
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
        """按关键词与证券代码查询深交所公告。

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
            按公告身份（annId → id → 正文 URL 摘要）去重后的查询结果。

        Raises:
            ValueError: 搜索条件、日期或 limit 非法。
            ClientClosedError: 原 client 已关闭。
            ResponseError: 上游响应不符合契约或分页无法推进。
        """
        self._session.ensure_open()
        keyword_value, stock_value = normalize_search_terms(keyword, stock_code)
        start, end = validate_date_range(start_date, end_date)
        limit_value = validate_limit(limit)
        effective_timeout = resolve_operation_timeout(timeout, instance=self.timeout)
        effective_retries = resolve_operation_retries(retries, instance=self.retries)

        accumulator = AnnouncementAccumulator(source=AnnouncementSource.SZSE)
        raw_pages: list[dict[str, JsonValue]] = []
        has_more = False
        complete = False
        page_number = 1
        records_seen = 0
        upstream_count = 0
        while True:
            payload = self._session.request_json(
                "POST",
                QUERY_URL,
                params={"random": f"{random.random():.16f}"},
                content=json.dumps(
                    self._build_query_payload(
                        keyword=keyword_value,
                        stock=stock_value,
                        start=start,
                        end=end,
                        page_number=page_number,
                    ),
                    ensure_ascii=False,
                ).encode("utf-8"),
                timeout=effective_timeout,
                retries=effective_retries,
            )
            wire = validate_wire(
                SzseQueryResponse, payload, source=AnnouncementSource.SZSE
            )
            upstream_count = wire.announce_count
            raw_pages.append(payload if isinstance(payload, dict) else {})
            new_identities = 0
            page_truncated = False
            for position, record in enumerate(wire.data):
                records_seen += 1
                if accumulator.add(map_record(record, _raw_record(payload, position))):
                    new_identities += 1
                if limit_value is not None and len(accumulator.items) >= limit_value:
                    page_truncated = position + 1 < len(wire.data)
                    break
            more_pages = wire.announce_count > page_number * PAGE_SIZE
            if limit_value is not None and len(accumulator.items) >= limit_value:
                has_more = page_truncated or more_pages
                complete = not has_more
                break
            if not more_pages:
                complete = True
                break
            if new_identities == 0:
                raise ResponseError(
                    f"SZSE 第 {page_number} 页没有新增公告，但上游声明仍有后续页",
                    source=AnnouncementSource.SZSE,
                )
            self._session.pause()
            page_number += 1

        if complete and records_seen < upstream_count:
            # 上游计数与实收记录矛盾：不能声称已穷尽，也不伪造 total。
            complete = False
            has_more = True

        items = (
            accumulator.items[:limit_value]
            if limit_value is not None
            else list(accumulator.items)
        )
        result = AnnouncementQueryResult(
            source=AnnouncementSource.SZSE,
            items=items,
            total=len(accumulator.items) if complete else None,
            has_more=has_more,
            raw_pages=raw_pages,
        )
        bind_download_context(result.items, self._download_context)
        return result

    def _build_query_payload(
        self,
        *,
        keyword: str | None,
        stock: str | None,
        start: date,
        end: date,
        page_number: int,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "seDate": [start.isoformat(), end.isoformat()],
            "channelCode": [CHANNEL_CODE],
            "pageSize": PAGE_SIZE,
            "pageNum": page_number,
        }
        if keyword is not None:
            payload["searchKey"] = [keyword]
        if stock is not None:
            payload["stock"] = [stock]
        return payload


def _raw_record(payload: JsonValue, position: int) -> dict[str, JsonValue]:
    if not isinstance(payload, dict):
        return {}
    records = payload.get("data")
    if not isinstance(records, list) or position >= len(records):
        return {}
    record = records[position]
    if not isinstance(record, dict):
        return {}
    return record


__all__ = ["SzseClient"]
