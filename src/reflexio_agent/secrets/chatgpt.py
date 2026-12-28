"""Local Sign in with ChatGPT using OpenID Connect and PKCE."""

import base64
import hashlib
import json
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx
import jwt
from filelock import FileLock

from reflexio_agent.configuration import credential_slot, home, read_config
from reflexio_agent.configuration.storage import internal
from reflexio_agent.secrets import MissingCredential, check_credential_wait, credential

ISSUER = "https://auth.openai.com"
API = "https://api.openai.com/v1"
SCOPE = "chatgpt.tokens.use.direct"


def host():
    path = internal(home(), "chatgpt-host")
    with FileLock(internal(home(), "chatgpt-host.lock")):
        if not path.exists():
            path.write_text("urn:uuid:" + str(uuid4()))
        return path.read_text().strip()


def exchange(**params):
    response = httpx.post(ISSUER + "/api/accounts/oauth/token", data={"resource": API, **params})
    response.raise_for_status()
    return response.json()


def save(account, tokens, previous):
    scope = tokens.get("scope", previous.get("scope", ""))
    if SCOPE not in scope.split():
        raise ValueError("ChatGPT plan permission was not granted")
    record = {**previous, **tokens, "scope": scope, "expires": time.time() + tokens["expires_in"]}
    if not record.get("refresh_token") or not record.get("access_token"):
        raise ValueError("ChatGPT did not issue renewable credentials. Sign in again.")
    credential("set", account, json.dumps(record))


def selected_account(config=None):
    return credential_slot(
        read_config() if config is None else config, "chatgpt", "chatgpt:" + host()
    )


def login(account=None):
    account = account or selected_account()
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    callback: dict[str, list[str]] = {}

    class Callback(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path)
            query = parse_qs(path.query)
            if path.path != "/auth/callback" or query.get("state") != [state]:
                self.send_error(400)
                return
            callback.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Return to reflexio agent to finish sign-in.")

    with (
        FileLock(internal(home(), "chatgpt-auth.lock")),
        ThreadingHTTPServer(("127.0.0.1", 0), Callback) as srv,
    ):
        previous = json.loads(
            credential("get", account) or credential("get", account + ":registration") or "{}"
        )
        redirect = f"http://127.0.0.1:{srv.server_port}/auth/callback"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        params = dict(
            client_id=previous.get("client_id", "dynamic_agent_client"),
            ext_agent_host_id=host(),
            redirect_uri=redirect,
            scope="openid profile email offline_access resource.invoke " + SCOPE,
            resource=API,
            response_type="code",
            nonce=nonce,
            state=state,
            code_challenge_method="S256",
            code_challenge=challenge.decode().rstrip("="),
        )
        if not previous:
            params["agent_name_hint"] = "reflexio agent"
        url = ISSUER + "/api/accounts/authorize?" + urlencode(params)
        print("Continue with ChatGPT in your browser:\n" + url, flush=True)
        webbrowser.open(url)
        srv.timeout = 1
        deadline = time.monotonic() + 180
        while not callback and time.monotonic() < deadline:
            srv.handle_request()
        if "error" in callback or "code" not in callback:
            raise ValueError("ChatGPT sign-in cancelled or timed out")
        client = previous.get("client_id") or callback.get("client_id", [""])[0]
        if not client or client == "dynamic_agent_client":
            raise ValueError("Missing issued ChatGPT client ID")
        tokens = exchange(
            client_id=client,
            code=callback["code"][0],
            redirect_uri=redirect,
            code_verifier=verifier,
            grant_type="authorization_code",
        )
        jwks = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json")
        key = jwks.get_signing_key_from_jwt(tokens["id_token"])
        claims = jwt.decode(
            tokens["id_token"],
            key.key,
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=client,
            options={"require": ["exp", "sub", "nonce"]},
        )
        if claims["nonce"] != nonce or claims["sub"] != previous.get("sub", claims["sub"]):
            raise ValueError("ChatGPT identity did not match the sign-in attempt")
        save(account, tokens, {"client_id": client, "sub": claims["sub"]})


def access_token() -> str:
    return grant()[1]


def grant(expected: tuple[str, str] | None = None, account=None) -> tuple[tuple[str, str], str]:
    account = account or selected_account()
    with FileLock(internal(home(), "chatgpt-auth.lock")):
        check_credential_wait()
        stored = credential("get", account)
        check_credential_wait()
        if not stored:
            raise MissingCredential("Run reflexio-agent chatgpt login first")
        record = json.loads(stored)
        identity = (record["sub"], record["client_id"])
        if expected is not None and identity != expected:
            raise ValueError("ChatGPT account changed during this turn")
        if record["expires"] > time.time() + 60:
            return identity, record["access_token"]
        tokens = exchange(
            grant_type="refresh_token",
            refresh_token=record["refresh_token"],
            client_id=record["client_id"],
        )
        save(account, tokens, record)
        return identity, tokens["access_token"]


def logout(account=None, *, forget=False):
    with FileLock(internal(home(), "chatgpt-auth.lock")):
        account = account or selected_account()
        if forget and credential("get", account + ":registration"):
            credential("delete", account + ":registration")
        stored = credential("get", account)
        if stored:
            record = json.loads(stored)
            registration = {"sub": record["sub"], "client_id": record["client_id"]}
            if not forget:
                credential("set", account + ":registration", json.dumps(registration))
            warning = None
            try:
                response = httpx.post(
                    ISSUER + "/api/accounts/oauth/revoke",
                    data={
                        "token": record["refresh_token"],
                        "token_type_hint": "refresh_token",
                        "client_id": record["client_id"],
                    },
                )
                response.raise_for_status()
            except (httpx.HTTPError, KeyError):
                warning = (
                    "Remote revocation unconfirmed. Disconnect reflexio agent in ChatGPT settings."
                )
            credential("delete", account)
            return warning
