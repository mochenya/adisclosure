"""内部下载契约：公共模型通过该 Protocol 调用绑定会话的下载实现。"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from adisclosure._options import UNSET, TimeoutArg, Unset

if TYPE_CHECKING:
    from adisclosure.models import Announcement, AnnouncementDocument


@runtime_checkable
class DownloadContext(Protocol):
    """绑定原 client 会话的下载上下文；由 client 在返回查询结果前装配。"""

    def fetch_pdf_bytes(
        self,
        announcement: Announcement,
        *,
        document: AnnouncementDocument | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> tuple[bytes, str]:
        """返回已校验的 PDF 内容与建议文件名，不写入磁盘。"""
        ...

    def download_pdf(
        self,
        announcement: Announcement,
        *,
        directory: str | Path,
        document: AnnouncementDocument | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> Path:
        """下载公告 PDF 并返回目标路径。"""
        ...


__all__ = ["DownloadContext"]
