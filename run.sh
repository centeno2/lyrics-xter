#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$ROOT_DIR/.venv"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    printf 'python3 no esta instalado o no se encuentra en PATH.\n' >&2
    exit 1
fi

if ! command -v playerctl >/dev/null 2>&1; then
    printf 'playerctl no esta instalado. En Arch: sudo pacman -S playerctl\n' >&2
    exit 1
fi

if [ ! -d "$VENV_DIR" ]; then
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install --quiet --upgrade pip >/dev/null
"$VENV_DIR/bin/python" -m pip install --quiet -r "$ROOT_DIR/requirements.txt"

exec "$VENV_DIR/bin/python" -m lyrics_xter "$@"
