# Private Watch relay pilot

Use one dedicated host in us-west-2. The deployment keeps the Mac bridge,
Watch pairing key, AWS identity, DNS and any approved device list outside
the repository. It does not change other applications. The deployment
script declines plans above USD 7 per month in base charges. Check
[AWS pricing](https://aws.amazon.com/lightsail/pricing/) for additional
transfer, address and tax costs.

## Prepare

1. Provision the Mac from the repository root with
   `uv run --locked reflexio-agent remote watch --prepare --relay https://relay.reflexio.ai`.
   The command exits after printing a fingerprint. An already provisioned
   pilot can reuse its existing admission. Keep the host credential private.
2. Copy only the 64 hexadecimal characters after **Relay admission fingerprint**
   into a private operator file outside the checkout, one per approved Mac.
   This is SHA-256 of the ASCII route token. The relay needs neither the
   pairing key nor a stored bearer token. Do not log request headers or bodies.
3. The pilot uses a read-only approval file. Empty or malformed files fail
   startup. Each admitted route has a burst of 30 requests and regains one
   per second. Only Caddy publishes a port. Keep the default local binding
   during testing. Public access still needs monitoring and upstream traffic
   protection before expansion beyond this small pilot.

## Test on a local Docker host

Run commands from this folder. Use a dedicated Compose project so teardown
cannot affect another service.

```sh
export RELAY_HOST=localhost RELAY_BIND=127.0.0.1:8443
export RELAY_ADMISSIONS_FILE=/absolute/path/to/admissions
docker compose -p voice-lab up -d --wait
docker compose -p voice-lab cp edge:/data/caddy/pki/authorities/local/root.crt ./lab.crt
curl --cacert ./lab.crt -i https://localhost:8443/ready
```

Expect HTTP 204. Test clients must use the same origin as their Mac pairing.
Trust the lab root only in a disposable simulator and isolated client process.
Use a separate local pairing and remove the lab after testing with
`docker compose -p voice-lab down -v`. Never delete the production TLS volume
during a routine update.

## AWS operator steps

Use a role approved for this account. The script needs the following Lightsail
actions in us-west-2. Allow list operations as required by AWS and restrict
mutations to the pilot where supported.

- Read with GetInstances, GetInstance, GetOperation, GetInstancePortStates,
  GetStaticIps, GetBlueprints and GetBundles.
- Create with CreateInstances, PutInstancePublicPorts, AllocateStaticIp and
  AttachStaticIp. The names are `reflexio-voice-relay` and
  `reflexio-voice-relay-ip`. No IAM edits or other environment access are needed.
- For rollback, the operator needs DetachStaticIp, ReleaseStaticIp and
  DeleteInstance. Keep a separate administrator recovery path for maintenance.

For a restricted deployment role, reserve CreateInstances and AllocateStaticIp
for a separate provisioning identity. Scope AttachStaticIp and
PutInstancePublicPorts to the provisioned instance ARN, and restrict inventory
reads to us-west-2. Use the provisioning identity for the initial `--create`
run. The restricted role can run the read-only checks before provisioning.

Verify the intended AWS account number independently. Preflight reads DNS and
inventory and checks an active Ubuntu 24.04 IPv4 bundle. It does not prove
permission to create resources. The second command incurs charges.

```sh
export AWS_PROFILE=reflexio-deploy AWS_REGION=us-west-2 AWS_DEFAULT_REGION=us-west-2
export RELAY_AWS_ACCOUNT=YOUR_EXPECTED_12_DIGIT_ACCOUNT
node lightsail.cjs "$RELAY_ADMISSIONS_FILE"
node lightsail.cjs "$RELAY_ADMISSIONS_FILE" --create
```

The launch script embeds the exact Compose, Caddy, relay and admission files.
Only HTTPS on TCP 443 is retained in the Lightsail public firewall. Check the
firewall after launch. If creation stops partway, inspect the named resources
in Lightsail before continuing or rolling back. The script refuses to overwrite
an existing instance or static IP. Startup can take several minutes.

After confirming attachment, create only the **relay** A record in the
authoritative reflexio.ai zone pointing at the returned static IPv4. Keep
the record direct for TLS validation. Check that no old AAAA or CNAME
points elsewhere. Verify `curl -i https://relay.reflexio.ai/ready` returns
204 with normal certificate validation and repeat the Watch checklist.
An attached address alone does not prove successful provisioning.

For maintenance, temporarily allow SSH from the operator's own IP through
Lightsail and close it again after use. From /opt/reflexio-relay as root,
replace admissions with the current list (readable to the container user)
and run `docker compose up -d --force-recreate --no-deps relay --wait`.
This clears cached replies. Revoke the Mac pairing separately. To suspend
all clients, stop the relay. For full rollback, remove only the pilot DNS
record, detach and release the static IP and delete the pilot instance.


## Watch invitations

After installing and launching the Watch app, the pilot operator runs
`ios/register-watch.sh <trusted-watch-identifier>` from the repository root.
Check the identifier in Xcode first. The Mac stores the public verification
key in `remote/watch.pub`. Keep the signing key on the Watch. Discovery uses
a stable public key hash, and only the pinned signature is accepted.
Run the updated Mac service and follow [Connect Apple Watch](../../../docs/remote-voice.md#connect-apple-watch).
The Mac sponsors its Watch route while listening. The relay accepts
unauthenticated invitation creation with a random poll token. It limits
creation to four per second globally. Discovery shares the host budget.
Legacy numeric claims are limited to one per host per ten seconds. Neither a poll token nor an invitation authorizes chat. Keep
X-Admission, Authorization, request bodies and replies out of logs.
Disconnect a Watch from Devices. To revoke the Mac too, remove the
operator admission, recreate the relay and run `reflexio-agent remote watch --revoke`.
