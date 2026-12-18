# Gmail in chat

Ask “Check my correspondence with Pat about the interview and draft a follow-up.”
Review the account and expand **View search** to see the exact query. Choose
**Allow for this session** to let Reflexio search and read threads in this
conversation, **Allow for all sessions** to include other local chats, or
**Decline** to skip the request.

![Gmail read permission in chat](images/gmail-approval.png)

Check the dates and who sent the last message. The assistant can explain
what happened and put a proposed reply below its answer.

Edit the recipient, subject or body in the card. You can also ask in chat
to shorten or revise the latest proposed draft. This creates a new card using
the previous proposal. Manual edits stay in the tab until you send. The toolbar restores the original
draft, copies the body, opens the source thread in Gmail and lets you review the
final email before sending. Opening Gmail does not transfer edits. For new mail,
the link appears after delivery. Changing a reply's recipient or subject starts
a separate conversation. Cancel leaves the draft editable.

## Connect one account

On the Mac or Linux computer running the service, install [gogcli](https://github.com/openclaw/gogcli)
and follow its Google OAuth desktop client setup for the Gmail API. Reflexio uses
the host's existing login. On a first setup with gog 0.12, for example, run

```sh
gog auth credentials /path/to/desktop-client.json
gog auth add you@example.com --services gmail --gmail-scope readonly --extra-scopes=https://www.googleapis.com/auth/gmail.send
gog auth list
```

Keep any previously authorized services in the list when reconnecting, for
example `--services gmail,calendar`. Review Google's consent screen. Keep your
account files out of chat. This integration requires exactly one Gmail-enabled
gog account, host tools enabled and local desktop or web chat. It handles plain
text and one recipient. It does not download attachments, create Gmail drafts,
or implement multi-recipient, scheduled or automatic sending.

## Privacy and delivery

- Read access applies to the displayed Gmail account and survives restarts.
  A new or branched chat needs its own approval unless you chose all sessions.
  Deleting a chat clears its session approval. To ask again for an account,
  open **Settings → Personal data → Gmail read access** and choose **Revoke access**.
  This clears all saved approvals for that account. Sending always requires confirmation.
- Narrow the query to find older messages. The model receives excerpts. Replies, draft proposals and
  submitted fields can appear in shared chat history.
- Manual edits stay in the current tab and may disappear when it closes.
  Check the final fields before confirming. Only the local user can submit
  a card. The service records the attempt before contacting Gmail.
- **If delivery is unclear, check Sent before composing another message.**
  Repeating a send can create a duplicate.

For voice control of a self-addressed draft in Chrome, use
[Companion](companion.md#a-self-addressed-draft-by-voice).
