from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Iterable


def normalize_url(url: str | None) -> str:
    if not url:
        return ""
    url = html.unescape(url.strip())
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url[len("http://") :]
    return url


class _MarkdownParser(HTMLParser):
    """面向 QQ 空间正文的小型 HTML -> Markdown 转换器。"""

    BLOCK_TAGS = {"div", "p", "section", "article", "blockquote", "ul", "ol", "li", "pre"}
    IGNORE_TAGS = {"script", "style", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str | None] = []
        self.ignore_depth = 0

    def _newline(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_dict = dict(attrs)
        if tag in self.IGNORE_TAGS:
            self.ignore_depth += 1
            return
        if self.ignore_depth:
            return
        if tag == "br":
            self._newline()
        elif tag in self.BLOCK_TAGS:
            self._newline()
            if tag == "li":
                self.parts.append("- ")
            elif tag == "blockquote":
                self.parts.append("> ")
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag in {"del", "s", "strike"}:
            self.parts.append("~~")
        elif tag == "code":
            self.parts.append("`")
        elif tag == "a":
            href = normalize_url(attrs_dict.get("href"))
            if href and not href.lower().startswith("javascript:"):
                self.parts.append("[")
                self.links.append(href)
            else:
                self.links.append(None)
        elif tag == "img":
            src = normalize_url(attrs_dict.get("data-src") or attrs_dict.get("src"))
            alt = (attrs_dict.get("alt") or attrs_dict.get("title") or "").strip()
            if src and not re.search(r"(?:loading|spacer|blank)\.(?:gif|png)", src, re.I):
                self.parts.append(f"![{alt}]({src})")
            elif alt:
                self.parts.append(alt)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.IGNORE_TAGS:
            self.ignore_depth = max(0, self.ignore_depth - 1)
            return
        if self.ignore_depth:
            return
        if tag == "a":
            href = self.links.pop() if self.links else None
            if href:
                self.parts.append(f"]({href})")
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag in {"del", "s", "strike"}:
            self.parts.append("~~")
        elif tag == "code":
            self.parts.append("`")
        elif tag in self.BLOCK_TAGS:
            self._newline()

    def handle_data(self, data: str) -> None:
        if not self.ignore_depth:
            self.parts.append(data.replace("\xa0", " "))

    def markdown(self) -> str:
        value = "".join(self.parts)
        value = value.replace("\r\n", "\n").replace("\r", "\n")
        value = re.sub(r"[ \t]+\n", "\n", value)
        value = re.sub(r"\n[ \t]+", "\n", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
        value = re.sub(r"(^|\n)展开全文(?=\n|$)", r"\1", value)
        return value.strip()


def html_to_markdown(fragment: str, images: Iterable[str] = ()) -> str:
    parser = _MarkdownParser()
    parser.feed(fragment or "")
    parser.close()
    result = parser.markdown()

    image_lines: list[str] = []
    seen: set[str] = set(re.findall(r"!\[[^]]*]\(([^)]+)\)", result))
    for raw_url in images:
        url = normalize_url(raw_url)
        if url and url not in seen:
            seen.add(url)
            image_lines.append(f"![]({url})")
    if image_lines:
        result = "\n\n".join(part for part in (result, "\n\n".join(image_lines)) if part)
    return result.strip()
