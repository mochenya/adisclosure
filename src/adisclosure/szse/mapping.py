"""SZSE 原始记录 → Announcement 的映射。"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import JsonValue

from adisclosure._internal.mapping import (
    CHINA_TIMEZONE,
    absolute_document_url,
    normalize_media_type,
    url_identity,
)
from adisclosure.errors import ResponseError
from adisclosure.models import (
    Announcement,
    AnnouncementDocument,
    AnnouncementSource,
    DocumentRole,
    Exchange,
    SecurityRef,
)
from adisclosure.szse.endpoints import PDF_BASE_URL
from adisclosure.szse.models import SzseAnnouncementRecord


def map_record(
    record: SzseAnnouncementRecord, raw: dict[str, JsonValue]
) -> Announcement:
    """把一条 SZSE 记录映射为公告；身份或日期不可靠时报 ResponseError。"""
    published_date, published_at = _parse_publish_time(record.publish_time)
    title = (record.title or "").strip() or None
    return Announcement(
        source=AnnouncementSource.SZSE,
        announcement_id=_identity(record),
        title=title,
        published_date=published_date,
        published_at=published_at,
        securities=_securities(record),
        documents=_documents(record, title),
        raw=raw,
    )


def _identity(record: SzseAnnouncementRecord) -> str:
    if record.ann_id is not None and str(record.ann_id).strip():
        return str(record.ann_id).strip()
    if record.id is not None and record.id.strip():
        return record.id.strip()
    attach_path = (record.attach_path or "").strip()
    if attach_path:
        return url_identity(_absolute_url(attach_path))
    raise ResponseError(
        "SZSE 公告缺少 annId、id 与正文地址，无法确定身份",
        source=AnnouncementSource.SZSE,
    )


def _securities(record: SzseAnnouncementRecord) -> list[SecurityRef]:
    securities: list[SecurityRef] = []
    for index, raw_code in enumerate(record.sec_code):
        code = raw_code.strip()
        if not code:
            continue
        name: str | None = None
        if index < len(record.sec_name):
            name = record.sec_name[index].strip() or None
        securities.append(SecurityRef(code=code, name=name, exchange=Exchange.SZSE))
    return securities


def _documents(
    record: SzseAnnouncementRecord, title: str | None
) -> list[AnnouncementDocument]:
    attach_path = (record.attach_path or "").strip()
    if not attach_path:
        return []
    return [
        AnnouncementDocument(
            url=_absolute_url(attach_path),
            title=title,
            role=_map_role(record.attach_format),
            media_type=normalize_media_type(record.attach_format),
        )
    ]


def _map_role(attach_format: str | None) -> DocumentRole:
    if (attach_format or "").strip().lower() == "pdf":
        return DocumentRole.MAIN
    return DocumentRole.UNKNOWN


def _absolute_url(value: str) -> str:
    try:
        return absolute_document_url(PDF_BASE_URL, value)
    except ValueError as exc:
        raise ResponseError(
            f"SZSE 公告文件地址无法解析：{value!r}",
            source=AnnouncementSource.SZSE,
        ) from exc


def _parse_publish_time(value: str | None) -> tuple[date | None, datetime | None]:
    text = (value or "").strip()
    if not text:
        return None, None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return date.fromisoformat(text), None
        except ValueError as exc:
            raise ResponseError(
                f"SZSE 发布时间无法解析：{value!r}",
                source=AnnouncementSource.SZSE,
            ) from exc
    aware = parsed.replace(tzinfo=CHINA_TIMEZONE)
    return aware.date(), aware


__all__ = ["map_record"]
