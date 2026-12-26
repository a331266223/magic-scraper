"""Offline unit tests. Fixtures never use real account data."""

import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "magic_scraper", Path(__file__).with_name("magic_scraper.py")
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

TEXT = "本项目为公开采购公告。采购范围包括材料采购、设备安装与交付。请查阅公告内容并核对报名截止时间。"


class ParserTests(unittest.TestCase):
    def cli(self, raw, *args, expected=0):
        source = Mock(buffer=io.BytesIO(raw))
        sink = Mock(buffer=io.BytesIO())
        message = io.StringIO()
        with (
            patch.object(sys, "stdin", source),
            patch.object(sys, "stdout", sink),
            patch.object(sys, "stderr", message),
        ):
            self.assertEqual(app.main(list(args)), expected)
        if expected == 2:
            self.assertEqual(sink.buffer.getvalue(), b"")
            self.assertNotIn("PRIVATE", message.getvalue())
            return
        self.assertEqual(message.getvalue(), "")
        return json.loads(sink.buffer.getvalue())

    def test_fields(self):
        raw = {
            "data": {
                "data": [
                    {
                        "planName": "例一",
                        "planCode": 123,
                        "publishTime": None,
                        "email": "PRIVATE",
                        "session": "PRIVATE",
                    },
                    {"planName": "例二", "nested": {"data": "PRIVATE"}},
                ]
            }
        }
        result = self.cli(json.dumps(raw).encode("utf-8-sig"), "json")
        self.assertEqual(
            result,
            {
                "count": 2,
                "records": [{"planName": "例一", "planCode": "123"}, {"planName": "例二"}],
                "state": "records",
            },
        )

    def test_ambiguous_and_pointer(self):
        raw = b'{"rows":[],"items":[{"title":"A"}],"a/b":{"~k":[{"title":"B"}]}}'
        self.cli(raw, "json", expected=2)
        result = self.cli(raw, "json", "--rows", "/a~1b/~0k")
        self.assertEqual(result["records"], [{"title": "B"}])
        self.cli(raw, "json", "--rows", "/missing", expected=2)

    def test_empty(self):
        self.assertEqual(self.cli(b'{"rows":[]}', "json", expected=3)["state"], "empty")

    def test_invalid_json(self):
        for body in (
            b'[{"title":"A","title":"B"}]',
            b'[{"title":NaN}]',
            b'[{"title":1e999}]',
            b'[{"unknown":"PRIVATE"}]',
            b'[{"title":"<b>PRIVATE</b>"}]',
            b'[{"title":"\\udfff"}]',
            b'[{"title":true}]',
            b"[3]",
            b"{",
            b'{"private":"PRIVATE"}',
            b"\x00",
            b"\xff",
            b"[" * 2000 + b"]" * 2000,
            b'[{"title":"A"},' + b'{"title":"B"},' * 5000 + b"{}]",
        ):
            with self.subTest(body=body[:10]):
                self.cli(body, "json", expected=2)

    def test_text(self):
        html = f"""<head><title>项目&amp;公告</title></head><body>站点导航
        <article><script>PRIVATE</script><style>PRIVATE</style><div hidden>PRIVATE</div>
        <div style="display:none">PRIVATE</div><input value="PRIVATE"><p>{TEXT}</p>
        <iframe>PRIVATE</iframe></article></body>"""
        self.assertEqual(
            self.cli(html.encode(), "html"), {"state": "text", "title": "项目&公告", "text": TEXT}
        )

    def test_unusable_pages(self):
        for text, state in (
            (f"<main>{TEXT}</main><aside>请先登录</aside>", "verification_or_login"),
            (f"<title>405</title>{TEXT}", "source_error"),
            ("请完成安全验证", "verification_or_login"),
            ("请向右 滑动", "verification_or_login"),
            ("<input type=password>", "verification_or_login"),
            ("无文本内容，请查阅PDF文件", "needs_attachment"),
            ("<p>公告标题</p>", "insufficient_text"),
        ):
            self.assertEqual(self.cli(text.encode(), "html", expected=3), {"state": state})

    def test_error_envelope(self):
        for obj, state in (
            ({"msg": "请先登录", "rows": []}, "verification_or_login"),
            ({"code": "403", "rows": []}, "source_error"),
            ({"success": False, "rows": [{"title": "PRIVATE"}]}, "source_error"),
        ):
            self.assertEqual(self.cli(json.dumps(obj).encode(), "json", expected=3), {"state": state})

    def test_no_echo(self):
        self.cli((TEXT + " Authorization: Bearer PRIVATE").encode(), "html", expected=2)
        self.cli(b'[{"planName":"Cookie: PRIVATE"}]', "json", expected=2)
        self.cli(b"", "PRIVATE", expected=2)

    def test_bounds(self):
        self.cli(b"x" * (app.MAX_INPUT + 1), "html", expected=2)
        self.cli(b"<div>" * 129, "html", expected=2)
        self.cli(b"", "html", expected=2)
        with patch.object(app, "MAX_OUTPUT", 10):
            self.cli(TEXT.encode(), "html", expected=2)

    def test_no_external_actions(self):
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("socket.getaddrinfo", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("builtins.open", side_effect=AssertionError),
        ):
            result = self.cli((TEXT + '<img src="https://example.org/">').encode(), "html")
            self.assertEqual(result["text"], TEXT)
            self.assertEqual(self.cli(b'[{"title":"A"}]', "json")["count"], 1)


if __name__ == "__main__":
    unittest.main()
