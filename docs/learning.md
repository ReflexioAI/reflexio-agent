# How Reflexio learns from feedback

Reflexio can remember a preference, save a procedure, reuse a command, coordinate checked steps or refine a specialist. Tell it what went wrong in the chat where you used the capability. Specific feedback gives it a correction it can check.

## What to expect

| Example message | Possible result |
| --- | --- |
| “My garden inventory uses CSV.” Later, “I now use TSV.” | One updated memory |
| “Always compare the labels and count the packets twice.” | A skill describing how to check an inventory |
| “Count the CSV files in this workspace.” Repeat in a later turn. | A reusable workspace tool if the operation repeats successfully |
| “Sort these records, verify the order, then total the checked records.” | A workflow if the ordered sequence recurs and the steps can be checked |
| “Save an invoice checker that compares quantity times price with the total.” | A specialist that can take similar assignments |

These are examples. The model can decline to save a one-off task or produce an invalid proposal. A single successful command does not create a learned executable.

## Give feedback

1. Use a saved skill, specialist, tool or workflow.
2. In that chat, say what to change. For example, “Next time also check the packet dates.”
3. Reflexio can learn immediately. With remaining model budget, the host can also check one eligible saved revision after a reply, up to once per day per chat. The check runs when you chat. It does no work while the service is stopped or the chat is idle.
4. Use `/tune` to request a review now. It can evaluate up to three existing entries with fresh evidence. Repeating the command without new evidence should leave them unchanged.

Automatic tuning skips entries with no matching learning history. An ordinary follow-up may miss the automatic feedback filter. A direct `/tune` bypasses that filter. It still needs evidence for the selected revision. It cannot create a new capability. A failed automatic attempt counts toward the daily limit. You can still use `/tune` immediately.

For a specific correction, name the entry. For example, “Update the count-csv tool to skip archived files.” A general “Next time…” instruction can be interpreted as a standing rule. To forget a whole memory, use a direct request such as “Please forget my garden format.” Ambiguous deletion requests can be declined.

## Inspect or reverse a change

| Command | Action |
| --- | --- |
| `/library` | List installed components |
| `/extract` | Request extraction from recent chat evidence |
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

Review stays within the current chat's evidence. The host saves components in the existing memory, skills, tools, workflows and subagents folders. Removing an entry leaves its conversation history intact. See [the engineering design](https://github.com/ReflexioAI/reflexio-agent/blob/main/docs/learning-design.md) for exact limits and checks.
