"""All connections, TLS, and DNS are mocked. Run: python -I -B test_public_get.py"""

import importlib.util
import io
import socket
import ssl
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("public_get", Path(__file__).with_name("public_get.py"))
get = importlib.util.module_from_spec(spec)
spec.loader.exec_module(get)
HOST = "www.example.org"
URL = b"https://www.example.org/public/list.html\n"


def record(ip):
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443))


def reply(status=b"200 OK", mime=b"application/json", size=b"2", extra=b"", body=b"{}"):
    return (
        b"HTTP/1.1 "
        + status
        + b"\r\nContent-Type: "
        + mime
        + b"\r\nContent-Length: "
        + size
        + b"\r\n"
        + extra
        + b"\r\n"
        + body
    )


class Safety(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", SSL_CERT_FILE="", SSL_CERT_DIR=""))
        self.dns = self.enterContext(
            patch.object(socket, "getaddrinfo", return_value=[record("1.1.1.1")])
        )
        self.socket = self.enterContext(patch.object(socket, "socket"))
        self.factory = self.enterContext(patch.object(ssl, "SSLContext"))
        self.context = self.factory.return_value
        self.context.check_hostname = True
        self.context.verify_mode = ssl.CERT_REQUIRED
        self.context.keylog_filename = None
        self.raw = self.socket.return_value.__enter__.return_value
        self.tls = self.context.wrap_socket.return_value.__enter__.return_value
        self.tls.makefile.return_value = io.BytesIO(reply())

    def test_pinned_anonymous(self):
        self.dns.return_value.append(record("8.8.8.8"))
        with patch.dict("os.environ", HTTPS_PROXY="https://proxy.invalid", SSLKEYLOGFILE="unused"):
            self.assertEqual(get.fetch(HOST, URL), b"{}")
        self.dns.assert_called_once_with(
            HOST + ".", 443, socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP
        )
        self.raw.settimeout.assert_called_once_with(get.TIMEOUT)
        self.raw.connect.assert_called_once_with(("1.1.1.1", 443))
        self.factory.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_default_certs.assert_called_once_with(ssl.Purpose.SERVER_AUTH)
        self.context.wrap_socket.assert_called_once_with(self.raw, server_hostname=HOST)
        self.tls.sendall.assert_called_once_with(
            b"GET /public/list.html HTTP/1.1\r\nHost: www.example.org\r\n"
            b"Accept: text/html, application/json\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
        )

    def test_scope(self):
        for url in (
            b"http://www.example.org/",
            b"https://www.example.org.evil.org",
            b"https://user@www.example.org",
            b"https://WWW.EXAMPLE.ORG",
            b"https://www.example.org:444",
            b"https://www.example.org?",
            b"https://www.example.org/#x",
            b"https://www.example.org//x",
            b"https://www.example.org/%20",
            b"https://www.example.org/a/../b",
            b"https://www.example.org/\xff",
            b"https://www.example.org/\nX",
            URL[:-1] + b"a" * 2048,
        ):
            with self.subTest(url=url[:40]), self.assertRaises(ValueError):
                get.fetch(HOST, url)
        for host in (
            "localhost",
            "localhost.local",
            "x.lan",
            "a.onion",
            "127.0.0.1",
            "xn--abc.org",
            "abc..org",
            "*",
            "a.中国",
            "www.example.org.",
        ):
            with self.subTest(host=host), self.assertRaises(ValueError):
                get.fetch(host, ("https://" + host).encode())
        self.dns.assert_not_called()

    def test_all_answers_checked(self):
        for ip in (
            "127.0.0.1",
            "192.168.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "0.0.0.0",
            "100.64.0.1",
            "224.0.0.1",
            "169.254.0.1",
            "192.0.0.9",
            "192.88.99.1",
            "198.51.100.1",
            "::1",
        ):
            self.dns.return_value = [record("1.1.1.1"), record(ip)]
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                get.fetch(HOST, URL)
        self.socket.assert_not_called()

    def test_rejections(self):
        for packet in (
            reply(status=b"302 Found", extra=b"Location: https://example.org/\r\n"),
            reply(status=b"403 Forbidden"),
            reply(status=b"206 Partial Content"),
            reply(mime=b"text/plain"),
            reply(extra=b"Content-Encoding: gzip\r\n"),
            reply(extra=b"Content-Length: 2\r\n"),
            reply(extra=b"Content-Type: text/html\r\n"),
            reply(extra=b"Transfer-Encoding: chunked\r\n"),
            reply(size=b"2097153"),
            reply(size=b"3"),
            reply(size=b"-1"),
            reply(size=b"0"),
        ):
            self.tls.makefile.return_value = io.BytesIO(packet)
            self.tls.sendall.reset_mock()
            with self.assertRaises(ValueError):
                get.fetch(HOST, URL)
            self.tls.sendall.assert_called_once()

    def test_limit_and_html(self):
        data = b"a" * get.LIMIT
        self.tls.makefile.return_value = io.BytesIO(
            reply(mime=b"text/html; charset=UTF-8", size=b"2097152", body=data)
        )
        self.assertEqual(get.fetch(HOST, b"https://www.example.org:443\r\n"), data)

    def test_tls_failure(self):
        self.context.wrap_socket.side_effect = ssl.SSLCertVerificationError("denied")
        with self.assertRaises(ssl.SSLCertVerificationError):
            get.fetch(HOST, URL)
        self.tls.sendall.assert_not_called()
        self.raw.connect.assert_called_once()

    def test_cli_error(self):
        source = Mock(buffer=io.BytesIO(b"https://www.example.org/secret?key=private"))
        sink = Mock(buffer=io.BytesIO())
        sink.isatty.return_value = False
        error = io.StringIO()
        with (
            patch.object(sys, "argv", ["public_get.py", "--allow-host", HOST]),
            patch.object(sys, "stdin", source),
            patch.object(sys, "stdout", sink),
            patch.object(sys, "stderr", error),
        ):
            self.assertEqual(get.main(), 1)
        self.assertEqual(sink.buffer.getvalue(), b"")
        self.assertEqual(error.getvalue(), "Request rejected or failed.\n")
        self.dns.assert_not_called()

    def test_unexpected_ca(self):
        with patch.dict("os.environ", SSL_CERT_FILE="untrusted"), self.assertRaises(ValueError):
            get.fetch(HOST, URL)
        self.dns.assert_not_called()

    def test_no_terminal_dump(self):
        with (
            patch.object(sys, "argv", ["public_get.py", "--allow-host", HOST]),
            patch.object(sys.stdout, "isatty", return_value=True),
            patch.object(sys, "stderr", io.StringIO()),
        ):
            self.assertEqual(get.main(), 1)
        self.dns.assert_not_called()


if __name__ == "__main__":
    unittest.main()
