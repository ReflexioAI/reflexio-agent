"""Read the agent's saved components for the dashboard."""

from stat import S_ISREG

from reflexio_agent.components import FILES, target
from reflexio_agent.configuration import home
from reflexio_agent.tools.reusable import inventory, tool_path

MAX_BODY = 200_000


def entries(kind):
    folder = home() / kind
    paths = folder.glob("*.md" if kind == "memory" else "*/" + FILES[kind])
    names = [(path.stem if kind == "memory" else path.parent.name, "installed") for path in paths]
    if kind == "tools":
        names.extend((name, "generated") for name in inventory())
    items = [item for name, source in names if (item := entry(kind, name, source, detail=False))]
    return sorted(items, key=lambda item: (-item["updated"], item["name"], item["source"]))


def entry(kind, name, source, *, detail=True):
    try:
        path = (
            tool_path(name, existing=True)
            if kind == "tools" and source == "generated"
            else target(kind, name)
        )
        info = path.stat()
        if not S_ISREG(info.st_mode) or info.st_size > MAX_BODY:
            return None
        item = {"name": name, "source": source, "updated": info.st_mtime}
        if detail:
            with path.open("rb") as stream:
                body = stream.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                return None
            item["body"] = body.decode()
        return item
    except (OSError, ValueError):
        return None
