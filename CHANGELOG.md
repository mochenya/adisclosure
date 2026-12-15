# Changelog

本文件记录 `adisclosure` 的主要变更，格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## 未发布

- 新增可选依赖 `adisclosure[markdown]` 和 `Announcement.to_markdown()`，
  支持内存转换、字符截断、OCR 需求检测和完整 Markdown 保存。

## [0.1.0] — 2026-10-17

### Added

- 统一发行包与导入根 `adisclosure`，内置 `py.typed` 标记与全量 strict 类型标注。
- 公共客户端 `CninfoClient`、`SseClient`、`SzseClient`，统一 `search()` 与上下文管理生命周期接口。
- 强类型领域模型 `Announcement`、`AnnouncementDocument`、`AnnouncementQueryResult`、`SecurityRef`、`AnnouncementSource`、`Exchange`、`DocumentRole`，并在 `raw` 中保留原始上游记录。
- 支持无 `keyword` 与 `stock_code` 的全市场范围公告查询；SSE 未指定 `stock_code` 的全市场查询自动按 90 天拆窗。
- 统一错误契约 `AnnouncementError` 及其子类分层，保留底层异常 `cause`、`source` 与 `retry_after` 信息。
- `Announcement.download_pdf()` 契约：必填已存在目录、本地有效 PDF 复用、同目录独有临时文件流式写入、`%PDF-` 与末尾 `%%EOF` 校验后原子替换、基于「源 + 文档 URL」摘要的防覆盖命名。
- `SseClient` 支持 `acw_sc__v2` 挑战页解析与最多一次受控重取，失败时抛出 `ChallengeError`。
- 基于 `httpx2.MockTransport` 的全离线测试套件与显式 live 抽样脚本 `scripts/smoke_sources.py`。

### Changed

- HTTP 层迁移至 `httpx2`，支持 `bool` / `SSLContext` / CA 文件 `Path` 的 `verify`、显式 `proxy` 与自定义 `transport`；`CninfoClient` 默认使用 `curl-cffi` 浏览器指纹 transport，并支持通过 `impersonate=None` 退回原生 `httpx2`。
- 配置完全来自显式构造参数（`timeout`、`retries`、`inter_page_delay`、`user_agent`、`verify`、`proxy`、`limits`、`transport`、`impersonate`），不再读取环境变量或 `.env`。
- 收紧分页与完整性语义：`total` 仅在完整穷尽查询范围时给出，`has_more` 表示存在未取回数据或尚未证实穷尽；上游声明仍有下一页但无新增公告身份时抛出 `ResponseError`。
