"""安全文件名与稳定文档标识。"""

from __future__ import annotations

import hashlib
import re

from adisclosure.models import AnnouncementSource

# 上游标题可能含斜杠、冒号、换行等字符；统一替换为空格，既避免非法路径，
# 也保留足够的人可读信息用于本地排查。
INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
WHITESPACE_RE = re.compile(r"\s+")
# Windows 保留名即使带扩展名也可能无法正常创建，需要追加下划线规避。
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    "COM1",
    "COM2",
    "COM3",
    "COM4",
    "COM5",
    "COM6",
    "COM7",
    "COM8",
    "COM9",
    "LPT1",
    "LPT2",
    "LPT3",
    "LPT4",
    "LPT5",
    "LPT6",
    "LPT7",
    "LPT8",
    "LPT9",
}
MAX_FILENAME_STEM_LENGTH = 80
DOCUMENT_ID_DIGEST_LENGTH = 12
FALLBACK_STEM = "announcement"


def sanitize_filename_part(value: str | None) -> str | None:
    """清洗文件名片段。

    Args:
        value: 待清洗的原始片段；None 表示缺失。

    Returns:
        非法字符与连续空白折叠、去除首尾点与空格后的片段；清洗后为空时返回 None。
    """
    if value is None:
        return None
    sanitized = INVALID_FILENAME_CHARS_RE.sub(" ", value).strip(" .")
    sanitized = WHITESPACE_RE.sub(" ", sanitized)
    return sanitized or None


def build_pdf_filename(
    *,
    source: AnnouncementSource,
    announcement_id: str,
    announcement_title: str | None,
    document_url: str,
) -> str:
    """构造包含稳定身份摘要的 PDF 文件名。

    可读 stem 由公告身份与标题组成；后缀是源与文档 URL 的 SHA-256 前缀，
    用于区分同标题的正文/附件与跨源同名文档。标题过长时先截断可读部分，
    摘要后缀始终保留在最终文件名中。

    Args:
        source: 公告数据源。
        announcement_id: 非空的公告身份。
        announcement_title: 公告或文档标题；缺失时为 None。
        document_url: 文档完整 URL；用于生成稳定摘要，不直接写入文件名。

    Returns:
        以 .pdf 结尾的安全文件名，不含目录部分。
    """
    digest = hashlib.sha256(document_url.encode("utf-8")).hexdigest()
    suffix = f"-{source.value}-{digest[:DOCUMENT_ID_DIGEST_LENGTH]}"
    sanitized_id = sanitize_filename_part(announcement_id)
    sanitized_title = sanitize_filename_part(announcement_title)
    if sanitized_id and sanitized_title:
        stem = f"{sanitized_id} - {sanitized_title}"
    else:
        stem = sanitized_id or sanitized_title or FALLBACK_STEM
    if stem.upper() in WINDOWS_RESERVED_NAMES:
        stem = f"{stem}_"
    available = MAX_FILENAME_STEM_LENGTH - len(suffix)
    stem = stem[:available].rstrip(" .") or FALLBACK_STEM
    return f"{stem}{suffix}.pdf"


__all__ = [
    "DOCUMENT_ID_DIGEST_LENGTH",
    "FALLBACK_STEM",
    "INVALID_FILENAME_CHARS_RE",
    "MAX_FILENAME_STEM_LENGTH",
    "WHITESPACE_RE",
    "WINDOWS_RESERVED_NAMES",
    "build_pdf_filename",
    "sanitize_filename_part",
]
