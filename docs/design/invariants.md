# Invariants

[Design guide](../design.md) · [Definitions](definitions.md) · [Principles](principles.md) · [Derived guidance](guidance.md)

Each guarantee needs a check at the point that can enforce it. Test what
happens when the check fails, including after a wait or restart.

## Actions and permissions

| Boundary | What must hold |
| --- | --- |
| Authority | Only the owner can expand grants. Retrieval, learning, delegation and restoration confer no extra permissions. Explicit blocks win. Check the resolved operation against the user's request and recheck the target and authority after waits. |
| Observation | Observe only what an active request or authorized watch needs. A screen change or unsent draft cannot grant authority or establish a new goal. Wait for clear intent before acting or disclosing information. |
| Current intent | Honor accepted stops and corrections at the last point where the effect can still be prevented, even after a tool starts or an approval arrives late. |
| External effects | If an action may have reached its destination, verify the outcome before retrying or applying a conflicting change. If verification fails, withhold both and report uncertainty. Cancellation cannot recall a sent message. |
| Privacy | Respect recall, account and device boundaries when selecting evidence. Keep credentials, private reasoning and raw screen captures out of diagnostics. |

See the [Permission Judge contract](../permission-judge.md#implementation-contract)
and [interruption tests](../development.md#live-testing).

## Learning and revisions

| Boundary | What must hold |
| --- | --- |
| Evidence | Attribute outcomes to the revision actually used. Trace quotations to the user's words. A match, generated summary or successful exit alone cannot justify a correction. |
| Ownership | Derive discovery, prompt instructions, action checks and learning from the available owners. A disabled owner cannot transfer its responsibility to another kind. A report of one event alone establishes neither a standing instruction nor a personal preference. |
| Publication | A stale decision must never supersede a newer edit. Preserve unrelated content and offer recovery. Unverified executable changes stay inactive. |
| Incomplete work | Interruption, refusal or insufficient space cannot count as a completed review. Preserve evidence for a future attempt. |

Check [revision handling](../../src/reflexio_agent/components/revisions.py)
against [revision tests](../../tests/test_revision_learning.py). See
[learning and recovery](../learning.md#inspect-or-reverse-a-change).

## Records and interfaces

- Removing a view preserves its records, scheduled work, credentials and
  user-authored components. Chat, recovery and permission checks remain
  available without the page.
- Deleting a conversation revokes its grants. Forgetting a fact and erasing
  the original conversation are separate operations.
- Treat every generated page as untrusted, including saved pages. Keep it
  sandboxed and pass only fields needed for an approved operation. The host
  names the actual target in its own confirmation. Records and permission
  checks stay with their owners.
- Learning alone cannot install or share an interface. Check the original
  revision before replacement.

See [optional pages](../workspace.md#optional-pages) and
[profile storage](../configuration.md#profile-storage).

## Local ownership and remote access

**The user owns the server. The server owns the trust. The cloud only helps
devices find and reach each other.**

An owner who can administer the host must be able to use the agent locally
and restore remote access without a cloud account. Keep the owner credential
registry, device keys (public halves), revocations and permission decisions on
the host. A relay, a machine name, a matching IP or a remembered client label
cannot grant access. Never forward an external connection to the host admin
listener. Verify the intended server and encrypt traffic to it end to end.

A conversation can move between devices. Resolve a time-sensitive action
using the requesting device and the intended destination. A device name,
time zone or installation identifier grants no workspace rights. A device
must confirm its own schedule. A fresh, explicitly requested alert can use
the submitting device's native scheduling receipt without another tap.
Bind that decision to one send, turn, device and revision. Recheck access
after system permission prompts. Stop, a correction or a policy change
invalidates an unused decision. History and requests from another device
cannot trigger automatic installation. Presence can guide incidental
updates, never silently move an alarm.

A passkey owner can manage notification settings and the existing personal
data sources' local-chat permissions. A paired workspace needs a separate
HTTPS grant to manage notifications and see assistance previews. Check it
again on source refresh and before saving. A device managing notification
settings cannot claim a desktop delivery. Only the host or a passkey owner
can authorize Gmail or a primary Google calendar just for a watch.
Preserve the selection and busy-only limits of calendars linked in Tasks.
Bind the decision to the displayed account and watch revision. It grants
no chat or paired-device read access and expires when that source is
removed or the watch is stopped.
Authorize iPhone delivery separately for each owner connection. Recheck
the subscription and watch before sending a generic alert. Keep the
details behind the current review's access check.

A suggested setting in a reply confers no authority. Use trusted controls
for the person's decision.

Ordinary updates preserve trust. Resetting remote access invalidates remote
credentials and sessions, leaving personal data and tool restrictions intact.
Treat recovery from loss of the host and its data as a separate backup problem.
Revisit the single-owner assumption before adding shared accounts or guests.
See [owner access and recovery](../configuration.md#owner-access).

## Optional software

- Installation, execution, access to records and external publication are
  separate decisions. Revalidate the actual revision, target and inherited
  authority immediately before use. A revoked or changed choice cannot resume.
- A failed package change must preserve local edits. An unavailable registry
  or specialist must leave ordinary chat and recovery usable.
- Rebuild derived results from current authorized records. A stale association
  cannot restore a forgotten memory. An upgrade never inherits a wider grant.
