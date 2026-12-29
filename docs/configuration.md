# Accounts and configuration

[Accounts](#choose-how-to-pay-for-the-model) · [Usage](#provider-usage) · [Instructions](#personal-instructions) · [Context](#working-context) · [Backups](#profile-storage) · [Calendars](#calendar-availability)

## Profile

**Settings → Profile** shows what Reflexio remembers about you. Topics appear
as you chat when [learning](learning.md) is available. You can always choose
**Add a memory**, change your name or upload a photo. No setup is required.
The name saves automatically when you pause typing or leave Profile.
Wait for **Profile saved** before closing the app on a slow connection.
Use **Save profile** to apply photo changes.
The same name and photo appear on your other devices. Without a photo,
Reflexio draws a colored badge locally using your initials or **Me**.

Select a statement to correct it. Open **…** to see a source chat when
available, hide the statement or forget it. **Hide from profile** changes
only the display. **Other memories** lets you show it again. **Forget**
removes the active memory from Profile, Dashboard and future memory retrieval.
The original conversation and local revision history remain. Use **Undo**
to recover a mistaken edit or removal.

Viewing and editing require full workspace access. Opening Profile reads
local memories without a model call. With memory enabled, the chat model
receives your saved name in workspace chats and other memories when relevant.
Your photo stays out of chat prompts.

On Mac, **Settings → Personal data → Profile location** is local to the
desktop installation. The app stores only the chosen mode in
`profile-location-mode` in its application data directory. Turning it off
keeps an explicit Off choice so an older port cannot re-enable it.

## Choose how to pay for the model

On the host, open **Settings → AI providers**. Use **Connect ChatGPT** for
a subscription or **Add provider** for a key. Choose **Save key and use**.
For a second login choose **Add account**. Switch with **Use this account**
and reconnect or disconnect under **Manage account**.

For terminal setup, run `reflexio-agent setup`. For scripted configuration,
set `provider` in `config.yaml` or use `REFLEXIO_PROVIDER`. Remove stale
`model` and `base_url` overrides when switching providers.

| Use inside reflexio agent | One-time setup | Start chatting |
| --- | --- | --- |
| ChatGPT plan | `reflexio-agent chatgpt login` and approve plan usage in the browser | `REFLEXIO_PROVIDER=chatgpt reflexio-agent service start` |
| OpenAI API key | `REFLEXIO_PROVIDER=openai reflexio-agent key set` | `REFLEXIO_PROVIDER=openai reflexio-agent service start` |
| Claude API key | `REFLEXIO_PROVIDER=anthropic reflexio-agent key set` | `REFLEXIO_PROVIDER=anthropic reflexio-agent service start` |

Use the same key commands with these provider IDs. For example, run
`REFLEXIO_PROVIDER=minimax-plan reflexio-agent key set` before starting
`REFLEXIO_PROVIDER=minimax-plan reflexio-agent chat`.

| Connection | Provider ID | Key source |
| --- | --- | --- |
| MiniMax API | `minimax` | [MiniMax API](https://platform.minimax.io/docs/api-reference/text-openai-api) |
| MiniMax Token Plan | `minimax-plan` | [Plan key](https://platform.minimax.io/subscribe/token-plan) starting with `sk-cp` |
| GLM API | `glm` | [Z.AI](https://docs.z.ai/guides/vlm/glm-5.3-flash) |
| DeepSeek API | `deepseek` | [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) |
| Kimi API | `kimi` | [Moonshot](https://platform.kimi.ai/docs/quickstart) |
| Kimi Code | `kimi-code` | [Membership key](https://www.kimi.com/en/help/kimi-code/membership-guide) |

These connections use the international endpoints. API and plan keys are stored
separately. A failed subscription request never retries against API billing.
Use [Kimi Code](https://www.kimi.com/en/help/kimi-code/community-guidelines)
only for personal interactive work. Automatic learning and background note capture and updates are off for that connection.
Both Kimi connections skip automatic title requests. Z.AI limits GLM Coding Plan
to [supported clients](https://docs.z.ai/devpack/tool/others). Reflexio Agent
is not listed. GLM API calls incur separate API charges.

Replace `service start` with `chat` for terminal chat. ChatGPT sign-in requires a working OS keychain and a plan and workspace that grant the app inference access. Run `reflexio-agent chatgpt models` to list available model IDs, then set `REFLEXIO_MODEL` to an ID from that list. Use `reflexio-agent chatgpt logout` to disconnect. The ChatGPT provider uses the subscription grant exclusively. The plan endpoint does not accept a per-request output-token limit. The request-count budget still applies. [Plan endpoint limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) [OpenAI local app sign-in](https://developers.openai.com/siwc/token-sharing-open-source)

Claude subscription login inside reflexio agent is unavailable. Anthropic reserves subscription OAuth for its own applications and directs third-party chat applications to use API credentials. [Anthropic authentication and credential use](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use)

## Local or self-hosted models

On the computer running Reflexio, choose **Set up local AI** in an empty
chat or type `/setup` and choose **Set up local AI**. Both work before sign-in
and without the Settings page. When already connected, you can also ask for
a fast local model or higher quality. The current provider receives that
chat request. Use the controls directly to avoid sending it.

1. On request, Reflexio checks memory, free disk, and the local Ollama and
   LM Studio server catalogs. An existing saved server limits discovery to
   that address. Use **AI providers** to manage a custom or authenticated
   server. No scan runs when you open the app.
2. Pick an installed model or change the priority. Speed favors a smaller
   model. Quality uses a larger one when memory permits. The Qwen suggestions
   are starting points. Model sizes are estimates and the server can load a
   model into memory during the test.
3. Review the destination and downloads. **Test and use** reuses an existing
   model. **Install and use** can download the verified Ollama runtime from
   GitHub and fetch the selected model from Ollama. A running Ollama uses its
   own model store. Otherwise, Reflexio runs a private copy on loopback port
   11439 with cloud features disabled. This requires host commands and
   Apple Silicon macOS or x86-64/ARM64 Linux with zstd. No administrator
   password, login item or system-wide installation is required.
4. Reflexio sends a synthetic JSON test and switches only on success.
   The server restriction turns on for chat and background AI, including
   requests from your iPhone. This checks basic replies. Try your own tasks
   to assess tools, images, language quality and speed.

Cancel before saving to keep the previous provider. Downloads can remain for
retry. Disconnecting the server or removing Settings preserves the profile's
`.internal/runtimes/ollama/` folder, including its versioned binaries, model
store and runtime state. A saved private server starts on demand. To reclaim
space, disconnect it and quit Reflexio before removing only that folder.
Manage externally installed models in their own app.

To customize how a connected assistant gathers requirements, adapt the
[optional setup skill](skills/local-ai-setup/SKILL.md) in your profile's
`skills/local-ai-setup/SKILL.md`. It uses normal skill discovery. Removing
that file leaves the built-in review and your model connection intact.

For manual setup, select **Choose provider → Local or self-hosted** in the
first chat or **Settings → AI providers → Add provider** later.

1. Start an OpenAI-compatible server. Expand **Manual setup** for
   the steps and available memory and disk space.
2. Enter the API base URL. Use `http://127.0.0.1:11434/v1` for
   [Ollama](https://docs.ollama.com/api/openai-compatibility),
   `http://127.0.0.1:1234/v1` for [LM Studio](https://lmstudio.ai/docs/developer/openai-compat)
   or your server’s HTTPS base URL. Use the separate key field if required.
3. Choose **Find models**, then select or enter a model ID. Servers without a
   model list can return 404 or 405. Choose **Use model**. This checks the server
   without sending a sample conversation. Your first message tests inference.

Terminal users can choose **Local or self-hosted** in `reflexio-agent setup`.
Enter `?` for the installation guide. Remove conflicting provider, model and
base URL overrides first. Existing custom OpenAI configurations still work.

**Restrict AI requests to this server** starts on. The host checks the saved
API base for chat and background inference, including learning and notes.
A different embedding server is skipped and keyword search remains available.
Use a device or local voice instead of ElevenLabs. Turn the switch off before
selecting a different provider. No failure switches providers automatically.

This restricts where Reflexio sends built-in inference requests. A server can
forward them, including a local server offering cloud models. For local-only
Ollama, see [disable cloud features](https://docs.ollama.com/faq).
Tools, websites, device services and external programs have separate permissions
and network behavior. This switch does not provide network isolation.

A server must support Chat Completions and the model must produce Reflexio’s
JSON reply or action format. Explicit format or streaming rejections can use
another call within the turn budget. A listing alone cannot establish model
quality, vision support or context size. See [Working context](#working-context).

Reflexio remembers one server alongside saved online accounts. Under **Manage
account**, use **Edit server** to replace it or **Disconnect** to forget it.
The address, model and restriction live in `config.yaml`. A key, if supplied,
goes in the OS credential store. Disconnecting leaves your chats, installed
runtime, model files and other provider accounts on the host.

## Provider usage

Click the usage bar to see quota windows, local request counts and the latest
token count. **Settings → AI providers → Show provider usage bar** controls
visibility on this device. The bar prefers the weekly or secondary window,
then the window with the highest usage.

For ChatGPT, sign in to Codex on the host with the same account and workspace.
Paired browsers can see the host quota too. Refresh checks the model catalog
for quota headers without running inference. If you see **Quota unavailable**,
open the account usage link in the ChatGPT details panel.

## Personal settings

Use **Settings → General → Language** to change the interface on desktop, the
web or a connected iPhone. Choose Chinese (Simplified or Traditional), English,
French, German, Italian, Japanese, Korean, Portuguese (Brazil) or Spanish.
**System** follows your device’s language preferences. A manual choice applies
to this client. On iPhone, a new local Wi-Fi connection starts with **System**
again. Chat replies can follow the language of the conversation independently.

The data directory defaults to `~/.reflexio-agent/`. Override it with the process variable `REFLEXIO_HOME`. Put preferences in `config.yaml` there. For example:

```yaml
model: gpt-4o-mini
base_url: https://api.openai.com/v1
calls: 12
browser_origins:
  - https://example.org
```

By default a turn has 12 model requests. Screenshot-guided Mac input can
use up to 12 additional requests, one per returned action frame, to check
the result or reconsider a changed screen. Setting `calls` or
`REFLEXIO_CALLS` explicitly caps the whole turn, including these checks.

Copy the repository's `.env.example` to the data directory as `.env` for nonsecret overrides. Process variables take precedence. Keep provider credentials in the OS credential store: the Keychain on macOS, or a Secret Service keyring such as GNOME Keyring or KWallet on Linux. On a Linux server without a keyring, **Settings → AI providers** shows **Keyring unavailable**. Start the service with `--session-key` to use a key that is not saved. OTLP export is off by default. To enable it, set `REFLEXIO_OTLP_ENDPOINT` to an OTLP/HTTP traces endpoint. Local history works independently of the exporter.

## Personal instructions

Reflexio works with its built-in prompt on a fresh install. To add standing instructions,
edit `~/.reflexio-agent/AGENTS.md` or run `reflexio-agent setup --instructions` to create
a starter. With `REFLEXIO_HOME` set, use that directory instead. The starter command
preserves an existing file. Use a regular UTF-8 file up to 16 KiB.

For example, write “Ask before booking a restaurant.” The host reads the file at the
start of each chat turn, including resumed conversations, and shares that snapshot with
delegated agents and workflow steps. Edits take effect on the next turn across desktop,
web and terminal. Personal instructions are sent to your configured chat model. Memory
extraction and tuning use their own prompts.

## Working context

Reflexio assembles each turn from the journal. It keeps recent exchanges
together and selects earlier excerpts when space is tight. Missing details
can still exist in history. Check mutable facts in Tasks or Notes. Control
[cross-chat recall](chat.md#search) separately.

| Problem | What to check |
| --- | --- |
| The server rejects long prompts | Set `context_window` in `config.yaml` to the serving limit in tokens (minimum 4096) and restart. Remove it to restore [model defaults](../src/reflexio_agent/context/budget.py). Estimates vary by tokenizer. |
| A large result was shortened | The agent can page through it with `read_result` during that invocation. Save paths or message IDs for later use. Temporary references expire and cannot pass between workers. |
| A turn seems to miss evidence | On the host enable **Settings → General → Developer options → Context diagnostics**, reproduce the issue, then run `reflexio-agent context SESSION_ID`. Compare estimated pressure and selected sources with reported usage. |

Diagnostics are off by default. They record metadata such as component names
and message IDs in the local journal. In a chat context record, `catalog` lists
memory matches and `discovery` lists resource previews that fit the prompt.
An item can appear without being used. Turning diagnostics off leaves existing records.

## Profile storage

Stop older clients and the service before upgrading. Make a complete backup,
including hidden files and any separately connected Notes folder. The first
command that opens the profile migrates it automatically. Use
`reflexio-agent interface list` to open it without starting chat.

| Location under the profile | Contents |
| --- | --- |
| `AGENTS.md`, `config.yaml`, `.env` | Instructions, preferences and overrides |
| `sessions/`, `memory/`, `skills/`, `tools/`, `workflows/`, `subagents/` | Conversations and reusable components |
| `sessions/<id>/artifacts/*.patch` | Verified coding patches for host review. They stay with the original conversation. |
| `tasks/`, `notes/`, `personal/`, `interfaces/` | Portable files and installed pages |
| `interfaces/<name>.html` | Personal interface source. Keep the file with the profile to reopen it. |
| `.internal/state/interface-access.json` | Owner approval and workspace sharing for exact page revisions. Missing approvals leave scripts and sharing off. |
| `memory/*.md` | Personal and other facts, including the optional `display-name.md`. Profile and Dashboard read the same files. |
| `.internal/state/profile-view.json` | Optional photo and keys shown or hidden on Profile. An older `profile.json` is ignored and left in place. |
| `.internal/state/` | Permissions, notifications (including local assistance settings, explicit rules, hashed occurrence IDs, deferrals and handoff attempts), usage, task metadata, pins, connection and desktop preferences |
| `.internal/state/mail-accounts.json` | Local mailbox labels, provider, grant keys and access levels. Mail content stays with the provider. Native refresh credentials use the OS credential store. |
| `.internal/state/calendar-accounts.json` | Selected calendars and the planning window, including permitted event titles. The mail and calendar locks coordinate changes in this same folder. |
| `.internal/state/notes-default-eligible` | Marks a new profile eligible for automatic Notes setup. An explicit disconnect takes precedence. |
| `.internal/state/dictation.json` | Host speech model, language, cleanup mode and approved vocabulary. A personal `dictation.json` at the profile root stays untouched. |
| `.internal/history/`, `.internal/learning/`, `.internal/workspaces/` | Capability revisions, learning candidates, `.internal/learning/jobs/` recovery records and chat working files |
| `.internal/trash/` | Previous and removed task files |
| `.internal/indexes/`, `.internal/runtimes/`, `.internal/voices/` | Search index, desktop and optional local AI runtimes, model weights and downloaded voices |
| `.internal/locks/`, `.internal/logs/` | Profile locks and migrated service logs |

The connected Notes folder holds Markdown, including optional `Inbox/`,
`Topics/` and `Archive/` folders. The passage index lives in service memory.
Enabling semantic search stores the model in the host Hugging Face cache.
Changing folders clears that preference. Review dismissals and the draft
suggestion preference live in browser storage. Removing the Notes page
removes its installed view files. The standard package retains the factory
view for offline restoration. The folder, settings and chat history survive.

Notes and personal collections keep their own trash. Existing certificate paths,
`personal-integrations.json` and unrecognized entries stay in place. Paired
clients use the service computer's data. No manual move on the iPhone is needed.

If interrupted, reopen the profile to resume. If Reflexio reports a conflict,
stop all processes, back up both versions and move the conflicting entry aside
before retrying. Check your data before discarding any copy. Update scripts that
read internal paths. Avoid running older releases against an upgraded profile.
To roll back, restore your complete pre-upgrade backup in a separate directory
and point the older version there with `REFLEXIO_HOME`.

## Owner access

Keep host administration available locally. Each owner origin must belong to a
single trusted host. Protect DNS and TLS as well as the physical host. A synced
passkey may enroll another device after you disconnect one. If its provider is
compromised, reset the owner credential. Keep the host keys private.

On the computer running Reflexio, open the desktop app or the authenticated
local web app. Choose **Settings → Devices → Create passkey**. A paired
device cannot start setup. On a provisioned Mac, approve the system sheet. If setup is
interrupted, retry or choose **Use browser**. Other desktop builds use the
browser. Copy the address under **Passkey ready** to sign in on another device.
Expand the computer name to see its local address and host command status.
To disconnect a device, choose **…** (Manage connection) on its row, then
**Disconnect**.

For local recovery stop the service. From a host terminal with administrative
access run `reflexio-agent reset-remote-access` against the intended profile.
Confirm the reset and authenticate. This removes the registration and device
access. Remove obsolete passkeys separately and enroll again from Devices.
Keep an independent backup of the profile for recovery after loss of the host.

A remembered phone retries sign-in once if the connection drops. If the
computer running Reflexio is still unreachable, choose **Try again** when the connection returns.
**Connect with passkey** signs in a new or no longer remembered device.

### Keychain access while away

While you are home, start the service as you usually do and send a short
test message from your phone. Check any Keychain prompt on the Mac. If you
can verify both the requesting app and the provider credential, macOS may
offer [Always Allow for that item](https://support.apple.com/guide/mac-help/kychn002/mac).
Leave unfamiliar requests denied. A locked keychain can still require your
Mac password. A Reflexio passkey only signs you in to Reflexio.

### Remote desktop from a passkey device

On a Mac with owner access, Reflexio includes a viewer for the main display.
It uses the existing HTTPS owner connection. It gives you control over other
apps too. Enable it only for devices you control. A local network pairing,
an ordinary chat session or an agent's Computer Use approval is insufficient.

1. Sign in on your phone with your Reflexio passkey. On the Mac, open
   **Devices** or type `/devices`. The older `/remote` shortcut also works
   and opens a separate access manager if you removed Settings. For missing
   Accessibility or Screen Recording access, choose **Open settings** in Devices.
   Without Devices, open **System Settings → Privacy & Security** on the Mac
   and select the missing permission. Confirm any system requests yourself.
2. Open **Remote desktop** in the phone sidebar. Match the code shown there
   with the iPhone row on the Mac. Switch on **Remote desktop** for that
   device. Access is effective immediately. Switch it off to revoke access.
3. On the phone, open **Remote desktop** in the sidebar or type `/remote`
   in chat. Verify your passkey. If you left setup open while granting
   access, choose **Start remote desktop** to begin verification.
   Tap to click, swipe vertically to scroll, or select **Double-click**
   before tapping. Pinch in or out from 1× to 12×. Keyboard and screen reader users can toggle **Zoom** between fit and 4×. Drag to pan.
   Check the focused field before typing. The eye shows only what you type
   next. The preview stays visible through pauses. Backspace updates it.
   Return, navigation, leaving the field or losing control clears it and
   restores masking. Check the Mac for the actual result.
4. Choose **Chat** to pause, then **Return to desktop** before the countdown
   ends to continue without signing in again. The Mac can end control earlier.
   Choose **Disconnect** to end control. Moving the pointer, clicking,
   scrolling or typing on the Mac ends remote control immediately. Changing
   displays also stops it. Chat stays signed in. Choose **Reconnect** and
   verify your passkey to start a new desktop session. The desktop view and input are
   separate from chat history and the model. Anyone looking at your Mac
   can still see the display. Avoid capturing sensitive content in chat.

Brief connection failures pause input while the phone requests a fresh
image. Pinch to zoom in for sharper text. On slow connections the viewer
can switch to smaller images. When the desktop settles, it tries a sharper
picture without changing your zoom or position.
If the Mac rejects input because the picture expired, the phone
discards that action and any queued input, then refreshes the picture.
Check the focused field and its contents before continuing.
A lost reply to a tap or keystroke stops control. Check the result
before repeating the action.

Switching apps hides the picture and sign-in form and cancels queued input.
After the first picture, **Pause limit** sets how long you can switch apps
or return to chat on this device. Choose 10 seconds or 1, 3 (default) or
5 minutes. The timer under the display name shows the time left in the five-minute
session. Pausing cannot extend it.
During sign-in or a task handoff the app switch limit stays at 10 seconds.
Control waits for a fresh picture. An interrupted system prompt may need
another attempt. Leaving for longer, closing the page or choosing
**Disconnect** ends the connection. The five-minute limit still applies.
**Disconnect ends remote control. macOS controls screen locking.** This also
applies when you unlock the Mac remotely. Apple Screen Sharing may lock
the Mac immediately when the connection ends, including after a network
failure or pause expiry. Use **Chat** for a temporary switch. Anyone nearby
can use an unlocked Mac. To secure it immediately, choose **Apple menu → Lock Screen** on the
Mac before disconnecting.

#### Sign in when the Mac is locked

This optional feature is for a running Mac with your user session still
logged in. Keep the Mac awake, connected to power and online. It cannot
start a sleeping or powered-off Mac, or unlock FileVault after a restart.

1. On a trusted network, open **System Settings → General → Sharing** on
   your Mac. Enable **Screen Sharing** for **Only these users** and select
   just your own account. This also enables network access to Apple's
   service. Leave guest requests and the separate VNC password off.
   Don't forward the Screen Sharing port on your router.
2. In Reflexio **Devices**, enable **Remote desktop** for the matching
   phone. Choose **Allow Mac sign-in**. Existing
   device grants don't include this permission.
3. When the Mac is locked, open **Remote desktop** on your phone and
   verify your passkey. **Mac sign-in** shows the Mac account name. On
   iPhone, tap the password field, then **Passwords** above the keyboard.
   Choose your saved Mac login, check the account and tap **Sign in**.
   You can also enter the password manually. Never enter credentials in chat.
4. **Mac · Screen Sharing** shows the session Apple provides. If you see
   the Mac lock screen, sign in there yourself. These are separate checks.
   Reflexio doesn't store your password or replay it on the remote screen.
   Screen Sharing can wake the display and Reflexio keeps it awake during
   the connection. People nearby may see it. If no picture arrives, control
   stops. The agent cannot see the session or send it input.
5. **Disconnect** when finished. If the network drops, the Mac can take up
   to 12 seconds to detect the loss after sign-in.

To revoke, choose **Remove Mac sign-in** on the Mac or turn off **Remote
desktop** for that device. Turning either off ends its active connection.
Apple's Screen Sharing setting is independent. Turn it off separately if
you no longer need it.

#### Resume a chat waiting for provider access

On an approved iPhone, **Take control** appears when the initial provider
lookup is taking longer than usual. The Mac keeps the original request and
its attachment in memory for up to five minutes. If you already receive
iPhone task alerts, you can get an attention alert without chat contents.

1. Tap **Take control** in the affected chat and verify your passkey.
   The Mac view opens directly. Check the app and requested item before
   responding to any prompt. Keep passwords out of chat.
2. Wait for the lookup to finish. **Resume** returns control to the agent
   and checks the original result. A denial or failure ends the turn.
3. **Disconnect** leaves the turn paused. On that phone, find the chat in
   **Sessions**. A new chat appears as **Waiting for provider access**.
   Return before it times out or use **Stop** to cancel it. Stopping a turn
   cannot dismiss a system dialog.

When the action says **Stop and take control**, the agent cannot pause
safely at that point. This cancels the turn. Review any previous actions
before sending again. Keep the chat open to preserve unsent attachments.

Test the connection before leaving home. Keep the Mac on, logged in,
unlocked, awake and connected, with Reflexio running. **Settings → General
→ Start at login** helps after you sign in. The device grant survives an
app restart. The first frame has a 30-second connection window. A live session ends
after five minutes or twelve seconds without contact outside a confirmed pause. Reconnect with your
passkey. Other active chats, terminals and window sharing can prevent
a connection. A locked screen or a protected
system dialog may require someone at the Mac. Never put passwords in chat.

## Mail and events

In the desktop app or a local web chat on the host, open **Settings → Personal
data → Connected mailboxes**. Choose Gmail or Outlook and select **Connect**.
Complete sign-in in your browser. Connect calendars separately under
[**Settings → Tasks → Connected calendars**](#calendar-availability).
Each connection grants access to local chats on this host. A paired device
cannot add an account, query a mailbox or approve a change. Full workspace
clients may see shared chat history and the Tasks schedule.

- **Read only** is the default. Try “Check my Outlook email from Alex and
  tomorrow’s Google Calendar. What should I prepare?” The agent can search
  messages, read excerpts and inspect drafts. Name the account if you use
  several. Gmail accepts Gmail search operators. Outlook accepts keywords.
- **Manage mail** adds saving, replacing and discarding plain-text drafts,
  marking messages read or unread, archiving and moving mail to Trash or
  Deleted Items. A received message's text cannot be edited. Review the
  account and exact change before approving. Discarding a Gmail draft is
  permanent. Use the mail app for Gmail drafts with a different sender address
  and for drafts with rich formatting or attachments.
- Ask for a send card to compose a new message to one recipient. Editing the
  card leaves saved drafts alone. Only the local user can confirm **Send**.
  Outlook can accept a request before delivery completes. Check Sent if the
  outcome is unclear. Never resend until you verify the first attempt.
- With **Manage events**, ask to create a private timed event without guests,
  move it or delete it. Chat and Tasks share the selected calendars, schedule
  window and edit restrictions below. Changes require one-time confirmation.
  Use **Sync now** after an external change or if a refresh fails.

Reflexio looks up relevant mail on demand. Message excerpts and selected
event details can reach the AI provider. Replies, reviewed actions and
composed messages may appear in chat history. Mailbox connection alone
doesn't import your inbox into memory. Ask explicitly to remember a preference.

Under **Manage account**, reconnect to change access or disconnect to remove
the local connection. A new connection invalidates pending approvals and
send cards. Revoke the provider grant separately. The [original Gmail
integration](chat.md#gmail) has an independent read grant under Personal data.
A gog sign-in also remains available to other apps using that CLI.

### Mail provider setup

Use the [desktop client setup](#publisher-setup) below. Enable the Gmail API
for Google. Reflexio requests `gmail.readonly` or `gmail.modify`. For Microsoft
Graph, allow delegated `offline_access` and `User.Read`, plus `Mail.Read` or
`Mail.ReadWrite` and `Mail.Send`. Connecting a calendar never grants mail access.

For an existing [gog](chat.md#gmail) installation, keep the services you
already use when renewing your Google login. For example, to enable mail
management alongside an existing calendar and send grant, run

```sh
gog auth add you@example.com --services gmail,calendar --gmail-scope readonly --extra-scopes=https://www.googleapis.com/auth/gmail.send,https://www.googleapis.com/auth/gmail.modify
```

Run `gog auth list --check` to verify the login before connecting. Keep
credentials and sign-in codes out of chat.

## Calendar availability

### Connected accounts

For [proactive assistance](chat.md#proactive-assistance) alone, an owner
can preview a signed-in Google primary calendar for today and tomorrow.
This stores the selected address with the watch and creates no calendar
mirror. Use Tasks for calendar selection, availability limits or planning.

On the host, open **Settings → Tasks → Connected calendars**. For another
account, expand **Add account**. Pick a source if several are available,
choose access and select **Connect**. Complete sign-in on the host.
Each account starts with its current access level when reconnecting.
Under **Manage account**, select one or more calendars and save. The
default is the primary calendar. Reconnect to refresh the calendar list.
Disconnect removes local state and the saved refresh credential. Revoke
the provider grant separately in your Google or Microsoft account.

- Availability only keeps time ranges and omits titles. Google uses free/busy.
  Outlook requests basic access and selects timing and availability fields.
- Read only adds event titles for Day, Week, meeting preparation and alerts.
  Full workspace clients can see the same schedule. Limited clients cannot.
- Manage events enables explicit host edits to individual timed events
  without guests. Choose **New event** in Today or Calendar, or use
  **Add to calendar** in task activity to copy a single occurrence.
  The event is independent. Changing the task later leaves the event intact.
  Planning, applying or undoing a plan never modifies external calendars.
  Open an eligible event in Day or Week to edit or cancel it. Use the
  provider for invitations, recurring series and all-day edits.

The host checks for updates about every four minutes for a ten-week
window beginning two Mondays before this week. Failed, out-of-range or
stale data (over 15 minutes) stops planning. Use **Sync now** to retry.
The host stores selected event times, identifiers, sync cursors and
optional titles in its private profile. Avoid importing the same schedule twice.

### Publisher setup

Configure the agent server environment before starting the app. Users
sign in with their own accounts. No user app registration is needed.

- Enable Google Calendar API and register a desktop OAuth client. Set
  `REFLEXIO_GOOGLE_CLIENT_ID` and `REFLEXIO_GOOGLE_CLIENT_SECRET`.
  Separately, existing host `gog` calendar accounts are available without
  this setup. The CLI retains its existing grant and can retrieve full
  events even when Reflexio discards titles. Disconnect leaves that CLI
  grant untouched.
- Register a Microsoft public desktop client for personal and organizational
  accounts with loopback redirect `http://localhost`. Set
  `REFLEXIO_MICROSOFT_CLIENT_ID`. Support delegated offline access and
  Calendars.ReadBasic, Calendars.Read or Calendars.ReadWrite as selected.
  An organization may restrict user consent.
- Native flows use PKCE, a loopback listener and the OS credential store.
  Google event sync uses sync tokens and Outlook uses Graph delta on
  the default calendar. Other sources refresh a bounded window.

### Optional local files

Create `calendars/` in the agent profile (normally
`~/.reflexio-agent/calendars/`). Save or sync UTF-8 iCalendar files there
using a local connector or calendar export. Use regular files ending in
`.ics` up to 5 MB each. Replace files atomically when possible. Removing
a copy removes its availability on refresh. Reflexio reads these files
without modifying the source or logging into a calendar provider.

Use VEVENT entries with a start and end or duration. All-day dates and
daily, weekly, monthly and yearly recurrence are supported. Transparent and
cancelled events leave time free. Invalid files or unsupported high-frequency
rules block planning. Range overrides such as THISANDFUTURE also require
a fresh export with individual occurrences. Alerts still use valid files.
Times use the host clock. A meeting crossing a repeated daylight-saving
hour conservatively reserves both possible local times. Full workspace users
can see event titles and times. Asking the agent about availability or
preparing a meeting can send those details to the configured AI provider.
Limited task sharing excludes calendar and private planning data.
