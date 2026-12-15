"""CNInfo 下载：落盘、请求来源与 403 风控失败快抛。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx2
import pytest

from adisclosure import BlockedError, CninfoClient
from adisclosure._internal.filenames import build_pdf_filename
from adisclosure.cninfo.endpoints import BUILTIN_USER_AGENT
from adisclosure.models import AnnouncementSource
from tests.conftest import MockTransportRecorder, json_response

CNINFO_PDF_BYTES = b"%PDF-1.7\ncninfo\n%%EOF\n"
CHINA_TZ = timezone(timedelta(hours=8))
ANNOUNCEMENT_TIME = datetime(2026, 2, 2, 9, 30, tzinfo=CHINA_TZ)
PDF_URL = "https://static.cninfo.com.cn/finalpage/2026-02-02/1225275820.PDF"


def _record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "secCode": "000001",
        "secName": "平安银行",
        "announcementId": "1225275820",
        "announcementTitle": "平安银行：<em>2025年年度报告</em>",
        "announcementTime": int(ANNOUNCEMENT_TIME.timestamp() * 1000),
        "adjunctUrl": "finalpage/2026-02-02/1225275820.PDF",
        "adjunctType": "PDF",
        "pageColumn": "SZZB",
    }
    payload.update(overrides)
    return payload


def _query_response(records: list[dict[str, object]]) -> dict[str, object]:
    return {
        "announcements": records,
        "totalAnnouncement": len(records),
        "hasMore": False,
        "totalpages": 1,
    }


def _pdf_response() -> httpx2.Response:
    return httpx2.Response(
        200,
        content=CNINFO_PDF_BYTES,
        headers={"content-type": "application/pdf"},
    )


def _client(recorder: MockTransportRecorder, *, retries: int = 2) -> CninfoClient:
    return CninfoClient(
        transport=httpx2.MockTransport(recorder),
        retries=retries,
        inter_page_delay=0.0,
    )


def test_download_writes_pdf_next_to_digest_name(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [json_response(_query_response([_record()])), _pdf_response()]
    )
    client = _client(recorder)
    try:
        result = client.search(
            market="sz",
            keyword="年报",
            start_date=date(2026, 2, 1),
            end_date="2026-02-02",
        )
        path = result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    expected_name = build_pdf_filename(
        source=AnnouncementSource.CNINFO,
        announcement_id="1225275820",
        announcement_title="平安银行：2025年年度报告",
        document_url=PDF_URL,
    )
    assert path == tmp_path / expected_name
    assert path.read_bytes() == CNINFO_PDF_BYTES
    pdf_request = recorder.requests[1]
    assert pdf_request.method == "GET"
    assert str(pdf_request.url) == PDF_URL
    assert pdf_request.headers["User-Agent"] == BUILTIN_USER_AGENT
    assert pdf_request.headers["Referer"] == "https://www.cninfo.com.cn/"


def test_waf_blocked_pdf_request_fails_fast(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_query_response([_record()])),
            httpx2.Response(403, headers={"Ws-Action": "denied"}),
        ]
    )
    client = _client(recorder, retries=2)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    try:
        result = client.search(
            market="sz",
            keyword="年报",
            start_date=date(2026, 2, 1),
            end_date="2026-02-02",
        )
        with pytest.raises(BlockedError):
            result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    assert len(recorder.requests) == 2
    assert sleeps == []
    assert list(tmp_path.iterdir()) == []
