"""Workspace Notes page over the same Markdown files as the agent."""

import os
import re
import stat
from base64 import b64encode
from collections import OrderedDict
from html import escape
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import UUID

from filelock import FileLock
from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core import topic_notes
from reflexio_agent.interfaces import note_answers, workspace_files
from reflexio_agent.tools import note_links, note_search, vault

LINK = re.compile(
    r"^reflexio_session: ([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", re.M
)


IMAGE_TYPES = {
    ".png": ("png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("jpeg", b"\xff\xd8\xff"),
    ".gif": ("gif", b"GIF8"),
    ".webp": ("webp", b"RIFF"),
}


class NoteRenderer(RendererHTML):
    def link_open(self, tokens, idx, options, env):
        token = tokens[idx]
        if re.fullmatch(r"attachments/[0-9a-f]{64}\.(pdf|docx)", token.attrGet("href")):
            token.attrSet("data-document", token.attrGet("href"))
            token.attrSet("tabindex", "0")
            token.attrSet("role", "button")
        if re.fullmatch(r"note-[a-f0-9]{32}\.[a-z0-9]+", token.attrGet("href")):
            token.attrSet("data-file", token.attrGet("href"))
            token.attrSet("tabindex", "0")
            token.attrSet("role", "button")
        if not token.attrGet("href").lower().startswith(("https://", "http://")):
            token.attrs.pop("href", None)
        else:
            token.attrSet("target", "_blank")
            token.attrSet("rel", "noopener noreferrer")
        return self.renderToken(tokens, idx, options, env)

    def image(self, tokens, idx, options, env):
        token = tokens[idx]
        alt = escape(token.content)
        src = token.attrGet("src")
        try:
            url = urlsplit(str(src))
            if url.scheme or url.netloc:
                return alt
            parts = vault.note_parts(unquote(url.path).removeprefix("./"))
            mime, signature = IMAGE_TYPES.get(Path(parts[-1]).suffix.lower(), ("", b""))
            if not mime or not env["remaining"] or not env["attempts"]:
                return alt
            env["attempts"] -= 1
            with vault.directory(env["root"], (*env["folder"], *parts[:-1])) as fd:
                with os.fdopen(os.open(parts[-1], vault.FILE, dir_fd=fd), "rb") as image:
                    info = os.fstat(image.fileno())
                    if (
                        not stat.S_ISREG(info.st_mode)
                        or info.st_nlink != 1
                        or info.st_size > env["remaining"]
                    ):
                        return alt
                    data = image.read(env["remaining"] + 1)
            if len(data) > env["remaining"]:
                return alt
            env["remaining"] -= len(data)
            if not data.startswith(signature) or (mime == "webp" and data[8:12] != b"WEBP"):
                return alt
            encoded = b64encode(data).decode("ascii")
            return f'<img loading="lazy" src="data:image/{mime};base64,{encoded}" alt="{alt}">'
        except (ValueError, OSError):
            return alt


def wiki_link(state, silent):
    match = note_search.WIKI.match(state.src, state.pos)
    if not match:
        return False
    if not silent:
        token = state.push("link_open", "a", 1)
        token.attrSet("href", "")
        token.attrSet("data-wiki", match[1])
        token.attrSet("role", "link")
        token.attrSet("tabindex", "0")
        state.push("text", "", 0).content = match[0][2:-2].partition("|")[2] or match[1]
        state.push("link_close", "a", -1)
    state.pos = match.end()
    return True


def embed(state, silent):
    """Recognize local Obsidian image embeds without rewriting code spans or fences."""
    if not state.src.startswith("![[", state.pos):
        return False
    match = re.match(
        r"!\[\[([^\]\n|]+)(?:\|[^\]\n]*)?\]\]", state.src[state.pos : state.pos + 1024]
    )
    if not match:
        return False
    if not silent:
        token = state.push("image", "img", 0)
        token.content = match[1]
        token.attrSet("src", match[1])
    state.pos += match.end()
    return True


_reader = MarkdownIt("commonmark", {"html": False}, renderer_cls=NoteRenderer)
_reader.enable(["table", "strikethrough"])
_reader.inline.ruler.before("image", "embed", embed)
_reader.inline.ruler.before("link", "wiki", wiki_link)


def render_note(root, path, body):
    # Keep the source outside editable ranges byte-for-byte, including list
    # markers, indentation, heading syntax and Markdown reference definitions.
    tokens = _reader.parse(body)
    lines = body.split("\n")
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line.encode("utf-16-le")) // 2 + 1)
    for i, token in enumerate(tokens):
        if token.type != "inline" or not token.map:
            continue
        block = tokens[i - 1]
        if block.type not in {"heading_open", "paragraph_open"}:
            continue
        start, end = token.map
        source = "\n".join(lines[start:end])
        column = source.rfind(token.content)
        if column < 0:
            continue
        pos = offsets[start] + len(source[:column].encode("utf-16-le")) // 2
        size = len(token.content.encode("utf-16-le")) // 2
        if block.hidden:
            block.hidden = tokens[i + 1].hidden = False
            block.attrSet("class", "tight")
        if (
            token.children
            and token.children[0].type == "text"
            and tokens[i - 2].type == "list_item_open"
            and re.match(r"\[[ xX]\] ", token.content)
        ):
            block.attrSet("data-check", token.content[1])
            token.children[0].content = token.children[0].content[4:]
            pos += 4
            size -= 4
        block.attrSet("data-start", str(pos))
        block.attrSet("data-size", str(size))
    return _reader.renderer.render(
        tokens,
        _reader.options,
        {
            "root": root,
            "folder": vault.note_parts(path)[:-1],
            "remaining": 4 * 1024 * 1024,
            "attempts": 64,
        },
    )


