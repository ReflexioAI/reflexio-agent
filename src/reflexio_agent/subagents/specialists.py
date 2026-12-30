"""Prepare host-selected coding clients without sharing the checkout during setup."""

import json
import os
import shutil
import tempfile
from pathlib import Path

from reflexio_agent.configuration import home, host_search_path
from reflexio_agent.configuration.storage import internal
from reflexio_agent.subagents import opencode
from reflexio_agent.tools.shell import command

CLIENTS = {
    "codex": "@openai/codex",
    "claude": "@anthropic-ai/claude-code",
    "opencode": "opencode-ai@" + opencode.VERSION,
}
LABELS = {"codex": "Codex", "claude": "Claude Code", "opencode": "OpenCode"}


def adapter(name):
    if not name:
        return None
    from reflexio_agent.components import packages

    return next(
        (
            (value["runtime"], stamp)
            for n, value, stamp in packages.available("adapter")
            if n == name
        ),
        None,
    )


def runtime(name):
    return internal(home(), "runtimes") / ("coding-" + name)


def find(name):
    folder = runtime(name)
    if folder.resolve() != folder:
        raise ValueError("Invalid coding runtime directory.")
    binary = folder / "bin" / name
    if binary.exists():
        if not binary.resolve().is_relative_to(folder):
            raise ValueError("Invalid coding runtime executable.")
        return str(binary)
    return shutil.which(
        name, path=host_search_path() + os.pathsep + str(Path.home() / ".local/bin")
    )


def environment():
    return {
        "PATH": host_search_path(),
        "HOME": str(Path.home()),
        **{k: os.environ[k] for k in ("USER", "LOGNAME", "CLAUDE_CONFIG_DIR") if k in os.environ},
    }


def install(job):
    """Use a new prefix, fixed package and registry. Never run project lifecycle scripts."""
    name = job.args["agent"]
    package = CLIENTS[name]
    npm = shutil.which("npm", path=host_search_path())
    if not npm:
        raise ValueError(f"npm is missing. Install {job.label} separately or enable npm.")
    folder = runtime(name)
    folder.parent.mkdir(exist_ok=True)
    npm = str(Path(npm).resolve(strict=True))
    stamp = Path(npm).stat()
    job.review(
        dict(
            operation="install",
            package=package,
            executable=npm,
            destination=str(folder),
            repository=str(job.source),
            commit=job.base,
        )
    )
    if Path(npm).stat().st_ctime_ns != stamp.st_ctime_ns or folder.exists():
        raise ValueError("The installer or destination changed. Review setup again.")
    job.progress("Installing in this profile…")
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        result = command(
            [
                npm,
                "install",
                "--global",
                "--prefix",
                tmp,
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "--registry=https://registry.npmjs.org",
                package,
            ],
            cwd=tmp,
            env={"PATH": host_search_path(), "HOME": tmp},
            timeout=180,
            check=job.check,
        )
        binary = Path(tmp) / "bin" / name
        if name in ("claude", "opencode") and not result["returncode"]:
            # npm's no-script install leaves a placeholder. Select the one native
            # optional dependency installed for this OS, without running postinstall.
            root = Path(tmp) / "lib/node_modules"
            pattern = (
                "@anthropic-ai/claude-code/node_modules/@anthropic-ai/claude-code-*/claude"
                if name == "claude"
                else f"opencode-ai/node_modules/{opencode.native_package()}/bin/opencode"
            )
            targets = list(root.glob(pattern))
            if len(targets) != 1 or not targets[0].resolve().is_relative_to(tmp):
                raise ValueError(f"No matching {LABELS[name]} binary for this host.")
            binary.unlink(missing_ok=True)
            binary.symlink_to(os.path.relpath(targets[0], binary.parent))
        if (
            result["returncode"]
            or not binary.resolve().is_relative_to(tmp)
            or not binary.is_file()
            or not os.access(binary, os.X_OK)
        ):
            raise ValueError("Installation failed. Check npm and network access, then retry.")
        version = command(
            [str(binary), "--version"],
            cwd=tmp,
            env={"HOME": tmp, "PATH": host_search_path()},
            timeout=15,
            check=job.check,
        )
        if version["returncode"] or (
            version["output"].strip() != opencode.VERSION
            if name == "opencode"
            else name not in version["output"].lower()
        ):
            raise ValueError("The installed client did not pass its version check.")
        job.check()
        if job.head() != job.base or folder.exists():
            raise ValueError("Setup changed. Start a fresh assignment.")
        Path(tmp).rename(folder)
    return str(folder / "bin" / name)


