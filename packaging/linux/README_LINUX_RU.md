# SPARTA 3D Model Studio PRO v{VERSION} — Linux Edition

Кроссплатформенная версия **SPARTA 3D Model Studio PRO** для **Ubuntu / Debian / Linux Mint / Arch / Fedora (`x86_64`; `arm64` — экспериментально, на реальном ARM64-железе не проверялось)**.

В релизный архив `.tar.gz` входят исходники Python + нативные утилиты `mdldec` (без PyInstaller-бинаря), поэтому запуск через `.venv_linux` не зависит от флага `noexec` на `/tmp`.

## Быстрый запуск (1 команда)
```bash
tar -xzf SPARTA_3D_Model_Studio_PRO_v{VERSION}_Linux.tar.gz
cd SPARTA_3D_Model_Studio_PRO_v{VERSION}_Linux
./run_sparta_studio.sh
```

## Установка в меню приложений Linux (.desktop + команда `sparta-3d-studio`)
```bash
./install_linux.sh
```

## Системные пакеты (если не установлены)
- **Ubuntu / Debian / Mint:**
  ```bash
  sudo apt update
  sudo apt install -y python3 python3-venv python3-pip libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0 wine
  ```
- **Arch Linux:**
  ```bash
  sudo pacman -S python python-pip mesa libxkbcommon-x11 xcb-util-cursor wine
  ```
- **Fedora:**
  ```bash
  sudo dnf install python3 python3-pip mesa-libGL libxkbcommon-x11 xcb-util-cursor wine
  ```

## Декомпиляция и компиляция GoldSrc MDL на Linux
- **Декомпиляция (`.mdl` → `.qc` + `.smd` + `.bmp`)**: работает нативно на Linux без Wine — в комплект вшиты `bin/mdldec/mdldec_linux-amd64` и `bin/mdldec/mdldec_linux-arm64`.
- **Компиляция (`.qc` → `.mdl`)**: автоматически использует встроенный `bin/studiomdl.exe` через `wine` (или нативный Linux `studiomdl`, если он есть в `PATH` / переменной `SPARTA_STUDIOMDL`).

## Опциональная локальная сборка ELF-пакета (PyInstaller)
```bash
# Рекомендуемый режим --onedir (не распаковывается в /tmp, работает на Ubuntu 26.04+ с /tmp noexec):
./build_linux_binary.sh

# Опционально одним файлом --onefile (при /tmp noexec задавайте TMPDIR в исполняемый каталог):
./build_linux_binary.sh --onefile
TMPDIR="$HOME/.cache/sparta-tmp" ./dist/SPARTA_3D_Model_Studio_PRO_Linux_amd64
```
