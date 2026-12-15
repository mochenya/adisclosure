"""PDF 基本校验、独有临时文件与原子替换。"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

PDF_MAGIC = b"%PDF-"
PDF_EOF = b"%%EOF"
PDF_EOF_SEARCH_BYTES = 2048


def is_pdf_file(path: Path) -> bool:
    """检查文件的基本 PDF 特征：%PDF- 文件头且末尾窗口存在 %%EOF。

    只证明基本格式特征，不代表内容可完整解析或经过安全审计。

    Args:
        path: 待检查的本地文件路径。

    Returns:
        满足基本特征时为 True；文件不可读或特征缺失时为 False。
    """
    try:
        with path.open("rb") as file:
            return is_pdf_stream(file)
    except OSError:
        return False


def is_pdf_stream(file: BinaryIO) -> bool:
    """从流起点检查 PDF 文件头与结尾，检查后不保留读指针。"""
    file.seek(0)
    if file.read(len(PDF_MAGIC)) != PDF_MAGIC:
        return False
    file.seek(0, os.SEEK_END)
    size = file.tell()
    file.seek(max(0, size - PDF_EOF_SEARCH_BYTES))
    return PDF_EOF in file.read()


@contextmanager
def staged_pdf(target_path: Path) -> Generator[tuple[Path, BinaryIO]]:
    """在目标同目录创建本次独有的临时文件。

    临时文件名随机、不复用固定 .part 名，也不会预先删除或覆盖原文件；
    退出上下文时若临时文件尚未通过 os.replace 接管则自动清理。

    Args:
        target_path: 最终目标文件路径；其父目录必须已存在。

    Yields:
        (临时文件路径, 以二进制写入模式的句柄) 二元组。

    Raises:
        OSError: 临时文件创建失败时由调用方转换为 DownloadError。
    """
    descriptor, name = tempfile.mkstemp(
        prefix=f".{target_path.name}.", suffix=".part", dir=target_path.parent
    )
    temporary_path = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            yield temporary_path, handle
    finally:
        temporary_path.unlink(missing_ok=True)


__all__ = [
    "PDF_EOF",
    "PDF_EOF_SEARCH_BYTES",
    "PDF_MAGIC",
    "is_pdf_file",
    "is_pdf_stream",
    "staged_pdf",
]
