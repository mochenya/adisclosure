"""按需加载 PDF 解析器，全文保存与返回值截断相互独立。"""

from pathlib import Path

from adisclosure._contracts import DownloadContext
from adisclosure._options import TimeoutArg, Unset
from adisclosure.errors import DownloadError, MarkdownConversionError
from adisclosure.models import (
    Announcement,
    AnnouncementDocument,
    MarkdownResult,
    PDFType,
)


def convert_announcement(
    announcement: Announcement,
    context: DownloadContext,
    *,
    document: AnnouncementDocument | None,
    max_chars: object,
    output_dir: str | Path | None,
    timeout: TimeoutArg | Unset,
    retries: int | None,
) -> MarkdownResult:
    if max_chars is not None:
        if isinstance(max_chars, bool) or not isinstance(max_chars, int):
            raise TypeError("max_chars 必须是整数或 None")
        if max_chars <= 0:
            raise ValueError("max_chars 必须为正整数")

    source = announcement.source
    directory = Path(output_dir) if output_dir is not None else None
    if directory is not None and not directory.is_dir():
        raise DownloadError(f"输出目录不存在或不是目录：{directory}", source=source)

    try:
        from pdf_inspector import process_pdf_bytes
    except ImportError as exc:
        raise ImportError("转换 Markdown 需要安装 adisclosure[markdown]") from exc

    data, filename = context.fetch_pdf_bytes(
        announcement, document=document, timeout=timeout, retries=retries
    )
    try:
        result = process_pdf_bytes(data)
        pdf_type = PDFType(result.pdf_type)
    except (ValueError, RuntimeError, OSError) as exc:
        raise MarkdownConversionError(f"PDF 转换失败：{exc}", source=source) from exc
    del data

    text = result.markdown
    if text is not None and not text.strip():
        text = None

    saved_path = None
    if directory is not None and text is not None:
        saved_path = (directory / filename).with_suffix(".md")
        try:
            handle = saved_path.open("x", encoding="utf-8", newline="")
            try:
                with handle:
                    handle.write(text)
            except OSError:
                saved_path.unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise DownloadError(f"保存 Markdown 失败：{exc}", source=source) from exc

    return MarkdownResult(
        markdown=text[:max_chars] if text is not None else None,
        pdf_type=pdf_type,
        page_count=result.page_count,
        needs_ocr=bool(result.pages_needing_ocr),
        total_chars=len(text or ""),
        saved_path=saved_path,
    )
