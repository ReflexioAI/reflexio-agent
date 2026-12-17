"""Built-in Chat Completions connections. The first model is the default."""

from typing import NamedTuple


class Provider(NamedTuple):
    label: str
    endpoint: str
    models: tuple[str, ...]
    title: str | None = None


_MINIMAX = "https://api.minimax.io/v1"
PROVIDERS = {
    "minimax": Provider(
        "MiniMax API", _MINIMAX, ("MiniMax-M3", "MiniMax-M3.1-Flash"), "MiniMax-M3"
    ),
    "minimax-plan": Provider("MiniMax Token Plan", _MINIMAX, ("MiniMax-M3",), "MiniMax-M3"),
    "glm": Provider(
        "GLM API", "https://api.z.ai/api/paas/v4", ("glm-5.3-flash", "glm-5.4"), "glm-5.3-flash"
    ),
    "deepseek": Provider(
        "DeepSeek API",
        "https://api.deepseek.com",
        ("deepseek-flash", "deepseek-v4-pro"),
        "deepseek-flash",
    ),
    "kimi": Provider("Kimi API", "https://api.moonshot.ai/v1", ("kimi-k3", "kimi-k3.1-pro")),
    "kimi-code": Provider(
        "Kimi Code", "https://api.kimi.ai/coding/v1", ("kimi-for-coding", "k3-256k", "k3")
    ),
}


def check_key(provider: str, value: str) -> None:
    # The same MiniMax endpoint accepts both forms of payment.
    if provider == "minimax-plan" and not value.startswith("sk-cp"):
        raise ValueError("Use a MiniMax Token Plan key starting with sk-cp.")
    if provider == "minimax" and value.startswith("sk-cp"):
        raise ValueError("Choose MiniMax Token Plan for this subscription key.")
