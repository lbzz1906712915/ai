"""在线契约测试：只在后端已经跑起来时执行，全部只读，不写任何业务数据。

服务没起就整体跳过，不当失败——离线单测由同目录其余文件负责。
"""
import json
import pathlib
import re
import sys
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import config  # noqa: E402
from pycore.handler import HELP_ROUTES  # noqa: E402

BASE = f"http://{config.HOST if config.HOST != '0.0.0.0' else '127.0.0.1'}:{config.PORT}"
API = f"{BASE}/api/v1/practice"


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def alive():
    try:
        status, _, _ = fetch(f"{BASE}/api/v1/health")
        return status == 200
    except OSError:
        return False


@unittest.skipUnless(alive(), f"Practice 后端未运行在 {BASE}，跳过在线契约测试")
class LiveContractTest(unittest.TestCase):
    def get_json(self, path):
        status, _, body = fetch(f"{API}{path}")
        return status, json.loads(body.decode("utf-8"))

    def test_help_advertises_the_same_table_the_code_dispatches(self):
        status, payload = self.get_json("/help")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["routes"]), len(HELP_ROUTES), "自述路由数与代码不一致")
        self.assertIn("写操作", payload["conventions"])

    def test_incomplete_session_endpoint_returns_summaries_only(self):
        status, payload = self.get_json("/practice-sessions/incomplete")
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], len(payload["sessions"]))
        for session in payload["sessions"]:
            self.assertGreater(session["answered_count"], 0)
            self.assertGreater(session["unanswered_count"], 0)
            self.assertNotIn("items", session)
            self.assertNotIn("stem", session)

    def test_unknown_route_uses_the_unified_failure_shape(self):
        status, payload = self.get_json("/no-such-endpoint")
        self.assertEqual(status, 404)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error"], payload["message"])
        self.assertEqual(payload["error_code"], "NO_ROUTE")

    def test_plot_failure_carries_a_machine_code(self):
        status, payload = self.get_json("/plot/function?formula=system(x)")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error_code"], "UNKNOWN_SYMBOL")
        self.assertEqual(payload["error"], payload["message"])

    def test_plot_success_returns_png_data_url(self):
        status, payload = self.get_json("/plot/function?formula=sin(x)")
        self.assertEqual(status, 200)
        self.assertTrue(payload["image"]["dataUrl"].startswith("data:image/png;base64,"))
        self.assertEqual(payload["image"]["mediaType"], "image/png")

    def test_every_page_asset_resolves(self):
        """每个页面的 css/js 引用都必须 200：改文件名或漏 tag 都会在这里暴露。"""
        root = config.FRONT_ROOT
        checked = 0
        for page in sorted(root.rglob("*.html")):
            if "vendor" in page.parts or "assets" in page.parts:
                continue
            html = page.read_text(encoding="utf-8", errors="replace")
            refs = sorted(set(re.findall(r'(?:src|href)="([^"]+?\.(?:css|js))(?:\?[^"]*)?"', html)))
            for ref in refs:
                if ref.startswith(("http://", "https://", "//", "data:")):
                    continue
                target = (page.parent / ref).resolve().relative_to(root.resolve())
                with self.subTest(page=page.name, asset=str(target)):
                    status, _, _ = fetch(f"{BASE}/{str(target).lstrip('/')}")
                    self.assertEqual(status, 200, f"静态资源取不到：{ref}")
                    checked += 1
        self.assertGreater(checked, 10, f"只查到 {checked} 个引用，扫描可能失效")

    def test_static_response_revalidates(self):
        status, headers, body = fetch(f"{BASE}/pages/dashboard.html")
        self.assertEqual(status, 200)
        self.assertIn("ETag", headers)
        self.assertEqual(headers.get("Cache-Control"), "no-cache")
        self.assertIn(b"<html", body[:400].lower())


if __name__ == "__main__":
    unittest.main()
