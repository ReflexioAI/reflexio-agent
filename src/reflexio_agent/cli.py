import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from reflexio_agent.components import apply, digest, propose, target, undo
from reflexio_agent.configuration import settings
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.shared import send
from reflexio_agent.secrets import credential


def agent_main():
    """Everyday interface. Advanced subcommands share the original dispatcher."""
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        return main("reflexio-agent")
    os.umask(0o077)
    p = argparse.ArgumentParser(
        prog="reflexio-agent",
        description="Chat with your personal agent.",
        epilog=(
            "Start the service with reflexio-agent service start. "
            "List all commands with reflexio-agent commands."
        ),
        allow_abbrev=False,
    )
    modes = p.add_mutually_exclusive_group()
    for flag, help_text in [
        ("setup", "Choose a subscription or API key"),
        ("web", "Start the web chat"),
        ("serve", "Run the agent service"),
        ("desktop", "Open the desktop app"),
    ]:
        modes.add_argument(
            "--" + flag, dest="mode", action="store_const", const=flag, help=help_text
        )
    modes.add_argument("--ask", metavar="MESSAGE", help="Ask once and print the answer")
    p.add_argument("--demo", action="store_true", help="Try chat without an account")
    p.add_argument("--lan", action="store_true", help="Share the agent on trusted Wi-Fi")
    p.set_defaults(mode="terminal", session=None, session_key=False)
    a = p.parse_args()
    if a.mode == "desktop" and a.demo:
        p.error("Use reflexio-agent service start --demo to run an offline agent")
    if a.mode == "setup" and a.demo:
        p.error("--demo applies to chat")
    if a.ask is not None:
        if not a.ask.strip():
            p.error("--ask needs a message")
        a.mode, a.message = "ask", a.ask
    if a.lan and a.mode not in {"web", "serve"}:
        p.error("Use reflexio-agent service start --lan or reflexio-agent --web --lan")
    a.port = 8765
    if a.mode == "terminal" and not a.demo and sys.stdin.isatty():
        from reflexio_agent.configuration.setup import overview

        state = overview()
        if state["connections"][state["provider"]] == "Not set up":
            if not setup(p):
                return
    dispatch(p, a, plain=True)


def main(prog="reflexio"):
    os.umask(0o077)
    p = argparse.ArgumentParser(prog=prog)
    modes = p.add_subparsers(dest="mode", required=True)
    modes.add_parser("setup", help="Set up your model connection")
    chat_options = argparse.ArgumentParser(add_help=False)
    chat_options.add_argument(
        "--demo", action="store_true", help="Offline deterministic chat fixture"
    )
    chat_options.add_argument(
        "--session-key", action="store_true", help="Prompt for a process-only key"
    )
    server_options = argparse.ArgumentParser(add_help=False, parents=[chat_options])
    server_options.add_argument(
        "--lan", action="store_true", help="Allow connections from other devices on trusted Wi-Fi"
    )
    server_options.add_argument(
        "--port", type=int, default=8765, help="Listen on this port (default: 8765)"
    )
    service = modes.add_parser("service", help="Manage the agent service")
    actions = service.add_subparsers(required=True)
    start = actions.add_parser("start", parents=[server_options], help="Start the agent service")
    start.set_defaults(mode="serve")
    modes.add_parser("desktop")
    for name in ("web", "serve"):
        modes.add_parser(name, parents=[server_options])
    for name in ("terminal", "ask"):
        sub = modes.add_parser(name, parents=[chat_options])
        sub.add_argument("--session")
        if name == "ask":
            sub.add_argument("message")
    for action in ("login", "logout", "models"):
        modes.add_parser(action).add_argument("provider", choices=["chatgpt"])
    modes.add_parser("key").add_argument(
        "action", choices=["set", "delete", "status"], nargs="?", default="set"
    )
    for name in ("apply", "undo"):
        modes.add_parser(name).add_argument("id")
    sub = modes.add_parser("export")
    sub.add_argument("kind")
    sub.add_argument("name")
    modes.add_parser("import").add_argument("file", type=Path)
    if prog == "reflexio-agent" and sys.argv[1:] == ["commands"]:
        p.print_help()
        return
    dispatch(p, p.parse_args())


def setup(p):
    from reflexio_agent.interfaces.setup import wizard

    try:
        return wizard()
    except (EOFError, KeyboardInterrupt):
        p.exit(1, "Setup cancelled.\n")
    except Exception as exc:
        p.exit(
            1,
            str(exc) + "\n"
            if isinstance(exc, (RuntimeError, ValueError))
            else "Setup failed. Check the OS keychain and provider connection.\n",
        )


def dispatch(p, a, plain=False):
    if a.mode == "desktop":
        from reflexio_agent.interfaces.connection import open_client

        open_client()
    elif a.mode == "setup":
        setup(p)
    elif a.mode in {"login", "logout", "models"}:
        from reflexio_agent.secrets import chatgpt

        if a.mode == "models":
            import httpx

            response = httpx.get(
                chatgpt.API + "/models",
                headers={"Authorization": "Bearer " + chatgpt.access_token()},
            )
            response.raise_for_status()
            for model in response.json()["models"]:
                if model.get("visibility") == "list":
                    print(model["slug"], model.get("display_name", ""))
        else:
            warning = (chatgpt.login if a.mode == "login" else chatgpt.logout)()
            if warning:
                print(warning)
    elif a.mode == "key":
        config = settings()
        if config["provider"] == "chatgpt":
            p.error("Use reflexio login chatgpt or reflexio logout chatgpt")
        endpoint = config["base_url"]
        value = getpass.getpass(f"API key for {endpoint}: ") if a.action == "set" else ""
        result = credential(a.action, endpoint, value)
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
        if a.mode in {"web", "serve"}:
            from reflexio_agent.interfaces.web import serve

            serve(a.port, a.demo, secret, lan=a.lan)
        elif a.mode == "terminal":
            from reflexio_agent.interfaces.terminal import chat

            chat(a.session, a.demo, secret)
        else:
            s = Session(a.session or str(uuid4()))
            offset = len(s.events())
            send(s, a.message, a.demo, secret)
            events = s.events()[offset:]
            if plain:
                for item in events:
                    if item["kind"] in {"assistant", "notice"}:
                        print(item["data"])
                    elif item["kind"] == "finished" and item["data"] != "complete":
                        print(item["data"], file=sys.stderr)
            else:
                print(json.dumps({"session": s.id, "events": events}))
            if any(
                e["kind"] == "finished" and e["data"] != "complete" for e in s.events()[offset:]
            ):
                raise SystemExit(1)
