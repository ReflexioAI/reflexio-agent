"""One reviewed goal at a time. Each adapter owns its checks and effects."""

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from reflexio_agent.tools import calendar_accounts, chromium, vault

from . import google_cli, read_config
from .local_setup import STALE, ReviewedSetup

GOOGLE = {"gmail", "google", "google-calendar"}
ENGINES = ("chromium", "firefox", "webkit")


def notes_folder(choice):
    base = Path.home() / ("Library/Application Support" if sys.platform == "darwin" else ".config")
    try:
        data = json.loads((base / "obsidian/obsidian.json").read_text())
        paths = [Path(v["path"]) for v in data["vaults"].values()]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        paths = []
    current = vault.selected()
    folders = {
        str(p): vault.folder_scope(p)
        for p in paths
        if p.is_absolute() and (p / ".obsidian").is_dir()
    }
    available = [path for path, scope in folders.items() if scope]
    if current and vault.folder_scope(current) and str(current) not in available:
        available.append(str(current))
    if choice and choice not in available:
        candidate = Path(choice).expanduser()
        if not candidate.is_absolute() or not vault.folder_scope(candidate):
            raise ValueError("Choose an existing folder using its absolute path.")
        choice = str(candidate.resolve(strict=True))
        available.append(choice)
    selected = choice or next(iter(available), "")
    return {
        "options": available,
        "selected": selected,
        "previous": str(current or ""),
        "identity": vault.folder_scope(Path(selected)) if selected else "",
    }


def test_browser(name, progress):
    chromium.prepare_engine(name, check=progress)
    progress("Testing a private tab")
    with chromium.sync_playwright() as driver:
        engine = getattr(driver, name)
        with engine.launch(executable_path=engine.executable_path, headless=True) as browser:
            tab = browser.new_page()
            tab.set_content("<title>Reflexio</title>")
            if tab.title() != "Reflexio":
                raise ValueError("The browser could not open a test tab.")


@dataclass
class Review:
    topic: str
    policy: tuple
    config: dict
    details: dict


class AssistedSetup(ReviewedSetup):
    def __init__(self, permissions, chrome):
        super().__init__(permissions)
        self.chrome = chrome

    def prepare(self, preference, choice, policy):
        if preference in GOOGLE:
            details = google_cli.google_plan(preference, choice)
        elif preference in {"calendar", "availability"}:
            state = calendar_accounts.handle({"action": "list"})
            options = {
                p: "Google Calendar" if p == "google" else "Outlook" for p in state["providers"]
            }
            linked = {a["label"]: a["mode"] for a in state["accounts"]}
            for login in state["local"]:
                if login not in linked:
                    options["gog:" + login] = login
            if choice and choice not in options:
                raise ValueError(STALE)
            details = {
                "options": options,
                "previous": linked,
                "selected": choice or next(iter(options), ""),
                "mode": "busy" if preference == "availability" else "read",
            }
        elif preference == "browser":
            if not chromium.BROWSER_AVAILABLE:
                raise ValueError(chromium.BROWSER_INSTALL)
            if choice and choice not in ENGINES:
                raise ValueError(STALE)
            with self.chrome.lock:
                mode = self.chrome.mode
                details = {
                    "previous": mode,
                    "options": ENGINES,
                    "selected": choice or (mode if mode in ENGINES else "chromium"),
                    "pairing": self.chrome.pairing,
                }
        elif preference == "notes":
            details = notes_folder(choice)
        elif preference == "dictation":
            from reflexio_agent.interfaces import dictation

            models = {"base": "Whisper Base", "small": "Whisper Small", "turbo": "Whisper Turbo"}
            if dictation.find_spec("mlx_audio"):
                models.update({"0.6": "Qwen3-ASR 0.6B", "1.7": "Qwen3-ASR 1.7B"})
            current = dictation.preferences()["model"]
            if choice and choice not in models:
                raise ValueError(STALE)
            details = {"previous": current, "options": models, "selected": choice or current}
        else:
            raise ValueError("Choose an available setup option.")
        public = {
            k: v
            for k, v in details.items()
            if k not in ("executable", "scopes", "identity", "pairing")
        }
        return Review(preference, policy, read_config(), details), public

    def run(self, value):
        topic = self.plan.topic
        data = self.plan.details

        def progress(stage="", done=0, total=0):
            self.check()
            if stage:
                self.state = {
                    "running": True,
                    "stage": stage,
                    "percent": int(100 * done / total) if total else 0,
                }

        try:
            progress("Checking this computer")
            if topic in GOOGLE:
                if google_cli.google_plan(topic, data.get("account", ""), progress) != data:
                    raise ValueError(STALE)
                self.check()
                google_cli.connect(data, value, progress)
                with self.commit():
                    pass
            elif topic in {"calendar", "availability"}:
                source, _, login = data["selected"].partition(":")
                if not source:
                    raise ValueError(STALE)
                progress("Checking the calendar" if login else "Complete sign-in in your browser")
                calendar_accounts.initial_sync(
                    {"provider": source, "login": login, "mode": data["mode"]}, self
                )
            elif topic == "browser":
                name = data["selected"]
                progress("Preparing the browser")
                test_browser(name, progress)
                with self.chrome.lock, self.commit():
                    if (
                        self.chrome.mode != data["previous"]
                        or self.chrome.pairing != data["pairing"]
                    ):
                        raise ValueError(STALE)
                    self.chrome.select(name)
            elif topic == "notes":
                path = data["selected"]
                if not path or vault.folder_scope(Path(path)) != data["identity"]:
                    raise ValueError(STALE)
                with self.commit():
                    vault.configure(
                        "connect",
                        path,
                        exact_path=True,
                        expected_scope=data["identity"],
                        previous=self.plan.config,
                    )
            elif topic == "dictation":
                from reflexio_agent.interfaces import dictation

                progress("Preparing the speech model")
                dictation.load_for_setup(data["selected"], progress)
                with self.commit():
                    dictation.configure({"model": data["selected"]}, previous=data["previous"])
        except ValueError as exc:
            self.state = {"error": str(exc)}
        except Exception:
            self.state = {
                "error": "Setup failed. Check your connection, available space and access."
            }
