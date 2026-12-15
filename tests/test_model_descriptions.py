"""每个自有 Pydantic 字段都必须有非空、具体的中文 description。"""

from __future__ import annotations

import inspect

from pydantic import BaseModel

from adisclosure import (
    Announcement,
    AnnouncementDocument,
    AnnouncementQueryResult,
    SecurityRef,
)
from adisclosure.cninfo import models as cninfo_models
from adisclosure.sse import models as sse_models
from adisclosure.szse import models as szse_models

PUBLIC_MODELS: list[type[BaseModel]] = [
    SecurityRef,
    AnnouncementDocument,
    Announcement,
    AnnouncementQueryResult,
]


def _declared_models(module: object) -> list[type[BaseModel]]:
    """收集模块内声明的 Pydantic 模型，排除从别处导入的模型。"""
    module_name = getattr(module, "__name__", "")
    return [
        member
        for _, member in inspect.getmembers(module, inspect.isclass)
        if issubclass(member, BaseModel) and member.__module__ == module_name
    ]


WIRE_MODELS: list[type[BaseModel]] = [
    *_declared_models(cninfo_models),
    *_declared_models(sse_models),
    *_declared_models(szse_models),
]


def test_every_field_has_meaningful_description() -> None:
    for model in [*PUBLIC_MODELS, *WIRE_MODELS]:
        for name, field in model.model_fields.items():
            description = field.description
            assert description, f"{model.__name__}.{name} 缺少 description"
            assert description.strip() != name, (
                f"{model.__name__}.{name} 的 description 只是重复字段名"
            )


def test_wire_models_are_covered() -> None:
    assert {model.__name__ for model in WIRE_MODELS} >= {
        "CninfoTopSearchItem",
        "CninfoAnnouncementRecord",
        "CninfoQueryResponse",
        "SsePageHelp",
        "SseBulletinFile",
        "SseQueryResponse",
        "SzseAnnouncementRecord",
        "SzseQueryResponse",
    }


def test_json_schema_contains_descriptions() -> None:
    schema = Announcement.model_json_schema()
    properties = schema["properties"]
    assert properties["announcement_id"]["description"]
    assert properties["published_at"]["description"]
