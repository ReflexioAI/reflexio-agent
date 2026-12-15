# Remote voice plan v1

Goal: leave the iPhone at home, dictate from Apple Watch, hear the answer on
the selected audio route and continue the same conversation on the Mac.

1. Keep the public forwarding service and protocol in this repository. Keep
   managed deployment, keys and operators outside it. Use an outbound Mac
   connection and ordinary HTTPS from the Watch. Validate local forwarding,
   disconnection, bounded retries and confidentiality of message contents.
2. Give each remote client its own pairing material and chat. Let the host
   revoke it. Verify that a lost response cannot cause duplicate work.
3. Use one native client on iPhone and watchOS. Verify system text input,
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
   Pair using the Mac setup text. Verify that a short message reaches the
   expected Mac chat. Verify cellular service and connect the AirPods.
2. Turn off the iPhone and disable Watch Wi-Fi. Verify cellular connectivity.
   Say “Siri, Ask Reflexio”, then “Remember juniper in this chat. Reply ready.”
   Expect Ready in the AirPods. Check the Watch audio destination before
   enabling automatic speech. Use only synthetic content for this test.
3. Open the Watch app, dictate “What word did I ask you to remember?” and
   send. Expect juniper both on screen and in the AirPods. Confirm one new
   turn on the Mac. Lower the wrist during another reply and raise it again.
   Check the result or use Retry delivery once. Verify no duplicate user turn.
4. Disconnect cellular, send a short test, and relaunch. Expect the draft
   with Retry delivery and Dismiss. Reconnect and retry. Confirm one answer.
   Restore the phone and Wi-Fi. Record OS, route, network, observed results
   and any interruptions without including pairing data.

## Run the developer preview

The standalone watchOS 11+ app and iOS 18+ **Remote voice chat** share a
text-only client. Each device gets a separate persistent conversation with
the same Reflexio installation. The Mac must have a configured provider,
remain awake and online, and keep the bridge command running. This command
doesn't enable the desktop app's sleep prevention or grant its host tools.

1. Run `node cloud/apps/relay/server.cjs` with Node 24. The single-process
   service listens on 127.0.0.1, port 8787 (override with PORT). For devices,
   terminate HTTPS on a trusted reverse proxy with a valid certificate.
   Forward POST /v1/{receive,send,reply}, Authorization and X-Request.
   Allow 18-second polls, limit incoming connections, rates and request sizes,
   and keep request bodies and authorization headers out of logs. There is
   no public admission control. Restrict access to your own test network.
   A managed relay.reflexio.ai is proposed, not provisioned.
2. From the checkout on your Mac, run
   `uv run --locked reflexio-agent remote watch --relay https://relay.example.org`
   with your origin. Use `127.0.0.1` over HTTP only in simulator debug builds
   on the same Mac, e.g. `http://127.0.0.1:8787`. Add `--demo` for offline
   responses. Use another name and process for each additional device.
3. In ios run `xcodegen generate`, open Reflexio.xcodeproj, select
   **ReflexioWatch** or **Reflexio**, select a destination, sign and run.
   On iPhone open **Remote voice chat** from the connection screen.
   Enter the entire private setup text printed on first run in **Setup text**
   (use the paired phone keyboard if available), then **Pair Mac**.
   This only saves the setup in the local Keychain. Send a message to verify
   connectivity. Anyone with the setup can act as this client. Keep it out of
   browser history, screenshots, shared clipboards, logs and shell arguments.
4. Tap **Dictate or type**, use the system keyboard or dictation and tap
   **Send**. Select **Read aloud** or enable **Speak replies** after checking
   the audio destination. Speech can play on the speaker. The **Ask Reflexio**
   App Intent also accepts a message and returns a dialog. Siri and the OS
   may interrupt a long request. Foreground **Retry delivery** retries the same
   encrypted packet for up to 270 seconds. Check the Mac chat before sending
   again if a request times out. Siri requests have no persistent retry.
5. Stop the bridge with Ctrl-C. Restart with the same name and origin to
   resume. Run `uv run --locked reflexio-agent remote watch --revoke` to
   remove its key and stop accepting new work. Previously accepted work can
   finish. Chats remain on the Mac. Choose **Forget this Mac** on the device
   to erase its pairing and pending packet. Revoke and pair again if lost.

## Transport and limits

A random 32-byte key stays on the endpoints. Both derive the route as
SHA-256 of UTF-8 `rx1:route` followed by the raw key. Each packet uses
AES-256-GCM with a random 12-byte nonce, ciphertext and 16-byte tag. The
request authenticates `rx1:ask`, the reply authenticates `rx1:reply` plus
the raw request packet's SHA-256 digest. The host checks a five-minute
clock window and reuses the first 16 digest bytes as the run UUID under
the session lock. This deduplicates retries while the run events exist.
Messages are limited to 1,500 Unicode scalars and replies to 6,000.

The relay sees IPs, timing, sizes and stable routes. It can delay, drop or
replay packets. It holds one packet and response per active route in memory
for up to five minutes. The Mac and its configured model provider process
plaintext as usual. This preview has no automatic LAN switching, background
push, file transfer, or unattended availability guarantee.
