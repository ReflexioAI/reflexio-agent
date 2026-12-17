# Using chat

[Search Gmail and edit an email draft in chat](gmail.md)

## Desktop app

Start the service on the machine where you want the agent to work:

```sh
reflexio-agent service start
```

Then open `reflexio-agent desktop` in another terminal. The desktop client connects to the local service automatically. If it cannot find a live local service, **Connect to an agent** lets you find nearby agents or enter the host address and six-digit pairing code. Click the computer icon beside the chat title to see the host and connection status, then choose **Switch agent** to connect elsewhere. The host owns conversations, tools and ongoing tasks. Closing the desktop client leaves the service running. Press Ctrl+C in the service terminal to stop it. Use `reflexio-agent service start --demo` to try offline chat.

On macOS and Linux, the desktop client downloads and verifies Electron on first launch. On Linux it can also open in the system browser.

### Desktop notifications

On macOS, allow notifications in **System Settings → Notifications → Reflexio Agent**.
On Linux, the desktop's notification service shows them, as in GNOME or KDE
Plasma. Keep Reflexio Desktop open or minimized and connected to the service.
On the host computer, use **Settings → Notifications** to test delivery, change
sound and previews, and review the last 30 alerts. Previews are off by default.
Enabling them can show task results and reminders on the lock screen.

- **Morning brief** summarizes due and overdue items from your
  local Tasks folder when quiet hours end. Empty days stay silent.
- **Check-ins** group newly due tasks into one alert per scan, with no daily
  maximum. The desktop checks the list every 30 minutes and sooner for known
  deadlines. A morning brief covers tasks already due. Tasks due later can
  still alert at their scheduled time. An unchanged deadline does not trigger
  another check-in. Both features skip completed tasks and Reflexio assignments.
- **Your tasks** alerts you when a desktop chat finishes, stops or needs approval.
  By default these stay silent while you are viewing that conversation.
- **Reminders and watches** lets you ask in local chat, “Remind me to stretch
  every day at 3 PM” or “Watch public pull requests in owner/repo hourly.”
  Enable the proposed watch in Settings to start contacting GitHub. The first
  successful read sets a baseline. Subsequent checks compare the 30 most
  recently updated open PRs. Pause or remove schedules here.

Quiet hours run from 10 PM to 8 AM in the host's local time by default. Scheduled
reminders bypass quiet hours. Other alerts wait and multiple updates are grouped.
Missed repeats collapse to one when you reopen the app. Paired desktops retain
generic task alerts. Closing the app pauses checks and delivery.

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

![General settings on a Mac with While service runs selected](images/keep-awake.png)

[View the narrow window layout](images/keep-awake-narrow.png)

### Permissions

Open **Settings → Permissions** on the host. Each permission has one action.
**Request access** shows a prompt or opens the system pane for a manual grant.
Once access is granted, **Open settings** lets you manage it.

On Linux, microphone access is checked through the client. Requesting access
briefly opens the microphone and immediately releases it. **Open settings**
takes you to Voice for input selection or Notifications for desktop alerts.
Browser and Linux sound settings can also block access.

#### macOS permissions

macOS grants privacy access to the app that started a process, not to Reflexio itself. When you run `reflexio-agent service start` in Terminal, Wave or another terminal app, the service and its host commands use that app’s access. The desktop app uses the access of the terminal that ran `reflexio-agent desktop`. Reflexio asks only when a feature needs access.

Each service permission shows the responsible app beside its name. For example, **Full Disk Access · Wave** reports whether a service started from Wave can read protected files. Enabling Reflexio Agent.app separately does not change that check. Only grant access if you need it, as it applies to other commands launched from that app too. Microphone and notification rows refer to the desktop client.

| Access | Used for | Status | Action |
| --- | --- | --- | --- |
| Microphone (desktop app only) | Dictation | Reported by macOS | **Request access** or **Open settings** |
| Accessibility | Read and interact with supported windows | Checked by the running service | **Request access** opens System Settings |
| Automation for Reminders | Optional Apple automation, independent of Tasks | Reported while Reminders is open | **Request access** shows the prompt. After a denial it opens System Settings |
| Local network | LAN sharing from the service and local devices such as a home hub | Not reported by macOS | **Request access** sends one multicast DNS packet so macOS can ask, then switches to **Open settings** |
| Full Disk Access | Host commands and notes folders in protected locations | Reported by macOS | **Request access** opens the system pane |
| Notifications (desktop app only) | Task alerts | Not reported | **Open settings** |

