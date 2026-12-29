# How Reflexio learns from feedback

Reflexio can remember a preference, save a procedure, reuse a command, coordinate checked steps or refine a specialist. Tell it what went wrong in the chat where you used the capability. Specific feedback gives it a correction it can check.

## Personal memory across chats

A lasting fact can surface in [Profile](configuration.md#profile). The model
can give its Markdown note a short first-level heading such as `# Interests`.
Related notes with the same heading appear together. A new correction should
update the matching topic across sessions. Keep a trip-specific preference
scoped to that trip. Leave technical notes, precise private details and
temporary context outside the personal summary. Check **Other memories** if a
model omitted the heading. The model may combine facts or miss a distinction.

The optional `display-name` memory holds just the name. Automatic learning
requires the name to appear in a cited user message. Source links identify
the chats used for the current learned revision. Manual edits have no source
chat. Deleting a chat removes its link and leaves the memory in place.

## What to expect

| Example message | Possible result |
| --- | --- |
| “We used the east gate because staff recommended it that day.” | A correction to a related note draft. No standing procedure or personal preference follows from this event alone. |
| “My garden inventory uses CSV.” Later, “I now use TSV.” | One updated memory |
| “Always compare the labels and count the packets twice.” | A skill describing how to check an inventory |
| “Count the CSV files in this workspace.” Repeat in a later turn. | A reusable workspace tool if the operation repeats successfully |
| “Sort these records, verify the order, then total the checked records.” | A workflow if the ordered sequence recurs and the steps can be checked |
| “Save an invoice checker that compares quantity times price with the total.” | A specialist that can take similar assignments |

These are examples. The model can decline to save a one-off task or produce an invalid proposal. A single successful command does not create a learned executable.

## Choose which components participate

The host can set these optional modes in its profile's `config.yaml`. Omitted
kinds use `learn`. For example, to keep using existing skills without changing
them and leave personal memory out of agent operations, use

```yaml
component_modes:
  skills: use
  memory: "off"
```

The keys are `memory`, `skills` (including standing rules), `tools` (including
generated tools), `workflows` and `subagents`. Quote `"off"` in YAML.

| Mode | What the agent can do |
| --- | --- |
| `learn` | Discover and use entries, propose changes, extract new lessons and tune eligible revisions |
| `use` | Discover and use entries without learning, tuning or proposing changes to that kind |
| `"off"` | Omit that kind from discovery and agent calls. Keep the files and revision history. |

These settings govern component operations. The host can still inspect,
manage and undo changes. Built-in commands, file permissions, earlier chat
text and [note suggestions](workspace.md#automatic-note-suggestions) have
their own controls. Removing a page only removes that interface. Turning
off an owner does not give another kind responsibility for its records.
Start a fresh turn after changing modes. A revocation can interrupt work
in progress. Restoring a mode makes existing records available again.

## Related tools

**Dashboard → Tools** shows compatible saved JSON lookups together. Select
the row to see its variants, then choose an original name to inspect or
delete that definition. Search also finds the original names. For the full
list of individual definitions, choose **More filters → Source → Generated**.
The `/library` command continues to list the files.

For example, a current reading and a daily forecast can share one search
result. Looking up a city uses a separate address and stays separate. The
agent can call the group with one supported set of inputs. Existing names
still work. A group is computed from the files each time, so keep using the
original names in saved programs.

Extraction skips suggesting a tested lookup already covered by a saved
destination and input set. It can still suggest keeping a new variant.
After a successful lookup, you can tell the agent how to find it next time.
For example, “The description should say overnight forecast.” Tuning can
update only the description of the exact variant used. It checks for newer
edits and provides an undo ID. The connector's destination, inputs and
access checks stay the same. A description change also applies to older
definitions loaded from `~/.reflexio/tools/`.

## Give feedback

- Give the specific correction after the task. “Next time check the packet dates” is useful in the same chat. In another chat, name the capability and the intended change.
- Keep facts scoped. “On this trip I prefer hotels by the station” is different from a general preference. A later explicit correction can update a remembered fact even without a recent lookup.
- Use `/extract` for a new lesson and `/tune` to revisit existing entries. A failed or deferred review leaves the evidence available. A review can also conclude that nothing should change.

## Edit files directly

A valid file installed in a managed directory participates in discovery and
learning regardless of who wrote it. For example, edit
`skills/garden-inventory/SKILL.md` with your preferred editor. Save before
starting a review. Each observed edit becomes the starting point for future
improvements. Keep backups for edits between observations. A copy at another
path is independent. To stop using an entry move it out of the managed folder.

## Inspect or reverse a change

See [background recovery](background-jobs.md) for delayed work, interrupted writes and retry limits.

| Command | Action |
| --- | --- |
| `/library` | List installed components |
| `/extract` | Request extraction from recent chat evidence |
| `/tune` | Review installed capabilities against relevant feedback |
| `/candidates` | Find changes still awaiting review |
| `/show ID` | Read the proposed or saved change |
| `/apply ID` | Install a reviewed proposal if its previous revision still matches |
| `/undo ID` | Restore the previous revision if it is still safe to do so |
| `/undo memory/garden-format` | Undo the latest change to that memory |

Use the actual ID or memory name from your profile. Applying or undoing a change affects future runs. Undo cannot reverse external actions already taken.

## When code becomes available

A new tool or workflow can become available automatically on the host when a restricted offline replay reproduces the observed results. A saved notice contains the undo ID. For example, a read-only file count can run against a disposable copy of the workspace. A checked calculation must reproduce the result of each step.

Other generated code stays inactive for inspection. This includes executable revisions, imports and cases where Docker cannot verify the result. Inspect the implementation and assumptions before applying a draft. Replay does not guarantee correctness on future inputs. Existing permission checks still apply when a capability runs.

## Privacy and limits

The configured model provider can receive user messages, selected evidence, matching component text and current operation examples. Keep secrets out of commands and reusable instructions. Learning uses the existing chat budget. Interactive clients normally queue it after a reply. The one-shot CLI waits. Kimi Code skips automatic learning.

On the host, [cross-chat recall](chat.md#search) also allows tuning to
use relevant evidence from other eligible conversations. Turn it off to
keep review within the current chat. Removing a capability leaves the
original conversation and recoverable revisions intact. Keep backups private.

## Learning from another agent

Keep the general method, conditions and a reproducible check separate from
the private conversation. Compare the original and candidate on the same
cases. Preserve alternatives when a benefit depends on context. Ask before
sharing an artifact. Never publish on the strength of a model's self-rating.
See [community review](architecture/community-network.md).
