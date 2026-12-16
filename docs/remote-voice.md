# Remote voice for Apple Watch and iPhone

Goal: leave the iPhone at home, dictate from Apple Watch, hear the answer on
the selected audio route and continue the same conversation on the Mac.

1. Keep the public forwarding service and protocol in this repository. Keep
   managed deployment, keys and operators outside it. Use an outbound Mac
   connection and ordinary HTTPS from the Watch. Validate local forwarding,
   disconnection, bounded retries and confidentiality of message contents.
2. Give each remote client its own pairing material and chat. Let the host
   revoke it. Verify that a lost response cannot cause duplicate work.
3. Use one native client on iPhone and watchOS. Verify Watch voice capture, iPhone text input,
   speech controls, relaunch and Siri intent support. Existing LAN chat stays
   available separately.
4. Before public availability, provision a reviewed HTTPS deployment, test
   actual Watch cellular and AirPods with the iPhone off, and verify background
   delivery across real networks. A simulator cannot establish these results.

## Private deployment and device acceptance

Use the [private pilot runbook](../cloud/apps/relay/README.md) to deploy
the HTTPS service with a required pairing list. Direct Node startup remains
a local development option.

1. With the paired phone nearby, enable Watch Developer Mode, choose the
   Watch in Xcode, select the signing team and run the ReflexioWatch scheme.
   Follow the Apple Watch steps below. Verify that a short message reaches the
   expected Mac chat. Verify cellular service and connect the AirPods.
2. Turn off the iPhone and disable Watch Wi-Fi. Verify cellular connectivity.
   Say “Siri, Ask Reflexio”, then “Remember juniper in this chat. Reply ready.”
   Expect Ready in the AirPods. Check the Watch audio destination before
   enabling automatic speech. Use only synthetic content for this test.
3. Open the Watch app, dictate “What word did I ask you to remember?” and
   send. Expect juniper both on screen and in the AirPods. Confirm one new
   turn on the Mac. With **Speak replies** enabled, dictate “Count from one
   to ten in words.” Expect all ten words over the headphones without tapping
   **Play reply**. Replay it, then disconnect the headphones mid-count. Check
   that speech stops without continuing on the Watch speaker.
   Reconnect, lower the wrist during another reply and raise it again.
   Check the result or use Retry delivery once. Verify no duplicate user turn.
4. Disconnect cellular, send a short test, and relaunch. Expect the draft
   to stay encrypted with Retry delivery and Dismiss. Reconnect and retry. Confirm one answer.
   Restore the phone and Wi-Fi. Record OS, route, network, observed results
   and any interruptions without including pairing data.

## Connect Apple Watch

Use the standalone watchOS 11+ app and an approved Mac running the updated
Reflexio service. Leave the Mac awake, online and signed in to a provider.
The Watch uses Wi-Fi or cellular. You can leave the iPhone at home.

1. Open Reflexio on your registered Watch and Mac. The pairing window
   opens on first setup. Keep the Mac window visible. It checks for
   signed requests every five seconds while no dialog or draft is open.
   You can also click the Watch icon in chat.
2. Compare the number on both screens. If they match, tap **Pair** on
   your Watch. Otherwise tap **Cancel**. Keep Reflexio open until the
   message field appears. Pairing expires after five minutes.
3. Send a short message. The service maintains the outbound connection,
   retries after network interruptions and restores it after restart.
   **Paired** describes the saved link. Relay status describes the Mac’s
   connection, regardless of whether the Watch is currently online.

Each approved Mac has one Watch slot. To change Watches or stop access,
open the Watch icon and choose **Manage Watch → Unpair Watch**. One click
revokes access on the Mac without another prompt. Previously accepted work can finish.
Chats stay on the Mac. **Forget this Mac** on the Watch removes the local
Keychain item and pending message.
Canceling, forgetting the Mac, or letting an invitation expire returns
the Watch to **Pair Mac**. Tap it to start a fresh pairing. **Try again**
appears for setup or connection errors. If only the Mac still shows a
pairing, start again from **Pair Mac**. The previous link stays valid
until the registered Watch approves its replacement.

## Watch reply voice

