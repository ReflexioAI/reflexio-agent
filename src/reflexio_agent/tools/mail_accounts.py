"""Explicit local-chat grants. Each connection gets a new key, including reconnects."""

import json
from uuid import uuid4

from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.tools import calendar_api, calendar_auth, mail_api


def lock():
    return FileLock(internal(home(), "mail-accounts.lock"), timeout=60)


def path():
    return internal(home(), "mail-accounts.json")


def accounts():
    file = path()
    return json.loads(file.read_text()) if file.exists() else {}


def local(*, verify=False):
    try:
        rows = (
            calendar_api.gog("auth", "list", *(["--check"] if verify else [])).get("accounts") or []
        )
    except Exception:
        return {}
    return {
        row["email"]: bool(
            set(row.get("scopes") or [])
            & {calendar_auth.MAIL["google"]["manage"], "https://mail.google.com/"}
        )
        for row in rows
        if "gmail" in row["services"] and (not verify or row.get("valid"))
    }


def connect(args):
    provider, mode = args["provider"], args["mode"]
    if provider not in ("gog", "google", "outlook") or mode not in ("read", "manage"):
        raise ValueError
    key = uuid4().hex
    if provider == "gog":
        label = args["login"]
        can_manage = local(verify=True)[label]
        if mode == "manage" and not can_manage:
            raise ValueError("Gmail management requires gmail.modify.")
        secret = None
    else:
        result = calendar_auth.authorize(provider, mode, mail=True)
        label = mail_api.Client(provider, result["access_token"]).address()
        secret = result["refresh_token"]
    if not label or "@" not in label:
        raise ValueError("No mailbox address.")
    return dict(provider=provider, mode=mode, label=label, key=key), secret


def handle(args) -> dict:
    action = args["action"]
    warning = {}
    if action != "list":
        new, secret = connect(args) if action == "connect" else (None, None)
        with lock():
            store = accounts()
            if new:
                previous = next(
                    (
                        a
                        for a in store.values()
                        if a["label"].casefold() == new["label"].casefold()
                        and (a["provider"] == "outlook") == (new["provider"] == "outlook")
                    ),
                    None,
                )
                if "key" in args and (
                    not previous
                    or previous["key"] != args["key"]
                    or previous["provider"] != new["provider"]
                ):
                    raise ValueError("Reconnect the same mailbox from Settings.")
                store[new["key"]] = new
            elif action == "disconnect":
                previous = store[args["key"]]
            else:
                raise ValueError
            if previous:
                del store[previous["key"]]
            warning = calendar_auth.save_accounts("mail", path(), store, previous, new, secret)
    return dict(
        accounts=list(accounts().values()),
        **warning,
        local=local(),
        providers=[p for p in calendar_auth.MAIL if calendar_auth.configured(p)],
    )


def require(key, write=False):
    account = accounts().get(key)
    if not account or (write and account["mode"] != "manage"):
        raise ValueError("Check the connected mailbox and its access in Settings → Personal data.")
    return account


def client(a):
    if a["provider"] == "gog":
        return mail_api.Client("gog", a["label"])
    return mail_api.Client(a["provider"], calendar_auth.refresh(a, mail=True))
