"""SZSE 下载：落盘、来源请求头与显式 UA。"""

from __future__ import annotations

from pathlib import Path

import httpx2

from adisclosure import SzseClient
from adisclosure._internal.filenames import build_pdf_filename
from adisclosure.models import AnnouncementSource
from adisclosure.szse.endpoints import BUILTIN_USER_AGENT, REFERER_URL
from tests.conftest import MockTransportRecorder, json_response

SZSE_PDF_BYTES = b"%PDF-1.7\nszse\n%%EOF\n"
PDF_URL = (
    "https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-04-30/test.PDF"
)
TITLE = "豆神教育：关于公司董事增持公司股份的公告"


def _record() -> dict[str, object]:
    return {
        "id": "ab2cb73f-cb7c-4a2b-aca1-861161862193",
        "annId": 1225269298,
        "title": TITLE,
        "publishTime": "2026-04-30 18:49:39",
        "attachPath": "/disc/disk03/finalpage/2026-04-30/test.PDF",
        "attachFormat": "PDF",
        "secCode": ["300010"],
        "secName": ["豆神教育"],
    }


def _query_response() -> dict[str, object]:
    return {"announceCount": 1, "data": [_record()]}


def _pdf_response() -> httpx2.Response:
    return httpx2.Response(
        200, content=SZSE_PDF_BYTES, headers={"content-type": "application/pdf"}
    )


def _client(
    recorder: MockTransportRecorder, *, user_agent: str | None = None
) -> SzseClient:
    return SzseClient(
        transport=httpx2.MockTransport(recorder),
        inter_page_delay=0.0,
        user_agent=user_agent,
    )


def test_download_writes_pdf_with_source_headers(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [json_response(_query_response()), _pdf_response()]
    )
    client = _client(recorder)
    try:
        result = client.search(
            keyword="增持", start_date="2026-04-22", end_date="2026-05-04"
        )
        path = result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    expected_name = build_pdf_filename(
        source=AnnouncementSource.SZSE,
        announcement_id="1225269298",
        announcement_title=TITLE,
        document_url=PDF_URL,
    )
    assert path == tmp_path / expected_name
    assert path.read_bytes() == SZSE_PDF_BYTES
    pdf_request = recorder.requests[1]
    assert pdf_request.method == "GET"
    assert str(pdf_request.url) == PDF_URL
    assert (
        pdf_request.headers["Accept"] == "application/pdf,application/octet-stream,*/*"
    )
    assert pdf_request.headers["Referer"] == REFERER_URL
    assert pdf_request.headers["User-Agent"] == BUILTIN_USER_AGENT


def test_explicit_user_agent_applies_to_pdf_request(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [json_response(_query_response()), _pdf_response()]
    )
    client = _client(recorder, user_agent="CustomSZSE/1.0")
    try:
        result = client.search(
            keyword="增持", start_date="2026-04-22", end_date="2026-05-04"
        )
        result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    assert recorder.requests[1].headers["User-Agent"] == "CustomSZSE/1.0"
