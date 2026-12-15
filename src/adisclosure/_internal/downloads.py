"""绑定会话的文档下载编排：文档选择、流式下载与原子替换。"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Protocol

import httpx2

from adisclosure._contracts import DownloadContext
from adisclosure._internal.filenames import build_pdf_filename
from adisclosure._internal.http import map_request_error, raise_for_response_status
from adisclosure._internal.pdf import PDF_MAGIC, is_pdf_file, is_pdf_stream, staged_pdf
from adisclosure._internal.session import (
    Session,
    resolve_operation_retries,
    resolve_operation_timeout,
    to_httpx2_timeout,
)
from adisclosure._options import UNSET, TimeoutArg, Unset
from adisclosure.errors import (
    AmbiguousDocumentError,
    ChallengeError,
    DocumentNotFoundError,
    DownloadError,
    ResponseError,
    UnsupportedDocumentError,
)
from adisclosure.models import (
    Announcement,
    AnnouncementDocument,
    AnnouncementSource,
    DocumentRole,
)

PDF_MEDIA_TYPE = "application/pdf"


class ChallengeSolver(Protocol):
    """源挑战页处理：解析响应文本并安装解题凭据。

    Returns:
        是否识别为挑战页并已安装凭据；True 表示下载编排会受控重取一次。
    """

    def __call__(self, client: httpx2.Client, page_text: str) -> bool: ...


@dataclass
class AnnouncementDownloadContext:
    """绑定原 client 会话的下载上下文；由 client 在返回查询结果前装配。

    Args:
        session: 原 client 的内部会话；复用其连接、关闭状态与等待函数。
        default_timeout: 实例级默认超时，用于解析操作级覆盖。
        pdf_headers: 源特有的静态下载请求头；User-Agent 由会话连接补齐，
            指纹模式会话没有 UA 时交给 transport 提供身份头。
        challenge_solver: 源挑战页处理；None 表示不识别挑战页。
    """

    session: Session
    default_timeout: TimeoutArg
    pdf_headers: Mapping[str, str] = field(default_factory=dict[str, str])
    challenge_solver: ChallengeSolver | None = None

    def download_pdf(
        self,
        announcement: Announcement,
        *,
        directory: str | Path,
        document: AnnouncementDocument | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> Path:
        """下载公告文档为 PDF 并返回目标路径。

        本地已有通过基本校验的同名文件时直接复用，不发起网络请求；
        否则流式写入目标同目录的独有临时文件，校验成功后原子替换目标，
        失败时原文件保留、临时文件清理。

        Args:
            announcement: 已绑定本上下文的公告。
            directory: 必填的目标目录；必须已存在且为目录。
            document: 指定公告所属文档；未传时选择唯一明确的正文文档。
            timeout: 本次下载的超时覆盖；未传继承实例配置，None 禁用超时。
            retries: 本次下载的额外重试次数覆盖；未传继承实例配置，0 禁用重试。

        Returns:
            校验成功后落盘的 PDF 路径。

        Raises:
            ClientClosedError: 原 client 已关闭；命中本地文件也不绕过该检查。
            DocumentNotFoundError: 没有可选择的正文文档。
            AmbiguousDocumentError: 正文候选不唯一。
            ValueError: 显式文档不属于该公告。
            UnsupportedDocumentError: 文档类型已知明确不是 PDF。
            ResponseError: 下载内容不符合 PDF 基本特征。
            ChallengeError: 源挑战重取后仍未返回 PDF。
            DownloadError: 目标目录不可用或本地写入失败。
        """
        selected, filename, effective_timeout, effective_retries = self._prepare(
            announcement, document, timeout, retries
        )
        target_directory = _validate_directory(directory, source=announcement.source)
        target_path = target_directory / filename
        if target_path.is_dir():
            raise DownloadError(
                f"下载目标 {target_path.name} 已被目录占用，无法写入文件",
                source=announcement.source,
            )
        if target_path.is_file() and is_pdf_file(target_path):
            # 工作流重试会反复进入下载阶段；本地有效文件直接复用，避免重复请求源站。
            return target_path
        return self._download(
            url=selected.url,
            target_path=target_path,
            timeout=effective_timeout,
            retries=effective_retries,
        )

    def fetch_pdf_bytes(
        self,
        announcement: Announcement,
        *,
        document: AnnouncementDocument | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> tuple[bytes, str]:
        """返回已校验的 PDF 内容与建议文件名，不写入磁盘。"""
        selected, filename, effective_timeout, effective_retries = self._prepare(
            announcement, document, timeout, retries
        )

        def operation() -> bytes:
            with BytesIO() as buffer:
                self._fetch_pdf(selected.url, timeout=effective_timeout, handle=buffer)
                if not is_pdf_stream(buffer):
                    raise ResponseError(
                        f"下载内容不符合 PDF 基本特征：{selected.url}",
                        source=announcement.source,
                    )
                return buffer.getvalue()

        return self.session.retry(operation, retries=effective_retries), filename

    def _prepare(
        self,
        announcement: Announcement,
        document: AnnouncementDocument | None,
        timeout: TimeoutArg | Unset,
        retries: int | None,
    ) -> tuple[AnnouncementDocument, str, TimeoutArg, int]:
        self.session.ensure_open()
        selected = _select_document(announcement, document)
        if selected.media_type is not None and selected.media_type != PDF_MEDIA_TYPE:
            raise UnsupportedDocumentError(
                f"文档类型 {selected.media_type} 已知不是 PDF，不尝试下载",
                source=announcement.source,
            )
        effective_timeout = resolve_operation_timeout(
            timeout, instance=self.default_timeout
        )
        effective_retries = resolve_operation_retries(
            retries, instance=self.session.retries
        )
        filename = build_pdf_filename(
            source=announcement.source,
            announcement_id=announcement.announcement_id,
            announcement_title=selected.title or announcement.title,
            document_url=selected.url,
        )
        return selected, filename, effective_timeout, effective_retries

    def _download(
        self, *, url: str, target_path: Path, timeout: TimeoutArg, retries: int
    ) -> Path:
        source = self.session.source

        def operation() -> Path:
            try:
                with staged_pdf(target_path) as (temporary_path, handle):
                    self._fetch_pdf(url, timeout=timeout, handle=handle)
                    handle.close()
                    if not is_pdf_file(temporary_path):
                        raise ResponseError(
                            "下载内容不符合 PDF 基本特征"
                            f"（缺少 %PDF- 文件头或 %%EOF 结尾）：{url}",
                            source=source,
                        )
                    os.replace(temporary_path, target_path)
            except OSError as exc:
                raise DownloadError(f"写入下载文件失败：{exc}", source=source) from exc
            return target_path

        return self.session.retry(operation, retries=retries)

    def _fetch_pdf(self, url: str, *, timeout: TimeoutArg, handle: BinaryIO) -> None:
        """GET 并流式写入句柄；SSE 挑战页只允许受控重取一次。"""
        headers = self._request_headers()
        challenge_attempted = False
        while True:
            try:
                with self.session.client.stream(
                    "GET",
                    url,
                    headers=headers,
                    timeout=to_httpx2_timeout(timeout),
                    follow_redirects=True,
                ) as response:
                    raise_for_response_status(response, source=self.session.source)
                    iterator = response.iter_bytes()
                    first = _read_at_least(iterator, len(PDF_MAGIC))
                    if first.startswith(PDF_MAGIC):
                        handle.write(first)
                        for chunk in iterator:
                            handle.write(chunk)
                        return
                    page_text = (first + b"".join(iterator)).decode("utf-8", "replace")
                    if (
                        not challenge_attempted
                        and self.challenge_solver is not None
                        and self.challenge_solver(self.session.client, page_text)
                    ):
                        challenge_attempted = True
                        continue
                    if challenge_attempted:
                        raise ChallengeError(
                            f"挑战重取后仍未返回 PDF：{url}",
                            source=self.session.source,
                        )
                    raise ResponseError(
                        f"下载地址返回的内容不是 PDF：{url}",
                        source=self.session.source,
                    )
            except (httpx2.RequestError, httpx2.InvalidURL) as exc:
                # 与 Session.request_json 一致：连接、超时与读取错误统一映射，
                # 由会话重试层决定是否重新尝试。
                error = map_request_error(exc, source=self.session.source)
                raise error from exc

    def _request_headers(self) -> dict[str, str]:
        headers = dict(self.pdf_headers)
        user_agent = self.session.client.headers.get("User-Agent")
        if user_agent is not None and "User-Agent" not in headers:
            headers["User-Agent"] = user_agent
        return headers


def bind_download_context(
    announcements: Iterable[Announcement], context: DownloadContext
) -> None:
    """把原 client 的下载上下文装配到查询结果的全部公告。

    Args:
        announcements: 本次查询返回的公告；通常是 AnnouncementQueryResult.items。
        context: 绑定原 client 会话的下载上下文。
    """
    for announcement in announcements:
        # _download_context 为 Announcement 的内部运行时绑定，仅在此处统一装配。
        announcement._download_context = context


def _select_document(
    announcement: Announcement, document: AnnouncementDocument | None
) -> AnnouncementDocument:
    """按下载契约选择文档：显式文档需属于公告；未传时要求唯一正文。"""
    if document is not None:
        if document not in announcement.documents:
            raise ValueError("指定文档不属于该公告，不能跨公告下载")
        return document
    mains = [item for item in announcement.documents if item.role is DocumentRole.MAIN]
    if not mains:
        raise DocumentNotFoundError(
            "公告没有可下载的正文文档；请检查 documents 或显式指定 document",
            source=announcement.source,
        )
    if len(mains) > 1:
        raise AmbiguousDocumentError(
            "公告存在多个正文文档，必须显式指定 document",
            source=announcement.source,
        )
    return mains[0]


def _validate_directory(directory: str | Path, *, source: AnnouncementSource) -> Path:
    path = Path(directory)
    if not path.is_dir():
        raise DownloadError(f"下载目录不存在或不是目录：{path}", source=source)
    return path


def _read_at_least(iterator: Iterator[bytes], size: int) -> bytes:
    """读取迭代器直到累计至少 size 字节或耗尽。"""
    chunks: list[bytes] = []
    length = 0
    for chunk in iterator:
        chunks.append(chunk)
        length += len(chunk)
        if length >= size:
            break
    return b"".join(chunks)


__all__ = [
    "PDF_MEDIA_TYPE",
    "AnnouncementDownloadContext",
    "ChallengeSolver",
    "bind_download_context",
]
