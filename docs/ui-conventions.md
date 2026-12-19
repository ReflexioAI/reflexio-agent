# Reflexio UI conventions

[Layout](#page-width) · [Settings](#settings) · [Verification](#interaction-and-verification) · [Notes and Tasks](#notes-and-tasks) · [Companion](#floating-chat)

Use the shared [styles](../src/reflexio_agent/interfaces/assets/chat.css)
and update this guide when a reusable interaction changes. Keep product
walkthroughs in the [user guides](../README.md#guides).

## Page width

Center the content column in the available main pane after the sidebar takes
its space. Use the shared width rule in `assets/chat.css` for desktop and web.
The column grows to 1120 px with a minimum gutter of 16 px per side, reduced
to 12 px at viewport widths of 700 px or less.

Use `.settings-content` for Settings, Tasks and Notes, and `.dashboard-content`
for Dashboard and session notes. Chat messages, activity, previews and
approvals share the same outer width. Center the composer in the chat pane
with a maximum width of 656 px and the same minimum gutters in new and
active chats. Keep page headings and actions inside
the column. Let wide tables and boards scroll within it. Dialogs, drawers and
individual controls can use their own sizes.

Check that switching Tasks between List, Calendar and Board keeps both edges
fixed. Compare pages with the sidebar open and closed, on a wide desktop and
a phone. Check that the page itself never scrolls horizontally.

## Cards and overlays

Keep the page visually continuous in both themes. Group related content with
spacing first. Give a self-contained item such as an email draft or a set of
preferences one outline. Separate rows inside it with inset dividers. Avoid
stacking outlined boxes inside one another.

- Use the shared card rule in `assets/chat.css` for in-flow groups. Cards match
  `--surface-page` through `--surface-card`, with a 1 px `--border-subtle`,
  `--radius-card` (14 px) and no shadow. Use `--divider` for internal rules.
- Keep short code or command areas legible with `--surface-inset`. Use
  `--surface-hover` for feedback and `--surface-selected` for persistent choices.
  Keep field outlines, primary actions, warnings and keyboard cues distinct.
- Floating menus use an opaque `--surface-elevated`, `--border-default` and
  `--shadow-overlay`. Document dialogs can keep the page color over a backdrop.
  Sticky controls must match the surface they cover and hide text underneath.

Native controls inherit `color-scheme` from the root. A local `light dark` declaration
can switch the field and picker to the system theme while text keeps the app theme.
Test each explicit theme against the opposite system appearance.

Check light and dark themes at phone and desktop widths. Verify that internal
rules are quieter than outer edges, controls remain identifiable and menus
are legible over text.

## Page headings

Start each Settings page and Dashboard collection with a `.page-intro` that
contains one `h1` matching the sidebar item. Add a short description when
it explains scope or a consequence that the heading and controls leave out. Keep these in the scrolling content. Put Dashboard
actions alongside the introduction when space allows. Omit breadcrumb bars.

See Settings on [desktop](images/settings-header.png) and [mobile](images/settings-header-narrow.png)
and Dashboard on [desktop](images/tools-header.png) and [mobile](images/tools-header-narrow.png).

## Sidebar sections

Use `.sidebar-heading` for section names in chat, Dashboard, and Settings.
Use short, sentence-case text such as **Sessions** or **Agent knowledge**.
Match the font size of the items in the section. Use the shared muted color
in both themes and reserve icons for items.
Use an `h2` for a static group. For collapsible groups, apply the same class to
the native `summary` inside `details`. Keep the label free of arrows and icons
while preserving hover, focus, and keyboard controls.

In chat, use one collapsible **Sessions** group. Show all pinned chats first,
then up to ten unpinned chats. Keep each set in recent activity order. Use one
leading icon per chat. A filled pin replaces the chat bubble and unpins on
click. Keep titles aligned and **View all** below the list. The native phone
layout omits chat bubbles and keeps its pin at the end of the row.

See the [desktop sidebar](images/sidebar-headings.png) and the
[narrow sidebar](images/sidebar-headings-narrow.png).

## Chat composer

Start with a single growing text field. Show the microphone while idle, Send
with a draft or attachment, and Stop during a reply. Recording has its own
cancel and finish actions. In the iPhone app, reserve the same 44-point mic
slot for on-device dictation when web recording is unavailable. Show a
waveform inside the composer while recording. Finish on a pause or checkmark and insert only into
the unchanged draft. Leave sending to the user. Keep file selection in Search and visible on touch
devices. Reveal local agent details and reply actions on hover and keyboard
focus. Keep remote host identity and active playback controls visible.

Keep model configuration in AI providers, agent details and `/model`. Show
the scope and destination before saving. Show a short confirmation with Undo
below the composer or the setting that changed.

## iPhone chat

Keep phone-specific styles in [Phone.css](../ios/Reflexio/Phone.css).
Use at least 44 × 44 pt for touch controls. Keep the composer at the bottom
and keep the native file action accessible. Keep the empty greeting centered
and the sidebar’s New chat action reachable without scrolling the history.
See the [chat](images/iphone-chat.png) and [sidebar](images/iphone-sidebar.png).

## Settings

- Map valid combinations before adding a setting. Use a single choice for
  linked states, such as Off, Nearby city, or City and weather. Preserve
  existing preferences and separate consent for sharing or permissions.
- Hide dependent rows while their parent is off. Keep shared values editable
  while any consumer needs them. For example, the quiet hours end time also
  schedules the morning brief. Keep schedule management available independently.
- Reuse the action area as state changes. Show Save for an actual edit,
  preserve drafts on errors and move destructive actions under Manage.
  When several providers share one action, offer a picker and one button.
- Omit hints that repeat a label or the selected value. Explain costs,
  privacy, prerequisites and recovery once where the choice is made.
  Test empty, configured, changed, reverted and failed states.


| Decision | Pattern |
| --- | --- |
| Navigation | Keep **Back to chat** above destinations. Pair each label with one icon. Mark the active link with `aria-current="page"`. Preserve order on narrow screens. |
| Layout | Give `.settings-pane` a single scroll area. Use `.settings-content` for width, `.settings-card` for related settings and `.settings-group` for divided rows. |
| Inputs | Align controls at the end of `.settings-row`. Use `.settings-switch` for immediate changes, radios for a few fixed choices and a native select for longer lists. |
| Actions | Stack labels above long fields. Allow trailing actions to wrap. Icon buttons need accessible names and tooltips. Use `.settings-status` for feedback. |
| State | Use `.status-badge` for ready, `.attention` for blocked and `.neutral` for unknown or unrequested. Include text with color. |
| Platform | Hide unsupported destinations. Explain how to install missing dependencies. Use the platform’s names for keys and credential stores. |
| Permissions | Name the responsible app in the label and accessible action. Offer **Request access** or **Open settings** according to state. For Local Network, show **Managed by macOS** and **Open settings** because the grant is unknown. Keep focus when the action changes. |

## Search

Open the shared search dialog with the current page’s filter selected. Resolve
the filter each time the dialog opens. Fall back to All when the page has no
available filter. Keep the query when switching filters. Leave `/` available
for text entry, chat commands and dialog controls.

### Chat approvals

For repeatable access, name the resource and what the provider receives.
Offer the current session first, then all sessions, then **Decline**. Keep
the exact request inspectable and provide a way to revoke saved access in
Settings. A read approval never authorizes a send or edit. See Gmail on
[desktop](images/gmail-approval.png) and [narrow screens](images/gmail-approval-narrow.png).

### Device permissions

On a passkey host, show **Create passkey** before registration. Open the
system sheet directly when supported. Disable the action and show progress
while it runs. If it closes without finishing, keep retry available and let
the user explicitly choose **Use browser**. Never open a tab on cancellation.
After registration
show remembered devices with a matching label, last connection time and
Disconnect. The label identifies the device and never authorizes it. Do not
ask an authenticated owner to match a code or request workspace access.
Computer Use remains subject to the host's explicit policy and OS permissions.

For legacy pairing, offer Computer Use separately on eligible HTTPS workspace connections.
Confirm the matching code and explain the scope before granting access.
Show the current grant on the paired device. Keep revocation immediate.
Display unlock waits in the existing chat activity status with Stop available.

## Refresh controls

Use the shared icon-only refresh button with a localized accessible name and
tooltip. Spin the icon during a manual request and ignore repeat clicks until
it settles. With reduced motion, dim the icon without rotating it. Keep the
current content visible during refresh. Show errors and actionable guidance.
A successful refresh needs no confirmation message.

## Interaction and verification

- Associate every input with a visible label. Link meaningful hints with
  `aria-describedby` and give feedback an accessible live status when it
  changes in place.
- Preserve keyboard focus when a setting changes. Keep focus visible within
  scrollable navigation and content. Returning to chat restores focus to the
  control that opened Settings.
- Let labels wrap and multi-control groups stack before controls clip or
  overflow. Keep desktop-only destinations out of navigation when unavailable.
- Use [locale catalogs](development.md#interface-locales) for app copy.
  Check long translated labels and the Chinese, Japanese, and Korean fonts.
- Verify at a desktop width and around 390 px. Check keyboard navigation,
  focus visibility, light and dark themes, and any pending or disabled state
  the change touches. Include desktop and narrow screenshots in the review.

## Notes and Tasks

Use [`.library-toolbar`](images/notes-toolbar.png) beneath the title. Place the coral create action first,
then the scope filters, with Filter and Search aligned to the trailing edge.
On narrow screens the actions stay together above the views. Keep search and
filters collapsed until requested and indicate active filters. Open existing notes as formatted, editable documents.
Keep a single [**⋯** button](images/notes-reader.png) in the upper right. Put source editing, file actions,
task capture and Close in this menu. Show the path and confirmation action
only during creation or renaming. Let the document scroll past related notes.
Preserve heading and list syntax when editing text and keep checkboxes interactive.
Use the Markdown source view for constructs that cannot be mapped safely.
Opening a note alone must leave the original bytes intact. Reveal the note’s
**⋯** menu on hover and keyboard focus and keep it visible on touchscreens.
Hide **Rename or move** for session-linked notes. Confirm row deletions with
the full relative path and check the revision shown in the list.

| Notes | Desktop | Narrow |
| --- | --- | --- |
| Editor | [Light](images/notes-editor-1280.png) | [Dark](images/notes-editor-390.png) |
| Row actions | [Light](images/notes-menu-1280.png) | [Dark](images/notes-menu-390.png) |

## Task lists and conversation links

Place the layout selector beside the page heading. Keep layout independent of
scope, filters and sorting. Hide it while reviewing suggestions. Keep **List**
as the initial layout and remember the client’s choice. In compact layouts
use icons with accessible names. Let a board scroll horizontally within the
page and keep a calendar seven days wide with a selected-day agenda. Use the
task dialog for editing in constrained cells and cards. Provide a keyboard
and touch alternative for every drag action.

| Layout | Desktop | Narrow |
| --- | --- | --- |
| Calendar | [Light](images/task-calendar.png) | [Dark](images/task-calendar390.png) |
| Board | [Light](images/task-board.png) | [Dark](images/task-board390.png) |

| Situation | Interaction |
| --- | --- |
| Creating or editing | Open a compact creation dialog. Edit existing List items inline. Keep the complete description in the editor. Pause refresh during edits, dialogs and menu interaction. |
| Filtering | Keep filter categories, grouping and sorting on the first level. Open choices on hover, click or keyboard activation. Escape closes the topmost panel first. |
| Task rows | Show one description line, deadline, recurrence and agent status. Keep secondary metadata and links under **⋯**. Put Delete last below a divider. |
| Planning | Show current and proposed times together. Distinguish busy time from editable blocks. Keep unscheduled tasks visible. |
| Delegation | Keep proposals reviewable and ownership explicit. Show evidence, questions, responses, children and history in **Task activity**. |
| Conversation links | Use one button with a count and an accessible popover. Reset it on session change. Hide it when empty. |


Selecting Tasks again or pressing Cmd+R, Ctrl+R or F5 refreshes the list.
On the host, keep the avatar and place the laptop-and-phone Devices shortcut immediately before
Dashboard in the sidebar footer. Open Devices without enabling sharing.
On iPhone, offer **Connect with passkey** for an owner host. For legacy pairing, offer **Scan QR code**. Keep the matching number
read-only and require confirmation. Return to scanning for a new invitation.
Keep Add, Dictate, Send, Stop and recording controls centered on 36-point
circles with 44-point touch targets. Use soft neutral circles for Add and
Dictate. Keep Send blue and switch to a high-contrast neutral circle with
a square for Stop so the change is visible in the same position.

In Settings → Devices, show the [current connection](images/workspace-phone.png)
on paired clients and [approval controls](images/workspace-host.png) on the host.
Identify connections by matching codes, even for clients with identical names.

## Delegated activity and saved roles

Update one Activity row per assignment as its status changes. Keep the assignment
ID stable across updates and show the saved name when present. In a role drawer,
replace management actions with Save and Cancel during editing. Keep edits visible
on a conflict and reload the current row after a successful change.
Confirm before discarding a modified draft. Group retirement, restoration and deletion under **Manage specialist**.

Show automatic specialist changes in the same compact notice as learned skills. Offer **Undo** on the notice and keep manual editing and deletion in Dashboard.

### Live work in chat

Use one compact thumbnail above the composer. Label it with the app and latest
action, and pair the status dot with text. Enlarge in a keyboard-dismissible
read-only dialog that follows the same image. Keep approvals in the chat flow.
For an isolated browser verification request, offer **Take control** only in
the initiating paired client. Show the site and require an explicit **Resume**
before returning control. Closing the view leaves the request pending.
Keep ordinary previews read-only and site approvals on the host.
Clear the viewer on handoff, session change, backgrounding or turn end.
Never add a preview for each step to the conversation history.

For Mac app access, show the requested operation and explain what the AI
provider can receive. Offer the current session first, all sessions second
and **Decline** last. Mirror all-session access in **Settings → Computer Use**.
Keep preview preferences separate from access decisions. Use the same choices
in Companion and full chat.

## Optional pages

Give a page a single entry point. Keep the navigation button, markup, page styles
and event bindings together. Removing it must leave no dead links, search results
or keyboard shortcuts. Keep shared controls in chat, including session search,
connection recovery and native device actions. Test the smallest layout with
all optional pages absent. Show the scope and data consequences before a host
change. A suggested action in a transcript always needs a separate user action.

### File editors

Keep filenames, search results and file contents in the original language.
Show save progress next to the editor. Wait for changes to save on close.
On a revision conflict keep the draft available to copy and require an explicit
discard. Confirm deletion with the file path. On narrow screens let editor
controls wrap and reserve the remaining height for the document.

## Editable proposals

Keep the explanation in the assistant reply and render a typed proposal below
it. Use native labeled fields, a compact toolbar with accessible icon names,
and a visible status. Preserve edits during transcript updates. Show only
applicable actions. Confirm the exact edited content before external delivery,
then lock the submitted proposal and show its outcome. See [Gmail](gmail.md).

## Floating chat

Keep one active chat when switching between compact and full views. Preserve
the draft, attachments, pending approvals and Stop. Keep a draggable title
region clear of the Mac window controls. Preview a selection before sending.
Draw guidance relative to the displayed image so it stays aligned on resize.

### Live input in Companion

The sidebar Companion action starts voice control directly in the current
chat. Keep the optional typing and screen-sharing panel in Search as
**Floating chat**. A draft or attachment must survive a blocked launch.
Center the waveform below the chat header and above the scrolling transcript
in full and floating chat. Leave the transcript, approval controls and message
box readable and clickable. Keep the waveform free of text. Use the theme’s
ink color for microphone input and its gold accent for actual reply playback.
Show a stationary neutral line during silence and work. Keep listening while
transcribing. Show pause bars only when microphone input is suspended.
Announce the speaker and state to screen readers. Respect
reduced motion and keep the microphone level on device. See
[Reflexio speaking on desktop](images/companion-desktop.png) and
[user input at a narrow width](images/companion-narrow.png).

Start microphone or window sharing only after an explicit choice. Give the
waveform an accessible stop action and keyboard exit. Focusing the message
box switches to typing in the same chat. Stop both directions of audio and
discard unfinished speech. Keep an explicit window share in its panel.
Pause and discard unfinished microphone input while a dialog, approval or
agent switcher is open. Resume when all blockers close. Restoring focus
after a dialog should preserve voice mode. Keep the waveform active after
recoverable transcription, task and playback failures. Surface the error
in chat and wait for a new utterance. Never replay a failed command.
Keep model screenshots in the background during voice control so the
panel cannot take focus from the app receiving input. Move the floating
panel aside when a new target fits next to it. Respect subsequent manual
positioning. Show
the selected window title and a preview. Clear stale previews and markers
on interruption. Keep partial speech separate from the editable draft.
An on-screen guide must ignore clicks and never grant permission to act.

For a spoken task that stays active across turns, prefix the listening and
working status with its name. Keep the exit action available. Never queue a
spoken send command while a previous edit is running.

## Dictation across surfaces

Keep provisional captions separate from the editable draft. Only the final
transcript can update it. Cancelling leaves earlier input and attachments
intact. A shortcut with an existing draft, screenshot or other app as its
destination always stops for review. Learning a preferred spelling requires
an explicit choice. Keep the microphone available next to an existing draft.

### Apple app identity

In General settings, place a collapsed About section below the normal controls.
Show the native client name, release, build and short Git revision. Use the
installed bundle as the source, even when another machine serves the chat.
Keep the same information accessible before pairing on the phone.

### Mac updates

Show transferred bytes and a determinate progress bar during network transfers.
Use a separate indeterminate state for preparation and verification. Closing
the panel leaves the transfer running. A background completion must not take
focus or restart a running app. Offer **Later** and **Restart Now**, with the
safe choice focused. Keep the prepared update available after a busy response.
