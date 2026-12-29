# Specialist delegation

The person describes the outcome once. Reflexio handles work it can verify
itself. When work requires a specialist, the parent clarifies the intended
result, provider preference, scope and independent check. It prepares the
client, keeps the request through setup, interprets the result and reports
what actually changed. A specialist cannot choose its own authority.

## Current coding path

Use a trusted, small, committed repository with a failing check. For example,
ask in host chat to have Claude Code fix an existing text file and name the
checkout and check script. Prefer an explicit provider choice. The existing
`/code` command selects Codex and `/code --claude` selects Claude Code.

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
   Claude Code receives a bounded text copy and proposes whole-file edits
   without tools. Both providers can see committed content, so exclude private
   files. Claude Code is limited to existing text files.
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
