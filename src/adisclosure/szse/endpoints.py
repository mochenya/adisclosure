"""SZSE 端点与请求头常量。"""

from __future__ import annotations

QUERY_URL = "https://www.szse.cn/api/disc/announcement/annList"
REFERER_URL = "https://www.szse.cn/disclosure/listed/notice/index.html"
PDF_BASE_URL = "https://disc.static.szse.cn/download/"
CHANNEL_CODE = "listedNotice_disc"
PAGE_SIZE = 50

BUILTIN_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7,zh-TW;q=0.6",
    "Content-Type": "application/json; charset=UTF-8",
    "Origin": "https://www.szse.cn",
    "Referer": REFERER_URL,
    "User-Agent": BUILTIN_USER_AGENT,
    "X-Request-Type": "ajax",
    "X-Requested-With": "XMLHttpRequest",
}
# User-Agent 由下载编排从会话连接补齐，显式 user_agent 覆盖能同时作用于查询与下载。
PDF_HEADERS = {
    "Accept": "application/pdf,application/octet-stream,*/*",
    "Referer": REFERER_URL,
}

__all__ = [
    "BUILTIN_USER_AGENT",
    "CHANNEL_CODE",
    "DEFAULT_HEADERS",
    "PAGE_SIZE",
    "PDF_BASE_URL",
    "PDF_HEADERS",
    "QUERY_URL",
    "REFERER_URL",
]
