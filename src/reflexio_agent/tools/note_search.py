"""Rebuildable, host-local passage index shared by chat and the Notes library."""

import os
import re
import sqlite3
import stat
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

from reflexio_agent.tools import vault

TAG = re.compile(r"(?<!\S)#([\w/-]+)")
WIKI = re.compile(r"(?<!!)\[\[([^\]\n|#]+)(?:[#|][^\]\n]*)?\]\]")
LOCK = threading.Lock()


@lru_cache(maxsize=1)
def encoder(*, local_only=False):
    from huggingface_hub import hf_hub_download
    from safetensors.numpy import load_file
    from tokenizers import Tokenizer

    def fetch(name):
        return hf_hub_download(
            "minishlab/potion-base-8M",
            name,
            revision="bf8b056651a2c21b8d2565580b8569da283cab23",
            token=False,
            local_files_only=local_only,
        )

    tokenizer = Tokenizer.from_file(fetch("tokenizer.json"))
    weights = load_file(fetch("model.safetensors"))["embeddings"]

    def embed(text):
        ids = tokenizer.encode(text, add_special_tokens=False).ids
        vector = weights[ids or [0]].mean(axis=0)
        return vector / max(float(np.linalg.norm(vector)), 1e-9)

    return embed


def files(root, parts=()):
    with vault.directory(root, parts) as fd:
        with os.scandir(fd) as entries:
            names = sorted(e.name for e in entries if not e.name.startswith("."))
        for name in names:
            path = "/".join((*parts, name))
            try:
                vault.note_parts(path)
                path.encode()
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) and len(parts) < 64:
                    yield from files(root, (*parts, name))
                elif vault.markdown(name) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    yield path, fd, name, info
            except (ValueError, OSError):
                continue


def passages(text):
    heading = ""
    for section in re.split(r"(?m)(?=^#{1,6} )", text):
        if section.startswith("#"):
            heading = section.split("\n", 1)[0][:120]
        for start in range(0, len(section), 1200):
            piece = section[start : start + 1200].strip()
            if piece:
                yield heading, piece


class Index:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("CREATE VIRTUAL TABLE chunks USING fts5(path,heading,body)")
        self.docs = {}
        self.vectors = {}

    def sync(self, root, embed):
        removed = set(self.docs)
        for path, fd, name, info in files(root):
            stamp = (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size)
            prior = self.docs.get(path)
            if prior and prior["stamp"] == stamp:
                removed.discard(path)
                continue
            try:
                raw, _ = vault.read_note(fd, name)
                text = raw.decode()
            except (OSError, ValueError):
                continue
            removed.discard(path)
            if prior:
                self.drop(path)
            doc: dict = dict(
                stamp=stamp,
                text=text,
                revision=vault.revision(raw),
                modified=info.st_mtime,
                rows=[],
                tags=sorted(set(TAG.findall(text)))[:100],
            )
            self.docs[path] = doc
            for heading, piece in passages(text):
                row = self.db.execute(
                    "INSERT INTO chunks VALUES(?,?,?)", (path, heading, piece)
                ).lastrowid
                doc["rows"].append(row)
                if embed:
                    self.vectors[row] = embed(f"{Path(path).stem} {heading} {piece}")
        for path in removed:
            self.drop(path)
        self.db.commit()

    def drop(self, path):
        for row in self.docs.pop(path)["rows"]:
            self.db.execute("DELETE FROM chunks WHERE rowid=?", (row,))
            self.vectors.pop(row, None)

    def search(self, query, embed, *, paths=None, limit=8):
        query = query.strip()[:500]
        if not query:
            return []
        words = [
            w
            for w in re.findall(r"\w+", query.casefold())
            if w
            not in {
                "a",
                "an",
                "what",
                "the",
                "were",
                "is",
                "do",
                "did",
                "in",
                "to",
                "we",
                "my",
                "for",
                "of",
                "how",
                "on",
                "our",
                "are",
                "about",
                "and",
            }
        ]
        scores = {}
        if words:
            for rank, (row,) in enumerate(
                self.db.execute(
                    "SELECT rowid FROM chunks WHERE chunks MATCH ? ORDER BY bm25(chunks,3,2,1)",
                    (" OR ".join(f'"{w}"' for w in words[:32]),),
                )
            ):
                scores[row] = 0.7 + 0.3 / (rank + 1)
        if embed and words and self.vectors:
            vec = embed(query)
            for row, vector in self.vectors.items():
                similarity = float(vector @ vec)
                if similarity >= 0.33 or row in scores:
                    scores[row] = scores.get(row, 0) + similarity
        hits = []
        for path, doc in self.docs.items():
            if paths is not None and path not in paths:
                continue
            exact = query and query.casefold() in (path + "\n" + doc["text"]).casefold()
            best = max(doc["rows"], key=lambda r: scores.get(r, 0), default=None)
            if not exact and best not in scores:
                continue
            heading, piece = self.db.execute(
                "SELECT heading,body FROM chunks WHERE rowid=?", (best,)
            ).fetchone() or ("", "")
            if exact and query.casefold() not in piece.casefold():
                offset = doc["text"].casefold().find(query.casefold())
                if offset >= 0:
                    start = max(0, offset - 200)
                    piece = doc["text"][start : start + 1200]
                    heading = ""
            hits.append(
                dict(
                    path=path,
                    heading=heading,
                    passage=piece,
                    revision=doc["revision"],
                    score=scores.get(best, 0) + int(bool(exact)),
                    modified=doc["modified"],
                )
            )
        return sorted(hits, key=lambda h: (-h["score"], -h["modified"]))[:limit]


@lru_cache(maxsize=1)
def cached(root, semantic):
    return Index()


@lru_cache(maxsize=2)
def available_encoder(download):
    # A missing or unreadable optional model must never block the library.
    try:
        return encoder() if download else encoder(local_only=True)
    except Exception:
        return None


def install(scope):
    if not scope or vault.folder_scope(vault.selected()) != scope:
        raise ValueError("The notes folder changed. Reopen Files.")
    try:
        encoder()
    except Exception as exc:
        raise ValueError("Download failed. You can still search by keyword.") from exc
    available_encoder.cache_clear()
    vault.set_automation("semantic", True, scope=scope)


def inspect_notes(root, callback):
    preference = vault.read_config().get("notes_semantic")
    embed = None if preference is False else available_encoder(preference is True)
    semantic = embed is not None
    with LOCK:
        index = cached(root, semantic)
        index.sync(root, embed)
        result = callback(index, embed)
    if vault.selected() != root:
        raise ValueError("The notes folder changed. Reopen Notes.")
    return result
