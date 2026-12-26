"""Run with python -I -B test_pdf.py. All PDF fixtures are generated in memory."""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

SCRIPT = Path(__file__).resolve().with_name("pdf_text.py")
spec = importlib.util.spec_from_file_location("pdf_text", SCRIPT)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


def sample(*texts, locked=False):
    with pymupdf.open() as doc:
        for text in texts:
            page = doc.new_page()
            if text:
                page.insert_text((72, 72), text, fontname="china-s")
        if locked:
            return doc.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader"
            )
        return doc.tobytes()


class FilterTests(unittest.TestCase):
    def run_filter(self, raw, *args, expected=None):
        process = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), *args],
            check=False,
            input=raw,
            capture_output=True,
            timeout=40,
            env={"TEST_PRIVATE_VALUE": "never print this"},
        )
        self.assertEqual(process.stderr, b"")
        if expected is None:
            self.assertNotEqual(process.returncode, 0)
            self.assertEqual(process.stdout, b'{"state":"error"}\n')
        else:
            self.assertEqual(process.returncode, 0)
            self.assertEqual(json.loads(process.stdout.decode("utf-8")), expected)
            self.assertEqual(process.stdout, app.encode(expected))

    def test_text(self):
        self.run_filter(
            sample("公告", "正文"),
            expected={"state": "text", "pages": 2, "blank_pages": [], "text": "公告\n正文"},
        )

    def test_no_text(self):
        self.run_filter(
            sample(""), expected={"state": "needs_ocr", "pages": 1, "blank_pages": [1], "text": ""}
        )

    def test_mixed(self):
        self.run_filter(
            sample("目录", ""),
            expected={"state": "partial", "pages": 2, "blank_pages": [2], "text": "目录"},
        )

    def test_filter(self):
        self.run_filter(sample("Authori", "zation: PRIVATE"))

    def test_url_and_contact_are_separate(self):
        for text, blocked in (
            ("https://example.org\nContact: info@example.org", False),
            ("https://person@example.org/path", True),
        ):
            reply = subprocess.CompletedProcess([], 0, stdout=app.encode([text]))
            with patch.object(subprocess, "run", return_value=reply):
                if blocked:
                    with self.assertRaises(ValueError):
                        app.convert(b"%PDF-")
                else:
                    self.assertEqual(json.loads(app.convert(b"%PDF-"))["text"], text)

    def test_password(self):
        self.run_filter(sample("保密", locked=True))

    def test_invalid(self):
        self.run_filter(b"")
        self.run_filter(b"%PDF-1.7\ninvalid private content")
        self.run_filter(b"not a PDF")
        self.run_filter(b"%PDF-", "file.pdf")

    def test_limits(self):
        self.run_filter(b"%PDF-" + bytes(app.MAX_BYTES - 4))
        self.run_filter(sample(*([""] * (app.MAX_PAGES + 1))))
        with patch.object(app, "MAX_CHARS", 2), self.assertRaises(ValueError):
            app.extract(sample("公告", "正文"))

    def test_launch_policy_and_timeout(self):
        with (
            patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 1)) as run,
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            app.convert(b"%PDF-")
        args, opts = run.call_args
        self.assertEqual(args[0], [sys.executable, "-I", "-B", str(SCRIPT), "--internal"])
        self.assertEqual(opts["env"], {})
        self.assertEqual(opts["timeout"], 25)
        self.assertFalse(opts["shell"])
        self.assertTrue(opts["close_fds"])
        self.assertEqual(opts["stderr"], subprocess.DEVNULL)


if __name__ == "__main__":
    unittest.main()
