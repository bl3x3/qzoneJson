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
from .errors import QzoneError
from .formatting import format_posts, normalize_content_format
from .picgo import rehost_posts
from .scraper import scrape_all

try:
    import yaml
except ModuleNotFoundError:  # 允许 --help 给出正常提示。
    yaml = None


LOGGER = logging.getLogger("qzone-json")


class _LiteralString(str):
    pass


if yaml is not None:
    class _QzoneDumper(yaml.SafeDumper):
        pass


    def _represent_literal(dumper: Any, value: _LiteralString) -> Any:
        # PyYAML 会按原内容是否含末尾换行选择 `|`/`|-`，避免改变正文。
        return dumper.represent_scalar("tag:yaml.org,2002:str", str(value), style="|")


    _QzoneDumper.add_representer(_LiteralString, _represent_literal)


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def dump_yaml(posts: list[dict[str, Any]]) -> str:
    if yaml is None:
        raise QzoneError("缺少 PyYAML，请运行：pip install -r requirements.txt")
    prepared: list[dict[str, Any]] = []
    for post in posts:
        item = {
            "author": post.get("author", ""),
            "avatar": post.get("avatar", ""),
            "date": post.get("date", ""),
            "key": post.get("key", ""),
            "content": _LiteralString(str(post.get("content") or "")),
            "tags": post.get("tags", []),
        }
        prepared.append(item)
    return yaml.dump(
        prepared,
        Dumper=_QzoneDumper,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=4096,
    )


def write_yaml_atomic(path: Path, posts: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(dump_yaml(posts), encoding="utf-8")
    os.replace(temporary, path)


def write_outputs(config: AppConfig, posts: list[dict[str, Any]]) -> None:
    write_json_atomic(config.output_file, posts)
    write_yaml_atomic(config.yaml_output_file, posts)


def export_once(config: AppConfig, *, headed: bool = False) -> list[dict[str, Any]]:
    canonical_posts = asyncio.run(scrape_all(config, headed=headed))
    canonical_posts = rehost_posts(config, canonical_posts)
    write_json_atomic(config.canonical_cache_file, canonical_posts)
    posts = format_posts(canonical_posts, config.content_format)
    write_outputs(config, posts)
    return posts


class ExportService:
    def __init__(self, config: AppConfig, *, headed: bool = False) -> None:
        self.config = config
        self.headed = headed
        self.lock = threading.Lock()
        self.last_error: str | None = None
        self.last_refresh: float | None = None

    def _read_cache(self) -> list[dict[str, Any]] | None:
        path = self.config.canonical_cache_file
        legacy_cache = False
        if not path.exists():
            path = self.config.output_file
            legacy_cache = True
            if not path.exists():
                return None
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(value, list):
                return None
            if legacy_cache:
                write_json_atomic(self.config.canonical_cache_file, value)
            return value
        except (OSError, json.JSONDecodeError):
            return None

    def cache_is_fresh(self) -> bool:
        path = self.config.canonical_cache_file
        return path.exists() and (
            time.time() - path.stat().st_mtime <= self.config.cache_ttl_seconds
        )

    def get(
        self, *, force: bool = False, content_format: str | None = None
    ) -> tuple[list[dict[str, Any]], bool]:
        selected_format = normalize_content_format(
            content_format or self.config.content_format
        )
        with self.lock:
            cached = self._read_cache()
            if cached is not None and not force and self.cache_is_fresh():
                prepared = rehost_posts(self.config, cached)
                if prepared != cached:
                    write_json_atomic(self.config.canonical_cache_file, prepared)
                cached = prepared
                configured_posts = format_posts(cached, self.config.content_format)
                write_outputs(self.config, configured_posts)
                return format_posts(cached, selected_format), True
            try:
                canonical_posts = asyncio.run(
                    scrape_all(self.config, headed=self.headed)
                )
                canonical_posts = rehost_posts(self.config, canonical_posts)
                write_json_atomic(self.config.canonical_cache_file, canonical_posts)
                configured_posts = format_posts(
                    canonical_posts, self.config.content_format
                )
                write_outputs(self.config, configured_posts)
                self.last_refresh = time.time()
                self.last_error = None
                return format_posts(canonical_posts, selected_format), False
            except Exception as exc:
                self.last_error = str(exc)
                if cached is not None and not force:
                    LOGGER.warning("刷新失败，返回旧缓存：%s", exc)
                    prepared = rehost_posts(self.config, cached)
                    if prepared != cached:
                        write_json_atomic(self.config.canonical_cache_file, prepared)
                        write_outputs(
                            self.config,
                            format_posts(prepared, self.config.content_format),
                        )
                    cached = prepared
                    return format_posts(cached, selected_format), True
                raise
