# Run and update Reflexio Agent

For installation, see the [quickstart](../README.md). Use `reflexio-agent --help`
and `reflexio-agent COMMAND --help` for current arguments.

## Choose a launch mode

| Goal | Command |
| --- | --- |
| Interactive terminal | `reflexio-agent chat` or `reflexio-agent chat --session ID` |
| One scripted request with session ID and events | `reflexio-agent ask "Summarize the plan" --json` |
| Desktop or web on this computer | `reflexio-agent service start --local-only` |
| Try local network sharing when available | `reflexio-agent service start` |
| Fail if LAN sharing is unavailable | `reflexio-agent service start --lan` |

[Pairing](chat.md#open-the-same-agent-on-a-phone-or-another-laptop) shares
chat history. Use HTTP only on a trusted network. To disable host commands
and Mac app launches, add `--no-host-commands`.

Use `--demo` for offline chat or `--session-key` to enter a temporary API key.
These options work with `chat`, `ask` and `service start`.

Run `reflexio-agent service restart` in another terminal when idle. Check the
original terminal for fresh links and codes. With a temporary key, use
`reflexio-agent service stop` and start again with `--session-key`.

## Update an installation

**Installed Mac app** · Choose **Reflexio Agent → Check for Updates**.
Choose **Download Update** and keep working. When verification finishes,
choose **Restart Now** or **Later**. Quitting normally can also install a
prepared update. If a task is running, let it finish and retry the restart.
**Settings → General → Automatic updates** controls background downloading
and verification. Turn it off to download manually. Older builds may still
offer **Update and Restart**. Local previews
offer a manual download. Updating the app leaves a separate CLI installation
unchanged.

**Source checkout** · Stop the service and [back up the profile](configuration.md#profile-storage).
From the original checkout, run

```sh
git fetch origin
git switch main
git pull --ff-only origin main
./install.sh
```

Restart the service with the same sharing options. Use the newly printed links.
