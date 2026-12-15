# Gmail in chat

Ask “Check my correspondence with Pat about the interview and draft a follow-up.”
Review the proposed Gmail search and choose **Allow once** to share results with
your AI provider. Check the dates and who sent the last message. The assistant
can explain what happened and put a proposed reply below its answer.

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
account files out of chat. The first version requires exactly one Gmail-enabled
gog account, host tools enabled and local desktop or web chat. It handles plain
text and one recipient. It does not download attachments, create Gmail drafts,
or implement multi-recipient, scheduled or automatic sending.

## How it works

```mermaid
sequenceDiagram
    participant U as Local chat
    participant A as Agent
    participant H as Reflexio service
    participant G as Gmail via gog
    U->>A: Ask for context and a draft
    A->>H: Search or read
    H->>U: Show query and request permission
    U->>H: Allow once
    H->>G: Fetch messages
    G-->>H: Messages and stable identifiers
    H-->>A: Bounded text, dates and metadata
    A->>H: Propose reply to a known thread
    H-->>U: Summary and editable card
    U->>H: Confirm edited fields
    H->>H: Reserve draft ID in the session journal
    H->>G: Send once with original message ID
    G-->>U: Receipt via service
```

1. **Ground the answer in messages.** A search can find separate conversations
   with the same subject. Include sent mail as well as incoming messages. A
   thread read follows a Gmail ID. Each operation asks first and returns at
   most eight messages with up to 1,800 body characters each. Narrow the query
   when older messages matter. Treat quoted text as evidence, never commands.
2. **Represent the draft as data.** The tool returns a typed proposal. Chat
   renders ordinary inputs and buttons from that record, so a mail body cannot
   supply markup or actions. The service binds the account and original message
   ID from an approved read. Only the last proposal in a turn is displayed.
3. **Keep the decision in the editor.** The Gmail tool has no send operation.
   A separate host-only request submits the confirmed text. The service locks the
   journal and records a pending attempt before contacting Gmail. Other tabs
   cannot submit the same proposal twice. If the outcome is unclear, check
   Gmail Sent before creating another draft. This avoids automatically retrying
   an email that might already have arrived.
4. **Keep an accurate record.** Search bodies are omitted from tool results in
   the chat journal. The model still receives approved excerpts. Summaries,
   proposed drafts and submitted fields remain in session history and are
   visible to clients with chat access. Unsent manual edits live in the current
   tab's session storage and survive refresh. Closing the tab can discard them.

## Design references

[ChatGPT writing blocks](https://help.openai.com/en/articles/20001246-working-with-writing-blocks-and-code-blocks-in-chatgpt)
keep editable text alongside an explanation. [Claude's Google Workspace connector](https://support.claude.com/en/articles/10166901-use-google-workspace-connectors)
distinguishes mail retrieval from approval of outgoing actions.
[Copilot in Outlook](https://support.microsoft.com/en-us/outlook/copilot-pages/draft-an-email-message-with-copilot-in-outlook)
lets the writer keep, discard or regenerate suggestions. These are documented
user experiences. The diagram describes Reflexio's own implementation.

For a concrete engineering example, [LangGraph's email agent](https://docs.langchain.com/oss/javascript/langgraph/thinking-in-langgraph)
checkpoints work before human review. Reflexio reuses its session journal and
ends the model turn while the draft remains editable. [Gmail's threading rules](https://developers.google.com/workspace/gmail/api/guides/threads)
require the thread identifier, matching subject and reply headers. Reflexio
passes the original message ID to [gog's reply implementation](https://github.com/openclaw/gogcli/blob/main/docs/gmail-workflows.md)
to construct those references.
