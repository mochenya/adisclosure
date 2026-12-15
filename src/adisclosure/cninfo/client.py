"""CNInfo（巨潮资讯）公告客户端。"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from ssl import SSLContext
from types import TracebackType

import httpx2
from pydantic import JsonValue

from adisclosure._internal.downloads import (
    AnnouncementDownloadContext,
    bind_download_context,
)
from adisclosure._internal.mapping import (
    AnnouncementAccumulator,
    validate_wire,
    validate_wire_items,
)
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
from adisclosure.cninfo.endpoints import (
    ANNOUNCEMENT_URL,
    BUILTIN_USER_AGENT,
    DEFAULT_HEADERS,
    DEFAULT_IMPERSONATE,
    MARKET_COLUMN_MAP,
    PAGE_SIZE,
    TAB_NAME,
    TOP_SEARCH_MAX_RESULTS,
    TOP_SEARCH_PLATE_MAP,
    TOP_SEARCH_URL,
    Market,
)
from adisclosure.cninfo.mapping import map_record
from adisclosure.cninfo.models import CninfoQueryResponse, CninfoTopSearchItem
from adisclosure.cninfo.transport import CninfoCurlTransport
from adisclosure.errors import ResponseError
from adisclosure.models import AnnouncementQueryResult, AnnouncementSource


class CninfoClient:
    """巨潮资讯公告同步客户端。

    Args:
        timeout: 网络超时；默认 10.0 秒，None 禁用网络超时。
        retries: 首次失败后的最大额外尝试次数；默认 2。
        inter_page_delay: 分页请求之间的间隔秒数；默认 0.2，0 关闭。
        user_agent: 显式 UA；指纹模式未传时由指纹档位提供身份头。
        verify: TLS 校验配置；指纹模式仅支持 bool 或 CA 文件 Path。
        proxy: 代理地址；None 不使用代理。
        limits: HTTPX2 连接限制；指纹模式不支持显式 limits。
        transport: 自定义 HTTPX2 transport；由本实例独占并在 close 时关闭。
        impersonate: 指纹档位；未传默认 firefox，显式 None 使用普通 HTTPX2 transport。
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
        impersonate: str | Unset | None = UNSET,
    ) -> None:
        self.timeout = validate_timeout(timeout)
        self.retries = validate_retries(retries)
        self.inter_page_delay = validate_inter_page_delay(inter_page_delay)

        if transport is not None:
            if not isinstance(impersonate, Unset):
                raise ValueError(
                    "自定义 transport 时不能显式传 impersonate，指纹由 transport 决定"
                )
            if verify is not None or proxy is not None or limits is not None:
                raise ValueError(
                    "自定义 transport 时不接受 verify/proxy/limits，"
                    "请交由 transport 决定"
                )
            resolved_user_agent = resolve_user_agent(
                user_agent, default=BUILTIN_USER_AGENT
            )
            request_headers = {**DEFAULT_HEADERS, "User-Agent": resolved_user_agent}
            http_client = build_http_client(
                headers=request_headers,
                timeout=self.timeout,
                transport=transport,
            )
        else:
            effective_impersonate = (
                DEFAULT_IMPERSONATE if isinstance(impersonate, Unset) else impersonate
            )
            if effective_impersonate is None:
                resolved_user_agent = resolve_user_agent(
                    user_agent, default=BUILTIN_USER_AGENT
                )
                request_headers = {
                    **DEFAULT_HEADERS,
                    "User-Agent": resolved_user_agent,
                }
                http_client = build_http_client(
                    headers=request_headers,
                    timeout=self.timeout,
                    verify=verify,
                    proxy=proxy,
                    limits=limits,
                )
            else:
                if limits is not None:
                    raise ValueError("指纹 transport 不支持显式 limits")
                resolved_user_agent = resolve_user_agent(user_agent, default=None)
                fingerprint_headers = dict(DEFAULT_HEADERS)
                if resolved_user_agent is not None:
                    fingerprint_headers["User-Agent"] = resolved_user_agent
                http_client = build_http_client(
                    headers=fingerprint_headers,
                    timeout=self.timeout,
                    transport=CninfoCurlTransport(
                        impersonate=effective_impersonate,
                        verify=verify,
                        proxy=proxy,
                    ),
                )
                if resolved_user_agent is None:
                    # 指纹档位提供 UA；移除 HTTPX2 默认 UA，避免身份头冲突。
                    http_client.headers.pop("User-Agent", None)

        self.user_agent = resolved_user_agent
        self._session = Session(
            source=AnnouncementSource.CNINFO,
            client=http_client,
            retries=self.retries,
            inter_page_delay=self.inter_page_delay,
        )
        self._download_context = AnnouncementDownloadContext(
            session=self._session,
            default_timeout=self.timeout,
        )

    def close(self) -> None:
        """关闭连接；幂等。"""
        self._session.close()

    def __enter__(self) -> CninfoClient:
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
        market: Market,
        keyword: str | None = None,
        stock_code: str | None = None,
        start_date: date | str,
        end_date: date | str,
        limit: int | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> AnnouncementQueryResult:
        """按关键词与证券代码查询巨潮公告。

        Args:
            market: 市场范围（sh/sz/bj/hk）；决定上游 column/plate 与证券交易所归属。
            keyword: 标题关键词；None 或空白表示不按关键词筛选。
            stock_code: 单一证券代码（保留前导零）；内部先经 topSearch 解析。
                keyword 与 stock_code 同时为空时查询整个 market。
            start_date: 起始日期（含），date 或 YYYY-MM-DD。
            end_date: 结束日期（含），date 或 YYYY-MM-DD。
            limit: 去重后的最大公告数；None 表示尝试完整取回范围内数据。
            timeout: 本次操作的超时覆盖；未传继承实例，None 禁用超时。
            retries: 本次操作的额外重试次数覆盖；未传继承实例，0 禁用重试。

        Returns:
            按公告身份去重后的查询结果；total 仅在完整穷尽时给出。

        Raises:
            ValueError: 搜索条件、日期或 limit 非法。
            ClientClosedError: 原 client 已关闭。
            ResponseError: 上游响应不符合契约或分页无法推进。
            BlockedError: 上游风控拦截（403）。
        """
        self._session.ensure_open()
        keyword_value, stock_value = normalize_search_terms(keyword, stock_code)
        start, end = validate_date_range(start_date, end_date)
        limit_value = validate_limit(limit)
        effective_timeout = resolve_operation_timeout(timeout, instance=self.timeout)
        effective_retries = resolve_operation_retries(retries, instance=self.retries)

        resolved_stock = (
            self._resolve_stock(
                market,
                stock_value,
                timeout=effective_timeout,
                retries=effective_retries,
            )
            if stock_value is not None
            else ""
        )
        accumulator = AnnouncementAccumulator(source=AnnouncementSource.CNINFO)
        raw_pages: list[dict[str, JsonValue]] = []
        page_number = 1
        complete = False
        has_more = False
        records_seen = 0
        upstream_total = 0
        while True:
            payload = self._session.request_json(
                "POST",
                ANNOUNCEMENT_URL,
                data=self._build_announcement_payload(
                    market=market,
                    keyword=keyword_value,
                    stock=resolved_stock,
                    start=start,
                    end=end,
                    page_number=page_number,
                ),
                timeout=effective_timeout,
                retries=effective_retries,
            )
            wire = validate_wire(
                CninfoQueryResponse, payload, source=AnnouncementSource.CNINFO
            )
            upstream_total = wire.total_announcement
            raw_pages.append(payload if isinstance(payload, dict) else {})
            new_identities = 0
            page_truncated = False
            for position, record in enumerate(wire.announcements):
                records_seen += 1
                if accumulator.add(
                    map_record(record, _raw_record(payload, position), market=market)
                ):
                    new_identities += 1
                if limit_value is not None and len(accumulator.items) >= limit_value:
                    page_truncated = position + 1 < len(wire.announcements)
                    break
            if limit_value is not None and len(accumulator.items) >= limit_value:
                has_more = page_truncated or wire.has_more
                complete = not has_more
                break
            if not wire.has_more:
                complete = True
                break
            if new_identities == 0:
                raise ResponseError(
                    f"CNInfo 第 {page_number} 页没有新增公告，但上游声明仍有后续页",
                    source=AnnouncementSource.CNINFO,
                )
            self._session.pause()
            page_number += 1

        if complete and records_seen < upstream_total:
            # 上游计数与实收记录矛盾：不能声称已穷尽，也不伪造 total。
            complete = False
            has_more = True

        items = (
            accumulator.items[:limit_value]
            if limit_value is not None
            else list(accumulator.items)
        )
        result = AnnouncementQueryResult(
            source=AnnouncementSource.CNINFO,
            items=items,
            total=len(accumulator.items) if complete else None,
            has_more=has_more,
            raw_pages=raw_pages,
        )
        bind_download_context(result.items, self._download_context)
        return result

    def _resolve_stock(
        self,
        market: Market,
        stock_code: str,
        *,
        timeout: TimeoutArg,
        retries: int,
    ) -> str:
        """把单一代码经 topSearch 解析为上游约定的 code,orgId。"""
        payload = self._session.request_json(
            "POST",
            TOP_SEARCH_URL,
            data={
                "keyWord": stock_code,
                "maxNum": str(TOP_SEARCH_MAX_RESULTS),
                "plate": TOP_SEARCH_PLATE_MAP[market],
            },
            timeout=timeout,
            retries=retries,
        )
        items = validate_wire_items(
            CninfoTopSearchItem, payload, source=AnnouncementSource.CNINFO
        )
        exact_matches = [item for item in items if item.code == stock_code]
        if not exact_matches:
            raise ResponseError(
                f"CNInfo 无法把股票代码 {stock_code} 解析为机构标识",
                source=AnnouncementSource.CNINFO,
            )
        org_ids = {item.org_id for item in exact_matches}
        if len(org_ids) != 1:
            raise ResponseError(
                f"CNInfo 股票代码 {stock_code} 解析出多个机构标识",
                source=AnnouncementSource.CNINFO,
            )
        return f"{stock_code},{next(iter(org_ids))}"

    def _build_announcement_payload(
        self,
        *,
        market: Market,
        keyword: str | None,
        stock: str,
        start: date,
        end: date,
        page_number: int,
    ) -> dict[str, str]:
        column, plate = MARKET_COLUMN_MAP[market]
        return {
            "pageNum": str(page_number),
            "pageSize": str(PAGE_SIZE),
            "column": column,
            "tabName": TAB_NAME,
            "plate": plate,
            "stock": stock,
            "searchkey": keyword or "",
            "secid": "",
            "category": "",
            "trade": "",
            "seDate": f"{start.isoformat()}~{end.isoformat()}",
            "sortName": "",
            "sortType": "",
            "isHLtitle": "true",
        }


def _raw_record(payload: JsonValue, position: int) -> dict[str, JsonValue]:
    if not isinstance(payload, dict):
        return {}
    records = payload.get("announcements")
    if not isinstance(records, list) or position >= len(records):
        return {}
    record = records[position]
    if not isinstance(record, dict):
        return {}
    return record


__all__ = ["CninfoClient"]
