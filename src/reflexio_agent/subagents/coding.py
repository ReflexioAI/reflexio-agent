"""A host-approved coding assignment. Only the parent owns Git and publication."""

import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

from reflexio_agent.configuration import host_search_path
from reflexio_agent.subagents import specialists
from reflexio_agent.tools import delivery
from reflexio_agent.tools.shell import command, shell
from reflexio_agent.tools.workspace import COUNT, SIZE, snapshot

# Restrict the worker to a copy of the tree. Keep the Git database, the
# authentication environment used by gh and the original checkout outside it.
PERMISSIONS = [
    "-c",
    'default_permissions="assignment"',
    "-c",
    'permissions.assignment.filesystem={":minimal"="read",":workspace_roots"="write",'
    '":tmpdir"="deny",":slash_tmp"="deny"}',
    "-c",
    "permissions.assignment.network.enabled=false",
]
OPTIONS = [
    "exec",
    "--json",
    "--ephemeral",
    "--ignore-user-config",
    "--no-subagents",
    "--strict-config",
    "--skip-git-repo-check",
    "-c",
    'approval_policy="never"',
    *PERMISSIONS,
    "-c",
    'shell_environment_policy.inherit="none"',
    "-c",
    'shell_environment_policy.set={PATH="/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin"}',
    "-c",
    'web_search="disabled"',
    "-",
]


def enabled(capabilities):
    return bool(
        capabilities.local_results
        and not capabilities.remote_browser
        and capabilities.host_prompt
        and not capabilities.companion
        and not capabilities.spoken_reply
        and "subagents" in capabilities.components.use
    )


def direct(env, text):
    # Parse only a user's first-party command, never a model or tool result.
    client = "claude" if text.startswith("/code --claude ") else "codex"
    text = text.replace("/code --claude ", "/code ", 1) if client == "claude" else text
    match = re.fullmatch(r'/code (?:"([^"]+)"|(\S+)) (\S+)(?: --github (\S+))? (.+)', text.strip())
    if not match or not match[3].endswith((".py", ".sh")):
        return 'Use /code "/path/to/repository" check.py [--github owner/repo] Describe the change.'
    command = "python" if match[3].endswith(".py") else "bash"
    args = dict(
        agent=client, repository=match[1] or match[2], test=f"{command} {match[3]}", task=match[5]
    )
    if match[4]:
        args["github"] = match[4]
    result = env.execute({"tool": "delegate", "args": args})["result"]
    return answer(result)


def answer(result) -> str:
    if "error" in result:
        return str(result["error"])
    status = (
        "The check failed before the change and passed afterward."
        if result["before"]
        else "The check passed before and after the change."
    )
    if "draft" in result:
        return (
            f"{status} [Review draft]({result['draft']}) · "
            f"[Changes]({result['review']}) · [Checks]({result['checks']})"
        )
    return f"{status} The patch is available on the host. Your checkout is unchanged."


def _preflight(executable, root, check):
    # Some systems give programs temporary-directory access even with a
    # workspace policy. Fail closed before copying any source or invoking a model.
    probe = root / "probe"
    probe.mkdir()
    (root / "marker").write_text("outside")
    result = command(
        [
            executable,
            "sandbox",
            *PERMISSIONS,
            "-P",
            "assignment",
            "--",
            "/bin/sh",
            "-c",
            "if ( : <../marker ) || ( : >../unexpected ); then exit 1; fi; echo ok > here",
        ],
        cwd=probe,
        env={"PATH": host_search_path(), "HOME": str(Path.home())},
        timeout=15,
        check=check,
    )
    if result["returncode"] or (root / "unexpected").exists() or not (probe / "here").is_file():
        raise ValueError("Codex could not isolate this assignment. Check Codex sandbox support.")


def _worker(executable, folder, task, check, progress):
    usage = None

    def update(line):
        nonlocal usage
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        if event.get("type") == "turn.completed" and isinstance(event.get("usage"), dict):
            usage = {
                k: v
                for k, v in event["usage"].items()
                if k
                in (
                    "input_tokens",
                    "output_tokens",
                    "cached_input_tokens",
                    "reasoning_output_tokens",
                )
                and type(v) is int
            }
        if event.get("type") == "item.completed" and isinstance(event.get("item"), dict):
            kind = event["item"].get("type")
            if kind in ("command_execution", "file_change"):
                progress("Editing files…" if kind == "file_change" else "Checking files…")

    result = command(
        [executable, *OPTIONS],
        stdin=(
            "Edit this disposable source tree to complete the assignment. No Git or network. "
            "Do not publish or change the acceptance check. Reflexio will run it independently.\n"
            + task
        ),
        cwd=folder,
        env={"PATH": host_search_path(), "HOME": str(Path.home())},
        timeout=900,
        limit=8 << 20,
        check=check,
        on_line=update,
    )
    if result["exception_info"]:
        raise ValueError(result["exception_info"])
    if result["returncode"]:
        raise ValueError(
            "Codex failed. Check the installed Codex CLI version and sign-in on the host."
        )
    # Ignore raw program output, reasoning and the worker's claims of success.
    if usage is None:
        raise ValueError("Codex stopped without a completed turn.")
    return usage


