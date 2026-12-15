"""SSE 查询：请求参数、来源头、错误响应与参数校验。"""

from __future__ import annotations

from datetime import date, datetime

import httpx2
import pytest

from adisclosure import (
    AnnouncementSource,
    BlockedError,
    RateLimitError,
    ResponseError,
    SseClient,
)
from adisclosure.sse.endpoints import QUERY_URL
from tests.conftest import MockTransportRecorder, json_response, text_response


def _file(**overrides: object) -> dict[str, object]:
    """脱敏的 SSE 文件记录（字段形状来自 M0 live 抽样）。"""
    payload: dict[str, object] = {
        "ORG_BULLETIN_ID": "BULLETIN-1",
        "ORG_FILE_TYPE": 0,
        "SECURITY_CODE": "600000",
        "SECURITY_NAME": "浦发银行",
        "SSEDATE": "2026-01-02",
        "TITLE": "浦发银行：2025年年度报告",
        "URL": "/disclosure/listedinfo/announcement/c/600000_20260102_ABCD.pdf",
    }
    payload.update(overrides)
    return payload


def page(
    groups: list[list[dict[str, object]]],
    *,
    page_no: int = 1,
    page_count: int = 1,
) -> dict[str, object]:
    return {
        "pageHelp": {
            "pageNo": page_no,
            "pageCount": page_count,
            "total": sum(len(group) for group in groups),
            "pageSize": 100,
        },
        "result": groups,
    }


def _client(
    recorder: MockTransportRecorder,
    *,
    retries: int = 2,
    inter_page_delay: float = 0.0,
    user_agent: str | None = None,
) -> SseClient:
    return SseClient(
        transport=httpx2.MockTransport(recorder),
        retries=retries,
        inter_page_delay=inter_page_delay,
        user_agent=user_agent,
    )


@pytest.mark.parametrize(
    ("keyword", "stock", "expected_title", "expected_stock"),
    [
        (None, None, "", None),
        (None, "600000", "", "600000"),
        ("报告", None, "报告", None),
        (" 报告 ", "600000", "报告", "600000"),
    ],
)
def test_query_params_for_keyword_and_stock_combinations(
    keyword: str | None,
    stock: str | None,
    expected_title: str,
    expected_stock: str | None,
) -> None:
    recorder = MockTransportRecorder([json_response(page([[_file()]]))])
    client = _client(recorder)
    try:
        result = client.search(
            keyword=keyword,
            stock_code=stock,
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
    finally:
        client.close()

    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "GET"
    assert str(request.url.copy_with(query=None)) == QUERY_URL
    params = dict(request.url.params)
    assert params["START_DATE"] == "2026-01-01"
    assert params["END_DATE"] == "2026-01-05"
    assert params["TITLE"] == expected_title
    assert params["isPagination"] == "true"
    assert params["pageHelp.pageNo"] == "1"
    assert params["pageHelp.pageSize"] == "100"
    assert params["pageHelp.beginPage"] == "1"
    assert params["pageHelp.cacheSize"] == "1"
    if expected_stock is None:
        assert "SECURITY_CODE" not in params
    else:
        assert params["SECURITY_CODE"] == expected_stock

    assert result.source == AnnouncementSource.SSE
    assert result.items[0].announcement_id == "group:BULLETIN-1"
    assert result.items[0].title == "浦发银行：2025年年度报告"
    assert result.items[0].stock_code == "600000"


def test_explicit_user_agent_is_sent() -> None:
    recorder = MockTransportRecorder([json_response(page([[_file()]]))])
    client = _client(recorder, user_agent="TestUA/1.0")
    try:
        client.search(
            keyword="报告",
            start_date="2026-01-01",
            end_date="2026-01-05",
        )
    finally:
        client.close()
    assert recorder.requests[0].headers["User-Agent"] == "TestUA/1.0"


def test_bracket_wrapped_error_maps_to_retryable_rate_limit() -> None:
    recorder = MockTransportRecorder(
        [
            text_response('({"error": "访问过于频繁", "errorType": "risk"})'),
            text_response('({"error": "访问过于频繁", "errorType": "risk"})'),
        ]
    )
    client = _client(recorder, retries=1)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    try:
        with pytest.raises(RateLimitError, match="访问过于频繁") as excinfo:
            client.search(
                keyword="报告", start_date="2026-01-01", end_date="2026-01-05"
            )
    finally:
        client.close()
    assert excinfo.value.source == AnnouncementSource.SSE
    assert len(recorder.requests) == 2
    assert sleeps == [0.5]


def test_non_json_response_maps_to_response_error() -> None:
    recorder = MockTransportRecorder([text_response("<html>challenge</html>")])
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="非 JSON"):
            client.search(
                keyword="报告", start_date="2026-01-01", end_date="2026-01-05"
            )
    finally:
        client.close()


def test_forbidden_maps_to_blocked_without_retry() -> None:
    recorder = MockTransportRecorder(
        [json_response({}, status=403, headers={"Ws-Action": "deny"})]
    )
    client = _client(recorder)
    try:
        with pytest.raises(BlockedError) as excinfo:
            client.search(
                keyword="报告", start_date="2026-01-01", end_date="2026-01-05"
            )
    finally:
        client.close()
    assert excinfo.value.source == AnnouncementSource.SSE
    assert len(recorder.requests) == 1


def test_empty_conditions_query_full_market() -> None:
    recorder = MockTransportRecorder([json_response(page([[_file()]]))])
    client = _client(recorder)
    try:
        result = client.search(
            keyword="  ",
            stock_code=" ",
            start_date="2026-01-01",
            end_date="2026-01-05",
        )
    finally:
        client.close()
    assert len(recorder.requests) == 1
    params = dict(recorder.requests[0].url.params)
    assert params["TITLE"] == ""
    assert "SECURITY_CODE" not in params
    assert result.returned == 1


def test_reversed_dates_rejected_before_request() -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    try:
        with pytest.raises(ValueError, match="start_date"):
            client.search(
                keyword="报告", start_date="2026-01-05", end_date="2026-01-01"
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
                stock_code="600000,gssh0600000",
                start_date="2026-01-01",
                end_date="2026-01-05",
            )
    finally:
        client.close()
    assert recorder.requests == []


@pytest.mark.parametrize(
    ("kwargs", "exception"),
    [
        ({"limit": 0}, ValueError),
        ({"limit": True}, TypeError),
        ({"start_date": datetime(2026, 1, 1)}, TypeError),
    ],
)
def test_invalid_arguments_are_rejected(
    kwargs: dict[str, object], exception: type[Exception]
) -> None:
    recorder = MockTransportRecorder([])
    client = _client(recorder)
    base: dict[str, object] = {
        "keyword": "报告",
        "start_date": "2026-01-01",
        "end_date": "2026-01-05",
    }
    base.update(kwargs)
    try:
        with pytest.raises(exception):
            client.search(**base)  # ty: ignore[invalid-argument-type]
    finally:
        client.close()
    assert recorder.requests == []
