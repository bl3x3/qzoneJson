import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

import yaml

from qzone_json.config import AccountConfig, AppConfig
from qzone_json.http_server import QzoneRequestHandler
from qzone_json.service import ExportService, dump_yaml, write_json_atomic


class HttpServerTests(unittest.TestCase):
    def test_returns_fresh_json_cache(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "qzone.json"
            expected = [
                {
                    "author": "A",
                    "avatar": "https://example.com/a.png",
                    "date": "2026-01-01 00:00:00",
                    "content": "hello",
                    "key": "10000-key",
                    "tags": ["作者A"],
                }
            ]
            write_json_atomic(output, expected)
            config = AppConfig(
                accounts=(AccountConfig("10000", ("作者A",)),),
                output_file=output,
                yaml_output_file=Path(directory) / "qzone.yml",
                storage_state_file=Path(directory) / "state.json",
                cache_ttl_seconds=3600,
            )
            service = ExportService(config)
            server = ThreadingHTTPServer(("127.0.0.1", 0), QzoneRequestHandler)
            server.export_service = service
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}/qzone.json", timeout=3
                ) as response:
                    self.assertEqual(json.load(response), expected)
                    self.assertEqual(response.headers["X-Qzone-Cache"], "hit")
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}/qzone.yml", timeout=3
                ) as response:
                    yaml_text = response.read().decode("utf-8")
                    self.assertEqual(yaml.safe_load(yaml_text), expected)
                    self.assertIn("content: |", yaml_text)
                    self.assertEqual(
                        response.headers["Content-Type"], "application/yaml; charset=utf-8"
                    )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    def test_yaml_uses_literal_content(self) -> None:
        value = [
            {
                "author": "Butterfly",
                "avatar": "https://example.com/avatar.png",
                "date": "2024-06-21 23:33:26",
                "key": "key-1",
                "content": "line one\n![](https://example.com/a.png)",
                "tags": ["tag1", "tag2"],
            }
        ]
        text = dump_yaml(value)
        self.assertIn("content: |", text)
        self.assertIn("  tags:\n  - tag1\n  - tag2", text)
        self.assertEqual(yaml.safe_load(text)[0]["content"].rstrip("\n"), value[0]["content"])


if __name__ == "__main__":
    unittest.main()
