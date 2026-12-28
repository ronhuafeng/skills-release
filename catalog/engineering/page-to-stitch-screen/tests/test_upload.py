"""Uploads to a local stand-in for Stitch. Never contacts the real service or reads a real key."""
import base64
import contextlib
import http.server
import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "scripts"))
import upload

KEY = "made-up-key-for-tests"


class Fake(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        s = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.keys.append(self.headers.get("X-Goog-Api-Key"))
        if s.redirect:
            self.send_response(s.redirect)
            self.send_header("Location", s.elsewhere)
            self.end_headers()
            return
        if s.deny:
            return self.answer({"error": f"bad key {KEY}"}, 403)
        if self.path == "/v1/projects/p1/screens:batchCreate":
            s.calls.append("create")
            screen = body["requests"][0]["screen"]
            s.titles.append(screen["title"])
            self.store("new1", screen["htmlCode"]["fileContentBase64"])
            return self.answer({"results": [{"screen": {"id": "new1"}}]})
        name, args = body["params"]["name"], body["params"]["arguments"]
        s.calls.append(name)
        if name == "update_screen":
            self.store(args["name"].split("/")[-1], args["htmlCodeBase64"])
            value = {}
        elif name == "get_screen":
            value = {"htmlCode": {"name": s.screens[args["name"].split("/")[-1]]}}
        else:
            value = {"html": s.files[args["name"]]}
        self.answer({"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": value, "content": []}}, events=True)

    def store(self, screen, encoded):
        s = self.server
        if s.ignore_writes and screen in s.screens:
            return
        file = f"projects/p1/files/f{len(s.files)}"
        s.files[file] = base64.b64decode(encoded).decode()[:s.cut]
        s.screens[screen] = file

    def answer(self, value, status=200, events=False):
        text = json.dumps(value)
        self.send_response(status)
        self.end_headers()
        self.wfile.write((f"event: message\ndata: {text}\n\n" if events else text).encode())

    def log_message(self, *args):
        pass


class UploadTest(unittest.TestCase):
    def serve(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        server.keys, server.calls, server.titles = [], [], []
        server.files, server.screens = {"old": "<p>旧</p>"}, {"s1": "old"}
        server.redirect = server.cut = server.elsewhere = None
        server.deny = server.ignore_writes = False
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        self.stitch = self.serve()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = pathlib.Path(folder.name)
        self.page = self.dir / "page.html"
        self.page.write_text("<h1>页面</h1>\r\n" + "内容" * 30000, encoding="utf-8")

    def run_script(self, *args, env=None):
        out = io.StringIO()
        url = f"http://127.0.0.1:{self.stitch.server_port}"
        env = {"STITCH_API_KEY": KEY, "no_proxy": "*"} if env is None else {"no_proxy": "*", **env}
        with mock.patch.object(upload, "API", url), mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = upload.main([str(self.page), "--project", "p1", "--env-file", str(self.dir / ".env"), *args])
        self.assertNotIn(KEY, out.getvalue())
        return code, json.loads(out.getvalue())

    def test_create(self):
        code, result = self.run_script("--title", "合同清单（示例数据）")
        self.assertEqual((code, result["action"], result["screenId"], result["verified"]), (0, "created", "new1", True))
        self.assertGreater(result["bytes"], 180000)
        self.assertEqual(self.stitch.titles, ["合同清单（示例数据）"])
        self.assertEqual(self.stitch.calls, ["create", "get_screen", "download_file"])

    def test_replace_then_skip_unchanged(self):
        code, result = self.run_script("--screen", "s1")
        self.assertEqual((code, result["action"], result["verified"]), (0, "replaced", True))
        self.stitch.calls.clear()
        code, result = self.run_script("--screen", "s1")
        self.assertEqual((code, result["action"], result["verified"]), (0, "unchanged", True))
        self.assertNotIn("update_screen", self.stitch.calls)

    def test_mismatch_is_not_accepted(self):
        self.stitch.cut = 20000
        code, result = self.run_script("--title", "x")
        self.assertEqual((code, result["verified"], result["screenId"]), (1, False, "new1"))
        self.stitch.cut, self.stitch.ignore_writes = None, True
        code, result = self.run_script("--screen", "s1")
        self.assertEqual((code, result["verified"]), (1, False))
        self.assertIn("does not match", result["error"])

    def test_no_key_sends_nothing(self):
        code, result = self.run_script("--title", "x", env={})
        self.assertEqual((code, result["verified"], self.stitch.keys), (3, False, []))

    def test_key_from_env_file(self):
        (self.dir / ".env").write_text(f"OTHER=1\nexport STITCH_API_KEY='{KEY}'\n")
        code, _ = self.run_script("--title", "x", env={})
        self.assertEqual((code, set(self.stitch.keys)), (0, {KEY}))

    def test_redirects_are_refused(self):
        other = self.serve()
        self.stitch.elsewhere = f"http://127.0.0.1:{other.server_port}/mcp"
        for status in (301, 302, 303, 307, 308):
            self.stitch.redirect = status
            code, result = self.run_script("--title", "x")
            self.assertEqual(code, 1)
            self.assertIn(str(status), result["error"])
        self.assertEqual(other.keys, [])

    def test_server_error_does_not_print_the_key(self):
        self.stitch.deny = True
        code, result = self.run_script("--screen", "s1")
        self.assertEqual(code, 1)
        self.assertIn("bad key ***", result["error"])

    def test_bad_target(self):
        for args in (["--screen", "../x"], ["--title", "x", "--screen", "s1"], []):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                upload.main([str(self.page), "--project", "p1", *args])


if __name__ == "__main__":
    unittest.main()
