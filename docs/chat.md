# Using chat

[Pair a device](#open-the-same-agent-on-a-phone-or-another-laptop) · [Voice and models](#model-effort-and-dictation) · [Search](#search) · [Files](#attach-files) · [Browser](#use-a-website) · [Personal data](#personal-data)

## Desktop app

Follow the [quickstart](../README.md) to start a local service. The CLI
desktop launcher downloads and verifies Electron on first use. On Linux
it can also open the browser. Open **Devices** or type `/devices`
to verify the host or **Switch agent**. Conversations and running work stay
on the original host.

Under **Sessions**, pinned chats come first, followed by your ten most recent
unpinned chats. Choose **View all** for the full history. A bell means the
agent needs your attention. A lock indicates a provider access check. A
progress ring, wrench, branching lines or terminal symbol shows work in
progress, a tool call, delegated work or a background terminal job. Hover
over a chat for details. The pin or chat bubble returns when work ends.

### One-time alarms and reminders

Ask “Wake me up tomorrow at 8” or “Remind me to water the plants at 9 AM.”
For a clear one-time request, keep chat open until the card shows **Scheduled**.
Reflexio sets it on the device you asked from, even in a shared conversation.
“Set a timer for twenty minutes” starts a one-time Reflexio alarm on your
phone or desktop. It rings after the requested duration and does not add
a timer to the Clock app. For a notification, try “Notify me 10 minutes
before my 3 PM meeting.” Give the time if Reflexio can't see the event.
A task or calendar entry alone doesn't request an alert.

| Destination | What to expect |
| --- | --- |
| [iPhone](../ios/README.md#alarms-and-reminders) | Allow iOS access the first time. Once scheduled, the alert works even if the app closes. |
| Mac or Linux desktop | Keep Reflexio running and the computer awake. A reminder uses system notifications. An alarm also plays the system beep until stopped, for up to a minute. |
| Browser | A reminder appears in this tab while it stays open. Use a native app for alarms. |

To use another device, name it in the request and review there. Each
destination uses its own local time. Only clients with full workspace access
can request alerts elsewhere. Older apps, uncertain requests, stricter action
policies and interrupted handoffs can also require review. **Scheduled** means
the device accepted it. Volume, Focus and
notification settings can still affect delivery. Look under **Devices →
Alarms & reminders** or ask in chat to review or cancel. With Settings removed,
use **Agent details → Alarms & reminders**. Until the destination
accepts a change or cancellation, the earlier alert may still ring. Disconnecting
a device or deleting a chat leaves confirmed alerts in place.

### Settings from chat

On the computer running Reflexio, choose **Set up Reflexio** after connecting
your AI provider. Later, ask “Help me set up Computer Use” or type `/setup`
for the same choices without contacting a model. You can start chatting
without granting extra permissions.

- **[Set up local AI](configuration.md#local-or-self-hosted-models)** works
  before sign-in. Ask for a fast, balanced or higher-quality local model
  in a connected chat, or choose the priority yourself without contacting
  the current provider. Only the host can approve installation and switching.
- **Computer Use** on Mac shows which app needs Accessibility to click and
  type, and Screen Recording to see windows. Your provider may receive
  screenshots. Choose **Open System Settings** for a missing permission.
  Return to chat to recheck it. You can revoke it in the same macOS pane.
- **Voice** checks microphone access for dictation and voice chat.
- **Notifications** lets you choose task alerts, reminders and sounds.
  Use **Send test notification** in the desktop app to check delivery.
- **Calendar** connects a primary calendar to Tasks. Choose availability
  only or read-only events. To review when the agent asks to read, use
  `/settings read.calendar ask`. **Proactive assistance** covers sources and timing.
- **Gmail** checks one local account. Ask to connect Gmail and Google Calendar
  together or enter `/settings setup google` to reuse one login for both.
- **Browser** tests an isolated browser on a blank tab before switching.
  Signed-in Chrome still requires its extension and pairing.
- **Notes folder** finds local Obsidian vaults and lets you choose another
  existing folder. It does not enable workspace-wide file access.
- **Speech model** prepares dictation and Companion without recording audio.
- **Remote desktop** opens Devices on a supported Mac. From a paired
  phone, choose **Take control** on a supported setup card, verify your
  passkey and choose **Review setup** in Reflexio on the Mac. Sign in
  privately there and disconnect when finished. Remote desktop must
  already be enabled for that device. A pairing alone cannot configure the host.

If a connection drops during setup, choose **Check progress** before retrying.
Cancellation can stop a pending switch. Downloaded files, installed clients
and completed third-party sign-ins may remain. For other apps, an optional
[setup skill](skills/assisted-setup/SKILL.md) describes how to help through
the existing Terminal and Computer Use controls.

Choices depend on the host and client. Opening the guide sends no
message, and viewing a previous reply never requests access.

Ask “Mute notification sounds”, “Set quiet hours from 10 PM to 7 AM” or
“Ask before reading my contacts”. Choose **Review change** to see the
current and proposed values, scope and any effect on privacy. **Apply** saves
that one change. **Cancel** leaves the preference alone.
If the value changes on another device, review it again. Personal data
rules apply to local chats on the host. The model never receives the
permission list through a card.

Use `/settings access` for a list of permissions in chat. Pick a field to
inspect it, change the selection and choose **Apply**. A passkey device
can set the existing personal data rules and desktop alerts. Host-wide
action review, website defaults and Mac controls require the host. On the
phone, the card shows the path on that computer. A phone cannot delegate
terminal approvals to itself.

You can also type a command directly in graphical chat, even with no
model connected. Omit the value to review the choices. Try
`/settings sound off`, `/settings quiet 22:00-07:00`,
`/settings read.contacts ask` or `/settings assistance`.

For CLI approvals, ask “Use AI review for terminal commands” or enter
`/settings terminal`. Pick the scope and choose **Apply**. This changes
**Settings → General → Terminal permissions** on this client for future
commands. AI can run a command without asking, ask you or block it. A
pending command still needs its original decision. If AI review is
missing, check [device authorization](tools-and-memory.md#approved-commands-on-the-service-computer).
The host’s **Action review** policy still applies.

To open the
original controls, use `/settings`, `/settings voice` or
`/settings providers`. Enter credentials only in the account setup flow.
From a passkey device you can use [Remote desktop](configuration.md#remote-desktop-from-a-passkey-device)
for host-only steps if you've already enabled access. iPhone system
permissions stay in **Permissions** on iPhone.

### Desktop notifications

Keep the desktop client running and connected. Test alerts under **Settings →
Notifications**. Expand **What you receive** to choose alerts and **Previews
and interruptions** to change what appears while you chat or on the lock
screen. On Mac, allow Reflexio Agent in System Settings. Linux uses
the desktop notification service. Enabling previews can expose content on
the lock screen.

| Alert | When it appears |
| --- | --- |
| Morning brief | Due and overdue personal tasks at the end of quiet hours. Empty days stay silent. |
| Check-ins | Newly due tasks, grouped per check. Completed tasks and delegated work are excluded. |
| Your tasks | Chat finishes, stops or needs approval. Normally silent while viewing that conversation. |
| Reminders and watches | Scheduled reminders bypass quiet hours. GitHub watches start paused. The first successful check establishes a baseline. |

Type `/notifications` in graphical chat to control delivery
and enable, pause or remove a schedule. This works with Settings removed and
without a working model. The same schedules appear in **Settings → Notifications**.

When a connected workspace app is active, general updates such as briefs and
check-ins can appear there without a message preview. Explicit alarms and
reminders stay on their chosen device. Repeating schedules and watches
stay on the host.

Quiet hours default to 10 PM–8 AM on the host. Deferred notifications are
grouped. Missed repeats collapse to one when the app reopens.

### Proactive assistance

On the host or an [authorized device](#workspace-access), choose **Proactive
assistance** under `/notifications` or **Settings → Notifications**. Select
sources and a brief time in the host computer's time zone. Choose
**Preview** or **Allow and preview** to check once. The preview shows urgent
alerts first, then the daily brief and its scheduled time. Open **More in your
brief** for the remaining items. Tap any item for a suggested next step.

**Enable assistance** starts regular checks while Reflexio Desktop is running.
**Edit** changes sources or delivery. Applying changes pauses checks until
you enable them again. **More options** holds Gmail filters, quiet-hour
exceptions and calendar management.

| Source | What gets checked |
| --- | --- |
| Tasks | Overdue, flagged, high priority or due for review, including prerequisites blocking work due today or tomorrow. |
| Google Calendar | The primary calendar of a Google account already signed in with `gog` on the host. Read-only, today and tomorrow on the host clock. No Tasks sync. |
| Connected calendars | Today and tomorrow on calendars selected in [Settings → Tasks](configuration.md#calendar-availability), including Google, Outlook and local iCalendar files. Availability alone provides no meeting details. |
| [Gmail](#gmail) | Inbox senders and subjects from the last two days. Filter by subject or match authors or topics separated by commas. Filter alarms by name so recoveries match too. |

On the host or a passkey device, turn on **Google Calendar** or **Gmail**.
Check the displayed address. **Allow and preview** grants read access for
previews and enabled checks. Chat permissions stay unchanged. **Stop**
removes assistance-only access. In Preview, choose **Edit → Stop**.
To remove one source, switch it off and
preview again. Existing all-chat Gmail access has its own
[revocation control](#privacy-and-delivery). Accounts linked in Tasks
use **Connected calendars** and keep their selection and privacy settings.

For urgent alerts and briefs on this iPhone, open **iPhone alerts** and
choose **Enable alerts and briefs** in Permissions. This requires a passkey
connection and [Apple push setup](../ios/README.md#optional-iphone-updates).
The notification contains only the kind of update. Tap to review current
items in Reflexio. Chat updates and iPhone alarms have separate controls.
By default the opt-in ends on disconnect or host restart. In **Edit**, turn on
**Keep alerts after restarts** to remember this phone. This stores the push
token on the host, separately from its sign-in. Turn the switch off for
session-only delivery. Turning off iPhone alerts or removing the device clears it.

When you preview Google Calendar and Gmail together, Reflexio can match a
confirmation subject such as `AB123 booking confirmed` to one upcoming
timed event. Review the account, sender, reference and cutoff. Select
**Follow updates** to allow matching message reads for that event. Ambiguous
matches stay out of the suggestions. Open **Event updates → Stop following**
to revoke this access and continue checking your original sources.

For manual setup, select **Follow event updates**. Enter a unique
reference such as `AB123`, the sender's exact address,
and optionally a Markdown path relative to your notes folder. Preview one
timed event today or tomorrow. Its title must include the reference and
matching subjects must start with it. Without this choice only inbox headers
are checked. With it, Reflexio reads up to 12 matching notices in the inbox
and can check the selected note for a time conflict. This additional check
runs on the event day until the original end or midnight on the host, whichever
comes first. Other selected sources keep their normal schedule.

Supported English notices include `AB123 boarding pass available` with
`Boarding starts at 10:50, Terminal 2, Gate A4` in the body,
`AB123 gate changed to F8`, `AB123 revised arrival 17:55`,
`AB123 appointment moved to 14:30`, room and platform changes,
delivery delays, deadline moves and cancellations. A note like
`Pickup leaves at 18:15. Allow 25 min.` gives a ready time of 18:20
and flags the pickup. Use same-day 24-hour times in the same local time
zone for these comparisons. Other wording or missing evidence can go
unrecognized. Check the original source before acting. Sender addresses
can be misleading, and mail delivery can lag behind live changes.

Checks use local rules by default. In **More options**, **Match related mail**
asks an already running local Ollama server at `127.0.0.1:11434` with
`qwen3.5:4b` to compare up to 16 recent, otherwise ignored subjects with up
to 12 interests from your topics and selected task and event titles. Use
only with a trusted local installation. This option never downloads a model.
A possible match can enter the brief. It cannot trigger an urgent alert or
override a saved correction. If matching fails, the rules still run.
Insurance updates, invitations and topic matches usually go into a single
daily brief. Production alarm subjects such as `ALARM: "prod-api"` get a
separate urgent notice. A matching newer `OK` clears that alarm. Verify
the report in CloudWatch. Mail can be delayed or misleading, so keep your
existing incident paging. **Review only** items never send a notification.

Checks run about once a minute. Open **Sources** for each last successful
check in host time and the number of items to review. **Partial** means some
checks failed. A quick connection failure gets one retry. Other failures wait
for the next check. Narrow the subject filter if the inbox exceeds 1,000
messages. Urgent alerts and a partial brief can still arrive. When the
missing sources recover, a single follow-up brief can include remaining
items. Choose **Check now** to refresh the review. **Allow notifications** and **Reminders and watches**
must both be on. Quiet hours apply unless you allow urgent interruptions. If your chosen
brief time falls inside quiet hours, the daily brief uses the end of quiet
hours instead.
Desktop previews follow your lock-screen preference. A notification attempt
does not establish that you saw it.

Tap an item to snooze it for an hour, dismiss it or **Change delivery**.
**Apply** changes just that item. To set a rule for the displayed group,
choose **Set group default** and **Save rule**. Other items keep any
individual overrides. Remove the rule under **Saved rules**. These controls leave tasks,
messages, calendar entries and existing reminders unchanged. Completed
tasks and canceled events disappear at the next check. **Stop** ends
regular checks and keeps the other source settings for the next preview.

### Keep Mac awake

On the Mac running the service, open **Settings → General → Keep Mac awake**
in desktop or web chat. The setting takes effect immediately and survives
service restarts.

| Mode | When Reflexio prevents idle sleep |
| --- | --- |
| Off (default) | Never. Your Mac follows its usual sleep settings. |
| While working | During an active chat turn, a delegated task run or a background terminal job managed by the service. |
| While service runs | Even between tasks or with the chat window closed. Choose this for overnight schedules. |

The display can turn off and the screen can lock. Leave the service running,
keep a laptop lid open and connect power for overnight use. Keeping a Mac
awake uses more battery. Reflexio cannot run during actual system sleep,
wake a sleeping Mac, unlock it, answer approval prompts or extend job timeouts.
A separate terminal CLI session does not trigger **While working**.

### Permissions

Use **Settings → Permissions** on the host to request or review access.
On Linux, testing the microphone briefly opens it. Check browser and
system sound permissions if recording fails.

On Mac, check the app named in the permission row. When a terminal starts
the service, granting access to that terminal can affect every command it
launches. After changing Full Disk Access, reopen the terminal and restart
the service. Microphone and notification permissions belong to the client.

For **Local network**, choose **Open settings** and check **Privacy & Security →
Local Network**. The **Managed by macOS** badge stays the same with the switch
on or off. If the listed app is missing, try connecting to a local device
from Reflexio so macOS can ask for access.

If **Accessibility · Reflexio Agent** shows **Denied** while the switch is on,
macOS may have saved access for an older build. Remove the entry from the
Accessibility list (called **Device Control and Data Access** on some Macs),
add **Reflexio Agent** from Applications, enable it and click **Refresh**.
If it still shows **Denied**, quit and reopen Reflexio to restart its local service.
This removes only the permission entry. It keeps the app and your chats.

## Open the same agent on a phone or another laptop

Keep the host awake and both devices on the same trusted private network.
HTTP exposes messages and credentials on the network. Prefer HTTPS for
sensitive work. Pairing shares history, including content previously quoted
from private sources.

**Installed Mac app**

1. Click the laptop-and-phone icon beside Dashboard or open **Settings → Devices**. Enable **Allow connections on local network**.
   This persists across restarts. Turn it off before joining an untrusted network.
2. In the iPhone app, tap **Scan QR code**. For browser access, use the phone camera. Confirm the matching
   number. Keep the single-use invitation private. It expires after five minutes.
3. For manual pairing in a browser, enter the host address and **Manual pairing code**.
   A bare address uses HTTP. Regenerating the code invalidates unused
   invitations. **Disconnect** ends a pairing. Disabling sharing ends them all.

**Terminal service**

Stop a local-only service first. Run `reflexio-agent service start` and open
the **Same network** address on the other device. Enter the six-digit
**Pair code**. Use `--lan` to require sharing. If the address is missing,
check the host firewall, Wi-Fi address and guest network isolation.

![Host address and manual pairing code](images/pair-device.webp)

A separately started service controls its own sharing, even when the desktop
app connects to it. Stop that service and reopen the app to use the app’s
switch. After a restart, use the new links and codes.

### Workspace access

Open **Settings → Devices** on both the host and the paired client. Match the
12-character code shown on the client with the row on the host before choosing
**Grant access**. The code identifies a connection, even when the same browser
appears twice. Choose **Check again** on the client or wait for its next refresh.
HTTP sends data and connection credentials in clear text. Prefer HTTPS.

| Access | What it allows |
| --- | --- |
| Paired | Shared chat and dashboard. Optional limited Tasks access when the host enables sharing in Settings → Tasks. |
| Full workspace | Also read, edit and delete connected notes and tasks, summarize sessions and delegate work. |
| Full workspace with notification access over HTTPS | Also change desktop alerts, manage schedules and preview or configure proactive assistance with tasks, calendars and Gmail authorized for all chats. Watches with assistance-only Google Calendar or Gmail access require a passkey or the host. |
| Owner passkey | Includes workspace and notification access. Can change local-chat permissions for the current personal data sources. |
| Host | Also manage devices, AI credentials, the Files folder, automation and server permissions. |

To manage notifications on a Wi-Fi pairing, match the code on the host
under **Settings → Devices**, grant workspace access over HTTPS, then
choose **Allow notifications and assistance**. Refresh **Notifications**
on the paired device. Choose **Revoke notification access** to keep chat
and workspace access. Revoking the workspace or restarting the service
also clears this paired grant. Previously saved settings keep working.
For a passkey device, use **Disconnect** to remove the device.

### Control Mac apps from a trusted device

Connect over trusted HTTPS. On the Mac, match the device code in **Settings →
Devices**, grant workspace access, then choose **Allow Computer Use** and
confirm the code. On the phone choose **Check again**. The role now includes
**Computer Use**. Only grant this to devices you trust to read and operate
your apps. Model results may appear in shared chat history. Approve any new
Mac app access on the host. The phone cannot change those permissions.

Choose **Revoke Computer Use** to remove just this grant. Disconnecting,
revoking workspace access or restarting the service also clears it. Plain
HTTP and the separate Watch voice pilot do not grant Mac app control.

When the Mac is locked, a new isolated browser can run without a window.
Manual sign-in still requires a visible browser. Approved commands and files
retain their own access rules. Native work waits up to 30 minutes in the
current turn. Keep the service awake and unlock the Mac to continue, or use
**Stop** to cancel. The chat shows the wait. Configured iPhone push alerts
follow notification preferences and quiet hours. Shared windows must be
selected again after a lock. A restart ends any waiting turn.

Use **Revoke access** on the host to remove full workspace access for future
requests. The client stays paired. Work already started or scheduled continues.
The grant belongs to the browser or app session and ends on server restart.
Reconnecting with a new pairing requires new approval. Other clients can still
see shared chat history, including notes or task details mentioned in chat.

### iPhone dictation over Wi-Fi

In the iPhone app on HTTP, tap the microphone and speak. On-device recognition
adds text to your draft after about 1.5 seconds of quiet. Tap the checkmark
to finish earlier or × to cancel. Only the text reaches the chat page. Use
trusted Wi-Fi because HTTP does not encrypt the chat.

Safari needs a trusted HTTPS connection to use the microphone. On your Mac, copy the Wi-Fi IP address from the printed **Same network** link, then stop the service with Ctrl+C. Install mkcert and issue a certificate for that address. Replace the example IP with your Mac’s current Wi-Fi IP. [mkcert installation and mobile trust instructions](https://github.com/FiloSottile/mkcert#mobile-devices)

```sh
brew install mkcert
mkdir -p -m 700 ~/.reflexio-agent/tls
cd ~/.reflexio-agent/tls
mkcert -cert-file wifi.pem -key-file wifi-key.pem 192.0.2.10
open "$(mkcert -CAROOT)"
```

1. From the Finder window, AirDrop **rootCA.pem** to your iPhone. Keep **rootCA-key.pem** and **wifi-key.pem** private on the Mac.
2. In iPhone Settings, open **Profile Downloaded** and install the certificate. Then open **General → About → Certificate Trust Settings** and enable full trust for your mkcert root. You do this once per root. [Apple’s certificate trust instructions](https://support.apple.com/en-us/102390)
3. Start the service on your Mac:

   ```sh
   reflexio-agent service start --https ~/.reflexio-agent/tls/wifi.pem ~/.reflexio-agent/tls/wifi-key.pem
   ```

4. In Safari, open the printed **Phone dictation** link for the certified IP and enter the **HTTPS pair code**. Tap the microphone, allow access, speak, and tap **Stop and transcribe**. The transcript appears in the draft.

The HTTPS listener uses port 8766 by default. Use `--https-port` to change it. If the Wi-Fi IP changes, issue a new `wifi.pem` and key for the new address with the same mkcert root and restart the service. The ordinary HTTP link still works with its own pairing code.

## Model, effort and dictation

Type `/model` or open **Devices** and select the model below the computer name. Select a model and supported effort.
For custom OpenAI-compatible endpoints, supply the model ID. Switching
accounts can send history to another provider. Only the host can switch providers.

- **Next message** applies once, including a retry. A failed submission keeps your choice. Reloading clears it.
- **This chat** remembers your choice in this browser. Select **Use default** to clear it.
- **Default for all chats** saves the host preference. You can also set it in **Settings → AI providers**. Explicit chat choices take precedence.

### Voice input

| Method | What happens |
| --- | --- |
| Composer microphone | **Stop and transcribe** adds the final transcript for review. Cancel preserves the existing draft. Live previews may change. |
| Desktop shortcut | Set **Dictate to Reflexio** under **Keyboard shortcuts**. Press again to send. Existing drafts, attachments, active replies and the two-minute limit stop for review. |
| Mac insertion | Enable **Dictate into other apps** under **Voice**. Confirm the destination. If Accessibility is unavailable or focus changes, recover the text in the draft. |
| Phone | Tap the iPhone app microphone for on-device dictation or use [trusted HTTPS](#iphone-dictation-over-wi-fi) for Mac transcription. |

Desktop and HTTPS web recording use host transcription. The model downloads
on first use. Supported Apple Silicon hosts with MLX default to Qwen3-ASR 1.7B,
others to Whisper Base. Under **Settings → Voice**, choose the model,
language, cleanup and vocabulary. Enter a name or product per line in
**Personal vocabulary**. You can also correct a short name in a dictated
draft and choose **Add to vocabulary**. This saves it on the agent host for
both dictation and Companion. In chat, the draft and last three user messages
can supply temporary hints, including a matching phrase from a clarification.
Previews never teach Reflexio new spellings.

**Clean** removes some hesitations and restores known spellings such as
“ElevenLabs” when the recognizer returns “Eleven Labs”. It leaves uncertain
sound-alikes alone. **Verbatim** still gives the recognizer vocabulary hints
and skips the cleanup step. For hands-free
conversation and screen sharing, see [Mac Companion](#mac-companion).

## Search

Press **⌘⌥K** on Mac or **Ctrl+Alt+K** on other desktops to ask Reflexio
from any app while Reflexio Desktop is running. In a browser the shortcut
works in the active Reflexio tab. You can also choose **Ask Reflexio** in Search.

In **Settings → Search**, click the keys beside **Ask Reflexio or search**
or **Open search** and press a new combination. Use **+** to add a second
shortcut. The desktop **Keyboard shortcuts** page edits these same bindings.
Browsers may reserve some combinations.

Look at the highlighted row before pressing **Enter**. Type `calc` to
open Calculator directly on a Mac, or `(20 + 4) × 3` to copy 72. Type or
dictate a question to start a small chat. **Cmd/Ctrl+Enter** chooses
**Ask Reflexio** in the unfiltered launcher and opens full chat. You can
also choose **Open chat** after an answer to continue the same session.

On the Mac host, app results show the app icon and location. Type
`setting` or `settings` to open **System Settings**. Choose the row marked
**Reflexio** for this app’s settings, or press **Tab** to search within them.
Try `apple` to see installed apps or `apple music` to narrow the list.
**See more** expands the short list. Use **Search** for grouped results
including chats and files that mention the same words.

Press **Tab** in an empty launcher to see keywords. Type a keyword and
press **Tab** to select it. A chip confirms the scope. For example, type
`find`, press **Tab**, then type `budget` to reveal a file in its folder.
An ordinary sentence such as “find me a restaurant” stays a question.

Use the arrows to highlight an app, file, chat or task. At the end of
the query press **→** or click **…** for actions. **Tab** on a result
attaches it to your next question. Check the chip, type instructions and
press **Enter**. This sends a reference (including the title, ID or path
and any task summary) to the agent. Opening or attaching a result grants
no new access. **Escape** backs out of actions, text and scope in turn.

Under **Settings → Search → Commands**, choose **+** beside a keyword to
give it an alias. For example, add `content` beside `in`, then type `content`
and press **Tab** in Ask Reflexio to search inside files. Select an alias
to rename or remove it. The original keyword still works.

| Keyword | What it does |
| --- | --- |
| `chat`, `task`, `settings` | Search one area of the workspace |
| `open`, `find` | Open a file or app, or reveal a file in Finder or Reflexio Files |
| `in` | Search indexed contents on the Mac or text in the connected folder |
| `app` | Open an installed app on the Mac |
| `delegate` | Create a task assigned to Reflexio on the host. Follow its progress in Tasks. |
| `web` or an available source | Ask the agent to search when you submit. Availability and permissions still apply. |
| `alias` | Enter `w = web` to save a shortcut. Choose an existing alias to remove it. |
| `learn` | Opt into local ranking. Choose it again to turn it off and forget ranking history. |

On the Mac host, **Settings → Search → Search this Mac** includes Spotlight
results alongside workspace files. App discovery works independently.
If Mac file search is busy, Reflexio retries once. If that fails, select
**Try again** or check Spotlight in System Settings. Indexing and macOS
access determine what appears. Supported documents and regular folders can be opened,
revealed or previewed. Search again after three minutes or if a file
changes. Turn the switch off for connected-folder search only. There,
`in` searches Markdown and, with file access, UTF-8 text, CSV, TSV and
.markdown files up to 16 MiB per search.

Aliases and usage counts stay in this browser or desktop profile. Learning
stores action, app, setting and command identifiers and up to 32 app prefix
lengths for 28 days. Queries and file paths stay out of ranking history.
Submitted questions use normal chat history.

For optional multilingual matching, set `launcher_semantic: true` and
`memory_embedding_url` to a local multilingual E5 service (for example
`http://127.0.0.1:8072/v1`) in the host profile's `config.yaml` and reload.
Only literal loopback addresses 127.0.0.1 and ::1 are accepted. This
compares the query with up to 32 note, task and chat titles. Text matches
remain available if the local service is offline.

Use Cmd/Ctrl+K to search across the app and Cmd/Ctrl+F to find text in a chat.
This shortcut searches only. Use the filter button to browse before typing.
Search starts in the current section on Settings, Tasks or Files.
From chat, search for **Add task** or **New note** to start a draft
in a full workspace. On the host desktop, use Cmd/Ctrl+Shift+A for
a task or Cmd/Ctrl+Shift+N for a note. Customize these under **Keyboard
shortcuts**. A single linked task opens directly from chat. With several
open tasks, choose one from the list.

**Automatic recall** can send matching passages from earlier user messages
to the current provider. This can include other active chats originally
held with another provider. Archived chats, attachment turns, tool output
and assistant replies are excluded from this search.

Available in local and full workspace chats. Set `chat_recall: false` in
the host's `config.yaml` to disable the tool. This leaves saved memory and
manual chat search available. The current conversation still provides
[working context](configuration.md#working-context). Forgetting a memory leaves the original chat
intact. Archive that chat to exclude it from future searches by the agent.

## Attach files


| Client | How to attach one file | Image limit |
| --- | --- | --- |
| Desktop or web | Click the paperclip, paste, drop or search for **Attach a file**. | PNG, JPEG or WebP up to 20 MB and 32 megapixels, resized to fit 1 MB |
| Terminal | Use `/attach PATH` or drop a path. Check for **Attached**. Remove with `/detach`. | 1 MB |

All clients accept UTF-8 text up to 16 KB and PDF or DOCX up to 10 MB.

Reflexio extracts document text on the agent host and sends the extracted text to the selected AI provider. PDF extracts include page labels, and long files may return a marked excerpt. Image-only scans need a text layer. Stop or Ctrl-C requests cancellation at the next execution boundary.

An uploaded image stays available to the agent throughout the turn, including after it uses tools. When a follow-up has no new image, Reflexio includes the most recent uploaded image within that conversation’s recent context.

Use **Retry** on a stopped turn to run its original prompt and attachment in a new chat. The chat starts with the conversation history up to that turn.

## Read replies aloud

For pronunciation, chat can show a speaker beside a word or short phrase.
Select it to hear just that example. Select it again to pause or resume.
Simple US English words use the English pack when Local is selected.
Otherwise they require a matching on-device voice. Playback starts only when you select the example.

Click the speaker beneath a reply to listen, pause, or resume. Desktop and web use the connected agent host’s local neural voice by default. English uses [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) ([model terms](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE), 129 MB). Mandarin and mixed English–Mandarin passages use the bilingual Kokoro pack (132 MB). The host downloads and verifies each pack on first playback and reuses it offline.

Choose **Settings → Voice** to change playback on this device. **Device voice** uses the operating system. On Linux it needs speech-dispatcher and a voice such as espeak-ng. Without them, Settings marks **Device voice** as not installed. For **ElevenLabs**, set `ELEVENLABS_API_KEY` in the host service environment before starting it. Optionally set `ELEVENLABS_VOICE_ID` to a voice available to that account. Selecting ElevenLabs sends the passages you play to that provider and uses its account quota. Paired clients can use this option when the host provides a key.

## Visual answers

Ask for the outcome you need. For example, try “Which pass costs less at
12 rides?” or “Let me vary the ride count and see where the pass breaks
even.” You can request a specific format in the same message. To reuse
one, give a [standing preference](learning.md#give-feedback) such as
“On my phone, always compare fares in short rows.”

Ask for photos directly in chat to compare them side by side. Tap a photo to
see it uncropped, then swipe or use the arrows to browse the set. A gallery
shows up to four previews and a count of any additional photos. **Source**
opens the original link. Captions and credit links can appear below each photo.

When a gallery comes into view, your device requests public JPEG, PNG or
WebP images directly from Wikimedia Commons, Pexels or Unsplash. A standalone
Commons file or category link can show the file or the category's representative
image. Tap the caption for the original page or **Source** in the viewer for
the image credit. A standalone photo link marked with an emoji can also preview
the image. These hosts see your network address. Reflexio sends no cookies
or referrer and doesn't follow redirects. Unsupported sources and unavailable
previews stay links. Links in prose, notes, code examples and unfinished
replies don't load photos.

Tap a recording's title or play icon to listen inside chat. Tap again to
pause or resume. The arrow opens the original source. Short clips up to 4 MB
from Wikimedia Commons and Freesound MP3 previews can play inline. Only
pressing Play contacts the recording site, which sees your network address.
Requests omit cookies and referrers.

When a paper includes several recordings, ask for the sample by name or
describe what you want to hear. For example, “Play Audio S1 from this paper
and explain how it was processed.” Include the paper link. For supported
PLOS WAV supplements, tapping Play asks the agent host to retrieve that
file anonymously from the publisher and its public storage. The host checks
website blocks again. A recording above 4 MB or an unavailable file may
require opening the source. Other public audio examples from MDN use the
same inline player.

Selected product photos from Shopify's file CDN and NASA images can appear
in the gallery. Tap Play on a supported video from MDN, NASA or Wikimedia
to load it in chat (up to 12 MB). These previews use your device's network.
Document links can include the file type, publisher and a short description
before you open them. Private, unsupported or inaccessible files can remain
ordinary links.

Desktop and web chat can display visual answers composed directly by the model. Try “Compare three study schedules for a four-hour afternoon, and show the time breakdown visually.” Replies can combine Markdown with styled HTML sections, tables, disclosure panels and labeled bars. Terminal clients display the text of these layouts.

Interactive pages, static HTML and SVG illustrations appear directly in chat
when the reply finishes. Interactive pages run in an isolated frame and
resize as you use them. Longer pages scroll with the conversation. Choose
**Back to code** to inspect or copy the source and **Preview** to run it again.

### Keep a personal interface

Try “Make an interactive study planner. Remember my preferred session length
and let me choose when to load my tasks.” Try the controls in the reply.
On the host, choose **Keep** and give the page a name such as `study-plan`.
Find it in the sidebar, search for its name or type `/interface open study-plan`.
The server keeps the page across restarts. A page can remember up to 8 KB of
preferences per browser and revision. Private browsers and the iPhone app
can forget these values when their web session ends.

- **Share once** allows a requested list of task summaries, note paths or
  file names. Check the task shown by Reflexio before confirming completion.
  Tool and workflow requests open a draft. Review the attachment and send
  the request to use the usual chat permissions.
- **… → Improve** attaches the current HTML to a draft. Describe the change
  and send it. Try the reply, then **Keep** under another name or confirm
  **Replace**. A replacement starts with sharing off. You can also keep a
  previous preview from chat under a new name.
- **… → Share with workspace** makes that revision and its source available
  to devices with workspace access. Avoid embedding private records in a page.
  **Stop sharing** blocks further loads. It cannot recall copies already read.
- **… → Remove** deletes the saved HTML and its grant. Chats, tasks, notes,
  tools and learned preferences have independent lifetimes. An externally
  edited page or one saved by `/interface save` opens with scripts off.
  To enable interaction, choose **… → Preview**, review it and choose **Keep**.

Use [learning and recovery](learning.md#inspect-or-reverse-a-change) to inspect
what the agent retained or undo a change.

## Use a website

For a page already open on your Mac, ask Chat or Companion about that window.
For example, “In Chrome, what’s in my cart?” Computer Use can read page text
and press supported buttons without a browser extension. Allow access to the
app and the website when prompted. Keep the requested tab selected. If the
page changes, Reflexio needs a fresh look before acting.

For a separate task tab or isolated session, see [Browser access](tools-and-memory.md#browser-access).
For Gmail searches and draft cards, see [Gmail in chat](#gmail).

Ask in desktop or web chat, for example, “Open the store, add spring water to my cart, and tell me when you see it in the cart.” When prompted, select **Allow** in chat on the computer running Reflexio. Permission covers the displayed origin for this turn. A paired phone can start the task and see its progress.

**Work with the Mac locked.** On the unlocked Mac, open **Settings → Computer
Use → While away**. Turn on **Use a separate background browser** to run web
tasks from new chat messages in a fresh browser, even while the Mac is locked.
Keep the computer awake and the service running. This does not change sleep
or lock settings. The browser closes after each turn and doesn't load your
personal tabs, cookies or saved sign-ins. Ask for all steps in the same message.

On a passkey device with **Remote desktop** enabled in **Devices**, start the
task from chat on that device. You can allow an isolated site for the current
turn from that chat. Other permissions can still require the Mac. During
takeover tap a plain text field in the page, enter text below the view and
tap **Insert text**. Keep passwords and private information out of this view.
Turning off either grant stops the affected browser task. Native apps and
the full Remote desktop viewer still require an unlocked Mac.

**Take over from your phone.** Start the task from a paired chat. For a human
check, choose **Take control** on that device. If Reflexio misses a blocker,
choose **Request control** while it considers the next browser action. The
agent discards the pending decision and pauses before continuing. Check the
site shown above the live tab. Tap, hold or drag to complete the step yourself.
Use **Zoom** and **Pan** to reposition the view, then **Interact** to send
gestures again. Release your finger and check the result before **Resume**.
Reflexio reads the page again to check what remains to do.

**Close** hides the view while the turn waits. **Decline** ends the request.
Changing pages, losing the connection or revoking access can end control.
The request expires after five minutes. If the site changes pages, ask
Reflexio to inspect the current page and check the result before retrying.

For all active displays, see [Remote desktop](configuration.md#remote-desktop-from-a-passkey-device).
Use `/devices` to see the server name, address, connection status and host
command availability, or to switch agents. The Devices icon moves to the
header when you collapse the desktop sidebar. With Settings removed, use
the laptop icon for agent details.

On a Mac with remote desktop support, `/remote` still opens Devices. On an
approved phone, `/remote` opens the controls for starting a remote session.
End active tasks and window sharing first.

For an isolated tab, pairing is sufficient. Use a trusted network and prefer
HTTPS. HTTP sends images and gestures unencrypted. For a [connected browser](tools-and-memory.md#browser-access),
use a paired HTTPS workspace connection. On the host, open **Settings → Devices**,
match the connection code and choose **Allow browser control**. This grant
covers approved task tabs. It is separate from Mac app access. Choose
**Revoke browser control** to end it. On a self-hosted owner listener, the
operator can enable the equivalent grant with `REFLEXIO_OWNER_BROWSER_CONTROL=1`.

Keep sign-in and passwords on the host. The agent cannot send remote gestures
for you. Live control frames stay out of chat history. After Resume the model
receives the normal page observation, including a screenshot for isolated tabs.
Connected tabs mask embedded frames and password fields in the phone view.
Complete masked steps on the host. A site can still require a local interaction.

In isolated browsing mode on a host with a graphical display the agent uses a dedicated browser window. If the agent pauses for sign-in, complete it there and select **Resume** in chat. A Linux host without a display, such as a server reached over SSH, browses in the background and cannot pause for sign-in. Cookies and local storage belong to that conversation. The browser starts a fresh tab each turn. Sites requiring cross-origin requests, redirects, or WebSockets can be partially functional under the browser's network restrictions.

## Personal data

On iPhone, ask “What’s the weather here?” over a secure connection.
**Share nearby city** applies to this request. **Share and remember**
allows later requests from the same phone and AI connection when relevant.
The phone checks location access for each request and matches a fresh fix
against a public city list. Only the city label goes to the service and AI
provider. If you decline, location is unavailable or you use HTTP, type a
city instead. A named destination takes precedence. Your home stays unchanged.

**Settings → Personal data → This iPhone** shows the iOS decision. You can
open iOS Settings, ask every time, turn city sharing off, or forget a saved
choice. Even with **Always** in iOS, a chat request never starts tracking.
**From iPhone → Approximate location** is a separate action. It previews
rounded coordinates and includes them in the message if you attach and send it.

Computer sources apply to local, top-level chats when host commands are
enabled. The signed-in owner can also adjust the current sources’ permissions
from a phone. Only a local administrator can change sources. Pairing, delegated
work, and background watches have separate controls.

- **Automatic** on new profiles offers access in chat when needed. **Allow
  once** covers one tool call. **Allow and remember** covers future reads
  of that category from the same source for the same AI connection. The
  Permission Judge can still ask or block. Choose **Forget permission** to
  return to the first-use prompt.
- **Ask every time** requires a decision on each use. Changes, health,
  finance, shortcuts and custom integrations always require confirmation.
  Expand the source below a category to review changes or switch sources.
- **Off** blocks requests including those awaiting approval. Changing a
  source turns off both reads and changes. Existing preferences are kept.
  Earlier versions could represent Off by omitting an entry, so missing
  entries in an existing permission file remain off.

- **Region and units** uses the service computer’s locale and time zone.
  **Use in every chat** includes this context at the start of local turns.
  Linux uses locale defaults for currency and measurement where available.
- **Current location** can ask the foreground browser for a single location.
  The browser resolves a nearby city before sharing. Browser and OS
  permissions still apply. If your desktop runtime has no location service,
  use the local browser link, a Mac shortcut, or type a city in chat.
  **Profile location** has three choices on each device. The Mac app remembers
  the mode across local server port changes. It stores no coordinates or
  weather in that preference. If a previous choice was saved only under
  an old port, select it once in **Settings → Personal data**.
  **Off** disables
  location lookup. **Nearby city** requests device location when enabled
  and when opening the account menu. It grants no chat access. On Mac desktop, allow
  **Reflexio Agent** when macOS asks. To change this later, open **System
  Settings → Privacy & Security → Location Services** and enable Reflexio
  Agent, then select **Retry** in Reflexio. The desktop app requests
  one Core Location fix and rounds coordinates to two decimals before
  returning them to the local desktop. The device matches
  coordinates against [GeoNames](https://www.geonames.org/) city centers
  (via geonamescache, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
  A nearby city within 20 km may differ from your municipality.
  The city label stays in memory for 30 minutes and refreshes while the
  menu is open. Turning it off clears the label. If the device cannot get
  a fix within 10 km accuracy or no city matches, the menu shows the device
  or browser region as a three-letter country code when available.
  **City and weather** also enables a request to
  [Open-Meteo](https://open-meteo.com/) using the matched city center.
  The profile rounds current, low and high temperatures to whole degrees
  ([CC BY 4.0](https://open-meteo.com/en/licence)). Select the weather
  line to visit the source. Weather is hidden when unavailable.
- **Allow reading** lets the agent consult local calendar, contact or task
  files across local chats. This is broader than remembering one AI connection.
- **Changes** allows requests to create, replace or remove records. Review
  the destination and any proposed text. For edits or deletions enable
  reading too, so the agent can get the current version first.

### Local files and sync

Use **Local files** in the source selector where available. Each category
has its own folder under `~/.reflexio-agent/personal` (or `REFLEXIO_HOME/personal`).
Ask “Create a contact for Alex in alex.vcf” or “Save my weekly exercise
summary in health as week.md”. Files are created on demand. Use one record
per file up to 8 KiB. An edit must match the last read revision and preserve
the UID. Previous versions and removed files move to `personal/.trash`.

| Folder | Format |
| --- | --- |
| calendar | One VEVENT in a .ics calendar |
| tasks | One VTODO in a .ics calendar, separate from the Tasks sidebar folder |
| contacts | One .vcf vCard with a UID and formatted name |
| health, finance | Dated .md summaries, separate from Notes and original app records |

To sync with other devices, pair each calendar or contact directory with
its own CalDAV or CardDAV collection through [vdirsyncer](https://vdirsyncer.pimutils.org/en/stable/vdir.html).
Use its filesystem storage with the matching file extension. Configure
credentials and run discovery and sync in vdirsyncer. Reflexio edits the
local copy. Sync may propagate deletions. Start with an empty test collection.

### Optional HTTP and MCP integrations

To use an existing service, create `personal-integrations.json` in your
Reflexio data directory. For example, if a local app exposes a summary
endpoint and a Streamable HTTP MCP server, configure their exact URLs.

```json
{
  "read:health": {"url": "http://127.0.0.1:8080/summary"},
  "update:health": {"url": "http://127.0.0.1:8081/mcp", "tool": "append_entry"}
}
```

Reopen **Personal data**, choose **Custom integration** under Health and
enable only the operations you need. The same format works for finance,
contacts, calendar, tasks and location (read only). Use HTTPS or loopback
HTTP without credentials, queries or fragments. The address is shown in
the approval. Keep authentication in the trusted local integration.

HTTP reads use GET and updates POST a JSON object with a single `text`
field. Including `tool` calls that named MCP tool instead with no arguments
for reads or the same text argument for updates. For MCP, run
`uv sync --locked --inexact --extra integrations` in the project folder
and restart the service. Configure only trusted operations and verify what
they do. Keep results to plain text up to 8 KiB. Check the destination if
a write fails or its result is unclear.

### Connect Apple Shortcuts

On a Mac, select **Apple Shortcuts** as the source. Use
[Shortcuts on Mac](https://support.apple.com/en-gb/guide/shortcuts-mac/-apd455c82f02/mac)
to create only the shortcuts you need. Use the exact names below, even if
your Mac uses another language. Run each in Shortcuts first and review its
actions. Any shortcut can have side effects, including one named Read.
Choose a trusted shortcut that returns only the text you want to share.

| Operation | Shortcut name | Example actions |
| --- | --- | --- |
| Current location | Reflexio Read Location | Get Current Location, then Get Details of Locations → City. Return the city as Text. |
| Read health summary | Reflexio Read Health | Read a dated activity summary from iCloud Drive and return its text. |
| Update health data | Reflexio Update Health | Get Text from Shortcut Input, append to a wellness log and return a short confirmation. |
| Read financial summary | Reflexio Read Finance | Return this month’s dated budget totals from your budgeting app. |
| Update financial data | Reflexio Update Finance | Accept a correction to a budget note and return the confirmed result. |

Read shortcuts receive no input. For updates, review the exact text in chat.
The shortcut receives a temporary UTF-8 text file of up to 1,000 characters.
Use **Get Text from Input** to read the file as data. Return plain text up
to 8 KiB. If a shortcut times out after 60 seconds or returns no confirmation,
check the destination before trying again.

For Apple Health, an iPhone shortcut can periodically save a small dated
summary to iCloud Drive. Mac Shortcuts can read that file. Updating the file
does not change Health records. [HealthKit on macOS](https://developer.apple.com/documentation/healthkit/hkhealthstore/ishealthdataavailable())
does not provide record access. Reflexio has no direct [FinanceKit](https://developer.apple.com/documentation/financekit)
integration. Keep financial updates to personal records such as budgets.
For local-only summaries, use **Settings → Files** and ask to create or
correct a dated Markdown note instead.

The selected AI provider receives the result. Reflexio records only status
for this tool in Activity and removes its temporary files. Chat messages,
replies and information learned from them may persist and be available to
paired clients. These settings govern the personal data tool. Notes, Tasks,
terminal commands, browser access and app launching have separate controls.


## Gmail

Ask for a search or a proposed reply in a local chat. Review the account,
query, recipient and quoted thread. Edit the proposal before confirming.
A change to the subject or recipient can start a separate thread.

### Connect one account

On the host, ask to connect Gmail or use `/settings setup gmail`.
Reflexio checks for [gogcli](https://github.com/openclaw/gogcli) and offers
a verified profile-local download when needed. It uses a configured Google
client or asks you to select the desktop client JSON privately. Enable the
requested APIs for that client. Sign in directly with Google. The check
reads labels or calendar names without posting them in chat. New access is
read-only. Existing permissions can be broader.

Sending requires a separate Google send grant. If you manage gog yourself,
a first setup including sending can use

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

### Privacy and delivery

- Read access applies to the displayed Gmail account and survives restarts.
  A new or branched chat needs its own approval unless you chose all sessions.
  Deleting a chat clears its session approval. To ask again for an account,
  open **Settings → Personal data → Gmail read access** and choose **Revoke access**.
  This clears all saved approvals and removes this account from proactive
  assistance. Selected task and calendar sources keep their settings and
  corrections. Sending always requires confirmation.
- Narrow the query to find older messages. The model receives excerpts. Replies, draft proposals and
  submitted fields can appear in shared chat history.
- Manual edits stay in the current tab and may disappear when it closes.
  Check the final fields before confirming. Only the local user can submit
  a card. The service records the attempt before contacting Gmail.
- **If delivery is unclear, check Sent before composing another message.**
  Repeating a send can create a duplicate.

## Mac Companion

Select the waveform in the top right of the Mac app or press **⌘⇧J**.
Change the shortcut in **Settings → Shortcuts**. Companion floats above your work.
Your current chat keeps the conversation and any unsent draft stays separate.

When you pause, the agent receives your words and a reference to the active view.
On Tasks, open a task and ask “Why did we choose this?” Companion can look up
matching messages in the linked chat when recall is available. Ask it to move
the due date, create a task, or delete the selected task. On Files, discuss a
saved note or ask for an edit. Finish unsaved changes first. Other file views
share a short listing. Dashboard provides visible statistics or the open item's
name. Settings provides the section and switch states. Supported settings
changes require your review. The AI provider may receive this context and
records read for the request.

Replies play aloud. For work outside Reflexio, say the app and
what you want done, including any correction. For example, “In TextEdit,
write Let’s meet Thursday at three, actually make that four.” With Computer
Use enabled, the agent can edit the draft directly and check the result.

For “type here” or “rewrite this selection”, put the cursor in the other app
first and press **⌘⇧J**. The floating controls leave that app in front.
After Mac access is granted, Reflexio can locally identify the window, field
and selection when you speak. The local recognizer can use matching names
of running apps to improve spelling. If focus moves, select the field and ask again.
Some apps don't expose editable controls. Name the app and ask to use the
mouse and keyboard if needed. Check the result before repeating an edit.

Interrupt a reply by speaking. Say “Stop” during a task or click **Stop**
to cancel it. To end voice, close the bar, press the shortcut again or say “End voice”. A change
already made in another app can remain there. Ask to undo the specific change
and verify the result. **⌘D** still dictates into a draft for review.

Companion normally stops when you lock the Mac. To keep talking, enable
**Settings → Computer Use → While away → Continue Companion when locked**
before you start a call. For up to 15 minutes after lock, sounds from nearby
people and apps can send messages and hear spoken replies based on the recent
exchange. Your provider receives the text and the conversation stays in chat.
Reflexio skips locked turns in later actions, note summaries and task scans.
Locked voice can't start a call, approve actions, use tools or see the screen.
Unlocking, sleeping, switching users or losing the service ends the call.
Start Companion again after unlocking to use actions.

### Floating chat

Use **Search → Floating chat** for a compact text chat and window sharing.
The bar starts with sharing and voice off.
Drag its edge to move it. Click the Reflexio mark to return to the full chat.
Dismissing a reply leaves it in the conversation.

- **Share** lets you pick a window, select an area once or attach a file.
  Confirm the window before sharing. Click its name to stop sharing.
  Right-click the name or press **⇧F10** on it to preview or pause.
  Click **Paused** to review the window, resume or stop.
- **Voice** starts hands-free chat after confirmation. A pause can submit
  speech or redirect a task. Click the waveform, start typing or click
  **Mic on** to end voice. To dictate into a draft, press **⌘D** instead.
- **Stop** interrupts the running task. Ending voice or stopping a share
  leaves work already in progress alone.

From full chat, **Search → Start voice control** also opens Companion.
**⌘⇧K** starts a new voice chat.

### Use the mouse and keyboard

Ask for the app, the result and a way to verify it. Keep the target
visible and the intended field focused. Accessibility allows input.
Screen Recording allows visual inspection. Take over to interrupt an
action. Check the destination before repeating an uncertain click or drop.

### What gets shared

Audio is transcribed locally. Transcripts and the contents of inspected
windows can reach the configured model. A sent selection becomes an
attachment and may be used again in that conversation. Live views are
transient, but model replies and tool results can retain details from them.
Pause sharing before displaying private information. Review the window
again before resuming. Stopping cannot recall an image already sent.

Voice control of a self-addressed draft in a signed-in Gmail tab uses
Chrome access. It can replace the body and signature. Verify the draft
before giving a separate send instruction. Ending voice leaves the draft
in Gmail.
