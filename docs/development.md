# Development

[Live tests](#live-testing) · [Documentation](#maintaining-the-guides) · [Locales](#interface-locales) · [Mac preview](#mac-desktop-preview) · [Lean builds](#lean-builds)

Start with the [design guide](design.md) and [repository map](design.md#repository-map).
Use Node.js 24, uv, and a running Docker daemon. Install the locked development
dependencies and Chromium from the repository root.

```sh
uv sync --locked
npm ci
uv run playwright install chromium
docker pull python:3.12-slim
```

Check the repository workflows for current CI coverage. Use the `ci-full`
label for a full pull request run. Before publishing or deploying, verify
that **CI Full** and all applicable platform checks passed for the release
commit. The [hosted runner fallback](#hosted-runner-capacity) applies only
to development PRs.

The signed Mac notification test and iPhone simulator share one
`xcode-27` runner. Changes matching the paths in `iphone.yml` trigger this
job directly. On pushes with the `ci-full` label, CI Full runs it once
alongside the separate Intel test. Scheduled and manual full runs also
test both Apple Silicon targets. Adding unrelated labels does not start
another full suite.

To reproduce the Apple Silicon job, run `./ios/check-apple.sh` in a clean,
disposable checkout on an Apple Silicon Mac with macOS 27, Xcode 27, an
iPhone simulator, uv, jq and XcodeGen. It prints the commit and platform,
tests the signed desktop app, regenerates the iOS project, runs the
simulator tests and checks the app build identity. See the hosted runner
policy below before using local results for a development PR.

Run the quality and coverage checks locally with these commands.

```sh
uv run --locked pre-commit run --all-files
uv run ruff check .
uv run ruff format --check .
uv run pyright --threads 4
uv run pytest -q -rs --cov=reflexio_agent --cov-report=term --cov-report=json
uv run --locked python tests/check_python_coverage.py coverage.json
npm run check
npm run coverage
```

| Scope | Python | JavaScript |
| --- | --- | --- |
| Unit | `uv run pytest -m unit` | `npm run test:unit` |
| Integration | `uv run pytest -m integration` | `npm run test:integration` |
| End to end | `uv run pytest -m e2e` | |
| Agent behavior | `uv run pytest -m evaluation` | |

Tag new pytest cases with one test tier. Add the `evaluation` marker to offline behavioral scenarios such as profile personalization, tool selection, and nested-agent budgets. Evaluations also run in the full suite and use no provider credentials.

ESLint checks browser scripts (including inline HTML), Electron entry points, and test code. Node's test runner exercises UI components with jsdom. The Python Playwright suite drives the shared chat UI against a temporary offline agent. `npm run test:e2e` runs its chat smoke tests.

CI Fast tests Python 3.12. CI Full uses Python 3.13 for Linux coverage to avoid slow tracing of large PDF glyph tables on 3.12. It shares one Linux runner across setup, tests and coverage reporting. Pytest distributes the `not browser` selection across four workers and the browser selection across five workers to overlap browser waits. On Linux a fork server preloads imports while each test still starts its own web service with a fresh home. The browser run collects both Python and JavaScript coverage. The runner combines both Python data files before enforcing the package and per-file thresholds. The chat smoke cases also run against the original web assets in `npm run check`. The local commands above let you check each language independently.

The Python gate uses pytest-cov and coverage.py to measure statements and branches across the entire agent package, including service subprocesses. The combined score must be above 90% in each executable source file and at least 91% across the package. Use `uv run coverage html` to inspect the latest Python run.

On Macs without a second loopback address, four network tests report skips
for `127.0.0.2`. After a fresh, successful pytest run, run the following
commands in the same checkout before evaluating coverage. Resolve any failures
in the native run separately.

```sh
uv run --locked python tests/loopback_coverage.py
uv run --locked coverage json
uv run --locked python tests/check_python_coverage.py coverage.json
```

Docker builds a cached test image from the locked dependencies. The four
tests run with only the container's loopback interface and read-only source
mounts. The helper adds the results to the native coverage data after all
four pass. No host network changes or administrator privileges are needed.

The JavaScript gate uses Node 24 and Istanbul. It runs the browser suite against a temporary instrumented copy of the application and exercises the Electron entry point with a simulated Electron API. Mark new Playwright tests that exercise the application UI with `pytest.mark.browser` so they contribute to this report. It measures standalone and inline scripts under `src/`, including files with zero hits. Each executable file or inline script must exceed 90% statement and line coverage. JavaScript and TypeScript each retain a 91% aggregate minimum for both metrics. The report is written to `coverage-js/coverage-final.json`.

## Dead code checks

After setup, run `make dead-code` for the same checks as CI Fast. Ruff and
ESLint check local usage. Deptry checks Python dependencies against `src`.
Vulture blocks findings at 80% confidence or higher in `src` and `packaging`.
Knip checks JavaScript and TypeScript files, exports and dependencies.
Update `knip.js` for new runtime entry points. It reads script references
from the top-level interface HTML files automatically.

Run `make dead-code-full` to also see lower-confidence Python candidates.
The weekly workflow prints these in its scan log for review. Check framework
callbacks, dynamic imports, platform-specific code and coverage before
removing anything. The scanners never delete files.

## Hosted runner capacity

Use this exception only when GitHub reports that no hosted runner was
available and the job never started. A cancellation alone is insufficient.

1. Check `gh pr checks <pr>` and the job annotations. Confirm the run belongs
   to the current PR head. Verify that no runner was assigned and zero steps
   ran. A test failure, setup error, timeout during execution, manual
   cancellation or unknown cause keeps the PR open.
2. Once the workflow finishes, retry only the affected job once. Get its
   `databaseId` from `gh run view <run-id> --json jobs` and run
   `gh run rerun --job <job-id>`. If it passes, follow the normal merge process.
   Continue below only if the retry shows the same capacity problem.
3. In a clean checkout, compare `git rev-parse HEAD` with
   `gh pr view <pr> --json headRefOid --jq .headRefOid`. Run the same job
   commands with the locked dependencies on compatible hardware. Verify that
   the expected tests ran and passed. Keep the PR open if any test failed,
   was skipped or could not be verified. A different OS version cannot
   verify a requirement specific to the requested version.
4. Record the full head SHA, links to both attempts, capacity evidence,
   local OS and architecture, commands, results and any remaining platform
   differences in the PR. Obtain and record a maintainer's explicit approval
   for that exception. Confirm all other checks and requested reviews passed,
   then merge only the verified SHA. A new head requires fresh verification
   and approval.

Leave the hosted result visible. Never mark a canceled job successful,
bypass branch protection or use this exception to waive live testing.

## Live testing

Every coding agent must live-test behavior changes in addition to running
the automated checks above. This includes changes to prompts, tools, the
agent loop, and user interactions.

1. Draft cases before testing. Write down the starting state, the exact prompt
   or steps, and an observable expected result. Cover the intended flow and
   a relevant edge or failure case. For fixes, include the reported scenario.
2. Launch the changed checkout locally through the affected entry point.
   For example, use `uv run --locked reflexio-agent service start` and open
   the web or desktop client against that service. Use disposable test data.
   When behavior depends on a model or tool, exercise the real provider or
   tool. Mocked responses and offline evaluations alone cannot verify it.
3. Check the outcome directly. For example, if the agent creates a note,
   open the file and verify its contents. Fix failures and rerun affected
   cases after changes. Clean up test data you created.
4. In the PR, summarize the local setup, cases, expected and observed results,
   and pass or fail status. Omit secrets and private data. If a case is
   blocked, state what prevented it and what remains unverified before merge.

Validate platform integrations on the relevant device. Include permission
denial, revocation, cancellation and recovery. Distinguish device recordings
from synthetic input. Check the result at its destination, especially for
pointer automation, dictation and notifications.

Test [changes in intent](design/guidance.md#follow-the-users-evolving-intent) at
each stage the operation supports. Compare the destination with what the
agent tells the user.

| When the stop or correction arrives | Expected outcome |
| --- | --- |
| While the agent is deciding | It discards the obsolete decision. |
| After the tool starts, while the change can still be prevented | The obsolete change never happens, even if an earlier approval arrives late. |
| After the destination accepts the action but before confirmation returns | The agent accounts for the effect once. A delayed reply cannot trigger a duplicate or overwrite newer work. |
| When the outcome cannot be determined | The agent explains the uncertainty and withholds retries and conflicting changes. |

For a simplification, compare the same task before and after. Choose measures
that reflect the intended benefit, such as user decisions, successful reuse,
model calls or recovery steps. Verify the result and check for costs shifted
elsewhere. For example, fewer calls are useful only if the relevant evidence
and permission checks survive. Report observations in the PR.

The [dictation cases](../tests/data/dictation-cases.jsonl) provide reference
transcripts for comparing recognition across languages and input conditions.
For a paired Mac voice-control trial, use the
[disposable editor and recorded request](../tests/benchmark_companion.py).
Check the field and checkbox directly and count any manual insertion steps.

### Compare coding routes

Run `uv run --locked python tests/benchmark_coding.py` only when you intend
to use local Ollama with `qwen3.5:4b` and your signed-in Codex CLI. This pilot
uses Docker and temporary Git repositories. It approves only its own fixture
assignments. It sends synthetic tasks and files to Codex and never publishes.
Each JSON line is an RSI Lab session. Compare the independent check, held-out
regressions, elapsed seconds, required approvals and token usage per route.
Use `--routes native internal codex claude opencode` to try all five routes
with the corresponding clients installed. The pilot declines installation,
sign-in and publication. Check that the internal route actually delegated.
Compare cached tokens separately. This measures two configured paths, including
their different models. It does not establish a general routing threshold.

### Evaluate chat answers

Run the [presentation cases](../tests/data/presentation-cases.jsonl) through
the changed chat with a real provider and disposable profile. Start a new
chat for each case. Use the same model and inputs across revisions. Record
the first useful fact on screen or in speech, taps to reach it, panning,
elapsed time, model calls and any missing evidence. Try both phone and
desktop widths. Score the outcome even when the model chooses a different
layout. Keep these observations separate from the saved-reply browser tests
in [test_chat_assets.py](../tests/test_chat_assets.py).

Replay the photo case with both verified URLs as ordinary links in an earlier
reply. Ask to see the photos in chat without repeating the URLs. Expect the
pair inline with credits. Then request different photographs. Previously
shown images must never count as new results.

For a scope check, ask for a table just this once. Then give a recurring
preference for short bullets on phone plan comparisons. Run `/extract`,
inspect the resulting skill and try a new comparison and an unrelated
request. Verify the scope and remove the disposable profile.

### Check web media results

Run `uv run --locked python tests/benchmark_media.py` with Playwright WebKit
and Chromium installed. This opt-in benchmark uses a temporary profile and
contacts public websites. It checks caption ranking on real pages, direct
catalog links and controlled video and private-link observations. It replays
the selected results through the local chat service and checks image decoding,
one-click playback clocks, links and width on phone and desktop layouts.
Use `--capture DIRECTORY` to inspect the public samples. Review the actual
subjects, captions and attribution. The WebKit layout uses the phone stylesheet.
It cannot establish physical iPhone playback.

Run separately with `--ollama MODEL` for the page-selection cases with a
locally installed model on port 11434. Report these results separately.
The prompts supply the article or product page, never the expected file.
Include timeouts and source failures. This measures selection within a
given source, not the ability to find an arbitrary site on the web.

### Measure local delivery

With Docker running and a MiniMax subscription key exported as `MINIMAX_API_KEY`,
run `uv run --locked python tests/benchmark_delivery.py find`. Repeat with
`report`, `chain`, `share` and `error`. Each invocation spends real quota on
a fresh synthetic CLI profile. Keep the same script, model and machine on both
revisions. Warm the Docker image first. Alternate revisions for at least three
trials per case. Count failures and timeouts, then compare median and worst
elapsed time, calls, serialized request bytes and reported tokens by case.

Check the delivered note, totals, chained row count, explicit interpretation
and missing-file response. Only the interpretation case should send the
fitness rows. The script checks known markers in synchronous MiniMax HTTP
bodies. It cannot detect every paraphrase, side channel or other transport.
Also test host disclosure, edits and paired access through the web UI.

## Maintaining the guides

Keep installation and navigation in the [README](../README.md). Give each
workflow one home and link to it. Document decisions, permissions, recovery
and examples that a reader cannot get from `--help` or a source file.
Keep plans, implementation designs, benchmark snapshots and live results outside
the repository. Keep thresholds and call sequences in code and tests.

Use the [design guide](design.md) to place durable changes. Define a term
once in [definitions](design/definitions.md). Before adding a
[fundamental principle](design/principles.md), check the
[existing deductions](design.md#derived-principles). When a new recommendation
recurs, [name it](design/guidance.md#derived-principles), link its foundations
and give a counterexample. Keep specific applications under
[Engineering decisions](design/guidance.md#engineering-decisions). Record
guarantees that must survive implementation changes as
[invariants](design/invariants.md) and test their failure paths.

When behavior changes, check labels and commands against the running client.
Follow relative links, including section anchors, after moving content.
Markdown under `src/` can be runtime input. Treat prompt edits as behavior
changes and follow [live testing](#live-testing).

## Interface locales

Add a UTF-8 JSON catalog in `src/reflexio_agent/interfaces/assets/locales/` with
a canonical BCP 47 filename such as `fr.json` or `zh-Hant.json`. Set `label`
to the language's native name and copy the message keys from `es.json`. Use
the original English strings as keys and preserve named placeholders such as
`{title}`. Both the chat and desktop connection screens build their locale
lists from these files. Missing messages fall back to the English source text.

Use `localize(englishMessage)` for labels created in JavaScript. Static labels
and accessibility attributes are bound before conversation content is loaded.
For layout and interaction patterns, see [UI conventions](ui-conventions.md).

## Apple build identity

Use the stable major.minor.patch in pyproject.toml for each Apple release.
Build from a clean Git checkout. Mac packaging and iPhone project generation
record the full Git revision and assign a numeric build in Apple's three-part
format. The native Mac About panel shows the app version, build and short commit.
The Mac update feed continues to compare release versions, so shipping an update
requires a new release version even when the build has advanced.

Use one signing Mac and user for distribution. The counter in
`~/Library/Application Support/Reflexio/apple-build` serializes builds across
worktrees. Signed Mac packaging also checks the installed copy in /Applications.
Independent machines do not share that counter. Compare against the
last distributed build before sharing as described in [the iPhone guide](../ios/README.md#identify-a-build).
Simulator CI generates two identities and checks the compiled second app against
the first. Signed builds and App Store distribution are separate from this CI job.

## Internal TestFlight

Use the signing Mac for releases. Apple handles [iPhone installation and updates](../ios/README.md#testflight).
The command builds the passkey variant from `ios/owner.yml` for team `J3P9VN3GLW`.
It uses Xcode's signed-in account by default. Neither CI nor the Reflexio server needs an Apple key.

### One-time setup

1. In Xcode, sign in to the team with permission to distribute builds. Install
   XcodeGen and uv. Ensure the local automatic signing profile for
   `ai.reflexio.iphone` supports HealthKit and Associated Domains.
2. In [App Store Connect](https://appstoreconnect.apple.com/apps), select the iOS app
   for that exact bundle ID. If missing, [create the app record](https://developer.apple.com/help/app-store-connect/create-an-app-record/add-a-new-app/).
   Check who already has access before uploading. Eligible App Store Connect users
   may see internal builds.
3. Under **TestFlight → Internal Testing**, [create an internal group](https://developer.apple.com/help/app-store-connect/test-a-beta-version/add-internal-testers/)
   for the intended testers. Enable automatic distribution for that group if desired.
   Only invite team members who should have app access. Phone auto-install is a
   separate choice in TestFlight.

### Build and verify

From a clean checkout, supply the last distributed iPhone build number for this
bundle, including any build from another Mac. Use `0` only for a first build.

```sh
uv run --no-project --python 3.12 python packaging/macos/testflight.py PREVIOUS_BUILD
```

This generates an isolated Xcode project and signs a device archive under
`dist/testflight-*/`. It checks the app ID, signature, capabilities, privacy
manifest, export declaration, version, build and commit. It neither uploads nor
reserves the build for distribution. The local archive uses development signing.
Xcode manages distribution signing at upload. For a missing profile, resolve
**Signing & Capabilities** in Xcode for the [passkey build](../ios/README.md#passkey-builds) first.

### Upload a verified release

After CI Full, platform checks and release approval, run from the reviewed
`origin/main` revision. This builds a fresh archive and reserves its build number.

```sh
uv run --no-project --python 3.12 python packaging/macos/testflight.py PREVIOUS_BUILD --upload
```

The export requests **TestFlight Internal Only** and keeps the verified build
number. It cannot go to external testers or the public App Store. Keep the archive
and symbols for crash reports. If export fails, check App Store Connect for the
build before retrying. A retry generates a new number. Never reset the counter.

If Xcode reports missing credentials, refresh the account in **Xcode → Settings →
Apple Accounts**. A development profile alone cannot distribute a build. Verify
the team's distribution signing permissions. Xcode can create a distribution
profile during upload.

For unattended export, an authorized release operator can append
`--api-key /private/path/AuthKey.p8 KEY_ID ISSUER_ID` to the upload command.
Use an [App Store Connect team key](https://developer.apple.com/help/app-store-connect/get-started/app-store-connect-api/)
with the minimum necessary permissions. Team keys span apps. Keep the private
file outside the checkout on the signing Mac. Never paste its contents into a
command, chat or log. This option authenticates only export and upload. The
device archive still needs the local development signing identity and profile.

The shared iPhone target in [ios/project.yml](../ios/project.yml) declares
[no non-exempt encryption](https://developer.apple.com/documentation/bundleresources/information-property-list/itsappusesnonexemptencryption)
for each build. Review this with the account holder before changing encryption,
including bundled code such as noVNC, or the scope of distribution. If the
classification changes, update the declaration and archive check together.

Match the version and build under **TestFlight** and wait for processing.
Check internal group access and add the build manually if needed. Verify
installation on an invited iPhone, match **About Reflexio for iPhone** to
the archive, and check passkey sign-in and chat. For the next build,
verify **Update** or automatic installation on that phone.

## Mac desktop preview

Build the location module with the Mac SDK. A source checkout can still open
chat without the SDK, but a packaged app must include `Contents/Resources/location.node`.
Follow the [desktop permission guidance](ui-conventions.md#desktop-engineering-guidance).
Verify that the signed main app alone has the location entitlement and that
the OS records location access under `ai.reflexio.agent`. Use an isolated
profile to test access, revocation, Retry, and turning profile location off.

On a Mac with the Command Line Tools and uv, build for the current CPU with
`uv run --managed-python --python 3.12 --locked python packaging/macos/build.py`.
The builder packages the pinned Electron runtime, a copy of uv-managed Python,
the locked runtime dependencies and the shared UI in `dist/Reflexio-Agent-<arch>-preview.dmg`.
The preview uses an ad hoc signature for local testing. Public distribution still
requires Developer ID signing of nested code, hardened runtime configuration,
notarization and stapling. Do not distribute the preview as a signed release.

Mount the image, copy the app to a test folder and eject the volume before launching.
Verify the copy with `codesign --verify --deep --strict "Reflexio Agent.app"`.
Use a temporary profile to avoid touching your own tasks and accounts.

```sh
profile=$(mktemp -d)
open -n --env REFLEXIO_HOME="$profile" "./Reflexio Agent.app" --args --user-data-dir="$profile/ui"
```

Check provider setup, close the window, reopen it from the menu bar, then quit.
The profile's `.internal/state/service.url` should disappear. Repeat with a CLI service already
running under the same REFLEXIO_HOME and confirm it survives app quit.
The app and CLI share the same default profile at ~/.reflexio-agent.

### Native Mac passkeys

Supply a Developer ID provisioning profile for `ai.reflexio.agent` with
Associated Domains through `REFLEXIO_MAC_PROFILE` or
`~/Library/Application Support/Reflexio/Signing/agent.provisionprofile`.
Keep the profile outside version control. The signer embeds it in the main
app and adds `webcredentials:relay.reflexio.ai`. Without a profile the app
uses browser setup. Verify the relay association file and Apple's CDN
with and without compression. Both cached responses must list the Mac and
iPhone application identifiers. Test a new signed build on a physical Mac
using a disposable profile. Confirm the system prompt opens without a browser,
cancel once, retry and check that quitting during setup exits cleanly.

Only the authenticated local host starts and completes enrollment. The
sandboxed view serves an empty document from memory, with no relay scripts,
session cookies or desktop bridge. Accept the exact portless origin
`https://relay.reflexio.ai` only for the active native enrollment challenge
on the default host. Browser verification still uses the configured origin
including its port.

### Mac updates

The packaged app checks the latest GitHub release 15 seconds after startup,
then every six hours. Resume and unlock catch up on missed checks. Show the
invitation without taking focus and wait for a click before transferring any
update. Closing the invitation records the tag and dismissal time in
`update-reminder.json` in Electron's user data directory. Manual checks and
newer tags bypass the 24-hour reminder delay.

Keep the signed bundle free of generated files. Run Python helpers with
`-B` to avoid unnecessary writes. The Mac build also creates an empty
regular file named `__pycache__` beside Python sources before signing.
This blocks cache directory creation even when an interpreter omits `-B`.
Keep the file owner-writable so ShipIt can clear quarantine metadata.
The release step verifies these markers in the update ZIP. Test a
writable copy from the disk image and an extracted update by importing
`reflexio_agent.interfaces.web` with bundled Python without `-B`, then run
`codesign --verify --strict --deep` on each copy. If verification fails,
offer the official installer and keep the original app untouched.

Merging to main leaves installed apps alone. To ship a stable release, bump the
project version to a higher major.minor.patch, refresh the lock, then build from
the reviewed commit. On each target Mac architecture, use a Developer ID
Application identity and a validated notarytool Keychain profile.

For unattended builds on a signed-in Mac, enroll a separate profile once
in the file-based login keychain. Apple's [notarytool guide](https://developer.apple.com/documentation/technotes/tn3147-migrating-to-the-latest-notarization-tool)
explains how the default store differs. Enter an [app-specific password](https://support.apple.com/en-us/102654)
only at Apple's prompt. Keep passwords out of arguments, logs and the repository.

```sh
xcrun notarytool store-credentials reflexio-release \
  --keychain "$HOME/Library/Keychains/login.keychain-db" \
  --apple-id YOUR_APPLE_ACCOUNT_EMAIL --team-id TEAMID
```

Run the following from the release runner with the screen locked. Verify the
Developer ID signing key and GitHub release access in the same session.
This requires the login keychain to remain available. A locked keychain,
logout or reboot can require the owner to sign in again. Leave the Mac's
keychain and screen lock policies in place.

```sh
uv run --managed-python --python 3.12 --locked python packaging/macos/build.py \
  --identity "Developer ID Application: YOUR NAME (TEAMID)" \
  --profile reflexio-release --keychain "$HOME/Library/Keychains/login.keychain-db"
```

With an explicit keychain the builder checks access using `notarytool history`
before building. Both submissions use that same profile. For the default
store, omit `--keychain` and use your existing profile. Omit all signing
options for a local preview.

The build signs the nested runtimes and app, submits the app to Apple, staples
its ticket, generates the ZIP and feed in dist, then signs and notarizes the
DMG. Publish only after the entire command succeeds. If a submission is
interrupted, check `xcrun notarytool history` and `xcrun notarytool log ID`
with the same `--keychain-profile` and `--keychain` before retrying.

To regenerate the feed from an already
signed and stapled app use
`uv run --locked python packaging/macos/release.py "/path/to/Reflexio Agent.app"`.

For incremental releases, add one or more
`--previous-zip /path/to/older/Reflexio-Agent-arm64.zip` flags to the signed
build command. Save the exact published ZIP outside the output directory
and verify its GitHub SHA-256 first. Use the same architecture and a distinct
version for each base. Upload the resulting `Reflexio-Agent-<arch>.from-<version>.rxd`
files alongside the normal files, verifying that the release asset digests match
the local files. Keep the full ZIP and JSON feed for first updates, skipped
versions and older clients. Do not include stale assets from earlier builds.

Upload the DMG, `Reflexio-Agent-<arch>.json` and `Reflexio-Agent-<arch>.zip`
for each supported architecture (arm64 or x86_64) to a draft GitHub Release
tagged `v<version>`. Publish it as latest only once the assets are ready. Never
overwrite an existing version. To roll back, ship the fix with a higher version.

Exercise the update from the preceding signed release. Verify integrity,
fallback to a full download, restart with work in progress and preservation
of the profile. For a running desktop app that supports unattended updates,
run `"/Applications/Reflexio Agent.app/Contents/MacOS/Reflexio Agent" --update-and-restart`
in the owner's session and verify the installed version and service after restart.
CLI installations need their own upgrade.

## Lean builds

For an installation that contains no factory UI files for optional pages, split a
fresh locally built wheel before signing or publishing. Use a new output folder.

```sh
uv build --wheel --out-dir dist/full
python3 packaging/lean.py dist/full/*.whl dist/lean
uv tool install dist/lean/*.whl
REFLEXIO_VIEW_SOURCE="$PWD/dist/lean/views" reflexio-agent interface restore tasks
```

Install only the lean wheel on the destination. Keep the matching views directory
on separate installation media. The lean wheel includes checksums for verification
and starts with chat alone on a fresh profile. Restore individual pages with the
command above. After a release changes a page's checksums, restore the selected
pages again from that release. Incompatible files stay inactive. The standard
build refreshes installed views on startup and respects explicit removals.
This split omits the page assets. The shared runtime, server functions and their
dependencies still ship. Keep this distinction in release notes.

## Optional software

Build the [examples](../examples/capabilities/build.py) in a temporary profile
as described in [capability packages](architecture/capability-packages.md).
For a lean distribution, run `uv build --wheel` and
`uv run python packaging/lean.py PATH_TO_WHEEL NEW_DIRECTORY`. The output
includes a smaller wheel, separate factory views, individual non-English
language packs and their catalog. Distribute only the requested languages.
Use [the acceptance plan](roadmap/composable-personal-agent.md) to check
upgrade, rollback, removal, provider setup and independent comparisons.
