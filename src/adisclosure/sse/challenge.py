"""SSE 挑战算法：解析 arg1、计算 acw_sc__v2 并安装 cookie。

static.sse.com.cn 的 PDF 偶尔先返回一段 JavaScript 挑战页；本模块提供
纯 Python 的解题算法，由下载编排在非 PDF 响应时调用并受控重取一次，
不引入浏览器自动化或 JavaScript 执行依赖。
"""

from __future__ import annotations

import re

import httpx2

ACW_COOKIE_RE = re.compile(r"arg1='([^']+)'")
ACW_COOKIE_NAME = "acw_sc__v2"
# 响应可能来自 static.sse.com.cn；同时为父域安装，保持与网页端一致的覆盖面。
ACW_COOKIE_DOMAINS = (".sse.com.cn", "static.sse.com.cn")
ACW_POSITIONS = [
    0xF,
    0x23,
    0x1D,
    0x18,
    0x21,
    0x10,
    0x1,
    0x26,
    0xA,
    0x9,
    0x13,
    0x1F,
    0x28,
    0x1B,
    0x16,
    0x17,
    0x19,
    0xD,
    0x6,
    0xB,
    0x27,
    0x12,
    0x14,
    0x8,
    0xE,
    0x15,
    0x20,
    0x1A,
    0x2,
    0x1E,
    0x7,
    0x4,
    0x11,
    0x5,
    0x3,
    0x1C,
    0x22,
    0x25,
    0xC,
    0x24,
]
ACW_MASK = "3000176000856006061501533003690027800375"


def calculate_acw_sc_v2(arg1: str) -> str:
    """按网页端算法由挑战参数 arg1 计算 acw_sc__v2 cookie 值。

    Args:
        arg1: 挑战页脚本中提取的十六进制字符串参数。

    Returns:
        按位置表重排后与固定 mask 逐字节异或得到的十六进制 cookie 值。
    """
    output = [""] * len(ACW_POSITIONS)
    for index, char in enumerate(arg1):
        for output_index, position in enumerate(ACW_POSITIONS):
            if position == index + 1:
                output[output_index] = char
    arg2 = "".join(output)
    cookie_value = ""
    for index in range(0, min(len(arg2), len(ACW_MASK)), 2):
        value = int(arg2[index : index + 2], 16) ^ int(
            ACW_MASK[index : index + 2],
            16,
        )
        cookie_value += f"{value:02x}"
    return cookie_value


class SseChallengeSolver:
    """下载注入对象：识别挑战页、计算并安装 acw_sc__v2 cookie。"""

    def __call__(self, client: httpx2.Client, page_text: str) -> bool:
        """解析并安装挑战凭据。

        Args:
            client: 原 client 的 HTTPX2 连接；cookie 安装后由它发出重取请求。
            page_text: 非 PDF 响应文本。

        Returns:
            识别为挑战页并已安装 cookie 时为 True；否则 False。
        """
        match = ACW_COOKIE_RE.search(page_text)
        if match is None:
            return False
        value = calculate_acw_sc_v2(match.group(1))
        for domain in ACW_COOKIE_DOMAINS:
            client.cookies.set(ACW_COOKIE_NAME, value, domain=domain, path="/")
        return True


__all__ = [
    "ACW_COOKIE_DOMAINS",
    "ACW_COOKIE_NAME",
    "ACW_COOKIE_RE",
    "ACW_MASK",
    "ACW_POSITIONS",
    "SseChallengeSolver",
    "calculate_acw_sc_v2",
]
