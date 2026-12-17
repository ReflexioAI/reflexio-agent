# iPhone relay sidecar

Run on the existing Watch pilot only. The overlay depends on the pilot's
`edge` service, its read-only list of approved SHA-256 fingerprints and its
HTTPS host. It publishes no ports and creates no cloud resources. The process
loads the list at startup. Recreate both relay services after changing it.

## Rollout

For deployment and rollback, confirm the pilot's Compose `.env` sets
`RELAY_ADMISSIONS_FILE` to the absolute path of the approved fingerprints
file or export that variable before running Compose.

1. Check free memory and transfer allowance. Confirm the existing HTTPS
   `/ready` returns 204. Back up the Caddyfile and copy this directory to
   `/opt/reflexio-relay/phone`. From `/opt/reflexio-relay` run
   `docker compose -f compose.yaml -f phone/compose.phone.yaml up -d --build --no-deps phone`.
2. In the existing HTTPS site insert
   `reverse_proxy /v2/* 127.0.0.1:8788` above the existing catch-all proxy.
   Preserve the bind-mounted file inode. Run
   `docker compose exec -T edge caddy validate --config /etc/caddy/Caddyfile`.
   Reload the file with `docker compose kill -s USR1 edge` on Caddy releases
   supporting signal reload. Avoid recreating the shared network namespace.
3. Check `/ready` before, during and after a phone connection, plus a real
   Watch turn. Check failed admission, one-time pairing and access revocation
   with a disposable profile. Do not log request paths, payloads or headers.
4. To roll back, restore the saved Caddyfile in place and reload it. Run
   `docker compose -f compose.yaml -f phone/compose.phone.yaml rm -sf phone`.
   Leave the pilot, its admissions and its certificate volume intact.

## Protocol

A host presents its existing admission bearer over TLS. Each approved host
gets one waiting or active connection. A private random 128-bit code is
shown once by the CLI. The path contains a domain-separated digest of the
code. Waiting ends after five minutes or the first phone connection.
The phone proves knowledge of the code with HMAC-SHA256 over its loopback
port and random challenge. The host adds fresh randomness and sends the
first authenticated encrypted record. Each direction has a separate
HMAC-derived AES-256-GCM key and an implicit 96-bit sequence number.
Stream zero carries the ephemeral device token. Other stream IDs carry
HTTP bytes or an empty close record. The broker sees timing, lengths,
routing and admission metadata. Protect the code even after use because
the protocol does not provide forward secrecy against later code disclosure.

For a local lab, use a synthetic admission file and run
`uv run python cloud/apps/phone/broker.py PATH`. Set `RX_LOCAL_BROKER=1`
only in the Debug simulator scheme. The host tests inject their own endpoint.
