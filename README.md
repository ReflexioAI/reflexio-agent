# Reflexio Agent

Reflexio is a self-improving personal AI agent you can use from a web browser on your phone, iPad, or computer. It gets to know you as you use it and learns new ways to help with the apps and tasks you care about.

## Highlights

- **Learns from you over time.** Reflexio remembers your preferences and turns routines you teach it into reusable skills. You can review those skills and correct what it remembers.
- **You control your data.** Reflexio stores your chat history, memories, and skills on your computer. You can inspect, edit, or delete the local files. If you choose a cloud model, that provider receives your prompts and relevant context.
- **Works with the apps you love.** From your computer, Reflexio can open web apps you allow, click through pages, and fill in forms. It can also build reusable connectors to read data from supported APIs.
- **A local alternative to Dots, Muse, and Duets.** Our goal is a personal agent as capable as these assistants, with a memory you own and skills you can shape yourself.

## Install

**Device sharing** · In the installed Mac app, open **Settings → Devices** and turn on **Allow connections on local network**. Scan from the iPhone app or your phone camera and confirm the matching number. Use only on a trusted private network. [Pair a phone or browser](docs/chat.md#open-the-same-agent-on-a-phone-or-another-laptop)

**Mac preview** · If you have a [locally built disk image](docs/development.md#mac-desktop-preview), open it, drag **Reflexio Agent** into **Applications**, eject the image, and open the app. The app starts a local service automatically or connects to one already running. On a new profile, choose an account under **Settings → AI providers**.

Closing the window keeps Reflexio running. Use the menu bar icon to reopen, restart, turn on **Open at Login**, or quit. Quitting stops only the service the app started. The bundled service accepts connections from this Mac only. To share with your phone, start the CLI service first using the network instructions below.

Choose **Reflexio Agent → Check for Updates…** below **About Reflexio Agent**. In the installed app connected to your local service, use **Settings → General → Automatic updates**. The Reflexio icon near the clock also offers **Check for Updates…** and **Automatic Updates**. **Automatic Updates** is on by default. It checks GitHub 15 seconds after opening and every six hours. The update window shows your installed version and the available version. Choose **Release Notes** to read what changed on GitHub or **Update and Restart** to download and verify the update, then reopen Reflexio automatically. Close the window before confirming to defer. Local previews offer **View Release** for a manual download. Turning off automatic updates stops future background checks.

### Terminal installation

Install the agent service once on a Mac or Linux computer. On that computer, open a terminal with Git installed and run:

```sh
git clone https://github.com/ReflexioAI/reflexio-agent.git
cd reflexio-agent
./install.sh
```

The installer sets up Python and the dependencies. Keep the cloned folder in place and open a new terminal when installation finishes.

## Open desktop or web chat

Start the agent service on the computer where you installed Reflexio:

```sh
reflexio-agent service start
```

![One agent service on your computer supports both desktop and browser chat.](docs/images/open-chat.webp)

Leave that terminal running. Choose where to chat:

- **Desktop app:** Open a second terminal on the same computer and run `reflexio-agent desktop`. The app connects to the service automatically.
- **Web browser:** Copy the full URL printed beside **Open on this computer**, including the code after `#`. Paste it into your browser’s address bar on that computer and press Enter.

In the app or browser, open **Settings → AI providers** and connect ChatGPT or choose **Add provider** for OpenAI, Claude, MiniMax, GLM, DeepSeek or Kimi. See [API keys and subscription plans](docs/configuration.md#choose-how-to-pay-for-the-model). Start a new chat and try “I have 20 minutes to cook. Suggest a vegetarian dinner and make a shopping list.”

On a Mac, press **⌘⇧K** from any app to start a new voice chat with Reflexio Desktop. Pause to send, then speak again to follow up. Press **⌘⇧K** again to stop. For the current chat, choose **Companion** in the local desktop chat or press **⌘⇧J** to talk hands-free, share one supported window or a selected area, and redirect a running task. [Use Companion](docs/companion.md)

On a Mac, use **Settings → General → Keep Mac awake** for long runs with the display off. Choose **While service runs** for overnight availability, including gaps between scheduled tasks. [Mac sleep settings](docs/chat.md#keep-mac-awake)

## Where your files live

Open `~/.reflexio-agent/` on the service computer, or the folder selected by
`REFLEXIO_HOME`. Your instructions, configuration, conversations, memory,
skills, tools, tasks and optional pages stay at the top level. Folders appear
as needed. Your connected Notes folder stays where you chose it.

Before upgrading, quit older apps and stop the service with
`reflexio-agent service stop`. Back up the whole folder, including hidden
files. The first launch moves recognized bookkeeping files into `.internal/`.
Keep this folder with your profile. It holds permissions, reminders, task
details, file history and other state needed to restore your workspace.
[Upgrade and recovery details](docs/configuration.md#profile-storage).

When context is missing, Reflexio can [search other active chats](docs/chat.md#search)
and send relevant excerpts to the current provider. Set `chat_recall: false`
in `config.yaml` to disable that tool.

## Choose which pages to keep

In desktop or web chat on the service computer, ask “Remove Dashboard and keep
my data.” Review the proposed change and confirm it. You can also type
`/interface remove tasks` or `/interface restore settings` directly. Reopen
other clients to pick up the change. Tasks, reminders and chat history survive.
On iPhone, open the sidebar and use Agent details for native controls if Settings
is absent. Update the iPhone app before removing Settings.

Ask for a single HTML document in chat to try a layout. Use
`/interface save my-board` to keep the latest preview as a static host-only page.
Scripts are disabled. Removing a custom page deletes its saved copy. The original
chat stays. Theme and notification quiet hours can also be proposed in chat,
for example `/interface quiet 22:00-08:00`. Restore Settings for provider setup
and permissions. Host recovery works even without a configured AI provider.

```sh
reflexio-agent interface list
reflexio-agent interface restore settings
reflexio-agent interface save my-board ./board.html
reflexio-agent interface remove my-board
```

The standard installation keeps factory copies for offline recovery. Removing a
built-in deletes its installed files under `~/.reflexio-agent/interfaces`.
See [lean builds](docs/development.md#lean-builds) to omit factory copies too.

## Run commands on your computer

Ask “Is Docker ready on this computer?” With **Ask for approval** in **Settings → General**, a banner above the composer lets you review each batch that needs to run on the host. Choose **Workspace only** to keep chat commands in the isolated Docker workspace. Use `service start --no-host-commands` to disable host commands and Mac app launching for the service.

On the agent host, choose **Review commands with AI** in **Settings → General → Terminal**. Before each batch, the configured model reviews the request, command arguments, working directory, and recent explicit approvals from that conversation. It can allow a routine action, ask you to approve an uncertain action, or block a harmful one. If review is unavailable, Reflexio asks for one-time approval. Review decisions appear in **Activity**. Existing trusted-command settings fall back to **Ask for approval**. Paired devices use one-time approval.

For longer jobs, ask Reflexio to run a command in the background. In local chat, expand the process above the composer to see recent output, enter a line for an interactive program, or stop the process. Jobs can run for up to 15 minutes. [Terminal jobs and recovery](docs/tools-and-memory.md#terminal-jobs) explains what survives a reconnect.

## Use your signed-in Chrome browser

On the computer running the service, open **Settings → Browser**. Install the linked Playwright extension in the Chrome profile you want to use. In Chrome’s toolbar, click **Extensions** (the puzzle piece), then **Playwright Extension**. Under **Token**, click the copy icon next to `PLAYWRIGHT_MCP_EXTENSION_TOKEN=…`. Paste the whole line into Reflexio and choose **Connect Chrome**. Reflexio checks the extension in a background tab before saving the token in your operating system keychain. To check an existing pairing, choose **Test connection**. If you use several profiles, expand **Chrome profile** and enter the last folder in the **Profile Path** shown at `chrome://version` in your intended profile.

In desktop or web chat, try “Open example.com in Chrome and tell me the page heading.” Approve websites on the host for the turn or the conversation, or save a rule. Choose the default for sites without a rule in **Settings → Browser → Website permissions**. Reflexio selects a dedicated task tab when it starts browsing. Continue in the same conversation to use that tab. Keep it selected and its window open while Reflexio clicks or types, including when you direct it from a paired phone. Restarting the service starts a fresh task tab on the next browser request. **Manage connection → Disconnect Chrome** in Settings returns new turns to the isolated browser.

## Work with your notes

On the agent host, open **Settings → Notes → Choose folder**. Browse to a folder
of Markdown notes in the desktop app or enter its path in the browser. Choose
**Use default folder** to use `~/.reflexio-agent/notes` (`REFLEXIO_HOME/notes`
if you changed the data directory). After connecting, use **Manage folder** to
switch folders. Disconnect under **Folder options**. To edit the same files in Obsidian, choose **Open
folder as vault** there.

Open **Notes** in the sidebar on desktop, web, or iPhone. Paired devices need
**Full workspace** access. Search filenames or text, filter by folder or inline
`#tag`, sort by **Recent**, or star a note to keep it in **Favorites** across
devices. Use **New note** and enter a path such as `Projects/Launch.md`.
Select a note to read it with formatting. Click a heading, paragraph or list
item to edit in place. Check off items and follow `[[note links]]`. Changes
save automatically. Use **⋯ → Markdown** for source edits, including tables,
code blocks, links and advanced formatting. Choose **⋯ → Read** to return.
Press Escape or click outside to close.
Hover over a note or focus it with the keyboard to reveal **⋯**. On touchscreens
the button stays visible. Use it to read, rename or move, or delete a note.
Images use paths relative to the note
(`![Label](photo.png)` or `![[photo.png]]`). The reader accepts PNG, JPEG, GIF
and WebP. It checks up to 64 local image references per note with a combined
4 MiB limit and skips remote images.
If another editor changes the file, copy your draft before discarding it and
reopening the note. **Delete** moves it to the vault’s hidden `.trash` folder.

Session summaries stay in `Reflexio Sessions` so the link beneath the composer
continues to work. Edit the body in Notes and use **Open source chat** to return.

In chat on the host or an approved workspace connection, ask Reflexio to create, read, update, or remove a Markdown
note. For example, ask “Create a note at Projects/Launch.md with
today’s decisions.” Removed notes and previous versions of edited notes move
to `.trash` so you can recover them. Disconnecting the folder leaves its files
on disk.

To save a summary linked to a conversation, use `/summarize` or ask Reflexio
to summarize the conversation into a note. Open **View session note** beneath
the composer to read it in the Dashboard and return to its source chat.
Summarizing again appends to the same Markdown file so edits are preserved.

Type `/model` to choose a model for the next message or this chat. Set the
host default in **Settings → AI providers**. See [Model, effort and dictation](docs/chat.md#model-effort-and-dictation).

In desktop or browser chat, attach a PDF or Word document via **Search → Attach a file**
or drag and drop it into the composer. Ask a question such as “Explain this
report and point me to the relevant pages.” Reflexio extracts text locally
from uploads up to 10 MB and sends the extracted text to the selected AI
provider. The reader extracts the text layer, including existing OCR text,
and marks excerpts when a document exceeds the reading budget.

In **Settings → Notes**, enable **Save notes for useful attachments** to let
Reflexio review recent completed turns with images or supported documents. It
saves a note when it identifies material worth revisiting. Enable **Keep
session notes up to date** to let the selected AI provider review existing
linked notes alongside new completed turns. Reflexio appends meaningful
changes to the same file and preserves your edits.

### Search, capture and review

Use **Search notes** for phrases, headings and keywords. For English paraphrases,
turn on **Settings → Notes → Semantic search**. The host downloads the pinned
[model2vec weights](https://huggingface.co/minishlab/potion-base-8M) once
(about 30 MB). Subsequent searches combine local vectors with SQLite full-text
ranking. Chat can also search the connected folder with the vault tool.

In **Ask Notes**, choose a question, a topic update or a conflict check. Select
up to eight notes. **Generate** sends the question, relative paths and excerpts
to the configured provider. Reflexio matches each claim’s exact quote to a
passage, then asks the same provider to check all claims in one more request.
If any check fails, Reflexio withholds the draft. Open the numbered citations
to check important details. Models can still misinterpret a passage.
For a topic, review the draft before saving it in `Topics/`. Reusing the title
appends a dated update. Earlier text stays editable.

Select part of an assistant reply or use the entire reply with **Save to Notes**.
Choose Inbox, a new path or an existing note. Review suggested tags and links
before saving. Open **Read** for related notes and backlinks from `[[wiki links]]`.
The library infers tags from words in your notes that match existing tags.
Inferred tags affect filtering without changing Markdown.

**Review** checks for duplicate files, repeated passages, conflicting fields,
broken links, isolated notes, older material, completed projects and newer topic
sources. Check the proposed destination before archiving a project or repairing a
link. Dismissals apply to this browser. Undo is available immediately after these
changes. Revisions remain in the folder’s hidden trash.

To get suggestions while typing, open **Notes → Filter → Suggest related notes
in chat** on each device. After you pause, the client sends up to 500 characters
of your unsent draft to the agent host for local search. Use **Include** to add
a quoted excerpt to the draft, or dismiss it. You decide when to send it.

## Personal data on Mac and Linux

Open **Settings → Personal data** on the service computer. Choose which
sources Reflexio can read or ask to change. Start with **Region and units**
and ask “Use my regional settings to suggest units for this recipe.”
For a location-based answer, select **Browser** under **Current location**
and set **Read → Ask every time**.

Use [local files, Apple Shortcuts or custom integrations](docs/chat.md#personal-data)
for calendars, contacts, tasks and personal summaries. New access starts
off. Changes always need your approval.

## Tasks on Mac and Linux

Open **Tasks** and select **Add task**. Type or dictate a task and press Enter or
**+** to save. Dictation is transcribed locally. The configured AI provider
receives the entered text to extract a title, notes, location, tags, priority
and schedule. Use the icons below the text to override individual fields.
If parsing fails, review the original text and save manually. Ownership is
always a manual choice. A due time schedules a task reminder, not a device alarm.

**All** includes undated and overdue tasks. **Today** shows today’s deadlines and planned work plus outstanding reviews
and **Upcoming** shows later dates. Filter by date, priority, tag, owner or status, including **Archived**.
Hover over or select a filter to see its choices. Turn on **Completed tasks**
to include finished tasks, or choose **Status → Completed** to see only those.
Select **Group by** and **Sort by** independently. Date ranges start today.
Weeks start Monday. Search task titles, descriptions, dates, locations and tags.
Archiving pauses reminders and queued work until you unarchive the task.
Click a title or choose **Open task** to edit. Select ✓ to save or × to cancel. Use **⋯** to copy the title and description,
delete, archive, complete or open the task, or follow links to a chat or run.
You can also manage tasks in chat with full workspace access. Active tasks from the current
conversation appear below the composer.

### Task layouts

Use the switch beside **Tasks** to choose **List**, **Calendar**, or **Board**.
List is the default. The client remembers the last layout in local storage.
All three share the same tasks, filters and sort order. Suggested work stays
in its own review list.

- **Calendar** shows deadlines for a month or week using the host’s dates.
  Select a day to see every task due then, or choose **No date**. Use the
  plus beside the selected date to start a task with that deadline.
  Drag an open personal task onto a date to reschedule it, or open its
  editor to change the date. A planned work block can differ from the deadline.
- **Board** groups work by **To do**, **In progress** and **Completed**.
  Drag a personal card between stages or use its **⋯** menu and checkbox.
  Use **Show completed** to find finished cards and reopen them in To do.
  Completing a routine advances the due date. Delegated work follows the
  agent’s run status. Use **Filter → Group by** for other columns such as
  priority or owner. These columns are for browsing. Reset grouping to move
  cards between stages again.

### Capture and plan

**Suggested → Capture tasks** can extract several proposals from dictated or
typed text, corrections, a screenshot or one document (PDF, DOCX, Markdown
or text, up to 1 MB). Select chat text or use **Capture tasks** in a saved
note to start there. You can scan the five most recent chats or notes.
The AI provider receives the chosen content and existing task titles.
An optional host setting in Capture sends the latest exchange after each
new host chat turn. In chat you can also ask for suggestions from information
the agent already has permission to access. Check the source and reason.
Edit, accept or dismiss each proposal. Accepted tasks belong to you.
Reflexio suppresses matching titles and remembers the last 500 decisions.

Use **⋯ → Ask Reflexio** for a next action, plan, estimate, description and
checklist. Choose which changes to keep. Related memories and the linked
note are optional inputs. Under **Task activity** you can create a separate
child task, optionally starting from a checklist title, and delegate it.
Edit a task and expand **Details → Planning and automation** to choose a
parent, prerequisite, estimated or actual minutes, personal context, weekly
target, vacation end date, note path, measurable goal or review schedule.
Use **Mark reviewed** to record feedback and advance the review date.
**Skip once** advances a routine without counting a completion.

Open **Today** for available time, work that fits, decisions and risks.
Use **Plan my day** to preview today or the next seven days. Previewing
saves your working hours, daily limit, meeting buffer, busy intervals and
default estimate for the profile. Written preferences optionally ask your
AI provider to rank eligible work. Edit proposed times before applying.
**Undo plan** restores the last unchanged batch while this page is open.
Saved plans preserve deadlines and never assign work.

In **Calendar**, choose **Week** or **Day**. Drag a personal task to a free
hour or use **Task activity → Planned time** for precise placement. Lock a
planned time in the editor to protect it. For flexible routines set the
earliest start, preferred time, finish limit, minimum minutes and weekly
target. The planner schedules the current occurrence. Complete or skip it
to advance. **Start timer** and **Stop timer** track personal work in Task
activity. Correcting **Minutes spent** stops the timer and sets the total.
Prior completions with
matching tags inform estimates when you leave estimated minutes blank.

On the host, choose **Settings → Tasks → Connected calendars**. Connect
Google Calendar or Outlook in a configured build and select calendars under
**Manage account**. Access defaults to read only. With **Manage events**,
choose **Today → New event**, or open an eligible event in Day or Week to
edit or cancel it. Task activity can copy a focus block to your calendar.
You can also supply a one-off .ics file or refresh local copies in
[the calendar folder](docs/configuration.md#calendar-availability). Open
a meeting to prepare with your AI provider or find suggested follow-ups
from your notes. Desktop briefings and check-ins follow notification
preferences and quiet hours. Ask in chat “What fits now and what can I
delegate?” to review the same schedule.

### Storage and delegated work

Open **Settings → Tasks** for the path on the host. Each task is one UTF-8
iCalendar file with one VTODO and a unique UID in `~/.reflexio-agent/tasks/`.
Point a compatible directory reader at this folder or import individual
`.ics` files. Importing a copy does not sync changes. Apps that need a
CalDAV server or Markdown need a separate bridge.

Click Tasks again or press Cmd/Ctrl+R or F5 to pick up external changes.
Keep the UID when editing. Invalid files and conflicting UIDs are skipped.
Reflexio keeps replaced and deleted files under `~/.reflexio-agent/.internal/trash/`.
Chat can read and change these tasks and may send task details to your AI
provider. Share only the tasks folder with other apps. **Personal data**
collections retain their own permissions and directory.

Existing Apple Reminders stay in Apple Reminders. To bring tasks across,
export them as individual VTODO files into the folder. Reassign any work
you want Reflexio to perform. Previous Apple assignments no longer run.
Checklists, ownership, start time, chat links and run state stay private
to this host in `.internal/state/task-state.json`. Imported tasks default to **Me**.

Check a task to finish it or reopen it under **Completed**. Completing a
routine in Reflexio advances its due date and resets the checklist. Reflexio
supports daily, weekday, weekend and individual weekday schedules. Manage
other recurrence rules in the originating app. Use desktop **Notifications**
for morning briefs and check-ins.

Choose **Reflexio** as owner or explicitly delegate the work in chat to start
a separate agent run. An optional local start time delays the run independently
of its deadline. The running service checks assignments every five
seconds and works on one assignment at a time. Missed starts run when available.
Include the full instructions in the title, description and subtasks. The run
has its own workspace without terminal access to the host. While Tasks is
visible it checks for changes every five seconds outside edits. Use **Task
activity** to answer a question, approve a specific step, redirect, pause
or inspect evidence and run history. A task approval grants no new tool
permissions. A follow-up continues in the same isolated workspace so earlier files are available.
Chat can also list, accept or dismiss suggestions, preview a day plan,
respond to questions, approve a specific step or accept a result even
when the optional Tasks page is removed. Removing the page keeps the
factory copy, task files, private state, scheduled work and existing
preferences, including automatic suggestions. Restore it in Settings to
change the automatic suggestion preference.
Enable **Review before completion** to require acceptance of the result.
A monitor checks a condition at intervals of at least 15 minutes while
the service is running. Set **After** to begin checking on completion of
another task. A verified match ends polling and appears in Tasks. Alerts
follow notification settings. A worker can only observe sources available
to its workspace. Review blocked or interrupted runs for partial work before retrying.
Recurring assignments use the next occurrence date and the original start
clock time, falling back to the due time or midnight.

Your AI provider may receive task details. Tasks requires host commands on the Mac or Linux computer running the service.

To share your list, open **Settings → Tasks → Allow paired devices to access tasks**
on that computer. Sharing starts off. When enabled, all paired phones, browsers
and remote desktop clients can view the same list and create, edit, complete
or reopen personal tasks. Full workspace access also allows deleting, archiving
and delegating tasks. Turning off limited sharing leaves individual workspace
approvals in place. Revoke those in **Settings → Devices**.
Use HTTPS to keep task details private on the network.

## Connect from a phone, iPad, or another computer

For the native [iPhone app](ios/README.md), build from Xcode and use the same pairing flow. For iPhone records and camera capture, use the HTTPS link.

![Use the host’s Same network address and six-digit Pair code to connect a phone.](docs/images/pair-device.webp)

1. Connect both devices to the same trusted private network, since pairing and chat use unencrypted HTTP. Keep the computer running the agent service awake.
2. On the other device, open a browser and enter the **Same network** URL printed in the service terminal.
3. Enter the six-digit **Pair code** from that terminal. Open **Sessions** to continue an existing chat. Pinned chats appear first.

For full workspace access, open **Settings → Devices** on both clients. Match
the connection code, choose **Grant access** on the computer running Reflexio,
then **Check again** on the paired device. This allows the connection to use
Tasks, delegate work and manage notes in the connected folder. Prefer HTTPS.
Use **Revoke access** on the host to return to paired access. See the
[permission guide](docs/chat.md#workspace-access) for details.

To pair another desktop app or troubleshoot a missing **Same network** link, see the [connection guide](docs/chat.md#open-the-same-agent-on-a-phone-or-another-laptop). To stop the service, press Ctrl+C in its terminal.

## Guides

- [Capability guide](docs/design.md#capability-guide) — how conversations, knowledge and actions fit together
- [Using chat](docs/chat.md) — desktop, pairing a phone, attachments, dictation, and read aloud
- [Accounts and configuration](docs/configuration.md) — provider sign-in, usage, and personal instructions
- [Tools, skills and memory](docs/tools-and-memory.md) — coding, browsing, and reviewing what Reflexio learns
- [Command-line reference](docs/cli.md) — commands, updates, and migration
- [Development](docs/development.md) — contributor setup, tests, coverage, and design
