"""内部参数哨兵与操作级类型别名。"""

from __future__ import annotations

from typing import Final

import httpx2


class Unset:
    """内部哨兵类型：区分“未传参数”与显式传入 None。"""

    __slots__ = ()

    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False


UNSET: Final = Unset()

type TimeoutArg = float | httpx2.Timeout | None

__all__ = ["UNSET", "TimeoutArg", "Unset"]
