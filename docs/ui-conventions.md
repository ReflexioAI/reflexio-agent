# Reflexio UI conventions

Use this document and the shared rules in [chat.css](../src/reflexio_agent/interfaces/assets/chat.css)
when adding or improving an interface. Change the convention alongside the
shared CSS or markup that implements it. Apply the updated pattern wherever it
fits the same interaction.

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
cancel and finish actions. Keep file selection in Search and visible on touch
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

Organize destinations by what the user wants to change. Keep the current
destination visible and use its sidebar label as the accessible name of the
pane. Follow the introduction with the first group of controls. Give related items a shared card, with the setting's name
and description on the left and its control or action on the right.

| Element | Reflexio pattern |
| --- | --- |
| Navigation | Group destinations under short, sentence-case labels. Use one small line icon and a text label per destination. Mark the active destination with a filled background and `aria-current="page"`. Keep **Back to chat** above the destinations. On narrow screens, use a horizontally scrollable strip in the same order. |
| Page | Use `.settings-pane` for a single scroll area and `.settings-content` for the [shared page width](#page-width). Keep detailed guidance alongside the setting it explains. |
| Card | Use `.settings-card` for one group of related content on the page surface. Add `.settings-group` for divided rows and a `.settings-group-heading` when a title or description helps distinguish the group. A group of self-explanatory settings can start with its first row. |
| Item | Use `.settings-row` for a short label with an optional hint below it. Align the control to the trailing edge. Use `.settings-choice` for aligned selects and `.settings-inline` when a select and its action belong together, such as voice preview. Use `.settings-action-row` for a trailing action that may need to wrap. |
| Controls | Use a native select for a longer or variable choice, labeled radio buttons for a few stable choices, and a `.settings-switch` for an immediate on/off preference. Use a compact button for an action and reserve the primary fill for the main action in a flow. |
| Icons and status | Use icons to identify destinations, communicate a meaningful status, or represent a familiar compact action. Keep decorative icons out of the accessible name. Give icon-only buttons a visible tooltip and accessible name. Put help beside its setting and use `.settings-status` for feedback. |
| Status | Use `.status-badge` for a state that the host reports. It is green when the state is ready. Add `.attention` for a state that blocks a task, such as a denied permission. Add `.neutral` for a state that is unknown or not yet requested. |
| Platform | Show a page or row only when the host or client can perform it, such as Accessibility on a Mac host. Use the platform's own names for keys and stores, such as Super and keyring on Linux. When a missing system component blocks a choice, disable it, mark it in the label, and say how to install it. |
| Permissions | Use **Permissions** across platforms. When access depends on which app launched the service, show that app alongside the permission and include it in the action’s accessible name. Show one action per row. Use **Request access** for denied or unrequested access and **Open settings** for granted access. When the OS cannot report a decision, keep the status explicit. Preserve keyboard focus on the row when the action changes. Place the refresh icon and label above the list at the trailing edge without a separate card. |
| Lists and forms | Align repeated accounts, devices, permissions, and shortcuts in rows. Stack labels above long fields and place the save or connection button after them. Keep required setup steps visible in reading order. |

Use Reflexio’s theme tokens for surfaces, text, borders, and focus. Leave 12 px
between cards and use the shared card padding and row dividers. Reserve the
strongest text for the page title, use medium weight for item names, and use
smaller secondary text for descriptions.

## Search

Open the shared search dialog with the current page’s filter selected. Resolve
the filter each time the dialog opens. Fall back to All when the page has no
available filter. Keep the query when switching filters. Leave `/` available
for text entry, chat commands and dialog controls.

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
then three view pills, with Filter and Search aligned to the trailing edge.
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

Place **⊕ Add task** before the view buttons. Open a compact dialog for
creation. In List, edit an existing task in its row, with the title and description
above a wrapping toolbar of detail controls. Commit only on Save. Cancel
and Escape discard the draft. Keep filter categories, grouping and sorting
on the first menu level. Pair labels with outline icons and open a second
panel on hover, click or Right Arrow. Use a back button on narrow screens.
Hide completed tasks by default. Match the SVG dimensions and hit areas of
Save and Cancel. Indicate keyboard focus with a subtle fill and reserve
focus outlines for forced-color mode. Start with a single focused text field,
close and dictation controls, then a row of labeled icons revealing manual
fields. Manual choices override inferred values. Use **All**, **Today** and
**Upcoming** as mutually exclusive views with filter and scoped search
actions on the right. Omit progress counts and repeated date headings. Keep the file location in Settings → Tasks.

Give each task a leading completion checkbox and a separate title button
that opens its editor. Align the checkbox and horizontal three-dot button
with the first title line. Reveal the menu on row hover or keyboard focus
without shifting the text. Keep it visible on touchscreens. Let titles wrap and clamp muted previews to
one line on desktop and up to three lines at 700px and below. Match the sidebar item size for titles and use 13px at default
zoom for descriptions. Precede dates with a calendar and follow repeating
dates with a repeat icon. Use the theme accent text color for dates and the
danger color for overdue days. Keep agent status below the preview. Keep
secondary metadata and links to chats and runs in the row
popover. Align each menu label with an 18px outline icon. Hide decorative
icons from assistive technology. Place Delete last, below a divider, using
the same red for the icon and label as in the conversation menu.
Show the complete description in the editor.

Use **Suggested** for proposed work and **Today** for the day plan. Show
the relevant action only in its view. Use text-sized buttons for suggestion
decisions and scope square icon styles to the inline editor. Keep task
questions and result previews to one row. Put evidence, responses, history
and child tasks in **Task activity**. Keep AI changes reviewable and make
delegation explicit. Pause background list updates during edits, dialogs
and menu interaction. Keep modal dialogs outside the page visibility class.

Keep additional schedules inside Calendar. Preserve the task identity and
give drag actions a keyboard and touch alternative. Show existing and
proposed times together when moving work. Separate occupied time from
editable blocks and leave unscheduled work visible. Put exceptions and
recommendations in Today. A suggestion must leave the decision to apply,
delegate or accept clearly visible.

Selecting Tasks again or pressing Cmd+R, Ctrl+R or F5 refreshes the list.
In Settings → Devices, show the [current connection](images/workspace-phone.png)
on paired clients and [approval controls](images/workspace-host.png) on the host.
Identify connections by matching codes, even for clients with identical names.
Show [Tasks on a paired device](images/paired-tasks.png) even when sharing is off.
Explain [where to enable access](images/paired-tasks-off.png) on the computer running the service.
Protect unsaved editor changes. Escape dismisses the topmost menu or
dialog first and returns to chat from the list.

For several related links beneath the composer, use one labeled button with
a count and a keyboard-accessible popover. Hide it when no active items
remain and reset its contents when switching conversations.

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

Start microphone or window sharing only after an explicit choice. Keep a
visible status and an accessible stop control for each active input. During
voice-only use, let a single floating icon show the current state and stop
listening. Give it an accessible name, a keyboard exit and reduced-motion
styling. Restore the panel for decisions, errors or a shared preview. Show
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
