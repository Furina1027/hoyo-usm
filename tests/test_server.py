"""GUI 后端（FastAPI）的安全与边界测试：Host/Origin 校验、路径白名单、展开上限。

直接驱动 ASGI 应用（不依赖 starlette TestClient 与 anyio 的版本匹配）。
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("fastapi")

from hoyo_usm.config import Settings  # noqa: E402
from hoyo_usm.gui import server  # noqa: E402


def call(app, method: str, path: str, *, headers: dict | None = None,
         json_body: object | None = None) -> int:
    """最小 ASGI 调用：返回响应状态码。"""
    body = b"" if json_body is None else json.dumps(json_body).encode("utf-8")
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    raw_headers.append((b"host", b"127.0.0.1:8788"))
    if json_body is not None:
        raw_headers.append((b"content-type", b"application/json"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "path": path, "raw_path": path.encode("ascii"),
        "root_path": "", "scheme": "http", "query_string": b"",
        "headers": raw_headers, "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 8788), "state": {},
    }
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


class TestAccessControl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = server.create_app(Settings())

    def test_loopback_host_ok(self):
        self.assertEqual(call(self.app, "GET", "/api/settings"), 200)

    def test_foreign_host_rejected(self):
        status = call(self.app, "GET", "/api/settings", headers={"host": "evil.example"})
        self.assertEqual(status, 400)

    def test_foreign_origin_rejected(self):
        status = call(self.app, "GET", "/api/settings",
                      headers={"origin": "https://evil.example"})
        self.assertEqual(status, 403)

    def test_loopback_origin_allowed(self):
        # 前端开发服务器（vite :5173）代理过来也是回环来源
        status = call(self.app, "GET", "/api/settings",
                      headers={"origin": "http://localhost:5173"})
        self.assertEqual(status, 200)

    def test_open_file_outside_roots_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "note.txt"
            p.write_text("x", encoding="utf-8")
            status = call(self.app, "POST", "/api/open-file", json_body={"path": str(p)})
        self.assertEqual(status, 403)

    def test_open_folder_outside_roots_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            status = call(self.app, "POST", "/api/open-folder", json_body={"path": td})
        self.assertEqual(status, 403)

    def test_keys_rollback_name_validated(self):
        status = call(self.app, "POST", "/api/keys/rollback", json_body={"dir": "../../etc"})
        self.assertEqual(status, 400)

    def test_keys_update_requires_https(self):
        status = call(self.app, "POST", "/api/keys/update",
                      json_body={"url": "http://example.com/keys"})
        self.assertEqual(status, 400)

    def test_default_key_update_url_is_https(self):
        # 默认更新源必须开箱可用：新用户不做任何配置就能点“立即更新”
        url = Settings().key_update_url
        self.assertTrue(url.startswith("https://"), url)


class TestExpandLimits(unittest.TestCase):
    def test_file_cap(self):
        with tempfile.TemporaryDirectory() as td:
            for i in range(5):
                (Path(td) / f"f{i}.usm").write_bytes(b"0")
            (Path(td) / "note.txt").write_text("x", encoding="utf-8")
            with mock.patch.object(server, "MAX_EXPAND_FILES", 3):
                files, truncated = server._expand_usm([td])
            self.assertEqual(len(files), 3)
            self.assertTrue(truncated)
            self.assertTrue(all(f.lower().endswith(".usm") for f in files))

    def test_depth_cap(self):
        with tempfile.TemporaryDirectory() as td:
            deep = Path(td)
            for i in range(4):
                deep = deep / f"d{i}"
            deep.mkdir(parents=True)
            (deep / "x.usm").write_bytes(b"0")
            with mock.patch.object(server, "MAX_EXPAND_DEPTH", 2):
                files, truncated = server._expand_usm([td])
            self.assertEqual(files, [])
            self.assertFalse(truncated)


if __name__ == "__main__":
    unittest.main()
