import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

from qzone_json.config import AccountConfig, AppConfig
from qzone_json.http_server import QzoneRequestHandler
from qzone_json.service import ExportService, write_json_atomic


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
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
