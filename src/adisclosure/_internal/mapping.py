"""领域映射辅助：身份、URL、文档/证券合并与查询聚合。"""

from __future__ import annotations

import hashlib
import re
from datetime import timedelta, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, JsonValue, ValidationError

from adisclosure.errors import ResponseError
from adisclosure.models import (
    Announcement,
    AnnouncementDocument,
    AnnouncementSource,
    DocumentRole,
    SecurityRef,
)

# 中国市场公告时间使用固定 UTC+8；1991 年后中国不再实行夏令时。
CHINA_TIMEZONE = timezone(timedelta(hours=8), "Asia/Shanghai")

HIGHLIGHT_TAG_RE = re.compile(r"</?em>")
MEDIA_TYPE_BY_FORMAT = {"pdf": "application/pdf"}


def strip_highlight_tags(value: str | None) -> str | None:
    """去掉标题中的展示高亮标签（仅 <em>），不做其他 HTML 清洗。"""
    if value is None:
        return None
    return HIGHLIGHT_TAG_RE.sub("", value)


def normalize_media_type(raw_format: str | None) -> str | None:
    """把源头的格式字段归一为 MIME 类型；未知格式返回 None。"""
    if raw_format is None:
        return None
    return MEDIA_TYPE_BY_FORMAT.get(raw_format.strip().lower())


def absolute_document_url(base: str, value: str) -> str:
    """把相对路径拼为完整 HTTP(S) URL；去掉 fragment，保留查询串。"""
    joined = urljoin(base, value.strip().lstrip("/"))
    parts = urlsplit(joined)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"无法解析为完整 HTTP(S) 地址：{value!r}")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def url_identity(url: str) -> str:
    """用完整正文 URL 的 SHA-256 生成回退公告身份。"""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return f"url:{digest}"


def validate_wire[M: BaseModel](
    model: type[M], payload: JsonValue, *, source: AnnouncementSource
) -> M:
    """校验单个 wire 对象；校验失败包装为 ResponseError 并保留 cause。"""
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise ResponseError(
            f"上游响应不符合契约：{exc.error_count()} 处校验错误",
            source=source,
        ) from exc


def validate_wire_items[M: BaseModel](
    model: type[M], payload: JsonValue, *, source: AnnouncementSource
) -> list[M]:
    """校验 wire 对象列表；payload 不是列表时包装为 ResponseError。"""
    if not isinstance(payload, list):
        raise ResponseError("上游响应不符合契约：期望对象列表", source=source)
    return [validate_wire(model, item, source=source) for item in payload]


def merge_announcements(
    existing: Announcement, incoming: Announcement, *, source: AnnouncementSource
) -> Announcement:
    """合并跨页重复的同一公告：并证券与文档、保首次标题，实质冲突报错。"""
    if incoming.announcement_id != existing.announcement_id:
        raise ValueError("只能合并同一身份的公告")
    if (
        existing.published_at is not None
        and incoming.published_at is not None
        and existing.published_at != incoming.published_at
    ):
        raise ResponseError(
            f"公告 {existing.announcement_id} 跨页发布时间冲突", source=source
        )
    if (
        existing.published_date is not None
        and incoming.published_date is not None
        and existing.published_date != incoming.published_date
    ):
        raise ResponseError(
            f"公告 {existing.announcement_id} 跨页发布日期冲突", source=source
        )
    published_at = existing.published_at or incoming.published_at
    published_date = existing.published_date or incoming.published_date
    if (
        published_at is not None
        and published_date is not None
        and published_at.date() != published_date
    ):
        raise ResponseError(
            f"公告 {existing.announcement_id} 跨页日期与时间相互矛盾",
            source=source,
        )
    return Announcement(
        source=existing.source,
        announcement_id=existing.announcement_id,
        title=existing.title or incoming.title,
        published_date=published_date,
        published_at=published_at,
        securities=_merge_securities(existing.securities, incoming.securities),
        documents=merge_documents(
            existing.documents, incoming.documents, source=source
        ),
        raw=existing.raw,
    )


def _merge_securities(
    existing: list[SecurityRef], incoming: list[SecurityRef]
) -> list[SecurityRef]:
    merged: list[SecurityRef] = []
    index: dict[tuple[str, object], int] = {}
    for security in (*existing, *incoming):
        key = (security.code, security.exchange)
        position = index.get(key)
        if position is None:
            index[key] = len(merged)
            merged.append(security)
            continue
        current = merged[position]
        merged[position] = SecurityRef(
            code=current.code,
            name=current.name or security.name,
            exchange=current.exchange,
        )
    return merged


def merge_documents(
    existing: list[AnnouncementDocument],
    incoming: list[AnnouncementDocument],
    *,
    source: AnnouncementSource,
) -> list[AnnouncementDocument]:
    """按完整 URL 合并文档列表：保序、补全标题与角色，已知角色冲突时报错。"""
    merged: list[AnnouncementDocument] = []
    index: dict[str, int] = {}
    for document in (*existing, *incoming):
        position = index.get(document.url)
        if position is None:
            index[document.url] = len(merged)
            merged.append(document)
            continue
        current = merged[position]
        role = current.role
        if current.role is DocumentRole.UNKNOWN:
            role = document.role
        elif (
            document.role is not DocumentRole.UNKNOWN
            and document.role is not current.role
        ):
            raise ResponseError(f"公告文档 {document.url} 角色冲突", source=source)
        merged[position] = AnnouncementDocument(
            url=current.url,
            title=current.title or document.title,
            role=role,
            media_type=current.media_type or document.media_type,
        )
    return merged


class AnnouncementAccumulator:
    """一次查询中的公告去重聚合器；重复身份合并而非追加。"""

    def __init__(self, *, source: AnnouncementSource) -> None:
        self.source = source
        self.items: list[Announcement] = []
        self._index: dict[str, int] = {}

    def add(self, announcement: Announcement) -> bool:
        """加入公告；新身份返回 True，重复身份合并后返回 False。"""
        position = self._index.get(announcement.announcement_id)
        if position is None:
            self._index[announcement.announcement_id] = len(self.items)
            self.items.append(announcement)
            return True
        self.items[position] = merge_announcements(
            self.items[position], announcement, source=self.source
        )
        return False


__all__ = [
    "CHINA_TIMEZONE",
    "AnnouncementAccumulator",
    "absolute_document_url",
    "merge_announcements",
    "merge_documents",
    "normalize_media_type",
    "strip_highlight_tags",
    "url_identity",
    "validate_wire",
    "validate_wire_items",
]
