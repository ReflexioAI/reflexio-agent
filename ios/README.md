# Reflexio for iPhone

The iPhone client uses the same service and chat as the browser. SwiftUI provides
connection and import controls. WebKit displays the shared interface.

## TestFlight

The private beta uses the [passkey build](#passkey-builds) for iOS 18.4 or later.
It requires an invitation and a running Reflexio host. Save any drafts before
replacing a development build. Have your passkey available to sign in again.

1. Install [TestFlight](https://testflight.apple.com/) on the iPhone.
2. On that phone, open your invitation, accept it and tap **Install**.
3. Open Reflexio in TestFlight and turn on **Automatic Updates**, or tap
   **Update** when you want a new build. No cable or nearby Mac is needed.
4. Check the [installed build](#identify-a-build) in Reflexio. TestFlight builds
   expire after 90 days. Install a newer build before the current one expires.

TestFlight updates native features such as passkeys, dictation and media playback.
For changes to Notes, Tasks or chat served by the host, [update the host](../README.md#update-an-installation)
and reopen the app. Developers can [prepare an internal build](../docs/development.md#internal-testflight).

## Run from a Mac

For a local development build on iOS 18 or later, install Xcode with the
iOS SDK, sign in to your developer team, and run
these commands from the checkout.

```sh
brew install xcodegen uv
cd ios
xcodegen generate
open Reflexio.xcodeproj
```

Select the Reflexio target, choose your team and a unique bundle identifier
under Signing & Capabilities, and check that the provisioning profile supports
HealthKit. Select your iPhone and press Run. For repeat builds set the bundle
identifier in project.yml before generating. The generated project is ignored.

## Identify a build

Run `xcodegen generate` from `ios` on the signing Mac for **each build you share**
and after changing commits. The generated project and Version.xcconfig are local.
An ordinary rebuild in Xcode reuses that identity. In the app, see **About Reflexio
for iPhone** on the connection screen or under **Settings → General** when paired.
The build identifies the phone app. The connected computer serves chat separately.

Before installation or distribution, compare the compiled plist against the prior
build number for this bundle ID. From the repository root run
`uv run --no-project --python 3.12 python packaging/macos/apple_version.py /path/to/Reflexio.app/Info.plist PREVIOUS_BUILD`.
Use 0 for a first install. This reserves the build once on this Mac. A duplicate, older build, outdated release or different
Git revision fails the check. Regenerate and rebuild if the check fails.

## Passkey builds

For the personal server build, generate the project with `xcodegen generate --spec owner.yml`.
On launch, **Connecting…** stays under Reflexio while sign-in resumes. If it
takes more than three seconds, you can cancel. Successful sign-in opens chat
directly. If you need to retry or use a passkey, the action appears in place.
If iOS closes the chat page, Reflexio reopens it when the app is active and
online. It restores saved text drafts and tries to return to your reading
position. It never resends a message. After repeated crashes, use **Try again**
to restart manually. Cancel stops automatic retries.

For first use, open the desktop app or local web app on the computer running
Reflexio and choose **Settings → Devices → Create passkey**.
Sign in once on your phone with that passkey. Returning to the app on an unlocked iPhone restores
the chat without another Face ID check. The app hides chat in the app switcher.
Anyone using the unlocked phone can open your signed-in chat and use its tools.
Disconnect to remove access. A new or revoked device needs a passkey to sign in.

## Pair and import

Follow [device pairing](../docs/chat.md#open-the-same-agent-on-a-phone-or-another-laptop).
On the computer running Reflexio, open **Settings → Devices**. Enable local network sharing
on trusted Wi-Fi. In Reflexio for iPhone, tap **Scan QR code**, check that
the numbers match, then confirm. The system camera opens the browser.
Manual pairing is available in a browser for hosts without a QR code.
On a Mac with passkey access, enable [Remote desktop](../docs/configuration.md#remote-desktop-from-a-passkey-device)
for your device in Devices. Open the sidebar or enter `/remote` to connect.
When a chat offers **Take control**, you can [resolve a provider prompt
and resume the same chat](../docs/configuration.md#resume-a-chat-waiting-for-provider-access).
For help with a host password prompt, see
[Keychain access while away](../docs/configuration.md#keychain-access-while-away).
For private records, camera capture or transcription on the computer running Reflexio, connect to the
[trusted HTTPS listener](../docs/chat.md#iphone-dictation-over-wi-fi)
with its separate code.

1. Tap **+** and choose a source in **From iPhone**. Taking a photo and choosing **Use Photo**,
   picking a photo or selecting a file shares the copy with the chat page
   immediately. You can remove it from the draft before sending.
2. For phone records such as calendar events, choose the record under
   **Review before attaching**, edit the preview and tap
   **Attach to draft**. **Send** adds attachments to history and can share
   them with the AI provider.
3. Tap the chat microphone or use keyboard dictation. Choose
   **Settings → Voice → Device voice** for iOS playback.
4. **Settings → General → Disconnect from server** returns to QR setup.
   Scan a fresh invitation after disconnecting or relaunching.

If the connection times out, check that the computer running Reflexio is awake. Tap **Open iPhone Settings** and check Local Network access.
Return to QR setup and scan a fresh code from Devices. On the setup screen,
the More menu contains permissions, alarms and the app version.

## Sessions, Tasks and Files

Open the sidebar with the menu button or swipe right from the left edge
in portrait. Switch workspaces at the top. The arrow beside **Settings**
returns to the workspace you left.

- **Sessions** shows your chats after pairing.
- **Tasks** uses the host's tasks. Enable host commands on the host.
  For personal tasks, the host can allow limited sharing in **Settings → Tasks**.
  With full access, choose **All tasks** to filter by goal, routine or reminder.
  In portrait, tap a task to open its details. Update progress, complete an
  occurrence or tap **Edit**. Tap **‹ Tasks** to return to the same view.
  Changing the layout or viewing a task leaves its owner unchanged.
- **Files** includes **Notes**, **Gallery**, **Documents** and **All files**.
  Switch views without losing your draft. Open a note and edit in place.
  Tap **‹ Files** in portrait to return to the library. Tap a file to preview
  it or tap the star to mark a favorite. The host manages [file access](../docs/workspace.md#files).
  If the folder only shares notes, the host can grant access from Gallery.

Files and delegation require full workspace access. On iPhone, open
**Settings → Devices**. Match its code on the host under **Settings → Devices**
and choose **Grant access**. Tap **Check again** on iPhone. A new pairing
needs a new approval. See the [workspace guide](../docs/workspace.md)
for task views, permissions and linked notes.

## Permissions

Open **Permissions** on the connection screen or **Settings → Permissions**
in chat. Request individual permissions or use **Open iPhone Settings** to
change previous choices. Returning to the app refreshes the status.
Apple keeps Health read access private. Review step access in Health.
To dictate with the keyboard, enable **Settings → General → Keyboard → Enable
Dictation** on iPhone. The chat mic uses the iPhone microphone permission.
Tap it and speak. Only the waveform appears while recording. Pause for about
1.5 seconds or tap the checkmark to finish. The result goes into the editable
draft without sending. Tap × or leave the app while speaking to discard the recording.

On trusted HTTPS, the app sends one finished clip to your computer for
transcription and correction. On HTTP, grant Speech Recognition as well.
The app uses on-device recognition and audio stays on the phone.
On HTTP the page can read inserted text and sent messages are unencrypted.
If on-device recognition is unavailable, use keyboard dictation or HTTPS.
On HTTP, **+** opens the ordinary WebKit upload picker. Selecting a file
shares it immediately with the page over an unencrypted connection. Use HTTPS
for the native picker and access to personal records.

The notification test schedules a local alert ten seconds later. Return to
the Home Screen to see it.

## Alarms and reminders

In iPhone chat, ask “Wake me up at 8 AM tomorrow” or “Remind me in 20 minutes.”
Keep chat open until **Scheduled** appears. A clear request made on this iPhone
goes directly to iOS. Allow alarms or notifications the first time iOS asks.
If access is off, enable it in iPhone Settings and retry. Requests from
another device, uncertain requests, older versions and changes to existing
alerts can still require review. On iOS 26 or later, AlarmKit rings
on that iPhone with Stop and a nine-minute Snooze. Use Clock on older iPhones.
A reminder is a local notification and can be silenced by Focus or sound settings.

**Add desktop reminder** schedules a reminder on the computer. For an alert on
this phone, choose **Set iPhone alert** in task details or the task menu.
Check the time and choose Alarm or Reminder. Task due dates alone never ring.
These are independent, one-time alerts. Changing or completing a task
does not reschedule or cancel them. Manage them in **Alarms & reminders**
from Settings or the connection screen, even offline.

For a [chat request](../docs/chat.md#one-time-alarms-and-reminders), the card
shows the last schedule reported by the destination. Tap **Manage** to edit
or request cancellation. Confirm the change on the original device. If the
phone is offline, existing alarms can still ring. Reconnect to sync the
status. A scheduled time passing does not prove that you heard the alarm.

## Optional iPhone updates

Local alerts work without Apple Push Notification service (APNs).
For remote alerts, enable Push Notifications for the signed app ID,
use a provisioning profile with the APNs entitlement and configure the server environment with `REFLEXIO_APNS_TEAM_ID`,
`REFLEXIO_APNS_KEY_ID` and `REFLEXIO_APNS_KEY_FILE` (path to the private
.p8 key outside the repository). The default topic is ai.reflexio.iphone.
Override with `REFLEXIO_APNS_TOPIC` if needed. Use the default sandbox
for development and `REFLEXIO_APNS_ENV=production` for distribution.

Over HTTPS with workspace access, choose **Settings → Permissions →
Enable chat updates**. The server keeps the push token in memory for
this connection. Revoking access clears it. The server respects task
notification preferences and skips updates during quiet hours.
Chat text is excluded. This does not relay every desktop notification.

In the passkey app, choose **Proactive assistance → iPhone alerts** or
**Permissions → Enable alerts and briefs**. This opts this connection into
generic urgent and daily brief alerts, independently of chat updates.
Checks run on Reflexio Desktop. The desktop confirms eligible alerts
before the host attempts one push per kind per phone. Pushes expire
immediately if the device is offline. Tap to open the current review.
Stop the watch to stop checks, or turn off alerts and briefs in Permissions
to stop delivery to this phone. Opt in again after disconnect or host restart.

## Scope

- HealthKit reads today's cumulative steps. No readable samples can mean
  either missing data or restricted access.
- EventKit requests full access to read today’s events or all incomplete
  reminders. The preview includes at most 30 titles and, for events, start
  times. It does not change records or synchronize with host Tasks.
- Export transactions from your financial app to Files and choose a UTF-8
  CSV up to 16,000 bytes. Direct Wallet queries require a separate
  [FinanceKit entitlement](https://developer.apple.com/financekit/).
- Device info includes model family, OS version, locale and time zone.
  Use **Camera** or **Photos** to attach a resized JPEG.
  The system picker shares only the selected photo. **Approximate location**
  requests one location and rounds it to two decimal places for preview. **Files** accepts
  PDF and DOCX up to 10 MB, text up to 16 KB, and PNG, JPEG or WebP up to
  20 MB. Images are converted to JPEG before attaching.
- Tap a web reference in a reply to open the system browser. Use desktop or web chat for snippet and task downloads.
- All native imports are initiated on the phone. There is no background
  polling or agent-initiated access to phone records.

## Optional saved snapshot widget

From this directory, generate the project with `xcodegen generate -s widgets.yml`.
The Reflexio scheme includes Snapshot and enables the native snapshot bridge.
For device signing, both app identifiers must have the
`group.ai.reflexio.iphone` app group. The extension uses
`ai.reflexio.iphone.snapshot`. The default project has no widget requirement.
Run `xcodegen generate -s project.yml` to restore it.

With a signed test build add Saved snapshot to the Home Screen. Check the
empty state. Open a forecast, tap **Save to widget** and cancel. Confirm no
change. Repeat and approve. Check the text and relative save time, replace
it with another forecast, and clear the previous snapshot from the next
prompt. After six hours the widget timeline shows the empty state. Check
the system privacy settings on a locked device. The text stays in the app
group until cleared or replaced. This pilot has no background refresh.

## Apple Watch pilot

The standalone ReflexioWatch scheme and its Talk complication share the
release version and revision with the iPhone app. The iPhone archive does
not install them. The Apple check compiles both Watch targets. Use a signed
in-place installation with the original team and bundle IDs to retain the
Watch Keychain items. This integration supports existing pilot links only.
A fresh pairing still requires the separate pilot approval tool.

A pending encrypted request survives relaunch. Transient failures retry the
same packet for up to 270 seconds from recording. The Mac uses its digest
to find the original turn under the session lock. Dismiss stops future
delivery attempts. Work already received by the Mac may finish.

The Mac login item for an approved pilot runs the bundled Python interpreter
with `-I -B -m reflexio_agent.interfaces.watch`. Preserve its existing
LaunchAgent and approval when upgrading. The previous standalone launcher
can delegate to this module when present. It must never derive a fresh
approval from a replacement link. Removing approval or adding `disabled`
in the existing Watch support directory blocks further delivery. Desktop
installations without a pilot login item do not start a listener.

For a local recovery check, build Debug for the watchOS 27.2 simulator with
ad hoc signing so Keychain is available. Run
`uv run python ios/check_watch.py /path/to/ReflexioWatch.app`.
The check creates a disposable simulator and profile, drops the first reply,
terminates the app, and returns two temporary errors after relaunch. Expect
one transcription, one turn and no pending packet after recovery.
