"""测试公共配置与辅助构造。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

import httpx2
import pytest

from adisclosure import Announcement, AnnouncementSource


class MockTransportRecorder:
    """按顺序返回预置响应并记录全部请求的 MockTransport 处理器。"""

    def __init__(self, responses: Sequence[httpx2.Response]) -> None:
        self.requests: list[httpx2.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        assert self._responses, "出现未预置的额外请求"
        return self._responses.pop(0)


def json_response(
    payload: object,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx2.Response:
    """构造 JSON 响应；仅用于 MockTransport 注入。"""
    return httpx2.Response(status, json=payload, headers=headers)


def text_response(text: str, *, status: int = 200) -> httpx2.Response:
    """构造文本响应；用于非 JSON 与挑战类响应。"""
    return httpx2.Response(status, text=text)


def build_announcement(**overrides: object) -> Announcement:
    """构造用于测试的最小合法公告。"""
    payload: dict[str, Any] = {
        "source": AnnouncementSource.CNINFO,
        "announcement_id": "1225275820",
        "title": "测试公告",
        "published_date": date(2026, 1, 2),
        "raw": {"announcementId": "1225275820", "extra": None},
    }
    payload.update(overrides)
    return Announcement(**payload)


@pytest.fixture
def announcement_factory() -> Callable[..., Announcement]:
    return build_announcement
