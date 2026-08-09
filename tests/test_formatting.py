import unittest

from qzone_json.errors import QzoneError
from qzone_json.formatting import format_posts, markdown_to_html


class FormattingTests(unittest.TestCase):
    def test_markdown_to_html(self) -> None:
        value = (
            "Hello **world**.\nnext ~~deleted~~\n\n"
            "![](https://example.com/a.png)\n\n<script>alert(1)</script>"
        )
        result = markdown_to_html(value)
        self.assertIn("<strong>world</strong>", result)
        self.assertIn("<br>", result)
        self.assertIn("<del>deleted</del>", result)
        self.assertIn('<img alt="" src="https://example.com/a.png">', result)
        self.assertNotIn("<script>", result)
        self.assertIn("&lt;script&gt;", result)

    def test_format_posts_does_not_mutate_canonical_data(self) -> None:
        posts = [{"content": "**bold**", "key": "1"}]
        html_posts = format_posts(posts, "html")
        self.assertEqual(posts[0]["content"], "**bold**")
        self.assertEqual(html_posts[0]["content"], "<p><strong>bold</strong></p>")

    def test_qzone_image_grid_layouts_in_markdown_and_html(self) -> None:
        cases = {
            1: "1x1",
            2: "1x2",
            3: "1x3",
            4: "2x2",
            5: "2x3",
            6: "2x3",
            7: "3x3",
            8: "3x3",
            9: "3x3",
            10: "4x3",
            12: "4x3",
            20: "7x3",
        }
        for count, layout in cases.items():
            with self.subTest(count=count):
                images = "\n\n".join(
                    f"![image {index}](https://example.com/{index}.jpg)"
                    for index in range(count)
                )
                posts = [{"content": f"正文 **加粗**\n\n{images}"}]
                markdown_content = format_posts(posts, "markdown")[0]["content"]
                html_content = format_posts(posts, "html")[0]["content"]

                for content in (markdown_content, html_content):
                    self.assertIn(f'data-layout="{layout}"', content)
                    self.assertIn(f'data-count="{count}"', content)
                    self.assertEqual(content.count("<img "), count)
                    self.assertEqual(content.count('class="qzone-image-grid__item"'), count)
                    self.assertNotIn("![image", content)
                self.assertIn("正文 **加粗**", markdown_content)
                self.assertIn("<strong>加粗</strong>", html_content)
                self.assertNotIn("&lt;div", html_content)
                if count >= 5:
                    self.assertIn("qzone-image-grid--3xn", markdown_content)
                    self.assertIn('data-columns="3"', markdown_content)
                    expected_rows = (count + 2) // 3
                    self.assertIn(f'data-grid="3x{expected_rows}"', markdown_content)

    def test_rejects_unknown_format(self) -> None:
        with self.assertRaises(QzoneError):
            format_posts([], "text")


if __name__ == "__main__":
    unittest.main()
