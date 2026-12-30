import sys
import time
from pathlib import Path

from reflexio_agent.configuration.permissions import (
    OPTIONAL_APPS,
    SUPPORTED_APPS,
    app_path,
    bundle_id,
    discover_apps,
    resolve_app,
    website_origin,
)
from reflexio_agent.core.capabilities import ActionDenied, ActionRedirected
from reflexio_agent.tools.shell import command


def resolve_target(name: str) -> tuple[str, Path, str | None]:
    if sys.platform != "darwin" or not isinstance(name, str):
        raise ValueError("Choose a supported Mac app.")
    installed = {} if name in SUPPORTED_APPS else discover_apps()
    name = resolve_app(name, installed)
    extra = name not in SUPPORTED_APPS
    target = installed.get(name) if extra else app_path(name)
    if not target or (name in OPTIONAL_APPS and not target.is_dir()):
        raise ValueError("Choose a supported Mac app.")
    identity = bundle_id(target) if extra else None
    if extra and not identity:
        raise ValueError("Check the installed app and try again.")
    return name, target, identity


def verify_target(name, target, identity):
    if identity and (discover_apps().get(name) != target or bundle_id(target) != identity):
        raise ValueError("The installed app changed. Try again.")
    if name in OPTIONAL_APPS:
        from reflexio_agent.tools.mac_control import validate_bundle

        validate_bundle(name)


def _launch(name, target, identity, check, url=None):
    verify_target(name, target, identity)
    check()
    args = ["/usr/bin/open", "-a", str(target)]
    if url:
        args.append(url)
    # The polling callback runs after Popen. By then Launch Services may
    # already have handed the address to the browser, even if open is killed.
    try:
        result = command(args, timeout=10, check=check)
    except ActionDenied:
        raise
    except (ActionRedirected, ValueError) as exc:
        if not url:
            raise
        return str(exc) or "Launch interrupted."
    if url and result.get("exception_info"):
        return result["exception_info"]
    if result["returncode"]:
        raise ValueError(f"Could not open {name} on the Mac.")
    return None


def open_app(name, approve, check, *, review=None):
    name, target, identity = resolve_target(name)
    guard = approve("app", name, None)
    if review:
        review("open_app", {"name": name}, {"app": name, "path": str(target)})

    def verify():
        check()
        if guard:
            guard()

    _launch(name, target, identity, verify)
    return {"opened": name}


def open_website(args, approve, check, review):
    """Launch a requested web address without taking control of an unrelated tab."""
    from reflexio_agent.tools import mac_control

    url = args["url"]
    site = website_origin(url)
    if set(args) - {"name", "url"} or any(c.isspace() for c in url):
        raise ValueError("Use only a browser name and an encoded HTTP or HTTPS URL.")
    requested = args.get("name")
    if requested is None:
        requested = mac_control.default_browser()
    name, target, identity = resolve_target(requested)
    if name not in mac_control.BROWSERS:
        raise ValueError("Choose a supported web browser.")
    details = {"operation": "open_url", "app": name, "site": site}
    review("open_app", args, details)
    app_check = approve("computer", details, None)
    site_check = approve("website", site, None)
    if not app_check or not site_check:
        raise ValueError("Browser and website access are required.")

    def guard():
        check()
        app_check()
        site_check()

    if interrupted := _launch(name, target, identity, guard, url):
        return {
            "browser": name,
            "verification": "unverified",
            "next": f"Navigation may have been sent. Do not open it again. {interrupted}",
        }
    # Launch Services acceptance alone does not establish navigation. Never
    # expose the previous page, a different profile or an unexpected redirect.
    result = {"opened": name, "verification": "unverified"}
    deadline = time.monotonic() + 5
    mac = mac_control.Mac()
    try:
        while time.monotonic() < deadline:
            guard()
            try:
                visible = mac.shows_url(name, url)
            except InterruptedError:
                raise
            except (ValueError, OSError):
                # A starting browser may miss an Accessibility request.
                visible = False
            if visible:
                guard()
                return {**result, "verification": "verified"}
            time.sleep(0.15)
    except ActionDenied:
        raise
    except (ActionRedirected, ValueError) as exc:
        return {**result, "next": f"Navigation sent. Do not open it again. {exc}"}
    return {**result, "next": "Navigation sent. Do not open it again. Report uncertainty."}
