# Capability packages

Use the smallest thing that works. Start with a conversation, a temporary
script or an interactive reply. Save a component for repeated work when the
owner wants it. Bundle components only when they need to travel together.

A package is a reviewed release of ordinary components. It has no installer
script, account, background service or permission grant. A developer can
keep the source and examples in a separate repository. The examples in
this checkout stay outside the wheel.

## Try a release

In a disposable host profile, run the following from the checkout.

```sh
export REFLEXIO_HOME="$(mktemp -d)"
uv run python examples/capabilities/build.py "$REFLEXIO_HOME/gallery"
uv run reflexio-agent package inspect "$REFLEXIO_HOME/gallery/weather-walk.json"
```

Read the whole release. Confirm the digest against a source you trust.
Substitute that value for DIGEST below. Each command reopens the profile.

```sh
uv run reflexio-agent package install "$REFLEXIO_HOME/gallery/weather-walk.json" --digest DIGEST
uv run reflexio-agent package list
uv run reflexio-agent package disable weather-walk --digest DIGEST
uv run reflexio-agent package enable weather-walk --digest DIGEST
uv run reflexio-agent package remove weather-walk --digest DIGEST
```

To browse the examples in chat, open `/packages` on the host. Choose
**Import catalog**, select the generated catalog and enter the printed digest. The list shows eligible releases and installed
copies. Inspect third-party content before accepting a catalog. Installing
a skill changes what the assistant may read in future conversations.

## Format 1

A UTF-8 JSON file under 900 KB carries a name, positive integer revision,
author, purpose and one or more parts. The author field is descriptive.
A release may require other installed packages by name and minimum revision.
A replacement must name the installed release's digest as its parent and
increase the revision. Format changes that the host cannot interpret fail
closed. Port the original intent and acceptance cases to a supported format
when architecture changes.

```json
{
  "format": 1,
  "name": "swedish",
  "revision": 1,
  "author": "Example translator",
  "purpose": "Translate the Open button.",
  "parts": {
    "language": {"tag": "sv", "label": "Svenska", "messages": {"Open": "Öppna"}}
  }
}
```

| Part | Where it runs and what persists |
| --- | --- |
| subagents | A role in the ordinary specialist library. Keep personal lessons out of the release. |
| adapter | An optional versioned runtime choice for a packaged role. It cannot introduce commands, permissions or credentials. |
| skills | A named SKILL.md in skills. Standing rules are rejected. |
| workflows | The ordinary workflow reader parses a JSON string of steps. |
| language | Overrides for interface messages with matching placeholders. Unchanged factory translations remain available. Reload the page after a change. English remains available. |
| page | A sandboxed personal interface. The host mediates record access. |
| retriever | An explicit isolated memory query with integer references. |

The host serializes changes, checks the active dependency set and compares
component bytes with the last installed copy. A conflict preserves the user's
edit and stops the operation. Back it up and reconcile before retrying.
A failed state write attempts to restore changed component files. A hard
process interruption may require manual reconciliation using component
history. A disabled package stays disabled across an upgrade. Dependency
cycles are rejected. A catalog update checks both the selected release and
the installed digest again at confirmation. Each browser approval also identifies
the installation. Removing and reinstalling the same release cancels pending
changes. Rollback shows the destination revision and checks
both digests under the change lock. Use `package rollback NAME --digest CURRENT
--previous DESTINATION` with both values from `package list`. A revoked
destination cannot be restored.

Disabling removes the active skill and workflow files and hides package
pages, translations and retrievers. Removing drops the installation record,
including its rollback copy. Component history, the imported catalog, local
preferences, user records, schedules and separate credentials survive.
Downloaded files remain where the owner saved them. Factory pages have a
[separate lifecycle](../workspace.md#optional-pages).

See [review and exchange](community-network.md) and [views](personal-interfaces.md).
