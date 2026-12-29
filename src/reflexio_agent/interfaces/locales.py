import json
from functools import cache
from pathlib import Path


@cache
def catalogs():
    directory = Path(__file__).with_name("assets") / "locales"
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    }


@cache
def locale_script() -> bytes:
    return f"const interfaceLocales = {json.dumps(catalogs(), ensure_ascii=False)};\n".encode()
