from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import os
import re
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .config import AppConfig
from .errors import QzoneError


LOGGER = logging.getLogger("qzone-json")
MARKDOWN_IMAGE_RE = re.compile(r"(!\[[^\]]*\]\()([^)]+)(\))")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0 Safari/537.36"
)


class PicGoError(QzoneError):
    """下载图片或调用 PicGo 失败。"""


def extract_markdown_image_urls(content: str) -> list[str]:
    urls: list[str] = []
    for match in MARKDOWN_IMAGE_RE.finditer(content):
        url = match.group(2).strip()
        if url and url not in urls:
            urls.append(url)
    return urls


def rewrite_posts(
    posts: list[dict[str, Any]], mapping: dict[str, str], *, upload_avatars: bool
) -> list[dict[str, Any]]:
    rewritten: list[dict[str, Any]] = []
    for post in posts:
        item = dict(post)
        if upload_avatars:
            avatar = str(item.get("avatar") or "")
            item["avatar"] = mapping.get(avatar, avatar)

        content = str(item.get("content") or "")

        def replace_image(match: re.Match[str]) -> str:
            original = match.group(2).strip()
            return f"{match.group(1)}{mapping.get(original, original)}{match.group(3)}"

        item["content"] = MARKDOWN_IMAGE_RE.sub(replace_image, content)
        rewritten.append(item)
    return rewritten


