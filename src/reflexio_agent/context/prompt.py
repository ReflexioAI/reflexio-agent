from importlib.resources import files

from reflexio_agent.tools.reusable import PUBLIC_ENDPOINTS


def build_system_prompt(browser_origins, *, html_preview):
    resources = files("reflexio_agent")
    system = resources.joinpath("context", "system.md").read_text(encoding="utf-8").strip()
    tools = resources.joinpath("tools", "contracts.md").read_text(encoding="utf-8").strip()
    browser = (
        "browser(op=open/inspect/click/fill/scroll,url/selector/value/pixels) returns screenshots. "
        "Allowed browser origins: " + ", ".join(sorted(browser_origins))
        if browser_origins
        else "Browsing is disabled."
    )
    connectors = "JSON connectors allow configured HTTPS origins and public endpoints: " + (
        ", ".join(sorted(PUBLIC_ENDPOINTS))
    )
    interface = (
        resources.joinpath("context", "graphical.md").read_text(encoding="utf-8").strip()
        if html_preview
        else "Interface: text. HTML preview is unavailable."
    )
    return "\n\n".join((system, tools, browser, connectors, interface))
