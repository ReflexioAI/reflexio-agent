# Reflexio for iPhone

This development client for iOS 18 or later uses the same service, pairing page
and chat as the browser. SwiftUI provides connection and import controls, and
WebKit displays chat. No App Store or TestFlight build is included.

## Run from a Mac

Install Xcode with the iOS SDK, sign in to your developer team, and run
these commands from the checkout.

```sh
brew install xcodegen
cd ios
xcodegen generate
open Reflexio.xcodeproj
```

Select the Reflexio target, choose your team and a unique bundle identifier
under Signing & Capabilities, and check that the provisioning profile supports
HealthKit. Select your iPhone and press Run. For repeat builds set the bundle
identifier in project.yml before generating. The generated project is ignored.

For local Wi-Fi, enable sharing in **Settings → Devices** on the Mac. Tap
**Scan QR code** in Reflexio on iPhone and point the camera at the Mac. Check
the number beside the QR code and tap **Confirm**. The system Camera opens
the browser instead. You can also paste the scanned link, or enter a bare
address like `192.168.1.10:8765` and use the manual code. Only the server
address is remembered. Local HTTP is unencrypted. Use trusted networks only.

For HTTPS and imports, follow these steps.

1. Start the service on the computer. Follow [iPhone HTTPS setup](../docs/chat.md#iphone-dictation-over-wi-fi)
   to use a certificate trusted by the phone.
2. Join the same Wi-Fi. Enter the **Phone dictation** URL, tap **Connect**,
   allow Local Network access and tap the title to verify the full address.
   Enter the **HTTPS pair code**. Only connect
   to your own service. HTTP **Same network** links use a separate code and
   expose chat and pairing to the network. Avoid sensitive content over HTTP.
3. Open a conversation. The **+** beside the message box on HTTPS opens **From iPhone**.
   Choose **Camera**, **Photos**, or **Files**. Tap **More from iPhone** for
   records such as calendar events. Grant access when prompted and review the copy. Edit text
   to remove anything private. **Attach to draft** gives the server-provided
   page the copy. **Send** stores it in chat and can share it with the AI
   provider. Use **Cancel** before attaching to keep the copy on the phone.
4. Use iOS keyboard dictation in the composer or use the HTTPS chat microphone
   to send audio to the service for transcription. Tap the speaker below a
   reply for playback. Choose **Settings → Voice → Device voice** for iOS voices.
   Tap the message field to expand the composer and choose a model.
5. Swipe right from the left edge of chat to open the sidebar, or tap the sidebar button.
   **Settings → AI providers → Show provider usage bar** is off by default on
   iPhone. Your choice persists on this phone across connections.
6. Choose **Settings → General → Disconnect from server**. The last address is saved. The embedded browser uses
   temporary storage, so pair again after disconnecting or relaunching.

For Notes, Tasks and delegated work, open **Settings → Devices** on iPhone.
Match its code in **Settings → Devices** on the host and choose **Grant access**.
Tap **Check again** on iPhone. A new pairing needs a new approval.

During connection, check the displayed address and Wi-Fi network. Tap **Cancel**
to edit the address. If the page doesn’t load within 20 seconds, tap **Retry**. If
it still fails, check that the Mac is awake and the service is running.
Tap **Open iPhone Settings** and check Local Network access. Use **Change
server** if the computer’s address changed.
See the [connecting screen](../docs/images/iphone-connecting.png) and [retry options](../docs/images/iphone-retry.png).

## Permissions

Open **Permissions** on the connection screen or **Settings → Permissions**
in chat. Request individual permissions or use **Open iPhone Settings** to
change previous choices. Returning to the app refreshes the status.
Apple keeps Health read access private. Review step access in Health.
To dictate with the keyboard, enable **Settings → General → Keyboard → Enable
Dictation** on iPhone. Web microphone recording and native imports need HTTPS.
On HTTP, **+** opens the ordinary WebKit upload picker. Selecting a file
shares it immediately with the page over an unencrypted connection. Use HTTPS
for the native review step and access to personal records.

The notification test schedules a local alert ten seconds later. Return to
the Home Screen to see it.

## Alarms and reminders

In iPhone chat, ask “Wake me up at 8 AM tomorrow.” Tap **Review alarm**,
check the date and time, then **Set alarm**. Allow alarms the first time.
Wait for the scheduling confirmation. On iOS 26 or later, AlarmKit rings
on that iPhone with Stop and a nine-minute Snooze. Use Clock on older iPhones.
A reminder is a local notification and can be silenced by Focus or sound settings.

For an open task, choose **Set iPhone alert** from its menu. Check the
time and choose Alarm or Reminder. Task due dates alone never ring.
These are independent, one-time alerts. Changing or completing a task
does not reschedule or cancel them. Manage them in **Alarms & reminders**
from Settings or the connection screen, even offline. Chat history contains
the proposal and does not track the phone’s current alarm state.

## Optional chat updates

Local alerts work without Apple Push Notification service (APNs).
To receive a generic update when a chat sent from this iPhone finishes,
add the Push Notifications capability to the signed app in Xcode and
configure the server environment with `REFLEXIO_APNS_TEAM_ID`,
`REFLEXIO_APNS_KEY_ID` and `REFLEXIO_APNS_KEY_FILE` (path to the private
.p8 key outside the repository). The default topic is ai.reflexio.iphone.
Override with `REFLEXIO_APNS_TOPIC` if needed. Use the default sandbox
for development and `REFLEXIO_APNS_ENV=production` for distribution.

Over HTTPS with workspace access, choose **Settings → Permissions →
Enable chat updates**. The server keeps the push token in memory for
this connection. Revoking access clears it. The server respects task
notification preferences and skips updates during quiet hours.
Chat text is excluded. This does not relay every desktop notification.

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
  Use **Camera** or **Photos** to review a resized JPEG.
  The system picker shares only the selected photo. **Approximate location**
  requests one location and rounds it to two decimal places for preview. **Files** accepts
  PDF and DOCX up to 10 MB, text up to 16 KB, and PNG, JPEG or WebP up to
  20 MB. Images are converted to JPEG before attaching.
- Tap a web reference in a reply to open the system browser. Use desktop or web chat for snippet and task downloads.
- All native imports are initiated on the phone. There is no background
  polling or agent-initiated access to phone records.

## Device checks before merge

Use a disposable server and test data. Verify a wrong code stays on the
pairing screen and the matching code opens chat. Confirm a conversation
appears on the computer too. Disconnect and reconnect. Try an unreachable
address and retry. Check that **+** on HTTP opens the system upload picker. Cancel and verify the draft is unchanged.

On HTTPS, deny Calendar access and expect a permissions message. Enable it
in Settings, preview a test event, cancel and check that the draft is unchanged.
Repeat with an open reminder, steps, CSV and device info. Attach edited text
and confirm the draft preserves typed text. A second import should leave the
first in place. Remove it, take a photo and check its preview. Dictate a
sentence, verify the transcript and play a reply on the speaker. Repeat in
light and dark appearances.

For the standalone watchOS app and remote iPhone voice chat, see the [remote voice developer preview](../docs/remote-voice.md).
