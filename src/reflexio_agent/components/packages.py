"""Immutable, owner-reviewed releases. Only the host can change installed software."""

import json
import re
from contextlib import suppress
from graphlib import CycleError, TopologicalSorter
from uuid import uuid4

from filelock import FileLock

from reflexio_agent.components import _replace_text, _write, digest, target
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.skills import is_rule, metadata
from reflexio_agent.workflows import steps

LIMIT = 900_000
KINDS = {"skills", "workflows", "page", "language", "retriever", "subagents", "adapter"}
NAME = r"[a-z][a-z0-9-]{0,47}"


def fingerprint(item):
    return digest(json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False))


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Choose a regular package file under 900 KB.")
    return validate(json.loads(path.read_text()))


def language(data):
    if not isinstance(data, dict) or data.keys() != {"tag", "label", "messages"}:
        raise ValueError("Expected tag, label and messages.")
    tag, label, messages = data["tag"], data["label"], data["messages"]
    if (
        not isinstance(tag, str)
        or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?", tag)
        or tag == "en"
        or not isinstance(label, str)
        or not label.strip()
        or len(label) > 60
        or not label.isprintable()
        or not isinstance(messages, dict)
        or not messages
    ):
        raise ValueError("Invalid language pack.")
    slots = re.compile(r"\{[\w.-]+\}")
    for key, text in messages.items():
        if (
            not isinstance(key, str)
            or key in ("__proto__", "constructor", "prototype")
            or not isinstance(text, str)
            or not text.strip()
            or len(text) > 4096
            or sorted(slots.findall(key)) != sorted(slots.findall(text))
        ):
            raise ValueError("Check translated text and placeholders.")


def validate(item):
    if (
        not isinstance(item, dict)
        or item.keys()
        - {"format", "name", "revision", "author", "purpose", "parts", "requires", "parent"}
        or type(item.get("format")) is not int
        or item["format"] != 1
        or type(item.get("revision")) is not int
        or item["revision"] < 1
        or not all(
            isinstance(item.get(k), str)
            and item[k].strip()
            and item[k].isprintable()
            and len(item[k]) <= 240
            for k in ("name", "author", "purpose")
        )
        or not re.fullmatch(NAME, item["name"])
        or not isinstance(item.get("parts"), dict)
        or not item["parts"]
        or item["parts"].keys() - KINDS
        or not isinstance(item.get("requires", {}), dict)
        or len(json.dumps(item, ensure_ascii=False).encode()) > LIMIT
    ):
        raise ValueError("Invalid or unsupported package.")
    name = item["name"]
    for dep, rev in item.get("requires", {}).items():
        if not re.fullmatch(NAME, dep) or dep == name or type(rev) is not int or rev < 1:
            raise ValueError("Invalid dependency.")
    if "parent" in item and (
        not isinstance(item["parent"], str) or not re.fullmatch("[0-9a-f]{64}", item["parent"])
    ):
        raise ValueError("Invalid parent digest.")
    for kind, body in item["parts"].items():
        if kind == "adapter":
            from reflexio_agent.subagents.specialists import CLIENTS

            if (
                "subagents" not in item["parts"]
                or not isinstance(body, dict)
                or body.keys() != {"version", "runtime"}
                or type(body["version"]) is not int
                or body["version"] != 1
                or not isinstance(body["runtime"], str)
                or body["runtime"] not in CLIENTS
            ):
                raise ValueError("Choose a compatible specialist adapter.")
            continue
        if kind == "language":
            language(body)
            continue
        if (
            not isinstance(body, str)
            or not body.strip()
            or len(body.encode()) > (500000 if kind == "page" else 50000)
        ):
            raise ValueError("Invalid component size.")
        if kind in ("skills", "workflows", "subagents"):
            target(kind, name)
            if kind == "skills":
                metadata(name, body)
                if is_rule(body):
                    raise ValueError("Packages cannot set standing instructions.")
            elif kind == "workflows":
                steps(body)
            else:
                from reflexio_agent.context.handoff import PRIVATE

                if re.search(r"(?i)#+\s*specialist\s+memory", body) or PRIVATE.search(body):
                    raise ValueError("Remove private specialist material before sharing.")
    return item


def state_path():
    path = internal(home(), "packages.json")
    if path.is_symlink():
        raise ValueError("Invalid package storage.")
    return path


