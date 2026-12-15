"""CNInfo 端点、请求头与市场映射常量。"""

from __future__ import annotations

from typing import Literal

ANNOUNCEMENT_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
TOP_SEARCH_URL = "https://www.cninfo.com.cn/new/information/topSearch/query"
PDF_BASE_URL = "https://static.cninfo.com.cn/"

type Market = Literal["sh", "sz", "bj", "hk"]

PAGE_SIZE = 30
TAB_NAME = "fulltext"
TOP_SEARCH_MAX_RESULTS = 10

# 公告查询接口的市场映射：A 股统一走 szse 列，再由 plate 区分板块；港股单独走 hke。
MARKET_COLUMN_MAP: dict[Market, tuple[str, str]] = {
    "sh": ("szse", "sh"),
    "sz": ("szse", "sz"),
    "bj": ("szse", "bj"),
    "hk": ("hke", ""),
}
# topSearch 是另一套上游约定：A 股统一用 szsh，港股用 hke，不能与公告查询混用。
TOP_SEARCH_PLATE_MAP: dict[Market, str] = {
    "sh": "szsh",
    "sz": "szsh",
    "bj": "szsh",
    "hk": "hke",
}

# 普通（非指纹）模式下的默认 UA；指纹模式由 curl 档位提供身份头。
BUILTIN_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "Origin": "https://www.cninfo.com.cn",
    "Referer": "https://www.cninfo.com.cn/",
    "X-Requested-With": "XMLHttpRequest",
}
DEFAULT_IMPERSONATE = "firefox"

__all__ = [
    "ANNOUNCEMENT_URL",
    "BUILTIN_USER_AGENT",
    "DEFAULT_HEADERS",
    "DEFAULT_IMPERSONATE",
    "MARKET_COLUMN_MAP",
    "PAGE_SIZE",
    "PDF_BASE_URL",
    "TAB_NAME",
    "TOP_SEARCH_MAX_RESULTS",
    "TOP_SEARCH_PLATE_MAP",
    "TOP_SEARCH_URL",
    "Market",
]
