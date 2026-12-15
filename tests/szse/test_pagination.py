"""SZSE 分页：announceCount 驱动、跨页去重与 limit 截断标记。"""

from __future__ import annotations

import httpx2
import pytest

from adisclosure import AnnouncementQueryResult, ResponseError, SzseClient
from tests.conftest import MockTransportRecorder, json_response


def _record(index: int, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": f"id-{index:04d}",
        "annId": 1225269000 + index,
        "title": f"测试公告 {index}",
        "publishTime": "2026-04-30 18:49:39",
        "attachPath": f"/disc/disk03/finalpage/2026-04-30/{index}.PDF",
        "attachFormat": "PDF",
        "secCode": ["300010"],
        "secName": ["豆神教育"],
    }
    payload.update(overrides)
    return payload


def _page(
    records: list[dict[str, object]],
    *,
    count: int,
) -> dict[str, object]:
    return {"announceCount": count, "data": records}


def _client(
    recorder: MockTransportRecorder,
    *,
    inter_page_delay: float = 0.0,
) -> SzseClient:
    return SzseClient(
        transport=httpx2.MockTransport(recorder),
        inter_page_delay=inter_page_delay,
    )


def _search(client: SzseClient, *, limit: int | None = None) -> AnnouncementQueryResult:
    return client.search(
        keyword="增持",
        start_date="2026-04-01",
        end_date="2026-05-04",
        limit=limit,
    )


def test_follows_announce_count_pages_and_sleeps() -> None:
    first_page = [_record(index) for index in range(50)]
    recorder = MockTransportRecorder(
        [
            json_response(_page(first_page, count=51)),
            json_response(_page([_record(50)], count=51)),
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
    assert result.returned == 51
    assert result.has_more is False
    assert result.total == 51


def test_cross_page_duplicates_merge_documents() -> None:
    first_page = [_record(index) for index in range(50)]
    duplicate = _record(49, attachPath="/disc/disk03/finalpage/2026-04-30/49-extra.PDF")
    recorder = MockTransportRecorder(
        [
            json_response(_page(first_page, count=51)),
            json_response(_page([duplicate, _record(50)], count=51)),
        ]
    )
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.returned == 51
    merged = next(item for item in result.items if item.announcement_id == "1225269049")
    assert len(merged.documents) == 2
    assert result.has_more is False
    assert result.total == 51


def test_limit_truncates_current_page() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([_record(index) for index in range(10)], count=100))]
    )
    client = _client(recorder)
    try:
        result = _search(client, limit=10)
    finally:
        client.close()

    assert len(recorder.requests) == 1
    assert result.returned == 10
    assert result.has_more is True
    assert result.total is None


def test_limit_at_page_boundary_marks_following_pages() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([_record(index) for index in range(50)], count=51))]
    )
    client = _client(recorder)
    try:
        result = _search(client, limit=50)
    finally:
        client.close()

    assert len(recorder.requests) == 1
    assert result.returned == 50
    assert result.has_more is True
    assert result.total is None


def test_limit_reaching_exact_end_is_complete() -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([_record(0), _record(1)], count=2))]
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
    recorder = MockTransportRecorder([json_response(_page([_record(0)], count=10))])
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.has_more is True
    assert result.total is None


def test_followup_signal_without_new_identities_raises() -> None:
    same = _record(1)
    recorder = MockTransportRecorder(
        [
            json_response(_page([same], count=120)),
            json_response(_page([same], count=120)),
        ]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="第 2 页"):
            _search(client)
    finally:
        client.close()


def test_empty_result_is_complete() -> None:
    recorder = MockTransportRecorder([json_response(_page([], count=0))])
    client = _client(recorder)
    try:
        result = _search(client)
    finally:
        client.close()

    assert result.items == []
    assert result.has_more is False
    assert result.total == 0
