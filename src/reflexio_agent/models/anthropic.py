"""Translate the agent's chat and screenshot inputs to Anthropic Messages."""


def payload(model, messages, effort="default"):
    turns = []
    instructions = []
    for message in messages:
        content = message["content"]
        if message["role"] == "system":
            instructions.append(content)
            continue
        if isinstance(content, list):
            blocks = []
            for part in content:
                if part["type"] == "text":
                    blocks.append(part)
                else:
                    url = part["image_url"]["url"]
                    prefix = "data:image/png;base64,"
                    if not url.startswith(prefix):
                        raise ValueError("Expected inline PNG")
                    source = {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": url[len(prefix) :],
                    }
                    blocks.append({"type": "image", "source": source})
            content = blocks
        turns.append({"role": message["role"], "content": content})
    body: dict = dict(
        model=model, system="\n".join(instructions), messages=turns, max_tokens=2500, stream=True
    )
    if effort != "default":
        body.update(thinking={"type": "adaptive"}, output_config={"effort": effort})
    return body


def chunk(data):
    kind = data["type"]
    if kind == "error":
        raise RuntimeError("Claude API returned a stream error")
    if kind == "message_start":
        return "", data["message"].get("usage", {})
    if kind == "message_delta":
        if data["delta"].get("stop_reason") == "max_tokens":
            raise ValueError("Claude response exceeded output limit")
        return "", data.get("usage", {})
    if kind == "content_block_delta" and data["delta"]["type"] == "text_delta":
        return data["delta"]["text"], {}
    return "", {}
