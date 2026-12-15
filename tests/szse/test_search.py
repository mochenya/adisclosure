"""SZSE 查询：JSON 载荷、请求头、参数校验与错误分类。"""

from __future__ import annotations

import json
from datetime import date, datetime

import httpx2
import pytest

from adisclosure import (
    AnnouncementSource,
    ResponseError,
    SzseClient,
)
from adisclosure.szse.endpoints import QUERY_URL
from tests.conftest import MockTransportRecorder, json_response, text_response


def _record(**overrides: object) -> dict[str, object]:
    """脱敏的 SZSE 公告记录（字段形状来自 M0 live 抽样）。"""
    payload: dict[str, object] = {
        "id": "ab2cb73f-cb7c-4a2b-aca1-861161862193",
        "annId": 1225269298,
        "title": "豆神教育：关于公司董事增持公司股份的公告",
        "publishTime": "2026-04-30 18:49:39",
        "attachPath": "/disc/disk03/finalpage/2026-04-30/test.PDF",
        "attachFormat": "PDF",
        "secCode": ["300010"],
        "secName": ["豆神教育"],
    }
    payload.update(overrides)
    return payload


def _query_response(
    records: list[dict[str, object]], **overrides: object
) -> dict[str, object]:
    payload: dict[str, object] = {
        "announceCount": len(records),
        "data": records,
    }
    payload.update(overrides)
    return payload


def _client(
    recorder: MockTransportRecorder,
    *,
    retries: int = 2,
    inter_page_delay: float = 0.0,
    user_agent: str | None = None,
) -> SzseClient:
    return SzseClient(
        transport=httpx2.MockTransport(recorder),
        retries=retries,
        inter_page_delay=inter_page_delay,
        user_agent=user_agent,
    )


@pytest.mark.parametrize(
    ("keyword", "stock", "expected_search", "expected_stock"),
    [
        (None, None, None, None),
        (None, "300010", None, ["300010"]),
        ("增持", None, ["增持"], None),
        (" 增持 ", "300010", ["增持"], ["300010"]),
    ],
)
def test_query_payload_combinations(
    keyword: str | None,
    stock: str | None,
    expected_search: list[str] | None,
    expected_stock: list[str] | None,
) -> None:
    recorder = MockTransportRecorder([json_response(_query_response([_record()]))])
    client = _client(recorder)
    try:
        result = client.search(
            keyword=keyword,
            stock_code=stock,
            start_date=date(2026, 4, 22),
            end_date="2026-05-04",
        )
    finally:
        client.close()

    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "POST"
    assert str(request.url.copy_with(query=None)) == QUERY_URL
    assert request.url.params.get("random")
    assert request.headers["Content-Type"] == "application/json; charset=UTF-8"
    payload = json.loads(request.content)
    assert payload["seDate"] == ["2026-04-22", "2026-05-04"]
    assert payload["channelCode"] == ["listedNotice_disc"]
    assert payload["pageSize"] == 50
    assert payload["pageNum"] == 1
    assert payload.get("searchKey") == expected_search
    assert payload.get("stock") == expected_stock

    assert result.source == AnnouncementSource.SZSE
    item = result.items[0]
    assert item.announcement_id == "1225269298"
    assert item.stock_code == "300010"
    assert item.stock_name == "豆神教育"
    assert item.documents[0].url == (
        "https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-04-30/test.PDF"
    )


def test_explicit_user_agent_is_sent() -> None:
    recorder = MockTransportRecorder([json_response(_query_response([_record()]))])
    client = _client(recorder, user_agent="TestUA/1.0")
    try:
        client.search(keyword="增持", start_date="2026-04-22", end_date="2026-05-04")
    finally:
        client.close()
    assert recorder.requests[0].headers["User-Agent"] == "TestUA/1.0"


def test_non_json_response_maps_to_response_error() -> None:
    recorder = MockTransportRecorder([text_response("<html>error</html>")])
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="非 JSON"):
            client.search(
                keyword="增持", start_date="2026-04-22", end_date="2026-05-04"
            )
    finally:
        client.close()


def test_rate_limit_retry_respects_retry_after() -> None:
    recorder = MockTransportRecorder(
        [
            json_response({}, status=429, headers={"Retry-After": "2"}),
            json_response(_query_response([_record()])),
        ]
    )
    client = _client(recorder, retries=1)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    try:
        result = client.search(
            keyword="增持", start_date="2026-04-22", end_date="2026-05-04"
        )
    finally:
        client.close()
    assert len(recorder.requests) == 2
    assert sleeps == [2.0]
    assert result.returned == 1


def test_empty_conditions_query_full_market() -> None:
    recorder = MockTransportRecorder([json_response(_query_response([_record()]))])
    client = _client(recorder)
    try:
        result = client.search(
            keyword=" ",
            stock_code=" ",
            start_date="2026-04-22",
            end_date="2026-05-04",
        )
    finally:
        client.close()
    assert len(recorder.requests) == 1
    payload = json.loads(recorder.requests[0].content)
    assert "searchKey" not in payload
    assert "stock" not in payload
    assert result.returned == 1


def test_reversed_dates_rejected_before_request() -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    try:
        with pytest.raises(ValueError, match="start_date"):
            client.search(
                keyword="增持", start_date="2026-05-04", end_date="2026-04-22"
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
                stock_code="300010,xyz",
                start_date="2026-04-22",
                end_date="2026-05-04",
            )
    finally:
        client.close()
    assert recorder.requests == []


@pytest.mark.parametrize(
    ("kwargs", "exception"),
    [
        ({"limit": -1}, ValueError),
        ({"limit": True}, TypeError),
        ({"start_date": datetime(2026, 4, 22)}, TypeError),
    ],
)
def test_invalid_arguments_are_rejected(
    kwargs: dict[str, object], exception: type[Exception]
) -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    base: dict[str, object] = {
        "keyword": "增持",
        "start_date": "2026-04-22",
        "end_date": "2026-05-04",
    }
    base.update(kwargs)
    try:
        with pytest.raises(exception):
            client.search(**base)  # ty: ignore[invalid-argument-type]
    finally:
        client.close()
    assert recorder.requests == []
