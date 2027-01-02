#!/usr/bin/env bash
set -euo pipefail
# Build a standalone Linux bundle using PyInstaller.
#
# Defaults to --onedir because modern Linux distributions (e.g. Ubuntu 26.04+ and
# hardened hosts) mount /tmp with `noexec`, which prevents PyInstaller --onefile
# binaries from executing shared libraries unpacked into /tmp/_MEI*.
#
# Usage:
#   ./build_linux_binary.sh                          # Recommended: --onedir (works with /tmp noexec)
#   ./build_linux_binary.sh --onefile                # Optional single ELF (run with TMPDIR="$HOME/.cache/sparta-tmp")
#   ./build_linux_binary.sh --onefile --runtime-tmpdir /var/tmp

SCRIPT_PATH="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")"
SCRIPT_DIR="$(dirname "$SCRIPT_PATH")"
if [ -d "$SCRIPT_DIR/sparta_studio" ]; then
    DIR="$SCRIPT_DIR"
    REQ_FILE="$DIR/requirements_linux.txt"
elif [ -d "$SCRIPT_DIR/../../sparta_studio" ]; then
    DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
    REQ_FILE="$SCRIPT_DIR/requirements_linux.txt"
else
    echo "Ошибка: не найден каталог sparta_studio рядом со скриптом." >&2
    exit 1
fi
cd "$DIR"

MODE="--onedir"
RUNTIME_TMPDIR=""

while [ $# -gt 0 ]; do
    case "$1" in
        --onedir)
            MODE="--onedir"
            ;;
        --onefile)
            MODE="--onefile"
            ;;
        --runtime-tmpdir)
            shift
            if [ $# -eq 0 ]; then
                echo "Ошибка: после --runtime-tmpdir нужен абсолютный путь (например /var/tmp)." >&2
                exit 2
            fi
            RUNTIME_TMPDIR="$1"
            if [[ "$RUNTIME_TMPDIR" != /* ]]; then
                echo "Ошибка: --runtime-tmpdir должен быть абсолютным путём (начинаться с /)." >&2
                exit 2
            fi
            ;;
        -h|--help)
            echo "Использование: $0 [--onedir | --onefile [--runtime-tmpdir /abs/path]]"
            exit 0
            ;;
        *)
            echo "Неизвестный аргумент: $1" >&2
            exit 2
            ;;
    esac
    shift
done

HOST_ARCH="$(uname -m)"
case "$HOST_ARCH" in
    x86_64|amd64)
        ARCH_TAG="amd64"
        MDLDEC_BIN="mdldec_linux-amd64"
        ;;
    aarch64|arm64)
        ARCH_TAG="arm64"
        MDLDEC_BIN="mdldec_linux-arm64"
        ;;
    *)
        ARCH_TAG="$HOST_ARCH"
        MDLDEC_BIN="mdldec_linux-amd64"
        ;;
esac

if [ ! -d "$DIR/.venv_linux" ]; then
    python3 -m venv "$DIR/.venv_linux"
    "$DIR/.venv_linux/bin/pip" install --upgrade pip
    "$DIR/.venv_linux/bin/pip" install -r "$REQ_FILE"
fi
"$DIR/.venv_linux/bin/pip" install pyinstaller

OUT_NAME="SPARTA_3D_Model_Studio_PRO_Linux_${ARCH_TAG}"
PYI_ARGS=(
    --noconfirm --clean "$MODE" --windowed
    --name "$OUT_NAME"
    --paths "$DIR"
    --collect-submodules sparta_studio
    --collect-submodules OpenGL.platform
    --collect-data certifi
    --hidden-import certifi
    --hidden-import OpenGL.arrays.numpymodule
    --hidden-import OpenGL.arrays.ctypesarrays
    --hidden-import OpenGL.arrays.lists
    --hidden-import OpenGL.arrays.strings
)

if [ -f "$DIR/bin/mdldec/$MDLDEC_BIN" ]; then
    PYI_ARGS+=(--add-binary "$DIR/bin/mdldec/$MDLDEC_BIN:bin/mdldec")
fi
if [ -f "$DIR/bin/mdldec/activities.txt" ]; then
    PYI_ARGS+=(--add-data "$DIR/bin/mdldec/activities.txt:bin/mdldec")
fi
if [ -f "$DIR/bin/studiomdl.exe" ]; then
    PYI_ARGS+=(--add-data "$DIR/bin/studiomdl.exe:bin")
fi
if [ "$MODE" = "--onefile" ] && [ -n "$RUNTIME_TMPDIR" ]; then
    PYI_ARGS+=(--runtime-tmpdir "$RUNTIME_TMPDIR")
fi

"$DIR/.venv_linux/bin/pyinstaller" "${PYI_ARGS[@]}" "$DIR/sparta_studio/main.py"

if [ "$MODE" = "--onedir" ]; then
    echo "Готовая Linux-сборка (--onedir, совместима с /tmp noexec): $DIR/dist/$OUT_NAME/$OUT_NAME"
else
    echo "Готовый --onefile ELF: $DIR/dist/$OUT_NAME"
    if [ -z "$RUNTIME_TMPDIR" ]; then
        echo "Подсказка: на системах с /tmp noexec (Ubuntu 26.04+) запускайте с TMPDIR=\"\$HOME/.cache/sparta-tmp\"."
    fi
fi
