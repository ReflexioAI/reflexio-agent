#!/bin/sh
# Install the command for this user from a checkout of Reflexio Agent.
set -eu
cd "$(dirname "$0")"
project=$(pwd -P)
if command -v uv >/dev/null 2>&1; then
    runner=uv
else
    bootstrap=$(mktemp -d)
    trap 'rm -rf "$bootstrap"' EXIT
    curl -fsSL https://astral.sh/uv/0.12.21/install.sh -o "$bootstrap/install.sh"
    UV_UNMANAGED_INSTALL="$bootstrap/bin" sh "$bootstrap/install.sh"
    runner="$bootstrap/bin/uv"
fi

bin_dir=$("$runner" tool dir --bin)
target="$project/.venv/bin/reflexio-agent"
command_path="$bin_dir/reflexio-agent"
mkdir -p "$bin_dir"
if [ -e "$command_path" ] || [ -L "$command_path" ]; then
    if [ "$(readlink "$command_path" || true)" != "$target" ]; then
        echo "An existing command occupies $command_path. Move it and run the installer again." >&2
        exit 1
    fi
fi
interpreter=3.12
if [ -x "$project/.venv/bin/python" ]; then
    interpreter="$project/.venv/bin/python"
fi
case "${1-}" in
    --browser) set -- --extra browser ;;
    "") set --
        if [ -x "$interpreter" ] && "$interpreter" -c 'import playwright' 2>/dev/null; then
            set -- --extra browser
        fi ;;
    *) echo 'Usage: ./install.sh [--browser]' >&2; exit 2 ;;
esac
UV_PROJECT_ENVIRONMENT="$project/.venv" "$runner" sync --locked --inexact --no-dev --python "$interpreter" "$@"
if [ ! -L "$command_path" ]; then
    ln -s "$target" "$command_path"
fi
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) "$runner" tool update-shell || echo "Add $bin_dir to your PATH to use the short command."
       echo "Open a new terminal, or run $command_path in this one." ;;
esac
echo "Installed. Run reflexio-agent to start."
