"""公共领域模型：公告、证券、文档与查询结果。"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PrivateAttr,
    computed_field,
    field_validator,
    model_validator,
)

from adisclosure._contracts import DownloadContext
from adisclosure._options import UNSET, TimeoutArg, Unset
from adisclosure.errors import (
    AmbiguousSecurityError,
    UnboundAnnouncementError,
)


class AnnouncementSource(StrEnum):
    """公告数据源。"""

    CNINFO = "cninfo"
    SSE = "sse"
    SZSE = "szse"


class Exchange(StrEnum):
    """证券所属交易所。"""

    SSE = "sse"
    SZSE = "szse"
    BSE = "bse"
    HKEX = "hkex"


class DocumentRole(StrEnum):
    """公告文档角色。"""

    MAIN = "main"
    ATTACHMENT = "attachment"
    UNKNOWN = "unknown"


class PDFType(StrEnum):
    """解析器检测到的 PDF 类型。"""

    TEXT_BASED = "text_based"
    SCANNED = "scanned"
    IMAGE_BASED = "image_based"
    MIXED = "mixed"


class MarkdownResult(BaseModel):
    """全文长度按提取出的 Markdown 计算，包含标记与换行。"""

    model_config = ConfigDict(frozen=True)

    markdown: str | None = Field(repr=False)
    pdf_type: PDFType
    page_count: int
    needs_ocr: bool
    total_chars: int
    saved_path: Path | None

    @computed_field
    @property
    def truncated(self) -> bool:
        """是否因 max_chars 截断，独立于 OCR 检测结果。"""
        return self.markdown is not None and len(self.markdown) < self.total_chars


class SecurityRef(BaseModel):
    """公告涉及的证券标识及其已知信息；不等同于公司身份。"""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(description="证券代码，保留前导零；需结合交易所理解其身份。")
    name: str | None = Field(
        default=None,
        description="来源提供的证券简称；缺失时为 None，不自动查询补齐。",
    )
    exchange: Exchange | None = Field(
        default=None,
        description="证券所属交易所；无法可靠确定时为 None，不凭代码前缀猜测。",
    )

    @field_validator("code")
    @classmethod
    def _validate_code(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("证券代码不能为空")
        return value


class AnnouncementDocument(BaseModel):
    """一则公告关联的具体文件，可以是正文或附件。"""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(description="源记录解析得到的完整 HTTP(S) 文档地址。")
    title: str | None = Field(
        default=None, description="文档标题；来源未提供时为 None。"
    )
    role: DocumentRole = Field(description="文档角色：正文、附件或尚无法可靠判定。")
    media_type: str | None = Field(
        default=None,
        description="归一化媒体类型，例如 application/pdf；未知时为 None。",
    )

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("文档地址必须是完整的 HTTP(S) URL")
        return value


class Announcement(BaseModel):
    """一次披露的信息记录，可涉及一个或多个证券并关联多份文档。"""

    model_config = ConfigDict(extra="forbid")

    _download_context: DownloadContext | None = PrivateAttr(default=None)

    source: AnnouncementSource = Field(
        description="公告数据源，与源内公告标识共同确定公告身份。"
    )
    announcement_id: str = Field(
        min_length=1,
        description="非空的源内公告标识；不保证跨源唯一。",
    )
    title: str | None = Field(
        default=None,
        description="去除展示用高亮标记的公告标题；缺失时为 None。",
    )
    published_date: date | None = Field(
        default=None, description="来源当地的公告发布日期；未知时为 None。"
    )
    published_at: datetime | None = Field(
        default=None,
        description="带时区的精确发布时间；来源只提供日期时为 None。",
    )
    securities: list[SecurityRef] = Field(
        default_factory=list[SecurityRef],
        description="公告涉及的证券；无可靠信息时为空列表，按首次出现顺序去重。",
    )
    documents: list[AnnouncementDocument] = Field(
        default_factory=list[AnnouncementDocument],
        description="来源返回的正文与关联文档；不保证覆盖站点全部文档。",
    )
    raw: dict[str, JsonValue] | list[dict[str, JsonValue]] = Field(
        description="未经有损模型投影的源记录；SSE 可为完整公告文件组。"
    )

    @field_validator("announcement_id")
    @classmethod
    def _validate_announcement_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("announcement_id 不能为空白字符串")
        return value

    @field_validator("published_at")
    @classmethod
    def _validate_published_at(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("published_at 必须带时区")
        return value

    @field_validator("securities")
    @classmethod
    def _deduplicate_securities(cls, value: list[SecurityRef]) -> list[SecurityRef]:
        index: dict[tuple[str, Exchange | None], int] = {}
        merged: list[SecurityRef] = []
        for security in value:
            key = (security.code, security.exchange)
            position = index.get(key)
            if position is None:
                index[key] = len(merged)
                merged.append(security)
                continue
            current = merged[position]
            if current.name is None and security.name is not None:
                merged[position] = current.model_copy(update={"name": security.name})
        return merged

    @field_validator("documents")
    @classmethod
    def _deduplicate_documents(
        cls, value: list[AnnouncementDocument]
    ) -> list[AnnouncementDocument]:
        seen: set[str] = set()
        deduplicated: list[AnnouncementDocument] = []
        for document in value:
            if document.url in seen:
                continue
            seen.add(document.url)
            deduplicated.append(document)
        return deduplicated

    @model_validator(mode="after")
    def _validate_date_consistency(self) -> Announcement:
        if self.published_date is not None and self.published_at is not None:
            derived_date = self.published_at.date()
            if derived_date != self.published_date:
                raise ValueError("published_date 与 published_at 派生的当地日期冲突")
        return self

    def _single_security(self) -> SecurityRef | None:
        if len(self.securities) > 1:
            raise AmbiguousSecurityError(
                "公告涉及多个证券，单值属性无法给出唯一结果",
                source=self.source,
            )
        return self.securities[0] if self.securities else None

    @property
    def stock_code(self) -> str | None:
        """唯一证券的代码；零证券为 None，多证券抛 AmbiguousSecurityError。"""
        security = self._single_security()
        return security.code if security is not None else None

    @property
    def stock_name(self) -> str | None:
        """唯一证券的简称；零证券为 None，多证券抛 AmbiguousSecurityError。"""
        security = self._single_security()
        return security.name if security is not None else None

    @property
    def exchange(self) -> Exchange | None:
        """唯一证券的交易所；零证券为 None，多证券抛 AmbiguousSecurityError。"""
        security = self._single_security()
        return security.exchange if security is not None else None

    def download_pdf(
        self,
        *,
        directory: str | Path,
        document: AnnouncementDocument | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> Path:
        """下载公告 PDF 并返回目标路径。

        Args:
            directory: 必填的目标目录；必须已存在且为目录，不提供默认目录。
            document: 指定公告所属文档；未传时选择唯一明确的正文文档。
            timeout: 本次下载的超时覆盖；未传继承实例配置，None 禁用超时。
            retries: 本次下载的重试覆盖；未传继承实例配置，0 禁用额外重试。

        Raises:
            UnboundAnnouncementError: 对象不存在运行时会话绑定（例如反序列化对象）。
            ClientClosedError: 原 client 已关闭；命中本地缓存也不绕过该检查。
            ValueError: 显式文档不属于该公告。
            DocumentNotFoundError: 没有可选择的正文文档。
            AmbiguousDocumentError: 正文候选不唯一。
            UnsupportedDocumentError: 已知明确不是 PDF 的文档。
            ResponseError: 下载内容不符合 PDF 基本特征。
            ChallengeError: 源挑战重取后仍未返回 PDF。
            DownloadError: 目标目录不可用或本地写入失败。
        """
        return self._require_context().download_pdf(
            self,
            directory=directory,
            document=document,
            timeout=timeout,
            retries=retries,
        )

    def to_markdown(
        self,
        *,
        document: AnnouncementDocument | None = None,
        max_chars: int | None = None,
        output_dir: str | Path | None = None,
        timeout: TimeoutArg | Unset = UNSET,
        retries: int | None = None,
    ) -> MarkdownResult:
        """在内存中下载并转换 PDF，文档选择和下载参数同 download_pdf。

        max_chars 仅限制返回正文的 Unicode 码点数，必须为正整数或 None。
        output_dir 须已存在，指定后保存完整 UTF-8 Markdown，不覆盖已有文件。
        无可提取文字时正文与路径均为 None。仅检测 OCR 需求，不执行 OCR。
        """
        from adisclosure._internal.markdown import convert_announcement

        return convert_announcement(
            self,
            self._require_context(),
            document=document,
            max_chars=max_chars,
            output_dir=output_dir,
            timeout=timeout,
            retries=retries,
        )

    def _require_context(self) -> DownloadContext:
        context = self._download_context
        if context is None:
            raise UnboundAnnouncementError(
                "公告未绑定运行时会话，无法下载；请通过 client.search 获取公告",
                source=self.source,
            )
        return context


class AnnouncementQueryResult(BaseModel):
    """一次公告查询的结果。"""

    model_config = ConfigDict(extra="forbid")

    source: AnnouncementSource = Field(description="本次查询的数据源。")
    items: list[Announcement] = Field(
        default_factory=list[Announcement],
        description="按公告身份去重后的公告列表，不按文档展开。",
    )
    total: int | None = Field(
        default=None,
        description="完整查询范围内可靠的公告总数；无法确定时为 None。",
    )
    has_more: bool = Field(
        default=False,
        description="存在未取回数据或尚未证实查询范围穷尽时为 True。",
    )
    raw_pages: list[dict[str, JsonValue]] = Field(
        default_factory=list[dict[str, JsonValue]],
        description="实际请求过的原始分页 JSON 响应，仅用于诊断。",
    )

    @property
    def returned(self) -> int:
        """已返回的公告数量，固定等于 len(items)。"""
        return len(self.items)


__all__ = [
    "Announcement",
    "AnnouncementDocument",
    "AnnouncementQueryResult",
    "AnnouncementSource",
    "DocumentRole",
    "Exchange",
    "MarkdownResult",
    "PDFType",
    "SecurityRef",
]
