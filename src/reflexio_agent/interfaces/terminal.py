import json
import secrets
import select
import shlex
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from prompt_toolkit import prompt
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.patch_stdout import patch_stdout
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from reflexio_agent.core.attachments import MAX_IMAGE_BYTES, image_suffix
from reflexio_agent.core.capabilities import ActionDenied, Capabilities
from reflexio_agent.core.documents import (
    BINARY_DOCUMENT_SUFFIXES,
    DOCUMENT_SUFFIXES,
    MAX_DOCUMENT_BYTES,
    document_section,
    extract_text,
)
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.rich_reply import terminal_reply
from reflexio_agent.interfaces.shared import send, sessions, stop
from reflexio_agent.interfaces.weather import connector_card
from reflexio_agent.tools.terminal import Terminals


def local_text(session, ref):
    from reflexio_agent.tools.delivery import view

    return display_text(view(session, ref, path_only=True) or "Local result unavailable.")


def display_text(value: str) -> str:
    # Preserve normal Unicode shaping, but make terminal and bidi controls visible.
    result = []
    for ch in value.replace("\r\n", "\n"):
        unsafe = (
            (ch < " " and ch not in "\n\t")
            or "\x7f" <= ch <= "\x9f"
            or ch in "\u061c\u200e\u200f"
            or "\u202a" <= ch <= "\u202e"
            or "\u2066" <= ch <= "\u2069"
            or "\ud800" <= ch <= "\udfff"
        )
        result.append(ascii(ch)[1:-1] if unsafe else ch)
    return "".join(result)


def tool_forecast_table(event):
    data = connector_card(event)
    if data is None:
        return None
    table = Table(
        title=Text(display_text(data["location"])),
        caption=Text("Source: " + display_text(data["source_name"])),
    )
    for label in ("Date", "Conditions", "Low / High", "Precipitation"):
        table.add_column(label)
    for day in data["days"]:
        rain = day["precipitation"]
        table.add_row(
            day["date"],
            day["condition"],
            f"{day['low']} / {day['high']}{data['unit']}",
            "—" if rain is None else f"{rain}%",
        )
    return table


def dropped_path(text: str) -> Path | None:
    explicit = text.startswith("/attach ")
    raw = text.removeprefix("/attach ").strip()
    if not explicit and not raw.startswith(("/", "~/", "./", "'", '"', "file://")):
        return None
    if raw.startswith("file://"):
        if not explicit and any(char.isspace() for char in raw):
            return None
        uri = urlsplit(raw)
        if uri.netloc not in ("", "localhost"):
            if explicit:
                raise ValueError("Drop a local file.")
            return None
        return Path(unquote(uri.path))

    def is_file(path: Path):
        try:
            return path.expanduser().is_file()
        except (OSError, ValueError, RuntimeError):
            if explicit:
                raise
            return False

    # Some terminals paste a raw path, others quote or shell-escape spaces.
    if len(raw) < 4096 and "\x00" not in raw and is_file(Path(raw)):
        return Path(raw).expanduser()
    try:
        words = shlex.split(raw)
    except ValueError:
        words = []
    if len(words) == 1:
        path = Path(words[0])
        if explicit or is_file(path):
            return path.expanduser()
    if explicit:
        raise ValueError("Use /attach with one local file path.")
    return None


def read_attachment(path: Path) -> tuple[str, bytes | None]:
    if not path.is_file():
        raise ValueError("Choose a regular file.")
    suffix = path.suffix.lower()
    with path.open("rb") as stream:
        if suffix in BINARY_DOCUMENT_SUFFIXES:
            content = extract_text(stream.read(MAX_DOCUMENT_BYTES + 1), suffix)
            return document_section(display_text(path.name), content), None
        data = stream.read(1_000_001)
    try:
        image_suffix(data)
    except ValueError:
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            raise
        if len(data) > 16_000 or b"\x00" in data:
            raise ValueError("Choose UTF-8 text up to 16 KB, or an image up to 1 MB.") from None
        # Learning treats the tagged block as attached material, not the user's own words.
        # The random tag keeps file content from closing the block early.
        tag = secrets.token_hex(8)
        name = " ".join(path.name.splitlines())
        content = data.decode("utf-8")
        return f"\n\n[Attached file {tag}: {name}]\n{content}\n[End of attached file {tag}]", None
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Choose an image up to 1 MB.")
    return "", data


