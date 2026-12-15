# Remote voice for Apple Watch and iPhone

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
   Follow the Apple Watch steps below. Verify that a short message reaches the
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

## Connect Apple Watch

Use the standalone watchOS 11+ app and an approved Mac running the updated
Reflexio service. Leave the Mac awake, online and signed in to a provider.
The Watch uses Wi-Fi or cellular. You can leave the iPhone at home.

1. Open Reflexio on the Watch. It shows six digits for five minutes.
2. On the Mac, enter the digits in the **Connect Apple Watch** pop-up and
   press **Confirm** or Enter. Keep any initial zeros. The pop-up opens once
   on an approved, unpaired Mac. Reopen it using the Watch icon in chat.
3. Tap **Allow** on the Watch only if you started this request. Compare the
   new number on both screens. If they differ, cancel. If they agree, choose
   **Numbers match** on the Mac. Keep the Watch app open until
   the message field appears.
4. Send a short message. The service maintains the outbound connection,
   retries after network interruptions and restores it after restart.
   **Paired** describes the saved link. Relay status describes the Mac’s
   connection, regardless of whether the Watch is currently online.

Each approved Mac has one Watch slot. To change Watches or stop access,
open the Watch icon and choose **Manage Watch → Disconnect Watch**. Previously accepted work can finish.
Chats stay on the Mac. **Forget this Mac** on the Watch removes the local
Keychain item and pending message. Use both steps before pairing again.
If an invitation expires, request a new code. If a final confirmation is
interrupted and only one side shows paired, disconnect it before retrying.

## Operator setup

See the [pilot runbook](../cloud/apps/relay/README.md) for host approval.
The Watch icon appears in chat on the host after provisioning. Existing clients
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

Tap **Dictate or type**, use the system keyboard or dictation and tap
**Send**. Select **Read aloud** or enable **Speak replies** after checking
the audio destination. Speech can play on the speaker. The **Ask Reflexio**
App Intent also accepts a message and returns a dialog. Siri and the OS
may interrupt a long request. Foreground **Retry delivery** retries the same
encrypted packet for up to 270 seconds. Check the Mac chat before sending
again if a request times out. Siri requests have no persistent retry.

## Pairing protocol

The short code locates a single-use invitation held in memory for five
minutes. Only an approved host can claim it on the private pilot. The relay
limits claims per host and bounds open invitations. The Watch commits to
its ephemeral X25519 public key with SHA-256 before the Mac offers its key.
After Allow, the Watch reveals its public key and a proof. Both endpoints
derive a secret with HKDF-SHA256 over the X25519 exchange, using both public
keys in Watch-first order as salt and `rx2:` plus the code as context.
Separate HMAC-SHA256 labels derive the two proofs, the comparison number
and a fresh chat key. Comparing numbers is necessary to authenticate the
exchange. Never approve mismatched numbers. The Watch saves the result in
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

The relay sees IPs, timing, sizes and stable routes. It can delay, drop or
replay packets. It holds one packet and response per active route in memory
for up to five minutes. The Mac and its configured model provider process
plaintext as usual. This preview has no automatic LAN switching, background
push, file transfer, or unattended availability guarantee.
