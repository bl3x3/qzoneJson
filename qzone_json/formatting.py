from __future__ import annotations

import re
from typing import Any
from xml.etree import ElementTree

from .errors import QzoneError

try:
    import markdown as markdown_library
    from markdown.extensions import Extension
    from markdown.inlinepatterns import InlineProcessor
except ModuleNotFoundError:  # Markdown 输出不依赖这个可选导入。
    markdown_library = None


CONTENT_FORMATS = {"markdown", "html"}


if markdown_library is not None:
    class _StrikeInlineProcessor(InlineProcessor):
        def handleMatch(
            self, match: re.Match[str], data: str
        ) -> tuple[ElementTree.Element, int, int]:
            element = ElementTree.Element("del")
            element.text = match.group(1)
            return element, match.start(0), match.end(0)


    class _QzoneMarkdownExtension(Extension):
        def extendMarkdown(self, md: Any) -> None:
            md.inlinePatterns.register(
                _StrikeInlineProcessor(r"(?<!~)~~(.+?)~~(?!~)"),
                "qzone-strikethrough",
                175,
            )


def normalize_content_format(value: str) -> str:
    content_format = str(value).strip().lower()
    if content_format not in CONTENT_FORMATS:
        raise QzoneError("content_format 只能是 markdown 或 html")
    return content_format


def markdown_to_html(value: str) -> str:
    if markdown_library is None:
        raise QzoneError("缺少 Markdown 库，请运行：pip install -r requirements.txt")
    # 抓取器生成的 Markdown 不包含原生 HTML；将用户正文中的标签起始符转义，
    # 防止调用方把返回片段插入页面时意外执行脚本。
    safe_value = re.sub(r"<(?=[A-Za-z!/])", "&lt;", value)
    return markdown_library.markdown(
        safe_value,
        extensions=["extra", "sane_lists", "nl2br", _QzoneMarkdownExtension()],
        output_format="html5",
    ).strip()


def format_posts(
    posts: list[dict[str, Any]], content_format: str
) -> list[dict[str, Any]]:
    content_format = normalize_content_format(content_format)
    result: list[dict[str, Any]] = []
    for post in posts:
        item = dict(post)
        markdown_content = str(item.get("content") or "")
        item["content"] = (
            markdown_to_html(markdown_content)
            if content_format == "html"
            else markdown_content
        )
        result.append(item)
    return result
