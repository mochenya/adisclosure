"""SSE 组映射：公告边界、身份回退、标题与文档角色。"""

from __future__ import annotations

import hashlib
from datetime import date

import httpx2
import pytest
from pydantic import JsonValue

from adisclosure import (
    AmbiguousSecurityError,
    AnnouncementSource,
    DocumentRole,
    Exchange,
    ResponseError,
    SseClient,
)
from adisclosure.sse.mapping import map_group, split_group
from adisclosure.sse.models import SseBulletinFile, SseQueryResponse
from tests.conftest import MockTransportRecorder, json_response


def _file(**overrides: JsonValue) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {
        "ORG_BULLETIN_ID": "BULLETIN-1",
        "ORG_FILE_TYPE": 0,
        "SECURITY_CODE": "600000",
        "SECURITY_NAME": "浦发银行",
        "SSEDATE": "2026-01-02",
        "TITLE": "浦发银行：2025年年度报告",
        "URL": "/disclosure/listedinfo/announcement/c/600000_20260102_ABCD.pdf",
    }
    payload.update(overrides)
    return payload


def _files(*payloads: dict[str, JsonValue]) -> list[SseBulletinFile]:
    return [SseBulletinFile.model_validate(payload) for payload in payloads]


def _absolute(path: str) -> str:
    return f"https://static.sse.com.cn/{path.lstrip('/')}"


def _client(recorder: MockTransportRecorder) -> SseClient:
    return SseClient(transport=httpx2.MockTransport(recorder), inter_page_delay=0.0)


def test_null_result_and_page_help_normalize() -> None:
    wire = SseQueryResponse.model_validate({"pageHelp": None, "result": None})
    assert wire.result == []
    assert wire.page_help.page_count is None


def test_single_object_group_is_wrapped() -> None:
    wire = SseQueryResponse.model_validate(
        {"pageHelp": {"pageNo": 1, "pageCount": 1}, "result": [_file()]}
    )
    assert len(wire.result) == 1
    assert wire.result[0][0].org_bulletin_id == "BULLETIN-1"


def test_group_maps_to_single_announcement_with_documents() -> None:
    main = _file()
    attachment = _file(
        ORG_FILE_TYPE=1,
        TITLE="浦发银行：2025年年度报告（附件）",
        URL="/disclosure/listedinfo/announcement/c/600000_20260102_ATT.pdf",
    )
    announcement = map_group(_files(main, attachment), [main, attachment])

    assert announcement.source == AnnouncementSource.SSE
    assert announcement.announcement_id == "group:BULLETIN-1"
    assert announcement.title == "浦发银行：2025年年度报告"
    assert announcement.published_date == date(2026, 1, 2)
    assert announcement.published_at is None
    assert [document.role for document in announcement.documents] == [
        DocumentRole.MAIN,
        DocumentRole.ATTACHMENT,
    ]
    assert announcement.documents[0].url == _absolute(
        "/disclosure/listedinfo/announcement/c/600000_20260102_ABCD.pdf"
    )
    assert announcement.documents[0].media_type == "application/pdf"
    assert announcement.raw == [main, attachment]
    security = announcement.securities[0]
    assert (security.code, security.name, security.exchange) == (
        "600000",
        "浦发银行",
        Exchange.SSE,
    )


def test_identity_falls_back_to_url_hash_without_group_id() -> None:
    main = _file(ORG_BULLETIN_ID=None)
    announcement = map_group(_files(main), [main])
    expected = hashlib.sha256(
        _absolute(
            "/disclosure/listedinfo/announcement/c/600000_20260102_ABCD.pdf"
        ).encode("utf-8")
    ).hexdigest()
    assert announcement.announcement_id == f"url:{expected}"


def test_missing_url_without_group_id_raises() -> None:
    main = _file(ORG_BULLETIN_ID=None, URL=None)
    with pytest.raises(ResponseError, match="回退身份"):
        map_group(_files(main), [main])


def test_group_without_main_keeps_group_identity() -> None:
    attachment = _file(ORG_FILE_TYPE=1, TITLE="附件标题")
    announcement = map_group(_files(attachment), [attachment])
    assert announcement.announcement_id == "group:BULLETIN-1"
    assert announcement.documents[0].role is DocumentRole.ATTACHMENT
    assert announcement.title == "附件标题"


def test_conflicting_group_ids_split_into_announcements() -> None:
    first = _file()
    second = _file(
        ORG_BULLETIN_ID="BULLETIN-2",
        URL="/disclosure/listedinfo/announcement/c/600000_20260102_XYZ.pdf",
    )
    units = split_group(_files(first, second), [first, second])
    assert [len(files) for files, _ in units] == [1, 1]
    announcements = [map_group(files, raw) for files, raw in units]
    assert [item.announcement_id for item in announcements] == [
        "group:BULLETIN-1",
        "group:BULLETIN-2",
    ]


