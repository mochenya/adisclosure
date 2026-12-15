"""SSE 分页：90 天拆窗、limit 早停、翻页间隔与无进展保护。"""

from __future__ import annotations

import itertools
from datetime import date, timedelta

import httpx2
import pytest

from adisclosure import AnnouncementQueryResult, ResponseError, SseClient
from tests.conftest import MockTransportRecorder, json_response


def _file(group_id: str = "BULLETIN-1", **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "ORG_BULLETIN_ID": group_id,
        "ORG_FILE_TYPE": 0,
        "SECURITY_CODE": "600000",
        "SECURITY_NAME": "浦发银行",
        "SSEDATE": "2026-01-02",
        "TITLE": "浦发银行：2025年年度报告",
        "URL": f"/disclosure/{group_id}.pdf",
    }
    payload.update(overrides)
    return payload


def _page(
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
        },
        "result": groups,
    }


def _client(
    recorder: MockTransportRecorder,
    *,
    inter_page_delay: float = 0.0,
) -> SseClient:
    return SseClient(
        transport=httpx2.MockTransport(recorder),
        inter_page_delay=inter_page_delay,
    )


def _search(
    client: SseClient,
    *,
    start: str = "2026-01-01",
    end: str = "2026-01-10",
    stock: str | None = None,
    limit: int | None = None,
) -> AnnouncementQueryResult:
    return client.search(
        keyword=None if stock is not None else "报告",
        stock_code=stock,
        start_date=start,
        end_date=end,
        limit=limit,
    )


def _dates(recorder: MockTransportRecorder) -> list[tuple[str, str]]:
    return [
        (dict(request.url.params)["START_DATE"], dict(request.url.params)["END_DATE"])
        for request in recorder.requests
    ]


def test_keyword_only_query_splits_90_day_windows_without_gap() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file("W1")]])),
            json_response(_page([[_file("W2")]])),
            json_response(_page([[_file("W3")]])),
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client, start="2026-01-01", end="2026-06-30")
    finally:
        client.close()

    assert _dates(recorder) == [
        ("2026-01-01", "2026-03-31"),
        ("2026-04-01", "2026-06-29"),
        ("2026-06-30", "2026-06-30"),
    ]
    # 窗口首尾包含且相邻不重叠：下一窗口起点是上一窗口终点的次日。
    windows = [date.fromisoformat(start) for start, _ in _dates(recorder)]
    for previous, current in itertools.pairwise(windows):
        assert current - previous == timedelta(days=90)
    assert result.returned == 3
    assert result.total == 3


def test_stock_query_does_not_split_windows() -> None:
    recorder = MockTransportRecorder([json_response(_page([[_file()]]))])
    client = _client(recorder)
    try:
        _search(client, start="2026-01-01", end="2026-06-30", stock="600000")
    finally:
        client.close()
    assert _dates(recorder) == [("2026-01-01", "2026-06-30")]


def test_limit_stops_early_and_marks_remaining_windows() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([[_file("A"), _file("B", URL="/b.pdf")]], page_count=1))]
    )
    client = _client(recorder)
    try:
        result = _search(client, start="2026-01-01", end="2026-06-30", limit=2)
    finally:
        client.close()

    assert len(recorder.requests) == 1
    assert result.returned == 2
    assert result.has_more is True
    assert result.total is None


def test_limit_marks_truncated_current_page() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(
                _page(
                    [
                        [_file("A")],
                        [_file("B", URL="/b.pdf")],
                    ]
                )
            )
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client, limit=1)
    finally:
        client.close()

    assert len(recorder.requests) == 1
    assert result.returned == 1
    assert result.has_more is True
    assert result.total is None


def test_limit_exact_end_of_single_window_is_complete() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(
                _page(
                    [
                        [_file("A")],
                        [_file("B", URL="/b.pdf")],
                    ]
                )
            )
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client, limit=2)
    finally:
        client.close()

    assert result.returned == 2
    assert result.has_more is False
    assert result.total == 2


def test_multi_document_group_counts_as_one_announcement() -> None:
    main = _file("A")
    attachment = _file(
        "A",
        ORG_FILE_TYPE=1,
        URL="/a-attachment.pdf",
        TITLE="附件",
    )
    recorder = MockTransportRecorder([json_response(_page([[main, attachment]]))])
    client = _client(recorder)
    try:
        result = _search(client, limit=1)
    finally:
        client.close()

    assert result.returned == 1
    assert len(result.items[0].documents) == 2
    assert result.has_more is False
    assert result.total == 1


def test_duplicate_group_on_next_page_merges_documents() -> None:
    main = _file("A")
    attachment = _file("A", ORG_FILE_TYPE=1, URL="/a-attachment.pdf")
    recorder = MockTransportRecorder(
        [
            json_response(_page([[main]], page_no=1, page_count=2)),
            json_response(_page([[attachment]], page_no=2, page_count=2)),
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.returned == 1
    assert len(result.items[0].documents) == 2
    assert result.has_more is False
    assert result.total == 1
    assert len(result.raw_pages) == 2


def test_page_without_new_identities_raises() -> None:
    same = _file("A")
    recorder = MockTransportRecorder(
        [
            json_response(_page([[same]], page_no=1, page_count=3)),
            json_response(_page([[same]], page_no=2, page_count=3)),
        ]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="没有新增公告"):
            _search(client)
    finally:
        client.close()


def test_empty_page_with_more_signal_raises() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([], page_no=1, page_count=2))]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="没有新增公告"):
            _search(client)
    finally:
        client.close()


def test_empty_result_when_exhausted_is_complete() -> None:
    recorder = MockTransportRecorder([json_response(_page([], page_count=0))])
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.items == []
    assert result.has_more is False
    assert result.total == 0


def test_sleeps_between_pages_and_windows() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file("A")]], page_no=1, page_count=2)),
            json_response(_page([[_file("B", URL="/b.pdf")]], page_no=2, page_count=2)),
            json_response(_page([[_file("C", URL="/c.pdf")]])),
            json_response(_page([[_file("D", URL="/d.pdf")]])),
        ]
    )
    client = _client(recorder, inter_page_delay=0.5)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    try:
        result = _search(client, start="2026-01-01", end="2026-06-30")
    finally:
        client.close()

    assert len(recorder.requests) == 4
    # 第一窗口翻页一次；之后每次进入新窗口都等一次。
    assert sleeps == [0.5, 0.5, 0.5]
    assert result.returned == 4


def test_incremental_dedup_applies_limit_by_announcement() -> None:
    shared = _file("A")
    recorder = MockTransportRecorder(
        [
            json_response(
                _page([[shared]], page_no=1, page_count=2)  # 第 1 页只有 1 则
            ),
            json_response(
                _page(
                    [
                        [shared],  # 重复，不计数
                        [_file("B", URL="/b.pdf")],
                        [_file("C", URL="/c.pdf")],
                    ],
                    page_no=2,
                    page_count=2,
                )
            ),
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client, limit=2)
    finally:
        client.close()

    assert result.returned == 2
    assert [item.announcement_id for item in result.items] == [
        "group:A",
        "group:B",
    ]
    assert result.has_more is True
