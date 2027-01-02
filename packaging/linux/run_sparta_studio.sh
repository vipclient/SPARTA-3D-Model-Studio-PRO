#!/usr/bin/env bash
set -euo pipefail
SCRIPT_PATH="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")"
DIR="$(dirname "$SCRIPT_PATH")"
cd "$DIR"

# Ensure bundled native Linux mdldec binaries are executable
chmod +x "$DIR/bin/mdldec/mdldec_linux-amd64" "$DIR/bin/mdldec/mdldec_linux-arm64" 2>/dev/null || true

if [ ! -d "$DIR/.venv_linux" ]; then
    echo "[SPARTA] Первая настройка Linux-окружения (.venv_linux)..."
    PY_BIN="$(command -v python3 || true)"
    if [ -z "$PY_BIN" ]; then
        echo "Ошибка: не найден python3. Установите: sudo apt install python3 python3-venv python3-pip libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0"
        exit 1
    fi
    "$PY_BIN" -m venv "$DIR/.venv_linux"
    "$DIR/.venv_linux/bin/pip" install --upgrade pip
    "$DIR/.venv_linux/bin/pip" install -r "$DIR/requirements_linux.txt"
fi

exec "$DIR/.venv_linux/bin/python" -m sparta_studio.main "$@"
