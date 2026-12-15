"""SSE 端点与请求头常量。"""

from __future__ import annotations

QUERY_URL = "https://query.sse.com.cn/security/stock/queryCompanyBulletinNew.do"
PDF_BASE_URL = "https://static.sse.com.cn/"

BUILTIN_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.sse.com.cn/",
    "User-Agent": BUILTIN_USER_AGENT,
}
# PDF 走 static.sse.com.cn，Accept 单独偏向二进制，避免服务端按普通页面返回；
# User-Agent 不在这里写死，由下载编排从会话连接补齐，保证与查询身份一致。
PDF_HEADERS = {
    "Accept": "application/pdf,application/octet-stream,*/*",
    "Referer": "https://www.sse.com.cn/",
}
MAX_KEYWORD_ONLY_DAYS = 90
PAGE_SIZE = 100

__all__ = [
    "BUILTIN_USER_AGENT",
    "DEFAULT_HEADERS",
    "MAX_KEYWORD_ONLY_DAYS",
    "PAGE_SIZE",
    "PDF_BASE_URL",
    "PDF_HEADERS",
    "QUERY_URL",
]
