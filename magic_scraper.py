"""Read a public HTML notice or a JSON listing from stdin. No I/O beyond stdio."""

import json
import re
import sys
from collections import deque
from html.parser import HTMLParser

MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MISSING = object()


# Adapted from upstream magic_scraper/recipes.py (MIT). Fail on incomplete searches.
def _pointer_parts(path):
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"~(?![01])", path):
        raise ValueError("Invalid JSON Pointer")
    return [part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/")]


def _array_index(part):
    # JSON Pointer array indices are unsigned ASCII decimals without leading zeros.
    if not re.fullmatch(r"0|[1-9][0-9]*", part):
        raise ValueError("Invalid JSON Pointer array index")
    return int(part)


def pointer(data, path, default=MISSING):
    if path == "":
        return data
    if path is None:
        return default
    try:
        for part in _pointer_parts(path):
            data = data[_array_index(part)] if isinstance(data, list) else data[part]
        return data
    except (KeyError, IndexError, TypeError, ValueError):
        return default


def escape(part):
    return str(part).replace("~", "~0").replace("/", "~1")


def find_rows(data):
    if isinstance(data, list):
        if (
            len(data) == 2
            and isinstance(data[0], dict)
            and isinstance(data[1], list)
            and any(k in data[0] for k in ("page", "pages", "per_page", "total"))
        ):
            return "/1"
        return ""
    found = []
    todo = deque([("", data, 0)])
    examined = 0
    while todo and examined < 10_000:
        path, value, depth = todo.popleft()
        examined += 1
        if depth > 8:
            raise ValueError("limit")
        if isinstance(value, list) and (not value or all(isinstance(v, dict) for v in value)):
            found.append(path)
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, (list, dict)):
                    if len(key) > 256 or examined + len(todo) >= 10_000:
                        raise ValueError("limit")
                    todo.append((path + "/" + escape(key), item, depth + 1))
    preferred = [
        p
        for p in found
        if p.rsplit("/", 1)[-1]
        in ("data", "items", "results", "records", "rows", "features", "edges", "nodes")
    ]
    choices = preferred or found
    if len(choices) != 1:
        raise ValueError("ambiguous_or_missing_record_array: specify row_path")
    return choices[0]