def split_note(path, text):
    header, boundary, body = text.partition("\n---\n")
    match = LINK.search(header)
    if boundary and header.startswith("---\n") and match:
        identity = match[1]
        if path == f"Reflexio Sessions/{identity}.md" and str(UUID(identity)) == identity:
            return header + boundary, body, identity
    return "", text, ""


def favorite(scope, path):
    return internal(home(), "note-stars") / vault.revision((scope + "/" + path).encode())


def preview(body):
    # Parse only a short excerpt. Listing notes must never open their attachments.
    blocks = []
    for token in _reader.parse(body[:300]):
        if token.children:
            blocks.append(
                "".join(
                    " " if child.type.endswith("break") else child.content
                    for child in token.children
                )
            )
        elif token.type in {"fence", "code_block"}:
            blocks.append(token.content)
    return " ".join(" ".join(blocks).split())[:150]


def catalog(index, embed, scope, query):
    linked_paths = topic_notes.linked_paths(scope)
    items = []
    matches = index.search(query, embed, limit=None) if query else [{"path": p} for p in index.docs]
    vocabulary = {tag.casefold(): tag for doc in index.docs.values() for tag in doc["tags"]}
    for hit in matches:
        path = hit["path"]
        doc = index.docs[path]
        text = doc["text"]
        _, body, source = split_note(path, text.replace("\r\n", "\n"))
        title = Path(path).stem
        if source:
            title = body.lstrip().split("\n", 1)[0].lstrip("# ") or title
        inferred = {
            vocabulary[word]
            for word in note_links.keywords(title + " " + body)
            if word in vocabulary
        } - set(doc["tags"])
        items.append(
            dict(
                path=path,
                title=title[:180],
                heading=body[2:182].split("\n", 1)[0].strip() if body.startswith("# ") else "",
                linked=bool(source) or path in linked_paths,
                revision=doc["revision"],
                preview=preview(hit.get("passage", body)),
                tags=doc["tags"],
                inferred=sorted(inferred)[:3],
                modified=doc["modified"],
                starred=favorite(scope, path).is_file(),
            )
        )
    return {"scope": scope, "items": items}


def knowledge(args, scope, index, embed):
    op = args["op"]
    query = args.get("query", "").strip()
    if op == "list":
        result = catalog(index, embed, scope, query)
        if query and embed is None and index.docs:
            result["offer_search"] = True
        return result
    if op == "suggest":
        path = args.get("path", "")
        text = index.docs[path]["text"] if path else args["content"]
        return note_links.suggest(index, embed, text, path)
    if op == "review":
        issues = []
        linked = topic_notes.linked_paths(scope)
        for path, kind, other, detail in note_links.review(index.docs):
            if kind == "Ready to archive" and path in linked:
                continue
            revision = index.docs[path]["revision"]
            target = index.docs.get(other, {}).get("revision")
            key = (scope, path, kind, other, detail, revision, target)
            issues.append(
                dict(
                    path=path,
                    kind=kind,
                    other=other,
                    detail=detail,
                    revision=revision,
                    id=vault.revision(str(key).encode()),
                )
            )
        return {"items": issues}
    if op == "find":
        return {"scope": scope, "items": index.search(query, embed)}
    return note_answers.select_sources(args, index, embed)


# A lost response can leave a client without its new path. Remember only
# recent receipts, never note text. Access is serialized by the folder lock.
_creations: OrderedDict[tuple[str, UUID], tuple[str, str]] = OrderedDict()


def note_content(args):
    title = " ".join(args.get("title", "").split())
    content = args["content"]
    return title, f"# {title}\n\n{content}" if title else content


