"""CNInfo 记录映射：身份、时间、文档角色与 raw 保留。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import JsonValue, ValidationError

from adisclosure import AnnouncementSource, DocumentRole, Exchange, ResponseError
from adisclosure.cninfo.endpoints import Market
from adisclosure.cninfo.mapping import MARKET_EXCHANGE, map_record
from adisclosure.cninfo.models import CninfoAnnouncementRecord, CninfoQueryResponse

CHINA_TZ = timezone(timedelta(hours=8))


def _record(**overrides: JsonValue) -> CninfoAnnouncementRecord:
    payload: dict[str, object] = {
        "secCode": "000001",
        "secName": "平安银行",
        "announcementId": "1225275820",
        "announcementTitle": "平安银行：<em>2025年年度报告</em>",
        "announcementTime": int(
            datetime(2026, 2, 2, 9, 30, tzinfo=CHINA_TZ).timestamp() * 1000
        ),
        "adjunctUrl": "finalpage/2026-02-02/1225275820.PDF",
        "adjunctType": "PDF",
    }
    payload.update(overrides)
    return CninfoAnnouncementRecord.model_validate(payload)


def test_null_announcements_normalize_to_empty_list() -> None:
    wire = CninfoQueryResponse.model_validate(
        {"announcements": None, "totalAnnouncement": 0, "hasMore": False}
    )
    assert wire.announcements == []
    assert wire.has_more is False


def test_record_maps_core_fields_and_preserves_raw() -> None:
    raw: dict[str, JsonValue] = {
        "secCode": "000001",
        "secName": "平安银行",
        "announcementId": "1225275820",
        "announcementTitle": "平安银行：<em>2025年年度报告</em>",
        "announcementTime": 1770000000000,
        "adjunctUrl": "finalpage/2026-02-02/1225275820.PDF",
        "adjunctType": "PDF",
        "pageColumn": "SZZB",
        "unknownField": {"nested": None},
    }
    announcement = map_record(_record(announcementTime=1770000000000), raw, market="sz")

    assert announcement.source == AnnouncementSource.CNINFO
    assert announcement.announcement_id == "1225275820"
    assert announcement.title == "平安银行：2025年年度报告"
    assert announcement.published_date == date(2026, 2, 2)
    assert announcement.published_at is not None
    assert announcement.published_at.utcoffset() == timedelta(hours=8)
    assert announcement.securities[0].code == "000001"
    assert announcement.securities[0].name == "平安银行"
    assert announcement.securities[0].exchange == Exchange.SZSE
    assert announcement.documents[0].role is DocumentRole.MAIN
    # raw 保留原始高亮标题与未知字段，不受归一化影响。
    assert isinstance(announcement.raw, dict)
    assert announcement.raw["announcementTitle"] == "平安银行：<em>2025年年度报告</em>"
    assert announcement.raw["unknownField"] == {"nested": None}


@pytest.mark.parametrize(
    ("market", "exchange"),
    [
        ("sh", Exchange.SSE),
        ("sz", Exchange.SZSE),
        ("bj", Exchange.BSE),
        ("hk", Exchange.HKEX),
    ],
)
def test_market_determines_exchange(market: Market, exchange: Exchange) -> None:
    assert MARKET_EXCHANGE[market] == exchange
    announcement = map_record(_record(), {}, market=market)
    assert announcement.securities[0].exchange == exchange


def test_missing_announcement_id_raises() -> None:
    with pytest.raises(ResponseError, match="announcementId"):
        map_record(_record(announcementId=None), {}, market="sz")
    with pytest.raises(ResponseError, match="announcementId"):
        map_record(_record(announcementId="  "), {}, market="sz")


def test_invalid_timestamp_raises() -> None:
    with pytest.raises(ResponseError, match="时间戳"):
        map_record(_record(announcementTime=10**18), {}, market="sz")


def test_missing_time_and_url_are_tolerated() -> None:
    announcement = map_record(
        _record(announcementTime=None, adjunctUrl=None), {}, market="sz"
    )
    assert announcement.published_at is None
    assert announcement.published_date is None
    assert announcement.documents == []
    # 证券仍然映射。
    assert announcement.stock_code == "000001"


def test_role_is_unknown_without_pdf_evidence() -> None:
    for adjunct_type in ("DOC", None, ""):
        announcement = map_record(
            _record(adjunctType=adjunct_type, adjunctUrl="finalpage/1.doc"),
            {},
            market="sz",
        )
        document = announcement.documents[0]
        assert document.role is DocumentRole.UNKNOWN
        assert document.media_type is None


def test_invalid_adjunct_url_raises() -> None:
    with pytest.raises(ResponseError, match="附件地址"):
        map_record(_record(adjunctUrl="javascript:alert(1)"), {}, market="sz")


def test_security_name_without_code_stays_in_raw() -> None:
    announcement = map_record(
        _record(secCode=None), {"secName": "平安银行"}, market="sz"
    )
    assert announcement.securities == []
    assert isinstance(announcement.raw, dict)
    assert announcement.raw["secName"] == "平安银行"


def test_wire_rejects_structurally_invalid_record() -> None:
    with pytest.raises(ValidationError):
        CninfoAnnouncementRecord.model_validate({"announcementTime": "not-a-time"})
