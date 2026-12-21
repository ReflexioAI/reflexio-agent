# Interaction audit

Use the [decision rule](ui-conventions.md#actions-and-state) when changing
a flow. Count user actions from the stated screen. The counts below describe
the code paths, not usage statistics. Count a keyboard chord as one action.
Exclude typing, scrolling and OS permission prompts. The audit covers the
shared chat, optional workspace pages, desktop controls and native iPhone
import sheet. Personal extensions can define additional steps.

## Shorter paths

| Start and goal | Previous path | Direct path | Guard |
| --- | --- | --- | --- |
| Desktop chat, open file picker by pointer | Search → find Attach a file → select it (at least 2) | Paperclip (1) | Existing picker, type and size checks, removable draft. Paste, drop and the existing keyboard shortcut remain available. |
| HTTPS iPhone chat, choose a phone record or finance CSV | + → More from iPhone → source (3) | + → source (2) | CSV uses the file picker. For generated records the user sees the contents and can redact or cancel before sharing with the chat page. HTTP keeps its web picker. |
| Chat, inspect one linked open task | Tasks (1) → choose the only row (2 actions) | Tasks (1 action) | Refresh records. Skip closed, archived or unrelated tasks. Keep the list for multiple matches and respect read-only state. |
| Desktop chat, start a task or note | Open Tasks or Files → Add task or New note (2 with sidebar open, 3 collapsed) | One keyboard shortcut | Requires installed page and host capability. Reuse the existing editor. Restore unfinished drafts. Missing folder opens setup. |
| Chat Search, start a task or note | Leave Search → navigate to page → start draft (3) | Select Add task or New note (1) | Full workspace only. Keep chat intact. No task is assigned and no note created on selection. |
| Search, open /remote | Select command → submit (2), with possible editing of existing draft | Select command (1) | Open the same management or connection UI as the existing button. No session starts and no draft text changes. |

## Decisions to preserve

| Area and implementation | Reason for keeping a separate step |
| --- | --- |
| Chat composer, reply actions, dictation and Companion | A recording may be canceled. Sending a reply, redirecting a run and beginning continuous voice with automatic submission have different effects. Screen sharing must identify the actual window even when only one is available. |
| History and Dashboard | Opening a chat and inspecting session details serve different goals. Keep direct Open chat, pin and archive. Confirm permanent or bulk deletion and loss of in-progress work. |
| Tasks and Calendar | Completing a task is already direct. A chosen owner, inferred date, cancellation or approval to run work can affect other records or start automation. Preserve assignment, event and approval checks. |
| Files and Notes | Keep direct favorites and existing autosave. A proposed durable note, conflicting edit or new folder grant needs a destination and scope. Opening a related note and inserting a link have different effects. |
| Settings, credentials, devices and updates | Preferences with a single effect can apply on change. Saving a credential, activating an account, device trust, persistent access, system permission and restarting for an update are separate choices. |
| Mail and personal interfaces | Keep the final sender, recipient and content visible before sending. A generated page cannot authorize its own actions. Keep host confirmation, sharing and replacement checks. |
| iPhone alerts and connection | Preserve OS prompts, setting an alarm, revocation and confirmation before losing drafts. Permission to read phone data does not select any particular records. |

## Regression checks

Use disposable records. Exercise zero, one and multiple choices, missing pages,
a missing vault, denied access, stale responses, and drafts already in progress.
Check the pointer and keyboard paths on wide screens and touch on narrow ones.
Verify the resulting target, focus, cancel behavior and absence of unrequested
writes or sends. Record observed results separately from proposed cases.

## Navigation and chat commands

| Intent | Decision | Paths to check |
| --- | --- | --- |
| Identify the server and inspect devices | Combine Agent details and Devices. One click shows both, previously two separate surfaces. | Sidebar, collapsed header, Settings, Search by former name and `/devices`. Keep the details popover when Settings is absent. |
| Manage remote desktop on the Mac | Present `/devices` once. Accept `/remote` as an alias on supported hosts. | Search and slash completion, typed command and reply actions. Keep the standalone manager without Settings. |
| Connect to remote desktop from a client | Retain `/remote` separately. | Inspecting Devices must never start control or grant access. |
| Choose the chat model | Group the current model with the account. | Avatar and `/model` use the existing picker. Changing model and switching servers have different effects. |
| Return to settings | Use the same last page and draft checks for Search and the gear. | Open Devices, go back, then search for Open settings. |
| Find a past chat | Distinguish the Sessions tab, Recent chats disclosure and View all. | The tab returns to the active conversation. The disclosure toggles a subset. View all opens full history. |
| Review learning | Keep `/extract` and `/tune` separate, as well as `/library` and `/candidates`. | New learning and refinement operate on different records. Installed components and pending proposals have different lifecycles. |
| Work in the terminal | Keep list and target commands separate. | `/sessions` lists choices. `/resume ID` changes context. `/jobs` lists processes. `/stop-job ID` ends one. |