def _load_mapping(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        LOGGER.warning("PicGo 映射缓存损坏，忽略：%s", path)
        return {}
    if isinstance(raw, dict) and isinstance(raw.get("images"), dict):
        raw = raw["images"]
    if not isinstance(raw, dict):
        return {}
    return {
        str(original): str(hosted)
        for original, hosted in raw.items()
        if isinstance(original, str)
        and isinstance(hosted, str)
        and hosted.startswith(("http://", "https://"))
    }


def _write_mapping(path: Path, mapping: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    payload = {"version": 1, "images": mapping}
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def _image_extension(url: str, content_type: str, data: bytes) -> str:
    suffix = Path(urlsplit(url).path).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    media_type = content_type.partition(";")[0].strip().lower()
    known_types = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/bmp": ".bmp",
        "image/svg+xml": ".svg",
        "image/avif": ".avif",
        "image/heic": ".heic",
    }
    if media_type in known_types:
        return known_types[media_type]
    guessed = mimetypes.guess_extension(media_type) if media_type else None
    if guessed:
        return ".jpg" if guessed == ".jpe" else guessed
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(data) >= 12 and data[0:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if b"<svg" in data[:512].lower():
        return ".svg"
    return ".img"


class PicGoClient:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.cookies = self._load_cookies()

    def _load_cookies(self) -> list[dict[str, Any]]:
        path = self.config.storage_state_file
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return []
        cookies = raw.get("cookies") if isinstance(raw, dict) else None
        return [item for item in cookies or [] if isinstance(item, dict)]

    def _cookie_header(self, url: str) -> str:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path or "/"
        now = time.time()
        values: list[str] = []
        for cookie in self.cookies:
            domain = str(cookie.get("domain") or "").lstrip(".").lower()
            cookie_path = str(cookie.get("path") or "/")
            try:
                expires = float(cookie.get("expires") or -1)
            except (TypeError, ValueError):
                expires = -1
            if not domain or not (host == domain or host.endswith("." + domain)):
                continue
            if not path.startswith(cookie_path):
                continue
            if expires > 0 and expires <= now:
                continue
            if cookie.get("secure") and parsed.scheme != "https":
                continue
            name = str(cookie.get("name") or "")
            value = str(cookie.get("value") or "")
            if name:
                values.append(f"{name}={value}")
        return "; ".join(values)

    def _download_one(self, url: str, directory: Path) -> Path:
        if urlsplit(url).scheme not in {"http", "https"}:
            raise PicGoError(f"不支持的图片地址：{url}")
        headers = {
            "User-Agent": USER_AGENT,
            "Referer": "https://user.qzone.qq.com/",
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        }
        cookie_header = self._cookie_header(url)
        if cookie_header:
            headers["Cookie"] = cookie_header
        request = Request(url, headers=headers)
        try:
            with urlopen(request, timeout=self.config.picgo_timeout_seconds) as response:
                content_type = response.headers.get("Content-Type", "")
                data = response.read(self.config.picgo_max_image_bytes + 1)
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise PicGoError(f"下载图片失败 {url}：{exc}") from exc
        if len(data) > self.config.picgo_max_image_bytes:
            raise PicGoError(
                f"图片超过 {self.config.picgo_max_image_bytes // 1024 // 1024} MiB：{url}"
            )
        if not data:
            raise PicGoError(f"下载到空图片：{url}")
        if content_type.lower().startswith("text/html"):
            raise PicGoError(f"图片地址返回了 HTML，可能需要重新登录：{url}")

        extension = _image_extension(url, content_type, data)
        filename = hashlib.sha256(url.encode("utf-8")).hexdigest() + extension
        path = directory / filename
        path.write_bytes(data)
        return path

    def _upload_paths(self, paths: list[Path]) -> list[str]:
        endpoint = self.config.picgo_server_url.rstrip("/")
        if not endpoint.endswith("/upload"):
            endpoint += "/upload"
        boundary = "----qzone-json-" + uuid.uuid4().hex
        chunks: list[bytes] = []
        for path in paths:
            filename = path.name.replace('"', "")
            content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            chunks.extend(
                [
                    f"--{boundary}\r\n".encode("ascii"),
                    (
                        'Content-Disposition: form-data; name="files"; '
                        f'filename="{filename}"\r\n'
                    ).encode("utf-8"),
                    f"Content-Type: {content_type}\r\n\r\n".encode("ascii"),
                    path.read_bytes(),
                    b"\r\n",
                ]
            )
        chunks.append(f"--{boundary}--\r\n".encode("ascii"))
        payload = b"".join(chunks)
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        if self.config.picgo_secret:
            headers["Authorization"] = f"Bearer {self.config.picgo_secret}"
        request = Request(endpoint, data=payload, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=self.config.picgo_timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8-sig"))
        except HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:500]
            except OSError:
                detail = str(exc)
            raise PicGoError(f"PicGo 返回 HTTP {exc.code}：{detail}") from exc
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise PicGoError(f"无法调用 PicGo {endpoint}：{exc}") from exc

        result = raw.get("result") if isinstance(raw, dict) else None
        if not isinstance(raw, dict) or raw.get("success") is not True:
            message = raw.get("message") if isinstance(raw, dict) else raw
            raise PicGoError(f"PicGo 上传失败：{message}")
        if not isinstance(result, list) or len(result) != len(paths):
            raise PicGoError(
                f"PicGo 返回的图片数量不一致：提交 {len(paths)}，返回 "
                f"{len(result) if isinstance(result, list) else 0}"
            )
        urls = [str(value) for value in result]
        if any(urlsplit(url).scheme not in {"http", "https"} for url in urls):
            raise PicGoError("PicGo 返回了无效的图片地址")
        return urls

    def _handle_failure(self, message: str, exc: Exception) -> None:
        if self.config.picgo_failure_mode == "error":
            if isinstance(exc, PicGoError):
                raise exc
            raise PicGoError(message) from exc
        LOGGER.warning("%s；保留原图片链接", message)

    def rehost(self, posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        mapping = _load_mapping(self.config.picgo_cache_file)
        ordered_urls: list[str] = []
        for post in posts:
            if self.config.picgo_upload_avatars:
                avatar = str(post.get("avatar") or "").strip()
                if avatar and avatar not in ordered_urls:
                    ordered_urls.append(avatar)
            for url in extract_markdown_image_urls(str(post.get("content") or "")):
                if url not in ordered_urls:
                    ordered_urls.append(url)

        hosted_urls = set(mapping.values())
        missing = [
            url for url in ordered_urls if url not in mapping and url not in hosted_urls
        ]
        if not missing:
            return rewrite_posts(
                posts, mapping, upload_avatars=self.config.picgo_upload_avatars
            )

        LOGGER.info("PicGo：需要转存 %s 张新图片", len(missing))
        with tempfile.TemporaryDirectory(prefix="qzone-picgo-") as directory_name:
            directory = Path(directory_name)
            downloaded: dict[str, Path] = {}
            with ThreadPoolExecutor(
                max_workers=self.config.picgo_download_workers
            ) as executor:
                futures = {
                    executor.submit(self._download_one, url, directory): url
                    for url in missing
                }
                for future in as_completed(futures):
                    url = futures[future]
                    try:
                        downloaded[url] = future.result()
                    except Exception as exc:
                        self._handle_failure(str(exc), exc)

            ready = [(url, downloaded[url]) for url in missing if url in downloaded]
            batch_size = self.config.picgo_batch_size
            for offset in range(0, len(ready), batch_size):
                batch = ready[offset : offset + batch_size]
                try:
                    uploaded = self._upload_paths([path for _, path in batch])
                except Exception as exc:
                    self._handle_failure(str(exc), exc)
                    continue
                mapping.update(
                    {original: hosted for (original, _), hosted in zip(batch, uploaded)}
                )
                _write_mapping(self.config.picgo_cache_file, mapping)
                LOGGER.info(
                    "PicGo：已上传 %s/%s 张", min(offset + len(batch), len(ready)), len(ready)
                )

        return rewrite_posts(
            posts, mapping, upload_avatars=self.config.picgo_upload_avatars
        )


def rehost_posts(
    config: AppConfig, posts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not config.picgo_enabled:
        return posts
    return PicGoClient(config).rehost(posts)
