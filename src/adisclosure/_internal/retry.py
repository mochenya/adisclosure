"""重试：只重试 RetryableError，支持注入等待函数。"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from adisclosure._internal.http import retry_delay_seconds
from adisclosure.errors import RetryableError

if TYPE_CHECKING:
    from adisclosure.models import AnnouncementSource

Sleeper = Callable[[float], None]


def retry_call[T](
    operation: Callable[[], T],
    *,
    retries: int,
    source: AnnouncementSource,
    sleeper: Sleeper = time.sleep,
) -> T:
    """执行 operation；只重试 RetryableError，最多 retries 次额外尝试。

    Args:
        operation: 每次尝试都会执行的零参数调用。
        retries: 首次失败后的最大额外尝试次数（0 表示不重试）。
        source: 用于错误标注的数据源。
        sleeper: 等待函数；测试通过内部装配注入，不真实睡眠。
    """
    attempts = retries + 1
    for attempt in range(attempts):
        try:
            return operation()
        except RetryableError as exc:
            if attempt + 1 >= attempts:
                raise
            sleeper(retry_delay_seconds(attempt, exc.retry_after))
    raise AssertionError("retry_call 不应到达此处")  # pragma: no cover


__all__ = ["Sleeper", "retry_call"]
