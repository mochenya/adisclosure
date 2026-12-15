"""SSE 下载：挑战重取、请求头、重试与失败分类。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx2
import pytest

from adisclosure import (
    BlockedError,
    ChallengeError,
    ResponseError,
    SseClient,
)
from adisclosure._internal.filenames import build_pdf_filename
from adisclosure.models import AnnouncementSource
from adisclosure.sse.challenge import calculate_acw_sc_v2
from adisclosure.sse.endpoints import BUILTIN_USER_AGENT
from tests.conftest import MockTransportRecorder, json_response, text_response

SSE_PDF_BYTES = b"%PDF-1.7\nsse\n%%EOF\n"
PDF_URL = (
    "https://static.sse.com.cn/disclosure/listedinfo/announcement/c/"
    "600000_20260102_ABCD.pdf"
)
CHALLENGE_PAGE = "arg1='1111111111111111111111111111111111111111'"
CHALLENGE_COOKIE = "2111067111947117170410422112781136911264"


def _file(**overrides: object) -> dict[str, object]:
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


def _page(groups: list[list[dict[str, object]]]) -> dict[str, object]:
    return {
        "pageHelp": {
            "pageNo": 1,
            "pageCount": 1,
            "total": sum(len(group) for group in groups),
            "pageSize": 100,
        },
        "result": groups,
    }


def _pdf_response() -> httpx2.Response:
    return httpx2.Response(
        200, content=SSE_PDF_BYTES, headers={"content-type": "application/pdf"}
    )


def _client(
    recorder: MockTransportRecorder,
    *,
    retries: int = 2,
    user_agent: str | None = None,
) -> SseClient:
    return SseClient(
        transport=httpx2.MockTransport(recorder),
        retries=retries,
        inter_page_delay=0.0,
        user_agent=user_agent,
    )


def test_calculate_acw_sc_v2_matches_web_algorithm_vectors() -> None:
    assert calculate_acw_sc_v2("1" * 40) == CHALLENGE_COOKIE
    assert (
        calculate_acw_sc_v2("abcdef1234567890abcdef1234567890abcdef12")
        == "ac72b7cf434c45f731e01a81be07d11d8946bd18"
    )


def test_download_solves_challenge_before_writing_pdf(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file()]])),
            text_response(CHALLENGE_PAGE),
            _pdf_response(),
        ]
    )
    client = _client(recorder)
    try:
        result = client.search(
            keyword="报告",
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
        announcement = result.items[0]
        path = announcement.download_pdf(directory=tmp_path)
    finally:
        client.close()

    expected_name = build_pdf_filename(
        source=AnnouncementSource.SSE,
        announcement_id="group:BULLETIN-1",
        announcement_title="浦发银行：2025年年度报告",
        document_url=PDF_URL,
    )
    assert path == tmp_path / expected_name
    assert path.read_bytes() == SSE_PDF_BYTES
    download_requests = recorder.requests[1:]
    assert len(download_requests) == 2
    assert str(download_requests[0].url) == PDF_URL
    assert str(download_requests[1].url) == PDF_URL
    assert download_requests[0].headers.get("Cookie") is None
    second_cookie = download_requests[1].headers["Cookie"]
    assert f"acw_sc__v2={CHALLENGE_COOKIE}" in second_cookie
    assert (
        download_requests[0].headers["Accept"]
        == "application/pdf,application/octet-stream,*/*"
    )
    assert download_requests[0].headers["Referer"] == "https://www.sse.com.cn/"
    assert download_requests[0].headers["User-Agent"] == BUILTIN_USER_AGENT


def test_persistent_challenge_raises_challenge_error_after_one_retry(
    tmp_path: Path,
) -> None:
    challenge_response = text_response(CHALLENGE_PAGE)
    second_challenge = text_response(CHALLENGE_PAGE)
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file()]])),
            challenge_response,
            second_challenge,
        ]
    )
    client = _client(recorder)
    try:
        result = client.search(
            keyword="报告",
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
        with pytest.raises(ChallengeError):
            result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    assert len(recorder.requests) == 3
    assert list(tmp_path.iterdir()) == []
    assert challenge_response.is_closed is True
    assert second_challenge.is_closed is True


def test_non_challenge_html_raises_response_error(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file()]])),
            text_response("<html>plain error page</html>"),
        ]
    )
    client = _client(recorder)
    try:
        result = client.search(
            keyword="报告",
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
        with pytest.raises(ResponseError, match="不是 PDF"):
            result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    assert len(recorder.requests) == 2


def test_pdf_rate_limit_retry_respects_retry_after(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file()]])),
            httpx2.Response(429, headers={"Retry-After": "3"}),
            _pdf_response(),
        ]
    )
    client = _client(recorder, retries=1)
    delays: list[float] = []
    client._session.sleeper = delays.append
    try:
        result = client.search(
            keyword="报告",
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
        path = result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    assert path.read_bytes() == SSE_PDF_BYTES
    assert delays == [3.0]
    assert len(recorder.requests) == 3


def test_blocked_response_is_not_retried(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [
            json_response(_page([[_file()]])),
            httpx2.Response(403, headers={"Ws-Action": "denied"}),
        ]
    )
    client = _client(recorder, retries=2)
    try:
        result = client.search(
            keyword="报告",
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
        with pytest.raises(BlockedError):
            result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    assert len(recorder.requests) == 2


def test_explicit_user_agent_applies_to_pdf_headers(tmp_path: Path) -> None:
    recorder = MockTransportRecorder(
        [json_response(_page([[_file()]])), _pdf_response()]
    )
    client = _client(recorder, user_agent="CustomSSE/1.0")
    try:
        result = client.search(
            keyword="报告",
            start_date=date(2026, 1, 1),
            end_date="2026-01-05",
        )
        result.items[0].download_pdf(directory=tmp_path)
    finally:
        client.close()

    pdf_request = recorder.requests[1]
    assert pdf_request.headers["User-Agent"] == "CustomSSE/1.0"
    assert (
        pdf_request.headers["Accept"] == "application/pdf,application/octet-stream,*/*"
    )