def authenticate(job):
    args = ["login"] if job.args["agent"] == "codex" else ["auth", "login"]
    with tempfile.TemporaryDirectory() as tmp:

        def run(arguments, timeout):
            job.check()
            if Path(job.executable).stat().st_ctime_ns != job.binary[2]:
                raise ValueError("The coding executable changed.")
            return command(
                [job.executable, *arguments],
                cwd=tmp,
                env=environment(),
                timeout=timeout,
                check=job.check,
            )["returncode"]

        status = [*args, "status"] if len(args) == 1 else ["auth", "status"]
        if not run(status, 15):
            return
        job.review(
            dict(
                operation="login",
                executable=job.executable,
                repository=str(job.source),
                commit=job.base,
            )
        )
        job.progress("Complete sign-in in the host browser…")
        if run(args, 300) or run(status, 15):
            raise ValueError("Could not verify sign-in. No assignment was sent.")


def claude(executable, folder, task, check, progress):
    return proposal(
        "Claude Code",
        folder,
        task,
        check,
        progress,
        lambda prompt: _claude(executable, prompt, check),
    )


def local(executable, folder, task, check, progress, *, target, validate):
    return proposal(
        "OpenCode",
        folder,
        task,
        check,
        progress,
        lambda prompt: opencode.execute(executable, prompt, check, target, validate),
    )


def proposal(label, folder, task, check, progress, ask):
    """Tool-free proposal. Only Reflexio may apply replacements to tracked text."""
    files = {}
    for path in folder.rglob("*"):
        if path.is_file():
            files[path.relative_to(folder).as_posix()] = path.read_text()
    prompt = json.dumps(
        dict(
            request=task,
            files=files,
            instructions='Return only a JSON object with one property, "files". Its value is '
            "an object mapping exact filenames from the input files to their full replacement "
            "text. Include only changed files. The host runs the acceptance test. "
            "Leave that test unchanged. No tools or markdown fences.",
        )
    )
    if len(prompt) > 180000:
        raise ValueError(f"Choose a smaller text repository for {label}.")
    progress("Preparing edits…")
    try:
        text = ask(prompt)
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"{label} did not return a usable text change.") from exc
    try:
        if not isinstance(text, str):
            raise ValueError
        text = text.strip()
        if text.startswith(("```json\n", "```\n")) and text.endswith("\n```"):
            text = text.partition("\n")[2][:-4]
        edits = json.loads(text)["files"]
        if (
            not isinstance(edits, dict)
            or not edits
            or not edits.keys() <= files.keys()
            or not all(isinstance(item, str) for item in edits.values())
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{label} did not return a usable text change.") from exc
    check()
    for name, body in edits.items():
        (folder / name).write_text(body)
    return {}


def _claude(executable, prompt, check):
    with tempfile.TemporaryDirectory() as tmp:
        result = command(
            [
                executable,
                "-p",
                "--restricted",
                "--safe-mode",
                "--tools",
                "",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
                "--output-format",
                "json",
            ],
            stdin=prompt,
            cwd=tmp,
            env=environment(),
            timeout=300,
            limit=1 << 20,
            check=check,
        )
    reply = json.loads(result["output"])
    if result["returncode"] or not isinstance(reply, dict) or reply.get("is_error"):
        raise ValueError("Claude Code did not return a usable text change.")
    return reply["result"]
