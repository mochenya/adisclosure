"""HTTPX2 会话、关闭状态与配置归一化。"""

from __future__ import annotations

import math
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from ssl import SSLContext
from typing import Any, overload

import httpx2
from pydantic import JsonValue

from adisclosure._internal.http import (
    map_request_error,
    parse_json_response,
    raise_for_response_status,
)
from adisclosure._internal.retry import Sleeper, retry_call
from adisclosure._options import TimeoutArg, Unset
from adisclosure.errors import ClientClosedError
from adisclosure.models import AnnouncementSource

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_RETRIES = 2
DEFAULT_INTER_PAGE_DELAY_SECONDS = 0.2


def validate_timeout(value: object) -> TimeoutArg:
    """校验数值超时；httpx2.Timeout 与 None 原样返回。"""
    if value is None or isinstance(value, httpx2.Timeout):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("timeout 必须是 float、httpx2.Timeout 或 None")
    if not math.isfinite(value) or value < 0:
        raise ValueError("timeout 必须是非负有限数值")
    return float(value)


def validate_retries(value: object) -> int:
    """校验重试次数（首次失败后的最大额外尝试次数）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("retries 必须是整数")
    if value < 0:
        raise ValueError("retries 不能为负数")
    return value


def validate_inter_page_delay(value: object) -> float:
    """校验分页间隔秒数。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("inter_page_delay 必须是数值")
    if not math.isfinite(value) or value < 0:
        raise ValueError("inter_page_delay 必须是非负有限数值")
    return float(value)


@overload
def resolve_user_agent(value: object, *, default: str) -> str: ...


@overload
def resolve_user_agent(value: object, *, default: None) -> str | None: ...


def resolve_user_agent(value: object, *, default: str | None) -> str | None:
    """解析 UA：None 用默认；空白字符串非法；其余去除首尾空白。"""
    if value is None:
        return default
    if not isinstance(value, str):
        raise TypeError("user_agent 必须是字符串或 None")
    normalized = value.strip()
    if not normalized:
        raise ValueError("user_agent 不能为空白字符串")
    return normalized


def normalize_verify(verify: object) -> bool | SSLContext | None:
    """归一化 verify：Path 转为显式 SSLContext；None 表示 transport 默认策略。"""
    if verify is None or isinstance(verify, bool | SSLContext):
        return verify
    if isinstance(verify, Path):
        if not verify.is_file():
            raise ValueError(f"CA 文件不存在：{verify}")
        return ssl.create_default_context(cafile=str(verify))
    raise TypeError("verify 必须是 bool、SSLContext、Path 或 None")


def resolve_operation_timeout(
    override: TimeoutArg | Unset, *, instance: TimeoutArg
) -> TimeoutArg:
    """解析单次操作的 timeout 覆盖；UNSET 继承实例配置。"""
    if isinstance(override, Unset):
        return instance
    return validate_timeout(override)


def resolve_operation_retries(override: int | None, *, instance: int) -> int:
    """解析单次操作的 retries 覆盖；None 继承实例配置。"""
    if override is None:
        return instance
    return validate_retries(override)


def build_http_client(
    *,
    headers: dict[str, str],
    timeout: TimeoutArg,
    verify: bool | SSLContext | Path | None = None,
    proxy: str | None = None,
    limits: httpx2.Limits | None = None,
    transport: httpx2.BaseTransport | None = None,
    follow_redirects: bool = False,
) -> httpx2.Client:
    """按归一化配置创建 HTTPX2 客户端；内置模式 trust_env=False。"""
    normalized_verify = normalize_verify(verify)
    options: dict[str, Any] = {
        "headers": headers,
        "timeout": validate_timeout(timeout),
        "trust_env": False,
        "follow_redirects": follow_redirects,
    }
    if normalized_verify is not None:
        options["verify"] = normalized_verify
    if proxy is not None:
        options["proxy"] = proxy
    if limits is not None:
        options["limits"] = limits
    if transport is not None:
        options["transport"] = transport
    return httpx2.Client(**options)


def to_httpx2_timeout(value: TimeoutArg) -> httpx2.Timeout | None:
    """把已解析的操作级 timeout 转为 HTTPX2 超时；None 表示本次禁用超时。"""
    if value is None:
        return None
    if isinstance(value, httpx2.Timeout):
        return value
    return httpx2.Timeout(value)


@dataclass
class Session:
    """client 持有的内部会话：连接、重试默认值与关闭状态。"""

    source: AnnouncementSource
    client: httpx2.Client
    retries: int
    inter_page_delay: float
    sleeper: Sleeper = field(default=time.sleep)
    _closed: bool = field(default=False)

    @property
    def is_closed(self) -> bool:
        return self._closed

    def ensure_open(self) -> None:
        """关闭后继续调用公开操作时抛出 ClientClosedError。"""
        if self._closed:
            raise ClientClosedError(
                "client 已关闭，不能继续查询或下载；请重新创建实例",
                source=self.source,
            )

    def close(self) -> None:
        """关闭底层连接；幂等。"""
        if self._closed:
            return
        self._closed = True
        self.client.close()

    def retry[T](self, operation: Callable[[], T], *, retries: int) -> T:
        """在会话默认等待函数与数据源标注下执行可重试操作。"""
        return retry_call(
            operation,
            retries=retries,
            source=self.source,
            sleeper=self.sleeper,
        )

    def pause(self) -> None:
        """分页与拆窗请求之间的固定间隔等待；0 表示关闭。"""
        if self.inter_page_delay > 0:
            self.sleeper(self.inter_page_delay)

    def request_json(
        self,
        method: str,
        url: str,
        *,
        timeout: TimeoutArg,
        retries: int,
        params: Mapping[str, str] | None = None,
        data: Mapping[str, str] | None = None,
        content: bytes | None = None,
        parse: Callable[[httpx2.Response], JsonValue] | None = None,
    ) -> JsonValue:
        """执行一次 JSON 请求：重试、状态映射、解析并保留失败 cause。"""
        self.ensure_open()
        decoder = (
            parse
            if parse is not None
            else partial(parse_json_response, source=self.source)
        )

        def operation() -> JsonValue:
            request = self.client.build_request(
                method,
                url,
                params=params,
                data=data,
                content=content,
                timeout=to_httpx2_timeout(timeout),
            )
            try:
                response = self.client.send(request)
            except (httpx2.RequestError, httpx2.InvalidURL) as exc:
                error = map_request_error(exc, source=self.source)
                raise error from exc
            try:
                raise_for_response_status(response, source=self.source)
                return decoder(response)
            finally:
                response.close()

        return self.retry(operation, retries=retries)


__all__ = [
    "DEFAULT_INTER_PAGE_DELAY_SECONDS",
    "DEFAULT_RETRIES",
    "DEFAULT_TIMEOUT_SECONDS",
    "Session",
    "build_http_client",
    "normalize_verify",
    "resolve_operation_retries",
    "resolve_operation_timeout",
    "resolve_user_agent",
    "to_httpx2_timeout",
    "validate_inter_page_delay",
    "validate_retries",
    "validate_timeout",
]
