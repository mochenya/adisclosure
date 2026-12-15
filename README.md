# adisclosure

同步查询并下载巨潮资讯（CNInfo）、上海证券交易所（SSE）与深圳证券交易所（SZSE）公开披露公告的 Python 客户端。

[![PyPI](https://img.shields.io/pypi/v/adisclosure.svg)](https://pypi.org/project/adisclosure/)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![Typed](https://img.shields.io/badge/typed-py.typed-brightgreen.svg)](https://peps.python.org/pep-0561/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/mochenya/adisclosure/blob/HEAD/LICENSE)

`adisclosure` 将三家公告源归一化为同一套强类型领域模型：一次查询返回按公告身份去重的 `Announcement`，正文与附件统一建模为 `AnnouncementDocument`，并在查询与下载之间共用一致的重试、限流、风控识别与连接关闭语义。运行时依赖 `httpx2`、`pydantic`（v2）与 `curl-cffi`。

## 核心特性

- **三源统一接口**：提供 `CninfoClient`、`SseClient`、`SzseClient`，参数风格与返回模型保持一致。
- **清晰领域模型**：区分公告身份、关联证券列表与文档角色（`main` / `attachment` / `unknown`），并在 `raw` 中完整保留上游原始 JSON 记录。
- **确定性错误契约**：全部运行错误均继承自 `AnnouncementError`，按可重试（传输、限流、5xx）、风控/挑战拦截、响应契约违背与本地写入失败明确分层，并保留底层 `cause`。
- **可靠的 PDF 下载**：要求显式传入已存在的目标目录；按「源 + 文档 URL」摘要防覆盖；本地有效 PDF 自动复用；下载后校验 `%PDF-` 文件头与末尾 `%%EOF` 标记再原子替换。
- **显式零隐式配置**：不读取环境变量或 `.env` 文件，超时、重试、代理、TLS 与 UA 全部通过构造参数显式传入。
- **严格类型标注**：内置 `py.typed` 标记，全量通过 `ty` 静态类型检查。

## 安装

需要 **Python 3.12 或更高版本**。

```bash
pip install adisclosure
```

使用 [uv](https://docs.astral.sh/uv/)：

```bash
uv add adisclosure
```

## 快速开始

### 巨潮资讯（CNInfo）

```python
from adisclosure import CninfoClient

with CninfoClient() as client:
    result = client.search(
        market="sz",
        keyword="回购",
        start_date="2026-01-01",
        end_date="2026-01-31",
        limit=20,
    )

print(f"returned={result.returned}, total={result.total}, has_more={result.has_more}")
for item in result.items:
    codes = ", ".join(sec.code for sec in item.securities)
    print(item.announcement_id, codes, item.title)
```

### 上交所（SSE）与深交所（SZSE）

```python
from adisclosure import SseClient, SzseClient

with SseClient() as sse:
    sse_result = sse.search(
        stock_code="600000",
        start_date="2026-01-01",
        end_date="2026-01-31",
        limit=10,
    )

with SzseClient() as szse:
    szse_result = szse.search(
        keyword="年度报告",
        start_date="2026-01-01",
        end_date="2026-01-31",
        limit=10,
    )
```

### 下载公告 PDF

```python
from pathlib import Path
from adisclosure import CninfoClient

output_dir = Path("downloads")
output_dir.mkdir(parents=True, exist_ok=True)  # directory 必填且必须已存在

with CninfoClient() as client:
    result = client.search(
        market="sz",
        stock_code="000001",
        start_date="2026-01-01",
        end_date="2026-01-31",
        limit=5,
    )
    if result.items:
        item = result.items[0]
        # 默认下载唯一 role="main" 的正文文档
        pdf_path = item.download_pdf(directory=output_dir)
        print(pdf_path)

        # 如需下载指定附件，可显式传入 document：
        # attachment_path = item.download_pdf(
        #     directory=output_dir,
        #     document=item.documents[1],
        # )
```

### 转成 Markdown

用 `uv add 'adisclosure[markdown]'` 安装可选依赖。请在原 client 关闭前调用。

```python
from pathlib import Path
from adisclosure import CninfoClient

with CninfoClient() as client:
    items = client.search(market="sz", keyword="回购", limit=1).items
    if items:
        report = items[0].to_markdown(max_chars=10_000, output_dir=Path.cwd())
        print(report.markdown, report.saved_path)
        print(report.pdf_type, report.page_count, report.needs_ocr)
        print(report.total_chars, report.truncated)
```

- 默认仅在内存下载和解析，每次调用都会重新下载。文档选择、超时和重试与
  `download_pdf()` 一致，超时和重试只作用于下载。
- 省略 `output_dir` 时不写文件。指定已有目录时保存完整提取结果，沿用 PDF
  文件名并改为 `.md`，使用 UTF-8。同名文件已存在时抛出 `DownloadError`。
- `max_chars` 默认不限，传入正整数时仅截取返回正文的前几个 Unicode 码点，
  包括标点、换行和 Markdown 标记，可能截断表格。此参数不限制下载量或解析内存。
  `total_chars` 是截断前的字符数，`truncated` 仅表示是否因长度限制截断。
- `needs_ocr` 表示解析器标记了需要 OCR 的页面。混合文档可能缺少部分文字。
  当前不执行 OCR 或导出图片。无可提取文字时 `markdown` 和 `saved_path`
  均为 `None`，不生成空文件。解析失败抛出 `MarkdownConversionError`。

## 数据源与查询语义

| 客户端 | 覆盖范围 | 必需查询参数 | 源站特性说明 |
| --- | --- | --- | --- |
| `CninfoClient` | `sh` / `sz` / `bj` / `hk` | `market`, `start_date`, `end_date` | 默认采用 `curl-cffi` 浏览器指纹传输（`impersonate="firefox"`），可显式 `impersonate=None` 退回原生 `httpx2`；传入 `stock_code` 时自动解析机构标识 |
| `SseClient` | 上交所 | `start_date`, `end_date` | 未指定 `stock_code` 的全市场查询自动按 90 天窗口拆分；PDF 下载支持 `acw_sc__v2` 挑战页解析与最多一次受控重取 |
| `SzseClient` | 深交所 | `start_date`, `end_date` | 保留完整多证券列表；跨页去重合并同一公告关联的文档 |

通用查询规则：

- `start_date` 与 `end_date` 均支持 `datetime.date` 或 `YYYY-MM-DD` 字符串，首尾日期包含。
- `keyword` 与 `stock_code` 均可省略；两者都为空时查询对应范围的全部公告。
- `limit` 按去重后的 `Announcement` 数量计数，而非按 PDF 文件数计数。
- `result.total` 仅在本次查询完整穷尽范围时提供整数，否则为 `None`；`result.has_more` 为 `True` 表示存在未取回数据或无法证实已穷尽。
- 当上游声明仍有下一页但本页未产生任何新公告身份时，抛出 `ResponseError`，避免死循环或静默截断。

## 客户端配置

所有客户端均支持上下文管理器（`with ... as client:`）与幂等 `close()`，构造参数均为关键字参数：

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `timeout` | `float \| httpx2.Timeout \| None` | `10.0` | 网络超时秒数；`None` 禁用超时 |
| `retries` | `int` | `2` | 首次失败后的最大额外重试次数；`0` 禁用重试 |
| `inter_page_delay` | `float` | `0.2` | 分页或拆窗请求之间的间隔秒数；`0` 关闭 |
| `user_agent` | `str \| None` | `None` | 自定义 `User-Agent`；留空使用内置默认值（巨潮指纹模式下由指纹档位提供） |
| `verify` | `bool \| SSLContext \| Path \| None` | `None` | TLS 校验策略；`Path` 指定自定义 CA 证书文件 |
| `proxy` | `str \| None` | `None` | 代理地址（不读取系统环境代理变量） |
| `limits` | `httpx2.Limits \| None` | `None` | `httpx2` 连接池限制 |
| `transport` | `httpx2.BaseTransport \| None` | `None` | 自定义 transport，由客户端实例独占并在 `close()` 时关闭 |
| `impersonate` | `str \| None` | `"firefox"` | **仅 `CninfoClient`**：`curl-cffi` 浏览器指纹档位；传 `None` 使用原生 `httpx2` |

参数约束与操作级覆盖：

- 传入自定义 `transport` 时，不可同时传入 `verify`、`proxy`、`limits`（以及 `CninfoClient` 的 `impersonate`）。
- `CninfoClient` 在指纹模式下不支持 `limits`，且 `verify` 仅支持 `bool` 或 CA 文件 `Path`（不支持 `SSLContext`）。
- `search()` 与 `download_pdf()` 均支持单次调用级 `timeout` 与 `retries` 覆盖，不修改客户端实例默认值。

## 领域模型

主要公开模型定义（详见 [术语表 GLOSSARY.md](https://github.com/mochenya/adisclosure/blob/HEAD/GLOSSARY.md)）：

- **`AnnouncementQueryResult`**：`source`、`items`、`returned`（等于 `len(items)`）、`total`、`has_more`、`raw_pages`。
- **`Announcement`**：`source`、`announcement_id`、`title`、`published_date`、`published_at`（带时区）、`securities`、`documents`、`raw`。
- **`SecurityRef`**：`code`（保留前导零）、`name`、`exchange`（`Exchange`：`sse` / `szse` / `bse` / `hkex`）。
- **`AnnouncementDocument`**：`url`、`title`、`role`（`DocumentRole`：`main` / `attachment` / `unknown`）、`media_type`。

> **多证券公告提示**：`Announcement` 提供便捷属性 `stock_code`、`stock_name`、`exchange`，仅适用于零证券（返回 `None`）或单一证券公告。当一则公告涉及多个证券（常见于深交所）时，访问这些单值属性会抛出 `AmbiguousSecurityError`，请直接遍历 `item.securities`。

## 下载与文件命名契约

- **会话绑定**：通过 `client.search()` 返回的 `Announcement` 会绑定所属客户端会话。反序列化得到的未绑定对象调用 `download_pdf()` 会抛出 `UnboundAnnouncementError`；原客户端已关闭时抛出 `ClientClosedError`（即使目标目录已有本地缓存文件也不会绕过该检查）。
- **确定性命名**：文件名由公告身份、清洗后的标题与「源 + 文档 URL」的 SHA-256 摘要组成，确保同标题正文/附件与跨源同名文档互不覆盖。
- **校验与原子落盘**：若目标文件已存在且通过基本 PDF 校验（`%PDF-` 文件头与末尾窗口 `%%EOF`），直接复用；否则流式写入同目录独有临时文件，校验通过后通过原子替换落盘，失败时自动清理临时文件并保留原有目标文件。

## 错误处理与重试

全部运行期异常均继承自 `AnnouncementError`，携带 `source: AnnouncementSource | None` 属性；`RetryableError` 额外提供 `retry_after: float | None`：

```text
AnnouncementError
├── RetryableError                   # 自动按 retries 与退避策略重试
│   ├── TransportError               # 网络、连接、超时与传输协议错误
│   ├── RateLimitError               # HTTP 429 或上游限流响应（Retry-After 上限 60s）
│   └── ServerError                  # HTTP 5xx 服务端错误
├── BlockedError                     # HTTP 403 或识别出的风控拦截（不自动重试）
│   └── ChallengeError               # 源站挑战解析或受控重取失败
├── ResponseError                    # 响应结构、身份、时间或 PDF 内容不符合契约
├── ClientClosedError                # 原 client 已关闭
├── UnboundAnnouncementError         # 公告未绑定运行时会话
├── AmbiguousSecurityError           # 多证券公告访问单值证券属性
├── DocumentNotFoundError            # 公告没有可选择的正文文档
├── AmbiguousDocumentError           # 正文文档候选不唯一，需显式传入 document
├── UnsupportedDocumentError         # 已知非 PDF 文档
└── DownloadError                    # 目标目录不可用或本地文件读写/替换失败
```

```python
from adisclosure import AnnouncementError, BlockedError, RetryableError

try:
    result = client.search(
        market="sz",
        keyword="回购",
        start_date="2026-01-01",
        end_date="2026-01-31",
    )
except RetryableError as exc:
    # 传输/限流/5xx 已耗尽重试次数
    print(f"临时错误（source={exc.source}, retry_after={exc.retry_after}）：{exc}")
except BlockedError as exc:
    # 遇到 403 或风控拦截，应降低频率或调整传输配置
    print(f"请求被拦截：{exc}")
except AnnouncementError as exc:
    print(f"公告操作失败：{exc}")
```

## 开发与测试

```bash
git clone https://github.com/mochenya/adisclosure.git
cd adisclosure
uv sync --dev --locked
```

运行离线门禁与打包校验：

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run ty check
uv run pytest -m "not live" -q
uv run python scripts/check_docs.py
uv build --out-dir dist
uv run python scripts/check_wheel.py dist
```

默认测试套件完全离线，基于 `httpx2.MockTransport` 注入响应。如需对真实数据源做低量抽样，可使用显式命令行脚本：

```bash
uv run python scripts/smoke_sources.py --source cninfo --market sz \
    --keyword 回购 --start 2026-01-01 --end 2026-01-31
```

## 免责声明

`adisclosure` 仅用于程序化访问巨潮资讯、上海证券交易所及深圳证券交易所对外公开的信息披露数据。使用者应合理控制请求频率、遵守各数据来源网站的服务条款与相关法律法规；本库提供的信息与数据不构成任何投资建议。

## 许可证

本项目基于 [MIT License](https://github.com/mochenya/adisclosure/blob/HEAD/LICENSE) 开源。

作者：[Jensen Chan](https://github.com/mochenya)。
