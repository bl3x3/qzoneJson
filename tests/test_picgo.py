import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from qzone_json.config import AccountConfig, AppConfig
from qzone_json.picgo import rehost_posts


class _FakePicGoHandler(BaseHTTPRequestHandler):
    uploads = 0
    downloads = 0
    received_files = 0

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/image.jpg":
            self.send_error(404)
            return
        type(self).downloads += 1
        payload = b"\xff\xd8\xff\xd9"
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/upload":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(length)
        file_count = payload.count(b'name="files"')
        type(self).uploads += 1
        type(self).received_files += file_count
        result = [f"https://img.example/upload-{index}.jpg" for index in range(file_count)]
        body = json.dumps({"success": True, "result": result}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        pass


class PicGoTests(unittest.TestCase):
    def test_rehosts_and_caches_content_images_and_avatar(self) -> None:
        _FakePicGoHandler.uploads = 0
        _FakePicGoHandler.downloads = 0
        _FakePicGoHandler.received_files = 0
        server = ThreadingHTTPServer(("127.0.0.1", 0), _FakePicGoHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                original = f"http://127.0.0.1:{server.server_port}/image.jpg"
                config = AppConfig(
                    accounts=(AccountConfig("10000"),),
                    picgo_enabled=True,
                    picgo_server_url=f"http://127.0.0.1:{server.server_port}",
                    picgo_cache_file=Path(directory) / "picgo-images.json",
                    storage_state_file=Path(directory) / "state.json",
                )
                posts = [
                    {
                        "avatar": original,
                        "content": f"A ![]({original}) B ![again]({original})",
                    }
                ]

                first = rehost_posts(config, posts)
                self.assertEqual(_FakePicGoHandler.downloads, 1)
                self.assertEqual(_FakePicGoHandler.uploads, 1)
                self.assertEqual(_FakePicGoHandler.received_files, 1)
                self.assertNotIn(original, first[0]["content"])
                self.assertEqual(first[0]["content"].count("https://img.example/"), 2)
                self.assertTrue(first[0]["avatar"].startswith("https://img.example/"))
                self.assertEqual(posts[0]["avatar"], original)

                second = rehost_posts(config, posts)
                self.assertEqual(second, first)
                self.assertEqual(_FakePicGoHandler.downloads, 1)
                self.assertEqual(_FakePicGoHandler.uploads, 1)
                cache = json.loads(config.picgo_cache_file.read_text(encoding="utf-8"))
                self.assertEqual(cache["images"][original], first[0]["avatar"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
