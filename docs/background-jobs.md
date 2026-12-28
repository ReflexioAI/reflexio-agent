# Background work and recovery

Open **Dashboard → Overview** on the host to check delayed retries, provider
access and work stopped for review. Reopen Overview to refresh the counts.
Check the configured account in Settings if access is missing. Recovery
runs while the host service is running.

| Work | Durable progress | Recovery |
| --- | --- | --- |
| Automatic extraction and tuning | Completed chat turn, remaining call budget at the stage boundary, component revisions and tuning evidence cursors | Repeat unfinished reads. Skip extraction when tuning remains. Transient verification data expires with the process, so recovered work cannot auto-install an executable from that data. |
| Chat title | Completed turn and current title | Skip an already named chat. A manual rename takes precedence. |
| Topic notes | Eligible turns, note revision, pending suggestion and cursor | Review pending turns even after the recent-chat window. Apply related corrections to the pending draft for review. Stop on an ambiguous automatic update. |
| Delegated tasks | Assignment revision, run, schedule, replies and report | Retry provider failures before the first decision up to six times. Tasks shows the next check separately from the regular schedule. Check the outcome of an interrupted running task or failed action before retrying. |
| Program workflows | Verified read-only steps, previous result, program and folder revision | Explicit resume in the same session continues at the first unverified step if the scope still matches. |
| Reminders, watches and calendars | Existing schedule and source records | Recheck due work or refresh from the source on the next poll. These do not replay every missed poll. |

## Recovery boundaries

The service writes a small record before publishing completion. A record
without a completed turn cannot trigger learning. The profile service lock
admits one host. Workers reconstruct inputs from the original journal and
use current credentials. The provider, selected account, review policy,
component permissions and recall scope guard learning. Topic reviews use their own provider and vault
scope. Archiving or deleting a chat retires pending work on the next scan.

A network failure, HTTP 408, 429 or server error delays the next read by
about a minute. Delays double up to an hour with jitter. A later Retry-After
takes precedence up to one year. Credential failures wait at least 15 minutes. The note
scanner checks every five minutes. A provider may charge again for a read
whose response was lost. Partial model output is discarded.

A crash during publication can leave the result uncertain. Inspect the
affected chat, component history or note before asking for another review.
Use [learning controls](learning.md#inspect-or-reverse-a-change) to inspect or
reverse changes. The host never replays a chat, tool approval or external action
from a learning record. A failed or uncertain record remains for diagnosis
until the chat is retired. Damaged records are isolated.

The one-shot CLI still learns synchronously. Legacy capture and linked-note
updates outside topic automation retain their recent-session scan. Existing
chats receive no retrospective queue migration.
