"""SSE 文件组 → Announcement 的映射（含组拆分与身份回退）。"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit

from pydantic import JsonValue

from adisclosure._internal.mapping import (
    absolute_document_url,
    merge_documents,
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
from adisclosure.sse.endpoints import PDF_BASE_URL
from adisclosure.sse.models import SseBulletinFile


def split_group(
    files: list[SseBulletinFile], raw_group: list[JsonValue]
) -> list[tuple[list[SseBulletinFile], list[JsonValue]]]:
    """按可靠组标识拆分分组；标识冲突且无法归属时报 ResponseError。"""
    group_ids = {_group_id(file) for file in files if _group_id(file) is not None}
    if len(group_ids) <= 1:
        return [(files, raw_group)]
    if any(_group_id(file) is None for file in files):
        raise ResponseError(
            "SSE 分组包含多个组标识且存在缺失标识的文件，无法确定公告边界",
            source=AnnouncementSource.SSE,
        )
    grouped_files: dict[str, list[SseBulletinFile]] = {}
    grouped_raw: dict[str, list[JsonValue]] = {}
    for index, file in enumerate(files):
        group_id = _group_id(file)
        assert group_id is not None  # 上面的分支已排除缺失情况
        grouped_files.setdefault(group_id, []).append(file)
        if index < len(raw_group):
            grouped_raw.setdefault(group_id, []).append(raw_group[index])
    return [
        (grouped_files[group_id], grouped_raw.get(group_id, []))
        for group_id in grouped_files
    ]


def map_group(files: list[SseBulletinFile], raw_group: list[JsonValue]) -> Announcement:
    """把一个公告文件组映射为一则公告；身份或日期不可靠时报 ResponseError。"""
    if not files:
        raise ResponseError("SSE 空分组无法映射为公告", source=AnnouncementSource.SSE)
    documents: list[AnnouncementDocument] = []
    resolved_urls: dict[int, str] = {}
    for index, file in enumerate(files):
        raw_url = (file.url or "").strip()
        if not raw_url:
            continue
        url = _absolute_url(raw_url)
        resolved_urls[index] = url
        documents.append(
            AnnouncementDocument(
                url=url,
                title=file.title,
                role=_map_role(file.org_file_type),
                media_type=_media_type(url),
            )
        )
    # 同组重复文件按文档身份合并：角色 unknown 可被可靠角色补足，
    # 已知角色冲突时报 ResponseError。
    documents = merge_documents([], documents, source=AnnouncementSource.SSE)
    announcement_id = _group_identity(files, resolved_urls)
    securities: list[SecurityRef] = []
    for file in files:
        code = (file.security_code or "").strip()
        if not code:
            continue
        securities.append(
            SecurityRef(
                code=code,
                name=(file.security_name or "").strip() or None,
                exchange=Exchange.SSE,
            )
        )
    return Announcement(
        source=AnnouncementSource.SSE,
        announcement_id=announcement_id,
        title=_group_title(files),
        published_date=_group_date(files),
        published_at=None,
        securities=securities,
        documents=documents,
        raw=[item for item in raw_group if isinstance(item, dict)],
    )


def _group_id(file: SseBulletinFile) -> str | None:
    value = (file.org_bulletin_id or "").strip()
    return value or None


def _group_identity(files: list[SseBulletinFile], resolved_urls: dict[int, str]) -> str:
    group_ids = {_group_id(file) for file in files if _group_id(file) is not None}
    if len(group_ids) == 1:
        return f"group:{next(iter(group_ids))}"
    mains = [
        index
        for index, file in enumerate(files)
        if file.org_file_type == 0 and index in resolved_urls
    ]
    if len(mains) != 1:
        raise ResponseError(
            "SSE 分组缺少可靠组标识，且没有唯一明确的正文 URL 作为回退身份",
            source=AnnouncementSource.SSE,
        )
    return url_identity(resolved_urls[mains[0]])


def _group_title(files: list[SseBulletinFile]) -> str | None:
    """正文 TITLE 优先；无正文时仅在组内标题唯一一致时才采用。"""
    mains = [file for file in files if file.org_file_type == 0]
    if mains:
        for file in mains:
            title = (file.title or "").strip()
            if title:
                return title
        return None
    titles = {(file.title or "").strip() for file in files}
    titles.discard("")
    if len(titles) == 1:
        return next(iter(titles))
    return None


def _group_date(files: list[SseBulletinFile]) -> date | None:
    for file in files:
        value = (file.sse_date or "").strip()
        if not value:
            continue
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ResponseError(
                f"SSE 公告日期无法解析：{value!r}",
                source=AnnouncementSource.SSE,
            ) from exc
    return None


def _map_role(file_type: int | None) -> DocumentRole:
    if file_type == 0:
        return DocumentRole.MAIN
    if file_type == 1:
        return DocumentRole.ATTACHMENT
    return DocumentRole.UNKNOWN


def _media_type(url: str) -> str | None:
    if urlsplit(url).path.lower().endswith(".pdf"):
        return "application/pdf"
    return None


def _absolute_url(value: str) -> str:
    try:
        return absolute_document_url(PDF_BASE_URL, value)
    except ValueError as exc:
        raise ResponseError(
            f"SSE 文件地址无法解析：{value!r}",
            source=AnnouncementSource.SSE,
        ) from exc


__all__ = ["map_group", "split_group"]
