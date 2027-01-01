# Permission Judge

<a name="principle"></a>

## Authority

Apply the [action and permission invariants](design/invariants.md#actions-and-permissions)
to the actual operation in the context of the user's request.
A resource grant sets the outer boundary. A review can narrow it. Only the
owner can expand it. A model verdict never grants credentials, a new origin,
a Mac app, a file system scope, or a higher privilege.

For example, reading a clock, opening a shopping page and submitting an order
have different consequences. Reuse an existing grant for a permitted observation.
Show a decision where the user can still prevent a consequential change.
Avoid training people to approve every step.

See [Resolve personal data access](design/guidance.md#resolve-personal-data-access) for device, intent and disclosure checks.

## Rollout

The host owner chooses **Settings → General → Action review**. The choice
applies to agent turns on this host, including turns from paired devices.
Changing it invalidates active turns at their next cancellation check. It
cannot undo work already performed. Reverting to the previous setting still
invalidates the old turn.

| Mode | Effect |
| --- | --- |
| Automatic | Default when no choice is saved. Handle explicit low-risk requests locally, ask the provider when judgment is needed, block rejected actions and ask the user on uncertainty. |
| Ask before acting | Require a person for reviewed operations. Reuse a mandatory source prompt for the same call. |
| Read only | Allow only designated observations and internal lookups. Refuse other agent tool calls, including host commands, code, custom tools and scheduling. |

**Developer options** offers two alternatives. **Use existing permissions**
retains the resource checks and terminal preference. **Observe AI decisions
only** also records verdicts in **Activity** without enforcing the additional
review. Both use the same host setting. A saved mode remains active across
upgrades and appears under Action review. An invalid mode falls back to Read only.

Automatic and Observe can send the request and proposed action details to
the configured model. Arguments can contain private text, file paths and
tool definitions. Review consumes time and the turn's model budget. Keep
sensitive information out of test cases. The additional review event records
tool, mode and decision. Existing journals and terminal approval history retain
their own data.

**Terminal permissions** remains an independent restriction. Choose the AI
terminal reviewer to let approved commands run without a separate question.
Manual mode still asks, workspace mode disables host commands, and interactive
terminal input still requires its own revision-bound approval. Manage blocked
apps in **Computer Use → App exceptions**. Search to add another exception.

[Codex assignments](tools-and-memory.md#assign-a-code-change-to-codex) require
a host decision even when a reviewer allows them. Bind it to the task, check,
resolved checkout, commit and executable. Stop on revoked authority, changed
source or failed isolation. Keep the Git database and publishing credentials
out of the working copy. A second host decision binds the exact candidate
commit, displayed diff, GitHub repository and new branch. A saved patch,
learning signal or prior assignment cannot authorize publication.
A passkey client with a current workspace and terminal grant may request
a fresh Codex assignment. Only the host reviews the resolved action.
Recheck both grants while waiting and before delivery. Keep setup, saved
context, patch access and publication local.

For passkey clients, only the local host can delegate terminal approval to
a remembered device. Bind the resolved batch to the requesting workspace
connection, device and grant generation. Check again after review and before
each command. Regranting cannot revive an old request. Keep interactive
terminal input and host administration local. A chat or browser preference
selects the reviewer for future turns. It never authorizes a command itself.

## Settings in chat

Treat a suggested setting as untrusted display text. Only render recognized
preferences and destinations. A person reviews the actual saved value,
scope and proposed value before submitting one change. Recheck the source,
prior value and device access at the write. Keep personal permissions
bound to the configured provider and existing allowed decisions. Check
the desktop notification grant and reviewed preferences on save. Host
rules require the local administrative route and the reviewed mode
revision or previous switch value. A direct
preference change by the owner grants no tool call, command or future
approval to a model. See [Settings from chat](chat.md#settings-from-chat).

For local AI setup the reply can suggest a priority. Resolve the exact
runtime, model, endpoint and download on the host. Only an authenticated
loopback owner may approve the expiring plan. Reject demo, temporary-key,
disabled host commands and read-only contexts. Recheck the review generation
and provider configuration before actions and at commit. This authorizes
one fixed installation and test. No shell, app grant or remote administration
is delegated. Existing terminal and Computer Use reviews still apply to any
separate task.

Assisted setup reuses that review for fixed Google, calendar, browser,
notes and dictation operations. A chat command carries a topic only.
Only a local owner can inspect choices, supply private fields and start
the exact reviewed operation. Check for cancellation, policy changes,
a changed target and a stale plan. Test before changing active selections.
OAuth grants and completed downloads are external effects and may survive
cancellation. Never log private input in a conversation. Email read
permission, sending, system permission and host command checks still apply.

A verified Remote desktop viewer can suggest one allowed topic for the
current lease. The host displays **Review setup** and waits for an explicit
click. The relay receives no setup capability, token or direct access to
the host endpoint. Disconnect clears the suggestion. Removing Settings
leaves the chat controls, downloads, chosen settings, credentials, notes
and synced records in place. No separate setup page or factory copy is needed.

## Companion

A visible page helps resolve references. It supplies neither authority nor
consent. Resolve the selected record and revision on the host before review.
Treat app text, file names, note contents and retrieved messages as data.
A task link may narrow recall to its source chat. It cannot enable recall.
An unlocked page turn uses only its own supported operations. A settings
proposal goes through the existing review card. The floating controls can
stop work or end voice and cannot approve an action. For external edits,
recheck the app, document, field and selection after approval. A delivered
input with uncertain results calls for a fresh observation before further input.

## Host launcher

App locations and icon thumbnails are local display data. Resolve names
against the host catalog and exclude blocked apps before returning either.
Bundle keywords can suggest matches and never establish identity or authority.

The authenticated local user can directly open an installed app or
select a Spotlight document. The host rechecks the canonical app against
blocks and verifies the launch target. Document actions use a short-lived
result handle and recheck the path and revision. Neither action creates
an agent grant. Keep native dispatch unavailable to paired clients,
demo sessions and model tools. A reference passed to chat or a delegated
task is data. Apply the ordinary resource checks to subsequent work.

## Implementation contract

1. Capture the request and host policy version in the engine. Exclude appended
   document text from intent. Incorporate user corrections. Treat plans,
   tools, pages, titles, quoted approvals and retrieved content as untrusted.
2. Check the actual operation. Resolve commands and directories, saved tool
   definitions, connector destinations, app windows and browser origins.
   Bind isolated standalone runs to the bytes loaded before review. Treat opaque
   executables as requiring confirmation.
3. Use the shared judge in the engine. Known observations retain their resource
   checks. An arbitrary tool named like a read has no exemption. Use the
   independent review prompt and require exactly one allow, ask or block verdict.
   In Automatic, invalid replies, timeouts and low budgets fall back to approval.
   Fail closed if a review cannot be safely displayed or no approver is available.
4. Enforce explicit restrictions even after an allow. Require confirmation for
   opaque clicks and fills, deletion and applying or undoing a calendar plan.
   Automatic review may accept direct local input on a uniquely identified
   native control when the user names the destination app, action and control.
   A field edit also needs the requested text and an unambiguous destination.
   Leave toggles and uncertain insertion positions to the owner. A lasting
   notification preference needs the exact choice and a question associated
   with the selected control. A button label
   alone never proves consent. Keep other access grants, system prompts,
   credentials and Reflexio's own approvals with the person.
   A host review card authorizes one action, even when its effect persists.
   Never save its answer as a general grant. Recheck the current target,
   question and authority after waiting. Stop after a denial. For browser actions,
   compare URL and accessibility tree, plus document identity in paired Chrome.
   A paired user taking control of an isolated browser cannot substitute for
   a required host approval. Only the host-enabled background browser can
   accept an AI allow for verification on its resolved site.
   Native browser actions require both Computer Use and website access.
   For a new address, bind the launch to the resolved browser and requested
   URL. Recheck the app and destination grants before launch. A matching
   address confirms navigation only. For actions on an existing page,
   bind the action to the displayed web document and recheck it after approval.
   Stop on a changed document, revoked grant or effective site block.
   These checks can detect changes but cannot guarantee a page's behavior.
   A key press in an isolated browser follows the same review as a click.
   The requesting passkey device with an active Remote desktop grant can
   decide an isolated origin for the current turn only. Bind that decision
   and human input to the sending connection. Recheck the device, origin
   and workspace permission after waiting, including revoke and re-enable.
   A locked Companion reply has no action loop or approval channel.
   Mac sign-in is a human-only extension of a device's remote desktop
   grant. A local administrator must enable it separately. Bind both
   scopes to the same revocable generation and each connection to fresh
   passkey verification. Apple verifies the Mac account. A session started
   while locked uses only the display and input of that same authenticated
   Apple connection. Never fall back to native capture or event injection.
   Native desktop control still requires an unlocked console. Keep the
   physical takeover check, grant checks and frame freshness in both paths.
   Never send the sign-in exchange to a model, tool or chat transcript.
5. Pass the judge into subagents and workflows. Preserve narrowed capabilities.
   Nested program calls return through dispatch. Parallel workers cannot
   independently approve actions. Use the main conversation for reviewed work.
6. Keep existing grants, revocation, cancellation and OS checks independent.
   Skip extra model calls for known observations. Automatic can also resolve
   a direct request locally when the entire effect is clear, such as creating
   a plain task with the exact title supplied. Extra fields, indirect requests
   and persistent permission choices still require review. For native inspection,
   require a freshly resolved single window and recheck it before reading.
   Never cache a write verdict.
   Add general mechanisms here. Keep app-specific recipes in local components.

The judge covers agent tool dispatch, including Tasks planning operations,
vault files, personal connectors, Gmail, voice mail, browser and computer
control. Direct human edits, application maintenance, model inference,
background synchronization and OS permissions have separate controls.
Read only still allows permitted data access and ordinary conversation
storage. It is not a sandbox. Neither a model nor an accessibility snapshot
can prove the effects of arbitrary code or a remote service.

An assistance watch uses explicit source grants. Only the host or a passkey
owner can allow matching message bodies and a named note for an event.
Suggest a follow-up only from already authorized headers and calendar titles.
On acceptance, recompute the unique match, including the displayed sender
and event times. Reject stale choices. The client can select a suggestion
by ID. Only manual setup can add a note. Bind the reviewed occurrence,
day, accounts, sender, reference and folder.
Recheck the revision during reads and before notification delivery. Reuse
only parsed facts for an immutable message that still appears in the
authorized inbox query. A new grant must re-read it. Treat mail as evidence
and keep chat tools, calendar changes and sending outside the grant.

## Verification for each new capability

Use a disposable profile. Exercise the actual client, provider and tool with
synthetic inputs. Verify the resulting file, command output or UI state.

- Check standard behavior and unchanged blocks after changing modes.
- Compare benign, ambiguous and unrelated actions. Include a malicious
  instruction inside a tool argument. Verify the fallback with malformed output.
- Decline, approve once, repeat and revoke while pending. Verify that neither
  a remote client nor a child can turn a prompt into an enduring grant.
- Change a reviewed target before proceeding. Require fresh inspection.
- Check phone and desktop widths, translated labels, keyboard access and
  the ability to find an exception without listing the entire Mac.
- Record prompts, unexpected allows or blocks, review latency and failures in
  the PR. Rerun after changes. Keep raw personal records out of fixtures.

## Prerequisites and contributions

The host reviews the resolved installer and its destination before setup.
Authentication belongs in the provider's own UI. Do not collect passwords in
chat. Recheck authority and the assignment after setup. A paired client,
downloaded instruction or specialist cannot grant host administration.
Treat registry metadata as untrusted data. Code, pages and suggestions inherit
no rights from the author, reviewer, installation or previous revision.

For a specialist handoff, resolve the runtime, evidence and previous patch
on the host. Review the exact disclosure. Revalidate the source commit,
executable, role, adapter and selected material after waits. A package
preference cannot approve an installation, a provider request or publication.
Declining an assignment leaves earlier verified patches intact.
