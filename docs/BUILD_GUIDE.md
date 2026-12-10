# Инструкция по сборке — SPARTA 3D Model Studio PRO

**Автор:** SPARTA (CS-SPARTA.COM)  
**Целевая платформа:** Windows 10 / 11 x64  

---

## 1. Требования к среде сборки

- **ОС:** Windows 10 или Windows 11 (64-bit).
- **Python:** 3.12+ x64 (с модулем `tkinter`, входящим в официальный установщик Python для Windows).
- **Графический драйвер:** поддержка OpenGL 3.3 Core Profile (Intel / AMD / NVIDIA).
- **Инструменты GoldSrc (автоматически упаковываются в `bin/`):**
  - `studiomdl.exe` (Half-Life SDK Model Tools)
  - `mdldec_win32-amd64.exe` и `activities.txt`
- **Опционально:**
  - Inno Setup 6 (`ISCC.exe`) — для альтернативной сборки установщика по скрипту `packaging/installer.iss`.
  - Blender 4.x / 5.x — только для конвертации бинарных `.fbx` файлов.

---

## 2. Подготовка изолированного окружения

Из папки `SPARTA_3D_Model_Studio_PRO` выполните в PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Состав `requirements.txt`
- `PySide6>=6.8` (Qt 6 GUI + `QOpenGLWidget`)
- `PyOpenGL>=3.1.7` (аппаратный OpenGL 3.3 Core)
- `numpy>=2.0` (векторная математика, скиннинг, обработка изображений)
- `Pillow>=11.0` (BMP/PNG/TGA/JPEG/WebP, 8-bit палитры GoldSrc, шрифты)
- `fast-simplification>=0.1.7` (C++ движок Quadric Error Metrics)
- `trimesh>=4.5` (OBJ/GLTF/GLB/STL/PLY геометрия и UV)
- `pycollada>=0.8` (COLLADA `.dae` 1.4.1)
- `scipy>=1.14` (пространственный `cKDTree` для перепроекции UV/нормалей)
- `imageio>=2.35` (генерация 360° GIF)
- `psutil>=6.0` (мониторинг RAM в реальном времени)
- `pyinstaller>=6.10` (сборка Release x64 `.exe` и установщика)

---

## 3. Запуск из исходного кода

```powershell
.\.venv\Scripts\python.exe -m sparta_studio.main
```

Также можно передать путь к модели аргументом командной строки:
```powershell
.\.venv\Scripts\python.exe -m sparta_studio.main "C:\path\to\v_ak47.mdl"
```

---

## 4. Запуск полного комплекта QA-тестов и бенчмарков

```powershell
.\.venv\Scripts\python.exe tests\test_suite_full.py
```

Скрипт запускает 11 автоматических проверок (включая официальные модели Steam CS 1.6, fuzz-тест, 14 форматов, QEM Poly+LOD, слияние 10 скинов + AMXX, 111-анимационную `sas.mdl` с SkinFamilies, 3D-текст/покраску, смену рук, `v_/p_/w_`, `.s3dproj`, сканирование 243 моделей + пакет 110+25, OpenGL FPS + Render Studio) и сохраняет отчёт в `user_data/last_qa_report.json` и примеры в `release/samples/`.

---

## 5. Автоматическая сборка Release x64 (EXE + Portable + Setup)

Выполните:

```powershell
.\.venv\Scripts\python.exe packaging\build_release.py
```

Скрипт автоматически:
1. Генерирует многоразмерную иконку `packaging/sparta_studio.ico` (16–256 px).
2. Копирует `studiomdl.exe` и `mdldec_win32-amd64.exe` в буфер упаковки.
3. Собирает автономный Release x64 каталог `release/SPARTA_3D_Model_Studio_PRO_x64/SPARTA_3D_Model_Studio_PRO.exe` (без зависимости от Python/IDE) вместе с `bin/` и `docs/`.
4. Упаковывает портативную версию `release/SPARTA_3D_Model_Studio_PRO_v1.0.0_Portable_x64.zip` (с файлом `portable.flag`, переключающим настройки и кэш в локальную папку `user_data/`).
5. Генерирует сценарий Inno Setup `packaging/installer.iss` и собирает автономный Windows GUI-установщик `release/SPARTA_3D_Model_Studio_PRO_v1.0.0_Setup_x64.exe` (выбор пути установки, ярлыки в меню Пуск и на Рабочем столе, `Uninstall_SPARTA_Studio.bat`).
