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

1. Start the service on the computer. Follow [iPhone HTTPS setup](../docs/chat.md#iphone-dictation-over-wi-fi)
   to use a certificate trusted by the phone.
2. Join the same Wi-Fi. Enter the **Phone dictation** URL, tap **Connect**,
   allow Local Network access and tap the title to verify the full address.
   Enter the **HTTPS pair code**. Only connect
   to your own service. HTTP **Same network** links use a separate code and
   expose chat and pairing to the network. Avoid sensitive content over HTTP.
3. Open a conversation. The **+** in the chat header on HTTPS opens **From iPhone**.
   Choose a source, grant access when prompted and review the copy. Edit text
   to remove anything private. **Attach to draft** gives the server-provided
   page the copy. **Send** stores it in chat and can share it with the AI
   provider. Use **Cancel** before attaching to keep the copy on the phone.
4. Use iOS keyboard dictation in the composer or use the HTTPS chat microphone
   to send audio to the service for transcription. Tap the speaker below a
   reply for playback. Choose **Settings → Voice → Device voice** for iOS voices.
5. Disconnect with **×**. The last address is saved. The embedded browser uses
   temporary storage, so pair again after disconnecting or relaunching.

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
  The camera produces a resized JPEG. The ordinary web file picker remains
  separate from the native import menu.
- Tap a web reference in a reply to open the system browser. Use desktop or web chat for snippet and task downloads.
- All native imports are initiated on the phone. There is no background
  polling or agent-initiated access to phone records.

## Device checks before merge

Use a disposable server and test data. Verify a wrong code stays on the
pairing screen and the matching code opens chat. Confirm a conversation
appears on the computer too. Disconnect and reconnect. Try an unreachable
address and retry. Check that HTTP hides the native import button.

On HTTPS, deny Calendar access and expect a permissions message. Enable it
in Settings, preview a test event, cancel and check that the draft is unchanged.
Repeat with an open reminder, steps, CSV and device info. Attach edited text
and confirm the draft preserves typed text. A second import should leave the
first in place. Remove it, take a photo and check its preview. Dictate a
sentence, verify the transcript and play a reply on the speaker. Repeat in
light and dark appearances.
