# Command-line reference

Run `reflexio-agent --help` for the command list. Add `--help` after a command to see its arguments.

| After `reflexio-agent` | What it does |
| --- | --- |
| `chat [--session ID]` | Start or resume terminal chat. Running the executable alone starts a new chat. |
| `ask MESSAGE [--session ID] [--json]` | Print one reply. Use `--json` for the session ID and events. |
| `context ID` | Inspect [context and usage receipts](context-management.md) for a local session. |
| `tool NAME [ARG ...]` | Run a [standalone executable](tools-and-memory.md#standalone-tools) in a fresh offline sandbox. |
| `setup` | Choose a subscription or API key |
| `desktop` | Open the desktop app |
| `service start [--local-only] [--port PORT] [--no-host-commands]` | Print local and private-network links plus a pairing code when sharing is available. |
| `service restart` | Restart the running local service with its existing startup options. |
| `service stop` | Stop the running local service. |
| `chatgpt login`, `chatgpt logout`, `chatgpt models` | Sign in, disconnect, or list subscription models |
| `key set`, `key status`, `key delete` | Manage the configured provider's key |
| `component export KIND NAME`, `component import FILE` | Export a bundle or import one as a candidate |
| `component apply ID`, `component undo TARGET` | Apply or undo a proposal, or undo a named memory change with `memory/NAME` |

`chat`, `ask`, and `service start` also accept `--demo` for offline use and `--session-key` to prompt for a temporary API key.

Run `reflexio-agent service restart` or `reflexio-agent service stop` in a second terminal. After a restart, the service stays in its original terminal and prints fresh connection links and pairing codes. If a chat turn is still running, retry after it finishes. For a service started with `--session-key`, use `service stop` and then `service start --session-key`. An older running service needs to be stopped manually once before using these commands.

## Update an installation

To update an existing installation, run these commands inside the checkout:

```sh
git fetch origin
git switch main
git pull --ff-only origin main
./install.sh
```

## Migrate older scripts

**Updating scripts from an earlier version.** Use the `reflexio-agent` executable. Replace `web`, `serve`, `--web`, or `--serve` with `service start`. Replace `terminal` with `chat` and move terminal options after it (for example, `chat --demo`). Drop the leading dashes from `--setup`, `--desktop`, and `--ask`. Scripts that parsed JSON from `ask` should add `--json`. Use `chatgpt login` in place of `login chatgpt`, and likewise for `logout` and `models`. Prefix `export`, `import`, `apply`, and `undo` with `component`. Use `key set` for the former bare `key` and `--help` for `commands`.

[Back to the quickstart](../README.md)
