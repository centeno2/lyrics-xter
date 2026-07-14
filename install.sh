#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
INSTALL_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/lyrics-xter"
BIN_DIR="${HOME}/.local/bin"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    printf 'python3 no esta instalado o no se encuentra en PATH.\n' >&2
    exit 1
fi

if ! command -v playerctl >/dev/null 2>&1; then
    printf 'playerctl no esta instalado. En Arch: sudo pacman -S playerctl\n' >&2
    exit 1
fi

mkdir -p "$INSTALL_ROOT" "$BIN_DIR"

if [ ! -d "$INSTALL_ROOT/.venv" ]; then
    "$PYTHON_BIN" -m venv "$INSTALL_ROOT/.venv"
fi

"$INSTALL_ROOT/.venv/bin/python" -m pip install --quiet --upgrade pip >/dev/null
"$INSTALL_ROOT/.venv/bin/python" -m pip install --quiet --upgrade "$ROOT_DIR"

ln -sf "$INSTALL_ROOT/.venv/bin/lyrics-xter" "$BIN_DIR/lyrics-xter"

printf '\nInstalado. Si ~/.local/bin no esta en PATH, añade esto a tu shell:\n'
printf 'export PATH="$HOME/.local/bin:$PATH"\n\n'
printf 'Luego ejecuta: lyrics-xter\n'