def test_conflicting_ids_with_missing_id_raises() -> None:
    first = _file()
    second = _file(ORG_BULLETIN_ID="BULLETIN-2", URL="/b.pdf")
    third = _file(ORG_BULLETIN_ID=None, URL="/c.pdf")
    with pytest.raises(ResponseError, match="无法确定公告边界"):
        split_group(_files(first, second, third), [first, second, third])


@pytest.mark.parametrize(
    ("titles", "expected"),
    [
        (["正文标题", "附件标题"], "正文标题"),
        (["正文标题", "正文备选"], "正文标题"),
        (["", "附件标题"], None),
    ],
)
def test_title_prefers_main(titles: list[str], expected: str | None) -> None:
    raw_files: list[JsonValue] = []
    parsed: list[SseBulletinFile] = []
    for index, title in enumerate(titles):
        payload = _file(
            TITLE=title, ORG_FILE_TYPE=0 if index == 0 else 1, URL=f"/{index}.pdf"
        )
        raw_files.append(payload)
        parsed.append(SseBulletinFile.model_validate(payload))
    announcement = map_group(parsed, raw_files)
    assert announcement.title == expected


def test_title_fallback_only_when_unambiguous() -> None:
    consistent = _files(
        _file(ORG_FILE_TYPE=1, TITLE="一致标题", URL="/a.pdf"),
        _file(ORG_FILE_TYPE=1, TITLE="一致标题", URL="/b.pdf"),
    )
    announcement = map_group(consistent, [])
    assert announcement.title == "一致标题"

    conflicting = _files(
        _file(ORG_FILE_TYPE=1, TITLE="标题 A", URL="/a.pdf"),
        _file(ORG_FILE_TYPE=1, TITLE="标题 B", URL="/b.pdf"),
    )
    announcement = map_group(conflicting, [])
    assert announcement.title is None


def test_invalid_date_raises() -> None:
    main = _file(SSEDATE="2026-13-99")
    with pytest.raises(ResponseError, match="日期"):
        map_group(_files(main), [main])


def test_empty_group_raises() -> None:
    with pytest.raises(ResponseError, match="空分组"):
        map_group([], [])


def test_duplicate_documents_merge_roles() -> None:
    unknown = _file(ORG_FILE_TYPE=9)
    main = _file()
    announcement = map_group(_files(unknown, main), [unknown, main])
    assert len(announcement.documents) == 1
    assert announcement.documents[0].role is DocumentRole.MAIN


def test_conflicting_known_roles_raise() -> None:
    main = _file()
    attachment = _file(ORG_FILE_TYPE=1)
    with pytest.raises(ResponseError, match="角色冲突"):
        map_group(_files(main, attachment), [main, attachment])


def test_securities_keep_order_and_merge_names() -> None:
    first = _file(SECURITY_CODE="600001", SECURITY_NAME="甲")
    second = _file(SECURITY_CODE="600000", SECURITY_NAME="乙", URL="/b.pdf")
    third = _file(SECURITY_CODE="600000", SECURITY_NAME=None, URL="/c.pdf")
    announcement = map_group(_files(first, second, third), [])
    assert [security.code for security in announcement.securities] == [
        "600001",
        "600000",
    ]
    assert announcement.securities[1].name == "乙"
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.stock_code


def test_non_pdf_url_has_no_media_type() -> None:
    main = _file(URL="/disclosure/listedinfo/announcement/c/600000_20260102.doc")
    announcement = map_group(_files(main), [main])
    assert announcement.documents[0].media_type is None


def test_search_wraps_non_list_result_as_response_error() -> None:
    recorder = MockTransportRecorder(
        [json_response({"pageHelp": {"pageNo": 1, "pageCount": 1}, "result": "bad"})]
    )
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="校验错误"):
            client.search(
                keyword="报告", start_date="2026-01-01", end_date="2026-01-05"
            )
    finally:
        client.close()


def test_search_rejects_empty_group() -> None:
    payload: dict[str, JsonValue] = {
        "pageHelp": {"pageNo": 1, "pageCount": 1},
        "result": [[]],
    }
    recorder = MockTransportRecorder([json_response(payload)])
    client = _client(recorder)
    try:
        with pytest.raises(ResponseError, match="空分组"):
            client.search(
                keyword="报告", start_date="2026-01-01", end_date="2026-01-05"
            )
    finally:
        client.close()
