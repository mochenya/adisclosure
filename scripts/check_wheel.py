"""校验构建出的 adisclosure wheel 的元数据与内容边界。

用法：uv run python scripts/check_wheel.py <wheel 文件或输出目录>

以非零退出码报告问题；元数据、依赖与内容路径任一不符合契约即失败。
"""

from __future__ import annotations

import re
import sys
import tomllib
import zipfile
from email.message import Message
from email.parser import Parser
from pathlib import Path
from typing import cast

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_NAME = "adisclosure"
REQUIRED_AUTHOR = "Jensen Chan"
REQUIRED_DEPENDENCIES = {"httpx2", "curl-cffi"}
FORBIDDEN_DEPENDENCIES = {"httpx", "httpx-curl-cffi", "python-dotenv"}
LEGACY_TOP_LEVEL = (
    "announcement_common",
    "cninfo_announcement",
    "sse_announcement",
    "szse_announcement",
)
FORBIDDEN_PATH_SEGMENTS = {".env", "tests", "fixtures"}
NORMALIZE_RE = re.compile(r"[-_.]+")
REQUIREMENT_SPLIT_RE = re.compile(r"[ (;<>=!~\[]")


def _normalize(name: str) -> str:
    return NORMALIZE_RE.sub("-", name).strip().lower()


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


def _find_wheel(target: Path, version: str) -> Path:
    if target.is_file():
        return target
    matching: list[Path] = []
    for candidate in sorted(target.glob("*.whl")):
        parts = candidate.name.removesuffix(".whl").split("-")
        if (
            len(parts) >= 2
            and _normalize(parts[0]) == EXPECTED_NAME
            and parts[1] == version
        ):
            matching.append(candidate)
    if len(matching) != 1:
        raise SystemExit(
            f"期望在 {target} 找到 1 个 {EXPECTED_NAME}-{version} wheel，"
            f"实际 {len(matching)} 个；请清理旧产物或显式传入 wheel 文件"
        )
    return matching[0]


def _requirement_name(requirement: str) -> str:
    head = REQUIREMENT_SPLIT_RE.split(requirement.strip(), maxsplit=1)[0]
    return _normalize(head)


def _check_metadata(metadata: Message, version: str, problems: list[str]) -> None:
    name = metadata.get("Name")
    if name is None or _normalize(name) != EXPECTED_NAME:
        problems.append(f"Name 应为 {EXPECTED_NAME}，实际 {name!r}")
    metadata_version = metadata.get("Version")
    if metadata_version != version:
        problems.append(f"Version 应为 {version}，实际 {metadata_version!r}")
    author_parts = [
        metadata.get("Author"),
        metadata.get("Author-email"),
    ]
    authors = " ".join(part for part in author_parts if part)
    if REQUIRED_AUTHOR not in authors:
        problems.append(f"元数据缺少作者 {REQUIRED_AUTHOR}，实际 {authors!r}")
    license_expr = metadata.get("License-Expression")
    if license_expr != "MIT":
        problems.append(f"License-Expression 应为 MIT，实际 {license_expr!r}")
    for classifier in metadata.get_all("Classifier") or []:
        if classifier.startswith("License ::"):
            problems.append(f"不应再使用已废弃的许可证 classifier：{classifier}")
    dependencies = {
        _requirement_name(item) for item in metadata.get_all("Requires-Dist") or []
    }
    missing = REQUIRED_DEPENDENCIES - dependencies
    if missing:
        problems.append(f"缺少依赖：{', '.join(sorted(missing))}")
    outdated = FORBIDDEN_DEPENDENCIES & dependencies
    if outdated:
        problems.append(f"包含旧依赖：{', '.join(sorted(outdated))}")


def _check_contents(names: list[str], version: str, problems: list[str]) -> None:
    dist_info_prefix = f"{EXPECTED_NAME}-{version}.dist-info"
    for name in names:
        top_level = name.split("/", 1)[0]
        if top_level not in (EXPECTED_NAME, dist_info_prefix):
            problems.append(f"wheel 包含非 adisclosure 顶层路径：{name}")
            continue
        for segment in name.split("/"):
            if segment in FORBIDDEN_PATH_SEGMENTS or segment.startswith(".env"):
                problems.append(f"wheel 包含禁止的内容：{name}")
                break
        if name.endswith(".pdf"):
            problems.append(f"wheel 包含 PDF 文件：{name}")
    if f"{EXPECTED_NAME}/py.typed" not in names:
        problems.append("wheel 缺少 adisclosure/py.typed")
    if f"{EXPECTED_NAME}/__init__.py" not in names:
        problems.append("wheel 缺少 adisclosure/__init__.py")
    if not any(name.endswith(".dist-info/RECORD") for name in names):
        problems.append("wheel 缺少 RECORD")
    if f"{dist_info_prefix}/licenses/LICENSE" not in names:
        problems.append(f"wheel 缺少 {dist_info_prefix}/licenses/LICENSE")
    for legacy in LEGACY_TOP_LEVEL:
        if any(name.startswith(f"{legacy}/") for name in names):
            problems.append(f"wheel 包含旧导入根：{legacy}/")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(
            "用法：uv run python scripts/check_wheel.py <wheel 文件或输出目录>",
            file=sys.stderr,
        )
        return 2
    target = Path(argv[0])
    if not target.exists():
        print(f"目标不存在：{target}", file=sys.stderr)
        return 2
    version = _project_version()
    wheel = _find_wheel(target, version)
    problems: list[str] = []
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        metadata_files = [
            name for name in names if name.endswith(".dist-info/METADATA")
        ]
        if len(metadata_files) != 1:
            problems.append(f"期望 1 个 METADATA，实际 {len(metadata_files)} 个")
        else:
            metadata = Parser().parsestr(
                archive.read(metadata_files[0]).decode("utf-8")
            )
            _check_metadata(metadata, version, problems)
        _check_contents(names, version, problems)
    if problems:
        print(f"wheel 校验失败：{wheel}", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1
    print(f"wheel 校验通过：{wheel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
