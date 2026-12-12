#!/usr/bin/env bash
set -euo pipefail

export PYTHONDONTWRITEBYTECODE=1
PACK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
else
    echo "[Indomitus Worker] Python 3 with tkinter is required to open the Control Panel." >&2
    exit 1
fi

cd "$PACK_DIR"
exec "$PYTHON_BIN" -B "$PACK_DIR/worker_control.py" "$@"
