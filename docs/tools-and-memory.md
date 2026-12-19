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
notes. It cannot write notes or start host commands. As with direct tools,
the selected model provider receives the result. A program can return
source text, so only connect data you're comfortable sharing.

For repeatable checks, ask the agent to propose a **saved program workflow**.
Review its code and expected fields before applying it. For example, this
workflow checks that a folder contains exactly three direct Markdown notes
and that their sum matches the value in a separate note.

```json
[
  {
    "code": "page = call('vault', op='list', path='Batch')\nassert page['next_offset'] is None, 'Folder requires pagination'\nentries = page['entries']\nvalues = [int(call('vault', op='read', path='Batch/'+e['name'])['content']) for e in entries if e['type']=='note']\nresult = dict(count=len(values), total=sum(values))",
    "expect": {"count": 3}
  },
  {
    "code": "expected = int(call('vault', op='read', path='Expected.md')['content'])\nresult = dict(matches=previous['total']==expected, total=previous['total'])",
    "expect": {"matches": true}
  }
]
```

Each step assigns a JSON object to `result` (16 KiB limit including framing).
The next step receives it as `previous`. A failed check stops the workflow.
Verified results are saved locally with your conversation, so keep them
small and avoid including private source data. Ask to resume in the same
chat after an interruption. If you changed earlier inputs, ask to start
over. Changing the workflow or switching notes folders requires a fresh
start. Ordinary workflows made of text instructions continue to work
as before and do not use automatic checkpoints.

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

### Learning from operations

After a reply, a background job looks for reusable work. The one-shot CLI
waits for the same job. There is no periodic scan of unrelated chats.

| Kind | Evidence to consider | Result |
| --- | --- | --- |
| Tool | A successful Bash or Python operation repeats in a later turn of this chat | Reviewable Bash tool for the isolated workspace |
| Tested chat tool or connector | The same definition succeeds again | One suggestion to save it by name |
| Workflow | Two or more distinct operations repeat in order | Reviewable Python steps with checks and state passed via `previous` |
| Specialist | A useful assignment, feedback on an existing role or a named request | Reviewed role change with undo |

For example, count the CSV files in the workspace on two different days.
The first run alone cannot generate a tool proposal. A later successful run
can trigger one. A match is a reason to investigate, never proof of usefulness.

