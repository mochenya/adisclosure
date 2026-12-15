"""CNInfo 原始记录 → Announcement 的映射。"""

from __future__ import annotations

from datetime import datetime

from pydantic import JsonValue

from adisclosure._internal.mapping import (
    CHINA_TIMEZONE,
    absolute_document_url,
    normalize_media_type,
    strip_highlight_tags,
)
from adisclosure.cninfo.endpoints import PDF_BASE_URL, Market
from adisclosure.cninfo.models import CninfoAnnouncementRecord
from adisclosure.errors import ResponseError
from adisclosure.models import (
    Announcement,
    AnnouncementDocument,
    AnnouncementSource,
    DocumentRole,
    Exchange,
    SecurityRef,
)

MARKET_EXCHANGE: dict[Market, Exchange] = {
    "sh": Exchange.SSE,
    "sz": Exchange.SZSE,
    "bj": Exchange.BSE,
    "hk": Exchange.HKEX,
}


def map_record(
    record: CninfoAnnouncementRecord,
    raw: dict[str, JsonValue],
    *,
    market: Market,
) -> Announcement:
    """把一条 CNInfo 记录映射为公告；身份缺失或时间非法时报 ResponseError。"""
    announcement_id = (record.announcement_id or "").strip()
    if not announcement_id:
        raise ResponseError(
            "CNInfo 记录缺少 announcementId，无法确定公告身份",
            source=AnnouncementSource.CNINFO,
        )
    title = strip_highlight_tags(record.announcement_title)
    published_at = _parse_announcement_time(record.announcement_time)
    documents: list[AnnouncementDocument] = []
    adjunct_url = (record.adjunct_url or "").strip()
    if adjunct_url:
        documents.append(_build_document(adjunct_url, title, record.adjunct_type))
    securities: list[SecurityRef] = []
    sec_code = (record.sec_code or "").strip()
    if sec_code:
        securities.append(
            SecurityRef(
                code=sec_code,
                name=(record.sec_name or "").strip() or None,
                exchange=MARKET_EXCHANGE[market],
            )
        )
    return Announcement(
        source=AnnouncementSource.CNINFO,
        announcement_id=announcement_id,
        title=title,
        published_date=published_at.date() if published_at is not None else None,
        published_at=published_at,
        securities=securities,
        documents=documents,
        raw=raw,
    )


def _build_document(
    adjunct_url: str, title: str | None, adjunct_type: str | None
) -> AnnouncementDocument:
    try:
        url = absolute_document_url(PDF_BASE_URL, adjunct_url)
    except ValueError as exc:
        raise ResponseError(
            f"CNInfo 附件地址无法解析：{adjunct_url!r}",
            source=AnnouncementSource.CNINFO,
        ) from exc
    media_type = normalize_media_type(adjunct_type)
    return AnnouncementDocument(
        url=url,
        title=title,
        # M0 样本只证实 adjunctType=PDF 的附件是公告正文；其他格式证据不足，
        # 按规范标 unknown，不因它是记录里唯一文件就推断为正文。
        role=(
            DocumentRole.MAIN
            if media_type == "application/pdf"
            else DocumentRole.UNKNOWN
        ),
        media_type=media_type,
    )


def _parse_announcement_time(value: int | None) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=CHINA_TIMEZONE)
    except (OverflowError, OSError, ValueError) as exc:
        raise ResponseError(
            f"CNInfo 公告时间戳非法：{value!r}",
            source=AnnouncementSource.CNINFO,
        ) from exc


__all__ = ["MARKET_EXCHANGE", "map_record"]
