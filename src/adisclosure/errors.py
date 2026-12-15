"""公共错误契约：全部库运行错误继承 AnnouncementError。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from adisclosure.models import AnnouncementSource


class AnnouncementError(Exception):
    """本库运行错误基类。

    Args:
        message: 可理解的中文错误消息。
        source: 出错的数据源；跨源操作或本地错误可为 None。
    """

    def __init__(
        self, message: str, *, source: AnnouncementSource | None = None
    ) -> None:
        super().__init__(message)
        self.source = source


class RetryableError(AnnouncementError):
    """内部重试可捕获的类别。

    Args:
        retry_after: 上游要求的冷却秒数；无有效值时为 None。
    """

    def __init__(
        self,
        message: str,
        *,
        source: AnnouncementSource | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, source=source)
        self.retry_after = retry_after


class TransportError(RetryableError):
    """网络、超时与协议传输错误。"""


class RateLimitError(RetryableError):
    """HTTP 429 限流。"""


class ServerError(RetryableError):
    """HTTP 5xx 服务端错误；不等同于限流。"""


class ResponseError(AnnouncementError):
    """响应结构、身份、时间或 PDF 内容不符合契约。"""


class BlockedError(AnnouncementError):
    """403 或识别出的风控拦截；不做普通重试。"""


class ChallengeError(BlockedError):
    """源站挑战解析或受控解题失败。"""


class ClientClosedError(AnnouncementError):
    """原 client 已关闭，不能继续查询或下载。"""


class UnboundAnnouncementError(AnnouncementError):
    """公告不存在运行时会话绑定（例如反序列化对象）。"""


class AmbiguousSecurityError(AnnouncementError):
    """单值证券属性对应多个证券，无法给出唯一值。"""


class DocumentNotFoundError(AnnouncementError):
    """公告没有可选择的正文文档。"""


class AmbiguousDocumentError(AnnouncementError):
    """正文候选不唯一，必须显式指定文档。"""


class UnsupportedDocumentError(AnnouncementError):
    """已知明确不是 PDF 的文档。"""


class DownloadError(AnnouncementError):
    """本地路径、文件读取、写入或原子替换失败。"""


class MarkdownConversionError(AnnouncementError):
    """PDF 解析或 Markdown 转换失败。"""


__all__ = [
    "AmbiguousDocumentError",
    "AmbiguousSecurityError",
    "AnnouncementError",
    "BlockedError",
    "ChallengeError",
    "ClientClosedError",
    "DocumentNotFoundError",
    "DownloadError",
    "MarkdownConversionError",
    "RateLimitError",
    "ResponseError",
    "RetryableError",
    "ServerError",
    "TransportError",
    "UnboundAnnouncementError",
    "UnsupportedDocumentError",
]