On the host, restricted new operations can install after [isolated replay](learning.md#when-code-becomes-available).
Other drafts stay inactive. Use `/candidates` and `/show ID` to inspect them.
`/apply ID` installs a reviewed change. `/undo ID` checks the revision before
restoring the prior content. Extraction compares entries of the same kind.

The journal adds a fingerprint of the operation shape. It does not add a
copy of the script or input values. User messages and existing tool results
retain their usual history. With a match, the configured model can see the
current command, evidence and related catalog entries during extraction.
Earlier command source is unnecessary. Only successful top-level operations
are eligible. Host commands and terminal sessions are excluded.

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

Chat can request [isolated browser access](chat.md#use-a-website) per site.
Terminal browsing uses `browser_origins` in the profile. Include required
resource origins.

### Connect Chrome

1. On the host, open **Settings → Browser** and install the linked Playwright
   extension in the signed-in profile.
2. Copy the extension’s entire `PLAYWRIGHT_MCP_EXTENSION_TOKEN=…` line.
   Paste it into Settings and choose **Connect Chrome**. The host tests the
   connection before saving the token in its credential store.
3. If the wrong profile opens, use the last folder of **Profile Path** from
   `chrome://version` under **Chrome profile**. Choose **Test connection**.
4. Keep the dedicated task tab selected and the window open during actions.
   Use **Manage connection → Disconnect Chrome** to return to isolated browsing.

In **Settings → Browser → Website permissions**, choose **Ask for approval**, **Always allow**, or **Block** as the default for paired Chrome. Saved site rules override the default. Use **Use default** to remove an exception. When Reflexio asks on the host, allow that origin for the turn, for the conversation, or save an allow rule for future chats. Conversation approvals expire when the service restarts or the Chrome pairing changes. An effective block takes precedence over an earlier temporary approval.

Open embedded sites directly for Reflexio to use them. A click or redirect can load another page in Chrome before Reflexio checks whether it can inspect or interact with it. Websites and their subresources use Chrome's normal networking.

## Chat commands

Both interfaces accept the following commands:

| Command | Purpose |
| --- | --- |
| `/show memory/NAME`, `/undo memory/NAME` | Read the active note or reverse its latest recorded change |
| `/library` | List installed personal components |
| `/candidates`, `/show ID` | Inspect proposed changes and their evidence |
| `/apply ID`, `/undo ID` | Install a change or restore the preceding content |
| `/extract` | Look for durable facts, behavior rules, and reusable procedures in the current conversation on demand |
| `/tune` | Review existing revisions of all five learned kinds using feedback in this chat |

Type `/` in desktop or web chat to browse commands and installed skills. Hover over a row or move through the menu with the arrow keys to see its description. Invoke an installed skill with `/skill-name` followed by an optional request. If its name matches a built-in command, the menu offers `/skill:name`. Type more to filter, then use the arrow keys and Enter to select.

## Learning memories and skills

| What to keep | Example | Where to review it |
| --- | --- | --- |
| Memory | “I prefer vegetarian meals.” | `memory/<name>.md` |
| Skill or standing rule | “Always give the answer before the explanation.” | `skills/<name>/SKILL.md` |

After a successful reply, remaining model budget can fund automatic
extraction. Interactive clients queue it in the background. One-shot `ask`
waits for it. Kimi Code skips automatic learning. Use `/extract` to request
a pass explicitly. An abrupt shutdown can interrupt queued work.

Learned changes take effect on subsequent runs. Use `/show ID` to inspect
a change and `/undo ID` to reverse it. For example, `/undo memory/food-preferences`
checks for newer edits before restoring the previous version. Older Markdown
lives in `.internal/history/memory/<name>/`. Removing a memory leaves the
[original conversation](chat.md#search) intact.

Give feedback after using a skill, then run `/tune` to revise it. Concurrent
edits invalidate stale proposals. Keep sensitive inputs out of reusable content.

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

The Agent embeds the original text, caches vectors in `.internal/indexes/memory-search.sqlite3` under
the data directory, and updates the cache incrementally as you search. Keyword
results remain available while the cache fills or the service is unavailable. Use
a new model alias if the endpoint changes its E5 weights so the Agent rebuilds
vectors for that model.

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
| Review commands with AI | The provider reviews the request, arguments, directory and recent approvals. It can allow, block or ask. Unavailable reviews require human approval. |

Desktop and local web chat can approve requests. On a phone use the paired
HTTPS address described in the connection guide and enter the remote approval key printed by the host service. Plain HTTP chat can request a
command and leave approval to the host. Restart the service with `--no-host-commands` to
disable host commands and Mac app launching for the service. Commands run with your operating system account. Review
scripts, paths and arguments before approving them.

Interactive `chat` and `ask` request approval in the terminal. Type `once` or `chat` to allow. In terminal chat, `/revoke` restores approval prompts. Piped input cannot approve host commands.

## Computer Use and websites

On a Mac, ask Reflexio to open an app by its name without the .app extension.
It looks in the system and user Applications folders, including Utilities, and
recognizes regular apps already running from elsewhere. Use a unique name.
Reflexio uses Accessibility to read controls. For a canvas, custom button
or shortcut, it can also use [visual input](companion.md#use-the-mouse-and-keyboard).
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

When a local Mac action needs Accessibility, Reflexio opens that pane in
System Settings once per turn. Some macOS versions call the pane **Device
Control and Data Access**. Enable access for the app that started the
service, then return to chat and choose a scope if prompted. The macOS
grant is separate. Screenshots and optional window previews require Screen
Recording. If macOS requires a restart, restart the service and retry.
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

When capacity remains after a reply, Reflexio can turn useful recurring assignments
into saved specialists. The learning pass shares a model request with memory and
skills. It can also update or remove an existing specialist based on your feedback.
You can give an ordinary correction like “You missed the intended outcome.
Check it on every agenda.” The next chat can use the updated role by name.

Choose **Undo** on the change notice to reverse an automatic change. In the CLI,
use `/show ID` to inspect it or `/undo ID` to reverse it. A later edit takes
precedence. Run `/tune` to revisit feedback on the specific revisions used in
completed turns. A poor rating alone cannot remove a specialist.

Open **Dashboard → Subagents** on the host to edit a role, inspect its last
50 recorded results, retire it from future delegation, restore it or delete it.
Ratings reflect the model's assessment. They are not independent verification.
Keep reusable lessons under `## Specialist memory` in the instructions.
A saved specialist starts
each assignment with its instructions and the supplied context. Its history
contains timestamps, ratings and instruction revisions, without transcripts.
