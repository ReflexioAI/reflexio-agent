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

from reflexio_agent.configuration import home, profile_root
from reflexio_agent.configuration.storage import LegacyBusy, internal
from reflexio_agent.interfaces import desktop
from reflexio_agent.interfaces.discovery import find_agents
from reflexio_agent.interfaces.locales import locale_script
from reflexio_agent.interfaces.pairing import pair_desktop


def save_link(path: Path, url: str):
    with NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as temp:
        temp.write(url)
    Path(temp.name).replace(path)


def read_link(name: str):
    try:
        try:
            path = internal(home(), name)
        except LegacyBusy:
            # Allow service stop to reach the old process before migration.
            if name != "service.url":
                raise
            path = profile_root() / name
        return path.read_text()
    except (OSError, UnicodeError):
        return ""


def proof(key: str, nonce: str):
    return hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()


def agent_origin(url: str, local=False):
    parts = urlsplit(url)
    host = parts.hostname or ""
    address = IPv4Address("127.0.0.1" if host == "localhost" else host)
    if (
        parts.scheme != "http"
        or not parts.port
        or parts.netloc != f"{host}:{parts.port}"
        or parts.path not in {"", "/"}
        or parts.query
        or parts.fragment
        or (local and str(address) != "127.0.0.1")
        or not address.is_private
        or address.is_unspecified
    ):
        raise ValueError("Expected the complete private Reflexio link.")
    return f"http://{address}:{parts.port}"


def verify_link(url: str, local=False):
    raw_origin, _, key = url.partition("#")
    origin = agent_origin(raw_origin, local)
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", key):
        raise ValueError("Invalid launch key.")
    nonce = secrets.token_hex(16)
    # Prove the service still holds the launch key before giving it to a renderer.
    with httpx.Client(trust_env=False, timeout=2) as client:
        client.headers["X-Reflexio-Key-ID"] = hashlib.sha256(key.encode()).hexdigest()
        with client.stream("GET", origin + "/connection-proof/" + nonce) as result:
            result.raise_for_status()
            expected = json.dumps(proof(key, nonce)).encode()
            if "Transfer-Encoding" in result.headers or result.headers.get("Content-Length") != str(
                len(expected)
            ):
                raise ValueError("Unexpected service response.")
            received = next(result.iter_raw(chunk_size=len(expected) + 1), b"")
            if not hmac.compare_digest(received, expected):
                raise ValueError("Link has expired.")
    return f"{origin}/?client=desktop#{key}"


def open_client(launch=None):
    key = secrets.token_urlsafe(32)

    active_link = ""
    assets = {
        "language.js": "text/javascript",
        "popup.css": "text/css",
        "chat.css": "text/css",
        "ibm-plex-sans-latin-wght-normal.woff2": "font/woff2",
        "logo-dark.svg": "image/svg+xml",
        "logo-light.svg": "image/svg+xml",
    }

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
            if self.headers.get("Host") != authority:
                return self.reply(403, b"{}")
            path = urlsplit(self.path).path
            ui = Path(__file__).parent
            asset = path.removeprefix("/assets/")
            if path == "/assets/locales.js":
                return self.reply(200, locale_script(), "text/javascript")
            if path.startswith("/assets/") and asset in assets:
                return self.reply(200, (ui / "assets" / asset).read_bytes(), assets[asset])
            if path != "/":
                return self.reply(404, b"{}")
            theme = read_link("appearance")
            if theme not in {"light", "dark"}:
                theme = "system"
            page = (ui / "connect.html").read_bytes().replace(b"{{theme}}", theme.encode())
            self.reply(200, page.replace(b"{{pairing}}", b"desktop"), "text/html; charset=utf-8")

        def do_POST(self):
            nonlocal active_link
            if (
                self.headers.get("Host") != authority
                or self.headers.get("Origin") != f"http://{authority}"
                or self.headers.get("Authorization") != "Bearer " + key
            ):
                return self.reply(403, b"{}")
            try:
                if self.path == "/state":
                    previous = (
                        (active_link or read_link("last-agent.url")).partition("#")[0].rstrip("/")
                    )
                    return self.reply(
                        200,
                        json.dumps({"previous": previous, "connected": bool(active_link)}).encode(),
                    )
                if self.path == "/search":
                    return self.reply(200, json.dumps(find_agents()).encode())
                if self.path == "/back":
                    link = active_link
                elif self.path == "/connect":
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 2048:
                        raise ValueError()
                    args = json.loads(self.rfile.read(size))
                    raw = args["url"].strip()
                    address = agent_origin(raw if "://" in raw else "http://" + raw)
                    code = args["code"].strip()
                    if address.startswith("http://127.0.0.1:"):
                        link = read_link("service.url")
                        if link.partition("/#")[0] != address:
                            raise ValueError("No matching local agent")
                    else:
                        if not re.fullmatch(r"[0-9]{6}", code):
                            raise ValueError()
                        try:
                            access = pair_desktop(address, code)
                        except httpx.HTTPStatusError as exc:
                            if exc.response.status_code == 429:
                                return self.reply(429, b"{}")
                            raise
                        link = address + "/#" + access
                else:
                    return self.reply(404, b"{}")
                target = verify_link(link)
                if self.path == "/connect":
                    save_link(internal(home(), "last-agent.url"), link.partition("/#")[0])
                    active_link = link
                self.reply(200, json.dumps({"target": target}).encode())
            except (ValueError, KeyError, AttributeError, TypeError, httpx.HTTPError, OSError):
                self.reply(400, b"{}")

    with ThreadingHTTPServer(("127.0.0.1", 0), Picker) as server:
        authority = f"127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            start = f"http://{authority}/#{key}"
            local = read_link("service.url")
            try:
                target = verify_link(local, local=True)
            except (ValueError, httpx.HTTPError, OSError):
                pass
            else:
                active_link = local
                # Only the verified local renderer bootstraps the loopback picker capability.
                start = target.replace("#", f"&picker={server.server_port}#") + "." + key
            (launch or desktop.open_window)(start)
        finally:
            server.shutdown()
            thread.join()
