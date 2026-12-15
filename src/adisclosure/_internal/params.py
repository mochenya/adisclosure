"""搜索参数校验：关键词、股票代码、日期与 limit。"""

from __future__ import annotations

import re
from datetime import date, datetime

DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


def normalize_search_terms(
    keyword: object, stock_code: object
) -> tuple[str | None, str | None]:
    """去除首尾空白；两项均可为空，返回规范化后的两项。"""
    if keyword is not None and not isinstance(keyword, str):
        raise TypeError("keyword 必须是字符串或 None")
    if stock_code is not None and not isinstance(stock_code, str):
        raise TypeError("stock_code 必须是字符串或 None")
    normalized_keyword = keyword.strip() or None if keyword is not None else None
    normalized_stock = stock_code.strip() or None if stock_code is not None else None
    if normalized_stock is not None and "," in normalized_stock:
        raise ValueError("stock_code 只接受单一证券代码，不接受旧 code,orgId 拼接格式")
    return normalized_keyword, normalized_stock


def parse_iso_date(value: object) -> date:
    """解析 ISO 日期（YYYY-MM-DD）；拒绝 datetime 与非 ISO 文本。"""
    if isinstance(value, datetime):
        raise TypeError("日期不接受 datetime，请传入 date 或 YYYY-MM-DD 字符串")
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise TypeError("日期必须是 date 或 YYYY-MM-DD 字符串")
    if DATE_PATTERN.fullmatch(value) is None:
        raise ValueError(f"日期必须是 YYYY-MM-DD 格式：{value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"非法日期：{value!r}") from exc


def validate_date_range(start_date: object, end_date: object) -> tuple[date, date]:
    """解析并校验日期范围；起始晚于结束时抛 ValueError。"""
    start = parse_iso_date(start_date)
    end = parse_iso_date(end_date)
    if start > end:
        raise ValueError("start_date 不能晚于 end_date")
    return start, end


def validate_limit(limit: object) -> int | None:
    """校验 limit：正整数或 None（表示不加限制）。"""
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit 必须是正整数或 None")
    if limit <= 0:
        raise ValueError("limit 必须为正整数")
    return limit


__all__ = [
    "normalize_search_terms",
    "parse_iso_date",
    "validate_date_range",
    "validate_limit",
]
