# Tools, skills and memory

## Coding sandbox

For coding, start Docker. The first coding task downloads the sandbox image automatically. Ask the agent to write a program and run its tests. Regular shell work persists in `.internal/workspaces/<session-id>/` inside the data directory until the conversation is deleted. Copy the files you want to work on into that workspace. Each shell command runs in an unprivileged, network-disabled container with one CPU and 256 MiB of memory. The task workspace runs in bounded tmpfs. Up to 8 MiB of regular files and 512 entries are persisted after execution. Linux with Docker is the tested configuration.

## Calculations across tools

With Docker running, try “Sum the numbers in the Markdown notes directly
inside Batch. Ignore subfolders.” The agent can use `run_code` to do the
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

During chat the agent can build and use a temporary shell tool or read-only JSON API connector. If you want it for future conversations, ask the agent to save it in that turn. Saved definitions are stored under `~/.reflexio-agent/tools/` or `$REFLEXIO_HOME/tools/` when configured, and appear in `/library`. Existing tools under `~/.reflexio/tools/` remain accessible with the default data directory. Input values are supplied per call.

Temporary shell tools, inline subagents, and inline workflows use disposable copies of the conversation workspace. Reflexio removes those copies when the operation finishes and cleans up abandoned copies on restart. Use regular shell work for files you want to keep. If you moved the workspace root behind a symlink, move the chat workspace back to the local data directory before deleting that conversation. Reflexio learns reusable specialists automatically. Workflows use the component proposal flow.

JSON GET connectors check access on every invocation. They support Open-Meteo place search and weather, plus endpoints on configured HTTPS browser origins. A daily Open-Meteo response can display as a forecast card or terminal table.

### Standalone tools

Give an operation a name when it needs to work independently. A private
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
| Agent or skill instructions | Ask the agent to use `run_tool(name="double", argv=["8"])` and check the return code. |
| Python program or saved program workflow | `result = {"value": int(call("run_tool", name="double", argv=["8"])["output"])}` |

Each invocation gets a fresh offline Docker container with no chat files.
Pass up to 20 strings of at most 2,000 characters each. Scripts need a
shebang and an interpreter installed in the sandbox, such as Python or Bash.
Compiled programs must run on the container's Linux architecture with its
available libraries. The file limit is 8 MiB and the execution timeout is
20 seconds. Output combines stdout and stderr. A nonzero exit stops a calling
program. The parent program's own time and response limits still apply.

The agent can test a shebang script with `build_tool` using an `executable`
definition and `argv`, then `save_tool` on request in that turn. Use
`/library` to find the file and manage it directly in the profile. The
Dashboard and component export still cover their existing formats.
`list_tools(query="double")` discovers up to 20 matching operations across
sources and identifies how to call each one. Plain `list_tools()` retains
its original list of saved JSON and temporary names.

## Browser access

