from getpass import getpass

from reflexio_agent.configuration.setup import LABELS, configure, overview


def wizard():
    state = overview()
    providers = list(LABELS)
    for i, provider in enumerate(providers, 1):
        slot = state["selected_accounts"].get(provider, "")
        name = state["accounts"].get(provider, {}).get(slot, "System default")
        print(f"{i}. {LABELS[provider]} · {name} ({state['connections'][provider]})")
    print("Claude subscriptions work in Claude Code. In reflexio agent, Claude uses API billing.")
    while True:
        choice = input("Choose a connection [1–3], or q to cancel: ").strip()
        if choice.lower() == "q":
            return False
        if choice in {"1", "2", "3"}:
            break
    provider = providers[int(choice) - 1]
    saved = state["connections"][provider] == "Saved"
    action, value = "connect", ""
    if saved and input("Use the saved connection? [Y/n] ").strip().lower() != "n":
        action = "activate"
    elif provider != "chatgpt":
        console = "OpenAI Platform" if provider == "openai" else "Claude Console"
        print(f"Create a key in {console}, then paste it below. Your input is hidden.")
        value = getpass(f"Enter your {LABELS[provider]}: ")
    configure(provider, action, value, account_id=state["selected_accounts"].get(provider, ""))
    print(f"{LABELS[provider]} selected. Run reflexio-agent to chat.")
    print("To customize chat instructions, run reflexio-agent setup --instructions.")
    return True
