import json
import time

import httpx
from pydantic_core import from_json

from reflexio_agent.observability import span


class Requests:
    def __init__(self, config, event, check, demo=False, secret="", preview=None):
        self.config = config
        self.event = event
        self.check = check
        self.left = config["calls"]
        self.demo = demo
        self.secret = secret
        self.preview = preview
        self.image: bytes | None = None

    def ask(self, messages, purpose):
        self.check()
        if self.left <= 0:
            raise RuntimeError("Request budget exhausted")
        self.left -= 1
        self.event("request", {"purpose": purpose, "remaining": self.left})
        if self.demo:
            if purpose in {"extract", "tune"}:
                return {"changes": []}
            return {"reply": "Offline demo: " + str(messages[-1]["content"])[:300]}
        payload = {
            "model": self.config["model"],
            "messages": messages,
            "response_format": {"type": "json_object"},
            "max_tokens": 2500,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        with span(self.config["otlp_endpoint"], "model.request") as operation:
            operation.set_attribute("gen_ai.request.model", self.config["model"])
            with httpx.stream(
                "POST",
                self.config["base_url"].rstrip("/") + "/chat/completions",
                headers={"Authorization": "Bearer " + self.secret},
                timeout=60,
                json=payload,
            ) as response:
                response.raise_for_status()
                content = ""
                last_update = 0
                for line in response.iter_lines():
                    self.check()
                    if not line.startswith("data:"):
                        continue
                    value = line[5:].strip()
                    if value == "[DONE]":
                        break
                    data = json.loads(value)
                    if data.get("usage"):
                        self.event(
                            "usage", {k: v for k, v in data["usage"].items() if isinstance(v, int)}
                        )
                    for choice in data.get("choices", [])[:1]:
                        content += choice["delta"].get("content") or ""
                    if len(content) > 100000:
                        raise ValueError("Provider response too long")
                    if purpose == "chat" and self.preview and time.monotonic() - last_update > 0.12:
                        try:
                            partial = from_json(content, allow_partial="trailing-strings")
                        except ValueError:
                            continue
                        if isinstance(partial, dict) and isinstance(partial.get("reply"), str):
                            self.preview(partial["reply"])
                            last_update = time.monotonic()
                result = json.loads(content)
                if not isinstance(result, dict):
                    raise ValueError("Expected a JSON object")
                return result
