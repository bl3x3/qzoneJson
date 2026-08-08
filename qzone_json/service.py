from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from .config import AppConfig
from .scraper import scrape_all


LOGGER = logging.getLogger("qzone-json")


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def export_once(config: AppConfig, *, headed: bool = False) -> list[dict[str, Any]]:
    posts = asyncio.run(scrape_all(config, headed=headed))
    write_json_atomic(config.output_file, posts)
    return posts


class ExportService:
    def __init__(self, config: AppConfig, *, headed: bool = False) -> None:
        self.config = config
        self.headed = headed
        self.lock = threading.Lock()
        self.last_error: str | None = None
        self.last_refresh: float | None = None

    def _read_cache(self) -> list[dict[str, Any]] | None:
        path = self.config.output_file
        if not path.exists():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            return value if isinstance(value, list) else None
        except (OSError, json.JSONDecodeError):
            return None

    def cache_is_fresh(self) -> bool:
        path = self.config.output_file
        return path.exists() and (
            time.time() - path.stat().st_mtime <= self.config.cache_ttl_seconds
        )

    def get(self, *, force: bool = False) -> tuple[list[dict[str, Any]], bool]:
        with self.lock:
            cached = self._read_cache()
            if cached is not None and not force and self.cache_is_fresh():
                return cached, True
            try:
                posts = asyncio.run(scrape_all(self.config, headed=self.headed))
                write_json_atomic(self.config.output_file, posts)
                self.last_refresh = time.time()
                self.last_error = None
                return posts, False
            except Exception as exc:
                self.last_error = str(exc)
                if cached is not None and not force:
                    LOGGER.warning("刷新失败，返回旧缓存：%s", exc)
                    return cached, True
                raise
