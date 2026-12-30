"""Local Python results. Only a receipt crosses the model boundary."""

import json
from uuid import UUID, uuid4

from reflexio_agent.tools import program, vault


class Receipt(dict):
    """Only host publication can finalize a local handoff."""


def publish(env, record, check):
    note = (record["scope"], record["note"], record["revision"]) if "note" in record else None
    if note and note in env.delivered_notes:
        return
    if "patch" in record:
        file = env.session.artifact(record["patch"].encode(), ".patch")
    else:
        file = env.session.artifact(program.encode(record), ".local")
    try:
        check()
        env.event("local_result", file.name if "patch" in record else file.stem)
        if note:
            env.delivered_notes.add(note)
        return file.name
    except Exception:
        file.unlink(missing_ok=True)
        raise


def delivery_check(env, root, scope):
    def check():
        env.requests.check()
        if env.capabilities.steering:
            env.capabilities.steering.check_action()
        if root and (not scope or vault.selected() != root or vault.folder_scope(root) != scope):
            raise ValueError("Folder changed")

    return check


def notes(env, args):
    """Hand off matching notes directly without sending search hits to the model."""
    if not env.capabilities.local_results or env.depth or args.get("delivery") != "user":
        raise ValueError("Local delivery requires a chat on the host.")
    root = env.vault_root
    scope = vault.folder_scope(root)
    check = delivery_check(env, root, scope)
    if args["op"] not in ("search", "read") or not scope:
        raise ValueError("Choose a connected note or search.")
    check()
    data = vault.execute(root, args, check=check)
    check()
    matches = data["content"] if args["op"] == "search" else [data]
    # A filename query also matches the common "md" extension in full-text search.
    if args["op"] == "search" and args["query"].strip().casefold().endswith(".md"):
        filename = args["query"].strip().casefold()
        matches = [
            item
            for item in matches
            if item["path"].casefold().endswith("/" + filename)
            or item["path"].casefold() == filename
        ]
    matches = {item["path"]: item for item in matches}
    for item in matches.values():
        check()
        publish(
            env,
            {"note": item["path"], "revision": item["revision"], "scope": scope},
            check,
        )
    return Receipt(delivered=len(matches)) if matches else {"delivered": 0}


def run(env, args, source):
    if not env.capabilities.local_results or env.depth or env.parallel:
        raise ValueError("Local delivery requires a chat on the host.")
    mode = args.get("delivery")
    if mode not in ("user", "hold") or set(args) - {"code", "delivery", "previous"}:
        raise ValueError("Choose user or hold for local delivery.")
    root = env.vault_root
    scope = vault.folder_scope(root)
    check = delivery_check(env, root, scope)

    def read(action):
        # Never journal nested arguments, listings, exceptions or search matches.
        check()
        if (
            "delivery" in action["args"]
            or action["tool"] != "vault"
            or action["args"].get("op") not in ("read", "search", "list")
        ):
            raise ValueError("Only note reads are available")
        data = env.dispatch("vault", action["args"], source)
        op = action["args"]["op"]
        for item in data["content"] if op == "search" else [data] if op == "read" else []:
            if revisions.setdefault(item["path"], item["revision"]) != item["revision"]:
                raise ValueError("Note changed")
        return {"result": data}

    try:
        revisions = {}
        previous = None
        if "previous" in args:
            prior_scope, previous, prior_revisions = env.held_results[args["previous"]]
            if scope != prior_scope:
                raise ValueError("Folder changed")
            revisions.update(prior_revisions)
            for path in prior_revisions:
                read({"tool": "vault", "args": {"op": "read", "path": path}})
        value = program.run(args["code"], previous, check, read)
        check()
        if mode == "hold":
            ref = uuid4().hex
            env.held_results[ref] = (scope, value, revisions)
            return {"held": ref}
        if isinstance(value, dict) and value.keys() == {"note"}:
            # Keep a revision-bound pointer rather than a duplicate of the note.
            path = value["note"]
            note = read({"tool": "vault", "args": {"op": "read", "path": path}})["result"]
            record = {"note": path, "revision": note["revision"], "scope": scope}
        else:
            text = (
                value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
            )
            if not text.strip() or len(text.encode()) > 65536:
                raise ValueError("Empty or oversized result")
            record = {"text": text}
        check()
        publish(env, record, check)
        return Receipt(delivered=True)
    except InterruptedError:
        raise
    except (KeyError, TypeError, ValueError, OSError, RecursionError):
        # The guest can put arbitrary private data in an exception.
        raise ValueError(
            "Local processing failed. Do not retry through a model-visible read."
        ) from None


def view(session, ref, *, path_only=False):
    """Resolve only a published result in this session on explicit host access."""
    try:
        key = ref.removesuffix(".patch")
        if UUID(key).hex != key or not any(
            e["kind"] == "local_result" and e["data"] == ref for e in session.events()
        ):
            return None
        file = session.path / "artifacts" / (ref if ref != key else ref + ".local")
        if file.is_symlink() or file.parent.is_symlink():
            return None
        if key != ref and file.is_file():
            return str(file) if path_only else file.read_text()
        record = json.loads(file.read_bytes())
        if "text" in record:
            return record["text"]
        root = vault.selected()
        if root and vault.folder_scope(root) == record["scope"]:
            note = vault.execute(root, {"op": "read", "path": record["note"]})
            if note["revision"] == record["revision"]:
                if path_only:
                    return str(root / note["path"])
                return note["path"] + "\n\n" + note["content"]
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None
