"""序列化排除运行时依赖，反序列化对象未绑定会话。"""

from __future__ import annotations

from pathlib import Path

import pytest

from adisclosure import (
    AmbiguousSecurityError,
    Announcement,
    SecurityRef,
    UnboundAnnouncementError,
)
from tests.conftest import build_announcement


class _FakeContext:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def fetch_pdf_bytes(
        self, announcement: Announcement, **kwargs: object
    ) -> tuple[bytes, str]:
        raise AssertionError("序列化测试不应下载 PDF 内容")

    def download_pdf(
        self,
        announcement: Announcement,
        *,
        directory: str | Path,
        document: object = None,
        timeout: object = None,
        retries: int | None = None,
    ) -> Path:
        self.calls.append(
            {
                "announcement": announcement,
                "directory": directory,
                "document": document,
                "timeout": timeout,
                "retries": retries,
            }
        )
        return Path(directory) / "x.pdf"


def test_dump_excludes_download_context_and_properties() -> None:
    announcement = build_announcement(
        securities=[SecurityRef(code="000001"), SecurityRef(code="000002")]
    )
    payload = announcement.model_dump()
    assert "download" not in str(payload)
    assert "stock_code" not in payload
    assert "download" not in str(Announcement.model_json_schema())
    # 多证券对象序列化不应因便利属性歧义而失败。
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.stock_code
    assert announcement.model_dump_json()


def test_roundtrip_announcement_is_unbound() -> None:
    announcement = build_announcement(raw={"announcementId": "1225275820"})
    restored = Announcement.model_validate_json(announcement.model_dump_json())
    assert restored.raw == announcement.raw
    with pytest.raises(UnboundAnnouncementError):
        restored.download_pdf(directory="/tmp/adisclosure-tests")


def test_bound_context_receives_arguments() -> None:
    announcement = build_announcement()
    context = _FakeContext()
    announcement._download_context = context
    path = announcement.download_pdf(
        directory="/tmp/adisclosure-tests", timeout=60.0, retries=0
    )
    assert path == Path("/tmp/adisclosure-tests/x.pdf")
    assert context.calls[0]["directory"] == "/tmp/adisclosure-tests"
    assert context.calls[0]["timeout"] == 60.0
    assert context.calls[0]["retries"] == 0