If **Accessibility · Reflexio Agent** shows **Denied** while the switch is on,
macOS may have saved access for an older build. Remove the entry from the
Accessibility list (called **Device Control and Data Access** on some Macs),
add **Reflexio Agent** from Applications, enable it and click **Refresh**.
If it still shows **Denied**, quit and reopen Reflexio to restart its local service.
This removes only the permission entry. It keeps the app and your chats.

Status updates when you return to the window or choose **Refresh**. After you grant Full Disk Access, quit and reopen the terminal app, then restart the service. Agent discovery in the desktop app uses the access of the terminal that ran `reflexio-agent desktop`. The page is hidden on paired devices.

### Open the same agent on a phone or another laptop

Connect both devices to the same trusted Wi-Fi. Keep your Mac awake and the app running.

**Installed Mac app** — Open **Settings → Devices** on the Mac. Turn on **Allow connections on local network**. Allow local network access if macOS asks. This shares over unencrypted HTTP and stays enabled across app restarts, including on other private networks. Turn it off before joining a network you don't trust.

1. For the app, tap **Scan QR code** in Reflexio on iPhone. For the browser, use the phone camera. Both work on the same local Wi-Fi without a public website. Allow camera and local network access when prompted.
2. Check the **QR confirmation** number beside the QR image and tap **Confirm** on the phone. Each QR contains a private single-use invitation valid for five minutes. Keep the image private. Reopen Devices to refresh it immediately after use or expiry.
   For manual pairing, type an address such as `192.168.1.10:8765` in the app or Switch agent, then enter the separate **Manual pairing code**. A bare address uses HTTP. For a trusted HTTPS server, include `https://` in the iPhone app or browser. Regenerating the code invalidates outstanding QR invitations and the previous manual code. Already paired clients stay connected.
3. **Revoke access** removes workspace privileges. **Disconnect** ends that pairing and rotates the code. Turning sharing off closes the listeners and ends all pairings. After a restart, check the current address and pair again.

**Separately started service** — The service controls sharing when the Mac app attaches to it. To use the app switch, stop that service and reopen the app. To share from the command line, run

```sh
reflexio-agent service start
```

Both addresses open the same agent. Use **Open on this computer** in a browser on the host laptop. On your phone or another laptop, open the **Same network** URL and enter the six digits shown beside **Pair code**. In the desktop app, open the **Agent URL** dropdown to see agents on the local network. Select one or enter its address manually if multicast is unavailable. If several links appear, choose the one matching the host’s Wi-Fi IPv4 address. Both devices can open the same conversations from Sessions. If sharing is unavailable, the service continues locally. Use `--lan` to require network sharing at startup. Keep the host awake and the app running. Stopping the service ends sharing and the next launch generates a new code.

Pairing grants access to your conversations, agent tools, and the usage bar for configured providers. Local desktop and terminal sessions require no pairing code. For local web chat, open the printed link with its eight-character launch code. The code changes when the service restarts. LAN chat uses unencrypted HTTP, so use it only on a trusted private network. Manage provider credentials on the host. For microphone dictation on your phone, use the HTTPS setup below. If the link will not open, allow incoming connections in the host firewall and check whether guest Wi-Fi isolates devices. Launch with `--local-only` for laptop-only access.

On the computer running Reflexio, open **Settings → Devices** to see recently
active desktop and browser clients. Each row shows the app or browser,
operating system when available, whether the client is local or paired, and
when it was last seen. Separate browsers can appear as separate entries on the
same physical device. The list resets when the service restarts.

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
| Host | Also manage devices, AI credentials, the Notes folder, automation and server permissions. |

Use **Revoke access** on the host to remove full workspace access for future
requests. The client stays paired. Work already started or scheduled continues.
The grant belongs to the browser or app session and ends on server restart.
Reconnecting with a new pairing requires new approval. Other clients can still
see shared chat history, including notes or task details mentioned in chat.

### iPhone dictation over Wi-Fi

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

### Model, effort and dictation

