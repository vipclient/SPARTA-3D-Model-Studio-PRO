#!/usr/bin/env bash
set -euo pipefail
SCRIPT_PATH="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")"
SRC="$(dirname "$SCRIPT_PATH")"
DEST="$HOME/.local/share/sparta-3d-model-studio-pro"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

echo "[SPARTA] Установка SPARTA 3D Model Studio PRO в $DEST ..."
mkdir -p "$DEST" "$BIN_DIR" "$APP_DIR"
# Copy app files while excluding any pre-created local virtualenv/build artifacts with stale absolute paths
tar -C "$SRC" --exclude='.venv_linux' --exclude='dist' --exclude='build' --exclude='__pycache__' -cf - . | tar -C "$DEST" -xf -
chmod +x "$DEST/run_sparta_studio.sh" "$DEST/build_linux_binary.sh"
chmod +x "$DEST/bin/mdldec/mdldec_linux-amd64" "$DEST/bin/mdldec/mdldec_linux-arm64" 2>/dev/null || true

ln -sf "$DEST/run_sparta_studio.sh" "$BIN_DIR/sparta-3d-studio"

cat > "$APP_DIR/sparta-3d-model-studio-pro.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SPARTA 3D Model Studio PRO
Comment=CS 1.6 / GoldSrc 3D Model Studio
Exec="$DEST/run_sparta_studio.sh" %f
Icon=$DEST/sparta_studio.png
Terminal=false
Categories=Graphics;3DGraphics;Development;
StartupWMClass=SPARTA 3D Model Studio PRO
EOF

update-desktop-database "$APP_DIR" 2>/dev/null || true
echo "[SPARTA] Готово! Запускайте из меню приложений или командой: sparta-3d-studio"
echo "[SPARTA] Совет: для компиляции .qc -> .mdl установите Wine (sudo apt install wine) или нативный studiomdl."
