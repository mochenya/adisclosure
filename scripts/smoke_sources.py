"""按显式参数低量访问单个数据源，用于 live 验证。

默认只执行元数据查询；下载 PDF 需要同时显式给出 --download-pdf 与
--output-dir，且输出目录必须已存在：

    uv run python scripts/smoke_sources.py --source cninfo --market sz \
        --keyword 回购 --start 2026-01-01 --end 2026-01-31

    uv run python scripts/smoke_sources.py --source sse --stock-code 600000 \
        --start 2026-01-01 --end 2026-01-31 --download-pdf --output-dir /tmp/sse
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from adisclosure import (
    Announcement,
    AnnouncementError,
    AnnouncementQueryResult,
    CninfoClient,
    SseClient,
    SzseClient,
)

SOURCE_CHOICES = ("cninfo", "sse", "szse")
MARKET_CHOICES = ("sh", "sz", "bj", "hk")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=SOURCE_CHOICES, required=True)
    parser.add_argument("--keyword", help="标题关键词；省略表示不按关键词筛选")
    parser.add_argument("--stock-code", help="单一证券代码，保留前导零")
    parser.add_argument("--start", required=True, help="起始日期 YYYY-MM-DD（含）")
    parser.add_argument("--end", required=True, help="结束日期 YYYY-MM-DD（含）")
    parser.add_argument("--market", choices=MARKET_CHOICES, help="cninfo 必传")
    parser.add_argument("--limit", type=int, default=5, help="最大公告数")
    parser.add_argument(
        "--download-pdf",
        action="store_true",
        help="下载首条公告的唯一正文 PDF",
    )
    parser.add_argument("--output-dir", help="配合 --download-pdf 的输出目录")
    parser.add_argument("--timeout", type=float, default=15.0, help="网络超时秒数")
    return parser


def _stock_label(item: Announcement) -> str:
    codes = ",".join(security.code for security in item.securities)
    return codes or "-"


def _report(result: AnnouncementQueryResult, *, source: str) -> bool:
    print(
        f"source={source} returned={result.returned} "
        f"total={result.total} has_more={result.has_more}"
    )
    for index, item in enumerate(result.items):
        print(
            f"item[{index}] id={item.announcement_id} "
            f"date={item.published_date} stock={_stock_label(item)} "
            f"title={item.title}"
        )
    return True


def _run(args: argparse.Namespace) -> bool:
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    directory = Path(args.output_dir) if args.output_dir else None

    def finish(result: AnnouncementQueryResult) -> bool:
        if not _report(result, source=args.source):
            return False
        if not args.download_pdf:
            return True
        if not result.items:
            print("没有可下载的公告", file=sys.stderr)
            return False
        assert directory is not None  # main 已校验 --download-pdf 需要 --output-dir
        path = result.items[0].download_pdf(directory=directory)
        print(f"pdf={path} bytes={path.stat().st_size}")
        return True

    if args.source == "cninfo":
        if args.market is None:
            raise SystemExit("cninfo 必须显式指定 --market")
        with CninfoClient(timeout=args.timeout) as client:
            return finish(
                client.search(
                    market=args.market,
                    keyword=args.keyword,
                    stock_code=args.stock_code,
                    start_date=start,
                    end_date=end,
                    limit=args.limit,
                )
            )
    if args.source == "sse":
        with SseClient(timeout=args.timeout) as client:
            return finish(
                client.search(
                    keyword=args.keyword,
                    stock_code=args.stock_code,
                    start_date=start,
                    end_date=end,
                    limit=args.limit,
                )
            )
    with SzseClient(timeout=args.timeout) as client:
        return finish(
            client.search(
                keyword=args.keyword,
                stock_code=args.stock_code,
                start_date=start,
                end_date=end,
                limit=args.limit,
            )
        )


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.download_pdf and not args.output_dir:
        raise SystemExit("--download-pdf 需要同时指定 --output-dir")
    try:
        ok = _run(args)
    except (AnnouncementError, ValueError) as exc:
        print(f"live 验证失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
