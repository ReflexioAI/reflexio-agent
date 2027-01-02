"""Resolve Google's optional CLI without adding a writable folder to the host PATH."""

import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

from . import home, host_search_path
from .runtime_download import download
from .storage import internal

VERSION = "0.52.0"
# Compressed bytes and SHA-256 from the upstream gogcli release.
ASSETS = {
    ("Darwin", "arm64"): (
        "darwin_arm64",
        14009327,
        "ec8ab05d7ff2bb60143c5fd7f451d59a243970d39ccb9bbece64b2c4aeb7c8d3",
    ),
    ("Darwin", "x86_64"): (
        "darwin_amd64",
        15764356,
        "18ebcd5e78c206c24374d91f88494a1cabb95bba1ac78ba7ecf6503492704b92",
    ),
    ("Linux", "aarch64"): (
        "linux_arm64",
        13851043,
        "cfea91532d65990c0d41cf5f89dce197210e5a230dc4f2cbce04a2fba2679b37",
    ),
    ("Linux", "x86_64"): (
        "linux_amd64",
        15347494,
        "17d143efb77a1ef582e71b67b41f1cca815660380f0d3ea8892175654b12c50d",
    ),
}


NETWORK = "Connection interrupted. Check the host network."


def read_hint(exc):
    """Provider errors can include private URLs and identifiers."""
    detail = str(getattr(exc, "stderr", "")).casefold()
    if isinstance(exc, FileNotFoundError):
        return "Set up the Google CLI on the host."
    if any(
        word in detail
        for word in ("invalid_grant", "expired or revoked", "reauth", "unauthorized_client")
    ):
        return "Sign in to Google again on the host."
    if any(
        word in detail
        for word in (
            "insufficientpermissions",
            "insufficient authentication scopes",
            "access_denied",
            "accessnotconfigured",
        )
    ):
        return "Check Google permissions on the host."
    if "keychain" in detail or "keyring" in detail:
        return "Unlock the host credential store."
    if "ratelimit" in detail or "quota" in detail or "429" in detail:
        return "Google request limit reached. Try later."
    if isinstance(exc, subprocess.TimeoutExpired) or any(
        word in detail
        for word in (
            "timeout",
            "timed out",
            "deadline exceeded",
            "dial tcp",
            "connection reset",
            "tls handshake",
            "network is unreachable",
        )
    ):
        return NETWORK
    return "Check the connected account on the host."


def target():
    return internal(home(), "runtimes") / "gogcli" / VERSION / "gog"


def command():
    path = target()
    return str(path) if path.is_file() and path.resolve() == path else "gog"


def installed():
    return shutil.which(command(), path=host_search_path())


def asset():
    result = ASSETS.get((platform.system(), platform.machine()))
    if not result:
        raise ValueError("Install gog on this host and check again.")
    return result


