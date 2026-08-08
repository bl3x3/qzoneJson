import json
import tempfile
import unittest
from pathlib import Path

from qzone_json.config import AccountConfig, load_config
from qzone_json.markdown import html_to_markdown, normalize_url
from qzone_json.scraper import _build_api_post, _gtk, _parse_jsonp


class MarkdownTests(unittest.TestCase):
    def test_links_formatting_and_images(self) -> None:
        result = html_to_markdown(
            '<div>Hello <strong>QQ</strong><br><a href="//example.com/x">link</a></div>',
            ["http://example.com/a.jpg", "http://example.com/a.jpg"],
        )
        self.assertIn("Hello **QQ**", result)
        self.assertIn("[link](https://example.com/x)", result)
        self.assertEqual(result.count("![](https://example.com/a.jpg)"), 1)

    def test_normalize_url(self) -> None:
        self.assertEqual(normalize_url("//qlogo.qq.com/a"), "https://qlogo.qq.com/a")
        self.assertEqual(normalize_url("http://qlogo.qq.com/a"), "https://qlogo.qq.com/a")


class ConfigTests(unittest.TestCase):
    def test_multiple_accounts_and_relative_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / "config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "accounts": ["3131421042", {"uin": "123456789", "tags": ["朋友"]}],
                        "storage_state_file": "secret/state.json",
                        "yaml_output_file": "output/qzone.yml",
                        "canonical_cache_file": "cache/posts.json",
                        "content_format": "html",
                        "picgo_enabled": True,
                        "picgo_server_url": "http://127.0.0.1:36677",
                        "picgo_failure_mode": "error",
                        "picgo_cache_file": "cache/picgo.json",
                    }
                ),
                encoding="utf-8",
            )
            config = load_config(config_path)
            self.assertEqual([item.uin for item in config.accounts], ["3131421042", "123456789"])
            self.assertEqual(config.accounts[1].tags, ("朋友",))
            self.assertEqual(config.storage_state_file, root / "secret" / "state.json")
            self.assertEqual(config.yaml_output_file, root / "output" / "qzone.yml")
            self.assertEqual(config.canonical_cache_file, root / "cache" / "posts.json")
            self.assertEqual(config.content_format, "html")
            self.assertTrue(config.picgo_enabled)
            self.assertEqual(config.picgo_failure_mode, "error")
            self.assertEqual(config.picgo_cache_file, root / "cache" / "picgo.json")


class PostTests(unittest.TestCase):
    def test_post_shape(self) -> None:
        post = _build_api_post(
            {
                "tid": "abc",
                "created_time": 1718984006,
                "name": "Butterfly",
                "content": "hello",
                "pic": [],
            },
            AccountConfig("3131421042", ("tag",)),
            "Asia/Shanghai",
        )
        self.assertEqual(
            set(post), {"author", "avatar", "date", "content", "key", "tags", "_timestamp"}
        )
        self.assertEqual(post["key"], "3131421042-abc")
        self.assertEqual(post["tags"], ["tag"])

    def test_jsonp_and_gtk(self) -> None:
        self.assertEqual(_parse_jsonp('_preloadCallback({"code":0,"msglist":[]});')["code"], 0)
        self.assertEqual(_gtk("test"), 2090756197)


if __name__ == "__main__":
    unittest.main()
