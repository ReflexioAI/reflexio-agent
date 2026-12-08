import threading
from uuid import uuid4

from prompt_toolkit import prompt
from rich.console import Console
from rich.markdown import Markdown

from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.shared import send, sessions, stop


def chat(identity, demo, secret):
    console = Console()
    s = Session(identity or str(uuid4()))

    def render(events):
        for e in events:
            if e["kind"] == "assistant":
                console.print(Markdown(str(e["data"])))
            elif e["kind"] not in {"request", "usage"}:
                console.print(e["kind"], e["data"], markup=False)

    console.print(
        "reflexio agent ·", s.id, "· /sessions /resume ID /new /tune /candidates /library /quit"
    )
    render(s.events())
    while True:
        try:
            text = prompt("You › ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not text:
            continue
        if text == "/quit":
            return
        if text == "/sessions":
            console.print(sessions())
            continue
        if text == "/new" or text.startswith("/resume "):
            s = Session(str(uuid4()) if text == "/new" else text.split()[1])
            console.print(s.id)
            render(s.events())
            continue
        offset = len(s.events())

        def work(s=s, text=text):
            try:
                send(s, text, demo, secret)
            except Exception as exc:
                console.print(type(exc).__name__, str(exc), markup=False)

        thread = threading.Thread(target=work)
        thread.start()
        displayed = ""
        while thread.is_alive():
            try:
                thread.join(0.15)
            except KeyboardInterrupt:
                stop(s)
            try:
                partial = (s.path / "partial.txt").read_text()
            except FileNotFoundError:
                partial = ""
            if partial and partial.startswith(displayed):
                console.print(partial[len(displayed) :], end="", markup=False, highlight=False)
                displayed = partial
            items = s.events()
            render(items[offset:])
            offset = len(items)
        render(s.events()[offset:])
