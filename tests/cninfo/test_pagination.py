"""CNInfo 分页：hasMore 驱动的翻页、limit 截断与保守 total。"""

from __future__ import annotations

import httpx2
import pytest

from adisclosure import AnnouncementQueryResult, CninfoClient, ResponseError
from tests.conftest import MockTransportRecorder, json_response


def _record(index: int) -> dict[str, object]:
    return {
        "secCode": "000001",
        "secName": "平安银行",
        "announcementId": f"12252758{index:02d}",
        "announcementTitle": f"测试公告 {index}",
        "announcementTime": 1770000000000,
        "adjunctUrl": f"finalpage/2026-02-02/12252758{index:02d}.PDF",
        "adjunctType": "PDF",
    }


def _page(
    records: list[dict[str, object]],
    *,
    has_more: bool,
    total: int,
    total_pages: int = 1,
    announcements: object = None,
) -> dict[str, object]:
    return {
        "announcements": records if announcements is None else announcements,
        "totalAnnouncement": total,
        "hasMore": has_more,
        "totalpages": total_pages,
    }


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


def _search(
    client: CninfoClient, *, limit: int | None = None
) -> AnnouncementQueryResult:
    return client.search(
        market="sz",
        keyword="测试",
        start_date="2026-01-01",
        end_date="2026-01-31",
        limit=limit,
    )


def test_follows_has_more_until_false_and_sleeps_between_pages() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(
                _page([_record(1), _record(2)], has_more=True, total=3, total_pages=1)
            ),
            json_response(_page([_record(3)], has_more=False, total=3, total_pages=1)),
        ]
    )
    client = _client(recorder, inter_page_delay=0.5)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    try:
        result = _search(client)
    finally:
        client.close()

    assert len(recorder.requests) == 2
    assert sleeps == [0.5]
    assert [item.announcement_id for item in result.items] == [
        "1225275801",
        "1225275802",
        "1225275803",
    ]
    assert result.has_more is False
    assert result.total == 3
    assert len(result.raw_pages) == 2


def test_small_totalpages_does_not_stop_while_has_more() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([_record(1)], has_more=True, total=2, total_pages=1)),
            json_response(_page([_record(2)], has_more=False, total=2, total_pages=1)),
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert len(recorder.requests) == 2
    assert result.returned == 2


def test_duplicate_page_with_followup_signal_raises() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([_record(1)], has_more=True, total=2)),
            json_response(_page([_record(1)], has_more=True, total=2)),
        ]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="第 2 页"):
            _search(client)
    finally:
        client.close()


def test_limit_truncates_current_page_and_marks_more() -> None:
    recorder = MockTransportRecorder(
        [
            json_response(
                _page(
                    [_record(1), _record(2), _record(3)],
                    has_more=False,
                    total=3,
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


def test_limit_reached_exactly_at_exhaustion_is_complete() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([_record(1), _record(2)], has_more=False, total=2))]
    )
    client = _client(recorder)
    try:
        result = _search(client, limit=2)
    finally:
        client.close()

    assert result.returned == 2
    assert result.has_more is False
    assert result.total == 2


def test_upstream_count_mismatch_downgrades_completeness() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([_record(1), _record(2)], has_more=False, total=5))]
    )
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.has_more is True
    assert result.total is None


def test_empty_result_is_complete() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([], has_more=False, total=0, announcements=None))]
    )
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.items == []
    assert result.returned == 0
    assert result.has_more is False
    assert result.total == 0
