# Development

[Live tests](#live-testing) · [Documentation](#maintaining-the-guides) · [Locales](#interface-locales) · [Mac preview](#mac-desktop-preview) · [Lean builds](#lean-builds)

See [the architecture guide](design.md). Use Node.js 24, uv, and a running Docker daemon. Install the locked development dependencies and Chromium from the repository root.

```sh
uv sync --locked
npm ci
uv run playwright install chromium
docker pull python:3.12-slim
```

**CI Fast** runs on pull requests and pushes to `main`. It checks file
hygiene, lint, types, Python unit tests, offline agent evaluations, the chat HTTP
API, and web unit and integration tests.

**CI Full** runs daily at 06:23 UTC. Before deploying, run **CI Full** from the
Actions tab on the branch or tag you plan to deploy and wait for it to pass.
Apply the `ci-full` label when a pull request needs the full suite. CI Full
includes Docker, browser, macOS notification, and coverage checks.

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

The Python gate uses pytest-cov and coverage.py to measure statements and branches across the entire agent package, including service subprocesses. The combined score must be above 90% in each executable source file and at least 91% across the package. Use `uv run coverage html` to inspect the latest Python run.

The JavaScript gate uses Node 24 and Istanbul. It runs the browser suite against a temporary instrumented copy of the application and exercises the Electron entry point with a simulated Electron API. Mark new Playwright tests that exercise the application UI with `pytest.mark.browser` so they contribute to this report. It measures standalone and inline scripts under `src/`, including files with zero hits. Each executable file or inline script must exceed 90% statement and line coverage. JavaScript and TypeScript each retain a 91% aggregate minimum for both metrics. The report is written to `coverage-js/coverage-final.json`.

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

### Mac pointer checks

In Companion voice chat without window sharing, put a test app in the
auto-hidden Dock. Say “Click TextEdit in the Dock using only the mouse,
then check that it opened.” Expect one click on its icon and a fresh
observation of the app. Repeat with the icon missing or covered and
confirm no click or fallback launch occurs.

With window sharing off, use two visible scratch windows. Ask by voice
to drag a test image from Finder into the editor. Verify the image appears
once in the intended document. Check that a covered destination or a
changed window blocks the drop. For a page with animated status icons,
check that the agent can click a stationary button away from the icons.

Use a disposable foreground drawing window with a native event log, an
in-window menu and a native context menu. Use the real computer tool with
a fresh screenshot and pass each returned frame to the next operation.
Compare app state and received events, including button, flags, timestamp,
location and click count. Keep other windows and personal data out of view.

| Sequence | Expected outcome |
| --- | --- |
| Hover for 300 ms, right-click an item and left-click its visible inline menu entry. Repeat on a native menu target. | The first selection changes the item. The native menu starts tracking even if the window capture omits it. Dismiss it locally. |
| Shift triple-click, Command middle-click, then hold a primary click for 500 ms. | Counts advance through three with Shift, button 2 receives Command and the last press lasts at least half a second. |
| Option-drag from (140,110) via (140,310) and (420,310) to (420,110) around a central obstacle. Drag back with secondary and out with middle. | Each route has one matching down and up. The first stays clear of the obstacle and retains Option at both corners. |
| Scroll by (89,0), then (−42,71) pixels over a nested view. | The target receives horizontal then diagonal pixel deltas with opposite horizontal signs. |
| Submit an off-window waypoint, reuse the rejected frame, then take a fresh screenshot and cancel a secondary drag during its initial hold. | Neither invalid request starts. Cancellation releases the secondary button at the origin with no drag motion. |

### Dictation checks

Use the [speech cases](dictation-cases.jsonl) in a disposable profile.
Replay synthetic 16 kHz mono PCM16 audio with one model or language change
at a time. Separate cold start from warm latency and device recordings from
synthetic results. Check names, numbers, negation and mixed languages.
Silence should leave the draft unchanged. Cancel during preview and check
that late text cannot overwrite a draft. Test Watch and Mac insertion on
real devices with disposable content.

## Maintaining the guides

Keep installation and navigation in the [README](../README.md). Give each
workflow one home and link to it. Document decisions, permissions, recovery
and examples that a reader cannot get from `--help` or a source file.
Keep rollout plans, benchmark snapshots and live results in issues or PRs.

When behavior changes, check labels and commands against the running client.
Follow relative links, including section anchors, after moving content.
Markdown under `src/` can be runtime input. Treat prompt edits as behavior
changes and follow [live testing](#live-testing).

## Platform settings

Settings pages depend on the host and the client. `tests/test_linux_settings.py`
runs the chat with a Linux host and a Linux client that has no device voices.
Use the `linux` or `privacy` (macOS) value of the `launch_link` fixture to pin
the host. `tests/js/desktop.test.cjs` covers Linux Electron switches and alerts.

| Page | macOS host | Linux host |
| --- | --- | --- |
| Notifications | Desktop alerts, morning brief and check-ins | Desktop alerts, morning brief and check-ins |
| Keyboard shortcuts (desktop) | ⌘ ⌃ ⌥ ⇧ key names | Ctrl, Alt, Shift and Super key names |
| AI providers | Keychain | Secret Service keyring, with a fix when none is available |
| Voice | System voices | Device voice is marked not installed without speech-dispatcher voices |
| Personal data | Regional preferences, browser location, files, integrations and Apple Shortcuts | Regional preferences, browser location, files and integrations |
| Computer Use | Shown | Hidden |
| Permissions | Mac privacy controls | Microphone and supported desktop alerts |

Before a release, run these checks on a Linux desktop. Automated tests cannot
exercise them:

1. Start the service, then open `reflexio-agent desktop` on GNOME (Wayland) and
   on an X11 session. Send a test notification from **Settings → Notifications**
   and click it to return to the chat.
2. Set a dictation shortcut, switch to another app and press it. On Wayland,
   approve the desktop's shortcut prompt first.
3. With speech-dispatcher and espeak-ng installed, choose **Device voice** and
   select **Preview voice**. Remove them and confirm the option is marked not installed.
4. Lock GNOME Keyring, open **AI providers** and follow the hint. On a server
   without a keyring, confirm `service start --session-key` works.
5. Choose a notes folder with the native folder dialog, and dictate with a
   USB or Bluetooth microphone.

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

## Mac desktop preview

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

### Mac updates

Merging to main leaves installed apps alone. To ship a stable release, bump the
project version to a higher major.minor.patch, refresh the lock, then build from
the reviewed commit. On each target Mac architecture, use a Developer ID
Application identity and a validated notarytool Keychain profile.

```sh
uv run --managed-python --python 3.12 --locked python packaging/macos/build.py \
  --identity "Developer ID Application: YOUR NAME (TEAMID)" --profile reflexio-notary
```

This signs the nested runtimes and app, submits the app to Apple, staples its
ticket, generates the ZIP and feed in dist, then signs and notarizes the DMG.
Omit both flags for a local preview. To regenerate the feed from an already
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

The patch contains RXD1 followed by big-endian offset and length pairs.
Offset 0xffffffff introduces literal bytes, otherwise copy from the base ZIP.
Interrupted full downloads resume by byte range when supported. The partial
file is keyed by the target SHA-256. Check both the complete digest and the
embedded bundle version before serving the ZIP to Squirrel on a random
loopback path. Native signature verification still applies. The cache
keeps the installed ZIP and the target ZIP until the next preparation.
A fresh installation needs a full transfer before incremental updates can work.
If a patch is missing, corrupt or cannot be applied, the client uses the full ZIP.

Upload the DMG, `Reflexio-Agent-<arch>.json` and `Reflexio-Agent-<arch>.zip`
for each supported architecture (arm64 or x86_64) to a draft GitHub Release
tagged `v<version>`. Publish it as latest only once the assets are ready. Never
overwrite an existing version. To roll back, ship the fix with a higher version.

The packaged app checks the public GitHub latest release endpoint, rejects
downgrades and non-stable tags, and uses Electron's native macOS updater for
Developer ID builds. Preview users get a link to the release instead. For a
release smoke test, launch the prior signed build from Applications, check
manually, inspect Release Notes, close the window and verify no download starts.
Check again and choose Download Update. Hide and reopen progress. Verify
a truncated download offers retry and an invalid patch falls back to a full ZIP.
Repeat with automatic updates enabled. Confirm preparation finishes without
quitting. Choose Later, reopen the panel, and try Restart Now during a turn.
Expect a busy message, then a successful relaunch once the turn ends. Compare
the installed build, profile marker and a fresh chat with the original.

For timing, compare `last-update.json` under the Electron user data directory
with the matching ShipIt log. The former contains local timestamps, version,
bytes and stage offsets in milliseconds. Exclude time spent waiting for user
confirmation or task completion. The automated staging tests require a single
small patch on a shifted runtime fixture, byte identity and no repeat download.
The packaged app keeps dependencies in the signed Python runtime and agent
sources in Resources/agent. The optional installer adapter targets only the
pinned Electron version. Revalidate the native probe on both Mac architectures
before changing that pin. An incompatible probe retains standard scheduling.
CLI-managed services remain independent and require their own upgrade.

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


### Native Mac passkeys

Supply a Developer ID provisioning profile for `ai.reflexio.agent` with
Associated Domains through `REFLEXIO_MAC_PROFILE` or
`~/Library/Application Support/Reflexio/Signing/agent.provisionprofile`.
Keep the profile outside version control. The signer embeds it in the main
app and adds `webcredentials:relay.reflexio.ai`. Without a profile the app
uses browser setup. Verify that the relay association file and Apple's CDN
list both the Mac and iPhone application identifiers before testing the
signed build. Check the system sheet on a physical Mac separately from
virtual-authenticator tests.
