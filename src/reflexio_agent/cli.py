import argparse
import getpass
import json
import os
from pathlib import Path
from uuid import uuid4

from reflexio_agent.components import apply, digest, propose, target, undo
from reflexio_agent.configuration import settings
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.shared import send
from reflexio_agent.secrets import credential


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(prog="reflexio")
    modes = p.add_subparsers(dest="mode", required=True)
    for name in ("web", "terminal", "ask"):
        sub = modes.add_parser(name)
        sub.add_argument("--demo", action="store_true", help="Offline deterministic chat fixture")
        sub.add_argument("--session-key", action="store_true", help="Prompt for a process-only key")
        if name == "web":
            sub.add_argument("--port", type=int, default=8765)
        else:
            sub.add_argument("--session")
        if name == "ask":
            sub.add_argument("message")
    modes.add_parser("key").add_argument(
        "action", choices=["set", "delete", "status"], nargs="?", default="set"
    )
    for name in ("apply", "undo"):
        modes.add_parser(name).add_argument("id")
    sub = modes.add_parser("export")
    sub.add_argument("kind")
    sub.add_argument("name")
    modes.add_parser("import").add_argument("file", type=Path)
    a = p.parse_args()
    if a.mode == "key":
        value = getpass.getpass("Provider API key: ") if a.action == "set" else ""
        result = credential(a.action, settings()["base_url"], value)
        print(("Configured" if result else "Missing") if a.action == "status" else "Updated")
    elif a.mode in {"apply", "undo"}:
        print((apply if a.mode == "apply" else undo)(a.id)["name"])
    elif a.mode == "export":
        body = target(a.kind, a.name).read_text()
        print(
            json.dumps(
                {
                    "contract": 1,
                    "kind": a.kind,
                    "name": a.name,
                    "body": body,
                    "sha256": digest(body),
                }
            )
        )
    elif a.mode == "import":
        item = json.loads(a.file.read_text())
        if item["contract"] != 1 or digest(item["body"]) != item["sha256"]:
            p.error("Incompatible bundle or digest mismatch")
        print(propose(item["kind"], item["name"], item["body"], item.get("evidence", [])))
    else:
        secret = (
            (settings()["base_url"], getpass.getpass("Session API key: ")) if a.session_key else ""
        )
        if a.mode == "web":
            from reflexio_agent.interfaces.web import serve

            serve(a.port, a.demo, secret)
        elif a.mode == "terminal":
            from reflexio_agent.interfaces.terminal import chat

            chat(a.session, a.demo, secret)
        else:
            s = Session(a.session or str(uuid4()))
            offset = len(s.events())
            send(s, a.message, a.demo, secret)
            print(json.dumps({"session": s.id, "events": s.events()[offset:]}))
            if any(
                e["kind"] == "finished" and e["data"] != "complete" for e in s.events()[offset:]
            ):
                raise SystemExit(1)