def unique_pairs(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate key")
    return result


def invalid_number(_):
    raise ValueError("invalid number")


# These are public notice fields, never an arbitrary copy of the server's payload.
FIELDS = {
    "title",
    "projectName",
    "planName",
    "noticeTitle",
    "bulletinTitle",
    "projectCode",
    "planCode",
    "planUnique",
    "publishTime",
    "publishDate",
    "deadline",
    "orgName",
    "tenantName",
    "noticeType",
    "采购人",
    "项目名称",
    "公告标题",
    "发布时间",
    "项目编号",
}
BLOCKED = (
    "请完成安全验证",
    "请进行安全验证",
    "滑动验证",
    "拖动滑块",
    "向右滑动",
    "拖动下方滑块",
    "请完成验证",
    "拼图验证",
    "请先登录",
    "登录后查看",
    "访问被拒绝",
    "访问过于频繁",
    "verifyyouarehuman",
    "checkingyourbrowser",
    "accessdenied",
)
PDF_HINTS = ("无文本内容", "请查阅pdf文件", "请查看pdf文件", "详见附件pdf")
CREDENTIAL = re.compile(
    r"(?i)\b(?:authorization|set-cookie|cookie|api[_-]?key|access[_-]?token|password|token)"
    r"\s*[:=]|\bbearer\s+\S+|://[^/\s]*@|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def guard(text):
    if CREDENTIAL.search(text):
        raise ValueError("sensitive content")
    return text


def listing(text, path=None):
    # Only literal strings and integer identifiers are eligible for export.
    data = json.loads(text, object_pairs_hook=unique_pairs, parse_constant=invalid_number)
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if isinstance(data, dict):
        message = "".join(data[k] for k in ("message", "msg", "error") if isinstance(data.get(k), str))
        message = "".join(message.casefold().split())
        if any(marker in message for marker in BLOCKED):
            return {"state": "verification_or_login"}
        if (
            data.get("success") is False
            or data.get("error")
            or any(
                str(data.get(k, "")).casefold() in ("failed", "error", "forbidden", "unauthorized")
                or re.fullmatch(r"[45]\d\d", str(data.get(k, "")))
                for k in ("status", "code")
            )
        ):
            return {"state": "source_error"}
    if path is None:
        path = find_rows(data)
    rows = pointer(data, path)
    if not isinstance(rows, list) or len(rows) > 5_000:
        raise ValueError("invalid list")
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("expected record")
        selected = {}
        for key, value in row.items():
            if key not in FIELDS or value is None:
                continue
            if type(value) not in (str, int) or len(str(value)) > 2048:
                raise ValueError("invalid value")
            value = guard(str(value).strip())
            if "<" in value or ">" in value:
                raise ValueError("markup in field")
            if value:
                selected[key] = value
        if not selected:
            raise ValueError("no known fields")
        clean.append(selected)
    return {"state": "records" if clean else "empty", "count": len(clean), "records": clean}


class Notice(HTMLParser):
    skip = frozenset(
        {
            "style",
            "script",
            "template",
            "iframe",
            "noscript",
            "textarea",
            "svg",
            "object",
            "button",
            "select",
            "canvas",
            "nav",
            "footer",
        }
    )
    void = frozenset(
        [
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        ]
    )
    blocks = frozenset(
        [
            "p",
            "div",
            "br",
            "li",
            "article",
            "main",
            "section",
            "tr",
            "td",
            "th",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        ]
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = {"body": [], "main": [], "title": []}
        self.password = False

    def handle_starttag(self, tag, attrs):
        if len(self.stack) >= 128 or len(attrs) > 128:
            raise ValueError("html limits")
        attr = dict(attrs)
        region = self.stack[-1][1] if self.stack else "body"
        if tag == "input" and (attr.get("type") or "").lower() == "password":
            self.password = True
        if (
            tag in self.skip
            or "hidden" in attr
            or attr.get("aria-hidden") == "true"
            or re.search(
                r"(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                attr.get("style") or "",
                re.IGNORECASE,
            )
        ):
            region = None
        elif region and tag in {"article", "main"}:
            region = "main"
        elif region and tag == "title":
            region = "title"
        if region and tag in self.blocks:
            self.parts[region].append("\n")
        if tag not in self.void:
            self.stack.append((tag, region))

    def handle_endtag(self, tag):
        for j in range(len(self.stack) - 1, -1, -1):
            name, region = self.stack[j]
            if tag == name:
                if region and tag in self.blocks:
                    self.parts[region].append("\n")
                del self.stack[j:]
                return

    def handle_data(self, data):
        region = self.stack[-1][1] if self.stack else "body"
        if region:
            self.parts[region].append(data)

    def compact(self, region):
        lines = "".join(self.parts[region]).splitlines()
        return "\n".join(line for s in lines if (line := " ".join(s.split())))


def notice(text):
    page = Notice()
    page.feed(text)
    page.close()
    title = page.compact("title")
    main_text, surrounding = page.compact("main"), page.compact("body")
    body = main_text or surrounding
    check = "".join((title + main_text + surrounding).casefold().split())
    if page.password or any(marker in check for marker in BLOCKED):
        return {"state": "verification_or_login"}
    if re.match(r"^(?:HTTP\s+)?[45]\d\d(?:\b|$)", title, re.IGNORECASE):
        return {"state": "source_error"}
    if any(marker in check for marker in PDF_HINTS):
        return {"state": "needs_attachment"}
    if len("".join(body.split())) < 40:
        return {"state": "insufficient_text"}
    return {"state": "text", "title": guard(title), "text": guard(body)}


def main(args):
    if args not in (["html"], ["json"]) and not (
        len(args) == 3 and args[:2] == ["json", "--rows"] and len(args[2]) <= 2048
    ):
        print("Usage: magic_scraper.py html | json [--rows /data/items]", file=sys.stderr)
        return 2
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if not raw or len(raw) > MAX_INPUT:
            raise ValueError("size")
        text = raw.decode("utf-8-sig")
        if "\0" in text:
            raise ValueError("binary")
        result = (
            notice(text) if args[0] == "html" else listing(text, args[2] if len(args) == 3 else None)
        )
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf8")
        if len(payload) > MAX_OUTPUT:
            raise ValueError("size")
        sys.stdout.buffer.write(payload + b"\n")
        return 0 if result["state"] in {"records", "text"} else 3
    except (TypeError, ValueError, RecursionError, OverflowError, OSError, AssertionError, MemoryError):
        print("Input rejected. Check encoding, size, record path and content.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
