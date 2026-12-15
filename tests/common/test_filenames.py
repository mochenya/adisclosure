"""文件名清洗、Windows 保留名、长度边界与稳定身份摘要。"""

from __future__ import annotations

import hashlib

from adisclosure._internal.filenames import (
    DOCUMENT_ID_DIGEST_LENGTH,
    MAX_FILENAME_STEM_LENGTH,
    build_pdf_filename,
    sanitize_filename_part,
)
from adisclosure.models import AnnouncementSource

DOCUMENT_URL = "https://static.cninfo.com.cn/finalpage/2026-05-03/1225275820.PDF"


def _digest(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:DOCUMENT_ID_DIGEST_LENGTH]


def test_sanitize_replaces_invalid_characters_and_collapses_whitespace() -> None:
    value = '  2025/年度:报告\\测试?*<>|"\n第二版  '

    assert sanitize_filename_part(value) == "2025 年度 报告 测试 第二版"


def test_sanitize_strips_edges_and_returns_none_for_empty() -> None:
    assert sanitize_filename_part(None) is None
    assert sanitize_filename_part("...  ") is None
    assert sanitize_filename_part("  ..名称.. ") == "名称"


def test_filename_contains_readable_identity_and_stable_digest() -> None:
    name = build_pdf_filename(
        source=AnnouncementSource.CNINFO,
        announcement_id="1225275820",
        announcement_title="年度报告",
        document_url=DOCUMENT_URL,
    )

    assert name == f"1225275820 - 年度报告-cninfo-{_digest(DOCUMENT_URL)}.pdf"


def test_filename_is_stable_across_calls() -> None:
    first = build_pdf_filename(
        source=AnnouncementSource.SSE,
        announcement_id="group:BULLETIN-1",
        announcement_title="公告",
        document_url="https://static.sse.com.cn/a/main.pdf",
    )
    second = build_pdf_filename(
        source=AnnouncementSource.SSE,
        announcement_id="group:BULLETIN-1",
        announcement_title="公告",
        document_url="https://static.sse.com.cn/a/main.pdf",
    )

    assert first == second


def test_same_title_different_documents_do_not_collide() -> None:
    main = build_pdf_filename(
        source=AnnouncementSource.SSE,
        announcement_id="group:BULLETIN-1",
        announcement_title="公告",
        document_url="https://static.sse.com.cn/a/main.pdf",
    )
    attachment = build_pdf_filename(
        source=AnnouncementSource.SSE,
        announcement_id="group:BULLETIN-1",
        announcement_title="公告",
        document_url="https://static.sse.com.cn/a/attachment.pdf",
    )

    assert main != attachment
    assert _digest("https://static.sse.com.cn/a/main.pdf") in main
    assert _digest("https://static.sse.com.cn/a/attachment.pdf") in attachment


def test_cross_source_same_identity_and_url_do_not_collide() -> None:
    names = {
        build_pdf_filename(
            source=source,
            announcement_id="1225275820",
            announcement_title="公告",
            document_url=DOCUMENT_URL,
        )
        for source in AnnouncementSource
    }

    assert len(names) == len(list(AnnouncementSource))


def test_windows_reserved_basename_is_neutralized() -> None:
    name = build_pdf_filename(
        source=AnnouncementSource.SZSE,
        announcement_id="CON",
        announcement_title=None,
        document_url=DOCUMENT_URL,
    )

    assert name.startswith("CON_-")


def test_long_title_is_truncated_with_digest_preserved() -> None:
    name = build_pdf_filename(
        source=AnnouncementSource.CNINFO,
        announcement_id="1225275820",
        announcement_title="超长标题" * 40,
        document_url=DOCUMENT_URL,
    )
    stem = name.removesuffix(".pdf")

    assert len(stem) <= MAX_FILENAME_STEM_LENGTH
    assert name.endswith(f"-cninfo-{_digest(DOCUMENT_URL)}.pdf")


def test_title_with_only_invalid_characters_falls_back_to_identity() -> None:
    name = build_pdf_filename(
        source=AnnouncementSource.SZSE,
        announcement_id="1225269298",
        announcement_title="///\\\\??",
        document_url=DOCUMENT_URL,
    )

    assert name.startswith("1225269298-")
