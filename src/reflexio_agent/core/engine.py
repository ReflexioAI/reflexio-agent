import base64
import json
import logging
import os
import time
from contextlib import nullcontext, suppress
from uuid import uuid4

import httpx
from filelock import FileLock, Timeout

os.environ.setdefault("MSWEA_SILENT_STARTUP", "1")
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import Submitted

from reflexio_agent.components import digest, propose, target
from reflexio_agent.configuration import credential_slot, home, settings
from reflexio_agent.configuration.instructions import personal_instructions
from reflexio_agent.configuration.profile import chat_background
from reflexio_agent.context import Catalog
from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract
from reflexio_agent.core.attachments import IMAGE_TYPES, image_suffix
from reflexio_agent.core.sessions import write_title
from reflexio_agent.models import Requests
from reflexio_agent.observability import span
from reflexio_agent.secrets import chatgpt, credential
from reflexio_agent.skills import resource
from reflexio_agent.subagents import assignment
from reflexio_agent.tools import desktop_apps, host, reusable, vault
from reflexio_agent.tools.browser import Browser
from reflexio_agent.tools.shell import shell
from reflexio_agent.tools.workspace import clear_scratch, disposable_workspace
from reflexio_agent.workflows import steps as workflow_steps


def image_part(image: bytes) -> dict:
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:{IMAGE_TYPES[image_suffix(image)]};base64,"
            + base64.b64encode(image).decode()
        },
    }


class Adapter:
    config = None

    def __init__(self, requests, context, attachment: tuple[bytes, str] | None = None):
        self.requests = requests
        self.context = context
        self.attachment = (
            [{"type": "text", "text": attachment[1]}, image_part(attachment[0])]
            if attachment
            else []
        )

    def get_template_vars(self, **kwargs):
        return {}

    def serialize(self):
        return {}

    def format_message(self, **kwargs):
        return kwargs

    def query(self, messages, **kwargs):
        payload = [{"role": m["role"], "content": m["content"]} for m in messages]
        if self.attachment:
            # The first user message is the task, even after tool observations are appended.
            payload[1]["content"] = [
                {"type": "text", "text": payload[1]["content"]},
                *self.attachment,
            ]
        payload.insert(
            1, {"role": "user", "content": "Background for the current task:\n" + self.context}
        )
        if self.requests.image:
            image = self.requests.image
            self.requests.image = None
            payload[-1]["content"] = [
                {"type": "text", "text": payload[-1]["content"]},
                image_part(image),
            ]
        action = self.requests.ask(payload, "chat")
        if isinstance(action.get("reply"), str):
            raise Submitted(
                {
                    "role": "exit",
                    "content": "",
                    "extra": {
                        "exit_status": "Submitted",
                        "submission": action["reply"],
                    },
                }
            )
        if not self.requests.left:
            raise RuntimeError("Request budget exhausted")
        return {"role": "assistant", "content": json.dumps(action), "extra": {"actions": [action]}}

    def format_observation_messages(self, message, outputs, template_vars=None):
        return [{"role": "user", "content": "Tool observation: " + json.dumps(outputs)}]


