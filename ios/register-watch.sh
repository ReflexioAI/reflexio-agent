#!/bin/bash
# Pilot operator step after installing and launching the signed Watch app.
# Only the Ed25519 public key crosses the Xcode device connection.
set -eu
umask 077
device=${1:?Choose the trusted Watch identifier from xcrun devicectl list devices}
root="${REFLEXIO_HOME:-$HOME/.reflexio-agent}/remote"
mkdir -p "$root"
scratch=$(mktemp -d "$root/register.XXXXXX")
trap 'rm -f "$scratch/watch.pub"; rmdir "$scratch"' EXIT
xcrun devicectl device copy from --device "$device" --timeout 45 \
    --domain-type appDataContainer --domain-identifier ai.reflexio.watch \
    --source tmp/watch.pub --destination "$scratch/watch.pub"
test -f "$scratch/watch.pub" && test ! -L "$scratch/watch.pub" || exit 1
test "$(wc -c < "$scratch/watch.pub")" -eq 32 || exit 1
if ! ln "$scratch/watch.pub" "$root/watch.pub" 2>/dev/null; then
    if ! cmp -s "$scratch/watch.pub" "$root/watch.pub"; then
        echo "Different Watch registered. Revoke the old registration first." >&2
        exit 1
    fi
fi
echo "Watch registered."
