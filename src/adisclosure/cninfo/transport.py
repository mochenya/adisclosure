"""HTTPX2 原生同步指纹 transport：直接封装 curl-cffi。

能力与限制：

- 输入/输出均为 HTTPX2 原生 Request/Response；libcurl 自动重定向关闭，
  由 HTTPX2 统一处理重定向与 cookie（Session 使用 discard_cookies=True）。
- 解压只发生一次：关闭 libcurl 自动解压，响应头保留 Content-Encoding，
  由 HTTPX2 解码。
- 数值 timeout 映射为连接超时加低速停滞判定（stream 语义），不是硬性总时限；
  四段不一致的 httpx2.Timeout 不受支持，构造期报 ValueError。
- 不支持 HTTPX2 连接池 limits；SSLContext verify 在指纹模式不受支持。
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from pathlib import Path
from ssl import SSLContext
from typing import Protocol, cast

import httpx2
from curl_cffi.requests import Response as CurlResponse
from curl_cffi.requests import Session as CurlSession
from curl_cffi.requests import exceptions as curl_exc
from curl_cffi.requests.session import HttpMethod

SUPPORTED_TIMEOUT_KEYS = ("connect", "read", "write", "pool")


def _map_error(
    exc: curl_exc.RequestException,
) -> httpx2.RequestError | httpx2.InvalidURL:
    """把 curl-cffi 异常映射为 HTTPX2 原生异常。"""
    if isinstance(exc, curl_exc.InvalidURL):
        return httpx2.InvalidURL(str(exc))
    if isinstance(exc, curl_exc.Timeout):
        return httpx2.TimeoutException(str(exc))
    if isinstance(exc, curl_exc.ProxyError):
        return httpx2.ProxyError(str(exc))
    if isinstance(exc, curl_exc.ConnectionError):
        return httpx2.ConnectError(str(exc))
    return httpx2.TransportError(str(exc))


def map_timeout_extension(extension: object) -> float | None:
    """把 HTTPX2 的 timeout 扩展映射为 curl 数值超时；不支持细粒度设置。"""
    if not isinstance(extension, dict):
        return None
    mapping = cast("dict[str, object]", extension)
    values = {mapping.get(key) for key in SUPPORTED_TIMEOUT_KEYS}
    if len(values) != 1:
        raise ValueError(
            "指纹 transport 不支持四段不一致的 httpx2.Timeout；请使用数值超时或 None"
        )
    value: object = values.pop()
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"指纹 transport 收到非法超时值：{value!r}")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"指纹 transport 收到非法超时值：{value!r}")
    return float(value)


class _CurlStreamResponse(Protocol):
    """curl-cffi 流式响应的最小能力面。"""

    def iter_content(self) -> Iterator[bytes]: ...

    def close(self) -> None: ...


class _CurlSessionRunner(Protocol):
    """curl-cffi 会话的最小请求面，隔离第三方存根中的不完整签名。"""

    def request(
        self,
        method: HttpMethod,
        url: str,
        *,
        headers: Sequence[tuple[str, str]] | None = None,
        content: bytes | None = None,
        timeout: float | None = None,
        allow_redirects: bool | None = None,
        accept_encoding: str | None = None,
        stream: bool | None = None,
    ) -> CurlResponse: ...


class _CurlByteStream(httpx2.SyncByteStream):
    """把 curl-cffi 流式响应包装为 HTTPX2 字节流；关闭幂等。"""

    def __init__(self, response: _CurlStreamResponse) -> None:
        self._response = response

    def __iter__(self) -> Iterator[bytes]:
        try:
            yield from self._response.iter_content()
        except curl_exc.RequestException as exc:
            raise _map_error(exc) from exc
        finally:
            self.close()

    def close(self) -> None:
        self._response.close()


class CninfoCurlTransport(httpx2.BaseTransport):
    """服务 CNInfo 同步请求的最小 HTTPX2 指纹 transport。"""

    def __init__(
        self,
        *,
        impersonate: str,
        verify: bool | SSLContext | Path | None = None,
        proxy: str | None = None,
    ) -> None:
        if isinstance(verify, SSLContext):
            raise ValueError(
                "指纹 transport 不支持 SSLContext verify；请改传 bool 或 CA 文件 Path"
            )
        curl_verify: bool | str = True
        if isinstance(verify, Path):
            if not verify.is_file():
                raise ValueError(f"CA 文件不存在：{verify}")
            curl_verify = str(verify)
        elif isinstance(verify, bool):
            curl_verify = verify
        elif verify is not None:
            raise TypeError("verify 必须是 bool、Path 或 None")
        self.impersonate = impersonate
        self.verify = curl_verify
        self._session = CurlSession(
            impersonate=impersonate,
            # curl-cffi 运行时接受 CA 路径字符串（verify_list 分支设置 CAINFO），
            # 但 0.16.3 的存根把 Session.verify 标注为 bool。
            verify=cast("bool", curl_verify),
            proxy=proxy,
            trust_env=False,
            allow_redirects=False,
            default_headers=True,
            discard_cookies=True,
        )
        self._closed = False

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        timeout = map_timeout_extension(request.extensions.get("timeout"))
        headers = [(key, value) for key, value in request.headers.multi_items()]
        # 收敛第三方存根中的 Unknown 参数；运行时仍是同一个 CurlSession。
        runner = cast("_CurlSessionRunner", self._session)
        try:
            curl_response = runner.request(
                cast("HttpMethod", request.method),
                str(request.url),
                headers=headers or None,
                content=request.read(),
                timeout=timeout,
                allow_redirects=False,
                accept_encoding=None,
                stream=True,
            )
        except curl_exc.RequestException as exc:
            raise _map_error(exc) from exc
        response_headers = [
            (key, value)
            for key, value in curl_response.headers.multi_items()
            if value is not None
        ]
        return httpx2.Response(
            curl_response.status_code,
            headers=response_headers,
            stream=_CurlByteStream(curl_response),
        )

    def close(self) -> None:
        """关闭 curl 会话；幂等。"""
        if self._closed:
            return
        self._closed = True
        self._session.close()


__all__ = ["CninfoCurlTransport", "map_timeout_extension"]