class Environment:
    config = None

    def __init__(
        self,
        session,
        event,
        requests,
        browser,
        catalog,
        depth=0,
        *,
        host_prompt=None,
        host_review=None,
        instructions="",
        html_preview=False,
        app_access=False,
        attachment: tuple[bytes, str] | None = None,
        vault_root=None,
        workspace=None,
        temporary_tools=None,
    ):
        self.host_prompt = host_prompt
        self.host_review = host_review
        self.app_access = app_access
        self.html_preview = html_preview
        self.attachment = attachment
        self.vault_root = vault_root
        self.instructions = instructions
        self.catalog = catalog
        self.workspace = workspace if workspace is not None else home() / "workspaces" / session.id
        self.scratch_root = session.path / "scratch"
        self.temporary_tools = {} if temporary_tools is None else temporary_tools
        self.session, self.event, self.requests, self.browser, self.depth = (
            session,
            event,
            requests,
            browser,
            depth,
        )

    def serialize(self):
        return {}

    def get_template_vars(self, **kwargs):
        return {}

    def execute(self, action, cwd=""):
        self.requests.check()
        tool, args = action["tool"], action["args"]
        record = self.event("tool_started", tool)
        try:
            with span(self.requests.config["otlp_endpoint"], "tool.execute"):
                value = self.dispatch(tool, args, record["id"])
        except (ValueError, KeyError, OSError, TypeError) as e:
            value = {"error": str(e)[:500]}
        journal = (
            {key: item for key, item in value.items() if key != "content"}
            if tool == "vault" and isinstance(value, dict)
            else value
        )
        self.event("tool_result", {"tool": tool, "call": record["id"], "result": journal})
        observation = {"result": value}
        if tool in {"shell", "run_tool", "host_command"}:
            observation["target"] = (
                "service computer" if tool == "host_command" else "isolated workspace"
            )
        return observation

    def approve_host(self, details, check):
        assert self.host_prompt is not None
        if self.host_review is None:
            self.host_prompt(details, check)
            return
        connection = self.requests.usage_connection
        prior_approvals = [
            event["data"]["approval"]
            for event in self.session.events()
            if event["kind"] == "host_review_approval"
            and isinstance(event["data"], dict)
            and event["data"].get("connection") == connection
            and isinstance(event["data"].get("approval"), dict)
        ][-2:]
        self.event("host_review_started", {})
        decision = host.review(
            details, self.host_review, self.requests, prior_approvals=prior_approvals
        )
        check()
        self.event("host_review", {"decision": decision})
        if decision == "allow":
            return
        if decision == "block":
            raise ValueError("The terminal reviewer blocked this command batch.")
        self.host_prompt(details, check)
        self.event(
            "host_review_approval",
            {"connection": connection, "approval": {"request": self.host_review, **details}},
        )

    def dispatch(self, tool, args, source):
        if tool == "vault" and self.vault_root is not None:
            return vault.execute(self.vault_root, args)
        if tool == "host_command" and self.host_prompt:
            return host.execute(args, self.approve_host, self.requests.check, self.event)
        if tool == "open_app" and self.app_access and self.browser.prompt:
            return desktop_apps.open_app(args["name"], self.browser.prompt, self.requests.check)
        if tool in {"shell", "run_tool"}:
            self.workspace.parent.mkdir(exist_ok=True)
            return shell(
                self.workspace,
                args["script"] if tool == "shell" else self.catalog.entries["tools", args["name"]],
            )
        if tool == "list_tools":
            return sorted(set(reusable.inventory()) | self.temporary_tools.keys())
        if tool == "save_tool":
            return reusable.save(args["name"], self.temporary_tools)
        if tool in {"build_tool", "use_tool"}:
            return reusable.invoke(
                args,
                self.browser,
                self.workspace,
                build=tool == "build_tool",
                temporary=self.temporary_tools,
                scratch_root=self.scratch_root,
            )
        if tool == "browser":
            text, image = self.browser.act(args)
            self.requests.image = image
            if image is None:
                return {"page": text}
            return {"page": text, "artifact": self.session.artifact(image, ".png").name}
        if tool == "search":
            return self.catalog.retrieve(args["query"])
        if tool == "read":
            entry = target(args["kind"], args["name"])
            if args["kind"] == "skills" and args.get("resource"):
                return resource(entry, args["resource"])
            return self.catalog.entries[args["kind"], args["name"]][:50000]
        if tool == "propose":
            if args["kind"] == "memory":
                return "Memory is saved by extraction after a reply when budget is available."
            return propose(
                args["kind"],
                args["name"],
                args["body"],
                [source],
                expected=digest(self.catalog.entries.get((args["kind"], args["name"]))),
            )
        if tool in {"delegate", "workflow"} and self.depth == 0:
            inline_key = "instructions" if tool == "delegate" else "steps"
            inline = inline_key in args
            if inline == ("name" in args):
                raise ValueError(f"Supply either a saved name or inline {inline_key}.")
            if tool == "delegate":
                instructions, steps = assignment(
                    args["instructions"]
                    if inline
                    else self.catalog.entries["subagents", args["name"]],
                    args["task"],
                    inline=inline,
                )
            else:
                instructions, steps = (
                    "",
                    workflow_steps(
                        args["steps"] if inline else self.catalog.entries["workflows", args["name"]]
                    ),
                )
            workspace = (
                disposable_workspace(self.workspace, self.scratch_root)
                if inline
                else nullcontext(self.workspace)
            )
            with workspace as folder:
                child = Environment(
                    self.session,
                    self.event,
                    self.requests,
                    self.browser,
                    self.catalog,
                    1,
                    instructions=self.instructions,
                    html_preview=self.html_preview,
                    attachment=self.attachment,
                    vault_root=self.vault_root,
                    workspace=folder,
                    temporary_tools=self.temporary_tools,
                )
                results = []
                for step in steps:
                    self.event("step", step)
                    results.append(
                        invoke(
                            child,
                            step + "\nPrior step results: " + str(results)[-4000:],
                            instructions,
                        )
                    )
            return results
        raise ValueError("Unknown tool or delegation depth exceeded")