Type `/model`, search for **Choose model**, or open **Agent details** beside the chat title. On desktop, hover over the header or use Tab to reveal the details button. Select a model and, when available, a reasoning effort. For a custom OpenAI-compatible endpoint, enter its model ID.

- **Next message** applies once, including a retry. A failed submission keeps your choice. Reloading clears it.
- **This chat** remembers your choice in this browser. Select **Use default** to clear it.
- **Default for all chats** saves the host preference. You can also set it in **Settings → AI providers**. Explicit chat choices take precedence.

Standalone requests such as “Use high reasoning effort for this analysis” and “Switch to Claude for this conversation” open the same dialog. Check the destination and choose **Save**. Switching providers can send chat history to the chosen provider. Only the host can switch between saved providers. **Undo** reverses the change before you send.

Click the microphone to add speech to an empty draft, pasted text or an attachment. **Stop and transcribe** finalizes the whole recording for review. **Cancel dictation** preserves the draft. Live text may change and never enters the draft until Stop. Recording stops at two minutes. To discuss a screenshot on Mac desktop, use Search → **Select area and dictate**, select a region and speak. Review both before sending.

In **Settings → Voice**, choose the language, local model and cleanup on the host. Automatic language recognition is the default. Clean removes simple leading hesitations and repetitions. Verbatim keeps the recognizer’s output. Add preferred spellings to Personal vocabulary. After dictating into an empty draft, edit one word and choose **Add to vocabulary** to keep it as a hint. This never changes past messages. Hints apply across devices using the host. Each device can disable Live transcription.

On Mac desktop you can also enable **Dictate into other apps** in Voice. Use the shortcut in a supported text field, review the draft and choose **Insert into** the named app. Confirm the native dialog. If Accessibility is unavailable or the field changes, the text stays in the draft. No clipboard access or Return keystroke is needed. Close or finish any draft before using this mode.

Models download on first use. Apple Silicon Macs running macOS 14 or later default to Qwen3-ASR 1.7B (about 1.5 GB) when MLX is available. Other hosts default to Whisper Base. Saved selections take precedence. Audio is processed locally on the host. See the [dictation design and test cases](dictation.md) for MLX support and limits.

When Reflexio Desktop is connected to the agent on this computer, open **Settings → Keyboard shortcuts** and choose a key combination for **Dictate to Reflexio**. Press it while the app is open to bring the current chat forward and start recording, even from another app. Press it again or choose **Stop and send** to send the transcription. On Linux the recorder names the Windows logo key **Super**, and a Wayland desktop may ask you to allow the shortcut. If you have an existing draft, an attachment, or an active reply, the transcript stays in the composer for review. If a recording reaches the two-minute limit, review and send the transcript from the composer.

## Search

**Continuing a subject across chats.** Mention a Japan hotel preference in
a work chat and later ask “Which hotels would fit my Japan trip?” Reflexio
can use saved knowledge first and choose to search other chats for missing
details. You can change subjects freely. The model decides when to search
and can miss a match. Ask it to check earlier chats if needed.

The agent can search earlier messages in the current chat, other active chats,
or both (the default). It checks up to 50 other recent chats, reading the last
256 KiB of each journal. It matches keywords in short passages from completed
user messages. It skips archived and deleted chats, attachment turns, tool
outputs and assistant replies. Up to four matching passages and their source
IDs and times go to the current AI provider, which may differ from the one
used in the original chat. The tool log records source IDs. The reply may
quote what it found.

Available in local and full workspace chats. Set `chat_recall: false` in
the host's `config.yaml` to disable the tool. This leaves saved memory and
manual chat search available. The current conversation still provides
[working context](context-management.md). Forgetting a memory leaves the original chat
intact. Archive that chat to exclude it from future searches by the agent.

Press `/` outside a text field, use Cmd+K (Ctrl+K on Windows and Linux), or select the magnifying glass beside the sidebar toggle. In the message box, `/` still starts a chat command.

Search opens with **Settings**, **Tasks** or **Notes** selected on those pages. **Sessions** opens **Chats**. Other pages start on **All**. Choose **All** to broaden a search without retyping. Notes results require workspace access and the Notes page. A chat matches when every word appears in its title or messages. Press Tab to show one section at a time, Up and Down to move, Enter to open, and Cmd+1 to Cmd+9 (Ctrl on Windows and Linux) to open a numbered row.

