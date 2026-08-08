from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from .config import AccountConfig, AppConfig
from .errors import LoginRequired, QzoneError
from .markdown import html_to_markdown, normalize_url

try:
    from playwright.async_api import (
        Browser,
        BrowserContext,
        TimeoutError as PlaywrightTimeoutError,
        async_playwright,
    )
except ModuleNotFoundError:  # 允许尚未安装依赖时运行 --help 和纯函数单元测试。
    Browser = BrowserContext = Any  # type: ignore[misc,assignment]
    PlaywrightTimeoutError = TimeoutError
    async_playwright = None


LOGGER = logging.getLogger("qzone-json")
MOOD_LIST_API = (
    "https://user.qzone.qq.com/proxy/domain/taotao.qq.com/"
    "cgi-bin/emotion_cgi_msglist_v6"
)
PAGE_SIZE = 20


def _require_playwright() -> None:
    if async_playwright is None:
        raise QzoneError(
            "缺少 Playwright。请先运行：pip install -r requirements.txt，然后运行："
            "python -m playwright install chromium"
        )


async def _has_login_cookie(context: BrowserContext) -> bool:
    cookies = await context.cookies(["https://qzone.qq.com", "https://user.qzone.qq.com"])
    return any(
        cookie.get("name") in {"p_skey", "skey"} and bool(cookie.get("value"))
        for cookie in cookies
    )


def _gtk(cookie_value: str) -> int:
    """计算 QQ 空间 GET 请求使用的 g_tk。"""
    value = 5381
    for character in cookie_value:
        value += (value << 5) + ord(character)
    return value & 0x7FFFFFFF


async def _get_gtk(context: BrowserContext) -> int:
    cookies = await context.cookies(["https://user.qzone.qq.com", "https://qzone.qq.com"])
    values = {str(item.get("name")): str(item.get("value") or "") for item in cookies}
    cookie_value = values.get("p_skey") or values.get("skey")
    if not cookie_value:
        raise LoginRequired("没有可用的 QQ 登录状态，请先运行 login")
    return _gtk(cookie_value)


class BrowserSession:
    def __init__(self, config: AppConfig, *, headless: bool) -> None:
        self.config = config
        self.headless = headless
        self._playwright: Any = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None

    async def __aenter__(self) -> "BrowserSession":
        _require_playwright()
        self._playwright = await async_playwright().start()
        try:
            self.browser = await self._playwright.chromium.launch(headless=self.headless)
        except Exception as exc:
            await self._playwright.stop()
            raise QzoneError(
                "无法启动 Chromium。请运行：python -m playwright install chromium"
            ) from exc

        kwargs: dict[str, Any] = {
            "locale": "zh-CN",
            "timezone_id": self.config.timezone,
            "viewport": {"width": 1365, "height": 900},
        }
        if self.config.storage_state_file.exists():
            kwargs["storage_state"] = str(self.config.storage_state_file)
        try:
            self.context = await self.browser.new_context(**kwargs)
        except Exception as exc:
            await self.browser.close()
            await self._playwright.stop()
            raise QzoneError(
                f"无法读取登录状态 {self.config.storage_state_file}：{exc}"
            ) from exc
        self.context.set_default_timeout(self.config.page_timeout_ms)
        self.context.set_default_navigation_timeout(self.config.page_timeout_ms)
        return self

    async def save_state(self) -> None:
        if self.context is None:
            return
        path = self.config.storage_state_file
        path.parent.mkdir(parents=True, exist_ok=True)
        await self.context.storage_state(path=str(path))

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.context is not None:
            try:
                if await _has_login_cookie(self.context):
                    await self.save_state()
            except Exception:
                LOGGER.debug("保存登录状态失败", exc_info=True)
            await self.context.close()
        if self.browser is not None:
            await self.browser.close()
        if self._playwright is not None:
            await self._playwright.stop()


