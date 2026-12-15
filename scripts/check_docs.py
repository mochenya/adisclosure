"""校验公开文档（README、CHANGELOG、GLOSSARY、LICENSE）的一致性与可发布规范。

用法：uv run python scripts/check_docs.py
以非零退出码报告问题。
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path
from typing import cast

PROJECT_ROOT = Path(__file__).resolve().parents[1]
AUTHOR_LINK = "[Jensen Chan](https://github.com/mochenya)"
# README 面向新接口；出现旧包名/旧类名说明迁移未完成。
FORBIDDEN_TOKENS = (
    "cninfo_announcement",
    "sse_announcement",
    "szse_announcement",
    "announcement_common",
    "CNInfoClient",
    "SSEAnnouncementClient",
    "SZSEAnnouncementClient",
    "BusinessAnnouncement",
    "httpx-curl-cffi",
    "httpx_curl_cffi",
    "python-dotenv",
    "searchkey",
)
# 公开文档不得包含本机文件系统路径。
LOCAL_COUPLING_TOKENS = (
    "/home/",
    "/Users/",
    "C:\\",
    "file://",
)
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
ALLOWED_PUBLIC_LINK_PREFIXES = ("http://", "https://", "#", "mailto:")


def _load_pyproject() -> dict[str, object]:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as file:
        return cast("dict[str, object]", tomllib.load(file))


def _project_version() -> str:
    raw_project = _load_pyproject().get("project")
    if not isinstance(raw_project, dict):
        raise SystemExit("pyproject.toml 缺少 [project] 配置")
    project = cast("dict[str, object]", raw_project)
    version = project.get("version")
    if not isinstance(version, str):
        raise SystemExit("pyproject.toml 缺少 project.version")
    return version


def _check_no_local_coupling(doc_name: str, text: str, problems: list[str]) -> None:
    for token in LOCAL_COUPLING_TOKENS:
        if token in text:
            problems.append(f"{doc_name} 包含本地耦合路径或内部目录引用：{token}")


def _check_readme(problems: list[str]) -> None:
    path = PROJECT_ROOT / "README.md"
    if not path.is_file():
        problems.append("README.md 不存在")
        return
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        problems.append("README.md 为空")
    if "adisclosure" not in text:
        problems.append("README.md 未提及发行包名 adisclosure")
    if AUTHOR_LINK not in text:
        problems.append(f"README.md 缺少作者链接 {AUTHOR_LINK}")
    if "MIT License" not in text:
        problems.append("README.md 缺少 MIT License 说明")
    for token in FORBIDDEN_TOKENS:
        if token in text:
            problems.append(f"README.md 仍包含旧接口名：{token}")
    _check_no_local_coupling("README.md", text, problems)
    for target in LINK_RE.findall(text):
        if not target.startswith(ALLOWED_PUBLIC_LINK_PREFIXES):
            problems.append(
                f"README.md 不应使用相对路径链接（PyPI 页面会 404）：{target}"
            )


def _check_changelog(problems: list[str], version: str) -> None:
    path = PROJECT_ROOT / "CHANGELOG.md"
    if not path.is_file():
        problems.append("CHANGELOG.md 不存在")
        return
    text = path.read_text(encoding="utf-8")
    if version not in text:
        problems.append(f"CHANGELOG.md 未记录当前版本 {version}")
    _check_no_local_coupling("CHANGELOG.md", text, problems)


def _check_glossary(problems: list[str]) -> None:
    path = PROJECT_ROOT / "GLOSSARY.md"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    _check_no_local_coupling("GLOSSARY.md", text, problems)


def _check_license(problems: list[str]) -> None:
    path = PROJECT_ROOT / "LICENSE"
    if not path.is_file():
        problems.append("LICENSE 不存在")
        return
    text = path.read_text(encoding="utf-8")
    if "MIT License" not in text:
        problems.append("LICENSE 不是 MIT 许可文本")
    if "mochenya" not in text:
        problems.append("LICENSE 丢失原有版权署名")


def main() -> int:
    version = _project_version()
    problems: list[str] = []
    _check_readme(problems)
    _check_changelog(problems, version)
    _check_glossary(problems)
    _check_license(problems)
    if problems:
        print("文档校验失败：", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1
    print("文档校验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
