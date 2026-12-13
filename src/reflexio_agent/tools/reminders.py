"""Optional macOS Automation permission, independent of the Tasks store."""

from reflexio_agent.tools.shell import command


def authorize():
    result = command(
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", 'Application("Reminders").lists.length'],
        timeout=30,
    )
    if result["returncode"]:
        raise ValueError("Check Apple Reminders access.")