def terminal_host_prompt():
    """Interactive command consent belongs to the person at this terminal."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        return None
    granted = False

    def read_choice(check):
        while not select.select([sys.stdin], [], [], 0.2)[0]:
            check()
        choice = sys.stdin.readline().strip()
        check()
        return choice

    def approve(details, check):
        nonlocal granted
        if "action_review" in details:
            # A terminal batch grant never applies to other actions.
            print(json.dumps(details["action_review"], indent=2), file=sys.stderr)
            print("Type once to allow this action: ", end="", file=sys.stderr, flush=True)
            if read_choice(check) != "once":
                raise ActionDenied("Action request declined.")
            return
        if details.get("tool") == "delegate":
            review = {k: v for k, v in details.items() if k != "patch"}
            print(json.dumps(review, indent=2), file=sys.stderr)
            if "patch" in details:
                print(display_text(details["patch"]), file=sys.stderr)
                warning = "Push this branch and open a draft on GitHub?"
            else:
                warning = {
                    "install": "Install this npm package in the profile?",
                    "login": "Open private sign-in?",
                }.get(
                    details.get("target", {}).get("operation"),
                    "The specialist may receive all files at this commit.",
                )
            print(warning, "Type once to allow: ", end="", file=sys.stderr, flush=True)
            if read_choice(check) != "once":
                raise ValueError("Coding assignment declined.")
            return
        sending = "input" in details
        if granted and not sending:
            return
        label = "Requested terminal input:" if sending else "Requested host commands:"
        print(label, json.dumps(details), file=sys.stderr)
        print(
            "Type once to send this line, or press Enter to decline: "
            if sending
            else "Type once or chat to allow, or press Enter to decline: ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        choice = read_choice(check)
        if choice != "once" and (sending or choice != "chat"):
            raise ValueError("Host command declined.")
        granted = granted or choice == "chat"

    return approve


# Notices include learning warnings, such as rules that no longer fit the prompt.
LEARNING_UPDATES = {
    "memory_updated",
    "candidates",
    "skill_updated",
    "subagent_updated",
    "learning_warning",
    "notice",
}


class LearningNotices:
    """Print each background memory or skill update once, including while the prompt is open.

    Every chat opened in this terminal stays watched, so a job that finishes after the user
    switches chats still reports its change.
    """

    def __init__(self, console):
        self.console = console
        self.lock = threading.Lock()
        self.printed: set[str] = set()
        self.watched: dict[str, list] = {}  # session id -> [session, since, journal stamp]

    def watch(self, session, since):
        with self.lock:
            self.watched.setdefault(session.id, [session, since, None])

    def flush(self):
        with self.lock:
            for state in self.watched.values():
                session, since, stamp = state
                # Parse a journal only after it changes; idle prompts stay cheap.
                try:
                    info = session.log.stat()
                    if stamp == (info.st_size, info.st_mtime_ns):
                        continue
                    state[2] = (info.st_size, info.st_mtime_ns)
                    events = session.events()
                except FileNotFoundError:
                    continue  # The chat was deleted.
                for e in events[since:]:
                    if e["kind"] in LEARNING_UPDATES and e["id"] not in self.printed:
                        self.printed.add(e["id"])
                        data = e["data"]
                        self.console.print(
                            e["kind"],
                            display_text(data) if isinstance(data, str) else data,
                            markup=False,
                        )


def chat(identity, demo, secret):
    notices = LearningNotices(Console())
    stopped = threading.Event()

    def poll():
        while not stopped.wait(0.5):
            notices.flush()

    threading.Thread(target=poll, daemon=True).start()
    try:
        with (
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="memory") as learning_worker,
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="title") as title_worker,
            Terminals().managed() as terminals,
        ):
            _chat(identity, demo, secret, learning_worker, title_worker, notices, terminals)
    finally:
        stopped.set()
    # Report work the learning worker finished while draining on exit.
    notices.flush()


def _chat(identity, demo, secret, learning_worker, title_worker, notices, terminals):
    console = notices.console
    host_prompt = terminal_host_prompt()
    s = Session(identity or str(uuid4()))

    def render(events, live=True):
        for e in events:
            if e["kind"] == "assistant":
                console.print(Markdown(display_text(terminal_reply(str(e["data"])))))
            elif e["kind"] == "local_result":
                console.print(local_text(s, e["data"]), markup=False, highlight=False)
            elif e["kind"] == "tool_result":
                result = e["data"].get("result") if isinstance(e["data"], dict) else None
                table = tool_forecast_table(e["data"])
                if table is not None:
                    console.print(table)
                elif isinstance(result, dict) and isinstance(result.get("artifact"), str):
                    console.print("Artifact:", display_text(result["artifact"]), markup=False)
            elif live and e["kind"] in LEARNING_UPDATES:
                # Live updates go through the notices so each prints exactly once.
                notices.flush()
            elif e["kind"] not in {
                "request",
                "usage",
                "tool_started",
                "specialist_check",
                "workflow_checkpoint",
                "learning_error",
                "skill_used",
                "rules_used",
                "tool_used",
                "workflow_used",
                "memory_used",
                "tuning_attempted",
                "tuning_checked",
            }:
                data = e["data"]
                console.print(
                    e["kind"], display_text(data) if isinstance(data, str) else data, markup=False
                )

    console.print(
        "reflexio agent ·",
        s.id,
        "· /jobs /stop-job ID /sessions /resume ID /new /extract /tune /candidates /library /quit",
    )
    console.print(
        "Drop a file or use /attach PATH. If the path appears in the input, press Enter to stage "
        "it. When Attached appears, add an optional message and press Enter to send."
    )
    attachment = None
    attachment_name = ""
    attachment_error = ""
    bindings = KeyBindings()

    @bindings.add(Keys.BracketedPaste)
    def paste(event):
        nonlocal attachment, attachment_name, attachment_error
        value = event.data.replace("\r\n", "\n").replace("\r", "\n")
        try:
            path = dropped_path(value.strip())
            if path is not None:
                attachment = read_attachment(path)
                attachment_name = display_text(path.name)
                attachment_error = ""
                return
        except (OSError, RuntimeError, ValueError) as exc:
            attachment = None
            attachment_error = display_text(str(exc))
            return
        event.current_buffer.insert_text(value)

    def toolbar():
        return attachment_error or (
            f"Attached: {attachment_name}  ·  /detach" if attachment else ""
        )

    history = s.events()
    render(history, live=False)
    notices.watch(s, len(history))
    while True:
        try:
            # Background learning notices print above the open prompt.
            with patch_stdout(raw=True):
                text = prompt(
                    "You › ",
                    key_bindings=bindings,
                    bottom_toolbar=toolbar,
                ).strip()
        except (EOFError, KeyboardInterrupt):
            return
        attachment_error = ""
        if not text and not attachment:
            continue
        if text == "/quit":
            return
        if text == "/revoke":
            host_prompt = terminal_host_prompt()
            console.print("Host command approval reset.")
            continue
        if text == "/jobs" or text.startswith("/stop-job "):
            args = (
                {"action": "list"}
                if text == "/jobs"
                else {"action": "close", "job": text.split()[1]}
            )
            try:
                result = terminals.execute(s, args, None, lambda: None, None)
                console.print(json.dumps(result, ensure_ascii=True), markup=False)
            except ValueError as error:
                console.print(str(error), markup=False)
            continue
        if text == "/sessions":
            console.print(sessions())
            continue
        if text == "/new" or text.startswith("/resume "):
            attachment = None
            host_prompt = terminal_host_prompt()
            s = Session(str(uuid4()) if text == "/new" else text.split()[1])
            console.print(s.id)
            history = s.events()
            render(history, live=False)
            notices.watch(s, len(history))
            continue
        if text == "/attach":
            console.print("Use /attach PATH to stage a file.")
            continue
        if text == "/detach":
            attachment = None
            console.print("Attachment cleared.")
            continue
        try:
            path = dropped_path(text)
            if path is not None:
                attachment = read_attachment(path)
                attachment_name = display_text(path.name)
                attachment_error = ""
                console.print(
                    f"Attached {attachment_name}. Add a message or press Enter to send.",
                    markup=False,
                )
                continue
        except (OSError, ValueError, RuntimeError) as exc:
            attachment = None
            console.print(display_text(str(exc)), markup=False)
            continue
        image = document = None
        document_size = 0
        if attachment and text.partition(" ")[0] not in {
            "/library",
            "/tune",
            "/extract",
            "/summarize",
            "/show",
            "/apply",
            "/undo",
            "/candidates",
        }:
            body, image = attachment
            if Path(attachment_name).suffix.lower() in DOCUMENT_SUFFIXES:
                document = attachment_name
                if Path(document).suffix.lower() in BINARY_DOCUMENT_SUFFIXES:
                    document_size = len(body)
            text = (text or "Review the attached file.") + body
            attachment = None
        offset = len(s.events())

        def work(s: Session, text: str, image: bytes | None, document, document_size, host_prompt):
            try:
                send(
                    s,
                    text,
                    demo,
                    secret,
                    image=image,
                    document=document,
                    document_size=document_size,
                    learning_worker=learning_worker,
                    title_worker=title_worker,
                    capabilities=Capabilities(
                        host_prompt=host_prompt,
                        terminals=terminals,
                        local_results=True,
                        vault_access=True,
                        chat_recall=True,
                        manage_tools=True,
                    ),
                )
            except Exception as exc:
                console.print(type(exc).__name__, display_text(str(exc)), markup=False)

        thread = threading.Thread(
            target=work, args=(s, text, image, document, document_size, host_prompt)
        )
        thread.start()
        displayed = ""
        while thread.is_alive():
            try:
                thread.join(0.15)
            except KeyboardInterrupt:
                stop(s)
            partial = s.draft() or ""
            if partial and partial.startswith(displayed):
                console.print(
                    display_text(partial[len(displayed) :]), end="", markup=False, highlight=False
                )
                displayed = partial
            items = s.events()
            render(items[offset:])
            offset = len(items)
        render(s.events()[offset:])
