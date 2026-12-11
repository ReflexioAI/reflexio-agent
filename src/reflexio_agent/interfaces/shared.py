import json
from uuid import uuid4

from reflexio_agent.components import apply, show, undo
from reflexio_agent.configuration import home
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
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
    learning_worker=None,
    html_preview=False,
    browser_prompt=None,
    host_prompt=None,
    review_host=False,
    paired_chrome=None,
    app_access=False,
    title_worker=None,
    vault_access=True,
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
            html_preview=html_preview,
            browser_prompt=browser_prompt,
            paired_chrome=paired_chrome,
            host_prompt=host_prompt,
            review_host=review_host,
            app_access=app_access,
            title_worker=title_worker,
            vault_access=vault_access,
        )


def stop(session: Session):
    starts = [e for e in session.events() if e["kind"] == "started"]
    if starts:
        (session.path / ("cancel-" + starts[-1]["run"])).touch()