def executable_id(executable):
    info = Path(executable).stat()
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size


class Assignment:
    def __init__(self, env, args):
        self.env = env
        self.label = "Claude Code" if args.get("agent") == "claude" else "Codex"
        if not enabled(env.capabilities) or env.depth or env.requests.demo:
            raise ValueError(
                f"{self.label} requires an interactive host chat with terminal access."
            )
        if env.judge.mode == "read":
            raise ValueError("Read-only mode prevents this action.")
        if (
            args.get("agent") not in ("codex", "claude")
            or args.keys() - {"agent", "repository", "task", "test", "github"}
            or any(
                not isinstance(v, str) or not v.strip() or not v.isprintable()
                for v in args.values()
            )
            or not {"repository", "test", "task"} <= args.keys()
            or len(json.dumps(args)) > 4096
            or (env.requests.secret and env.requests.secret in json.dumps(args, ensure_ascii=False))
        ):
            raise ValueError("Supply a repository, a short assignment and a single-line test.")
        test = re.fullmatch(
            r"(?:python(?:3)?(?: -B)?|bash) ([a-zA-Z0-9_./][a-zA-Z0-9_./-]*)", args["test"]
        )
        if not test or Path(test[1]).is_absolute() or ".." in Path(test[1]).parts:
            raise ValueError(
                "Use a committed check such as python check.py or bash tests/check.sh."
            )
        self.test_file = str(Path(test[1]))
        self.args = args
        self.github = args.get("github")
        if self.github and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*", self.github
        ):
            raise ValueError("Use the exact GitHub owner/repository.")
        folder = Path(args["repository"]).expanduser()
        if not folder.is_absolute():
            raise ValueError("Choose an absolute repository path on the host.")
        self.source = folder.resolve()
        if not str(self.source).isprintable():
            raise ValueError("Choose a readable path.")
        self.git_env = {
            "PATH": host_search_path(),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Reflexio",
            "GIT_AUTHOR_EMAIL": "reflexio@localhost",
            "GIT_COMMITTER_NAME": "Reflexio",
            "GIT_COMMITTER_EMAIL": "reflexio@localhost",
        }
        installed = specialists.find(args["agent"])
        self.executable = str(Path(installed).resolve(strict=True)) if installed else ""
        self.binary = executable_id(self.executable) if installed else ()
        self.last = None
        self.steps = 0

    def check(self):
        self.env.requests.check()
        self.env.capabilities.components.check()

    def progress(self, stage):
        if stage != self.last and (self.steps < 12 or stage == "Verifying the change…"):
            self.steps += 1
            self.last = stage
            self.env.event("step", f"{self.label} · {stage}")

    def git(self, *args, cwd=None, network=False):
        self.check()
        data = command(
            ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", *args],
            cwd=cwd or self.store,
            check=self.check,
            timeout=45,
            limit=65536,
            env={**self.git_env, **({"HOME": str(Path.home())} if network else {})},
        )
        if data["returncode"] or "\ufffd" in data["output"]:
            raise ValueError(
                "Git could not complete the operation. Check the repository and patch size."
            )
        return data["output"].rstrip("\n")

    def head(self):
        if not (self.source / ".git").exists():
            raise ValueError("Choose the root of a Git checkout with a commit.")
        return self.git("rev-parse", "--verify", "HEAD^{commit}", cwd=self.source)

    def review(self, target, *, patch=None):
        self.env.review_action("delegate", self.args, target, confirmed_by_source=True)
        details = {"tool": "delegate", "arguments": self.args, "target": target}
        if patch:
            details["patch"] = patch
        if self.env.browser.prompt:
            self.env.browser.prompt("review", details, None)
        else:
            self.env.capabilities.host_prompt(details, self.check)
        self.check()
        if self.head() != self.base:
            raise ValueError("The source commit changed. Start a fresh assignment.")

    def checkout(self, path):
        path.mkdir()
        self.git("checkout-index", "--all", f"--prefix={path}/")
        return snapshot(path)

    def test(self, folder):
        tree = self.checkout(folder)
        if self.test_file not in tree or not tree[self.test_file]:
            raise ValueError("Choose a check script tracked at the source commit.")
        if folder.name == "before":
            self.acceptance = tree[self.test_file]
        elif self.acceptance != tree[self.test_file]:
            raise ValueError("The acceptance check changed. No patch was saved.")
        self.check()
        result = shell(folder, self.args["test"], check=self.check)
        if result["exception_info"] or result["returncode"] in (124, 137):
            raise ValueError("Could not complete the isolated test.")
        return result["returncode"]

    def run(self):
        self.base = self.head()
        if self.github:
            from reflexio_agent.subagents.contribution import verify_origin

            verify_origin(self)
        if not self.executable:
            self.executable = str(Path(specialists.install(self)).resolve(strict=True))
            self.binary = executable_id(self.executable)
        self.review(
            {
                "operation": "prepare",
                "repository": str(self.source),
                "commit": self.base,
                "executable": self.executable,
            }
        )
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="reflexio-code-") as root:
            if executable_id(self.executable) != self.binary:
                raise ValueError(f"The {self.label} executable changed.")
            specialists.authenticate(self)
            if self.args["agent"] == "codex":
                _preflight(self.executable, Path(root), self.check)
            self.store = Path(root) / "store"
            work = Path(root) / "source"
            self.progress("Running the original check…")
            rows = self.git("ls-tree", "-rl", self.base, cwd=self.source).splitlines()
            if (
                len(rows) > COUNT
                or any(not row.startswith(("100644 ", "100755 ")) for row in rows)
                or sum(int(row.split()[3]) for row in rows) > SIZE
            ):
                raise ValueError("Choose a smaller repository with only regular files.")
            self.git(
                "clone",
                "--no-local",
                "--no-checkout",
                "--no-tags",
                "--depth=1",
                "--",
                str(self.source),
                str(self.store),
                cwd=root,
            )
            if self.git("rev-parse", "HEAD") != self.base:
                raise ValueError("Source changed during checkout.")
            self.git("read-tree", self.base)
            before = self.test(Path(root) / "before")
            self.checkout(work)
            if any((work / p).exists() for p in (".codex", ".agents", ".mcp.json")):
                raise ValueError("Use a repository without project agent configuration.")
            if executable_id(self.executable) != self.binary or self.head() != self.base:
                raise ValueError(f"{self.label} or the source commit changed. Start again.")
            self.progress("Working on a copy…")
            worker = specialists.claude if self.args["agent"] == "claude" else _worker
            usage = worker(self.executable, work, self.args["task"], self.check, self.progress)
            self.check()
            if not stat.S_ISDIR(work.lstat().st_mode) or (work / ".git").exists():
                raise ValueError("Invalid source tree.")
            snapshot(work)
            self.progress("Verifying the change…")
            self.git(
                "--git-dir=" + str(self.store / ".git"),
                "--work-tree=" + str(work),
                "add",
                "-A",
                "--",
                ".",
                cwd=work,
            )
            diff = self.git("diff", "--cached", "--no-renames", "--no-ext-diff", "--no-textconv")
            if not diff:
                raise ValueError(f"{self.label} made no tracked changes.")
            if (
                "Binary files " in diff
                or len(diff.encode()) > 48000
                or any(not c.isprintable() and c not in "\t\n" for c in diff)
            ):
                raise ValueError("Review a smaller text-only change.")
            self.git("diff", "--cached", "--check")
            after = self.test(Path(root) / "after")
            report = dict(
                type="coding",
                base=self.base,
                before=before,
                after=after,
                seconds=round(time.monotonic() - start, 2),
                usage=usage,
            )
            if after:
                return {**report, "error": "The independent test failed. Nothing was published."}
            self.git("commit", "-qm", "Apply reviewed Reflexio assignment")
            commit = self.git("rev-parse", "HEAD")
            patch = self.git("format-patch", "-1", "--stdout", "--no-signature") + "\n"
            self.check()
            if self.head() != self.base:
                raise ValueError("The source commit changed. Start again.")
            if self.env.requests.secret and self.env.requests.secret in patch:
                raise ValueError("Remove secrets from the patch.")
            delivery.publish(self.env, {"patch": patch}, self.check)
            report.update(patch="Available in the host chat", commit=commit)
            if self.github:
                from reflexio_agent.subagents.contribution import publish

                try:
                    publish(self, report, diff)
                except InterruptedError:
                    raise
                except (OSError, ValueError) as exc:
                    report["error"] = f"Check GitHub before retrying. Local patch saved. {exc}"
            return report
