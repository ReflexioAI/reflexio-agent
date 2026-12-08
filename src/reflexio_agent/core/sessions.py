import json
import os
import time
from pathlib import Path
from uuid import UUID, uuid4

from filelock import FileLock

from reflexio_agent.configuration import home


class Session:
    def __init__(self, identity: str):
        self.id = str(UUID(identity))
        self.path = home() / "sessions" / self.id
        self.path.mkdir(parents=True, exist_ok=True)
        self.log = self.path / "events.jsonl"
        self.writer = FileLock(str(self.path / "writer.lock"))

    def events(self):
        with self.writer:
            if not self.log.exists():
                return []
            data = self.log.read_bytes()
            return [json.loads(line) for line in data.split(b"\n")[:-1]]

    def add(self, run: str, kind: str, data):
        with self.writer:
            events = self.events()
            item = dict(
                schema=1,
                seq=len(events) + 1,
                id=str(uuid4()),
                run=run,
                kind=kind,
                data=data,
                time=time.time(),
            )
            with self.log.open("ab+") as stream:
                stream.seek(0)
                existing = stream.read()
                stream.truncate(existing.rfind(b"\n") + 1)
                stream.write((json.dumps(item) + "\n").encode())
                stream.flush()
                os.fsync(stream.fileno())
            return item

    def artifact(self, data: bytes, suffix: str) -> Path:
        folder = self.path / "artifacts"
        folder.mkdir(exist_ok=True)
        path = folder / (uuid4().hex + suffix)
        path.write_bytes(data)
        return path
