from __future__ import annotations

import asyncio
import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import AppConfig
from .errors import LoginRequired, QzoneError
from .formatting import normalize_content_format
from .scraper import login
from .service import ExportService, dump_yaml


LOGGER = logging.getLogger("qzone-json")


class QzoneRequestHandler(BaseHTTPRequestHandler):
    server_version = "QzoneJSON/1.0"

    @property
    def service(self) -> ExportService:
        return self.server.export_service  # type: ignore[attr-defined,no-any-return]

    def _send_json(self, value: Any, status: int = 200, *, cache: str | None = None) -> None:
        payload = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        self._send_payload(payload, "application/json; charset=utf-8", status, cache=cache)

    def _send_yaml(
        self, value: list[dict[str, Any]], status: int = 200, *, cache: str | None = None
    ) -> None:
        payload = dump_yaml(value).encode("utf-8")
        self._send_payload(payload, "application/yaml; charset=utf-8", status, cache=cache)

    def _send_payload(
        self, payload: bytes, content_type: str, status: int, *, cache: str | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", self.service.config.cors_origin)
        self.send_header("Cache-Control", "no-cache")
        if cache:
            self.send_header("X-Qzone-Cache", cache)
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", self.service.config.cors_origin)
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/healthz":
            self._send_json(
                {
                    "ok": self.service.last_error is None,
                    "last_refresh": self.service.last_refresh,
                    "last_error": self.service.last_error,
                    "picgo_enabled": self.service.config.picgo_enabled,
                }
            )
            return
        yaml_response = parsed.path in {"/qzone.yml", "/qzone.yaml"}
        if parsed.path not in {"/", "/qzone.json", "/qzone.yml", "/qzone.yaml"}:
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return

        force = parse_qs(parsed.query).get("refresh", ["0"])[0].lower() in {
            "1",
            "true",
            "yes",
        }
        requested_format = parse_qs(parsed.query).get(
            "content", [self.service.config.content_format]
        )[0]
        try:
            content_format = normalize_content_format(requested_format)
            posts, from_cache = self.service.get(
                force=force, content_format=content_format
            )
            cache = "hit" if from_cache else "refreshed"
            if yaml_response:
                self._send_yaml(posts, cache=cache)
            else:
                self._send_json(posts, cache=cache)
        except LoginRequired as exc:
            self._send_json(
                {"error": str(exc), "hint": "请在终端运行 python qzone_server.py login"},
                HTTPStatus.UNAUTHORIZED,
            )
        except QzoneError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            LOGGER.exception("HTTP 请求触发抓取失败")
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def log_message(self, fmt: str, *args: Any) -> None:
        LOGGER.info("%s - %s", self.address_string(), fmt % args)


def serve(config: AppConfig, *, headed: bool = False, lazy: bool = False) -> None:
    if not config.storage_state_file.exists():
        asyncio.run(login(config))

    service = ExportService(config, headed=headed)
    if not lazy:
        try:
            posts, _ = service.get(force=True)
            LOGGER.info("启动时已刷新 %s 条说说", len(posts))
        except LoginRequired:
            LOGGER.info("登录状态不可用，重新打开扫码登录")
            asyncio.run(login(config))
            posts, _ = service.get(force=True)
            LOGGER.info("登录后已刷新 %s 条说说", len(posts))

    httpd = ThreadingHTTPServer((config.host, config.port), QzoneRequestHandler)
    httpd.export_service = service  # type: ignore[attr-defined]
    print(f"JSON 服务已启动：http://{config.host}:{config.port}/qzone.json")
    print(f"YAML 服务已启动：http://{config.host}:{config.port}/qzone.yml")
    print(f"HTML 正文：http://{config.host}:{config.port}/qzone.json?content=html")
    print(f"强制刷新：http://{config.host}:{config.port}/qzone.json?refresh=1")
    print("按 Ctrl+C 停止。")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务……")
    finally:
        httpd.server_close()