async def login(config: AppConfig) -> None:
    """打开可见浏览器，等待用户扫码登录并保存 Cookie/storage state。"""
    async with BrowserSession(config, headless=False) as session:
        assert session.context is not None
        page = await session.context.new_page()
        LOGGER.info("正在打开 QQ 空间登录页……")
        await page.goto("https://qzone.qq.com/", wait_until="domcontentloaded")
        print("\n请在打开的浏览器中扫码登录 QQ。登录成功后窗口会自动关闭。\n", flush=True)

        deadline = time.monotonic() + config.login_timeout_seconds
        while time.monotonic() < deadline:
            if await _has_login_cookie(session.context):
                target = config.accounts[0].uin
                try:
                    await page.goto(
                        f"https://user.qzone.qq.com/{target}/311",
                        wait_until="domcontentloaded",
                        timeout=config.page_timeout_ms,
                    )
                except PlaywrightTimeoutError:
                    # Cookie 已经写入即可保存；目标主页加载慢不影响后续重试。
                    pass
                await session.save_state()
                print(f"登录状态已保存到：{config.storage_state_file}")
                return
            await asyncio.sleep(1)
        raise LoginRequired(
            f"等待扫码登录超时（{config.login_timeout_seconds} 秒），请重新运行 login"
        )


def _parse_jsonp(value: str) -> dict[str, Any]:
    value = value.strip()
    if value.startswith("{"):
        payload = value
    else:
        start = value.find("(")
        end = value.rfind(")")
        if start < 0 or end <= start:
            raise QzoneError("QQ 空间返回了无法识别的列表格式")
        payload = value[start + 1 : end]
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise QzoneError("QQ 空间说说列表 JSON 解析失败") from exc
    if not isinstance(decoded, dict):
        raise QzoneError("QQ 空间说说列表不是 JSON 对象")
    return decoded