The Watch receives the answer as text before requesting any audio.
**Speak replies** requests audio automatically on the enabled output.
**Play reply** requests it once. Replay uses the clip in memory. **Cancel
audio** stops waiting, but a synthesis request already sent may finish.
The Watch checks the output before requesting audio and again before playing.

Set `REFLEXIO_WATCH_VOICE` in the Mac host process environment and restart
the host to change the provider. This setting is independent of desktop
Read aloud. No key is needed for the default.

| Value | Behavior |
| --- | --- |
| `local` (default) | Kokoro on the Mac. The first request may download the verified voice model. The Mac uses afconvert to compress WAV to AAC. |
| `elevenlabs` | Sends up to 420 characters of the answer to ElevenLabs. Provider charges may apply. Set `ELEVENLABS_API_KEY` and optionally `ELEVENLABS_VOICE_ID` on the host only. |
| `system` | Leave synthesis to the Watch. |

The relay never synthesizes or decrypts speech. Siri and iPhone continue
to use their own voices. Older hosts and clients still exchange text.
For a live check, send a recorded question with speech off. Verify the answer
appears without generating audio. Tap **Play reply**, check playback through
the last word and replay. Repeat with automatic speech enabled. Stop mid-clip,
disconnect the headphones, and check the answer remains readable. Test a
provider failure with a synthetic reply and verify on-device speech.

## Operator setup

See the [pilot runbook](../cloud/apps/relay/README.md) for host approval.
The private pilot requires a trusted Watch registration. Install the signed
app, launch it on the unlocked Watch, and run
`ios/register-watch.sh <trusted-watch-identifier>` on the Mac. Use the
physical Watch identifier from `xcrun devicectl list devices`. This copies
only the public key from the app container through the paired Xcode
connection. Complete registration before opening the Mac pairing window.
The installer refuses to replace a different key. Disconnect ends the
current chat link. For a lost or replaced Watch, revoke the registration
and admission as described in the runbook before enrolling another device.
Existing paired devices continue working without re-pairing. Existing clients
paired with private setup text can continue using their original CLI bridge.
The new Watch interface never asks for that text. For a self-hosted build,
set the Watch Info.plist key `ReflexioRelay` to the HTTPS origin approved
for the Mac. The default is `https://relay.reflexio.ai`. Forward POST
`/v1/pair/*`, `/v1/receive`, `/v1/send` and `/v1/reply` with Authorization,
X-Admission and X-Request. Keep all headers and bodies out of logs.

For iOS 18+ **Remote voice chat**, use a separate device name with
`reflexio-agent remote iphone --relay https://relay.example.org`. Keep
this command running and enter its private setup text only in the iPhone
app. Keep it out of chat, history, screenshots and logs. Revoke with
`reflexio-agent remote iphone --revoke`.

## Talk to the agent

On Apple Watch, tap the microphone, allow access, and speak for up to
30 seconds. Tap **Send** or **Cancel**. For a short question, hold the
microphone until you see **Release to send**. Slide away to cancel.
At the time limit the recording waits for your decision. Tap **Ask more**
to continue in the same chat. To start from the watch face, touch and hold the face, tap
**Edit**, swipe to **Complications**, select a slot and choose **Reflexio →
Talk to Reflexio**. Press the Digital Crown to save. Circular, corner,
rectangular and inline slots are supported on compatible faces.

Tap the complication to open voice chat and start listening. Allow microphone
access on first use. Tap **Send** or **Cancel**. Opening the app from the app
grid leaves the microphone off. If pairing is required or delivery is pending,
resolve that first and tap the microphone when ready. A face tap never sends
a recording or discards a pending question.

The Watch displays each answer. By default, it taps your wrist while the
app is active. Turn on **Speak replies** in **Settings** to hear new answers
on the output shown under the switch. To change outputs, use AirPlay in
Control Center. **Play reply** reads one answer on the current output
without changing the switch. People nearby can hear the Watch speaker.
For recorded questions the Mac generates up to 420 characters of speech
when playback is requested. Text appears first. If the Mac cannot generate
or deliver the audio in time, the Watch tries its installed voice instead. Removing
headphones stops playback. Turn the switch off to silence automatic replies.
If the saved device is disconnected, use **Turn off for [device]** instead.
For hands-free use, try
“Siri, ask Reflexio.” The system handles Siri audio independently.

