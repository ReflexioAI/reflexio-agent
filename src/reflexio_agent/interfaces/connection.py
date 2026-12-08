"""Desktop connection discovery and the loopback-only connection screen."""

import hashlib
import hmac
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx

from reflexio_agent.configuration import home
from reflexio_agent.interfaces import desktop


def save_link(path: Path, url: str):
    with NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as temp:
        temp.write(url)
    Path(temp.name).replace(path)


def read_link(name: str):
    try:
        return (home() / name).read_text()
    except (OSError, UnicodeError):
        return ""


def proof(key: str, nonce: str):
    return hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()


def verify_link(url: str, local=False):
    parts = urlsplit(url)
    address = IPv4Address(parts.hostname or "")
    if (
        parts.scheme != "http"
        or not parts.port
        or parts.netloc != f"{address}:{parts.port}"
        or parts.path not in {"", "/"}
        or parts.query
        or not re.fullmatch(r"[A-Za-z0-9_-]{43}", parts.fragment)
        or (local and str(address) != "127.0.0.1")
        or not address.is_private
        or address.is_unspecified
    ):
        raise ValueError("Expected the complete private Reflexio link.")
    nonce = secrets.token_hex(16)
    origin = f"http://{parts.netloc}"
    # Prove the service still holds the launch key before giving it to a renderer.
    with httpx.Client(trust_env=False, timeout=2) as client:
        with client.stream("GET", origin + "/connection-proof/" + nonce) as result:
            result.raise_for_status()
            expected = json.dumps(proof(parts.fragment, nonce)).encode()
            if "Transfer-Encoding" in result.headers or result.headers.get("Content-Length") != str(
                len(expected)
            ):
                raise ValueError("Unexpected service response.")
            received = next(result.iter_raw(chunk_size=len(expected) + 1), b"")
            if not hmac.compare_digest(received, expected):
                raise ValueError("Link has expired.")
    return f"{origin}/?client=desktop#{parts.fragment}"


def open_client():
    key = secrets.token_urlsafe(32)

    class Picker(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def reply(self, status, data, content="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != authority or self.path != "/":
                return self.reply(403, b"{}")
            page = Path(__file__).with_name("connect.html")
            self.reply(200, page.read_bytes(), "text/html; charset=utf-8")

        def do_POST(self):
            if (
                self.headers.get("Host") != authority
                or self.headers.get("Origin") != f"http://{authority}"
                or self.headers.get("Authorization") != "Bearer " + key
                or self.path not in {"/discover", "/connect", "/previous"}
            ):
                return self.reply(403, b"{}")
            if self.path == "/previous":
                return self.reply(
                    200, json.dumps({"previous": read_link("last-agent.url")}).encode()
                )
            discover = self.path == "/discover"
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= 2048:
                    return self.reply(400, b"{}")
                url = read_link("service.url") if discover else self.rfile.read(size).decode()
                target = verify_link(url.strip(), local=discover)
                if not discover:
                    save_link(home() / "last-agent.url", url.strip())
                self.reply(200, json.dumps({"target": target}).encode())
            except (ValueError, httpx.HTTPError, OSError):
                self.reply(
                    200 if discover else 400,
                    json.dumps({"previous": read_link("last-agent.url")}).encode(),
                )

    with ThreadingHTTPServer(("127.0.0.1", 0), Picker) as server:
        authority = f"127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            desktop.open_window(f"http://{authority}/#{key}")
        finally:
            server.shutdown()
            thread.join()
