"""Calendar-only desktop OAuth. Refresh credentials stay in the host keychain."""

import base64
import hashlib
import os
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from reflexio_agent.secrets import credential

MS = "https://login.microsoftonline.com/common/oauth2/v2.0/"
GOOGLE = "https://www.googleapis.com/auth/calendar."
MODES = ("busy", "read", "manage")


def configured(provider):
    if provider == "google" and not os.getenv("REFLEXIO_GOOGLE_CLIENT_SECRET"):
        return ""
    key = "GOOGLE" if provider == "google" else "MICROSOFT"
    return os.getenv(f"REFLEXIO_{key}_CLIENT_ID", "")


def authorize(provider, mode, *, check=lambda: None):
    client = configured(provider)
    if not client or mode not in MODES:
        raise ValueError("Configure the calendar desktop client first.")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    replies = []

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            if url.path != "/" or query.get("state") != [state]:
                self.send_error(400)
                return
            replies.append(query.get("code", [""])[0])
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Return to Reflexio Agent to check the connection.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 1
        google = provider == "google"
        host = "127.0.0.1" if google else "localhost"
        redirect = f"http://{host}:{server.server_port}/"
        endpoint = "https://accounts.google.com/o/oauth2/v2/auth" if google else MS + "authorize"
        if google:
            scope = (
                GOOGLE
                + "calendarlist.readonly "
                + GOOGLE
                + dict(busy="events.freebusy", read="events.readonly", manage="events")[mode]
            )
        else:
            scope = (
                "offline_access "
                + dict(
                    busy="Calendars.ReadBasic", read="Calendars.Read", manage="Calendars.ReadWrite"
                )[mode]
            )
        params = dict(
            client_id=client,
            response_type="code",
            redirect_uri=redirect,
            state=state,
            code_challenge=challenge,
            code_challenge_method="S256",
            scope=scope,
            prompt="select_account",
        )
        if google:
            params.update(access_type="offline", prompt="consent select_account")
        check()
        webbrowser.open(endpoint + "?" + urlencode(params))
        end = time.monotonic() + 180
        while not replies and time.monotonic() < end:
            check()
            server.handle_request()
        if not replies or not replies[0]:
            raise ValueError("Sign-in cancelled.")
    check()
    return exchange(
        provider,
        grant_type="authorization_code",
        code=replies[0],
        redirect_uri=redirect,
        code_verifier=verifier,
    )


def exchange(provider, **data):
    endpoint = MS + "token"
    if provider == "google":
        endpoint = "https://oauth2.googleapis.com/token"
        data["client_secret"] = os.environ["REFLEXIO_GOOGLE_CLIENT_SECRET"]
    response = httpx.post(endpoint, data=dict(data, client_id=configured(provider)), timeout=20)
    response.raise_for_status()
    return response.json()


def refresh(account):
    key = "calendar-" + account["key"]
    result = exchange(
        account["provider"], grant_type="refresh_token", refresh_token=credential("get", key)
    )
    if result.get("refresh_token"):
        credential("set", key, result["refresh_token"])
    return result["access_token"]
