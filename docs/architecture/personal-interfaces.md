# Personal interfaces

One task or note can support many representations. Keep the record in its
original store. Give chat enough information to use it when every optional
view is gone. A page owns presentation and small preferences. It never owns
the user's only copy of a task, note or memory.

## Views

The example boards group tasks by completion and notes by folder. Both have
a filter and layout selector. Open them from Packages. The host asks before
sharing records with a page, before completing a task and before opening a
listed note. Notes return to the original editor with the current vault
scope. Check the source record after accepting a change. A denied operation
must leave the record intact.

A page runs in the existing script sandbox. Use the host bridge for record
requests and local view preferences. The host can share an installed page
with paired clients for that installation and release. Updating, rolling back
or reinstalling requires a fresh grant even when the page looks identical.
Package management stays on the host. Close an already visible
page to discard its rendered copy. Removing it leaves task and note data in
place.

## Beyond the chat window

The weather example composes a forecast skill and workflow with the host's
existing weather connector and card. An optional iPhone build adds a
WidgetKit snapshot. The person chooses the forecast, sees its text in a
native confirmation and can save or clear it. Only text and a timestamp go
to the app group. A timeline entry replaces the content after six hours.
The snapshot does not poll the host. Native extensions are built and signed
with the application. A downloaded page cannot install native code.

Follow [iPhone build instructions](../../ios/README.md) and the
[UI conventions](../ui-conventions.md). Keep view-specific affordances out
of the shared navigation until multiple uses demonstrate a need.
