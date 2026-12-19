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
        return 6 + tokens(content) + tokens(message.get("reasoning_content", ""))
    return 6 + sum(tokens(p["text"]) if p["type"] == "text" else 2048 for p in content)


@dataclass(frozen=True)
class Budget:
    window: int
    output_limit: int = 2500

    @classmethod
    def resolve(cls, config):
        model = config.get("model", "")
        provider = config.get("provider", "")
        default = 32768
        output_limit = 2500
        if official_endpoint(provider, config.get("base_url", "")):
            if provider in {"glm", "kimi", "kimi-code"} or (
                provider == "minimax" and model == "MiniMax-M3.1-Flash"
            ):
                # Reserve room for reasoning tokens within the same 15% window share.
                default = 65536
                output_limit = 8192
            elif model.startswith(("gpt-4o", "gpt-4.1", "gpt-5", "gpt-6")):
                default = 128000
            elif model.startswith(("claude-sonnet-4", "claude-opus-4")):
                default = 200000
        elif model.startswith(("llama", "qwen", "gemma", "gpt-oss")):
            default = 8192
        window = config.get("context_window", default)
        if type(window) is not int or window < 4096:
            raise ValueError("context_window must be an integer of at least 4096 tokens")
        return cls(window, output_limit)

    @property
    def output(self):
        return min(self.output_limit, self.window * 15 // 100)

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


class CapacityError(ValueError):
    """An incomplete decision must never be accepted as a completed review."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(f"Review deferred ({reason}). No complete decision was available.")


LEARNING = {"extract", "operation_extract", "capability_review", "specialist_review", "tune"}


def allowance(config, purpose, retry=False):
    """Reserve completion (including reasoning) exactly once and allow for framing."""
    budget = Budget.resolve(config)
    output = budget.output
    if purpose in LEARNING:
        # A small server may evict the first messages before it reports any error.
        output = min(budget.output_limit, budget.window // 4)
    room = budget.window - output - 256
    return (room * 2 // 3 if retry else room), output


def check_request(config, messages, purpose, payload, event):
    """Bound auxiliary calls at dispatch, after choosing the provider's output field."""
    room, output = allowance(config, purpose)
    for field in ("max_tokens", "max_output_tokens", "max_completion_tokens"):
        if field in payload:
            payload[field] = min(output, payload[field])
    estimated = sum(map(cost, messages))
    if config.get("context_diagnostics") is True:
        event(
            "context",
            dict(
                purpose=purpose,
                estimated=estimated,
                available=room,
                reserved=output,
                deferred=estimated > room,
            ),
        )
    if estimated > room:
        raise CapacityError("input exceeds context window")
