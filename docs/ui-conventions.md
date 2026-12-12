# Reflexio UI conventions

Use this document and the shared rules in [chat.css](../src/reflexio_agent/interfaces/assets/chat.css)
when adding or improving an interface. Propose changes to a shared pattern
here alongside the shared CSS or markup that implements it. A pull request
with a desktop and narrow screenshot gives reviewers a concrete example to
evaluate. Apply the updated pattern wherever it fits the same interaction.

## Settings

The Orca Voice reference illustrates a compact settings hierarchy. A short
page introduction leads into groups of related controls. Labels and brief
descriptions align on the left. Controls and actions align on the right.
A single outline groups the rows, and light dividers distinguish settings
within the group. Long forms and lists get the space their content needs.

| Element | Reflexio pattern |
| --- | --- |
| Page | Use `.settings-content` for a single column with a page title, an optional short lead, and groups in reading order. The shared column is up to 720 px wide. |
| Group | Use `.settings-card` for an outline and `.settings-group` for divided rows. Add a `.settings-group-heading` when the group needs a title or an explanation. |
| Choice | Use `.settings-choice` with the label and hint on the left and a native select on the right. Put a select and its action, such as voice preview, together in `.settings-inline`. Give them room to reflow on narrow screens. |
| Toggle | Use `.settings-row` and `.settings-switch` for a setting that turns on or off immediately. Place its description with its label. |
| List | Use a common group outline with a divider between repeated accounts, devices, permissions, or shortcuts. Align each row’s name and status or action. |
| Form | Stack labels over controls when editing long text, paths, or several related fields. Put the save or connection action after those fields. |
| Feedback | Keep help beside the setting it explains and use `.settings-status` for a save, error, or progress message. Use an accessible live status where the content updates in place. |

Use the existing theme tokens for surfaces, text, borders, and focus. The
compact defaults use 12 px between groups, 14 px of horizontal panel padding,
and 10 px of vertical row padding. Use plain secondary text for descriptions.
Keep notices and larger actions for states that require attention.

Align page titles and leads with the outside of the groups. Use one
`.settings-card` inset for group headings, summaries, row labels and hints.
Align trailing actions with the right edge of the rows. Scope toolbar spacing
to the page header so nested headers keep the same inset as their rows,
including with a collapsed sidebar and on narrow screens.

Use `.settings-choices` on a group of related selectors. Its rows share a
column sized for the widest option, including rows added after page load.
Give control values regular weight even inside a heavier label. Check both
edges, height, font and padding across rows. Stack the group together when
the remaining label column would split names or URLs into short fragments.

## Interaction and verification

- Associate every input with a visible label. Link meaningful hints with
  `aria-describedby` and preserve keyboard focus when a setting changes.
- Preserve the control semantics when changing a page’s layout. Use a select
  for a single choice, a switch for an immediate on/off preference, and a
  button for an action.
- Keep labels and controls on one line when space allows. Allow text to wrap
  and multi-control groups to stack before controls clip or overflow.
- Use [locale catalogs](development.md#interface-locales) for app copy.
  Check long translated labels and the Chinese, Japanese, and Korean fonts.
- Verify at a desktop width and around 390 px. Check keyboard navigation,
  focus visibility, light and dark themes, and any pending or disabled state
  the change touches.

## Task lists and conversation links

Give each task a leading completion checkbox and a separate title button
that opens its editor. Keep the description to two lines in lists and show
the complete text in the editor. Wrap dates, repeat rules, progress and
tags below the preview. Keep the source chat action separate from editing.

For several related links beneath the composer, use one labeled button with
a count and a keyboard-accessible popover. Hide it when no active items
remain and reset its contents when switching conversations.
