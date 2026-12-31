import argparse
import getpass
import json
import logging
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

from filelock import FileLock

from reflexio_agent.components import apply, digest, propose, target, undo
from reflexio_agent.configuration import credential_slot, home, read_config, selected_slot, settings
from reflexio_agent.configuration.providers import check_key
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session, reap_scratch, run_failed
from reflexio_agent.interfaces.shared import send
from reflexio_agent.secrets import credential


def agent_main():
    os.umask(0o077)
    p = argparse.ArgumentParser(
        prog="reflexio-agent", description="Run without a command to open terminal chat."
    )
    modes = p.add_subparsers(dest="mode", required=True)
    modes.add_parser("setup", help="Set up the agent").add_argument(
        "--instructions", action="store_true", help="Create an optional personal AGENTS.md starter"
    )
    modes.add_parser("context", help="Inspect context usage for a chat").add_argument("session")
    tool = modes.add_parser("tool", help="Run a standalone tool in an isolated sandbox")
    tool.add_argument("name")
    tool.add_argument("argv", nargs=argparse.REMAINDER)
    modes.add_parser("desktop", help="Open the desktop app")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--demo", action="store_true", help="Try offline without an account")
    common.add_argument("--session-key", action="store_true", help="Prompt for a temporary API key")
    for name, description in [("chat", "Open terminal chat"), ("ask", "Print a single reply")]:
        sub = modes.add_parser(name, parents=[common], help=description, allow_abbrev=False)
        sub.add_argument("--session", metavar="ID", help="Resume a conversation")
        if name == "ask":
            sub.add_argument("message")
            sub.add_argument(
                "--json", action="store_true", help="Print the session ID and events as JSON"
            )
    actions = modes.add_parser("service", help="Run the agent service").add_subparsers(
        dest="action", required=True
    )
    actions.add_parser("restart", help="Restart the running service with its existing options")
    actions.add_parser("stop", help="Stop the running service")
    start = actions.add_parser(
        "start", parents=[common], help="Start the service", allow_abbrev=False
    )
    start.add_argument(
        "--host-commands",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Offer approved commands on this computer (default: enabled)",
    )
    sharing = start.add_mutually_exclusive_group()
    sharing.add_argument(
        "--local-only",
        dest="lan",
        action="store_false",
        help="Only allow connections on this computer",
    )
    sharing.add_argument(
        "--lan", dest="lan", action="store_true", help="Require a private network listener"
    )
    start.add_argument(
        "--https",
        nargs=2,
        metavar=("CERT", "KEY"),
        help="Also serve HTTPS on Wi-Fi with this PEM certificate and private key",
    )
    start.add_argument(
        "--https-port", type=int, default=8766, help="Wi-Fi HTTPS port (default: 8766)"
    )
    start.set_defaults(lan=None)
    start.add_argument("--port", type=int, default=8765, help="Listen on this port (default: 8765)")
    modes.add_parser("chatgpt", help="Manage your ChatGPT subscription").add_argument(
        "action", choices=["login", "logout", "models"]
    )
    modes.add_parser("key", help="Manage the current provider's API key").add_argument(
        "action", choices=["set", "delete", "status"]
    )
    components = modes.add_parser("component", help="Exchange components and manage candidates")
    actions = components.add_subparsers(dest="action", required=True)
    for name in ("apply", "undo"):
        actions.add_parser(name).add_argument(
            "id", metavar="CANDIDATE_ID" if name == "apply" else "MEMORY/NAME_OR_ID"
        )
    export = actions.add_parser("export")
    export.add_argument("kind")
    export.add_argument("name")
    actions.add_parser("import").add_argument("file", type=Path)

    package = modes.add_parser(
        "package", help="Inspect, verify and manage optional software on this host"
    )
    package.add_argument(
        "operation",
        choices=(
            "list",
            "inspect",
            "install",
            "disable",
            "enable",
            "rollback",
            "remove",
            "catalog",
            "evaluate",
            "export",
            "promote",
            "recall",
        ),
    )
    package.add_argument("subject", nargs="?")
    package.add_argument("--digest", help="Reviewed content digest")
    package.add_argument("--query", default="")
    package.add_argument("--cases", type=Path)
    package.add_argument("--baseline", type=Path)
    package.add_argument("--previous", help="Reviewed baseline digest")
    interface = modes.add_parser("interface", help="Manage optional pages on this host")
    interface.add_argument("operation", choices=("list", "remove", "restore", "save"))
    interface.add_argument("page", nargs="?")
    interface.add_argument("document", nargs="?", type=Path)
    modes.add_parser("reset-remote-access", help="Remove this host's passkey and remote devices")
    a = p.parse_args(sys.argv[1:] or ["chat"])
    if a.mode == "reset-remote-access":
        from reflexio_agent.interfaces.owner import reset_access

        reset_access(home())
        print("Remote access reset. Start the service and create a new passkey in Devices.")
        return
    if a.mode == "package":
        from reflexio_agent.components.exchange import main

        try:
            result = main(a)
            if a.operation in ("export", "promote"):
                print(json.dumps(result, ensure_ascii=False, separators=(",", ":")), end="")
            else:
                print(json.dumps(result, indent=2))
        except (ValueError, OSError, KeyError, TypeError, RuntimeError, RecursionError) as exc:
            p.error(str(exc))
        return
    if a.mode == "interface":
        from reflexio_agent.interfaces import pages

        try:
            pages.initialize()
            if a.operation == "list":
                installed = pages.names()
            else:
                if not a.page or (a.operation == "save") != bool(a.document):
                    p.error("Provide a page name. Only save requires an HTML file.")
                installed = pages.change(
                    a.operation, a.page, a.document.read_text() if a.document else ""
                )
            print("Installed pages:", ", ".join(installed) or "none")
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        return
    if a.mode == "context":
        try:
            folder = home() / "sessions" / str(UUID(a.session))
            if not (folder / "events.jsonl").is_file():
                p.error("Session not found")
            for event in Session(a.session).events():
                if event["kind"] in {"context", "rules_used", "usage", "cache_read", "request"}:
                    print(json.dumps(event))
                elif event["kind"] == "tool_result" and event["data"]["tool"] == "search_chats":
                    print(json.dumps(event))
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        return
    if a.mode == "tool":
        from reflexio_agent.tools import executable

        try:
            result = executable.run(a.name, a.argv)
        except (ValueError, OSError, RuntimeError) as exc:
            p.error(str(exc))
        print(result["output"], end="")
        if result["returncode"]:
            p.exit(1, result["exception_info"] or None)
        return
    if a.mode == "ask" and not a.message.strip():
        p.error("ask requires a non-empty message")
    if a.mode == "chat" and not a.demo and not a.session_key and sys.stdin.isatty():
        from reflexio_agent.configuration.setup import overview

        state = overview()
        if state["connections"][state["provider"]] == "Not set up" and not setup(p):
            return
    dispatch(p, a)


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


