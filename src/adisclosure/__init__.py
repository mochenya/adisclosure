"""adisclosure：巨潮资讯、上交所、深交所公告的同步查询与下载客户端。"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as metadata_version

from adisclosure.cninfo import CninfoClient
from adisclosure.errors import (
    AmbiguousDocumentError,
    AmbiguousSecurityError,
    AnnouncementError,
    BlockedError,
    ChallengeError,
    ClientClosedError,
    DocumentNotFoundError,
    DownloadError,
    MarkdownConversionError,
    RateLimitError,
    ResponseError,
    RetryableError,
    ServerError,
    TransportError,
    UnboundAnnouncementError,
    UnsupportedDocumentError,
)
from adisclosure.models import (
    Announcement,
    AnnouncementDocument,
    AnnouncementQueryResult,
    AnnouncementSource,
    DocumentRole,
    Exchange,
    MarkdownResult,
    PDFType,
    SecurityRef,
)
from adisclosure.sse import SseClient
from adisclosure.szse import SzseClient

DISTRIBUTION_NAME = "adisclosure"
UNKNOWN_VERSION = "0.0.0+unknown"


def _resolve_version() -> str:
    try:
        return metadata_version(DISTRIBUTION_NAME)
    except PackageNotFoundError:
        return UNKNOWN_VERSION


__version__ = _resolve_version()

__all__ = [
    "AmbiguousDocumentError",
    "AmbiguousSecurityError",
    "Announcement",
    "AnnouncementDocument",
    "AnnouncementError",
    "AnnouncementQueryResult",
    "AnnouncementSource",
    "BlockedError",
    "ChallengeError",
    "ClientClosedError",
    "CninfoClient",
    "DocumentNotFoundError",
    "DocumentRole",
    "DownloadError",
    "Exchange",
    "MarkdownConversionError",
    "MarkdownResult",
    "PDFType",
    "RateLimitError",
    "ResponseError",
    "RetryableError",
    "SecurityRef",
    "ServerError",
    "SseClient",
    "SzseClient",
    "TransportError",
    "UnboundAnnouncementError",
    "UnsupportedDocumentError",
    "__version__",
]
