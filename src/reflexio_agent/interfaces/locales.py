import json
from functools import cache
from pathlib import Path

from reflexio_agent.components.packages import available


@cache
def catalogs():
    directory = Path(__file__).with_name("assets") / "locales"
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    }


def _encode(locales):
    encoded = json.dumps(locales, ensure_ascii=False).replace("<", "\\u003c")
    return f"const interfaceLocales = {encoded};\n".encode()


@cache
def _factory_script():
    return _encode(catalogs())


def locale_script() -> bytes:
    overrides = {
        pack["tag"]: {
            "label": pack["label"],
            "messages": {**catalogs().get(pack["tag"], {}).get("messages", {}), **pack["messages"]},
        }
        for _, pack, _ in available("language")
    }
    return _encode({**catalogs(), **overrides}) if overrides else _factory_script()
