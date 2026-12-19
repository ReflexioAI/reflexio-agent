# Owner access

[Local ownership and remote access](design.md#local-ownership-and-remote-access)
is the design rule for contributors. The current QR implementation loses its
pairing registry on service restart and WebKit uses an ephemeral data store.
Do not convert such a session into proof of ownership.

## Rollout and live cases

Use a disposable profile and an independent browser profile per device.
Keep the previous pairing path available until each replacement client passes.

1. Persistent identity. Restart the server and browser. Expect the same owner
   and device, fresh session credentials and unchanged chat history.
2. Passkey. Register from the host, then sign in from a different profile.
   Require user verification. Reject replay, remote setup, wrong origin and a
   mismatched public key. Verify workspace access without host administration.
   Recover locally and confirm the old credentials fail and notes remain.
3. Transport. Exercise a direct TLS connection and the same origin over an
   opaque TCP relay. The relay cannot terminate TLS. Reject an untrusted cert.
   Confirm a relay outage leaves local access working.
4. Reconnection. Interrupt a response, change network and restart the service.
   Restore the draft and session without repeating any mutating request.
5. Clients. Check Devices on wide and narrow screens. Revoke while online and
   offline. Verify automatic reconnect fails after removal. Exercise iPhone
   biometrics, desktop authenticators and Watch independently.
6. Migration. Upgrade an existing profile. Keep legacy clients isolated until
   all supported client builds can enroll. Then remove pairing UI, endpoints,
   translations and tests together. Do not publish a client that strands users.
7. Verify. Run the repository checks, review the trust boundaries independently
   and repeat the above against signed builds before enabling by default.

A passkey usable on multiple devices can authorize a new installation after a
disconnect. Reset the owner credential if its provider is compromised. Without
any remaining credentials, recovery requires administrative access to the host.

## Testing one host on relay.reflexio.ai

The implementation is opt-in. Run `uv run --locked pytest -q tests/test_owner.py`
with Chromium, Node and OpenSSL installed to exercise both paths locally
using temporary certificates and virtual authenticators. Never deploy these
test certificates. For an integration environment use the following layout.

- Keep HTTPS on port 443 for Watch and Apple's domain association. Mount
  `cloud/apps/relay/owner.caddy` into Caddy and import it inside the current
  site. Check the association returns JSON with status 200 and no redirect.
- Set UPLINK_TLS to the edge directory containing cert.pem, key.pem and
  admission-ca.pem. Use a dedicated private CA for one host. Validate
  `docker compose -f cloud/apps/relay/compose.owner.yaml config` before
  starting. The default edge binding is loopback. Set OWNER_EDGE_BIND to
  the test interface only when ready. Ports 9443 (client TLS) and 9444
  (authenticated host uplink) must be reachable for remote use.
- On the agent host set REFLEXIO_OWNER_ORIGIN to
  `https://relay.reflexio.ai:9443`, REFLEXIO_OWNER_UPLINK to
  `relay.reflexio.ai:9444` and REFLEXIO_OWNER_TLS to a private directory.
  Put the browser-facing certificate chain and private key in cert.pem and
  key.pem there, alongside admission.pem, admission-key.pem and uplink-ca.pem.
  The browser-facing key stays on the host. Use separate trust roots for
  admission and uplink server authentication. Start the service with a
  disposable profile and open Devices locally to create the owner passkey.
  The CLI flag `--local-only` disables both listener and uplink. On a Mac,
  setting REFLEXIO_OWNER_COMPUTER_USE to 1 before starting the host allows
  verified owner devices to use Computer Use within existing app permissions.
  Leave it unset to disable remote Computer Use. Command approvals stay local.
- For direct LAN testing, set REFLEXIO_OWNER_BIND to the private interface
  and resolve the same hostname to it on the client network. Omit the uplink
  for direct-only use. Public DNS alone routes via the relay. Automatic
  selection independent of DNS is still outstanding.
- Open the origin in a passkey-capable browser on the other computer.
  For the iOS 18.4 or newer owner build, generate the project with `cd ios && xcodegen generate --spec owner.yml`
  and sign with Associated Domains. Regenerate from project.yml to return to
  the standard build. Test first sign-in, background lock, retry, cancellation
  and removal with a disposable profile.
- For local recovery stop the service and run
  `reflexio-agent reset-remote-access` in the same profile from a host
  terminal with sudo. Confirm RESET and authenticate. This removes the
  host's registration and device list. Delete obsolete passkeys separately
  in the credential provider. Register again from Devices.

## Packaged Mac opt-in

For a provisioned single Mac, install the five host TLS files above under
`~/Library/Application Support/Reflexio/OwnerRelay` with access restricted
to the owner. Create an empty `.internal/state/owner-relay` file in the
intended profile and relaunch the app. This requests the dedicated endpoint
through the outbound uplink. Remove the marker and relaunch to return to the
previous sharing preference. Keep separate profiles for testing. Never copy
a demo profile's owner.json to a personal workspace.

## Release boundaries

One dedicated origin serves one host. Browser clients rely on control of DNS,
certificate issuance and the code served from that origin. TLS forwarding
alone does not protect against an operator who can substitute a trusted
certificate and serve different JavaScript. Do not share the origin among
unrelated owners. Review independent server identity verification before
a broader rollout. Treat a remembered browser profile as an unlocked device.

The default build retains legacy setup. Owner mode disables legacy network
sharing on that host. Test on a separate profile until migration is verified.
The existing Watch client lives in PR #254 and uses a voice-only credential.
It needs an independently revocable voice enrollment from the verified phone
or host. Never promote an existing Watch credential to workspace access.
The Windows host recovery flow, native desktop client sign-in, automatic
network selection, physical-device checks and legacy retirement remain open.


## Mac owner registration

Open Devices from the sidebar and choose **Create passkey**. On a provisioned
Mac, approve the system sheet to finish. If setup is interrupted, retry or
choose **Use browser**. Other desktop builds keep browser setup. A custom
origin uses its own browser flow.

Only the authenticated local host starts and completes native enrollment.
The sandboxed view serves a fixed HTTPS document from memory in a private
session. It never loads scripts or content from the relay.
It receives public registration options without a setup ticket, desktop
bridge or chat session. Apple supplies the portless origin
`https://relay.reflexio.ai`. Verify that exact origin only for the native
challenge on the default host. Keep browser verification bound to the
configured origin including its port. Issuing a new setup challenge replaces
the previous attempt. Registration creates no remembered device.

For a live check use an isolated profile and a validated TLS listener.
Cancel once and check that no tab opens. Retry, save a disposable passkey,
and sign in from a second device. Verify its row appears and disconnect it
from **Manage connection**. Check that the disconnected client loses access.
