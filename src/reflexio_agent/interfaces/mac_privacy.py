"""Read and request the macOS privacy access the host service uses.

macOS grants privacy access to the app responsible for a process. When a terminal
starts the service, the service and the commands it runs share that terminal's access.
"""

import ctypes
import errno
import json
import os
import platform
import socket
import subprocess
import time
from pathlib import Path

from reflexio_agent.tools import mac_control
from reflexio_agent.tools.shell import command

PANES = {
    "accessibility": "com.apple.preference.security?Privacy_Accessibility",
    "capture": "com.apple.preference.security?Privacy_ScreenCapture",
    "microphone": "com.apple.preference.security?Privacy_Microphone",
    "automation": "com.apple.preference.security?Privacy_Automation",
    "files": "com.apple.preference.security?Privacy_AllFiles",
    "local_network": "com.apple.settings.PrivacySecurity.extension?Privacy_LocalNetwork",
    "notifications": "com.apple.Notifications-Settings.extension?id=ai.reflexio.agent",
}


class RequestFailed(RuntimeError):
    """macOS made no decision because the request itself could not run."""


# AEDeterminePermissionToAutomateTarget results. macOS answers -600 while Reminders is closed.
AUTOMATION = {0: "granted", -1743: "denied", -1744: "not-determined"}

_AUTOMATION_STATUS = """
function run() {
  ObjC.bindFunction("AEDeterminePermissionToAutomateTarget",
    ["int", ["void *", "unsigned int", "unsigned int", "bool"]]);
  const target = $.NSAppleEventDescriptor.descriptorWithBundleIdentifier("com.apple.reminders");
  // Any event class and ID ('****'). Reading the status must never show the prompt.
  return JSON.stringify($.AEDeterminePermissionToAutomateTarget(
    target.aeDesc, 0x2a2a2a2a, 0x2a2a2a2a, false));
}
"""


def responsible_app():
    """The app macOS checks for this process's privacy access, such as a terminal."""
    try:
        lookup = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
        lookup.restype = ctypes.c_int
        lookup.argtypes = [ctypes.c_int]
        pid = lookup(os.getpid())
        path = ctypes.create_string_buffer(4096)
        if pid <= 0 or ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath(pid, path, 4096) <= 0:
            return None
    except (AttributeError, OSError):
        return None
    return app_name(os.fsdecode(path.value))


def app_name(executable):
    # System Settings lists the outermost app bundle, not a helper or interpreter inside it.
    parts = Path(executable).parts
    bundle = next((part for part in parts if part.endswith(".app")), None)
    return bundle[:-4] if bundle else Path(executable).name or None


def full_disk_access(databases=None):
    # Only Full Disk Access lets a process read the privacy databases. Recent macOS keeps
    # only the system copy, so check it first and fall back to the per-user copy.
    databases = databases or [
        Path("/Library/Application Support/com.apple.TCC/TCC.db"),
        Path.home() / "Library/Application Support/com.apple.TCC/TCC.db",
    ]
    for database in databases:
        try:
            with open(database, "rb") as file:
                file.read(1)
        except PermissionError:
            return "denied"
        except OSError:
            continue
        return "granted"
    return "unknown"


def automation():
    result = command(
        ["/usr/bin/osascript", "-l", "JavaScript", "-"], stdin=_AUTOMATION_STATUS, timeout=10
    )
    if result["returncode"]:
        return "unknown"
    try:
        return AUTOMATION.get(int(json.loads(result["output"])), "unknown")
    except (ValueError, TypeError):
        return "unknown"


def local_network_privacy():
    # macOS 15 added the Local Network permission for apps on the Mac.
    version = platform.mac_ver()[0]
    return bool(version) and int(version.split(".")[0]) >= 15


def computer_status():
    """Check Computer Use without probing Reminders or protected files."""
    return {
        **{k: "granted" if v else "denied" for k, v in mac_control.access().items()},
        "app": responsible_app(),
    }


def status(reminders=True):
    return {
        **(computer_status() if reminders else {"app": responsible_app()}),
        "automation": automation() if reminders else "unsupported",
        "files": full_disk_access(),
        "local_network": "unknown" if local_network_privacy() else "unsupported",
    }


def request(kind, reminders=True):
    """Show the macOS prompt where one exists. Returns whether System Settings opened."""
    if kind == "automation" and reminders:
        if automation() == "denied":
            open_settings(kind)
            return True
        from reflexio_agent.tools import reminders as apple_reminders

        try:
            apple_reminders.authorize()
        except ValueError:
            failed = True
        else:
            failed = False
        decision = automation()
        if decision == "denied":
            open_settings(kind)
            return True
        # A failed Apple Event without a recorded decision means no prompt was shown.
        if failed and decision != "granted":
            raise RequestFailed("Could not reach Reminders. Open Reminders, then try again.")
        return False
    if kind == "local_network" and local_network_privacy():
        # One multicast DNS packet is local network traffic, so macOS asks once for the app.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.settimeout(1)
            try:
                probe.sendto(b"\0", ("224.0.0.251", 5353))
            except OSError as exc:
                # macOS answers "no route to host" while it asks or after a denial.
                if exc.errno == errno.EHOSTUNREACH:
                    return False
                # Without any network there is nothing to ask about.
                if exc.errno in {errno.ENETDOWN, errno.ENETUNREACH}:
                    raise RequestFailed("Connect to a network, then try again.") from exc
                raise RequestFailed("Could not send the network request. Try again.") from exc
        return False
    raise ValueError("Choose a macOS permission.")


def open_settings(kind):
    if kind not in PANES:
        raise ValueError("Choose a macOS permission.")
    subprocess.run(
        ["/usr/bin/open", "x-apple.systempreferences:" + PANES[kind]], check=True, timeout=10
    )


def wait_for_access(kind, check, *, timeout=60):
    """Wait only for the OS prerequisite of an already approved operation."""
    if kind not in ("accessibility", "capture"):
        raise ValueError("Choose a Computer Use permission.")
    label = "Accessibility" if kind == "accessibility" else "Screen Recording"
    check()
    if mac_control.access().get(kind):
        return
    try:
        open_settings(kind)
    except (OSError, subprocess.SubprocessError):
        raise ValueError(
            f"Could not open {label}. Open System Settings "
            f"→ Privacy & Security → {label}, then retry."
        ) from None
    deadline = time.monotonic() + timeout
    while True:
        check()
        if mac_control.access().get(kind):
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            hint = " If already enabled, restart the service." if kind == "capture" else ""
            raise ValueError(f"macOS {label} access is still missing. Enable it and retry.{hint}")
        time.sleep(min(0.5, remaining))