def _text_to_markdown(value: Any) -> str:
    text = html.unescape(str(value or ""))
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"\[em\]e(\d+)\[/em\]", r"[QQ表情 e\1]", text, flags=re.I)
    if re.search(r"</?(?:a|br|p|div|img|strong|em)\b", text, flags=re.I):
        text = html_to_markdown(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _quote_markdown(text: str) -> str:
    return "\n".join(">" if not line else f"> {line}" for line in text.splitlines())


def _extract_image_urls(items: Iterable[Any]) -> list[str]:
    urls: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = normalize_url(
            str(
                item.get("url1")
                or item.get("url2")
                or item.get("pic_id")
                or item.get("smallurl")
                or ""
            )
        )
        if url and url not in urls:
            urls.append(url)
    return urls


def _content_markdown(raw: dict[str, Any]) -> str:
    parts: list[str] = []
    own_content = _text_to_markdown(raw.get("content"))
    if own_content:
        parts.append(own_content)

    repost = raw.get("rt_con")
    repost_content = _text_to_markdown(repost.get("content") if isinstance(repost, dict) else "")
    if repost_content:
        repost_uin = str(raw.get("rt_uin") or "")
        repost_name = str(raw.get("rt_uinname") or repost_uin or "原作者").replace("]", "\\]")
        if repost_uin.isdigit():
            heading = f"转发自 [{repost_name}](https://user.qzone.qq.com/{repost_uin})"
        else:
            heading = f"转发自 {repost_name}"
        parts.append(_quote_markdown(f"{heading}\n\n{repost_content}"))

    image_items: list[Any] = []
    for field in ("pic", "rt_pic"):
        value = raw.get(field)
        if isinstance(value, list):
            image_items.extend(value)
    images = _extract_image_urls(image_items)
    if images:
        parts.append("\n\n".join(f"![]({url})" for url in images))

    return "\n\n".join(part for part in parts if part).strip()


def _build_api_post(
    raw: dict[str, Any], account: AccountConfig, timezone_name: str
) -> dict[str, Any]:
    timestamp = int(raw.get("created_time") or 0)
    date = datetime.fromtimestamp(timestamp, ZoneInfo(timezone_name)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    feed_key = str(raw.get("tid") or f"timestamp-{timestamp}")
    author = account.author or str(raw.get("name") or account.uin)
    avatar = account.avatar or f"https://q.qlogo.cn/headimg_dl?dst_uin={account.uin}&spec=100"
    return {
        "author": author,
        "avatar": normalize_url(avatar),
        "date": date,
        "content": _content_markdown(raw),
        "key": f"{account.uin}-{feed_key}",
        "tags": list(account.tags),
        "_timestamp": timestamp,
    }


async def _fetch_page(
    context: BrowserContext,
    account: AccountConfig,
    *,
    position: int,
    count: int,
    gtk: int,
) -> dict[str, Any]:
    params = {
        "uin": account.uin,
        "ftype": "0",
        "sort": "0",
        "pos": str(position),
        "num": str(count),
        "replynum": "100",
        "g_tk": str(gtk),
        "callback": "_preloadCallback",
        "code_version": "1",
        "format": "jsonp",
        "need_private_comment": "1",
    }
    response = await context.request.get(
        MOOD_LIST_API,
        params=params,
        headers={"Referer": f"https://user.qzone.qq.com/{account.uin}/311"},
        timeout=45_000,
    )
    if not response.ok:
        raise QzoneError(f"QQ {account.uin} 的列表请求失败：HTTP {response.status}")
    payload = _parse_jsonp(await response.text())
    code = int(payload.get("code") or 0)
    if code != 0:
        message = str(payload.get("message") or f"错误码 {code}")
        if code in {-3000, -10000}:
            raise LoginRequired(f"QQ 登录状态已经过期：{message}")
        raise QzoneError(f"无法读取 QQ {account.uin} 的说说：{message}")
    return payload


async def scrape_account(
    context: BrowserContext,
    config: AppConfig,
    account: AccountConfig,
    *,
    gtk: int,
) -> list[dict[str, Any]]:
    LOGGER.info("抓取 QQ %s 的说说列表", account.uin)
    collected: dict[str, dict[str, Any]] = {}
    position = 0

    for _ in range(config.max_load_more + 1):
        if config.max_posts_per_user:
            remaining = config.max_posts_per_user - len(collected)
            if remaining <= 0:
                break
            count = min(PAGE_SIZE, remaining)
        else:
            count = PAGE_SIZE

        payload = await _fetch_page(
            context, account, position=position, count=count, gtk=gtk
        )
        raw_items = payload.get("msglist")
        if not isinstance(raw_items, list) or not raw_items:
            break

        for raw in raw_items:
            if not isinstance(raw, dict) or not raw.get("tid") or not raw.get("created_time"):
                continue
            post = _build_api_post(raw, account, config.timezone)
            collected[post["key"]] = post

        LOGGER.info("QQ %s：已读取 %s 条", account.uin, len(collected))
        position += len(raw_items)
        if len(raw_items) < count:
            break
        await asyncio.sleep(0.25)

    posts = list(collected.values())
    posts.sort(key=lambda item: item["_timestamp"], reverse=True)
    if config.max_posts_per_user:
        posts = posts[: config.max_posts_per_user]
    return posts


async def scrape_all(config: AppConfig, *, headed: bool = False) -> list[dict[str, Any]]:
    async with BrowserSession(config, headless=not headed and config.headless) as session:
        assert session.context is not None
        if not await _has_login_cookie(session.context):
            raise LoginRequired("没有可用的 QQ 登录状态，请先运行 login")
        gtk = await _get_gtk(session.context)

        posts: list[dict[str, Any]] = []
        for account in config.accounts:
            posts.extend(
                await scrape_account(session.context, config, account, gtk=gtk)
            )
        await session.save_state()

    posts.sort(key=lambda item: (item["_timestamp"], item["key"]), reverse=True)
    for post in posts:
        post.pop("_timestamp", None)
    return posts