def state(*, tolerant=False) -> dict:
    path = state_path()
    data: dict = (
        json.loads(path.read_text())
        if path.exists()
        else dict(installed={}, blocked=[], catalog={})
    )
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("installed"), dict)
        or not isinstance(data.get("catalog"), dict)
        or not isinstance(data.get("blocked"), list)
    ):
        raise ValueError("Invalid package storage. Restore the package index from backup.")
    for name, record in list(data["installed"].items()):
        try:
            if (
                not isinstance(record, dict)
                or not isinstance(record.get("generation"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", record["generation"])
                or type(record.get("enabled")) is not bool
                or validate(record.get("current"))["name"] != name
                or "previous" not in record
                or (record["previous"] is not None and validate(record["previous"])["name"] != name)
            ):
                raise ValueError("Invalid installation record.")
        except (OSError, ValueError, TypeError, KeyError):
            if not tolerant:
                raise
            del data["installed"][name]
    return data


def active(data):
    return {k: v["current"] for k, v in data["installed"].items() if v["enabled"]}


def available(kind):
    """Optional faults cannot prevent loading the built-in client."""
    with suppress(OSError, ValueError, KeyError, TypeError, RecursionError):
        data = state(tolerant=True)
        for name, item in active(data).items():
            if kind in item["parts"] and fingerprint(item) not in data["blocked"]:
                # Reinstall and rollback must never resurrect a previous sharing grant.
                generation = data["installed"][name]["generation"]
                yield name, item["parts"][kind], fingerprint([generation, item])


def check_set(data):
    tags = set()
    running = active(data)
    try:
        TopologicalSorter(
            {name: item.get("requires", {}) for name, item in running.items()}
        ).prepare()
    except CycleError as exc:
        raise ValueError("Package dependencies form a cycle.") from exc
    for name, item in running.items():
        if fingerprint(item) in data["blocked"]:
            raise ValueError("This revision is revoked.")
        for dep, rev in item.get("requires", {}).items():
            if running.get(dep, {}).get("revision", 0) < rev:
                raise ValueError(f"{name} requires {dep} revision {rev} or newer.")
        if pack := item["parts"].get("language"):
            if pack["tag"] in tags:
                raise ValueError("Another package supplies this language.")
            tags.add(pack["tag"])


def components(data):
    return {
        (kind, name): value.replace("\r\n", "\n").replace("\r", "\n")
        for name, item in active(data).items()
        for kind, value in item["parts"].items()
        if kind in ("skills", "workflows", "subagents")
    }


def publish(old, new):
    """Use normal component paths and revision history. Refuse local conflicts."""
    check_set(new)
    before, after = components(old), components(new)
    edits = []
    for key in sorted(before.keys() | after.keys()):
        if old["installed"].get(key[1]) == new["installed"].get(key[1]):
            continue
        file = target(*key)
        current = file.read_text() if file.exists() else None
        if current != before.get(key):
            raise ValueError(
                f"Local edits in {key[1]}. Back up and reconcile before changing this package."
            )
        if before.get(key) != after.get(key):
            edits.append(key)
    applied = []
    try:
        for key in edits:
            _write(key[0], key[1], after.get(key), digest(before.get(key)), origin="package")
            applied.append(key)
        _replace_text(state_path(), json.dumps(new))
    except Exception:
        for key in reversed(applied):
            _write(key[0], key[1], before.get(key), digest(after.get(key)), origin="undo")
        raise


def describe(item):
    return dict(
        name=item["name"],
        revision=item["revision"],
        purpose=item["purpose"],
        author=item["author"],
        parts=sorted(item["parts"]),
        requires=item.get("requires", {}),
        parent=item.get("parent"),
        digest=fingerprint(item),
    )


def listing(data) -> dict[str, list[dict]]:
    return dict(
        installed=[
            dict(
                **describe(v["current"]),
                enabled=v["enabled"],
                generation=v["generation"],
                revoked=fingerprint(v["current"]) in data["blocked"],
                rollback=describe(v["previous"])
                if v["previous"] and fingerprint(v["previous"]) not in data["blocked"]
                else None,
            )
            for v in data["installed"].values()
        ],
        catalog=[
            describe(i) for i in data["catalog"].values() if fingerprint(i) not in data["blocked"]
        ],
    )


def mutate(action, name, expected, item=None, *, previous=None, generation=None):
    with FileLock(internal(home(), "changes.lock")):
        data = state()
        old = json.loads(json.dumps(data))
        installed = data["installed"]
        record = installed.get(name)
        # Browser approvals span two requests. CLI operations run immediately.
        if generation is not None and generation != (record["generation"] if record else ""):
            raise ValueError("The installation changed. Review it again.")
        current = record and record["current"]
        if action in ("install", "update"):
            if action == "update":
                if not current or previous != fingerprint(current):
                    raise ValueError("The installation changed. Review it again.")
            elif current and item is None:
                raise ValueError("The installation changed. Review it again.")
            item = validate(item if item is not None else data["catalog"].get(name))
            if item["name"] != name or expected != fingerprint(item):
                raise ValueError("Inspect this release again.")
            if current and (
                item["revision"] <= current["revision"]
                or item.get("parent") != fingerprint(current)
            ):
                raise ValueError("Expected a newer revision derived from this installation.")
            if expected in data["blocked"]:
                raise ValueError("This revision is revoked.")
            installed[name] = dict(
                current=item,
                previous=current,
                generation=uuid4().hex,
                enabled=record["enabled"] if record else True,
            )
        else:
            if not record or not current or fingerprint(current) != expected:
                raise ValueError("The installation changed. Review it again.")
            if action == "remove":
                del installed[name]
            elif action == "rollback" and record["previous"]:
                if previous != fingerprint(record["previous"]) or previous in data["blocked"]:
                    raise ValueError(
                        "The rollback destination changed or was revoked. Review it again."
                    )
                record.update(current=record["previous"], previous=current, generation=uuid4().hex)
            elif action in ("enable", "disable"):
                record.update(enabled=action == "enable", generation=uuid4().hex)
            else:
                raise ValueError("Unknown or unavailable action.")
        publish(old, data)
        return listing(data)


def search(query):
    """Local discovery only. Never load instructions from a catalog into a prompt."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Choose a package search term.")
    data = listing(state())
    terms = query.casefold().split()
    results = []
    for source in ("installed", "catalog"):
        for entry in data[source]:
            text = " ".join([entry["name"], entry["purpose"], *entry["parts"]]).casefold()
            if entry.get("revoked") or not all(term in text for term in terms):
                continue
            if any(
                item["name"] == entry["name"] and item["revision"] >= entry["revision"]
                for item in results
            ):
                continue
            results.append(
                dict(
                    name=entry["name"],
                    revision=entry["revision"],
                    parts=entry["parts"],
                    status="available"
                    if source == "catalog"
                    else "enabled"
                    if entry["enabled"]
                    else "disabled",
                )
            )
            if len(results) == 8:
                return results
    return results
