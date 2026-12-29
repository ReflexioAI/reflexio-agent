from getpass import getpass

from reflexio_agent.configuration import model_server
from reflexio_agent.configuration.setup import LABELS, configure, overview


def server_setup(state):
    server = state.get("server", {})
    previous = server.get("id", "")
    if server:
        choice = (
            input(f"{server['endpoint']} · [U]se, [E]dit, [D]isconnect, [P]rivacy or [Q]uit: ")
            .strip()
            .lower()
        )
        if choice in ("u", ""):
            model_server.manage("activate", previous=previous)
            return True
        if choice == "d":
            result = model_server.manage("remove", previous=previous)
            print(result.get("warning") or "Server disconnected.")
            return False
        if choice == "p":
            restricted = input("Restrict AI requests to this server? [Y/n] ").lower() != "n"
            model_server.manage("restrict", restricted=restricted, previous=previous)
            return True
        if choice != "e":
            return False
    default = server.get("endpoint", model_server.OLLAMA)
    endpoint = input(f"OpenAI-compatible API URL [{default}] or ? for installation help: ").strip()
    if endpoint == "?":
        print("Host: {ram} GiB RAM, {free} GiB free disk.".format(**model_server.guidance()))
        print(
            "Install Ollama from https://ollama.com/download and run a local model that "
            "fits in memory. For LM Studio start its server and use http://127.0.0.1:1234/v1."
        )
        endpoint = input(f"API URL [{default}]: ").strip()
    endpoint = endpoint or default
    key = getpass("Server API key (leave blank for no authentication): ").strip()
    if server and server["authenticated"] and not key:
        raise ValueError(
            "Re-enter the server key or disconnect before setting up a server without a key."
        )
    models = model_server.discover(endpoint, key)
    if models:
        print("Available models:", ", ".join(models))
    model = input("Model ID (blank cancels): ").strip()
    if not model:
        return False
    print("This server receives messages and relevant history. It may forward requests.")
    restricted = input("Restrict AI requests to this server? [Y/n] ").lower() != "n"
    result = model_server.manage(
        "connect",
        endpoint=endpoint,
        value=key,
        model=model,
        restricted=restricted,
        previous=previous,
    )
    print(result.get("warning") or "Model server selected.")
    return True


def wizard():
    state = overview()
    providers = list(LABELS)
    for i, provider in enumerate(providers, 1):
        slot = state["selected_accounts"].get(provider, "")
        name = state["accounts"].get(provider, {}).get(slot, "System default")
        print(f"{i}. {LABELS[provider]} · {name} ({state['connections'][provider]})")
    print(
        f"{len(providers) + 1}. Local or self-hosted · "
        f"{state['connections'].get('server', 'Not set up')}"
    )
    print("Claude subscriptions work in Claude Code. In reflexio agent, Claude uses API billing.")
    while True:
        choice = input(f"Choose a connection [1–{len(providers) + 1}], or q to cancel: ").strip()
        if choice == str(len(providers) + 1):
            return server_setup(state)
        if choice.lower() == "q":
            return False
        if choice in map(str, range(1, len(providers) + 1)):
            break
    provider = providers[int(choice) - 1]
    if state.get("server", {}).get("restricted"):
        raise ValueError(model_server.RESTRICTED)
    saved = state["connections"][provider] == "Saved"
    action, value = "connect", ""
    if saved and input("Use the saved connection? [Y/n] ").strip().lower() != "n":
        action = "activate"
    elif provider != "chatgpt":
        console = {"openai": "OpenAI Platform", "anthropic": "Claude Console"}.get(
            provider, LABELS[provider]
        )
        print(f"Create a key in {console}, then paste it below. Your input is hidden.")
        value = getpass(f"Enter your {LABELS[provider]}: ")
    configure(provider, action, value, account_id=state["selected_accounts"].get(provider, ""))
    print(f"{LABELS[provider]} selected. Run reflexio-agent to chat.")
    print("To customize chat instructions, run reflexio-agent setup --instructions.")
    return True
