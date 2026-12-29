import ipaddress
import logging
import os
import sqlite3
from contextlib import closing
from urllib.parse import urlsplit

import httpx
import numpy as np

from reflexio_agent.components import digest
from reflexio_agent.configuration import home
from reflexio_agent.configuration.model_server import check_destination
from reflexio_agent.configuration.storage import internal

logger = logging.getLogger(__name__)
MODEL = "local/multilingual-e5-small"
WIDTH = 384
CHUNK_SIZE = 400
CHUNK_STEP = 336
BATCH_SIZE = 32
MIN_SIMILARITY = 0.75
PROVIDER_ERRORS = (
    httpx.HTTPError,
    httpx.InvalidURL,
    KeyError,
    TypeError,
    ValueError,
    OverflowError,
)


def _endpoint(base: str) -> str:
    url = urlsplit(base)
    host = url.hostname or ""
    if (
        not host
        or url.username is not None
        or url.query
        or url.fragment
        or not (url.scheme == "https" or (url.scheme == "http" and _loopback(host)))
    ):
        raise ValueError("Use a loopback HTTP or HTTPS embedding endpoint")
    return base.rstrip("/") + "/embeddings"


def _loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _embed(client, endpoint, model, texts):
    check_destination(endpoint.removesuffix("/embeddings"))
    response = client.post(endpoint, json={"model": model, "input": texts})
    response.raise_for_status()
    data = sorted(response.json()["data"], key=lambda row: row["index"])
    if [row["index"] for row in data] != list(range(len(texts))):
        raise ValueError("Missing or repeated embedding indices")
    vectors = np.asarray([row["embedding"] for row in data], dtype="<f4")
    if vectors.shape != (len(texts), WIDTH) or not np.isfinite(vectors).all():
        raise ValueError("Invalid multilingual E5 embedding")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms == 0):
        raise ValueError("Invalid embedding norm")
    return vectors / norms


def _passages(entries):
    for (kind, name), body in entries.items():
        for offset in range(0, max(1, len(body) - (CHUNK_SIZE - CHUNK_STEP)), CHUNK_STEP):
            if text := body[offset : offset + CHUNK_SIZE].strip():
                passage = f"{name.replace('-', ' ')}\n{text}"
                yield offset, kind, name, digest(passage), passage, text


def _fill_cache(db, client, endpoint, model, namespace, current, stored, reserve, check):
    missing = [identifier for identifier in current if identifier not in stored][:BATCH_SIZE]
    if not missing:
        return
    try:
        reserve()
        vectors = _embed(client, endpoint, model, [f"passage: {current[item]}" for item in missing])
    except PROVIDER_ERRORS as exc:
        logger.info("Catalog embedding refresh unavailable (%s)", type(exc).__name__)
        return
    check()
    additions = {item: vector.tobytes() for item, vector in zip(missing, vectors, strict=True)}
    with db:
        db.executemany(
            "INSERT OR REPLACE INTO embeddings VALUES (?, ?, ?)",
            ((namespace, item, vector) for item, vector in additions.items()),
        )
    stored.update(additions)


def semantic_matches(entries, query, requests, *, expansion=""):
    base = requests.config.get("memory_embedding_url")
    if not isinstance(base, str) or not base:
        return []
    try:
        cache = internal(home(), "memory-search.sqlite3")
        if not entries:
            if cache.is_file():
                with closing(sqlite3.connect(cache, timeout=1)) as db, db:
                    db.execute("DELETE FROM embeddings")
            return []
        if requests.left <= 0 or not query.strip():
            return []
        endpoint = _endpoint(base)
        model = requests.config.get("memory_embedding_model", MODEL)
        local = _loopback(urlsplit(endpoint).hostname)

        def reserve():
            requests.check()
            check_destination(endpoint.removesuffix("/embeddings"))
            if not local:
                if requests.left <= 3:
                    raise ValueError("No budget for hosted embeddings")
                requests.left -= 1
                requests.event(
                    "request", {"purpose": "memory_embedding", "remaining": requests.left}
                )

        # Scope reuse to the embedding endpoint and model, separate from chat credentials.
        namespace = digest(f"e5:v1:{endpoint}:{model}")
        key = os.getenv("REFLEXIO_MEMORY_EMBEDDING_KEY")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        passages = sorted(_passages(entries), key=lambda row: row[0])
        current = {identifier: passage for _, _, _, identifier, passage, _ in passages}
        with closing(sqlite3.connect(cache, timeout=1)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS embeddings ("
                "namespace TEXT, digest TEXT, vector BLOB, PRIMARY KEY (namespace, digest))"
            )
            stored = dict(
                db.execute(
                    "SELECT digest, vector FROM embeddings WHERE namespace = ?", (namespace,)
                )
            )
            stale = stored.keys() - current.keys()
            with db:
                db.execute("DELETE FROM embeddings WHERE namespace != ?", (namespace,))
                db.executemany(
                    "DELETE FROM embeddings WHERE namespace = ? AND digest = ?",
                    ((namespace, identifier) for identifier in stale),
                )
            with httpx.Client(timeout=3, headers=headers, trust_env=False) as client:
                queries = dict.fromkeys(text for text in (query, expansion) if text)
                reserve()
                query_vectors = _embed(
                    client, endpoint, model, [f"query: {text[:1000]}" for text in queries]
                )
                _fill_cache(
                    db, client, endpoint, model, namespace, current, stored, reserve, requests.check
                )
        requests.check()
        best = {}
        for _, kind, name, identifier, _, text in passages:
            if identifier in stored:
                vector = np.frombuffer(stored[identifier], dtype="<f4")
                score = float((query_vectors @ vector).max())
                previous = best.get((kind, name))
                if score >= MIN_SIMILARITY and (previous is None or score > previous[0]):
                    best[kind, name] = (score, text)
        return [
            (kind, name, text)
            for (kind, name), (_, text) in sorted(best.items(), key=lambda item: -item[1][0])
        ]
    except InterruptedError:
        raise
    except (*PROVIDER_ERRORS, OSError, sqlite3.Error) as exc:
        logger.info("Catalog semantic search unavailable (%s)", type(exc).__name__)
        return []


def launcher_matches(config, query, titles):
    """Optional second pass over visible workspace titles. No hosted fallback or disk cache."""
    base = config.get("memory_embedding_url")
    if not (config.get("launcher_semantic") is True and isinstance(base, str) and titles):
        return []
    try:
        endpoint = _endpoint(base)
        if urlsplit(endpoint).hostname not in {"127.0.0.1", "::1"}:
            return []
        texts = [f"query: {query[:256]}", *(f"passage: {text[:180]}" for text in titles[:32])]
        with httpx.Client(timeout=2, trust_env=False) as client:
            vectors = _embed(client, endpoint, config.get("memory_embedding_model", MODEL), texts)
        # A title lacks the context of a passage. Discard weak neighbours.
        scores = vectors[1:] @ vectors[0]
        return [int(i) for i in np.argsort(-scores)[:4] if scores[i] >= 0.84]
    except PROVIDER_ERRORS:
        return []