Use **Cmd+F** (**Ctrl+F** on Windows and Linux) to find text in the current chat. On touchscreens, open the sidebar, tap the magnifying glass and choose **Find in this chat**. Press Enter or Shift+Enter to move through matches and Escape to return to the message box.

### Desktop keyboard shortcuts

In **Settings → Keyboard shortcuts**, search by action or key, or filter by Chats, Navigation or Voice. Select **+** to add another combination, the pencil to change one, or the trash icon to remove one. Press Escape to cancel recording. **Reset to default** restores the original binding for that action. Only dictation runs while another app is active.

| Action | Mac | Windows and Linux |
| --- | --- | --- |
| New chat | ⌘N | Ctrl+N |
| Focus message box | ⌘⇧O | Ctrl+Shift+O |
| Attach a file | ⌘⇧U | Ctrl+Shift+U |
| Find in this chat | ⌘F | Ctrl+F |
| Open search | ⌘K | Ctrl+K |
| Toggle sidebar | ⌘⇧S | Ctrl+Shift+S |
| View all chats | ⌘⇧H | Ctrl+Shift+H |
| Tasks | ⌘⇧T | Ctrl+Shift+T |
| Open settings | ⌘, | Ctrl+, |
| Dictate to Reflexio | ⌘⇧Space | Ctrl+Shift+Space |

[Desktop shortcut editor](images/keyboard-shortcuts.png) · [Narrow window](images/keyboard-shortcuts-narrow.png)

## Attach files

In desktop and web chat, paste one file into the composer, drop it onto the conversation, or find **Attach a file** in Search. Desktop also supports Cmd/Ctrl+Shift+U. On touch devices, tap the paperclip. Review the attachment, optionally add a message, then send. In terminal chat, drop a local file and look for **Attached**. If your terminal inserts a path as plain text, press Enter on the path alone to stage it. You can also use `/attach PATH`. Add an optional message and press Enter to send. Use `/detach` to remove it. Desktop and web chat accept PNG, JPEG and WebP images up to 20 MB and automatically resize larger files of up to 32 megapixels to fit the 1 MB sending limit. Terminal chat accepts images up to 1 MB. All three accept UTF-8 text files up to 16 KB and PDF or Word (.docx) files up to 10 MB. Copy an image in Chrome and paste it into desktop or web chat to attach it directly when the clipboard contains image data.

Reflexio extracts document text on the agent host and sends the extracted text to the selected AI provider. PDF extracts include page labels, and long files may return a marked excerpt. Image-only scans need a text layer. Stop or Ctrl-C requests cancellation at the next execution boundary.

An uploaded image stays available to the agent throughout the turn, including after it uses tools. When a follow-up has no new image, Reflexio includes the most recent uploaded image within that conversation’s recent context.

Use **Retry** on a stopped turn to run its original prompt and attachment in a new chat. The chat starts with the conversation history up to that turn.

## Read replies aloud

Click the speaker beneath a reply to listen, pause, or resume. Desktop and web default to Kokoro on the connected agent host. The first read downloads and verifies the 132 MB English–Mandarin voice pack. Later reads use the cached model offline.

Choose **Settings → Voice** to change playback on this device. **Device voice** uses the operating system. On Linux it needs speech-dispatcher and a voice such as espeak-ng. Without them, Settings marks **Device voice** as not installed. For **ElevenLabs**, set `ELEVENLABS_API_KEY` in the host service environment before starting it. Optionally set `ELEVENLABS_VOICE_ID` to a voice available to that account. Selecting ElevenLabs sends the passages you play to that provider and uses its account quota. Paired clients can use this option when the host provides a key.

## Visual answers

Desktop and web chat can display visual answers composed directly by the model. Try “Compare three study schedules for a four-hour afternoon, and show the time breakdown visually.” Replies can combine Markdown with styled HTML sections, tables, disclosure panels and labeled bars. Terminal clients display the text of these layouts.

Static HTML and SVG illustrations open inline in completed replies. Choose **Back to code** to inspect or copy the source. If a document needs JavaScript, select **Preview** to run it in an isolated frame.

[Desktop example](images/inline-preview.png) · [Narrow example](images/inline-preview-narrow.png)

## Undo a skill change

