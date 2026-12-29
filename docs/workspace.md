# Tasks, notes and optional pages

[Tasks](#tasks) · [Files](#files) · [Notes](#notes) · [Remove or restore pages](#optional-pages)

The host owns the files. Pairing shares conversations. Grant
[full workspace access](chat.md#workspace-access) only to devices you trust
to change files and delegate work.

Switch between **Sessions**, **Tasks** and [Files](#files) in the sidebar.
Open Settings or Dashboard from the footer. Use the arrow beside the
section name to return to your previous workspace.

## Tasks

Enable host commands on the Mac or Linux host to use Tasks. Open **Tasks → Add task**. The provider extracts fields from typed or dictated
text. Check the dates and priority, especially if parsing fails. You choose the
owner. A deadline can trigger a reminder. Assigning the task to **Reflexio**
authorizes a separate run.

| View | Use it to | Watch for |
| --- | --- | --- |
| Details | Select a task to read instructions, follow progress or review a result. | Requires workspace access. Opening a task leaves its owner unchanged. |
| List | Filter, sort and group tasks. Use **Status → Completed** to reopen work. | **All** includes undated and overdue tasks. |
| Calendar | Switch between month, week and day. Drag an open personal task to change its deadline. | Dates use the host clock. **No date** lists unscheduled deadlines. |
| Board | Move personal cards between To do, In progress and Completed. | Other groupings are read-only for dragging. Delegated status follows the run. |

Each client remembers its layout. Filters carry over. Completing a recurring
task advances the due date and resets its checklist. Archiving pauses reminders
and queued work.

Use **Show** to narrow the list to **Goals**, **Routines** or **With reminders**.
**Today** keeps overdue work visible when you change layouts. In **Details**,
update progress on a measurable goal or complete one occurrence of a routine.

For a dated personal task, choose **Add reminder** in **Details**. The time
uses the host clock and follows the due date. Use **Reschedule reminder**
to change or remove it. Keep the desktop app running and enable reminders
in [Notifications](chat.md#desktop-notifications). Quiet hours delay delivery
within the same day. A task reminder does not set an iPhone alarm.

### Capture and plan

- **Suggested → Capture tasks** sends selected material and existing task
  titles to your provider. Start from text, a screenshot, a document, a chat
  selection or a note. You can also ask for suggestions in chat. Turning
  automatic capture off stops background review. When enabled, it reviews
  the latest host chat exchange unless that turn already proposed tasks.
  Suggestions stay in review until you accept or dismiss them.
- **Ask Reflexio** proposes a next action, estimate or checklist. You decide
  what to keep. A checklist item can become a separately assigned child task.
- **Plan my day** fits work around fixed blocks and
  [calendar availability](configuration.md#calendar-availability).
  Applying a plan stores work times privately. Deadlines and external events
  stay unchanged. Refresh before applying if another app edited the calendar.

### Delegate and recover

Give the task complete instructions. Set a start time to delay execution.
Keep the service running and the host awake. Missed starts run when available.
Workers have an isolated workspace without host terminal access.

Use **Task activity** to answer questions, redirect or pause work, review
evidence and approve individual steps. Approval grants no extra permissions.
Enable **Review before completion** to require acceptance. Inspect partial
results before retrying an interrupted run. Follow-ups reuse the workspace.

A monitor checks a condition at intervals of at least 15 minutes. **After**
can defer checks until another task finishes. A verified match stops polling.
[Desktop notifications](chat.md#desktop-notifications) control alerts.

### Share or import tasks

**Settings → Tasks → Access for paired devices → Include devices without full workspace access** lets every paired
client view the list and create, edit, complete or reopen personal tasks.
Full workspace grants also permit deletion, archiving and delegation. Revoke
those grants separately under **Settings → Devices**.

Share only the `tasks/` folder. Each UTF-8 `.ics` file holds one VTODO with a
unique UID. Keep the UID when editing. Invalid files and conflicting UIDs are
skipped. Reload to pick up external edits. Importing a copy creates no sync.
Imported work defaults to **Me**. Assignments, start times, checklists and
chat links live in [private profile state](configuration.md#profile-storage).

## Notes

Reflexio uses `notes/` in your profile by default. In **Settings → Files**
you can manage the folder or choose an existing Markdown folder.
Obsidian can open the same folder as a vault. Disconnecting leaves files intact.

| Goal | Action |
| --- | --- |
| Write | Choose **New note**, type or paste, then tap the checkmark to save. Later edits save automatically. |
| Format | Select text for bold, italics or a link. Use **+** for lists, headings, quotes and code. **⋯ → Markdown** opens the source. |
| Attach | With file access enabled, use the photo button or **+ → Take photo** or **Add file**. The file is copied into the note’s folder immediately, even if you discard the draft. |
| Capture | Use **Save to Notes** on a reply or selection. Review suggested tags and links before saving. |
| Link a chat | Run `/summarize`. Repeating it appends to the linked file in `Reflexio Sessions`. Keep it there to preserve navigation. |
| Recover | Copy unsaved text before reopening an externally changed file. Look in the vault’s hidden `.trash` for deleted notes and earlier versions. |

The title becomes the filename. Leave it blank to use the first line of the
body. Reflexio removes unsupported filename characters and adds a number
if the name is taken. Choose a folder before writing or use **⋯ → Rename or
move** after saving. Keep relative attachments with the note if you move it.

Link notes with `[[name]]` and images with `![[photo.png]]` or relative
Markdown paths. The reader skips remote images. **Review** finds duplicates,
broken links and stale material. Check the destination before repairing links
or archiving a project. Use **Undo** immediately to reverse a change.

### Search and verify answers

**Search notes** matches phrases and headings. Reflexio uses the local English
search model when available. Choose **Find similar words** during a search on
the host to download it (30 MB). Keyword search works offline. **Suggest related
notes in chat** sends up to 500 characters of the unsent draft to the host
for local search. Choose **Include** to share an excerpt in the draft.

**Ask Notes** sends your question, paths and excerpts from up to eight selected
notes to the provider. Reflexio checks quoted passages against the sources
and asks the provider to verify the claims in a second request. A failed check
withholds the draft. Open numbered citations to confirm names, dates and
attribution before relying on an answer. Saving a topic again appends a dated
update in `Topics/`.

### Automatic note suggestions

Choose **Settings → Files → Notes from chats** on the host. **Suggest notes**
lets you review each save. **Suggest and keep updated** also allows follow-ups
to notes you accept. **Save and update attachment notes** lets your provider
review recent attachments, save useful ones as notes and update linked notes
from later turns. Kimi Code skips attachment capture and session updates.
**Only when I ask** stops background review. Existing choices, including
attachment-only and update-only modes, remain in effect until changed.

The server creates a private `notes/` folder for new profiles. Suggestions are
on by default. Every five minutes Reflexio reviews eligible turns completed in
the last hour, including text-only chats. Only new turns started with Notes
access and suggestions enabled for the same folder and provider qualify.
Demo chats and earlier unmarked messages stay out of this review. It can send up to eight turns, two
attachments, excerpts from six candidate notes, recent dismissed titles and
category counts to your AI provider. Counts include how often you add or
remove headings, checklists and tables when correcting suggestions. Provider usage may incur charges.

Disconnecting a folder stops review. Choosing a different folder resets
automatic saves and updates. Older profiles without a connected folder and
pre-existing `notes/` folders require an explicit folder choice.

Choose **Review note** below the message box to edit the suggestion in
the Notes editor. Expand the title to check the destination and read any
existing note. Only the proposed addition is editable. Check the listed
files before saving. **Create note** or **Append to note** opens the saved
note. Back keeps your edits while you stay in the chat. To reject the
suggestion, choose **More options** then **Dismiss**. Each chat holds
one pending proposal at a time. While it is pending, eligible follow-ups
can add corrections to that draft. The same provider and account can
receive the draft title and up to 4,000 characters of its proposed text.
Your unsaved edits stay in the editor. Check the updated draft before
saving. An older open copy cannot approve a newer revision.
Related chats can contribute to the same
document. Review, dismissal and Undo stay available in chat if you remove
the optional Files page. Proposals, history and saved documents survive
removal. Restore the page with `/interface restore notes` to reopen the editor.
New documents live in `Topics/`. The reviewer skips one-time
questions when it finds no future value. Use **Save to Notes** to keep
a reply yourself.

With **Suggest and keep updated**, the reviewer may append clear,
non-sensitive additions to an unchanged topic already accepted in this
chat. Cross-chat matches, files and changed notes require review.
The row below the message box shows **Review note** or the most recently
linked note. Tap **+N** to choose from all linked notes, including the
session summary. **Back to chat** returns to your conversation and draft.
The clock icon opens **Note history**, which lists recent changes for this chat. Undo requires the
saved revision. After Undo, the next update to that note in this chat
requires review. Earlier file versions are also in `.trash/`. Keep linked
files at their original paths. Deleting a chat removes its source history
and feedback while leaving saved notes and files in the vault.

The web composer stores new PDF and Word originals with the conversation.
When included in a proposal, saved files and images use content-based names
in a sibling `attachments/` folder. Open a document link for a text preview.
External videos stay links. Undo leaves attachment files in place because
other notes may use them. Back up the whole folder.


## Files

Open **Files** on desktop, web or iPhone. On a new installation, all views
use the same private folder immediately. A folder you choose in **Settings →
Files** replaces it. Devices with full workspace access can search, preview,
download and add supported files throughout the selected folder and subfolders.

A folder previously shared for Markdown alone keeps that limit. On the host,
open **Gallery**, **Documents** or **All files**, verify the folder and choose
**Allow file access**. To return to Markdown only, use **Settings → Files →
Manage folder → Folder options → Limit access to notes**. Existing files stay
in place. Session attachments stay separate until you save a copy.

| View | What you can do |
| --- | --- |
| Notes | Write Markdown and keep your draft while exploring other views. |
| Gallery | Preview supported photos and videos. |
| Documents | Read text and extracted PDF or Word content. Download other supported formats to open in another app. |
| All files | Find notes, documents, media and audio together. |

**Add file** copies into the selected folder and refuses to overwrite an
existing name. Preview and import support files up to 10 MB. Hidden entries
and symbolic links are skipped. The catalog scans up to 5,000 entries and
descends up to 24 folder levels. Deeper files may be missing from the list.

Use sidebar search to find tasks, note contents and file names even when
their pages are removed. On the Mac host, an app result prepares a chat
draft. Check the request before sending. Normal permissions still apply.

## Optional pages

Use `/packages` on the host to search reviewed releases. Use **Open** to try
an installed task or note board. **Disable** hides it. **Manage** contains
removal. These [personal interfaces](architecture/personal-interfaces.md)
use the same records as chat. The host can separately share a page revision
with a paired client.

On the host, type `/interface remove tasks` or `/interface restore settings`
and confirm. Reopen other clients. Removing a built-in leaves its data,
permissions, scheduled work and automatic suggestions in place. Restore the
page to change its preferences. Standard installs keep factory copies for
offline recovery. [Lean builds](development.md#lean-builds) can omit them.

Save a static preview with `/interface save my-board`. Custom pages are
host-only and scripts are disabled. Removing one deletes its saved copy.
The original conversation remains.

Recover from the terminal even without Settings or a working model account.

```sh
reflexio-agent interface list
reflexio-agent interface restore settings
```
