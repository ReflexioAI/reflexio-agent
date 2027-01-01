#!/bin/bash
# Run in a disposable checkout. XcodeGen regenerates the local Xcode project.
set -euo pipefail
cd "$(dirname "$0")/.."
git rev-parse HEAD
sw_vers
arch
xcodebuild -version
if [[ $(uname -m) != arm64 || $(sw_vers -productVersion) != 27.* ]]; then
    echo "Apple Silicon checks require macOS 27 on arm64." >&2
    exit 1
fi

uv run --locked --python 3.12 pytest -q tests/test_desktop.py::test_signed_mac_bundle_starts_notification_renderer

cd ios
build=$(mktemp -d "${TMPDIR:-/tmp}/reflexio-simulator.XXXXXXXX")
trap 'rm -rf "$build"' EXIT
xcodegen generate
previous=$(awk '/^CURRENT_PROJECT_VERSION / {print $3}' Version.xcconfig)
test -n "$previous"
xcodegen generate
device=$(xcrun simctl list devices available -j | jq -er '[.devices[][] | select(.name | startswith("iPhone"))][0].udid')
xcodebuild test -derivedDataPath "$build" -scheme Reflexio \
    -destination "platform=iOS Simulator,id=$device" CODE_SIGNING_ALLOWED=NO
plist="$build/Build/Products/Debug-iphonesimulator/Reflexio.app/Info.plist"
plutil -lint "$(dirname "$plist")/PrivacyInfo.xcprivacy"
uv run --no-project --python 3.12 python ../packaging/macos/apple_version.py "$plist" "$previous"

xcodebuild build -derivedDataPath "$build" -scheme ReflexioWatch \
    -destination 'generic/platform=watchOS Simulator' CODE_SIGNING_ALLOWED=NO
watch="$build/Build/Products/Debug-watchsimulator/ReflexioWatch.app"
for info in "$watch/Info.plist" "$watch/PlugIns/ReflexioTalk.appex/Info.plist"; do
    uv run --no-project --python 3.12 python ../packaging/macos/apple_version.py "$info" "$previous"
done
