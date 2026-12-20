import json
from itertools import islice
from uuid import uuid4

from reflexio_agent.components import apply, show, undo
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core import session_notes
from reflexio_agent.core.capabilities import NO_CAPABILITIES, Capabilities
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import executable
from reflexio_agent.tools.reusable import inventory


def sessions():
    return [
        p.name
        for p in sorted(
            (home() / "sessions").glob("*"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        if not p.is_symlink()
        and p.is_dir()
        and not (p / "deleted").exists()
        and not (p / "archived").exists()
    ]


def _record(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None  # Skip unreadable records so valid proposals stay listed.


def candidates():
    return sorted(
        (internal(home(), "learning") / "candidates").glob("*"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


def send(
    session,
    text,
    demo=False,
    secret: str | tuple[str, str] = "",
    image=None,
    reservation=None,
    config=None,
    learning_worker=None,
    title_worker=None,
    document=None,
    document_size=0,
    document_bytes=None,
    capabilities: Capabilities = NO_CAPABILITIES,
):
    cmd, _, arg = text.partition(" ")
    if text.strip() == "/summarize":
        if capabilities.vault_access:
            session_notes.summarize(session, secret, config, demo=demo, reservation=reservation)
        else:
            session.add(str(uuid4()), "notice", "Save session notes from chat on the agent host.")
    elif cmd in {"/extract", "/tune"}:
        run(
            session,
            "",
            demo,
            tune=cmd == "/tune",
            capabilities=capabilities,
            secret=secret,
            reservation=reservation,
            config=config,
            extract_only=cmd == "/extract",
        )
    elif cmd in {"/candidates", "/show", "/apply", "/undo", "/library"}:
        if cmd == "/candidates":
            # Learned skills install directly; their records stay available to /show and /undo.
            pending = (
                (p, i)
                for p in candidates()
                if isinstance(i := _record(p), dict)
                and {"kind", "name"} <= i.keys()
                and not i.get("installed")
            )
            value = "\n".join(f"{p.name}  {i['kind']}/{i['name']}" for p, i in islice(pending, 50))
        elif cmd == "/show":
            try:
                value = show(arg.strip())
            except (FileNotFoundError, ValueError) as exc:
                value = "Entry not found." if isinstance(exc, FileNotFoundError) else str(exc)
        elif cmd == "/library":
            names = [
                f"memory/{p.stem}" if k == "memory" else str(p.relative_to(home()))
                for k in ("skills", "memory", "workflows", "subagents", "tools")
                for p in (home() / k).glob("*.md" if k == "memory" else "*/*")
                if p.is_file()
            ]
            names.extend(f"tools/{name}" for name in executable.names())
            value = "\n".join(sorted([*names, *(f"tools/{name}.json" for name in inventory())]))
        else:
            try:
                item = (apply if cmd == "/apply" else undo)(arg.strip())
                value = f"{cmd[1:]} {item['kind']}/{item['name']}"
            except ValueError as exc:
                value = str(exc)
        session.add(str(uuid4()), "notice", value or "No entries.")
    else:
        run(
            session,
            text,
            demo,
            secret=secret,
            image=image,
            reservation=reservation,
            config=config,
            learning_worker=learning_worker,
            title_worker=title_worker,
            document=document,
            document_size=document_size,
            document_bytes=document_bytes,
            capabilities=capabilities,
        )


def stop(session: Session, run: str | None = None):
    session.cancel_latest_run(run)
