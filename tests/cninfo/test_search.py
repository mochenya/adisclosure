"""CNInfo 查询：表单映射、证券解析、参数校验与风控失败快抛。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl

import httpx2
import pytest

from adisclosure import (
    AnnouncementSource,
    BlockedError,
    CninfoClient,
    DocumentRole,
    Exchange,
    ResponseError,
)
from adisclosure.cninfo.endpoints import ANNOUNCEMENT_URL, TOP_SEARCH_URL, Market
from tests.conftest import MockTransportRecorder, json_response

CHINA_TZ = timezone(timedelta(hours=8))
ANNOUNCEMENT_TIME = datetime(2026, 2, 2, 9, 30, tzinfo=CHINA_TZ)
ANNOUNCEMENT_TIME_MS = int(ANNOUNCEMENT_TIME.timestamp() * 1000)


def _record(**overrides: object) -> dict[str, object]:
    """构造一条脱敏的 CNInfo 公告记录（字段形状来自 M0 live 抽样）。"""
    payload: dict[str, object] = {
        "secCode": "000001",
        "secName": "平安银行",
        "announcementId": "1225275820",
        "announcementTitle": "平安银行：<em>2025年年度报告</em>",
        "announcementTime": ANNOUNCEMENT_TIME_MS,
        "adjunctUrl": "finalpage/2026-02-02/1225275820.PDF",
        "adjunctType": "PDF",
        "pageColumn": "SZZB",
    }
    payload.update(overrides)
    return payload


def _query_response(
    records: list[dict[str, object]], **overrides: object
) -> dict[str, object]:
    payload: dict[str, object] = {
        "announcements": records,
        "totalAnnouncement": len(records),
        "hasMore": False,
        "totalpages": 1,
    }
    payload.update(overrides)
    return payload


def _client(
    recorder: MockTransportRecorder,
    *,
    retries: int = 2,
    inter_page_delay: float = 0.0,
) -> CninfoClient:
    return CninfoClient(
        transport=httpx2.MockTransport(recorder),
        retries=retries,
        inter_page_delay=inter_page_delay,
    )


def _form(request: httpx2.Request) -> dict[str, str]:
    return dict(parse_qsl(request.content.decode("utf-8"), keep_blank_values=True))


def test_keyword_search_form_and_mapping() -> None:
    recorder = MockTransportRecorder([json_response(_query_response([_record()]))])
    client = _client(recorder)
    try:
        result = client.search(
            market="sz",
            keyword=" 年度报告 ",
            start_date="2026-01-01",
            end_date=date(2026, 3, 31),
        )
    finally:
        client.close()

    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "POST"
    assert str(request.url) == ANNOUNCEMENT_URL
    form = _form(request)
    assert form["pageNum"] == "1"
    assert form["pageSize"] == "30"
    assert form["column"] == "szse"
    assert form["plate"] == "sz"
    assert form["tabName"] == "fulltext"
    assert form["stock"] == ""
    assert form["searchkey"] == "年度报告"
    assert form["seDate"] == "2026-01-01~2026-03-31"
    assert form["isHLtitle"] == "true"
    assert form["sortName"] == "" and form["sortType"] == ""

    assert result.source == AnnouncementSource.CNINFO
    assert result.has_more is False
    assert result.total == 1
    assert result.returned == 1
    item = result.items[0]
    assert item.announcement_id == "1225275820"
    assert item.title == "平安银行：2025年年度报告"
    assert item.stock_code == "000001"
    assert item.stock_name == "平安银行"
    assert item.exchange == Exchange.SZSE
    assert item.published_at == ANNOUNCEMENT_TIME
    assert item.published_date == date(2026, 2, 2)
    assert item.documents[0].url == (
        "https://static.cninfo.com.cn/finalpage/2026-02-02/1225275820.PDF"
    )
    assert item.documents[0].role is DocumentRole.MAIN
    assert item.documents[0].media_type == "application/pdf"
    assert isinstance(item.raw, dict)
    assert item.raw["pageColumn"] == "SZZB"


@pytest.mark.parametrize(
    ("market", "column", "plate", "top_plate", "exchange"),
    [
        ("sh", "szse", "sh", "szsh", Exchange.SSE),
        ("sz", "szse", "sz", "szsh", Exchange.SZSE),
        ("bj", "szse", "bj", "szsh", Exchange.BSE),
        ("hk", "hke", "", "hke", Exchange.HKEX),
    ],
)
def test_market_mapping_for_query_and_topsearch(
    market: Market,
    column: str,
    plate: str,
    top_plate: str,
    exchange: Exchange,
) -> None:
    stock_code = "000001"
    recorder = MockTransportRecorder(
        [
            json_response([{"code": stock_code, "orgId": "gssz0000001"}]),
            json_response(_query_response([_record()])),
        ]
    )
    client = _client(recorder)
    try:
        result = client.search(
            market=market,
            stock_code=stock_code,
            start_date="2026-01-01",
            end_date="2026-01-31",
        )
    finally:
        client.close()

    assert len(recorder.requests) == 2
    top_form = _form(recorder.requests[0])
    assert str(recorder.requests[0].url) == TOP_SEARCH_URL
    assert top_form == {
        "keyWord": stock_code,
        "maxNum": "10",
        "plate": top_plate,
    }
    query_form = _form(recorder.requests[1])
    assert query_form["column"] == column
    assert query_form["plate"] == plate
    assert query_form["stock"] == f"{stock_code},gssz0000001"
    assert query_form["searchkey"] == ""
    assert result.items[0].exchange == exchange


def test_empty_conditions_query_full_market() -> None:
    recorder = MockTransportRecorder([json_response(_query_response([_record()]))])
    client = _client(recorder)
    try:
        result = client.search(
            market="sh",
            keyword="   ",
            stock_code="  ",
            start_date="2026-01-01",
            end_date="2026-01-31",
        )
    finally:
        client.close()
    assert len(recorder.requests) == 1
    form = _form(recorder.requests[0])
    assert form["column"] == "szse"
    assert form["plate"] == "sh"
    assert form["stock"] == ""
    assert form["searchkey"] == ""
    assert result.returned == 1


def test_reversed_dates_rejected_before_request() -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    try:
        with pytest.raises(ValueError, match="start_date"):
            client.search(
                market="sz",
                keyword="年报",
                start_date="2026-02-01",
                end_date="2026-01-31",
            )
    finally:
        client.close()
    assert recorder.requests == []


def test_concatenated_stock_code_is_rejected() -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    try:
        with pytest.raises(ValueError, match="单一证券代码"):
            client.search(
                market="sz",
                stock_code="000001,gssz0000001",
                start_date="2026-01-01",
                end_date="2026-01-31",
            )
    finally:
        client.close()
    assert recorder.requests == []


@pytest.mark.parametrize(
    ("kwargs", "exception"),
    [
        ({"limit": 0}, ValueError),
        ({"limit": -1}, ValueError),
        ({"limit": True}, TypeError),
        ({"start_date": datetime(2026, 1, 1)}, TypeError),
        ({"keyword": 123}, TypeError),
    ],
)
def test_invalid_arguments_are_rejected(
    kwargs: dict[str, object], exception: type[Exception]
) -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    base: dict[str, object] = {
        "market": "sz",
        "keyword": "年报",
        "start_date": "2026-01-01",
        "end_date": "2026-01-31",
    }
    base.update(kwargs)
    try:
        with pytest.raises(exception):
            client.search(**base)  # ty: ignore[invalid-argument-type]
    finally:
        client.close()
    assert recorder.requests == []


def test_unresolved_stock_code_raises_response_error() -> None:
    recorder = MockTransportRecorder(
        [json_response([{"code": "600000", "orgId": "gssh0600000"}])]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="无法把股票代码"):
            client.search(
                market="sh",
                stock_code="600519",
                start_date="2026-01-01",
                end_date="2026-01-31",
            )
    finally:
        client.close()
    assert len(recorder.requests) == 1


def test_ambiguous_stock_resolution_raises_response_error() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(
                [
                    {"code": "600519", "orgId": "gssh0600519"},
                    {"code": "600519", "orgId": "gssh0600520"},
                ]
            )
        ]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="多个机构标识"):
            client.search(
                market="sh",
                stock_code="600519",
                start_date="2026-01-01",
                end_date="2026-01-31",
            )
    finally:
        client.close()


def test_waf_block_is_not_retried() -> None:
    recorder = MockTransportRecorder(
        [json_response({}, status=403, headers={"Ws-Action": "deny"})]
    )
    client = _client(recorder)
    try:
        with pytest.raises(BlockedError) as excinfo:
            client.search(
                market="sz",
                keyword="年报",
                start_date="2026-01-01",
                end_date="2026-01-31",
            )
    finally:
        client.close()
    assert excinfo.value.source == AnnouncementSource.CNINFO
    assert "Ws-Action" in str(excinfo.value)
    assert len(recorder.requests) == 1


def test_rate_limit_retry_respects_retry_after() -> None:
    recorder = MockTransportRecorder(
        [
            json_response({}, status=429, headers={"Retry-After": "1.5"}),
            json_response(_query_response([_record()])),
        ]
    )
    client = _client(recorder, retries=1)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    try:
        result = client.search(
            market="sz",
            keyword="年报",
            start_date="2026-01-01",
            end_date="2026-01-31",
        )
    finally:
        client.close()
    assert len(recorder.requests) == 2
    assert sleeps == [1.5]
    assert result.returned == 1
