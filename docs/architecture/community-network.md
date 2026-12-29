# Sharing useful solutions

Keep shared knowledge voluntary. Contribute a reproducible method and tests.
Keep conversations, local data and account configuration at home. A new
version is a candidate until a different installation checks it.

## Author, reviewer, recipient

1. An author builds a release from deliberately selected public material.
   `reflexio-agent package export NAME --digest HASH` emits the active release
   exactly as installed. It excludes live records, credentials stored elsewhere,
   personal edits and usage history. Read every exported part. Anything placed
   in the release itself travels with it.
2. A contributor keeps the name, sets a higher revision and records the parent
   digest. Include a statement of the problem and independently reproducible
   examples. Never attach private failure transcripts.
3. A reviewer inspects both artifacts and supplies separate acceptance cases.
   Run the comparison below. Record the two release digests, test digest,
   environment, failures, cost and the reason for accepting or rejecting.
4. A curator publishes reviewed JSON and a trusted digest through channels
   they control. The commands below only produce local output. No automatic
   uploads, recommendations, votes, telemetry or model training occur.
5. A recipient can import an offline file or fetch an explicitly selected
   public HTTPS catalog with a trusted digest. Installation remains a separate
   host decision. Host approval of one release never approves the next.

```sh
reflexio-agent package inspect v1.json
reflexio-agent package inspect v2.json
reflexio-agent package evaluate v2.json --digest NEW --baseline v1.json --previous OLD --cases checks.json
reflexio-agent package promote v2.json --digest NEW --baseline v1.json --previous OLD --cases checks.json > candidate.json
reflexio-agent package catalog candidate.json
reflexio-agent package catalog candidate.json --digest REVIEWED_CATALOG_DIGEST
```

In host chat, open `/packages`, choose **Import catalog**, select a JSON file
up to 1.4 MB and enter the digest from your trusted curator. Review that
catalog before proceeding. Host import replaces discovery results and may
disable revoked software. It does not grant installation permission.

For remote retrieval replace the file argument in the last command with
the direct HTTPS URL. No redirection, account login or automatic update
is supported. The catalog contains `releases` and a `revoked` array of release
digests. Import replaces the available listing and keeps revocations. Active
revoked packages and dependents are disabled on a successful import. A local
file conflict stops the import. Reconcile that conflict before relying on
the revocation. Offline clients only learn about revocation on the next import.

## Evidence and limits

For a new release provide independent checks and omit the baseline. For
updates, promotion requires every candidate check to pass and at least one
baseline failure. Equivalent results keep the current release. A failed
check blocks promotion. Promotion writes one candidate catalog to stdout.
Keep prior safe revisions available for rollback. Fork under another name
when preferences differ. Installing a local development artifact directly
does not assert it passed a curator's checks.

A case has an input and an expected output. For data, input is a key path
relative to parts. For a retriever, see
[synthetic cases](../../examples/capabilities/cases.json). The isolated
process receives numeric adjacency lists and seed indexes. The host validates
bounded results and rechecks memory before returning names. Exercise it with
`package recall related --query Carmel --digest HASH`. Invalid output or an
execution failure falls back to ordinary matches. Truncated output is rejected.
If Docker cannot confirm cleanup, the command reports that failure to the owner. Disabling it leaves
ordinary recall intact. The graph is reconstructed at query time.

Matching text and graph outputs alone cannot assess usefulness, accessibility,
malicious instructions or phishing. Inspect prompts, links, translations,
dependencies and executable changes, test denied access, review licensing
and try the real workflow in isolation. Never trust a digest provided only
by an unverified publisher. A digest identifies content. It cannot establish
publisher identity. This protocol supports independently curated catalogs.
A public registry, identity service, signing authority and moderation team
are separate operational decisions.

## Discovery in conversation

When the user wants an optional feature, the host agent can use the existing
search operation with `kind=packages`. Matching runs locally. Results contain
names, revision numbers, part types and availability. Authors, descriptions,
instructions and executable content stay out of the model response. The
owner reviews installation in `/packages`. Discovery cannot perform a network
request, install a package or publish an improvement.
