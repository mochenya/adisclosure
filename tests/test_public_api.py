"""根公共出口、版本一致性与旧导入根缺失。"""

from __future__ import annotations

import importlib.metadata
import importlib.util

import adisclosure

EXPECTED_EXPORTS = (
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
)
LEGACY_IMPORT_ROOTS = (
    "announcement_common",
    "cninfo_announcement",
    "sse_announcement",
    "szse_announcement",
)


def test_all_is_sorted_and_unique() -> None:
    names = list(adisclosure.__all__)
    assert names == sorted(names)
    assert len(names) == len(set(names))


def test_expected_exports_are_declared_and_resolvable() -> None:
    assert [name for name in EXPECTED_EXPORTS if name not in adisclosure.__all__] == []
    for name in adisclosure.__all__:
        assert getattr(adisclosure, name) is not None


def test_version_matches_installed_metadata() -> None:
    assert adisclosure.__version__ == importlib.metadata.version("adisclosure")


def test_legacy_import_roots_are_absent() -> None:
    for name in LEGACY_IMPORT_ROOTS:
        assert importlib.util.find_spec(name) is None
