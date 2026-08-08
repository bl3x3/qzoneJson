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

    def test_rejects_unknown_format(self) -> None:
        with self.assertRaises(QzoneError):
            format_posts([], "text")


if __name__ == "__main__":
    unittest.main()