On the host or a connection with full workspace access, select **Undo** beside **Saved skill** or **Removed skill**. Reflexio restores the previous version, or removes a newly learned skill. If the skill has since changed, the newer version stays in place. The terminal continues to show the undo command.

## Chat titles

Automatic chat titles summarize a short excerpt of the conversation using a lightweight model. The OpenAI API and ChatGPT sign-in use GPT-6 Luna at low effort, and Anthropic uses Claude Haiku 5.5. After a reply in an untitled chat, the agent can make one title request outside the configured budget for replies and memory extraction. In desktop and web chat, you can continue chatting while the title is generated. If naming fails, a later reply can supply the title. Custom OpenAI-compatible endpoints can set `title_model` in config.yaml to a low-cost model they serve. Until a title is available, the sidebar uses a local excerpt. Renaming a chat keeps your chosen title in the sidebar and chat header.

[Back to the quickstart](../README.md)

### Use a website

Ask in desktop or web chat, for example, “Open the store, add spring water to my cart, and tell me when you see it in the cart.” When prompted, select **Allow** in chat on the computer running Reflexio. Permission covers the displayed origin for this turn. A paired phone can start the task and see its progress.

On a host with a graphical display the agent uses a dedicated browser window. If the agent pauses for sign-in, complete it there and select **Resume** in chat. A Linux host without a display, such as a server reached over SSH, browses in the background and cannot pause for sign-in. Cookies and local storage belong to that conversation. The browser starts a fresh tab each turn. Sites requiring cross-origin requests, redirects, or WebSockets can be partially functional under the browser's network restrictions.

### Watch a task in chat

While Reflexio works, select the thumbnail above the message box to enlarge the
latest snapshot. The viewer updates after supported actions. Press Escape or
select × to return to chat. The viewer is read-only and closes when the turn
ends or control passes to you.

- The isolated browser reuses its existing tool screenshots. Normal browser
  artifacts keep their existing retention policy.
- Paired Chrome shows the task tab on the host only. Pages with embedded frames,
  pages changing during capture, and oversized captures can skip the preview.
- On Mac, turn on **Settings → Computer Use → Show window previews** for
  supported actions. Previews are off by default. They require Screen
  Recording permission and a visible, uniquely identifiable window.
  An explicit screenshot request still shares the screenshot with the model.
  Extra preview images stay in memory on the host and are discarded at turn end.

## Change the interface language

Open **Settings → General → Language** in desktop or web chat. **Follow system language** is the default. It uses Spanish when the app or browser reports Spanish and English for other languages. Choose **English** or **Español** to override that choice for this client.

## Personal data

Open **Settings → Personal data** in a local chat on the Mac or Linux
computer running the service. Host commands must be enabled. These controls
apply to the personal data tool in local, top-level chats. Paired clients,
delegated runs and background jobs cannot request this tool.

New sources start off. Existing Mac permissions still apply to the same
shortcuts. Switching sources resets both permissions for that category.
Choose **Ask every time** to review each request, then **Allow once** or
**Decline** in chat. Turning access off blocks requests still awaiting
approval. It cannot undo changes already made.

- **Region and units** uses the service computer’s locale and time zone.
  **Use in every chat** includes this context at the start of local turns.
  Linux uses locale defaults for currency and measurement where available.
- **Current location** can ask the foreground browser for a single location.
  Coordinates are rounded to two decimal places before sending. Browser and
  OS permissions still apply. If your desktop runtime has no location service,
  use the local browser link, a Mac shortcut, or type a city in chat.
  **Profile location** has three choices on each device. **Off** disables
  location lookup. **Nearby city** requests device location when enabled
  and when opening the account menu. It grants no chat access. On Mac desktop, allow
  **Reflexio Location** when macOS asks. To change this later, open **System
  Settings → Privacy & Security → Location Services** and enable Reflexio
  Location, then select **Retry** in Reflexio. The signed helper requests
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
  files when relevant without asking again. Health, finance, location,
  shortcuts and custom integrations require approval each time.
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
For local-only summaries, use **Settings → Notes** and ask to create or
correct a dated Markdown note instead.

The selected AI provider receives the result. Reflexio records only status
for this tool in Activity and removes its temporary files. Chat messages,
replies and information learned from them may persist and be available to
paired clients. These settings govern the personal data tool. Notes, Tasks,
terminal commands, browser access and app launching have separate controls.
