from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

from .errors import QzoneError
from .formatting import normalize_content_format


PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_DIR / "config.json"


@dataclass(frozen=True)
class AccountConfig:
    uin: str
    tags: tuple[str, ...] = ()
    author: str | None = None
    avatar: str | None = None


@dataclass(frozen=True)
class AppConfig:
    accounts: tuple[AccountConfig, ...]
    host: str = "127.0.0.1"
    port: int = 8787
    timezone: str = "Asia/Shanghai"
    cache_ttl_seconds: int = 300
    max_posts_per_user: int = 100
    max_load_more: int = 100
    page_timeout_ms: int = 45_000
    login_timeout_seconds: int = 300
    headless: bool = True
    cors_origin: str = "*"
    content_format: str = "markdown"
    picgo_enabled: bool = False
    picgo_server_url: str = "http://127.0.0.1:36677"
    picgo_secret: str | None = field(default=None, repr=False)
    picgo_failure_mode: str = "keep_original"
    picgo_timeout_seconds: int = 120
    picgo_batch_size: int = 10
    picgo_download_workers: int = 4
    picgo_max_image_bytes: int = 25 * 1024 * 1024
    picgo_upload_avatars: bool = True
    storage_state_file: Path = field(
        default_factory=lambda: PROJECT_DIR / "data" / "storage_state.json"
    )
    output_file: Path = field(default_factory=lambda: PROJECT_DIR / "data" / "qzone.json")
    yaml_output_file: Path = field(default_factory=lambda: PROJECT_DIR / "data" / "qzone.yml")
    canonical_cache_file: Path = field(
        default_factory=lambda: PROJECT_DIR / "data" / "qzone.cache.json"
    )
    picgo_cache_file: Path = field(
        default_factory=lambda: PROJECT_DIR / "data" / "picgo-images.json"
    )


def _absolute_path(value: str | Path, base_dir: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base_dir / path).resolve()


def _parse_accounts(raw_accounts: Iterable[Any]) -> tuple[AccountConfig, ...]:
    accounts: list[AccountConfig] = []
    seen: set[str] = set()
    for raw in raw_accounts:
        if isinstance(raw, (str, int)):
            raw = {"uin": str(raw)}
        if not isinstance(raw, dict):
            raise QzoneError("accounts 中的每一项必须是 QQ 号或对象")

        uin = str(raw.get("uin", "")).strip()
        if not re.fullmatch(r"\d{5,12}", uin):
            raise QzoneError(f"无效 QQ 号：{uin!r}")
        if uin in seen:
            continue
        seen.add(uin)

        tags_raw = raw.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(tag, str) for tag in tags_raw):
            raise QzoneError(f"QQ {uin} 的 tags 必须是字符串数组")
        accounts.append(
            AccountConfig(
                uin=uin,
                tags=tuple(tag.strip() for tag in tags_raw if tag.strip()),
                author=str(raw["author"]).strip() if raw.get("author") else None,
                avatar=str(raw["avatar"]).strip() if raw.get("avatar") else None,
            )
        )
    if not accounts:
        raise QzoneError("配置中至少需要一个 QQ 号")
    return tuple(accounts)


def load_config(path: Path) -> AppConfig:
    path = path.resolve()
    if not path.exists():
        raise QzoneError(f"配置文件不存在：{path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise QzoneError(f"无法读取配置文件 {path}：{exc}") from exc
    if not isinstance(raw, dict):
        raise QzoneError("配置文件顶层必须是 JSON 对象")

    raw_accounts = raw.get("accounts", raw.get("qq_numbers", []))
    if not isinstance(raw_accounts, list):
        raise QzoneError("accounts 必须是数组")

    timezone_name = str(raw.get("timezone", "Asia/Shanghai"))
    try:
        ZoneInfo(timezone_name)
    except Exception as exc:
        raise QzoneError(f"无效时区：{timezone_name}") from exc

    base_dir = path.parent
    port = int(raw.get("port", 8787))
    if not 1 <= port <= 65535:
        raise QzoneError("port 必须在 1 到 65535 之间")

    picgo_server_url = str(
        raw.get("picgo_server_url", "http://127.0.0.1:36677")
    ).rstrip("/")
    parsed_picgo_url = urlsplit(picgo_server_url)
    if parsed_picgo_url.scheme not in {"http", "https"} or not parsed_picgo_url.netloc:
        raise QzoneError("picgo_server_url 必须是有效的 HTTP(S) 地址")
    picgo_failure_mode = str(
        raw.get("picgo_failure_mode", "keep_original")
    ).strip().lower()
    if picgo_failure_mode not in {"keep_original", "error"}:
        raise QzoneError("picgo_failure_mode 只能是 keep_original 或 error")
    configured_secret = str(raw.get("picgo_secret") or "").strip()
    picgo_secret = configured_secret or os.environ.get("PICGO_SERVER_SECRET") or None

    return AppConfig(
        accounts=_parse_accounts(raw_accounts),
        host=str(raw.get("host", "127.0.0.1")),
        port=port,
        timezone=timezone_name,
        cache_ttl_seconds=max(0, int(raw.get("cache_ttl_seconds", 300))),
        max_posts_per_user=max(0, int(raw.get("max_posts_per_user", 100))),
        max_load_more=max(1, int(raw.get("max_load_more", 100))),
        page_timeout_ms=max(5_000, int(raw.get("page_timeout_ms", 45_000))),
        login_timeout_seconds=max(30, int(raw.get("login_timeout_seconds", 300))),
        headless=bool(raw.get("headless", True)),
        cors_origin=str(raw.get("cors_origin", "*")),
        content_format=normalize_content_format(raw.get("content_format", "markdown")),
        picgo_enabled=bool(raw.get("picgo_enabled", False)),
        picgo_server_url=picgo_server_url,
        picgo_secret=picgo_secret,
        picgo_failure_mode=picgo_failure_mode,
        picgo_timeout_seconds=max(1, int(raw.get("picgo_timeout_seconds", 120))),
        picgo_batch_size=max(1, int(raw.get("picgo_batch_size", 10))),
        picgo_download_workers=min(
            16, max(1, int(raw.get("picgo_download_workers", 4)))
        ),
        picgo_max_image_bytes=max(
            1024, int(raw.get("picgo_max_image_bytes", 25 * 1024 * 1024))
        ),
        picgo_upload_avatars=bool(raw.get("picgo_upload_avatars", True)),
        storage_state_file=_absolute_path(
            raw.get("storage_state_file", "data/storage_state.json"), base_dir
        ),
        output_file=_absolute_path(raw.get("output_file", "data/qzone.json"), base_dir),
        yaml_output_file=_absolute_path(
            raw.get("yaml_output_file", "data/qzone.yml"), base_dir
        ),
        canonical_cache_file=_absolute_path(
            raw.get("canonical_cache_file", "data/qzone.cache.json"), base_dir
        ),
        picgo_cache_file=_absolute_path(
            raw.get("picgo_cache_file", "data/picgo-images.json"), base_dir
        ),
    )
