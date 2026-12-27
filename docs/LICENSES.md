# Лицензии используемых библиотек и компонентов

**SPARTA 3D Model Studio PRO** использует следующие открытые библиотеки и инструменты:

| Компонент | Версия | Лицензия | Назначение в проекте |
|---|---|---|---|
| **Python** | 3.12+ | PSF License | Среда выполнения ядра |
| **PySide6 (Qt for Python / Qt 6)** | 6.12.0 | LGPLv3 / GPLv2 / Commercial | Нативный десктопный GUI, окна, доки, QOpenGLWidget |
| **PyOpenGL** | 3.1.10 | BSD-3-Clause | Прямой доступ к OpenGL 3.3 Core API |
| **NumPy** | 2.5.5 | BSD-3-Clause | Матричная математика, скиннинг костей, векторные фильтры |
| **Pillow (PIL Fork)** | 13.0.0 | MIT-CMU (HPND) | Работа с PNG/BMP/TGA/JPEG/WebP, 8-bit палитры, TTF-шрифты |
| **fast-simplification** | 0.2.0 | MIT License | C++ алгоритм упрощения геометрии Quadric Error Metrics (QEM) |
| **trimesh** | 5.2.2 | MIT License | Импорт/экспорт OBJ/GLB/GLTF/STL/PLY, операции с топологией |
| **pycollada** | 0.9.3 | BSD-3-Clause | Импорт и экспорт COLLADA 1.4.1 (`.dae`) |
| **SciPy** | 1.18.1 | BSD-3-Clause | Пространственный поиск `cKDTree` для перепроекции UV и нормалей |
| **NetworkX** | 3.7 | BSD-3-Clause | Граф связности геометрии (зависимость `trimesh`) |
| **lxml** | 6.2.0 | BSD-3-Clause | XML-парсинг для COLLADA (зависимость `pycollada`) |
| **imageio** | 2.38.2 | BSD-2-Clause | Экспорт 360° анимированных GIF в Render Studio |
| **psutil** | 7.2.2 | BSD-3-Clause | Отображение потребления RAM и мониторинг ресурсов |
| **Paramiko** | 3.5.1 | LGPL-2.1 | Отправка файлов на сервер по SFTP |
| **cryptography** | 42.0.8 | Apache-2.0 / BSD-3-Clause | Шифрование соединения (зависимость `paramiko`) |
| **bcrypt**, **PyNaCl** | 4.0.1, 1.5.0 | Apache-2.0 | Ключи SSH (зависимости `paramiko`) |
| **cffi** | 1.17.1 | MIT License | Связь с библиотеками на C (зависимость `cryptography`) |
| **PyInstaller** | 6.22.3 | GPLv2 with Bootloader Exception | Сборка автономного Release x64 `.exe` и установщика |

---

## Инструменты GoldSrc в комплекте (`bin/`)

1. **`mdldec_win32-amd64.exe` + `activities.txt`** — декомпилятор GoldSrc MDL v10 (открытый проект с поддержкой современных структур GoldSrc).
2. **`studiomdl.exe`** — компилятор моделей из состава **Valve Half-Life SDK** (поставляется в рамках Half-Life SDK для разработки модификаций Counter-Strike 1.6 / GoldSrc). При распространении публичной сборки за пределами локальной среды разработки убедитесь в соблюдении условий лицензии Half-Life SDK (либо укажите путь к локально установленному `studiomdl.exe` из Steam Half-Life SDK).

---

## Примечание по LGPLv3 (PySide6 / Qt 6)

PySide6 подключается динамически (в виде разделяемых библиотек `Qt6*.dll` в сборке `--onedir`), что соответствует требованиям динамической линковки LGPLv3 и позволяет пользователю при желании заменить Qt-библиотеки совместимой версией.
