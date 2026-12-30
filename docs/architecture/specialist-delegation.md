# Specialist delegation

The person describes the outcome once. Reflexio handles work it can verify
itself. When work requires a specialist, the parent clarifies the intended
result, provider preference, scope and independent check. It prepares the
client, keeps the request through setup, interprets the result and reports
what actually changed. A specialist cannot choose its own authority.

## Current coding path

Use a trusted, small, committed repository with a failing check. For example,
ask in host chat to have Claude Code fix an existing text file and name the
checkout and check script. Prefer an explicit provider choice. Use `/code --codex`,
`/code --claude` or `/code --opencode`. With no explicit choice, the direct
command uses the named role's active adapter or the original Codex default.

1. Resolve a profile-local client first, then a host installation. Missing
   clients trigger a separate installation review. The prompt identifies
   package, installer, destination and assignment. Installation needs npm
   and network access. It uses a fresh prefix and skips lifecycle scripts.
   Verify the native client before moving it into the profile.
2. Review the selected client, commit, repository and assignment. Credentials
   stay in the provider's sign-in experience. If the status check fails, the
   host asks before starting login and verifies status again. Cancellation or
   timeout ends the run. An approved installation may remain after cancellation.
3. Test the committed copy offline. Codex uses its restricted workspace.
   Claude Code and OpenCode receive a bounded text copy and propose whole-file
   replacements for existing paths. Exclude private files from the repository.
4. The parent checks the resulting tree, preserves the acceptance script,
   runs the check again and saves a local patch. A draft pull request requires
   a separately requested destination and review of the actual patch.
   Declining publication leaves the local result available.

Terminal policy, component access, executable identity, source commit and
cancellation apply during setup. The host keeps Git and publication. Paired
clients, background learning and child agents cannot approve these steps.
Missing Git, Docker or npm are explicit prerequisites. A future specialist
should demonstrate independent verification and recovery before receiving a
new adapter. Avoid a provider-specific onboarding page.

See [commands](../tools-and-memory.md#assign-a-code-change-to-codex) and
[permission checks](../permission-judge.md).

## Continuing an assignment

Use the same named role with the internal model or an external coding client.
The parent may select a saved preference by name and ask for evidence with
specific context keywords. When recall is enabled, matching completed user
messages can come from the current or other eligible chats. The host selects
up to four excerpts plus one named preference within an estimated 1,200
tokens. Roles have a separate limit of 6,000 characters for external work.
A specialist that lacks evidence can identify what the parent needs to
retrieve. Parallel workers have no independent access to chat search.

Review the exact task, role, evidence and any previous patch on the host.
The automatic action reviewer gets source references, content fingerprints
and the local model identity for external work. Only the host approval
shows the full handoff before dispatch. If the selected material changes
while a review is open, start a new assignment.
Credential checks are best effort. Sensitive text can still be present.
Use fresh mode for independent review. It omits role memory, earlier
excerpts, patches and specialist evaluation. Current user instructions
and safety rules still apply.

Resume reconstructs a disposable workspace. Provider sessions remain
ephemeral. A private journal receipt links the verified artifact, commit,
checkout and check fingerprints, and identifiers of the selected excerpts.
The latest completed matching patch must exist and match its digest. Journal
lookup uses the same recent chat and byte limits as chat search. Recall off
restricts patch recovery to this chat. Recheck eligibility before accessing
older evidence. New matching corrections take precedence over earlier excerpts.
Retry branches leave receipts with the original artifacts.
Review the new assignment and run the original check against
the base and the cumulative change. No prior approval carries over.

## Runtime and sharing boundaries

OpenCode uses the tested v1.19.6 contract and an installed local Ollama model
on the standard or Reflexio-managed endpoint. Its disposable home, pure mode,
disabled permissions and restricted provider list keep personal client
configuration and project plugins out of the request. Reflexio supplies
no personal API key. Other versions require a compatibility check in the
adapter before use. A missing model can be configured in **Set up local AI**.

A reviewed package can contain these parts.

```json
{
  "subagents": "Check boundary conditions and state the test performed.",
  "adapter": {"version": 1, "runtime": "claude"}
}
```

The role alone works internally. A repository assignment can use the
adapter's default client. An explicit choice wins. Authors cannot supply
an executable. Installation, access and publication have distinct reviews.
Export emits only the original reviewed release. Preserve local edits and
reconcile them before changing an installation. Deactivating the role
leaves its runtime, provider login, sessions, local patches and revision
history in place.

Recent check outcomes, time and approvals inform the parent for similar
work. A passing check leaves quality unrated. Explicit corrections use the
ordinary specialist revision and undo path when learning is enabled.
See the [acceptance plan](../roadmap/continuous-specialists.md).
