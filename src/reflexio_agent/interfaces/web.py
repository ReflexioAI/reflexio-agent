import base64
import json
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from filelock import FileLock, Timeout

from reflexio_agent.configuration import home, settings
from reflexio_agent.configuration.setup import configure, overview
from reflexio_agent.core.sessions import Session, pin_session, sidebar_sessions
from reflexio_agent.interfaces.shared import send, sessions, stop
from reflexio_agent.models.choices import choices, for_turn
from reflexio_agent.secrets import credential

REPOSITORY_URL = "https://github.com/ReflexioAI/reflexio-agent"
# Enable with the release that makes the repository public.
REPOSITORY_PUBLIC = False


def star_prompt_after(root: Path) -> float:
    first_launch = root / "first-desktop-launch"
    try:
        first_launch.touch(exist_ok=False)
    except FileExistsError:
        pass
    except OSError:
        return 0
    try:
        return first_launch.stat().st_mtime + 7 * 24 * 3600
    except OSError:
        return 0


def serve(port, demo, secret, desktop=False):
    token = secrets.token_urlsafe(32)

    ui = Path(__file__).parent
    themes = ("system", "light", "dark")
    preference = home() / "appearance"
    root = preference.parent
    star_seen = root / "github-star-seen"
    prompt_after = star_prompt_after(root) if desktop and REPOSITORY_PUBLIC else 0
    prompt_lock = FileLock(root / "github-star.lock", timeout=1)
    reservation_file = root / "github-star-reservation"
    repository_label = "Star on GitHub" if REPOSITORY_PUBLIC else "Open private GitHub repository"
    assets = {
        "/assets/composer.js": "text/javascript",
        "/assets/chat.css": "text/css",
        "/assets/logo-light.svg": "image/svg+xml",
        "/assets/logo-dark.svg": "image/svg+xml",
        "/assets/ibm-plex-sans-latin-wght-normal.woff2": "font/woff2",
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def reply(self, code, data, content="application/json"):
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", content)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.connection.getsockname()[1]}"

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, {})
            path = urlsplit(self.path).path
            if path in assets:
                return self.reply(200, (ui / path[1:]).read_bytes(), assets[path])
            if path == "/":
                try:
                    theme = preference.read_text()
                except FileNotFoundError:
                    theme = "system"
                if theme not in themes:
                    theme = "system"
                return self.reply(
                    200,
                    (ui / "chat.html")
                    .read_bytes()
                    .replace(b"{{theme}}", theme.encode())
                    .replace(b"{{desktop}}", str(desktop).lower().encode())
                    .replace(b"{{star_prompt}}", str(prompt_after).encode())
                    .replace(b"{{repository}}", REPOSITORY_URL.encode())
                    .replace(b"{{repository_label}}", repository_label.encode()),
                    "text/html; charset=utf-8",
                )
            if self.headers.get("Authorization") != "Bearer " + token:
                return self.reply(403, {})
            if path == "/models":
                return self.reply(200, choices(settings()))
            if path == "/settings":
                try:
                    return self.reply(200, {**overview(), "session_key": bool(secret)})
                except Exception:
                    return self.reply(
                        409, {"error": "Check your local configuration and environment overrides."}
                    )
            if path == "/sidebar":
                return self.reply(200, sidebar_sessions())
            if path == "/sessions":
                return self.reply(200, sessions())
            try:
                parts = path.strip("/").split("/")
                s = Session(parts[0])
                if len(parts) == 1:
                    rows = s.events()
                    partial = s.path / "partial.txt"
                    try:
                        rows.append({"kind": "draft", "data": partial.read_text()})
                    except FileNotFoundError:
                        pass
                    return self.reply(200, rows)
                if len(parts) == 2 and parts[1].endswith(".png"):
                    file = s.path / "artifacts" / (UUID(parts[1][:-4]).hex + ".png")
                    return self.reply(200, file.read_bytes(), "image/png")
            except (ValueError, OSError):
                pass
            self.reply(404, {})

        def do_POST(self):
            if (
                not self.allowed()
                or self.headers.get("Authorization") != "Bearer " + token
                or self.headers.get("Origin") != "http://" + str(self.headers.get("Host"))
                or self.headers.get("Content-Type")
                != ("application/octet-stream" if self.path == "/dictation" else "application/json")
            ):
                return self.reply(403, {})
            try:
                size = int(self.headers["Content-Length"])
                if self.path == "/dictation":
                    from reflexio_agent.interfaces.dictation import MAX_BYTES, transcribe

                    if not 0 < size <= MAX_BYTES or size % 2:
                        return self.reply(413, {"error": "Record up to two minutes at a time."})
                    try:
                        transcript = transcribe(self.rfile.read(size))
                    except BlockingIOError as exc:
                        return self.reply(409, {"error": str(exc)})
                    except Exception:
                        return self.reply(
                            503,
                            {
                                "error": "Local transcription failed. "
                                "The first recording needs a speech model download."
                            },
                        )
                    return self.reply(200, {"text": transcript})
                if not 0 < size < 1500000:
                    return self.reply(413, {})
                args = json.loads(self.rfile.read(size))
                if self.path in {"/star-prompt", "/star-displayed", "/star-release"}:
                    now = time.time()
                    if not prompt_after or now < prompt_after:
                        return self.reply(200, None)
                    try:
                        with prompt_lock:
                            if self.path == "/star-prompt":
                                if star_seen.exists():
                                    return self.reply(200, None)
                                if reservation_file.exists():
                                    expires = reservation_file.stat().st_mtime + 30
                                    if now < expires:
                                        return self.reply(200, {"retry": expires})
                                ticket = uuid4().hex
                                reservation_file.write_text(ticket)
                                return self.reply(200, {"ticket": ticket, "expires": now + 30})
                            if (
                                reservation_file.exists()
                                and reservation_file.read_text() == args["ticket"]
                            ):
                                if self.path == "/star-displayed":
                                    star_seen.touch()
                                reservation_file.unlink()
                    except (OSError, Timeout):
                        return self.reply(200, None)
                    return self.reply(200, True)
                if self.path == "/visit-repository":
                    if desktop and not webbrowser.open_new_tab(REPOSITORY_URL):
                        return self.reply(503, {"error": "Could not open the system browser."})
                    if REPOSITORY_PUBLIC:
                        try:
                            star_seen.touch()
                        except OSError:
                            pass
                    return self.reply(200, True)
                if self.path == "/settings":
                    if secret:
                        return self.reply(
                            409,
                            {"error": "Restart without --session-key to manage saved connections."},
                        )
                    try:
                        warning = configure(args["provider"], args["action"], args.get("value", ""))
                    except (ValueError, RuntimeError) as exc:
                        return self.reply(400, {"error": str(exc)})
                    except Exception:
                        return self.reply(
                            409,
                            {"error": "Check your OS keychain and provider connection."},
                        )
                    return self.reply(200, {"saved": True, "warning": warning})
                if self.path == "/pin":
                    try:
                        pin_session(args["id"], args["pinned"])
                    except FileNotFoundError:
                        return self.reply(404, {"error": "Conversation not found."})
                    return self.reply(200, {"pinned": args["pinned"]})
                if self.path == "/appearance":
                    theme = args["theme"]
                    if theme not in themes:
                        raise ValueError()
                    with NamedTemporaryFile(dir=preference.parent, delete=False, mode="w") as tmp:
                        tmp.write(theme)
                    Path(tmp.name).replace(preference)
                    return self.reply(200, theme)
                if self.path == "/credential":
                    config = settings()
                    if config["provider"] == "chatgpt":
                        return self.reply(409, {"status": "Use reflexio login chatgpt."})
                    action = args.get("action")
                    if action not in {"set", "status", "delete"}:
                        raise ValueError()
                    try:
                        value = credential(action, config["base_url"], args.get("value", ""))
                    except Exception:
                        return self.reply(
                            409, {"status": "Keychain unavailable. Use --session-key."}
                        )
                    return self.reply(
                        200,
                        {
                            "status": ("Configured" if value else "Missing")
                            if action == "status"
                            else "Updated"
                        },
                    )
                s = Session(args.get("id") or str(uuid4()))
                if self.path == "/stop":
                    stop(s)
                elif self.path == "/send":
                    text = args["text"]
                    if not isinstance(text, str) or not text.strip():
                        raise ValueError()

                    try:
                        config = for_turn(settings(), args.get("selection"))
                    except ValueError as exc:
                        return self.reply(400, {"error": str(exc)})
                    attachment = args.get("png")
                    if attachment:
                        image = base64.b64decode(attachment, validate=True)
                        if len(image) > 1000000 or not image.startswith(b"\x89PNG\r\n\x1a\n"):
                            raise ValueError("Expected a PNG image under 1 MB")
                    else:
                        image = None

                    reservation = FileLock(str(s.path / "run.lock"), thread_local=False)
                    try:
                        reservation.acquire(timeout=0)
                    except Timeout:
                        return self.reply(409, {"error": "Conversation is busy"})

                    def work():
                        try:
                            send(s, text, demo, secret, image, reservation, config)
                        except Exception as exc:
                            s.add(str(uuid4()), "notice", type(exc).__name__)
                        finally:
                            reservation.release()

                    threading.Thread(target=work, daemon=True).start()
                elif self.path != "/new":
                    return self.reply(404, {})
                self.reply(200, s.id)
            except (ValueError, KeyError, TypeError):
                self.reply(400, {})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Reflexio · http://127.0.0.1:{server.server_port}/#{token}", flush=True)
    if desktop:
        from reflexio_agent.interfaces.desktop import open_window

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            open_window(f"http://127.0.0.1:{server.server_port}/#{token}")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
    else:
        server.serve_forever()
