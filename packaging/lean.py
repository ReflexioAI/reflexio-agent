"""Split the first-party web views out of a wheel before distribution."""

import base64
import csv
import hashlib
import io
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

VIEWS = "reflexio_agent/interfaces/views/"


def split(wheel: Path, output: Path):
    output.mkdir(parents=True, exist_ok=False)
    index = {}
    languages = []
    rows = []
    with ZipFile(wheel) as source, ZipFile(output / wheel.name, "x", ZIP_DEFLATED) as target:

        def write(name, data):
            checksum = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
            rows.append((name, "sha256=" + checksum.decode(), len(data)))
            target.writestr(name, data)

        record = next(n for n in source.namelist() if n.endswith(".dist-info/RECORD"))
        for name in source.namelist():
            if name == record or name.endswith("/"):
                continue
            data = source.read(name)
            if (
                name.startswith("reflexio_agent/interfaces/assets/locales/")
                and name.endswith(".json")
                and not name.endswith("/en.json")
            ):
                tag = Path(name).stem
                package = dict(
                    format=1,
                    name="language-" + tag.lower(),
                    revision=1,
                    purpose="Translate the interface into " + json.loads(data)["label"] + ".",
                    author="Reflexio",
                    parts={"language": {"tag": tag, **json.loads(data)}},
                )
                languages.append(package)
                directory = output / "languages"
                directory.mkdir(exist_ok=True)
                (directory / f"{tag}.json").write_text(json.dumps(package, ensure_ascii=False))
            elif name.startswith(VIEWS):
                page, filename = name.removeprefix(VIEWS).split("/")
                index.setdefault(page, {})[filename] = hashlib.sha256(data).hexdigest()
                folder = output / "views" / page
                folder.mkdir(parents=True, exist_ok=True)
                (folder / filename).write_bytes(data)
            else:
                write(name, data)
        if languages:
            (output / "languages/catalog.json").write_text(
                json.dumps(dict(releases=languages, revoked=[]), ensure_ascii=False)
            )
        write(VIEWS + "release.json", json.dumps(index, sort_keys=True).encode())
        rows.append((record, "", ""))
        text = io.StringIO()
        csv.writer(text).writerows(rows)
        target.writestr(record, text.getvalue())


if __name__ == "__main__":
    split(Path(sys.argv[1]), Path(sys.argv[2]))
