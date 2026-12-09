import os
import stat

from reflexio_agent.configuration import home

MAX_BYTES = 16 * 1024
STARTER = """# Personal instructions

- Lead with the answer. Include more detail when I ask.
"""


def personal_instructions() -> str:
    path = home() / "AGENTS.md"
    try:
        with open(
            path,
            "rb",
            opener=lambda name, flags: os.open(name, flags | os.O_NONBLOCK | os.O_NOFOLLOW),
        ) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("AGENTS.md must be a regular UTF-8 text file.")
            data = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise ValueError("Could not read AGENTS.md. Use a readable local text file.") from exc
    if len(data) > MAX_BYTES:
        raise ValueError("Shorten AGENTS.md to 16 KiB or less.")
    try:
        return data.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("Save AGENTS.md as UTF-8 text.") from exc


def create_instruction_starter():
    path = home() / "AGENTS.md"
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(STARTER)
    except FileExistsError:
        print(f"Personal instructions already exist at {path}.")
    else:
        print(f"Edit {path} to customize your agent.")