On iPhone, tap **Dictate or type**, enter your message, then tap **Send**.
Select **Read aloud** or enable **Speak replies** after checking the
audio destination. Speech can play on the speaker. The **Ask Reflexio**
App Intent also accepts a message and returns a dialog. Siri and the OS
may interrupt a long request. Foreground **Retry delivery** retries the same
encrypted packet for up to 270 seconds. Check the Mac chat before sending
again if a request times out. Siri requests have no persistent retry.

## Pairing protocol

Each Watch creates a device-only Ed25519 signing key in Keychain. The
Mac pins its public key at installation. For each attempt the Watch signs
a new ephemeral X25519 public key with the prefix `rx3:invite`. The relay
stores the public offer against the hash of the registered public key for
five minutes. That tag is stable across attempts. A pilot-approved Mac
requests the offer and checks its signature before providing a fresh
X25519 public key. The relay lookup identifier stays internal. Both endpoints
derive a secret with HKDF-SHA256 over the X25519 exchange, using both public
keys in Watch-first order as salt and `rx2:` plus the internal invitation identifier as context.
Separate HMAC-SHA256 labels derive the two proofs, the comparison number
and a fresh chat key. Comparing numbers is necessary to authenticate the
exchange. Never approve mismatched numbers. The Watch releases the approval proof
only after **Pair**. The Mac verifies it before saving the new link. The Watch saves the result in
its device-only Keychain after verifying the Mac proof. The Mac stores its
link in an owner-only file. The host sponsors the new chat route with its
existing admission, without giving that credential to the Watch.

## Transport and limits

A random 32-byte key stays on the endpoints. Both derive the route as
SHA-256 of UTF-8 `rx1:route` followed by the raw key. Each packet uses
AES-256-GCM with a random 12-byte nonce, ciphertext and 16-byte tag. The
request authenticates `rx1:ask`, the reply authenticates `rx1:reply` plus
the raw request packet's SHA-256 digest. The host checks a five-minute
clock window and reuses the first 16 digest bytes as the run UUID under
the session lock. This deduplicates retries while the run events exist.
Messages are limited to 1,500 Unicode scalars and replies to 6,000.

Watch recordings use the same encrypted request envelope. Its plaintext
contains the four bytes PCM1, an eight-byte big-endian Unix timestamp,
then 16 kHz mono signed 16-bit little-endian PCM. The maximum packet is
960,040 bytes. The Watch deletes the temporary recording after sending
or canceling and stores the encrypted retry packet with file protection.
The Mac transcribes locally using the same model as desktop dictation.
The transcript goes into the conversation and to the selected AI provider.
The voice header reveals the kind of input to the relay.

A host can offer speech by returning a `speech` provider name alongside
`reply`. A playback request uses the same encrypted envelope with plaintext
`AUD1`, an eight-byte big-endian timestamp, the original recording packet's
32-byte SHA-256 digest, and a zero-based part byte. It cannot specify text
or a provider. The host serves only the latest offered recording for up
to five minutes in the same listener. It caches the result for retries.
While rendering, the encrypted response can carry `WAIT`. The Watch then
polls with a fresh nonce, leaving the link available for another recording.
The decrypted response is empty if unavailable. Otherwise it contains
`AUD1`, a 32-byte SHA-256 of the full audio, a one-byte part count and up to
64,000 audio bytes. The client verifies the assembled digest across at most
six parts. Each encrypted response stays under the 65,536-byte relay limit.
The Mac bounds synthesis waiting to 25 seconds and the Watch bounds the
whole transfer to 35 seconds.

The relay sees IPs, timing, sizes and stable routes. It can delay, drop or
replay packets. It holds one packet and response per active route in memory
for up to five minutes. The Mac and its configured model provider process
plaintext as usual. This preview has no automatic LAN switching, background
push, file transfer, or unattended availability guarantee.

### Send after a pause

On Watch open the gear and enable **Send after pause** for tap-to-talk.
This is off by default. Speak for at least half a second and stay quiet for
two seconds. Expect one submission. A brief pause, initial silence or a
short burst should not send. Try Cancel and press-and-hold separately.
Holding should still wait for release. Loud backgrounds can prevent a
pause, and a long thinking pause can submit early. Use Send now or leave
the option off for manual control. The 30-second recording limit remains.
