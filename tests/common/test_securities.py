"""单证券便利属性：零、单、多证券语义。"""

from __future__ import annotations

import pytest

from adisclosure import (
    AmbiguousSecurityError,
    Exchange,
    SecurityRef,
)
from tests.conftest import build_announcement


def test_zero_securities_returns_none() -> None:
    announcement = build_announcement()
    assert announcement.stock_code is None
    assert announcement.stock_name is None
    assert announcement.exchange is None


def test_single_security_returns_values() -> None:
    announcement = build_announcement(
        securities=[SecurityRef(code="000001", name="平安银行", exchange=Exchange.SZSE)]
    )
    assert announcement.stock_code == "000001"
    assert announcement.stock_name == "平安银行"
    assert announcement.exchange == Exchange.SZSE


def test_missing_name_returns_none_for_name_only() -> None:
    announcement = build_announcement(securities=[SecurityRef(code="600000")])
    assert announcement.stock_code == "600000"
    assert announcement.stock_name is None
    assert announcement.exchange is None


def test_multiple_securities_raise_ambiguous() -> None:
    announcement = build_announcement(
        securities=[
            SecurityRef(code="000001"),
            SecurityRef(code="000002"),
        ]
    )
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.stock_code
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.stock_name
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.exchange


def test_duplicate_securities_merge_preserving_order() -> None:
    announcement = build_announcement(
        securities=[
            SecurityRef(code="000001", exchange=Exchange.SZSE),
            SecurityRef(code="000002", exchange=Exchange.SZSE),
            SecurityRef(code="000001", exchange=Exchange.SZSE),
        ]
    )
    assert [security.code for security in announcement.securities] == [
        "000001",
        "000002",
    ]
    with pytest.raises(AmbiguousSecurityError):
        _ = announcement.stock_code


def test_same_code_different_exchange_is_not_deduplicated() -> None:
    announcement = build_announcement(
        securities=[
            SecurityRef(code="000001", exchange=Exchange.SZSE),
            SecurityRef(code="000001", exchange=Exchange.HKEX),
        ]
    )
    assert len(announcement.securities) == 2
