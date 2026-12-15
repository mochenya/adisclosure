"""CNInfo wire models：topSearch 匹配项与公告查询响应。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CninfoTopSearchItem(BaseModel):
    """topSearch 返回的单条证券匹配项。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    code: str = Field(
        description="巨潮 topSearch 返回的证券代码，用于与查询代码精确匹配。"
    )
    org_id: str = Field(
        alias="orgId",
        description="巨潮内部机构标识；查询公告时用于拼接 stock 参数。",
    )


class CninfoAnnouncementRecord(BaseModel):
    """公告查询响应 announcements 数组中的单条公告记录。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    sec_code: str | None = Field(
        default=None,
        alias="secCode",
        description="公告关联的证券代码；来源未提供时为 None。",
    )
    sec_name: str | None = Field(
        default=None,
        alias="secName",
        description="公告关联的证券简称；来源未提供时为 None。",
    )
    announcement_id: str | None = Field(
        default=None,
        alias="announcementId",
        description="源内公告标识；缺失或为空时映射阶段报 ResponseError。",
    )
    announcement_title: str | None = Field(
        default=None,
        alias="announcementTitle",
        description="原始公告标题，可能包含 <em> 展示高亮标签。",
    )
    announcement_time: int | None = Field(
        default=None,
        alias="announcementTime",
        description="公告发布时间的毫秒时间戳；缺失时为 None。",
    )
    adjunct_url: str | None = Field(
        default=None,
        alias="adjunctUrl",
        description="公告正文附件的相对路径；缺失时该记录不产生文档。",
    )
    adjunct_type: str | None = Field(
        default=None,
        alias="adjunctType",
        description="附件格式名（如 PDF）；未知格式不推测 MIME 类型。",
    )
    page_column: str | None = Field(
        default=None,
        alias="pageColumn",
        description="页面栏目代码；仅保留在原始记录中用于诊断。",
    )


class CninfoQueryResponse(BaseModel):
    """公告查询接口的响应对象；未使用的字段保留在 raw 中。"""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    announcements: list[CninfoAnnouncementRecord] = Field(
        default_factory=list[CninfoAnnouncementRecord],
        description="当前页的公告记录列表；上游返回 null 时归一化为空列表。",
    )
    total_announcement: int = Field(
        default=0,
        alias="totalAnnouncement",
        description="上游声明的命中公告总数；仅作诊断，不作为分页终止条件。",
    )
    has_more: bool = Field(
        default=False,
        alias="hasMore",
        description="上游声明的“还有下一页”信号，是 CNInfo 的主要分页依据。",
    )
    total_pages: int = Field(
        default=0,
        alias="totalpages",
        description="上游声明的总页数；可能偏小，仅作诊断。",
    )

    @field_validator("announcements", mode="before")
    @classmethod
    def _normalize_announcements(cls, value: object) -> object:
        if value is None:
            return []
        return value


__all__ = ["CninfoAnnouncementRecord", "CninfoQueryResponse", "CninfoTopSearchItem"]
