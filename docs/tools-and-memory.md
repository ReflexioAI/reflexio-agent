# Tools, skills and memory

[Host commands](#approved-commands-on-the-service-computer) · [Chrome](#browser-access) · [Memory](#learning-memories-and-skills) · [Terminal jobs](#terminal-jobs) · [Delegation](#delegating-to-specialists)

## Coding sandbox

For coding, start Docker. The first coding task downloads the sandbox image automatically. Ask the agent to write a program and run its tests. Regular shell work persists in `.internal/workspaces/<session-id>/` inside the data directory until the conversation is deleted. Copy the files you want to work on into that workspace. Each shell command runs in an unprivileged, network-disabled container with one CPU and 256 MiB of memory. The task workspace runs in bounded tmpfs. Up to 8 MiB of regular files and 512 entries are persisted after execution. Linux with Docker is the tested configuration.

## Calculations across tools

With Docker running, try “Sum the numbers in the Markdown notes directly
inside Batch. Ignore subfolders.” The agent can use the `python` tool to do the
calculation locally. The program has an empty workspace, no network, 25
seconds of execution time and up to 16 calls. It can read installed
components, list reusable tools, run standalone executables and, when Notes is connected, list and read
notes. It cannot write notes or start host commands. By default the selected model provider receives the result. A program can return
source text, so only connect data you're comfortable sharing.

A checked workflow can compare a derived result with an independent
expectation. For example, count the notes before comparing their total
with a separate record. A failed check stops the workflow. Keep intermediate
results small and free of private source data because the conversation can
retain them. Resume in the same chat after interruption. Start over if
the inputs, workflow or connected folder changed.

### Local results

In host chat, try “Hand me the matching note locally” or “Compute a
report locally from Steps.md and deliver it directly to me.” For advice
based on the data, ask the model to read and interpret the relevant notes.

| Destination | What happens |
| --- | --- |
| Ordinary read | The provider gets the requested context. |
| Notes search or read with `delivery="user"` | Matches finish the turn with a fixed confirmation. An empty search returns a count of zero. Open **Local result** on the host to see each matching note. A changed or disconnected note requires a fresh lookup. The CLI prints the path. |
| Python with `inputs.delivery="user"` | An offline program can list, search and read Notes. Delivery ends the turn with a fixed confirmation. The host shows a plain text or JSON snapshot stored with the session, even after a source edit. |
| Python with `inputs.delivery="hold"` | The provider gets a temporary ID. Pass it as `inputs.previous` to a local program in the same turn. The host rechecks the folder and note revisions. |

The provider still sees the prompt, existing context, tool choices and receipts.
The model chooses the tool. A request in plain language cannot guarantee
it will choose local delivery. Avoid including sensitive values in the prompt
or attachments. Local results are separate from the shared transcript.
They are stored unencrypted under the session’s `artifacts/` as `.local`
files. Treat reports as generated calculations and check them against sources.

## Reusable tools and connectors

A tool's public contract is its **name, inputs and expected result**. Use
`run_tool(name, inputs)` from chat and skills. Keep the same contract when
changing the implementation. The runtime determines permissions and isolation
from the actual implementation on every call.

| Name | Inputs | Execution |
| --- | --- | --- |
| `bash` | `{"script":"ls"}` | Offline conversation workspace |
| `python` | `{"code":"result = 6 * 7"}` | Offline program with restricted reads |
| `double` (example below) | `{"n":8}` | Named parameters in declaration order |
| Installed shell component | `{}` | Offline conversation workspace |
| Flat executable | `{"argv":["8"]}` | Fresh offline container |

For example, ask Reflexio to build a tool called `double`, test it with 8,
and later run it with 9. The agent supplies this definition once.

```json
{"parameters":["n"],"executable":"#!/usr/bin/env python3\nimport sys\nprint(2 * int(sys.argv[1]))"}
```

1. **Build** with `build_tool(name, definition, inputs)`. Successful definitions
   live in `sessions/<id>/tools/` across messages and restarts. Keep sample
   values and secrets out of definitions. The store saves only the definition.
2. **Run** with `run_tool(name="double", inputs={"n":9})`. A script receives
   arguments as positional strings. A JSON GET connector receives query parameters.
3. **Keep** by asking to save it in the same chat, even much later.
   `save_tool(name)` publishes it under `~/.reflexio-agent/tools/` (or
   `$REFLEXIO_HOME/tools/`) for other chats without changing the call.
4. **Remove** with `remove_tool(name, scope="session")` or delete the chat.
   To retire a saved definition or flat executable, ask the host to use
   `scope="saved"`. It returns a recovery path under `.internal/trash/tools/`.
   Move that file back to `tools/` to restore it if the name is free. Built-ins,
   installed component directories and legacy files under `~/.reflexio/tools/`
   are protected. Removal leaves earlier conversation records intact.

The names `bash` and `python` are reserved for new builds. Older calls to
`shell`, `run_code`, `use_tool` and top-level `argv` still work.

Temporary shell tools, inline subagents, and inline workflows use disposable copies of the conversation workspace. Reflexio removes those copies when the operation finishes and cleans up abandoned copies on restart. Use regular shell work for files you want to keep. If you moved the workspace root behind a symlink, move the chat workspace back to the local data directory before deleting that conversation. Reflexio learns reusable specialists automatically. See [learning and review](learning.md) for automatic replay and proposals.

JSON GET connectors check access on every invocation. They support Open-Meteo place search and weather, plus endpoints on configured HTTPS browser origins. A daily Open-Meteo response can display as a forecast card or terminal table.

See [learning and recovery](learning.md) for automatic extraction, review
and undo. Repeated operations in an isolated workspace can provide examples.
Host commands and terminal sessions are excluded. The configured provider
can receive the current operation and relevant catalog entries.

### Standalone tools

As an alternative to the named parameter example, expose `double` as a flat executable with an argument list. A private
helper can stay inside its skill. For an independent tool, put a single
executable file at `tools/<name>` in the profile. Use a lowercase name with
digits and hyphens, up to 64 characters. A name already used by a directory
for `tool.sh` needs a different name.

For example, save the following as `tools/double` and mark it executable
with `chmod +x tools/double` from the profile directory.

```python
#!/usr/bin/env python3
import sys

print(int(sys.argv[1]) * 2)
```

| Caller | Invocation |
| --- | --- |
| Terminal or another program | `reflexio-agent tool double 8` prints `16` |
| Agent or skill instructions | Ask the agent to use `run_tool(name="double", inputs={"argv":["8"]})` and check the return code. |
| Python program or saved program workflow | `result = {"value": int(call("run_tool", name="double", inputs={"argv":["8"]})["output"])}` |

Each invocation gets a fresh offline Docker container with no chat files.
Pass up to 20 strings of at most 2,000 characters each. Scripts need a
shebang and an interpreter installed in the sandbox, such as Python or Bash.
Compiled programs must run on the container's Linux architecture with its
available libraries. The file limit is 8 MiB and the execution timeout is
20 seconds. Output combines stdout and stderr. A nonzero exit stops a calling
program. The parent program's own time and response limits still apply.

The agent can test a shebang script with `build_tool` using an `executable`
definition without parameters and `inputs.argv`, then `save_tool` on request. Use
`/library` to find the file and manage it directly in the profile. The
Dashboard and component export still cover their existing formats.
`list_tools(query="double")` discovers up to 20 matching operations across
sources and identifies how to call each one. Plain `list_tools()` retains
its original list of saved JSON and temporary names.

Small catalogs show all tool and workflow names with available descriptions
and input names. Above 3,000 characters, chat selects matches using local
BM25 and Unicode search. Use list_tools with a query to retrieve other
matches. Discovery excludes implementations and pending drafts.

## Browser access

Chat and Companion can [use an open website](chat.md#use-a-website) on a Mac
through Computer Use. This uses the visible page and its current account.
Accessibility inspection excludes browser controls and embedded documents.
Window screenshots and explicit sharing include everything visible in the window.
Switching pages ends that share. A private window still requires app and website
permission for Computer Use.

For separate task tabs, the Mac app includes browser automation. On a new
source installation, run `./install.sh --browser` and restart the service
to add it. Existing installations retain their automation support.
Terminal browsing uses `browser_origins` in the profile. Include required
resource origins.

### Find files on a page

On an approved page, browser open and inspect accept an optional `media`
value of `audio`, `image`, `video`, `document` or `all`. A short `query`
ranks matching captions. The browser returns up to six candidates instead
of a screenshot. In the isolated browser a media-only open fetches markup
without loading the assets. For dynamic pages, open normally before inspecting.
A connected browser reads its current top-level document.

Use a returned reference in a standalone Markdown link such as
`[Slowed recording](media:1)`. The agent resolves it to the observed public
link before saving the reply. References expire after that turn. Discovery
does not authorize fetching a file. See [chat](chat.md) for inline playback.
When learning is enabled, explicit feedback can teach a reusable search
preference through the usual skills and undo controls. Selecting a result
alone does not indicate that the file played or that the user liked it.

### Choose a browser

In **Settings → Browser → Browser automation**, choose the engine for separate task tabs.
**Automatic** uses connected Chrome when available and isolated Chromium
otherwise. Choose an isolated engine explicitly to keep a Chrome connection
saved but inactive.

| Choice | What stays signed in |
| --- | --- |
| Isolated Chromium, Firefox or WebKit | Cookies and local storage are separate for each chat and engine. Each turn opens a fresh tab with restricted networking. |
| Connected Chrome | The host’s signed-in Chrome profile supplies a temporary task tab. |
| Personal Firefox or Personal WebKit | A dedicated browser window uses normal networking and keeps a private in-memory profile for that chat. Ask Reflexio to open the site and pause for sign-in on the host. |

Reflexio closes temporary Chrome task tabs when the turn ends, including
when you stop it. Ask to leave a page open to continue there. Entering form
data, handing control to you or keeping a voice draft also retains the tab.
If you navigate away or interact with the page, cleanup leaves it alone.
Pages opened directly in your browser through Computer Use stay open.

Personal windows use Playwright builds. They do not import the host’s Firefox
profile or attach to Safari. Closing the task tab, changing browsers, restarting
the service or evicting an inactive tab can end the sign-in. The service keeps
up to eight connected tabs. A headless host can use [phone control](chat.md#use-a-website)
for pointer interactions. Signing in privately requires a host display.

The first use may download the selected browser. For a Linux host running
from a checkout, install the desired engine and its system libraries ahead
of time, for example with `uv run --locked playwright install --with-deps firefox`.

### Connect Chrome

1. On the host, open **Settings → Browser → Browser automation** and install the linked Playwright
   extension in the signed-in profile.
2. Copy the extension’s entire `PLAYWRIGHT_MCP_EXTENSION_TOKEN=…` line.
   Paste it into Settings and choose **Connect Chrome**. The host tests the
   connection before saving the token in its credential store.
3. If the wrong profile opens, use the last folder of **Profile Path** from
   `chrome://version` under **Chrome profile**. Choose **Test connection**.
4. Keep the dedicated task tab selected and the window open during actions.
   Use **Manage connection → Disconnect Chrome** to return to isolated browsing.

In **Settings → Browser → Website permissions**, choose **Ask for approval**, **Always allow**, or **Block** for supported browser windows in Computer Use, connected Chrome and personal browser windows. Saved site rules override the default. Use **Use default** to remove an exception. When Reflexio asks on the host, allow that origin for the turn, for the conversation, or save an allow rule for future chats. Conversation approvals expire when the service restarts or the browser connection changes. An effective block takes precedence over an earlier temporary approval.

Open embedded sites directly for Reflexio to use them. A click or redirect can load another page in a connected browser before Reflexio checks whether it can inspect or interact with it. Websites and their subresources use the connected browser’s normal networking.

## Learning memories and skills

See [learning and recovery](learning.md) for feedback, review and undo.
Call a skill by typing `/skill-name` followed by your request. Use
`/skill:name` if a built-in command has the same name.

### Finding a saved capability

Describe the result you want. For example, “Which workflow can flag invoice
discrepancies?” can find an instruction workflow named `month-end-close`.
Mention a name directly to prioritize it. A chat can draw on several types
of saved information at once. A description in the prompt only means that
something is available. Check the actual result before relying on it.

For a saved workflow, start the first instruction or the first Python step
with a line like `# Description: Compare invoice totals with purchase orders`.
The first 160 characters after the prefix can appear in chat context. Keep
private data out of this line. Local keyword search also checks instruction
text or the names of expected result fields. It never runs a workflow to
discover it. Existing workflow files work without edits.

### Multilingual memory search

Keyword search includes a Unicode fallback for text such as Chinese and Japanese.
To also find memories and skills written in a different language from your question,
point `~/.reflexio-agent/config.yaml` (or `$REFLEXIO_HOME/config.yaml`) at an
OpenAI-compatible embedding endpoint serving multilingual E5 Small:

```yaml
memory_embedding_url: http://127.0.0.1:8072/v1
memory_embedding_model: local/multilingual-e5-small
```

The model name can be omitted for a Reflexio embedding worker serving E5 under that
name. For a separate local runtime, [Hugging Face Text Embeddings Inference](https://huggingface.co/docs/text-embeddings-inference/quick_tour)
can serve `intfloat/multilingual-e5-small` over `/v1/embeddings`. Set the URL and model
alias to the values exposed by your worker.
An embedding worker is a separate process from the Agent's chat service. Use plain
HTTP for loopback or HTTPS for a remote provider. The optional service environment
variable `REFLEXIO_MEMORY_EMBEDDING_KEY` supplies its API key. Configuring a remote
endpoint sends chunks of saved memories, skills, and search queries to it.
Hosted embedding requests count against the turn's model request budget.

Keyword search remains available if the endpoint is unavailable. Change
the model alias when changing weights to invalidate cached vectors.

## Exchange components

To exchange a named component, export its entry and import a bundle with the same contract, its new SHA-256 digest and optional evidence. Import stages a candidate for inspection. The user applies it. This MVP supports exchanging individual entries; copy optional skill assets separately.

```sh
reflexio-agent component export skills weekly-review > weekly-review.json
reflexio-agent component import revised-weekly-review.json
reflexio-agent component apply CANDIDATE-UUID
```

## Approved commands on the service computer

Commands run as your operating system user. Review the directory, arguments
and scripts. The provider receives output, which also appears in chat history.

| Settings → General | Behavior |
| --- | --- |
| Workspace only | Keep commands in the isolated Docker workspace. |
| Ask for approval | Inspect each host batch. Choose **Run once** or **Decline**. The first failed command stops the batch. |
| AI review for this chat or all chats | The provider reviews the request, arguments, directory and recent approvals. It can allow, block or ask. Unavailable reviews require human approval. |

On the host, open **Devices**, find the trusted passkey device and choose
**Allow terminal approvals**. This grants substantial power. Commands run
as the host user and can access that user’s files and services. The device
can approve batches it requests from then on, including through the relay.
Choose **Revoke terminal approvals** on that device to stop pending
requests and return future approvals to the host.

On the requesting device, enter `/settings terminal review` in chat to
preview the all-chats choice or `/settings terminal chat` for this chat.
Choose **Apply** to save it. Revoking and restoring terminal approvals
requires selecting AI review again.

**After this run** can also enable AI review for
this chat in this tab or for all chats in this browser. The choice takes
effect only after **Run once** succeeds in approving the displayed batch.
Each future batch gets a fresh decision. The model can make mistakes.
Return to **Settings → General → Terminal permissions** to change this choice.

Desktop and local web chat can approve requests. Legacy paired HTTPS chat
requires the remote approval key printed by the host service. Plain HTTP chat can request a
command and leave approval to the host. Restart the service with `--no-host-commands` to
disable host commands and Mac app launching for the service. Commands run with your operating system account. Review
scripts, paths and arguments before approving them.

Interactive `chat` and `ask` request approval in the terminal. Type `once` or `chat` to allow. In terminal chat, `/revoke` restores approval prompts. Piped input cannot approve host commands.

## Computer Use and websites

On a Mac, ask Reflexio to open an app by its name without the .app extension.
It looks in the system and user Applications folders, including Utilities, and
recognizes regular apps already running from elsewhere. Use a unique name.
Reflexio uses Accessibility to read controls. For a canvas, custom button
or shortcut, it can also use [visual input](chat.md#use-the-mouse-and-keyboard).
This sends a window screenshot to your model and can move the pointer,
click, double-click, drag, scroll, type text or press a key combination.
Each visual action requests another screenshot to check the result.
Use a model with image input and a window with a stable title and layout.
Voice commands can omit spaces in an app name if the match is unique.

Chat and Companion share the same Mac app permissions. The first time a
request needs access, review the proposed operation and choose one option.

- **Allow all Mac apps this session** covers later messages in this chat,
  including after you reopen it. A new chat or a branch asks separately.
- **Allow all Mac apps for all sessions** also covers other chats on this Mac,
  including future chats. It turns on the matching switch in **Settings → Computer Use**.
- **Decline** stops the request without saving access.

Both grants let Reflexio open, read, capture and control unblocked apps.
Your AI provider can receive results and screenshots. When you share a
single window, Computer Use stays within that window. Terminal commands
and paired Chrome keep their own permission checks.

In **Settings → Computer Use**, turn off **Allow all Mac apps for all sessions**
to restore prompts. When only individual sessions have access, choose
**Clear session approvals** to revoke them together. Under **Desktop apps**,
**Block** always wins. A per-app **Allow** only skips the launch prompt
and is available for apps with a predefined identity. **Reset app rules**
removes per-app exceptions, including blocks.

Choose a Computer Use scope in chat if prompted. Reflexio opens the missing
macOS pane once per turn and waits up to a minute for access. Enable access
for the app that started the service. The action can resume while its original
approval is still valid. Some versions call Accessibility **Device Control
and Data Access**. Screenshots and optional previews require Screen Recording. If macOS requires a restart, restart the service and retry.
Try “Read the open TextEdit document and tell me its title.” After you
grant access, Reflexio can edit fields without further prompts. An edited
document may still need saving.

Reflexio uses macOS accessibility controls, so it can often work while another
app is active. Some controls bring windows forward or open dialogs. Use Stop
to cancel the remaining work. Controls, window references and screenshots are
scoped to the current turn. Store reusable steps in skills using control names
and fresh observations each time.

## Terminal jobs

In local web, desktop or interactive terminal chat, try “Run my test suite in
the background and report the exit code.” Use **Ask for approval** or **Review
commands with AI** to enable host jobs. Paired devices, delegated work, and
workspace-only turns cannot operate the terminal tool. Changing the mode affects
future requests. Stop already running jobs separately.

Expand a job above the composer to see its latest output or choose **Stop
process**. For interactive programs, **Send line** submits one line with Enter.
The agent also needs permission to send a line. Avoid passwords and private
input. Programs may echo it and the provider can receive output when the agent
reads it. In the interactive CLI, use `/jobs` for status and `/stop-job ID` to
stop a job. Quit ends that client's jobs.

Jobs run for up to 15 minutes. Reloading the browser reconnects to the service.
Output stays in a bounded in-memory buffer, and recent status records stay in
the conversation folder. The agent can request a best-effort 80×24 screen view
of an interactive program. Styling and complex full-screen interactions may
differ from a native terminal. On service shutdown, managed processes are
stopped. After an unexpected disconnect, ask for the job's status. An unknown
outcome needs verification before retrying.

## Delegating to specialists

For example, ask “Split the release review between a rollback reviewer and a test
reviewer. Have a third specialist combine their findings.” Expand **Activity**
to see which assignments are waiting, running, complete, skipped or failed.
Independent assignments run in parallel. A worker can use its own copy of the
workspace and read installed resources. It cannot control the shared browser
or host. Its files disappear when it finishes. The parent gets its answer.

Give a specific correction after a delegation. In **Dashboard → Subagents**
you can review the specialist's work, edit its instructions or retire it.
Keep reusable lessons under `## Specialist memory`. A model rating alone
cannot establish that an assignment was successful.

### Assign a code change to Codex

Use the built-in workspace for a short calculation or script. For a change to
a trusted Git repository, ask in a host chat, for example “Ask Codex to fix
date parsing in /Users/me/calendar. Check with python check.py.” Include
the full path and a committed check script. You can also send the request
directly without asking the chat model to choose a tool.

```text
/code "/Users/me/calendar" check.py Fix date parsing
/code --claude "/Users/me/calendar" check.py Fix date parsing
/code --opencode --model qwen3.5:4b "/Users/me/calendar" check.py Fix date parsing
/code --role reviewer --context "calendar dates" "/Users/me/calendar" check.py Fix date parsing
/code --claude --resume "/Users/me/calendar" check.py Handle leap days too
/code "/Users/me/calendar" check.py --github me/calendar Fix date parsing
```

Choose Codex, Claude Code or OpenCode in chat. The latter two edit small,
existing text files. The host needs Docker, Git and terminal access. Codex
requires named filesystem permissions and the sandbox command. If a chosen
client is missing, Reflexio can install it in this profile with npm after
approval. Complete sign-in in the host browser when prompted. The original
assignment continues once verified. See [setup](architecture/specialist-delegation.md). The GitHub option
also needs a signed-in GitHub CLI. These are optional.

A passkey device with workspace access and terminal approvals can request
a fresh Codex patch. Open the same chat on the host to approve it. The
host must already have Codex installed and signed in. No earlier excerpts
or roles are sent. Review the patch on the host. Setup, reuse of prior
patches and publication require a host chat or interactive host terminal.
Voice, background jobs and other specialists cannot start assignments.

OpenCode uses a local Ollama model. Select it in chat or give its installed
name with `--model`. Use `--role` for a saved specialist and `--memory` for a
specific saved preference. Check **Included context** before sending. If a
match is wrong, decline and use `--fresh` to omit earlier excerpts and role
memory. Use `--resume` only to build on the most recent verified patch for
this checkout and check. The original checkout must still be at the same commit.

1. Check the assignment, repository and test before **Allow once**.
   **Details** shows the commit and executable. Codex can read all files in
   the committed copy, including any committed secrets. Leave private data
   and unrelated context out. Pending edits and untracked files stay behind.
2. Watch progress or use **Stop**. The same checked-in Python or Bash script
   runs before and after in fresh offline Python 3.12 containers. Choose a
   self-contained check. The workspace limits apply to the whole tree
   (512 entries, 8 MiB). Links, submodules and project agent configuration
   are unsupported. Split large changes into smaller text patches.
3. Open **Review patch** on the host and download the patch. Inspect it and
   run the project's own checks in a clean checkout. A single passing script
   cannot establish correctness. The source checkout and installed app stay
   unchanged. To apply a reviewed patch, run `git am /path/to/reflexio.patch`
   in a separate branch at the original commit. Use `git am --abort` to
   abandon an interrupted application.
4. Only if you requested GitHub publication, check the diff and destination
   before **Publish draft**. The checkout must match the GitHub origin and
   its current `main`. This creates a branch and draft pull request. Follow
   the review and checks links in chat. Merge and release remain separate.
   If interrupted after publishing starts, inspect GitHub before retrying.
   Declining publication keeps the patch on the host.

A recurring problem can be a personal preference, a local skill issue or a
product defect. With subagent learning enabled, repeated failures and your
feedback can prompt a suggestion to reproduce a bug. Learning cannot submit
code or start a Codex job. Only include a minimal reproduction in a shared
change.