def dispatch(p, a):
    if a.mode in {"chat", "ask"}:
        reap_scratch()
    if a.mode == "desktop":
        from reflexio_agent.interfaces.connection import open_client

        open_client()
    elif a.mode == "setup" and a.instructions:
        from reflexio_agent.configuration.instructions import create_instruction_starter

        create_instruction_starter()
    elif a.mode == "setup":
        setup(p)
    elif a.mode == "chatgpt":
        from reflexio_agent.secrets import chatgpt

        if a.action == "models":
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
            with FileLock(internal(home(), "accounts.lock")):
                warning = (chatgpt.login if a.action == "login" else chatgpt.logout)()
            if warning:
                print(warning)
    elif a.mode == "key":
        config = settings()
        if config["provider"] == "server":
            p.error("Use reflexio-agent setup to manage your server key.")
        if config["provider"] == "chatgpt":
            p.error("Use reflexio-agent chatgpt login or reflexio-agent chatgpt logout")
        endpoint = config["base_url"]
        provider = config["provider"]
        slot = selected_slot(config, provider, endpoint)
        name = config.get("accounts", {}).get(provider, {}).get(slot, "System default")
        value = getpass.getpass(f"API key for {name} ({endpoint}): ") if a.action == "set" else ""
        if a.action == "set":
            check_key(provider, value)
        with FileLock(internal(home(), "accounts.lock")):
            if slot and slot not in read_config().get("accounts", {}).get(provider, {}):
                p.error("The selected account was removed.")
            result = credential(a.action, credential_slot(config, provider, endpoint), value)
        print(("Configured" if result else "Missing") if a.action == "status" else "Updated")
    elif a.mode == "component" and a.action in {"apply", "undo"}:
        print((apply if a.action == "apply" else undo)(a.id)["name"])
    elif a.mode == "component" and a.action == "export":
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
    elif a.mode == "component" and a.action == "import":
        item = json.loads(a.file.read_text())
        if item["contract"] != 1 or digest(item["body"]) != item["sha256"]:
            p.error("Incompatible bundle or digest mismatch")
        print(propose(item["kind"], item["name"], item["body"], item.get("evidence", [])))
    elif a.mode == "service" and a.action in {"restart", "stop"}:
        from reflexio_agent.interfaces.service import control

        control(a.action)
    else:
        secret = (
            (settings()["base_url"], getpass.getpass("Session API key: ")) if a.session_key else ""
        )
        if a.mode == "service":
            from reflexio_agent.interfaces.web import serve

            logging.basicConfig(stream=sys.stdout)
            logging.getLogger("reflexio_agent.conversation_learning").setLevel(logging.INFO)
            if a.https and a.lan is False:
                p.error("--https requires Wi-Fi sharing; remove --local-only")
            if a.https and not 0 <= a.https_port <= 65535:
                p.error("--https-port must be between 0 and 65535")
            if serve(
                a.port,
                a.demo,
                secret,
                lan=True if a.https else a.lan,
                https=a.https,
                https_port=a.https_port,
                host_commands=a.host_commands,
                restartable=not a.session_key,
            ):
                os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])
        elif a.mode == "chat":
            from reflexio_agent.interfaces.terminal import chat

            chat(a.session, a.demo, secret)
        else:
            s = Session(a.session or str(uuid4()))
            previous_runs = {e["run"] for e in s.events()}
            from reflexio_agent.interfaces.terminal import terminal_host_prompt

            host_prompt = terminal_host_prompt()
            send(
                s,
                a.message,
                a.demo,
                secret,
                capabilities=Capabilities(
                    local_results=True,
                    host_prompt=host_prompt,
                    vault_access=True,
                    chat_recall=True,
                    manage_tools=True,
                ),
            )
            # Recovery can append a failure for an older run during this request.
            events = [e for e in s.events() if e["run"] not in previous_runs]
            if not a.json:
                for item in events:
                    if item["kind"] == "assistant":
                        from reflexio_agent.interfaces.rich_reply import terminal_reply

                        print(terminal_reply(item["data"]))
                    elif item["kind"] == "local_result":
                        from reflexio_agent.interfaces.terminal import local_text

                        print(local_text(s, item["data"]))
                    elif item["kind"] == "notice":
                        print(item["data"])
                    elif item["kind"] == "tool_result":
                        from rich.console import Console

                        from reflexio_agent.interfaces.terminal import tool_forecast_table

                        if (table := tool_forecast_table(item["data"])) is not None:
                            Console().print(table)
                    elif item["kind"] in {"skill_updated", "subagent_updated"}:
                        kind = item["kind"].removesuffix("_updated")
                        data = item["data"]
                        action = "Removed" if data.get("removed") else "Saved"
                        print(
                            f"{action} {kind} {data.get(kind)} · /undo {data.get('change')}",
                            file=sys.stderr,
                        )
                    elif item["kind"] == "candidates":
                        for candidate in item["data"]:
                            print(f"Review proposal with /show {candidate}", file=sys.stderr)
                    elif item["kind"] == "learning_warning":
                        print(item["data"], file=sys.stderr)
                    elif item["kind"] == "memory_updated":
                        data = item["data"]
                        action = "Removed" if data.get("removed") else "Saved"
                        print(f"{action} memory {data.get('memory')}", file=sys.stderr)
                    elif run_failed(item):
                        print(item["data"], file=sys.stderr)
            else:
                for item in events:
                    if item["kind"] == "workflow_checkpoint":
                        item["data"] = None
                print(json.dumps({"session": s.id, "events": events}))
            if any(run_failed(e) for e in events):
                raise SystemExit(1)
