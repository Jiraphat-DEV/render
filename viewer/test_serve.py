"""Security checks for the viewer server.

Run from the skill dir:  python3 -m unittest viewer.test_serve
"""

import http.client
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path

from viewer import serve


class ServerSecurityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.HTTPServer(("127.0.0.1", 0), serve.ViewerHandler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, method, path, body=None, host=None, origin=None, ctype="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin:
            headers["Origin"] = origin
        if body is not None:
            headers["Content-Type"] = ctype
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        resp = conn.getresponse()
        resp.read()
        conn.close()
        return resp.status

    def own_origin(self):
        return f"http://localhost:{self.port}"

    def test_run_from_foreign_origin_does_not_execute(self):
        # What any web page can send with fetch(..., {mode: "no-cors"}).
        marker = Path(tempfile.mkdtemp()) / "pwned"
        code = f"open({str(marker)!r}, 'w').write('x')"
        status = self.request("POST", "/api/run", {"code": code, "model": "t_sec"},
                              origin="https://evil.example", ctype="text/plain")
        self.assertEqual(status, 403)
        self.assertFalse(marker.exists())

    def test_post_without_origin_is_rejected(self):
        status = self.request("POST", "/api/shutdown", {})
        self.assertEqual(status, 403)

    def test_foreign_host_is_rejected(self):
        # DNS rebinding: evil.example resolves to 127.0.0.1, Host header gives it away.
        status = self.request("GET", "/api/latest", host=f"evil.example:{self.port}")
        self.assertEqual(status, 403)

    def test_run_rejects_path_traversal_in_model_name(self):
        status = self.request("POST", "/api/run", {"code": "pass", "model": "../escaped"},
                              origin=self.own_origin())
        self.assertEqual(status, 400)
        self.assertFalse((serve.VIEWER_DIR / "escaped.py").exists())

    def test_edit_rejects_path_traversal_in_model_name(self):
        # The queued edit's "script" path is what Claude later opens and rewrites.
        body = {"prompt": "x", "model": "../../evil", "image": "data:image/png;base64,AA=="}
        status = self.request("POST", "/api/edit", body, origin=self.own_origin())
        self.assertEqual(status, 400)

    def test_model_info_rejects_path_traversal(self):
        status = self.request("GET", "/api/model/../serve")
        self.assertEqual(status, 400)

    def test_viewer_own_origin_can_run(self):
        script = serve.MODELS_DIR / "t_selftest.py"
        try:
            status = self.request("POST", "/api/run", {"code": "pass", "model": "t_selftest"},
                                  origin=self.own_origin())
            self.assertEqual(status, 200)
        finally:
            script.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
