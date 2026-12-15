"""SZSE wire models：公告记录与查询响应。"""

from __future__ import annotations

from typing import cast

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SzseAnnouncementRecord(BaseModel):
    """公告查询响应 data 数组中的单条公告记录。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str | None = Field(
        default=None, description="公告记录的 UUID；annId 缺失时的身份回退来源。"
    )
    ann_id: int | str | None = Field(
        default=None,
        alias="annId",
        description="源内公告数字标识；优先作为公告身份。",
    )
    title: str | None = Field(
        default=None, description="公告标题；来源未提供时为 None。"
    )
    publish_time: str | None = Field(
        default=None,
        alias="publishTime",
        description="发布时间文本，通常为 YYYY-MM-DD HH:MM:SS；也可能只有日期。",
    )
    attach_path: str | None = Field(
        default=None,
        alias="attachPath",
        description="公告文件相对路径；缺失时该记录不产生文档。",
    )
    attach_format: str | None = Field(
        default=None,
        alias="attachFormat",
        description="公告文件格式名（如 PDF）；未知格式不推测 MIME 类型。",
    )
    sec_code: list[str] = Field(
        default_factory=list[str],
        alias="secCode",
        description="公告关联的证券代码列表；null 或单字符串会归一化为列表。",
    )
    sec_name: list[str] = Field(
        default_factory=list[str],
        alias="secName",
        description="公告关联的证券简称列表；null 或单字符串会归一化为列表。",
    )

    @field_validator("sec_code", "sec_name", mode="before")
    @classmethod
    def _normalize_string_list(cls, value: object) -> object:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, list):
            return [
                str(item) for item in cast("list[object]", value) if item is not None
            ]
        return [str(value)]


class SzseQueryResponse(BaseModel):
    """深交所公告查询接口的响应；未使用字段保留在 raw 中。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    announce_count: int = Field(
        default=0,
        alias="announceCount",
        description="上游声明的命中公告数，用于判断是否还有后续页。",
    )
    data: list[SzseAnnouncementRecord] = Field(
        default_factory=list[SzseAnnouncementRecord],
        description="当前页的公告记录列表；上游返回 null 时归一化为空列表。",
    )

    @field_validator("data", mode="before")
    @classmethod
    def _normalize_data(cls, value: object) -> object:
        if value is None:
            return []
        return value


__all__ = ["SzseAnnouncementRecord", "SzseQueryResponse"]
