"""导入与仅构造/关闭 client 不得发起网络请求或写文件。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROBE = """
import socket


def _blocked_connect(self, address):
    raise AssertionError(f"导入或构造阶段出现网络连接：{address!r}")


socket.socket.connect = _blocked_connect
socket.socket.connect_ex = _blocked_connect

import adisclosure
from adisclosure import CninfoClient, SseClient, SzseClient

assert adisclosure.__version__
for client in (SseClient(), SzseClient(), CninfoClient()):
    client.close()
print("ok")
"""


def test_import_and_construction_have_no_side_effects(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-c", PROBE],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("ok")
    assert list(tmp_path.iterdir()) == []
