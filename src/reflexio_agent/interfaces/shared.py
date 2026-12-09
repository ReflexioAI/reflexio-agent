import json
from uuid import UUID, uuid4

from reflexio_agent.components import apply, undo
from reflexio_agent.configuration import home
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session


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


def candidates():
    return sorted(
        (home() / "learning" / "candidates").glob("*"),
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
):
    cmd, _, arg = text.partition(" ")
    if cmd in {"/extract", "/tune"}:
        run(
            session,
            "",
            demo,
            tune=cmd == "/tune",
            secret=secret,
            reservation=reservation,
            config=config,
            extract_only=cmd == "/extract",
        )
    elif cmd in {"/candidates", "/show", "/apply", "/undo", "/library"}:
        if cmd == "/candidates":
            value = "\n".join(
                f"{p.name}  {i['kind']}/{i['name']}"
                for p in candidates()[:50]
                if (i := json.loads(p.read_text()))
            )
        elif cmd == "/show":
            value = (home() / "learning" / "candidates" / str(UUID(arg))).read_text()
        elif cmd == "/library":
            value = "\n".join(
                str(p.relative_to(home()))
                for k in ("skills", "memory", "workflows", "subagents", "tools")
                for pattern in (("*/*", "*.md") if k == "memory" else ("*/*",))
                for p in (home() / k).glob(pattern)
                if p.is_file()
            )
        else:
            item = (apply if cmd == "/apply" else undo)(arg)
            value = f"{cmd[1:]} {item['kind']}/{item['name']}"
        session.add(str(uuid4()), "notice", value or "No entries.")
    else:
        run(session, text, demo, secret=secret, image=image, reservation=reservation, config=config)


def stop(session: Session):
    starts = [e for e in session.events() if e["kind"] == "started"]
    if starts:
        (session.path / ("cancel-" + starts[-1]["run"])).touch()
