"""Input estimates for chat. Actual usage comes from provider receipts."""

from dataclasses import dataclass

from reflexio_agent.configuration import official_endpoint


def tokens(text):
    # Approximate three ASCII bytes per token. Allow two tokens per CJK character.
    return (
        (len(text) + 2) // 3
        if text.isascii()
        else sum(1 if ord(c) < 128 else 6 if ord(c) <= 65535 else 12 for c in text) // 3 + 1
    )


def cost(message):
    content = message["content"]
    if isinstance(content, str):
        return 6 + tokens(content)
    return 6 + sum(tokens(p["text"]) if p["type"] == "text" else 2048 for p in content)


@dataclass(frozen=True)
class Budget:
    window: int

    @classmethod
    def resolve(cls, config):
        model = config.get("model", "")
        provider = config.get("provider", "")
        default = 32768
        if official_endpoint(provider, config.get("base_url", "")):
            if model.startswith(("gpt-4o", "gpt-4.1", "gpt-5", "gpt-6")):
                default = 128000
            elif model.startswith(("claude-sonnet-4", "claude-opus-4")):
                default = 200000
        elif model.startswith(("llama", "qwen", "gemma", "gpt-oss")):
            default = 8192
        window = config.get("context_window", default)
        if type(window) is not int or window < 4096:
            raise ValueError("context_window must be an integer of at least 4096 tokens")
        return cls(window)

    @property
    def output(self):
        return min(2500, self.window * 15 // 100)

    @property
    def available(self):
        # Leave room for provider framing, invalid-JSON recovery and the final call reminder.
        return self.window - self.window * 15 // 100 - 256

    def allocate(self, space, demands):
        """Distribute remaining space by target weight, lending unused capacity."""
        weights = {"recent": 25, "working": 15, "knowledge": 15, "observations": 15}
        result = dict.fromkeys(demands, 0)
        pending = dict(demands)
        while pending:
            total = sum(weights[k] for k in pending)
            key = min(pending, key=lambda k: pending[k] / weights[k])
            result[key] = min(pending.pop(key), space * weights[key] // total)
            space -= result[key]
        return result
