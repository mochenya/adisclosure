"""SZSE 记录映射：身份回退、时间精度、多证券与文档角色。"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

import pytest
from pydantic import JsonValue, ValidationError

from adisclosure import (
    AmbiguousSecurityError,
    AnnouncementSource,
    DocumentRole,
    Exchange,
    ResponseError,
)
from adisclosure.szse.mapping import map_record
from adisclosure.szse.models import SzseAnnouncementRecord, SzseQueryResponse


def _record(**overrides: object) -> SzseAnnouncementRecord:
    payload: dict[str, object] = {
        "id": "ab2cb73f-cb7c-4a2b-aca1-861161862193",
        "annId": 1225269298,
        "title": "豆神教育：关于公司董事增持公司股份的公告",
        "publishTime": "2026-04-30 18:49:39",
        "attachPath": "/disc/disk03/finalpage/2026-04-30/test.PDF",
        "attachFormat": "PDF",
        "secCode": ["300010"],
        "secName": ["豆神教育"],
    }
    payload.update(overrides)
    return SzseAnnouncementRecord.model_validate(payload)


def _absolute(path: str) -> str:
    return f"https://disc.static.szse.cn/download/{path.lstrip('/')}"


def test_null_data_normalizes_to_empty_list() -> None:
    wire = SzseQueryResponse.model_validate({"announceCount": 0, "data": None})
    assert wire.data == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, []),
        ("300010", ["300010"]),
        (["300010", "300011"], ["300010", "300011"]),
        (["300010", None, "300011"], ["300010", "300011"]),
    ],
)
def test_security_lists_normalize(value: object, expected: list[str]) -> None:
    record = _record(secCode=value, secName=None)
    assert record.sec_code == expected
    assert record.sec_name == []


def test_record_maps_core_fields_and_raw() -> None:
    raw: dict[str, JsonValue] = {"annId": 1225269298, "attachSize": 88, "unknown": None}
    announcement = map_record(_record(), raw)

    assert announcement.source == AnnouncementSource.SZSE
    assert announcement.announcement_id == "1225269298"
    assert announcement.title == "豆神教育：关于公司董事增持公司股份的公告"
    assert announcement.published_date == date(2026, 4, 30)
    assert announcement.published_at is not None
    assert announcement.published_at.utcoffset() == timedelta(hours=8)
    document = announcement.documents[0]
    assert document.url == _absolute("/disc/disk03/finalpage/2026-04-30/test.PDF")
    assert document.role is DocumentRole.MAIN
    assert document.media_type == "application/pdf"
    assert announcement.raw == raw
    security = announcement.securities[0]
    assert (security.code, security.name, security.exchange) == (
        "300010",
        "豆神教育",
        Exchange.SZSE,
    )


def test_identity_falls_back_from_ann_id_to_id_to_url() -> None:
    assert map_record(_record(annId=None), {}).announcement_id == (
        "ab2cb73f-cb7c-4a2b-aca1-861161862193"
    )
    fallback = map_record(_record(annId=None, id=None), {})
    expected = hashlib.sha256(
        _absolute("/disc/disk03/finalpage/2026-04-30/test.PDF").encode("utf-8")
    ).hexdigest()
    assert fallback.announcement_id == f"url:{expected}"


def test_identity_missing_raises() -> None:
    with pytest.raises(ResponseError, match="无法确定身份"):
        map_record(_record(annId=None, id=None, attachPath=None), {})


def test_date_only_publish_time_has_no_exact_moment() -> None:
    announcement = map_record(_record(publishTime="2026-04-30"), {})
    assert announcement.published_date == date(2026, 4, 30)
    assert announcement.published_at is None


def test_invalid_publish_time_raises() -> None:
    with pytest.raises(ResponseError, match="发布时间"):
        map_record(_record(publishTime="2026/04/30 18:49"), {})


def test_missing_publish_time_is_tolerated() -> None:
    announcement = map_record(_record(publishTime=None), {})
    assert announcement.published_date is None
    assert announcement.published_at is None


def test_multi_securities_keep_order_and_single_value_raises() -> None:
    announcement = map_record(
        _record(
            secCode=["300010", "300011"],
            secName=["豆神教育"],
        ),
        {},
    )
    assert [security.code for security in announcement.securities] == [
        "300010",
        "300011",
    ]
    assert announcement.securities[0].name == "豆神教育"
    assert announcement.securities[1].name is None
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.stock_code


def test_single_security_without_name() -> None:
    announcement = map_record(_record(secName=[""]), {})
    assert announcement.stock_code == "300010"
    assert announcement.stock_name is None


def test_non_pdf_attachment_role_is_unknown() -> None:
    announcement = map_record(
        _record(attachFormat="DOC", attachPath="/doc/test.doc"), {}
    )
    document = announcement.documents[0]
    assert document.role is DocumentRole.UNKNOWN
    assert document.media_type is None


def test_missing_attach_path_produces_no_document() -> None:
    announcement = map_record(_record(attachPath=None), {})
    assert announcement.documents == []


def test_wire_normalizes_unknown_security_shapes_and_rejects_bad_counts() -> None:
    record = SzseAnnouncementRecord.model_validate({"annId": 1225269298})
    assert record.ann_id == 1225269298
    # 非列表、非字符串的证券字段按单值字符串归一（与旧实现一致，避免打断查询链路）。
    record = SzseAnnouncementRecord.model_validate({"secCode": {"bad": "shape"}})
    assert record.sec_code == ["{'bad': 'shape'}"]
    with pytest.raises(ValidationError):
        SzseQueryResponse.model_validate({"announceCount": "abc", "data": []})
