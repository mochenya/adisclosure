"""公共下载行为：文档选择、PDF 校验、原子替换与失败保留原文件。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import httpx2
import pytest

from adisclosure import (
    AmbiguousDocumentError,
    Announcement,
    AnnouncementDocument,
    AnnouncementSource,
    ClientClosedError,
    DocumentNotFoundError,
    DocumentRole,
    DownloadError,
    MarkdownConversionError,
    PDFType,
    RateLimitError,
    ResponseError,
    TransportError,
    UnboundAnnouncementError,
    UnsupportedDocumentError,
)
from adisclosure._internal.downloads import (
    AnnouncementDownloadContext,
    ChallengeSolver,
    bind_download_context,
)
from adisclosure._internal.filenames import build_pdf_filename
from adisclosure._internal.session import Session
from tests.conftest import MockTransportRecorder, build_announcement

VALID_PDF = b"%PDF-1.7\nbody\n%%EOF\n"
TRUNCATED_PDF = b"%PDF-1.7\ntruncated"
NOT_PDF = b"<html>not pdf</html>"
PDF_URL = "https://static.example.com/docs/1225275820.PDF"


def _response(
    content: bytes = VALID_PDF,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx2.Response:
    return httpx2.Response(status, content=content, headers=headers)


def _document(**overrides: object) -> AnnouncementDocument:
    payload: dict[str, Any] = {
        "url": PDF_URL,
        "title": None,
        "role": DocumentRole.MAIN,
        "media_type": "application/pdf",
    }
    payload.update(overrides)
    return AnnouncementDocument(**payload)


def _announcement(
    *documents: AnnouncementDocument, title: str | None = "测试公告"
) -> Announcement:
    return build_announcement(
        source=AnnouncementSource.SZSE,
        documents=list(documents),
        title=title,
    )


def _expected_name(announcement: Announcement, document: AnnouncementDocument) -> str:
    return build_pdf_filename(
        source=announcement.source,
        announcement_id=announcement.announcement_id,
        announcement_title=document.title or announcement.title,
        document_url=document.url,
    )


def _prepared_target(
    tmp_path: Path,
    announcement: Announcement,
    document: AnnouncementDocument,
    content: bytes = b"<html>old error</html>",
) -> Path:
    target = tmp_path / _expected_name(announcement, document)
    target.write_bytes(content)
    return target


@dataclass
class _Harness:
    recorder: MockTransportRecorder
    session: Session
    context: AnnouncementDownloadContext
    sleeps: list[float] = field(default_factory=list[float])


def _build_session(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    source: AnnouncementSource,
    retries: int,
) -> Session:
    http_client = httpx2.Client(
        transport=httpx2.MockTransport(handler), trust_env=False
    )
    return Session(
        source=source,
        client=http_client,
        retries=retries,
        inter_page_delay=0.0,
    )


def _harness(
    responses: Sequence[httpx2.Response],
    *,
    source: AnnouncementSource = AnnouncementSource.SZSE,
    retries: int = 2,
    pdf_headers: dict[str, str] | None = None,
    challenge_solver: ChallengeSolver | None = None,
) -> _Harness:
    recorder = MockTransportRecorder(responses)
    session = _build_session(recorder, source=source, retries=retries)
    context = AnnouncementDownloadContext(
        session=session,
        default_timeout=10.0,
        pdf_headers=pdf_headers or {},
        challenge_solver=challenge_solver,
    )
    harness = _Harness(recorder=recorder, session=session, context=context)
    session.sleeper = harness.sleeps.append
    return harness


def _bind(harness: _Harness, announcement: Announcement) -> Announcement:
    bind_download_context([announcement], harness.context)
    return announcement


def test_unbound_announcement_raises_and_makes_no_request(
    tmp_path: Path,
) -> None:
    harness = _harness([])
    announcement = _announcement(_document())

    with pytest.raises(UnboundAnnouncementError):
        announcement.download_pdf(directory=tmp_path)

    assert harness.recorder.requests == []


def test_closed_session_rejects_download_even_with_cached_file(
    tmp_path: Path,
) -> None:
    harness = _harness([])
    document = _document()
    announcement = _bind(harness, _announcement(document))
    _prepared_target(tmp_path, announcement, document, VALID_PDF)
    harness.session.close()

    with pytest.raises(ClientClosedError):
        announcement.download_pdf(directory=tmp_path)

    assert harness.recorder.requests == []


def test_missing_main_document_raises(tmp_path: Path) -> None:
    harness = _harness([])
    announcement = _bind(
        harness,
        _announcement(_document(role=DocumentRole.ATTACHMENT)),
    )

    with pytest.raises(DocumentNotFoundError):
        announcement.download_pdf(directory=tmp_path)

    assert harness.recorder.requests == []


def test_multiple_main_documents_require_explicit_selection(
    tmp_path: Path,
) -> None:
    main = _document(url=PDF_URL)
    # 第二个正文的媒体类型未知，仍不能被“恰好是 PDF 的那个”掩盖歧义。
    second_main = _document(
        url="https://static.example.com/docs/second.PDF", media_type=None
    )
    harness = _harness([_response()])
    announcement = _bind(harness, _announcement(main, second_main))

    with pytest.raises(AmbiguousDocumentError):
        announcement.download_pdf(directory=tmp_path)

    path = announcement.download_pdf(directory=tmp_path, document=second_main)

    assert path == tmp_path / _expected_name(announcement, second_main)
    assert path.read_bytes() == VALID_PDF


def test_unknown_role_document_can_be_selected_explicitly(
    tmp_path: Path,
) -> None:
    attachment = _document(role=DocumentRole.ATTACHMENT)
    harness = _harness([_response()])
    announcement = _bind(harness, _announcement(attachment))

    path = announcement.download_pdf(directory=tmp_path, document=attachment)

    assert path.read_bytes() == VALID_PDF


def test_foreign_document_raises_value_error(tmp_path: Path) -> None:
    harness = _harness([])
    announcement = _bind(harness, _announcement(_document()))
    foreign = _document(url="https://static.example.com/other.PDF")

    with pytest.raises(ValueError, match="不属于"):
        announcement.download_pdf(directory=tmp_path, document=foreign)

    assert harness.recorder.requests == []


def test_known_non_pdf_document_is_rejected_without_request(
    tmp_path: Path,
) -> None:
    harness = _harness([])
    announcement = _bind(harness, _announcement(_document(media_type="text/html")))

    with pytest.raises(UnsupportedDocumentError):
        announcement.download_pdf(directory=tmp_path)

    assert harness.recorder.requests == []


def test_unknown_media_type_is_attempted_and_validated_by_content(
    tmp_path: Path,
) -> None:
    document = _document(media_type=None)
    harness = _harness([_response()])
    announcement = _bind(harness, _announcement(document))

    path = announcement.download_pdf(directory=tmp_path)

    assert path.read_bytes() == VALID_PDF
    assert len(harness.recorder.requests) == 1
    request = harness.recorder.requests[0]
    assert request.method == "GET"
    assert str(request.url) == PDF_URL


def test_non_pdf_response_raises_response_error_and_cleans_temp(
    tmp_path: Path,
) -> None:
    harness = _harness([_response(NOT_PDF)])
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(ResponseError, match="不是 PDF"):
        announcement.download_pdf(directory=tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_truncated_pdf_response_is_rejected_without_leaving_file(
    tmp_path: Path,
) -> None:
    harness = _harness([_response(TRUNCATED_PDF)])
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(ResponseError, match="PDF 基本特征"):
        announcement.download_pdf(directory=tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_eof_outside_tail_window_is_rejected(tmp_path: Path) -> None:
    harness = _harness([_response(b"%PDF-1.7\n%%EOF" + b"x" * 2049)])
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(ResponseError, match="PDF 基本特征"):
        announcement.download_pdf(directory=tmp_path)


def test_valid_local_file_is_reused_without_network(tmp_path: Path) -> None:
    document = _document()
    harness = _harness([])
    announcement = _bind(harness, _announcement(document))
    target = _prepared_target(tmp_path, announcement, document, VALID_PDF)

    path = announcement.download_pdf(directory=tmp_path)

    assert path == target
    assert harness.recorder.requests == []


def test_corrupt_existing_file_is_replaced_after_validation(
    tmp_path: Path,
) -> None:
    document = _document()
    harness = _harness([_response()])
    announcement = _bind(harness, _announcement(document))
    target = _prepared_target(tmp_path, announcement, document)

    path = announcement.download_pdf(directory=tmp_path)

    assert path == target
    assert target.read_bytes() == VALID_PDF


def test_failed_download_keeps_original_file_and_cleans_temp(
    tmp_path: Path,
) -> None:
    document = _document()
    harness = _harness([_response(NOT_PDF)])
    announcement = _bind(harness, _announcement(document))
    target = _prepared_target(tmp_path, announcement, document)

    with pytest.raises(ResponseError):
        announcement.download_pdf(directory=tmp_path)

    assert target.read_bytes() == b"<html>old error</html>"
    assert sorted(item.name for item in tmp_path.iterdir()) == [target.name]


def test_rate_limit_retry_respects_retry_after(tmp_path: Path) -> None:
    harness = _harness(
        [_response(status=429, headers={"Retry-After": "2"}), _response()],
        retries=1,
    )
    announcement = _bind(harness, _announcement(_document()))

    path = announcement.download_pdf(directory=tmp_path)

    assert path.read_bytes() == VALID_PDF
    assert harness.sleeps == [2.0]
    assert len(harness.recorder.requests) == 2


def test_explicit_retries_zero_disables_retry(tmp_path: Path) -> None:
    harness = _harness([_response(status=429)], retries=2)
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(RateLimitError):
        announcement.download_pdf(directory=tmp_path, retries=0)

    assert harness.sleeps == []
    assert len(harness.recorder.requests) == 1


def test_non_pdf_response_is_not_retried(tmp_path: Path) -> None:
    harness = _harness([_response(NOT_PDF)], retries=2)
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(ResponseError):
        announcement.download_pdf(directory=tmp_path)

    assert len(harness.recorder.requests) == 1


def test_connection_failure_is_mapped_and_temp_is_cleaned(
    tmp_path: Path,
) -> None:
    attempts: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request)
        raise httpx2.ConnectError("connection refused")

    session = _build_session(handler, source=AnnouncementSource.SZSE, retries=1)
    context = AnnouncementDownloadContext(session=session, default_timeout=10.0)
    announcement = _announcement(_document())
    bind_download_context([announcement], context)
    sleeps: list[float] = []
    session.sleeper = sleeps.append

    with pytest.raises(TransportError, match="网络请求失败"):
        announcement.download_pdf(directory=tmp_path)

    assert len(attempts) == 2
    assert sleeps == [0.5]
    assert list(tmp_path.iterdir()) == []


def test_invalid_overrides_raise_before_network(tmp_path: Path) -> None:
    harness = _harness([])
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(ValueError):
        announcement.download_pdf(directory=tmp_path, retries=-1)
    with pytest.raises(ValueError):
        announcement.download_pdf(directory=tmp_path, timeout=-1.0)

    assert harness.recorder.requests == []


def test_missing_directory_raises_download_error(tmp_path: Path) -> None:
    harness = _harness([])
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(DownloadError, match="不是目录"):
        announcement.download_pdf(directory=tmp_path / "missing")

    assert harness.recorder.requests == []


def test_file_as_directory_raises_download_error(tmp_path: Path) -> None:
    file_path = tmp_path / "not-a-directory"
    file_path.write_text("x", encoding="utf-8")
    harness = _harness([])
    announcement = _bind(harness, _announcement(_document()))

    with pytest.raises(DownloadError, match="不是目录"):
        announcement.download_pdf(directory=file_path)

    assert harness.recorder.requests == []


def test_directory_occupying_target_raises_download_error(
    tmp_path: Path,
) -> None:
    document = _document()
    harness = _harness([])
    announcement = _bind(harness, _announcement(document))
    (tmp_path / _expected_name(announcement, document)).mkdir()

    with pytest.raises(DownloadError, match="目录"):
        announcement.download_pdf(directory=tmp_path)

    assert harness.recorder.requests == []


def test_temp_files_are_unique_between_attempts_and_cleaned(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        seen.append(sorted(item.name for item in tmp_path.iterdir()))
        if len(seen) == 1:
            return _response(status=500)
        return _response()

    session = _build_session(handler, source=AnnouncementSource.SZSE, retries=1)
    context = AnnouncementDownloadContext(session=session, default_timeout=10.0)
    document = _document()
    announcement = _announcement(document)
    bind_download_context([announcement], context)
    sleeps: list[float] = []
    session.sleeper = sleeps.append

    target = announcement.download_pdf(directory=tmp_path)

    assert target.read_bytes() == VALID_PDF
    assert len(seen) == 2
    assert len(seen[0]) == 1
    assert len(seen[1]) == 1
    assert seen[0] != seen[1]
    assert seen[0][0].endswith(".part")
    assert seen[0][0] != f"{target.name}.part"
    assert sorted(item.name for item in tmp_path.iterdir()) == [target.name]


def test_streamed_responses_are_closed_on_success_and_failure(
    tmp_path: Path,
) -> None:
    success_response = _response()
    success_harness = _harness([success_response])
    success_announcement = _bind(success_harness, _announcement(_document()))

    success_announcement.download_pdf(directory=tmp_path)

    assert success_response.is_closed is True

    failure_response = _response(NOT_PDF)
    failure_harness = _harness([failure_response])
    failure_announcement = _bind(
        failure_harness,
        _announcement(_document(url="https://static.example.com/other.PDF")),
    )

    with pytest.raises(ResponseError):
        failure_announcement.download_pdf(directory=tmp_path)

    assert failure_response.is_closed is True


def _text_pdf() -> bytes:
    """构造带交叉引用表的单页 PDF，直接测试真实解析器。"""
    stream = b"BT /F1 12 Tf 72 700 Td (Annual report for the financial year 2025) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    data = b"%PDF-1.4\n"
    xref = b"xref\n0 6\n0000000000 65535 f \n"
    for number, obj in enumerate(objects, 1):
        xref += b"%010d 00000 n \n" % len(data)
        data += b"%d 0 obj\n%s\nendobj\n" % (number, obj)
    trailer = b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % len(data)
    return data + xref + trailer


def test_markdown_in_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    harness = _harness([_response(status=503), _response(_text_pdf())], retries=0)
    item = _bind(harness, _announcement(_document()))
    result = item.to_markdown(retries=1)
    assert result.markdown and "Annual report" in result.markdown
    assert result.page_count == 1
    assert result.total_chars == len(result.markdown)
    assert not result.truncated and result.saved_path is None
    assert list(tmp_path.iterdir()) == []
    harness.session.close()
    with pytest.raises(ClientClosedError):
        item.to_markdown()


def test_markdown_save_full_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    response = SimpleNamespace(
        markdown="标题\n正文", pdf_type="mixed", page_count=2, pages_needing_ocr=[2]
    )
    monkeypatch.setattr("pdf_inspector.process_pdf_bytes", Mock(return_value=response))
    harness = _harness([_response(), _response()])
    attachment = _document(role=DocumentRole.ATTACHMENT)
    item = _bind(harness, _announcement(attachment))
    result = item.to_markdown(document=attachment, max_chars=2, output_dir=tmp_path)
    assert result.markdown == "标题" and result.total_chars == 5
    assert result.model_dump()["truncated"] is True
    assert result.needs_ocr and result.pdf_type is PDFType.MIXED
    path = (tmp_path / _expected_name(item, attachment)).with_suffix(".md")
    assert result.saved_path == path
    assert path.read_text(encoding="utf-8") == response.markdown
    path.write_text("edited", encoding="utf-8")
    with pytest.raises(DownloadError):
        item.to_markdown(document=attachment, output_dir=tmp_path)
    assert path.read_text(encoding="utf-8") == "edited"


def test_markdown_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    response = SimpleNamespace(
        markdown=None, pdf_type="scanned", page_count=1, pages_needing_ocr=[1]
    )
    monkeypatch.setattr("pdf_inspector.process_pdf_bytes", Mock(return_value=response))
    item = _bind(_harness([_response()]), _announcement(_document()))
    result = item.to_markdown(output_dir=tmp_path)
    assert result.markdown is None and result.saved_path is None
    assert result.needs_ocr and not result.truncated and result.total_chars == 0
    assert list(tmp_path.iterdir()) == []


def test_markdown_errors(tmp_path: Path) -> None:
    harness = _harness([_response(TRUNCATED_PDF), _response()])
    item = _bind(harness, _announcement(_document()))
    with pytest.raises(TypeError):
        item.to_markdown(max_chars=True)
    with pytest.raises(ValueError):
        item.to_markdown(max_chars=0)
    with pytest.raises(DownloadError):
        item.to_markdown(output_dir=tmp_path / "missing")
    assert not harness.recorder.requests
    with pytest.raises(ResponseError):
        item.to_markdown()
    with pytest.raises(MarkdownConversionError):
        item.to_markdown()
