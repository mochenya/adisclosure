"""公共模型不变量与校验行为。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from adisclosure import (
    Announcement,
    AnnouncementDocument,
    AnnouncementQueryResult,
    AnnouncementSource,
    DocumentRole,
    SecurityRef,
)
from tests.conftest import build_announcement


def test_minimal_announcement_constructs() -> None:
    announcement = build_announcement()
    assert announcement.source == AnnouncementSource.CNINFO
    assert announcement.announcement_id == "1225275820"
    assert announcement.published_date == date(2026, 1, 2)
    assert announcement.published_at is None
    assert announcement.securities == []
    assert announcement.documents == []


def test_announcement_id_rejects_blank() -> None:
    with pytest.raises(ValidationError):
        build_announcement(announcement_id="   ")


def test_document_url_must_be_full_http_url() -> None:
    with pytest.raises(ValidationError):
        AnnouncementDocument(
            url="finalpage/2026-01-01/1225.PDF", role=DocumentRole.MAIN
        )
    with pytest.raises(ValidationError):
        AnnouncementDocument(
            url="ftp://static.example.com/a.pdf", role=DocumentRole.MAIN
        )


def test_published_at_requires_timezone() -> None:
    with pytest.raises(ValidationError):
        build_announcement(published_at=datetime(2026, 1, 2, 9, 30))


def test_published_date_and_at_conflict_is_rejected() -> None:
    with pytest.raises(ValidationError):
        build_announcement(
            published_date=date(2026, 1, 3),
            published_at=datetime(
                2026, 1, 2, 9, 30, tzinfo=timezone(timedelta(hours=8))
            ),
        )


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        build_announcement(sec_code="000001")


def test_raw_is_preserved_as_given() -> None:
    raw = {"announcementId": "1", "nested": {"a": None}, "list": [1, "x", None]}
    announcement = build_announcement(raw=raw)
    assert announcement.raw == raw
    assert announcement.model_dump()["raw"] == raw


def test_raw_accepts_group_records() -> None:
    raw = [{"URL": "a.pdf"}, {"URL": "b.pdf"}]
    announcement = build_announcement(raw=raw)
    assert announcement.raw == raw


def test_query_result_returned_matches_items_length() -> None:
    result = AnnouncementQueryResult(
        source=AnnouncementSource.SSE,
        items=[build_announcement(), build_announcement(announcement_id="2")],
    )
    assert result.returned == 2
    assert result.total is None
    assert result.has_more is False
    assert result.raw_pages == []


def test_security_ref_keeps_leading_zeros_and_rejects_blank_code() -> None:
    security = SecurityRef(code="000001")
    assert security.code == "000001"
    with pytest.raises(ValidationError):
        SecurityRef(code=" ")


def test_announcement_documents_deduplicate_preserving_order() -> None:
    first = AnnouncementDocument(
        url="https://static.example.com/a.pdf", role=DocumentRole.MAIN
    )
    second = AnnouncementDocument(
        url="https://static.example.com/b.pdf", role=DocumentRole.ATTACHMENT
    )
    announcement = Announcement(
        source=AnnouncementSource.SSE,
        announcement_id="1",
        documents=[first, second, first],
        raw={"TITLE": "t"},
    )
    assert [document.url for document in announcement.documents] == [
        first.url,
        second.url,
    ]
