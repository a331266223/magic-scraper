"""Offline PDF text filter. Adapted from Magic Scraper's native page text path.
Copyright (c) 2026 Magic Scraper contributors. MIT, see LICENSE.
"""

import json
import os
import re
import subprocess
import sys

MAX_BYTES = 16 * 1024 * 1024
MAX_PAGES = 200
MAX_CHARS = 1_000_000
TIMEOUT = 25
ERROR = b'{"state":"error"}\n'


def read_input():
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError
    return data


def extract(data):
    from importlib.metadata import version

    if version("pymupdf") != "2.0":
        raise ValueError
    import pymupdf as pdf

    if pdf.VersionBind != "2.0":
        raise ValueError
    pdf.TOOLS.mupdf_display_errors(False)
    pdf.TOOLS.mupdf_display_warnings(False)
    with pdf.open(stream=data, filetype="pdf") as doc:
        if not doc.is_pdf or doc.needs_pass or not 1 <= doc.page_count <= MAX_PAGES:
            raise ValueError
        parts = []
        size = 0
        for page in doc:
            text = page.get_text("text", sort=False).strip()
            size += len(text) + bool(parts)
            if size > MAX_CHARS:
                raise ValueError
            parts.append(text)
        return parts


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


def worker():
    # Preserve a private reply pipe. Discard native library chatter on both streams.
    with os.fdopen(os.dup(1), "wb") as reply:
        os.dup2(2, 1)
        reply.write(encode(extract(read_input())))


def convert(data):
    result = subprocess.run(
        [sys.executable, "-I", "-B", os.path.realpath(__file__), "--internal"],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={},
        timeout=TIMEOUT,
        check=True,
        shell=False,
        close_fds=True,
    )
    parts = json.loads(result.stdout.decode("utf-8"))
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PAGES:
        raise ValueError
    if not all(isinstance(part, str) for part in parts):
        raise ValueError
    text = "\n".join(parts).strip()
    # Check again in the parent before returning any document content.
    if (
        len(text) > MAX_CHARS
        or re.search(
            r"(?i)(?:authorization|set-cookie|cookie|api[_-]?key|access[_-]?token|password|token)[:=]"
            r"|-----BEGIN[A-Z]*PRIVATEKEY-----",
            "".join(text.split()),
        )
        # Preserve word boundaries between a public site and a later contact email.
        or re.search(r"(?i)\bbearer\s+\S+|://[^/\s]*@", text)
    ):
        raise ValueError
    gaps = [i for i, part in enumerate(parts, 1) if not part.strip()]
    state = "needs_ocr" if not text else "partial" if gaps else "text"
    return encode({"state": state, "pages": len(parts), "blank_pages": gaps, "text": text})


def main():
    try:
        # An isolated Python runtime may set LC_CTYPE during locale initialization.
        if sys.argv[1:] == ["--internal"] and not set(os.environ) - {"LC_CTYPE"}:
            worker()
            return 0
        if sys.argv[1:]:
            raise ValueError
        output = convert(read_input())
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - never print document/library diagnostics
        sys.stdout.buffer.write(ERROR)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
