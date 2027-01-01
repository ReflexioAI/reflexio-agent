# UI conventions

Use the [shared styles](../src/reflexio_agent/interfaces/assets/chat.css)
and [locale catalogs](development.md#interface-locales). Extend a pattern
when several interactions share a need. Keep dimensions and labels in source.
Follow the [record and interface invariants](design/invariants.md#records-and-interfaces)
when adding or removing a view.

## Shared clients

Desktop, mobile browsers and the iPhone web view load the same chat page.
Keep each interaction’s markup, state, actions and accessibility in that
page or its owning view. Adapt layout to available space and controls to
input capabilities in the same stylesheet. A change to a session row
should reach every client when the server updates.

| Responsibility | Owner |
| --- | --- |
| Sessions, workspace navigation, shared layout and reading surfaces | [Chat shell](../src/reflexio_agent/interfaces/chat.html) and its shared styles |
| Task details, Files and notes, settings, dashboard | The [owning view](../src/reflexio_agent/interfaces/views/) including its touch rules and return actions |
| Window and OS integration | [Desktop](../src/reflexio_agent/interfaces/desktop_window.cjs) and [iPhone](../ios/Reflexio/Connection.swift) adapters |
| Whether an action is available | The capability provider. A touch screen alone never implies a native service or permission. |

Keep native adapters focused on platform responsibilities such as camera
access, safe areas and dictation. Avoid rewriting shared icons or rearranging
controls after render. When touching an existing override, check whether
the shared component can take it over. Exercise the same user flow on
desktop and touch, with and without the native overlay. Check the platform
integration separately in its own runtime. The [touch test fixture](../tests/conftest.py)
runs each case against mobile web and the actual iPhone layout script with a
stubbed native message handler. Test upgrades in both orders when changing
the boundary since an installed client can outlive the page it was built for.

## Page width

Center the overview area in the space left after navigation. Start every
view at its leading edge. Keep chat, task details, notes and settings at a
comfortable reading width. Give lists, boards, calendars and dashboards
the full overview width. Switching views should keep the left edge still.
Keep related headings, controls, results and the chat composer aligned.
Allow tables and code to scroll within their own bounds. On a phone,
respect safe areas, large touch targets and the on-screen keyboard.
Keep primary actions reachable with the keyboard open. In the iPhone app,
keep the empty composer compact. While editing, give the draft the full width
and put attachments on the left and recording and send controls on the right
in a row below it. A camera capture accepted in the system camera, a photo
selection or a file selection adds a removable attachment to the unsent
draft. Keep an editable preview for records assembled by the app. Only
Send submits the draft.

On iPhone, keep edge bounce inside the transcript. Keep the surrounding
page steady so the native microphone and recording panel stay aligned with
the web composer. When a scroll container can move the composer, track
that container directly. Check alignment while holding a swipe at either
end of a conversation and after opening or dismissing the keyboard.

## Navigation and focus

- On iPhone, keep the Reflexio wordmark centered from launch until chat
  is ready. Put connection status and any required action below it. A
  returning user should see no setup page during automatic sign-in.
  Check cold launch, slow connections, recovery and the app switcher.
- On Mac, the shared window owns the draggable top row. Keep it available
  with an empty title, collapsed sidebar and scrolled content. Reserve its
  height outside scrolling pages. Keep interactive controls, menus and
  the sidebar divider out of the drag region. A separate full-window
  renderer such as Switch agent must enable the same `mac-window` layout.
  In Floating chat, keep Share and Voice in stable positions. Let the input
  area show the current draft, waveform or work status. Give a waveform an
  accessible status without repeating its meaning beside it. Name the
  shared source and keep both capture controls reachable during a task.
  Verify actual window movement and button clicks in Electron. Browser
  tests can check layout but cannot exercise native mouse handling.
  Put the Companion waveform in the shared window chrome, reachable with
  the sidebar collapsed. Opening it preserves the active view, draft and
  window bounds. Keep the floating panel's status and exit visible
  without activating the window over the user's editor. An approval can
  take focus. Recheck the destination before acting. Keep draft dictation
  and silent Floating chat independently available.
- Use one sidebar. Keep search, collapse and the footer in stable positions.
  Sessions, Tasks and Files share a tab row. Put creation and selection
  near the top and keep creation available when navigation collapses.
- On iPhone keep the menu beside the workspace title and give navigation
  controls 44-point touch targets. Offer a left-edge swipe as a shortcut
  without interfering with editors, scrolling or dragging. When a detail
  replaces its list, give it a visible way back through the same save
  and discard checks as the full layout.
- In Settings and Dashboard replace the tab row with the section name and
  a back arrow. Return to the last workspace even after switching between
  utilities. Preserve the selected item, view, filters and draft.
- A filter chooses records. A layout changes how those records appear.
  Keep membership consistent across layouts, including overdue and undated
  work. Label any subset a view requires, such as images in a gallery.
- Keep one record across views. Choose its primary action from its current
  state. Opening a task or changing its layout must never delegate work or
  accept a result. Keep commands and authorized search usable independently
  of optional pages.
- Give a page one title and a short explanation. Use sentence case, muted
  text and the item font size for sidebar section headings. Skip a heading
  when the selected tab and list already identify the contents.
- Use one fixed icon position to show a row’s current state. Give an action
  waiting for the user priority over work in progress. Use the record’s
  ordinary icon again when idle. Keep the title, focus and target stable.
  Keep icon choice and placement in the shared sidebar. Adapt target size
  and menu visibility to the input device.
  Use distinct shapes, localized descriptions and reduced-motion styles.
  Only show states the host can confirm. A question in a reply alone does
  not establish that a turn is waiting.
- Prefer a familiar icon in a toolbar when context makes its action clear.
  Give it a localized accessible name and matching tooltip. Keep a generous
  touch target and visible keyboard focus. Keep words in menus and when
  the outcome matters, such as disconnecting a device or stopping sharing.
- Preserve the user's place, selection and drafts on refresh or navigation.
  When a suggestion gains a related addition, show it alongside unsaved
  edits and bind approval to the revision the user can see.
  Avoid moving the reading position while a reply streams. Show a way
  back to new messages.
- Use overlays for focused work. Label the surface, contain keyboard focus,
  provide an explicit way out and restore focus to the opener. Guard unsaved
  changes. Keep background controls inactive.
- A shortcut must respect text editors, selection, composition and dialogs.
  Plain typing can start a message when chat has focus.

## Settings cards

Use one field definition for the Settings page and the chat control. A
suggestion identifies a known field and optionally one value. The client
owns the wording, choices and save operation. A missing or ambiguous
suggestion can offer a picker with no change selected. Keep the picker
usable when Settings is removed. Where the client cannot make a change,
show the exact path on the owning device before offering a remote session.

For a setting proposed in chat, name the control and proposed value using
client labels. Show the current state, destination, scope and consequences
before the user can approve. Offer cancellation and show the saved result
in place. If the value or authority changed, require a fresh review.
For guided setup, start with the feature the person wants. Reuse the
existing review or permission controls in chat. Read device grants only
after a choice, keep them out of the transcript and offer the exact system
pane for missing access. Recheck on return before showing success.
For a device preference, show the current value and available choices
directly in the chat card. Label its scope and make saving explicit. When
access is missing, name the device and the exact control that grants it.
Keep settings discoverable on restricted devices and explain
where to grant access. Label times with the clock that drives the schedule.

When setup leads to an ongoing service, show the choices before activation
and the result first once configured. Keep one next action in view. Show
account scope when selected, recovery when blocked and optional filters
on demand. Keep Stop available during a slow check.
In a preview, show the outcome and timing first. Use the item itself to
reveal details and actions, with one item open at a time. Keep changes to
future behavior separate from a one-time correction. On short screens,
scroll the list between the header and actions so neither covers a row.
For optional software downloads, reuse one review in first-run setup,
chat and Settings. Show what is already installed, the estimated download,
where data goes and what changes on success. Keep cancellation available
during downloads and tests. A failed test must leave the current choice intact.

## Launcher and search

- Start with a focused field. Grow downward from a stable top edge. Show
  recent items on request and keep the current scope visible as a chip.
- Keep **Search** predictable. Pressing Enter there opens the selected
  result. In **Ask Reflexio**, lead with the question for prose. A short
  app match or calculation can lead with a visible direct action. Keep
  Cmd/Ctrl+Enter available to ask about an unscoped query. Preserve an
  explicit keyboard selection as results arrive. Ignore stationary pointers
  and respect IME composition.
- In quick results, give a destination one row even if a keyword, command
  and action lead there. Rank app names above incidental mentions. Keep
  the full grouped search available. Use a native icon spanning a single-line
  title and a smaller single-line description. Truncate both independently
  and align shortcuts at the right edge. Show a fallback icon while loading.
- A failed search source should leave other results usable. Label the
  affected source and offer a retry that keeps the query.
- Use Tab to attach a selected result and → or **…** for its actions.
  Keep context visible and removable. Delegation requires a labeled
  assignment action and goes through Tasks. Never submit while typing.
- A keyword becomes active on Tab or selection. Ordinary prose can start
  with the same word. Let the user review a transcript before submitting.
- **Settings → Search** and **Keyboard shortcuts** share the same recorder.
  Label a shortcut by where it works. Show the original keyword beside
  its editable aliases and use the launcher's own list of available commands.
  Keep disconnected aliases removable. Changing a keyword grants no access.
- Query only authorized local indexes and workspace files while typing.
  Discover capabilities by name. Use the existing chat, tools and approval
  path for external requests. Keep optional providers and their data out
  of the core launcher.
- Reuse the same session for quick answers and full chat. Preserve drafts
  and restore the original window on dismissal. Verify shortcuts from
  another app, at phone width and with optional pages removed.

## Actions and state

Show progress once per operation. Prefer the specific step over a generic
busy indicator. When a connection loss pauses the operation, replace its
progress with the shared connection status. Keep the current view and
unfinished work visible. Avoid showing an unconfirmed draft as sent.
Offer retry when a connection is possible. Recover
reads automatically. If delivery is uncertain, tell the user how to check
before repeating an action. Never silently repeat a send, approval or input.

Resume at the first unfinished step. Reuse a completed step only while its
result is verifiable, still authorized and valid for the current task. If it
expires, explain which step needs repeating and preserve independent work.

Pair a familiar status icon with a short, accessible label. Show the latest
stage the client can verify. A completed upload alone tells us nothing about
what the agent is doing. Show connection problems promptly and restore the
current stage when contact resumes.

- Let the page title, current value and action explain a setting once. Combine
  short controls into one row and wrap them in reading order on narrow screens.
  When a row pairs a long title or path with a short action like **Undo**,
  let the text wrap and keep the action label on one line.
  Keep accessible names when removing visible labels. Show guidance when it
  changes a decision, explains a consequence or helps someone recover.


**First use ends when the user can talk to the agent.** Ask only for missing
prerequisites. Offer providers equally, with no preselection. Configure the
account once on the host and guide other devices through pairing. Return to
the original draft after setup. Leave optional settings at their defaults and
let the next conversation guide personalization. Never send a sample message
on the user's behalf.

**Discover on demand.** For a user-supplied model server, offer model discovery
beside an editable ID. Keep manual entry available when the server has no
catalog. Clear an entered key when the address changes. Distinguish selecting a
connection from successfully running a task. Explain what the privacy switch
covers where the person chooses the destination.

**Name the device by its role.** For local setup, say “on the computer
running Reflexio.” Give the shortest path using the actual control labels.
Mention a platform or client only when the action depends on it. Distinguish
a local browser from a paired device when explaining who can start setup.

**Keep setup in context.** A chat reply can offer an inert setup card.
On selection, inspect the host and show the exact change, existing choice
and a single next action. Use a private control for files and account details.
During work show the current stage and Cancel. Recover a lost response by
checking the same operation. Claim success only after verification. On
a paired phone offer a supported handoff to the host for private input.
Keep these controls available when Settings is removed.

**One decision per intent.** Trace the path from the user's starting
screen to their outcome. Count selections, confirmations and dismissals.
For each extra step, write down what new information it shows or what
decision it changes. Remove steps that only repeat a choice.

- When the user has [already made the choice](design/guidance.md#respect-existing-choices),
  explain any material risk where it matters. Let them continue without
  acknowledging the warning again. If a proposed alternative changes a
  setting, show its scope and leave it unchanged unless they choose it.
- With no valid targets, show the reason or the next setup step. With one
  unambiguous target, open it directly. With several, let the user choose.
  Recheck the target, access and current view after a wait.
- Give each destination one visible control in the current layout. Move it
  when the sidebar closes. Keep former names searchable and accept old
  commands as aliases where they lead to the same result. Show one result
  across Search, the slash picker and buttons in replies for each intent.
  Compare the actual outcome on each device. For example, inspecting the
  server and starting remote desktop on a phone need separate controls.
- A shortcut should call the same operation as the visible control. Keep
  validation, cancellation, draft recovery and permission checks in that
  operation. Avoid creating a separate path with broader permissions.
- The same permission can cover different decisions. Choosing a file can
  put it in a removable draft. Sending it, sharing a folder or starting
  screen control each has its own consequences. Keep a review when the
  user first learns the actual content, scope or recipient there.

- Keep opt-ins for an absent user on the host. Say which already active
  session can continue, what others might hear or control and when it ends.
  In a remote view, show only the actions available to this device for
  the current target. Keep ordinary chat usable when access ends.

- Choose the shortest reliable path for the person doing the work. Reuse
  the same operation across chat and dedicated controls. Keep stopping work,
  declining access and recovering from errors reachable when the model or an
  optional page is unavailable.
- List the empty, ready, busy, restricted and error states before choosing
  controls. Give each task one clear next action. Use a verb that describes
  its effect. Hide irrelevant actions and explain temporary blocks.
- In a source picker, distinguish an available login from a connected source
  and an active selection. If there is nothing to select, show the setup
  step in place of a dropdown containing only **Off**.
- Use Settings for preferences and ongoing controls. Keep activity history
  where users act on it. Show Retry only while recovery is needed.
- Make views usable with sensible defaults. When permission or a download is
  needed, keep the destination visible and explain the next action there.
  Preserve earlier restrictions. Group related behavior into one choice
  expressed in user outcomes. Keep revocation and recovery easy to find.
- Distinguish dictation into a draft from hands-free submission. Before
  listening starts, make clear when speech will be sent. Switching between
  Chat and Companion must never submit a draft or replay a request.
- In hands-free conversation, count recognition time toward the pause
  after speech. Give unfinished phrases longer than complete questions.
  Speak complete sentences as they arrive and discard queued audio when
  the user interrupts.
- Label controls so people know whether they end voice, stop sharing or
  stop work. Acknowledge a stop or correction immediately for the current
  turn. Distinguish “Stopping…” from “Stopped”. Report any changes that
  already took effect and say when the outcome is uncertain.
- Show progress as soon as the user sends a message. Render new text, status
  and actions together, independently of earlier photos and optional widgets.
  When part of the answer is already supported, show it while a tool runs.
  Skip filler and guesses. Replace that draft with one complete answer.
  If live updates stall or fail, refresh the open conversation automatically.
  Preserve unsent text and never resend the request to recover the answer.
- Show where to resolve a blocked request. If the service never recorded a
  message, restore its draft without overwriting newer work or resending
  automatically.
- Group infrequent actions in a labeled menu accessible by touch and keyboard.
  Confirm irreversible changes with the precise target and scope. Offer undo
  when recovery is safe. Distinguish removing a view from deleting its data.
- Separate draft changes from submitted work. Show the final recipient,
  scope and content before sending. Prevent duplicate submissions and show
  confirmed, failed or uncertain outcomes.
- Keep search scope visible. Distinguish an empty library from no matches.
  Ignore stale responses after the query changes. Refresh without clearing
  filters or replacing a useful result with a blank surface.
- Explain what a permission shares, with whom and for how long. Indicate the
  device that owns the permission and how to revoke it. Keep listening,
  screen sharing and delegated work visible and interruptible.
- When confirming a control in another app, show the app, window, question
  and actual choice or edit. Name the action on the button. Distinguish one
  press from the duration of its effect. Put technical details in a disclosure.
- Use a laptop-and-phone icon for Devices so the shortcut stays recognizable
  across connection methods. Opening Devices never starts sharing. Keep the
  current host and connection status visible. Put technical details under
  the host name. Show the matching code beside each device and keep its
  switch in a consistent position. Distinguish an access grant, a last-seen
  timestamp and a live connection. A time update must preserve focus and
  open disclosures.
- Label the device that supplies a result. Show its current OS permission
  separately from the chat sharing choice. Offer one-time access first and
  describe the scope of any remembered choice. Keep revocation visible in
  the same row. Opening the page must never request a personal record.
- Put current grants and their controls beside the device they affect.
  Reserve the connection menu for infrequent actions such as disconnecting.
  When an approved action needs an OS permission, open the missing pane
  and recheck the original scope before continuing. OS access alone never
  authorizes a device, chat or command.
- Start passkey creation with one action. Keep the action busy through system
  approval. If setup stops, leave retry available and offer the browser as
  an explicit alternative. After setup, show the sign-in address and place
  Disconnect under **Manage connection**.
- Keep connection recovery distinct from permission requests. Resume chat
  automatically when the app is active and online. Show progress, allow
  cancellation and offer **Try again** during backoff. Stop automatic recovery
  after repeated crashes or an explicit cancellation. When an action requires a fresh passkey check,
  name the action on its button and explain the check beside it.

For an action that finishes on another device, show the destination and
the last confirmed state while a change is pending. Distinguish a request
from confirmation and from observed delivery. Offer the next action on
the device that can perform it.

For a new one-time alert explicitly requested on this device, use the send
as the user action. Show scheduling progress on the card. Reserve **Scheduled**
for the device receipt. Suppress the review badge during scheduling and
surface failures beside the request. Keep review for other destinations,
ambiguous intent, changes and cancellations.

### Grouped capability rows

Count visible choices consistently across a summary and its list. Search
by the original names too. Open the group to inspect individual records
and return to the group without leaving the drawer. Keep deletion on a
named record. Offer bulk deletion only when the filtered list shows
individual records. On phones, prioritize the name, variant count and
update time. Keep secondary actions available in the drawer.

## Permissions

Keep host-only results separate from shared messages. Fetch plain text on
explicit expansion, clear it on collapse and recheck access on the server.
Show an unavailable state for a stale reference. Never copy its contents
into conversation history, speech, previews or notifications.

Put the host-wide policy in General. Keep resource controls beside their
capability. Show saved exceptions and a searchable list of possible targets.
Keep diagnostic choices in Developer options. When one is active, show it
in the main control so a user can see and change the effective setting.
Show the pending action and its target at
the point of decision, with a single-use approval and a decline action.
Reserve persistent grants for explicit resource choices. Follow the
[Permission Judge contract](permission-judge.md).

For remote control, show the target before the first gesture and keep it
visible during interaction. Separate **Request control** while the agent is
working from **Take control** once it pauses. Enable **Resume** after a live
view arrives and all gestures finish. Closing the view must release held
input without resuming the agent.

For human-only desktop access, match the device code on both ends. Keep
the device grant separate from an active connection. Explain the scope
beside a single host switch. Verify the user on each connection and keep
Disconnect visible.
Name any cancellation in the action label. Never insert frames or keyboard
input into chat, or resend an interrupted request on disconnect.
On an approved device, **Remote desktop** and **Take control** start
passkey verification directly. Show setup while waiting for a device grant.
Offer a manual retry if verification is canceled. Keep **Disconnect** separate from **Resume**.
Distinguish a brief app switch from an explicit disconnect. Hide private
content immediately, discard pending input and stop background polling.
Show time left in the active session near the display name. Show the
remaining pause time alongside the route back from chat and a
separate way to end control. Prefer pinch on touch screens and keep zoom
available to keyboard and screen reader users. This leaves touch-only
users who cannot pinch without a zoom shortcut. Reserve one-finger taps
and drags for the remote desktop so they never trigger a local zoom.
Request more pixels when zooming in. If a slow transfer reduces detail,
retry once when the picture settles. Preserve the zoom, pan and original
input deadline through changes in resolution.
Show one pending tap beside the timer and ignore repeated taps until the
Mac responds. Keep it only in the current view. Beyond three seconds,
allow a tap or double-click for up to eight seconds from capture only
after the host verifies a matching live picture with no intervening
change or input. Never replay a sent gesture or extend key deadlines.
Continue only within the original authorization and timeout. A pause
preference can shorten the remaining time. Keep remote typing masked
unless the user chooses to see upcoming input. Keep the preview through
typing pauses. Split long edits into bounded packets automatically, preserving
their order and the original screen deadline. Clear the preview on submission, focus change or loss of control.
Discard expired unsent input without ending a healthy connection. Require a fresh
host response before showing the sign-in form or accepting input again.
Show **Resume** only when the original lookup has finished. Wait for input
to settle and a fresh view before returning control. Reconnect a lost view
without replaying a gesture. If an input reply is lost, hide the old view,
discard queued edits and check only the receipt for that action. Continue
after confirmed delivery and a fresh picture. Stop and explain when delivery
remains uncertain. Never store the input or image in the receipt.
Show optional Mac account sign-in alongside an enabled remote desktop grant. Show the effect on the physical display before enabling it.
Identify the source in the viewer header. Keep the same touch, keyboard
and Disconnect controls for the local display and Apple Screen Sharing.
Show controls only after the selected display supplies a live image.
Request credentials only inside the isolated sign-in view after passkey
verification. Keep Disconnect available throughout sign-in and control.
Prefill the Mac account and mark the isolated sign-in fields for Password
AutoFill. Require an explicit first submission and opt-in to save. After
passkey verification, try a saved credential once per connection with system
authentication. Offer manual entry and forgetting on cancellation or failure.
Bind saved access to the device, account and current grant. Use only bundled, isolated UI to access device secrets.
Keep the chat page, chat history and model outside that boundary. Never forward the Screen Sharing
password to the remote keyboard or guess which screen has focus.

### Presenting learned information

Show the user's own information first. Omit empty sections and let new
topics appear as the underlying records change. Use the same column for
reading and inline editing. Offer a plain way to add a fact even when
learning is off. Keep sources and less frequent actions beside each fact.
Label hiding and forgetting separately. Explain what survives removal,
offer Undo and preserve a draft if a newer revision prevents saving.
Render personal text as text and build controls with the app's components.

### Desktop engineering guidance

Use one product identity for the OS permission experience. Request a device
permission from the signed app the user opened. For example, run Core Location
inside Reflexio Agent so the prompt, Settings instructions and macOS Location
Services entry agree. Give each process only the entitlements it needs.
Keep profile display choices separate from authorization for chat tools.
Check the signed build on a real device, including denial and recovery.

## Display language

Follow the selected interface language, including controls added after page
load. Preserve user content and source records. When showing a translated
profile description, keep the original available for editing. Show it
immediately while translation is pending or unavailable. A language choice
alone does not authorize sending private content to another service.

## Chat answers

Put the result and the qualification that could change a decision together.
Keep the answer usable when a preview fails or a listener cannot see the screen.
Show a tool's result once. Make optional detail, sources and editing available
where they help. Keep [host-only results](#permissions) behind their disclosure.

For comparisons, align values and units. Prefer short rows on phones.
Keep the verdict above the table, pan wide tables independently of the reply
and keep row names legible while panning. Read cells with audible separation.
Test with the [presentation cases](development.md#evaluate-chat-answers).

## Photo replies

Group consecutive photos in the reading column with equal-size previews.
Keep the first row in view and let vertical gestures scroll the conversation.
Reserve space before loading. Show the whole image when opened, with a short
description, position, source and swipe, button or arrow-key navigation.
Keep captions and attribution beside the image they describe, including
credits beyond the preview limit. Leave images embedded in prose in context.
A failed preview should leave a usable link. For visual identification,
prefer a photo in the first answer. Resolve standalone supported file pages
from published metadata. Use the catalog’s raster thumbnail for vector logos
and diagrams. Keep the original file as a source link. For a collection,
show only a representative image selected by the source. Keep both the
collection and the file credit available.

## Audio replies

When someone asks to hear a sound, make the title and play icon one tap
target. Keep the source available separately. Group playback, progress and
failure feedback with the recording. Start only on an explicit gesture.
Stop the previous clip or reading before playing another. Preserve ordinary
links when inline playback is unavailable. Keep controls out of copied text
and Read aloud.

## Web media in chat

Match the first visible result to what the person wants to see, hear or open.
Use the caption and source to distinguish similar files. Identify meaningful
transformations such as slowed audio. Keep the source accessible without
making the reader visit it to play a supported clip. Use inline controls for
video, preserve the space for the conversation and stop playback when the
reader leaves. For documents, show the format, source and descriptive title
in one link. Avoid loading a document or running a publisher's player in chat.
If a preview fails, leave the source and allow a retry.

## Personal interfaces

Show a completed interactive document directly in the conversation. Wait
for the full reply before running scripts. Use the available width, fit the
first view above the composer, and let longer content grow with the chat.
Keep controls steady during interaction. Leave readers who have scrolled
up in place. Put source and save actions below the interface.

On phones, let inline rich replies use their full height. A swipe over a
card should scroll the conversation in either direction. Keep horizontal
scrolling local to wide content. Open a tall final card at its heading
and let **Jump to latest** reach the end of the reply.

Use the same sandbox in chat and when reopening a saved page. Keep the
page name, Close, management menu and permission prompts outside the
generated document. Make the primary action **Keep** after preview, and
put Improve, sharing and removal under **…**. Keep drafts intact when a
page requests help. Support the active theme, keyboard dismissal and
touch targets at phone width. Show saved pages in search and the existing
sidebar. Avoid a separate destination for each kind of generated page.

## Verification

Follow the [live testing guide](development.md#live-testing). Check the same
task by pointer, touch and keyboard, at narrow and wide widths, in light and
dark themes. Verify accessible names, focus, contrast, enlarged text, long
translations and reduced motion. Exercise dismissal, failure and recovery.
Check zero, one and multiple targets, missing pages, stale responses and
unsaved work. Verify what changed and that nothing else was sent or saved.

## Linked documents

Open the same Notes editor from chat and Dashboard. Keep source chat and
history accessible without replacing the draft. Show suggestions quietly
near the composer. Let people inspect the destination, files and editable
text before saving, dismiss a suggestion, and undo a safe update.

Start drafts and review suggestions on the same writing surface used for
saved notes. Autosave titles and content in place, skipping blank new
notes. Finish pending writes before switching notes. Keep failed edits
visible with a way to retry. Ask before writing a recovered draft to a
different folder. Keep proposed changes separate from saved text until accepted.
Returning to chat leaves the suggestion pending. Keep file
naming out of the writing flow. Translate pasted formatting into portable
Markdown before rendering it. Anchor editing actions above the visible
keyboard and keep the selection when a picker opens. Hide the toolbar when
the keyboard is dismissed.

Pair each insert action with a recognizable icon and a visible label.
Group media pickers above formatting actions. When file access is off,
hide the whole media row, including its divider.

Keep linked notes below the composer on one line. Give a pending review
priority, then the most recently linked topic, then the session summary.
Truncate only the visible label. Keep the full name accessible and use
**+N** for additional notes, with full titles in the chooser. Keep history
within the same row. When a link opens a note from chat, offer **Back to
chat** through the normal save checks. Restore the draft, reading position
and link focus. Notes opened in Files keep their library navigation.

In note previews, keep words intact and scroll wide tables locally. Drag a
header divider or use its arrow keys to adjust column widths. Double-click
or press Enter to restore automatic sizing. Keep these adjustments out of
the Markdown. Show related notes as readable titles that open the note.
Use a separate plus control to insert a link into the draft.

## Personal interfaces

Keep the common route short. Offer a temporary view for a single question
and a saved interface for repeated work. Support direct editing when it is
faster. Use existing operations for the same records across presentations.
Show which account, target and consequence an action has in trusted controls
outside embedded content. Preserve drafts when setup interrupts a request.