def install(progress):
    suffix, size, digest = asset()
    path = target()
    if path.resolve() != path:
        raise ValueError("Check the Google CLI folder. Links are not supported.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = f"gogcli_{VERSION}_{suffix}.tar.gz"
    url = f"https://github.com/openclaw/gogcli/releases/download/v{VERSION}/{name}"
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        archive = Path(directory) / name
        download(archive, url, size, digest, "Google CLI", progress)
        binary = archive.with_name("gog")
        with tarfile.open(archive, "r:gz") as bundle:
            member = next(m for m in bundle if m.name in ("gog", "./gog") and m.isfile())
            source = bundle.extractfile(member)
            assert source
            with binary.open("xb") as dest:
                shutil.copyfileobj(source, dest)
        binary.chmod(0o700)
        progress("Checking Google CLI")
        if VERSION not in run(str(binary), ["--version"], progress):
            raise ValueError("Unexpected Google CLI version.")
        progress("Saving Google CLI")
        os.link(binary, path)


def run(executable, args, progress, data=None, timeout=30):
    """No shell, no output or account credentials in the session or exceptions."""
    with subprocess.Popen(
        [executable, "--json", "--no-input", *args],
        cwd="/",
        env={**os.environ, "PATH": host_search_path()},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as process:
        end = time.monotonic() + timeout
        try:
            while True:
                try:
                    stdout, _ = process.communicate(data, timeout=0.4)
                    break
                except subprocess.TimeoutExpired:
                    data = None
                    progress()
                    if time.monotonic() >= end:
                        raise ValueError("Google timed out. Check sign-in and retry.") from None
        finally:
            if process.poll() is None:
                process.kill()
        if process.returncode:
            raise ValueError(
                "Google did not confirm access. Check your account and Keychain, then retry."
            )
        return stdout


def clients(executable, check=lambda: None):
    raw = run(executable, ["auth", "credentials", "list"], check)
    return any(c.get("client") == "default" for c in json.loads(raw).get("clients") or [])


def inventory(executable, check=lambda: None):
    rows = json.loads(run(executable, ["auth", "list"], check)).get("accounts") or []
    return {
        row["email"].lower(): (sorted(row["services"]), sorted(row.get("scopes") or []))
        for row in rows
    }


def google_plan(feature, choice, check=lambda: None):
    exe = installed()
    if not exe:
        return {"download": asset()[1], "version": VERSION}
    accounts = inventory(exe, check)
    gmail = [email for email, (services, _) in accounts.items() if "gmail" in services]
    need_mail = feature != "google-calendar"
    if need_mail and len(gmail) > 1:
        raise ValueError(
            "Multiple Gmail accounts found. Keep one Gmail login in gog before connecting."
        )
    email = choice.strip().lower() or (gmail[0] if gmail and need_mail else "")
    if email and (
        not re.fullmatch(r"[a-z0-9][a-z0-9.+_%-]*@[a-z0-9.-]+[.][a-z]{2,}", email)
        or len(email) > 254
    ):
        raise ValueError("Enter the email address of your Google account.")
    if need_mail and gmail and email != gmail[0]:
        raise ValueError("Use the existing Gmail login.")
    previous, scopes = accounts.get(email, ([], []))
    requested = (
        {"gmail"}
        if feature == "gmail"
        else {"calendar"}
        if not need_mail
        else {"gmail", "calendar"}
    )
    missing = requested.difference(previous)
    # Never silently replace unrelated services or a token of unknown scope.
    if missing and previous and (not scopes or set(previous) - {"gmail", "calendar"}):
        raise ValueError(
            "This login has other or unknown permissions. Reconnect in gog to preserve them."
        )
    if missing and any(
        not re.fullmatch(
            r"(?:https://www.googleapis.com/auth/(?:gmail[.]|calendar|userinfo[.])[A-Za-z.]*|openid|email|profile)",
            s,
        )
        for s in scopes
    ):
        raise ValueError("Reconnect in gog to preserve this account’s existing access.")
    missing_client = bool(missing) and not clients(exe, check)
    configured = missing_client and bool(
        os.getenv("REFLEXIO_GOOGLE_CLIENT_ID") and os.getenv("REFLEXIO_GOOGLE_CLIENT_SECRET")
    )
    return dict(
        executable=exe,
        account=email,
        emails=sorted(accounts),
        services=sorted(requested),
        previous=previous,
        scopes=scopes,
        authorize=bool(missing),
        client=missing_client and not configured,
        publisher=configured,
    )


def connect(info, value, progress):
    if "download" in info:
        install(progress)
        return
    email = info["account"]
    if not email:
        raise ValueError("Enter your Google account before connecting.")
    exe = info["executable"]
    if info["publisher"]:
        value = json.dumps(
            {
                "installed": {
                    "client_id": os.environ["REFLEXIO_GOOGLE_CLIENT_ID"],
                    "client_secret": os.environ["REFLEXIO_GOOGLE_CLIENT_SECRET"],
                }
            }
        )
    if info["client"] or info["publisher"]:
        try:
            client = json.loads(value)["installed"]
            fields = {key: client[key] for key in ("client_id", "client_secret")}
            if not all(
                isinstance(v, str) and 0 < len(v) < 1024 for v in fields.values()
            ) or not fields["client_id"].endswith(".apps.googleusercontent.com"):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise ValueError("Choose the Google desktop client JSON file.") from None
        progress("Saving the Google desktop client")
        run(exe, ["auth", "credentials", "set", "-"], progress, json.dumps({"installed": fields}))
    if info["authorize"]:
        progress("Complete Google sign-in in your browser")
        services = sorted(set(info["services"] + info["previous"]))
        args = [
            "auth",
            "add",
            email,
            "--services",
            ",".join(services),
            "--readonly",
            "--gmail-scope",
            "readonly",
            "--timeout=4m",
        ]
        if info["scopes"]:
            args.append("--extra-scopes=" + ",".join(info["scopes"]))
        run(exe, args, progress, timeout=250)
    progress("Checking Google access")
    logins = inventory(exe, progress)
    if not set(info["services"] + info["previous"]) <= set(logins.get(email, ([], []))[0]):
        raise ValueError("Google did not confirm the requested services. Check your account.")
    for service in info["services"]:
        args = ["gmail", "labels", "list"] if service == "gmail" else ["calendar", "calendars"]
        progress("Checking Google access")
        run(exe, ["--account=" + email, *args], progress)
