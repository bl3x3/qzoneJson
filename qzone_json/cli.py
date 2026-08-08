from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import replace
from pathlib import Path

from .config import DEFAULT_CONFIG_PATH, load_config
from .errors import QzoneError
from .http_server import serve
from .scraper import login
from .service import export_once


LOGGER = logging.getLogger("qzone-json")


def _configure_stdio() -> None:
    """让中文帮助和日志在 Windows 的非 UTF-8 终端中也能正常输出。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="抓取多个 QQ 空间的说说并提供 JSON HTTP 服务")
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG_PATH, help="配置文件路径"
    )
    parser.add_argument("--verbose", action="store_true", help="显示调试日志")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("login", help="打开浏览器扫码登录并保存 Cookie")

    export_parser = subparsers.add_parser("export", help="立即抓取并写入 JSON 文件")
    export_parser.add_argument("--headed", action="store_true", help="显示抓取浏览器，便于调试")
    export_parser.add_argument(
        "--content-format",
        choices=("markdown", "html"),
        help="覆盖配置中的正文格式",
    )

    serve_parser = subparsers.add_parser("serve", help="启动本地 JSON HTTP 服务")
    serve_parser.add_argument("--headed", action="store_true", help="显示抓取浏览器，便于调试")
    serve_parser.add_argument(
        "--lazy", action="store_true", help="启动时不刷新，等首次 HTTP 请求再抓取"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        config = load_config(args.config)
        if args.command == "login":
            asyncio.run(login(config))
        elif args.command == "export":
            if args.content_format:
                config = replace(config, content_format=args.content_format)
            posts = export_once(config, headed=args.headed)
            print(f"已导出 {len(posts)} 条说说到：")
            print(f"  JSON: {config.output_file}")
            print(f"  YAML: {config.yaml_output_file}")
        elif args.command == "serve":
            serve(config, headed=args.headed, lazy=args.lazy)
        return 0
    except QzoneError as exc:
        LOGGER.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        return 130
