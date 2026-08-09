from __future__ import annotations

import html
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
_MARKDOWN_IMAGE = r"!\[[^\]\r\n]*\]\([^\)\r\n]+\)"
_GALLERY_BLOCK_RE = re.compile(
    rf"(?m)^(?P<block>{_MARKDOWN_IMAGE}(?:\r?\n(?:[ \t]*\r?\n)?{_MARKDOWN_IMAGE})*)[ \t]*$"
)
_IMAGE_DETAILS_RE = re.compile(r"!\[([^\]\r\n]*)\]\(([^\)\r\n]+)\)")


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


def _gallery_shape(image_count: int) -> tuple[int, int]:
    if image_count <= 1:
        columns = 1
    elif image_count in {2, 3}:
        columns = image_count
    elif image_count == 4:
        columns = 2
    else:
        columns = 3
    rows = (image_count + columns - 1) // columns
    return rows, columns


def _gallery_html(images: list[tuple[str, str]]) -> str:
    rows, columns = _gallery_shape(len(images))
    layout = f"{rows}x{columns}"
    grid_family = " qzone-image-grid--3xn" if len(images) >= 5 else ""
    grid_descriptor = f"{columns}x{rows}"
    container_style = (
        "display:grid;"
        f"grid-template-columns:repeat({columns},minmax(0,1fr));"
        "gap:4px;width:100%;max-width:520px;margin:8px 0;"
    )
    items: list[str] = []
    for index, (alt, url) in enumerate(images, start=1):
        safe_url = html.escape(url.strip(), quote=True)
        safe_alt = html.escape(alt.strip() or f"说说图片 {index}", quote=True)
        if len(images) == 1:
            link_style = "display:block;overflow:hidden;border-radius:4px;"
            image_style = (
                "display:block;max-width:100%;width:auto;height:auto;"
                "max-height:520px;object-fit:contain;"
            )
        else:
            link_style = (
                "display:block;overflow:hidden;border-radius:4px;"
                "aspect-ratio:1 / 1;background:#f2f2f2;"
            )
            image_style = (
                "display:block;width:100%;height:100%;object-fit:cover;"
            )
        items.append(
            f'  <a class="qzone-image-grid__item" href="{safe_url}" '
            f'target="_blank" rel="noopener noreferrer" style="{link_style}">\n'
            f'    <img src="{safe_url}" alt="{safe_alt}" loading="lazy" '
            f'decoding="async" style="{image_style}">\n'
            "  </a>"
        )
    return (
        f'<div class="qzone-image-grid qzone-image-grid--{layout}{grid_family}" '
        f'data-layout="{layout}" data-grid="{grid_descriptor}" '
        f'data-columns="{columns}" data-rows="{rows}" data-count="{len(images)}" '
        f'style="{container_style}">\n'
        + "\n".join(items)
        + "\n</div>"
    )


def _render_galleries(markdown_content: str, content_format: str) -> str:
    galleries: list[tuple[str, str]] = []

    def replace_gallery(match: re.Match[str]) -> str:
        images = _IMAGE_DETAILS_RE.findall(match.group("block"))
        gallery = _gallery_html(images)
        if content_format == "markdown":
            return gallery
        token = f"QZONEGALLERYPLACEHOLDER{len(galleries)}END"
        galleries.append((token, gallery))
        return token

    protected = _GALLERY_BLOCK_RE.sub(replace_gallery, markdown_content)
    if content_format == "markdown":
        return protected

    rendered = markdown_to_html(protected)
    for token, gallery in galleries:
        rendered = rendered.replace(f"<p>{token}</p>", gallery)
        rendered = rendered.replace(token, gallery)
    return rendered


def format_posts(
    posts: list[dict[str, Any]], content_format: str
) -> list[dict[str, Any]]:
    content_format = normalize_content_format(content_format)
    result: list[dict[str, Any]] = []
    for post in posts:
        item = dict(post)
        markdown_content = str(item.get("content") or "")
        item["content"] = _render_galleries(markdown_content, content_format)
        result.append(item)
    return result