Desktop and web chat can request browser access to a site during a turn. The terminal uses the HTTP(S) origins in configuration. Include any required resource origins there. The browser returns an accessibility snapshot and screenshot after each action. [Browser access and sign-in](chat.md#use-a-website)

## Chat commands

Both interfaces accept the following commands:

| Command | Purpose |
| --- | --- |
| `/show memory/NAME`, `/undo memory/NAME` | Read the active note or reverse its latest recorded change |
| `/library` | List installed personal components |
| `/candidates`, `/show ID` | Inspect proposed changes and their evidence |
| `/apply ID`, `/undo ID` | Install a change or restore the preceding content |
| `/extract` | Look for durable facts, behavior rules, and reusable procedures in the current conversation on demand |
| `/tune` | Refine existing memories, skills and specialists using feedback in this chat |

Type `/` in desktop or web chat to browse commands and installed skills. Hover over a row or move through the menu with the arrow keys to see its description. Invoke an installed skill with `/skill-name` followed by an optional request. If its name matches a built-in command, the menu offers `/skill:name`. Type more to filter, then use the arrow keys and Enter to select.

## Learning memories and skills

Reflexio can remember durable facts you share in a follow-up. For example, when you provide a home address in response to a weather question, it can save the city or postal code for future weather chats.

Memory and skills have separate jobs. Memory records what is true about you and your world, such as your home city, your work or your food preferences. Skills record what the agent should do: procedures you teach and behavior rules from your corrections or lasting instructions, such as “always give me the answer before the explanation”. A learning is saved in one place, never both.

Desktop, web and interactive terminal chat queue automatic extraction after a successful reply when request budget remains. You can send another message while the worker processes the previous turn. Jobs run in order within each process and drain on graceful shutdown. An abrupt process exit can interrupt pending work. Use `/extract` to process the conversation explicitly. One-shot `ask` waits for extraction before exiting. Automatic extraction failures are recorded in the session journal and service log. It saves extracted memories directly to `~/.reflexio-agent/memory/<name>.md`. Before replacing or removing a note, extraction keeps its previous Markdown in `.internal/history/memory/<name>/`. To restore a version, copy it back to the note. For example, `/show memory/food-preferences` displays the active Markdown and `/undo memory/food-preferences` reverses the last recorded write, including creation or deletion. Undo checks for later edits. Search ranks names and full bodies of memory notes and skills using SQLite FTS5 and BM25. Extracted skills are installed directly under `skills/<name>/SKILL.md`. Skills can link to local text resources. User edits, installs and rollbacks are visible to subsequent runs. Sessions record the versions of active entries. Avoid storing sensitive task inputs in notes. The local journal and screenshot files contain private task data.

Teach a repeatable procedure, or tell the agent how it should behave from now on, to create a skill. Every model call, including delegated steps, receives your standing rules, so a rule such as “answer first” applies without you invoking it. Tell the agent to change or stop following a rule to replace or remove it.
Learned skills install immediately, like memories. The chat shows each saved or
removed skill with its change ID; use `/show ID` to read the change and
`/undo ID` to restore the previous version. Invoke an installed skill and give
feedback in a later message, then run `/tune` to revise it from that feedback.
A change is skipped if the skill was edited while the agent was learning.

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

[Back to the quickstart](../README.md)

## Approved commands on the service computer

Start the service with `reflexio-agent service start`. In chat, open **Agent details** (the computer icon) to verify the host OS and whether host commands are enabled. Open chat
and ask “Is Docker ready on this computer?” Review the host, directory and each
argument in the banner above the composer. Choose **Run once** or **Decline** for each batch. **Terminal permissions** in **Settings → General** defaults to **Ask for approval**. Select **Workspace only** to keep commands in the isolated Docker workspace. The preference is saved in this browser and applies when you send a new message or regenerate a reply.
The page remembers the key until you reload or close it. A batch runs in order and stops at the first unsuccessful command. Output is
recorded in the conversation and sent to the configured model. Stop cancels the
active foreground command. Each foreground host command has a 30-second limit.
A verbose command can finish normally. Reflexio shows the last 8 KiB of host
output or 64 KiB of workspace output and flags a shortened result.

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
The controls available depend on what each app exposes through Accessibility.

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

For WeChat, name the installed copy and conversation, for example “Open
WeChat 2 and summarize my chat with Alex over the last three days.” Reflexio
recognizes WeChat.app and WeChat 2.app under /Applications. It reads the
named chat in an open window or selects an exact visible match in recent
chats. Otherwise Reflexio brings the main window forward and enters the
exact name in an empty WeChat Search field. It checks the conversation
heading before reading. Clear an existing search or open the chat yourself
if the results are missing or ambiguous.
Opening a chat can mark it read. Each history scroll brings the window
forward. Coverage depends on messages loaded on this
Mac. Voice call entries show duration only.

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

In **Settings → Browser → Website permissions**, choose **Ask for approval**, **Always allow**, or **Block** as the default for paired Chrome. Saved site rules override the default. Use **Use default** to remove an exception. When Reflexio asks on the host, allow that origin for the turn, for the conversation, or save an allow rule for future chats. Conversation approvals expire when the service restarts or the Chrome pairing changes. An effective block takes precedence over an earlier temporary approval.

Open embedded sites directly for Reflexio to use them. A click or redirect can load another page in Chrome before Reflexio checks whether it can inspect or interact with it. Websites and their subresources use Chrome's normal networking.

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
