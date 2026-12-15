"""SSE wire models：分页元数据、公告文件与查询响应。"""

from __future__ import annotations

from typing import cast

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SsePageHelp(BaseModel):
    """上交所查询接口的分页元数据。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    total: int = Field(default=0, description="上游声明的命中文件总数；仅作诊断。")
    page_count: int | None = Field(
        default=None,
        alias="pageCount",
        description="上游声明的总页数；是 SSE 翻页的主要依据。",
    )
    page_no: int = Field(
        default=1, alias="pageNo", description="当前页页码（从 1 开始）。"
    )
    page_size: int = Field(
        default=10, alias="pageSize", description="当前页大小；仅作诊断。"
    )


class SseBulletinFile(BaseModel):
    """result 分组中的单个正文或附件文件。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    org_bulletin_id: str | None = Field(
        default=None,
        alias="ORG_BULLETIN_ID",
        description="上游公告分组标识；同组正文与附件通常共享同一值。",
    )
    org_file_type: int | None = Field(
        default=None,
        alias="ORG_FILE_TYPE",
        description="文件类型：0 为正文、1 为附件、其余无法可靠判定。",
    )
    security_code: str | None = Field(
        default=None, alias="SECURITY_CODE", description="文件关联的证券代码。"
    )
    security_name: str | None = Field(
        default=None, alias="SECURITY_NAME", description="文件关联的证券简称。"
    )
    sse_date: str | None = Field(
        default=None, alias="SSEDATE", description="公告日期，通常为 YYYY-MM-DD。"
    )
    title: str | None = Field(
        default=None, alias="TITLE", description="公告文件标题；来源未提供时为 None。"
    )
    url: str | None = Field(
        default=None,
        alias="URL",
        description="公告文件的相对路径；缺失时该文件不产生文档。",
    )


class SseQueryResponse(BaseModel):
    """上交所公告查询接口的响应；未使用字段保留在 raw 中。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    page_help: SsePageHelp = Field(
        default_factory=SsePageHelp,
        alias="pageHelp",
        description="分页元数据；上游返回 null 时归一化为默认值。",
    )
    result: list[list[SseBulletinFile]] = Field(
        default_factory=list[list[SseBulletinFile]],
        description="公告分组列表；单对象分组会被归一化为含一个元素的组。",
    )

    @field_validator("page_help", mode="before")
    @classmethod
    def _normalize_page_help(cls, value: object) -> object:
        if value is None:
            return {}
        return value

    @field_validator("result", mode="before")
    @classmethod
    def _normalize_result(cls, value: object) -> object:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("SSE result 必须是列表")
        items = cast("list[object]", value)
        normalized: list[object] = []
        for item in items:
            if isinstance(item, list):
                normalized.append(list(cast("list[object]", item)))
            else:
                normalized.append([item])
        return normalized


__all__ = ["SseBulletinFile", "SsePageHelp", "SseQueryResponse"]
