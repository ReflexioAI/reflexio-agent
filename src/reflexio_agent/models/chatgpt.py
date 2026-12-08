def payload(model, messages, effort="default"):
    turns = []
    instructions = []
    for msg in messages:
        content = msg["content"]
        if msg["role"] == "system":
            instructions.append(content)
        else:
            if isinstance(content, list):
                content = [
                    {"type": "input_text", "text": part["text"]}
                    if part["type"] == "text"
                    else {"type": "input_image", "image_url": part["image_url"]["url"]}
                    for part in content
                ]
            turns.append({"role": msg["role"], "content": content})
    body: dict = dict(
        model=model, input=turns, instructions="\n".join(instructions), stream=True, store=False
    )
    if effort != "default":
        body["reasoning"] = {"effort": effort}
    return body


def chunk(data):
    kind = data["type"]
    if kind in {"response.failed", "response.incomplete", "error"}:
        raise RuntimeError("ChatGPT response failed or was incomplete")
    if kind == "response.completed":
        return "", data["response"].get("usage", {})
    return data["delta"] if kind == "response.output_text.delta" else "", {}
