"""Adapt explicit Chat Completions incompatibilities within a request's call budget."""

import json
import re
from contextlib import contextmanager
from typing import Any

import httpx

from reflexio_agent.configuration.model_server import check_destination


def adapt(payload, error):
    if not re.search(
        r"unsupported|not supported|does not support|unknown|unrecognized|not permitted|"
        r"not allowed|extra_forbidden|invalid parameter",
        error,
    ):
        return False
    if "image" in error or "vision" in error:
        raise ValueError("This model rejected image input. Choose a vision model in AI providers.")
    if "stream_options" in error and "stream_options" in payload:
        del payload["stream_options"]
    elif "stream" in error and payload["stream"]:
        payload["stream"] = False
        payload.pop("stream_options", None)
    elif (
        any(word in error for word in ("response_format", "json mode", "json_schema"))
        and "response_format" in payload
    ):
        del payload["response_format"]
    else:
        return False
    return True


def whole_reply(lines):
    """Normalize a complete reply for the same finish, usage and action validation."""
    parts = []
    size = 0
    for line in lines:
        size += len(line) + 1
        if size > 1_000_000:
            raise ValueError("Provider response too long")
        parts.append(line)
    try:
        data = json.loads("\n".join(parts))
        choice = data["choices"][0]
        choice["delta"] = choice["message"]
        if data.get("error") or not isinstance(choice["delta"]["content"], str):
            raise TypeError
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("The server returned an invalid chat response.") from exc
    yield "data: " + json.dumps(data)
    yield "data: [DONE]"


@contextmanager
def response(config, endpoint, path, payload, headers, timeout, reader, check, retry, hints):
    server = config["provider"] == "server"
    options: dict[str, Any] = {"trust_env": False} if server else {}
    if server and headers["Authorization"] == "Bearer ":
        headers = {}
    if server:
        # Retain only explicit transport rejections on this Requests instance.
        # A new turn or a different model starts with the full protocol again.
        for option in hints.get(payload["model"], ()):
            if option == "stream":
                payload[option] = False
            else:
                payload.pop(option, None)

    @contextmanager
    def dispatch(stopped):
        # Enter on the reader thread. Revalidate after queueing and before
        # starting each HTTP request, including retries.
        check_destination(endpoint, connection=config["model_server"]["id"] if server else None)
        # Stop may already have released the caller while a private runtime
        # was starting. Never send that abandoned turn from this reader.
        if stopped.is_set():
            raise InterruptedError("The request was stopped before dispatch.")
        with httpx.stream(
            "POST",
            endpoint + path,
            headers=headers,
            timeout=timeout,
            json=payload,
            **options,
        ) as stream:
            yield stream

    while True:
        with reader(dispatch, check) as (result, lines):
            if server and result.status_code in (400, 422):
                result.read()
                if adapt(payload, result.text.lower()):
                    hints[payload["model"]] = tuple(
                        k
                        for k in ("stream", "stream_options", "response_format")
                        if not payload.get(k)
                    )
                    if retry():
                        continue
            if (
                server
                and result.is_success
                and (
                    not payload["stream"]
                    or "application/json" in result.headers.get("content-type", "")
                )
            ):
                lines = whole_reply(lines)
            yield result, lines
            return