def invoke(env, task, context):
    if env.instructions:
        context = (
            "Personal standing instructions (AGENTS.md):\n" + env.instructions + "\n\n" + context
        )
    agent = DefaultAgent(
        Adapter(env.requests, context, env.attachment),
        env,
        system_template="{{ instructions }}",
        instance_template="{{ task }}",
        step_limit=0,  # Requests owns the shared budget, including provider retries.
        cost_limit=0,
    )
    instructions = build_system_prompt(
        env.browser.origins,
        html_preview=env.html_preview,
        paired_chrome=bool(getattr(env.browser, "paired", None)),
        host_commands=bool(env.host_prompt),
        interactive_browser=bool(getattr(env.browser, "prompt", None)),
        app_access=env.app_access,
        vault_access=getattr(env, "vault_root", None) is not None,
    )
    result = agent.run(task, instructions=instructions)
    if result["exit_status"] != "Submitted":
        raise RuntimeError(result["exit_status"])
    return result["submission"]


def run(
    session,
    message,
    demo=False,
    tune=False,
    secret: str | tuple[str, str] = "",
    image=None,
    reservation=None,
    config=None,
    extract_only=False,
    learning_worker=None,
    html_preview=False,
    browser_prompt=None,
    host_prompt=None,
    review_host=False,
    paired_chrome=None,
    app_access=False,
    title_worker=None,
    vault_access=True,
):
    with (
        nullcontext()
        if reservation is not None
        else FileLock(str(session.path / "run.lock"), timeout=0)
    ):
        try:
            clear_scratch(session.path)
        except OSError:
            logging.getLogger(__name__).warning("Could not clean scratch files for %s", session.id)
        identity = str(uuid4())
        config = settings() if config is None else config
        if isinstance(secret, tuple):
            endpoint, secret = secret
            if endpoint != config["base_url"]:
                raise ValueError("Provider changed. Restart to enter its key.")

        plan_identity = None
        plan_account = None

        def refresh():
            nonlocal secret
            _, secret = chatgpt.grant(plan_identity, account=plan_account)
            return secret

        def clean(value):
            if isinstance(value, str) and isinstance(secret, str) and secret:
                return value.replace(secret, "[redacted]")
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            if isinstance(value, list):
                return [clean(v) for v in value]
            return value

        def preview(text):
            # Hold back any suffix that could become the credential in the next chunk.
            if secret:
                for size in range(min(len(text), len(secret) - 1), 0, -1):
                    if text.endswith(secret[:size]):
                        text = text[:-size]
                        break
            temp = session.path / "partial.tmp"
            temp.write_text(clean(text))
            os.replace(temp, session.path / "partial.txt")

        def event(kind, data):
            return session.add(identity, kind, clean(data))

        def check():
            if (session.path / ("cancel-" + identity)).exists():
                raise InterruptedError("Run cancelled")

        browser = Browser(
            config["browser_origins"],
            prompt=(
                lambda action, site, pump, **context: browser_prompt(
                    action, site, check, pump, **context
                )
            )
            if browser_prompt
            else None,
            state_file=session.path / "browser-state.json" if browser_prompt else None,
        )
        if paired_chrome and paired_chrome.enabled.exists():
            chrome_sites: set[str] = set()
            chrome_pairing = paired_chrome.pairing
            browser.paired = lambda args: paired_chrome.act(
                session.id,
                args,
                granted=chrome_sites,
                prompt=browser.prompt,
                check=check,
                pairing=chrome_pairing,
            )
        history = session.events()
        started = {e["run"] for e in history if e["kind"] == "started"}
        ended = {e["run"] for e in history if e["kind"] == "finished"}
        for abandoned in started - ended:
            session.add(abandoned, "finished", "Interrupted before completion")
        (session.path / "partial.txt").unlink(missing_ok=True)
        catalog = Catalog.load()
        started = {
            "components": catalog.versions(),
            "model": "fixture" if demo else config["model"],
        }
        if tune or extract_only:
            started["command"] = "/tune" if tune else "/extract"
        event("started", started)
        try:
            if not demo and config["provider"] == "chatgpt":
                if secret:
                    raise ValueError("Use reflexio-agent chatgpt login with the ChatGPT provider")
                plan_account = chatgpt.selected_account(config)
                plan_identity, secret = chatgpt.grant(account=plan_account)
            elif not demo and not secret:
                secret = credential(
                    "get", credential_slot(config, config["provider"], config["base_url"])
                )
                if not secret:
                    raise ValueError("Set the provider key using reflexio-agent key set.")
            message = clean(message)
            requests = Requests(
                config,
                event,
                check,
                demo,
                secret,
                preview,
                refresh if not demo and config["provider"] == "chatgpt" else None,
                plan_identity,
            )

            def record_learning(changes):
                proposals = []
                for change in changes:
                    if isinstance(change, dict):
                        event("memory_updated", change)
                    else:
                        proposals.append(change)
                if proposals or not changes:
                    event("candidates", proposals)

            def report_learning_error(reason):
                logging.getLogger("reflexio_agent.conversation_learning").info(
                    "Automatic memory extraction failed (session=%s run=%s): %s",
                    session.id,
                    identity,
                    reason,
                )
                try:
                    event("learning_error", reason)
                except FileNotFoundError:
                    pass  # Conversation deleted while the job was running.

            def learn():
                try:
                    evidence = [e for e in session.events() if e["run"] == identity]
                    if learning_worker is None:
                        ids = extract(evidence, requests, catalog, prior_turns=learning_context)
                    else:
                        ids = extract(
                            evidence,
                            requests,
                            Catalog.load(),
                            commit=session.learning_commit,
                            prior_turns=learning_context,
                        )
                    if ids:
                        record_learning(ids)
                except InterruptedError:
                    if learning_worker is None:
                        raise
                except Exception as exc:
                    if isinstance(exc, InvalidLearningResponse):
                        reason = str(exc)
                    elif isinstance(exc, json.JSONDecodeError):
                        reason = "The model returned invalid JSON."
                    elif isinstance(exc, httpx.HTTPStatusError):
                        reason = f"Provider returned HTTP {exc.response.status_code}."
                    else:
                        reason = type(exc).__name__
                    report_learning_error(reason)

            def name_chat(conversation):
                route = digest(
                    json.dumps([config["provider"], config["base_url"], config.get("title_model")])
                )
                try:
                    with FileLock(str(session.path / "title.lock"), timeout=0):
                        if (session.path / "title.txt").exists():
                            return
                        cutoff = time.time() - 60
                        if any(
                            e["kind"] == "title_error"
                            and e["time"] > cutoff
                            and isinstance(e["data"], dict)
                            and e["data"].get("route") == route
                            for e in session.events()
                        ):
                            return
                        title_requests = Requests(
                            {**config, "calls": 1},
                            event,
                            check,
                            secret=requests.secret,
                            refresh=(lambda: chatgpt.grant(plan_identity, account=plan_account)[1])
                            if plan_identity
                            else None,
                            plan_identity=plan_identity,
                        )
                        proposed = title_requests.conversation_title(conversation)
                        if proposed is not None:
                            if title_requests.secret:
                                proposed = proposed.replace(title_requests.secret, "[redacted]")
                            with session.learning_commit():
                                # A manual rename can happen while the provider is responding.
                                if not (session.path / "title.txt").exists():
                                    write_title(session.path, " ".join(proposed.split())[:100])
                except (Timeout, FileNotFoundError, InterruptedError):
                    pass
                except Exception as exc:
                    with suppress(FileNotFoundError):
                        event("title_error", {"reason": type(exc).__name__, "route": route})

            conversation = None
            with span(config["otlp_endpoint"], "agent.run") as operation:
                operation.set_attribute("reflexio.run.id", identity)
                if operation.is_recording():
                    event("trace", format(operation.get_span_context().trace_id, "032x"))
                if tune or extract_only:
                    record_learning(extract(history, requests, catalog, offline=tune))
                else:
                    event("user", message)
                    prior = [e for e in history if e["kind"] in {"user", "assistant"}]
                    recent = prior[-16:]
                    learning_context = [(e["kind"], e["data"][-700:]) for e in recent[-2:]]
                    attachment = None
                    if image:
                        event(
                            "attachment",
                            {"artifact": session.artifact(image, image_suffix(image)).name},
                        )
                        attachment = (image, "Image attached to the current user message.")
                    elif previous := session.recent_attachment(
                        history, {e["run"] for e in recent if e["kind"] == "user"}
                    ):
                        attachment = (
                            previous,
                            "Reference image attached to an earlier message in this conversation.",
                        )
                    skill_context = ""
                    if isinstance(message, str) and message.startswith("/"):
                        command = message.split(maxsplit=1)[0][1:]
                        name = command.removeprefix("skill:")
                        if ("skills", name) in catalog.entries:
                            skill_context = (
                                f"\nUser-selected skill: skills/{name}\n"
                                + catalog.entries["skills", name]
                            )
                    env = Environment(
                        session,
                        event,
                        requests,
                        browser,
                        catalog,
                        instructions=personal_instructions(),
                        host_prompt=host_prompt,
                        host_review=message if review_host else None,
                        html_preview=html_preview,
                        app_access=app_access,
                        attachment=attachment,
                        vault_root=vault.selected() if vault_access else None,
                    )
                    output = invoke(
                        env,
                        message,
                        "Conversation history: "
                        + json.dumps([(e["kind"], e["data"]) for e in recent])[-12000:]
                        + "\nCatalog:\n"
                        + catalog.retrieve(message)
                        + "\nInstalled tools, workflows and subagents:\n"
                        + "\n".join(
                            f"{k}/{n}"
                            for k, n in catalog.entries
                            if k in {"tools", "workflows", "subagents"}
                        )[:3000]
                        + "\nSaved tool names: "
                        + ", ".join(reusable.inventory())[:3000]
                        + chat_background()
                        + skill_context,
                    )
                    check()
                    event("assistant", output)
                    if requests.left and learning_worker is None:
                        learn()
                    if not demo and not (session.path / "title.txt").exists():
                        # Keep the opening topic when a later turn supplies the title.
                        context = prior if len(prior) <= 6 else [prior[0], *prior[-5:]]
                        conversation = [
                            *((e["kind"], e["data"]) for e in context),
                            ("user", message),
                            ("assistant", clean(output)),
                        ]
                        if title_worker is None:
                            name_chat(conversation)
            event("finished", "complete")
            if title_worker is not None and conversation is not None:
                with suppress(RuntimeError):
                    title_worker.submit(name_chat, conversation)
            if learning_worker is not None and not (tune or extract_only) and requests.left:
                try:
                    learning_worker.submit(learn)
                except RuntimeError:
                    report_learning_error("Memory worker is shutting down.")
        except Exception as exc:
            event(
                "finished",
                f"{type(exc).__name__}: {str(exc)[:250]}"
                if isinstance(exc, (ValueError, InterruptedError, RuntimeError))
                else type(exc).__name__,
            )
        finally:
            (session.path / "partial.txt").unlink(missing_ok=True)
            browser.close()
