from importlib.resources import files

from reflexio_agent.tools.host import operating_system
from reflexio_agent.tools.reusable import PUBLIC_ENDPOINTS


def build_system_prompt(
    browser_origins,
    *,
    html_preview,
    interactive_browser=False,
    paired_chrome=False,
    host_commands=False,
):
    resources = files("reflexio_agent")
    system = resources.joinpath("context", "system.md").read_text(encoding="utf-8").strip()
    tools = resources.joinpath("tools", "contracts.md").read_text(encoding="utf-8").strip()
    contract = "host.md" if host_commands else "host-disabled.md"
    execution = resources.joinpath("tools", contract).read_text(encoding="utf-8").strip()
    if host_commands:
        execution = execution.replace("{host_os}", operating_system())
    browser = (
        "browser(op=open/inspect/click/fill/scroll,url/ref/value/pixels) returns a screenshot and "
        "page snapshot. Use refs from the latest snapshot for click/fill. Verify the outcome. "
        "Allowed browser origins: " + ", ".join(sorted(browser_origins))
        if browser_origins or interactive_browser
        else "Browsing is disabled."
    )
    if paired_chrome:
        browser = (
            "browser(op=open/inspect/click/fill/scroll,url/ref/value/pixels) controls this chat's "
            "background tab in the host's signed-in Chrome profile. Use refs from the latest "
            "page snapshot. Inspect the result before reporting success."
        )
    elif interactive_browser:
        browser += (
            " Open a URL to request host permission for a new origin. "
            "Use op=handoff when the user needs to interact privately on the agent host."
        )
    connectors = "JSON connectors allow configured HTTPS origins and public endpoints: " + (
        ", ".join(sorted(PUBLIC_ENDPOINTS))
    )
    interface = (
        resources.joinpath("context", "graphical.md").read_text(encoding="utf-8").strip()
        if html_preview
        else "Interface: text. HTML preview is unavailable."
    )
    return "\n\n".join((system, execution, tools, browser, connectors, interface))
