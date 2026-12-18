#!/bin/sh
# MUIOGO-AI installer for macOS and Linux.
#
#   ./scripts/install.sh --country PHL          (options: ./scripts/install.sh --help)
#
# This file only finds a Python and hands over to scripts/install.py, where the whole
# installer lives. Windows runs the same install.py through scripts/install.ps1.
set -e
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
target="$here/install.py"

# 1. A Python 3.8 or newer already on this machine.
for py in python3 python; do
    if command -v "$py" >/dev/null 2>&1 \
        && "$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
        exec "$py" "$target" "$@"
    fi
done

# 2. Otherwise uv's own Python; uv is installed first if it is missing.
MUIOGO_AI_USER_PATH="$PATH"
PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export PATH MUIOGO_AI_USER_PATH
if ! command -v uv >/dev/null 2>&1; then
    echo "==> Installing uv (https://astral.sh/uv), which provides Python"
    if ! curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null; then
        echo "ERROR: could not install uv. Install Python 3 or uv, then run this again." >&2
        exit 1
    fi
fi
exec uv run --no-project --python 3.12 python "$target" "$@"