def create_note(root, args):
    """Use the title for presentation, and only a safe leaf of it for storage."""
    title, content = note_content(args)
    key = (args["scope"], UUID(args["draft_id"])) if "draft_id" in args else None
    if key and key in _creations:
        path, revision = _creations[key]
        if vault.operate(root, {"op": "read", "path": path})["revision"] != revision:
            raise ValueError("The note changed. Reopen it before editing.")
        return {
            "created": path,
            "revision": revision,
            "retry": vault.revision(content.encode()) != revision,
        }
    if not content.strip():
        # The editor cleared a draft while its first write was unconfirmed.
        if key:
            return {"empty": True}
        raise ValueError("Write something first.")
    if not title:
        first = content.lstrip().split("\n", 1)[0]
        title = preview(first).removeprefix("[ ] ").removeprefix("[x] ")
    stem = re.sub(r'[\x00-\x1f<>:"/\\|?*#\[\]]+', " ", title)
    stem = re.sub(r"\.md$", "", " ".join(stem.split()), flags=re.I).strip(". ")
    stem = stem.encode()[:180].decode(errors="ignore").rstrip(". ") or "Note"
    folder = args.get("folder", "")
    prefix = folder + "/" if folder else ""
    # Exclusive creation also protects against another editor saving between attempts.
    for index in range(1, 1001):
        suffix = "" if index == 1 else f" ({index})"
        path = f"{prefix}{stem}{suffix}.md"
        try:
            result = vault.operate(root, {"op": "create", "path": path, "content": content})
        except FileExistsError:
            continue
        if key:
            _creations[key] = path, result["revision"]
            if len(_creations) > 256:
                _creations.popitem(last=False)
        return result
    raise ValueError("Choose another title.")


def handle(args, *, secret=None, check=lambda: True) -> dict:
    root = vault.selected()
    op = args["op"]
    if not root:
        if op == "list":
            return {"items": []}
        raise ValueError("Choose a notes folder first.")
    info = root.stat()
    scope = vault.folder_identity(root, info)
    if op not in {"list", "find"} and args.get("scope") != scope:
        raise ValueError("The notes folder changed. Reopen Notes.")
    if op in {"topic_save", "topic_dismiss", "topic_undo"}:
        return topic_notes.decide(root, args)
    if op in {"files", "contents", "file", "file_star", "import"}:
        return workspace_files.handle(root, info, args, lambda path: favorite(scope, path), check)
    if op in {"list", "find", "review", "suggest", "ask", "topic", "audit"}:
        result = note_search.inspect_notes(
            root, lambda index, embed: knowledge(args, scope, index, embed)
        )
        if op in {"ask", "topic", "audit"}:
            return note_answers.generate(root, args, result, secret, check)
        assert isinstance(result, dict)
        if op == "list":
            return {**result, "folder": str(root), "files": workspace_files.enabled(scope)}
        return result
    path = args.get("path", "")
    if op == "document_preview":
        return topic_notes.document_preview(root, path, args["target"])
    if op == "render":
        body = args["content"]
        if len(body.encode()) > vault.MAX_NOTE_BYTES:
            raise ValueError("The note exceeds the 256 KB limit.")
        return {"html": render_note(root, path, body)}
    if op == "create" and "title" not in args:
        return vault.execute(root, args)
    with FileLock(internal(home(), "config.lock")):
        if vault.selected() != root:
            raise ValueError("The notes folder changed. Reopen Notes.")
        if op == "create":
            return create_note(root, args)
        current = vault.operate(root, {"op": "read", "path": path})
        text = current["content"]
        header, body, identity = split_note(path, text.replace("\r\n", "\n"))
        if op == "read":
            session = home() / "sessions" / identity
            source = (
                identity
                if identity and session.is_dir() and not (session / "deleted").exists()
                else ""
            )
            sources = topic_notes.sources(root, path)
            return {
                **current,
                "content": body,
                "html": render_note(root, path, body) if args.get("render", True) else "",
                "source": source,
                "sources": sources,
                "linked": bool(identity or sources),
            }
        star = favorite(scope, path)
        if op == "star":
            star.parent.mkdir(exist_ok=True)
            if args["starred"]:
                star.touch()
            else:
                star.unlink(missing_ok=True)
            return {}
        if args.get("revision") != current["revision"]:
            raise ValueError("The note changed. Reopen it before editing.")
        if op == "update":
            content = header + note_content(args)[1]
            if "\r\n" in text:
                content = content.replace("\n", "\r\n")
            return vault.operate(root, {**args, "content": content})
        if op == "move" and not identity and not topic_notes.sources(root, path):
            target = args["target"]
            vault.operate(root, {"op": "create", "path": target, "content": text})
            if star.exists():
                star.replace(favorite(scope, target))
        elif op != "delete":
            raise ValueError("Choose a valid note action.")
        result = vault.operate(root, {**args, "op": "delete"})
        topic_notes.detach(root, path)
        star.unlink(missing_ok=True)
        return result
