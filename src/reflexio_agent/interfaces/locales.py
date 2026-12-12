import json
from functools import cache
from pathlib import Path


@cache
def locale_script() -> bytes:
    directory = Path(__file__).with_name("assets") / "locales"
    catalogs = {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    }
    return f"const interfaceLocales = {json.dumps(catalogs, ensure_ascii=False)};\n".encode()
