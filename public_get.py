"""Optional one-shot public HTTPS reader. Run separately with Python 3.12+."""

import http.client
import ipaddress
import os
import re
import socket
import ssl
import sys

LIMIT = 2 * 1024 * 1024
TIMEOUT = 8
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN = re.compile(rf"(?:{LABEL}\.)+[a-z]{{2,63}}")
TYPE = re.compile(
    r'(?:text/html|application/json)(?:\s*;\s*charset\s*=\s*(?:"[a-z0-9._-]+"|[a-z0-9._-]+))?',
    re.IGNORECASE | re.ASCII,
)
SPECIAL = ("192.0.0.", "192.31.196.", "192.52.193.", "192.88.99.", "192.175.48.")


def check(condition):
    if not condition:
        raise ValueError("refused")


def target(host, line):
    check(len(host) <= 253 and DOMAIN.fullmatch(host))
    check(not any(label.startswith("xn--") for label in host.split(".")))
    check(
        not host.endswith(
            (
                ".local",
                ".localhost",
                ".internal",
                ".home",
                ".lan",
                ".arpa",
                ".onion",
                ".invalid",
                ".test",
            )
        )
    )
    check(len(line) <= 2050)
    url = line.removesuffix(b"\n").removesuffix(b"\r").decode("ascii")
    check(len(url) <= 2048)
    match = re.fullmatch(r"https://" + re.escape(host) + r"(?::443)?(/[A-Za-z0-9._~/-]*)?", url)
    check(match)
    path = match[1] or "/"
    check("//" not in path and not {".", ".."}.intersection(path.split("/")))
    return path


def public_ip(host):
    records = socket.getaddrinfo(host + ".", 443, socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    check(records)
    for family, kind, proto, _, addr in records:
        check((family, kind, proto) == (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP))
        ip = ipaddress.IPv4Address(addr[0])
        check(
            ip.is_global
            and not ip.is_multicast
            and not ip.is_reserved
            and not str(ip).startswith(SPECIAL)
        )
    return str(ipaddress.IPv4Address(records[0][4][0]))


def response_body(stream):
    with http.client.HTTPResponse(stream, method="GET") as response:
        response.begin()
        check(response.status == 200 and not response.headers.defects)
        headers = response.headers
        check("Transfer-Encoding" not in headers and "Content-Encoding" not in headers)
        types = headers.get_all("Content-Type", [])
        lengths = headers.get_all("Content-Length", [])
        check(len(types) == 1 and TYPE.fullmatch(types[0].strip()))
        check(len(lengths) == 1 and re.fullmatch(r"[0-9]{1,7}", lengths[0]))
        size = int(lengths[0])
        check(0 < size <= LIMIT)
        body = response.read(size)
        check(len(body) == size)
        return body


def fetch(host, line):
    path = target(host, line)
    check(not any(os.environ.get(k) for k in ("SSL_CERT_FILE", "SSL_CERT_DIR")))
    ip = public_ip(host)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    check(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED)
    check(context.keylog_filename is None)
    request = (
        f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
        "Accept: text/html, application/json\r\nAccept-Encoding: identity\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP) as raw:
        raw.settimeout(TIMEOUT)
        raw.connect((ip, 443))
        with context.wrap_socket(raw, server_hostname=host) as tls:
            tls.sendall(request)
            return response_body(tls)


def main():
    try:
        check(len(sys.argv) == 3 and sys.argv[1] == "--allow-host")
        check(not sys.stdout.isatty())
        data = fetch(sys.argv[2], sys.stdin.buffer.readline(2051))
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return 0
    except (ValueError, OSError, http.client.HTTPException, KeyboardInterrupt):
        sys.stderr.write("Request rejected or failed.\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
