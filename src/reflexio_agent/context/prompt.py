from importlib.resources import files


def build_system_prompt(browser_origins, *, html_preview):
    resources = files(__package__)
    system = resources.joinpath("system.md").read_text(encoding="utf-8").rstrip("\n")
    browser_tools = (
        "browser(op=open/inspect/click/fill/scroll,url/selector/value/pixels) can access "
        + ", ".join(sorted(browser_origins))
        + " and returns a screenshot."
        if browser_origins
        else "Browsing is disabled. JSON connectors to supported public endpoints remain available."
    )
    reply_guidance = (
        resources.joinpath("graphical.md").read_text(encoding="utf-8").rstrip("\n")
        if html_preview
        else "Interface: text. HTML preview is unavailable."
    )
    return system.replace("{reply_guidance}", reply_guidance).replace(
        "{browser_tools}", browser_tools
    )
