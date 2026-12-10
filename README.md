<div align="center">

<img src="packaging/sparta_studio.png" alt="SPARTA 3D Model Studio PRO" width="108" />

# SPARTA 3D Model Studio PRO

**Единая современная 3D-студия для Counter-Strike 1.6 / GoldSrc — модели, слои свечения и грима, подгонка PNG, спрайты, 3D-карты `.bsp`, звуки WAV, паки скинов и плагины AMXX 1.10 в одной программе.**

[![Version](https://img.shields.io/badge/Версия-v3.3.0-E5AE3B?style=for-the-badge)](../../releases/latest)
[![Platform](https://img.shields.io/badge/Windows-7%20SP1%20%E2%80%93%2011%20x64-1F6FEB?style=for-the-badge&logo=windows)](../../releases/latest)
[![Linux](https://img.shields.io/badge/Linux-amd64%20%2F%20arm64-2EA043?style=for-the-badge&logo=linux)](../../releases/latest)
[![Engine](https://img.shields.io/badge/Engine-GoldSrc%20%2F%20CS%201.6-B52026?style=for-the-badge)](#возможности)
[![License](https://img.shields.io/badge/License-MIT-6E7681?style=for-the-badge)](LICENSE)

<h3>
  <a href="../../releases/latest">📥 Скачать готовую программу (.EXE / Linux)</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#галерея-интерфейса">🖼 Скриншоты</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#все-возможности">🚀 Возможности</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#запуск-из-исходного-кода">💻 Исходный код</a>
</h3>

<br />

<img src="docs/screenshots_v320/v32_02_simple_player.png" alt="SPARTA 3D Model Studio PRO — Главный экран" width="100%" />

</div>

---

## Зачем это нужно?

Обычно, чтобы сделать скин, светящуюся плазму на оружии, спрайт, спрей, баннер на карте или звук для сервера **CS 1.6**, приходилось держать **10 устаревших программ 2000-х годов** (Jed's HLMV, MilkShape 3D, Crowbar, Wally, SprView, Audacity, Hammer, Paint.NET, конвертеры палитр) и вручную править `.qc`.

**SPARTA 3D Model Studio PRO** объединяет всё это в одном современном, простом и быстром приложении:
- **Понятно новичку с первых секунд** — Простой режим, «Центр задач» с живым поиском по 17 инструментам, перетаскивание любых файлов (`.mdl`, `.spr`, `.bsp`, `.mp3`, `.wav`, `.wad`, `.glb`, `.obj`, `.fbx`) прямо в окно и подсказки на каждом шаге.
- **Мощно для профи и владельцев серверов** — Профи-режим с 12 инженерными вкладками, бинарная вшивка за `<0.3 сек` без `studiomdl.exe` (работает даже на 15+ МБ паках с 111 анимациями!), строгая совместимость с лимитами GoldSrc (`256` цветов, `2048` вершин, `0` утечек синей каймы `#0000FF`).
- **Работает везде** — универсальная сборка запускается на **Windows 7 SP1, 8, 8.1, 10, 11 x64** (с автоматическим fallback на Software OpenGL для старых видеокарт) и на **Linux**.

| Старый способ (5–10 программ) | SPARTA 3D Model Studio PRO |
|---|---|
| Декомпиляция → MilkShape/Blender → ручное правление `.qc` → ошибки `studiomdl.exe` | **1–2 клика без Blender и без `studiomdl.exe`** (прямая бинарная запись `.mdl`) |
| Перерисовывать всю текстуру целиком, ломая тени модели | **Многослойные меши поверх оригинала** (Fullbright-плазма, Additive-аура, грим — базовые текстуры не трогаются!) |
| Рисовать грим мышкой наугад | **Визуальная подгонка готовой PNG** прямо поверх текстуры + UV-сетки + авто-вырезка фона + живая синхронизация `Ctrl+S` из Photoshop |
| Отдельно искать конвертер WAV, SprView, Wally, Hammer для рекламы | **Встроенные студии:** Спрайты `.spr`, 3D-карты `.bsp`, Skybox 360°, Звуки WAV, Прицелы AWP, Спреи, Ревизор `cstrike/` и AMXX 1.10 |

---

## 📥 Скачать готовую программу (без установки Python)

Перейдите на страницу **[Releases (v3.3.0)](../../releases/latest)** и выберите удобный вариант:

| Файл | Для кого | Описание |
|---|---|---|
| **`SPARTA_3D_Model_Studio_PRO_v3.3.0_Setup_Win7-11_x64.exe`** | Windows 7 SP1 – 11 x64 | Классический установщик с ярлыком на рабочем столе и в меню «Пуск» |
| **`SPARTA_3D_Model_Studio_PRO_v3.3.0_Win7-11.zip`** | Windows 7 SP1 – 11 x64 | **1 автономный `.exe` файл** внутри ZIP — распаковал и сразу работаешь |
| **`SPARTA_3D_Model_Studio_PRO_v3.3.0_Portable_Win7-11_x64.zip`** | Windows 7 SP1 – 11 x64 | Портативная версия (мгновенный старт, хранит настройки рядом с собой) |
| **`SPARTA_3D_Model_Studio_PRO_v3.3.0_Linux.tar.gz`** | Linux (x86_64 / ARM64) | Linux Edition с установщиком `install_linux.sh` и нативным `mdldec` |

> **Быстрый старт за 30 секунд:** запустите программу → перетащите любой файл `.mdl / .spr / .bsp / .mp3 / .wav / .wad / .glb` в окно (или нажмите **«Пример: Игрок / Оружие»**) → выберите нужную задачу справа → сохраните через `Ctrl+S`.

---

## 🖼 Галерея интерфейса

<table>
  <tr>
    <td width="50%" align="center">
      <b>Стартовый экран (Drop-Zone и быстрые примеры)</b><br /><br />
      <img src="docs/screenshots_v320/v32_01_welcome_empty.png" alt="Стартовый экран" />
    </td>
    <td width="50%" align="center">
      <b>Визуальная подгонка PNG + UV-сетка + Симметрия X (v3.3.0)</b><br /><br />
      <img src="docs/screenshots_v330/v33_02_png_fitter_dialog.png" alt="Визуальная подгонка PNG" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Многослойная плазма Fullbright в «Тёмном тесте»</b><br /><br />
      <img src="docs/screenshots_v330/v33_03_ak47_fitted_plasma_dark.png" alt="Свечение плазмы в темноте" />
    </td>
    <td width="50%" align="center">
      <b>Центр задач с живым поиском по 17 студиям</b><br /><br />
      <img src="docs/screenshots_v320/v32_05_quickstart_wizard.png" alt="Центр задач" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Экспорт PNG в 1 клик и управление слоями</b><br /><br />
      <img src="docs/screenshots_v330/v33_01_layers_png_panel.png" alt="Экспорт PNG и слои" />
    </td>
    <td width="50%" align="center">
      <b>Профи-режим (все 12 инженерных вкладок)</b><br /><br />
      <img src="docs/screenshots_v320/v32_04_pro_mode.png" alt="Профи-режим" />
    </td>
  </tr>
</table>

<details>
  <summary><b>📸 Показать ещё скриншоты встроенных студий (3D-карты .bsp, Спрайты, Kitbash, Звуки, Skybox, Прицелы, Ревизор)</b></summary>
  <br />
  <table>
    <tr>
      <td width="50%" align="center">
        <b>3D-Студия карт .bsp (расстановка рекламы и замена баннеров)</b><br /><br />
        <img src="docs/screenshots_v300/tg_03_bsp_3d_map.png" alt="3D-карты .bsp" />
      </td>
      <td width="50%" align="center">
        <b>SPARTA Sprite Studio PRO (.spr, 360°, сетки, видео)</b><br /><br />
        <img src="docs/screenshots_v300/tg_02_sprite_studio.png" alt="Студия спрайтов" />
      </td>
    </tr>
    <tr>
      <td width="50%" align="center">
        <b>Конструктор скина (Skin Kitbash без Blender)</b><br /><br />
        <img src="docs/screenshots_v300/tg_07_kitbash_3d.png" alt="Skin Kitbash" />
      </td>
      <td width="50%" align="center">
        <b>Звуковая студия CS 1.6 (MP3/WAV → Mono 22kHz WAV)</b><br /><br />
        <img src="docs/screenshots_v300/tg_04_sound_studio.png" alt="Звуковая студия" />
      </td>
    </tr>
    <tr>
      <td width="50%" align="center">
        <b>Мастер прицелов и AWP-сеток на фоне de_dust2</b><br /><br />
        <img src="docs/screenshots_v300/tg_05_crosshair_studio.png" alt="Мастер прицелов" />
      </td>
      <td width="50%" align="center">
        <b>Skybox Studio 360° и Ревизор сборки cstrike/</b><br /><br />
        <img src="docs/screenshots_v300/tg_06_skybox_3d.png" alt="Skybox 360" />
      </td>
    </tr>
  </table>
</details>

---

## 🚀 Все возможности

### 🎭 1. Многослойные меши поверх моделей, Грим, Свечение и Подгонка PNG *(NEW v3.1 – v3.3)*
- **Новые меши поверх существующей модели без изменения базовых текстур:**
  - `🔥 Fullbright + {masked}` — светящаяся жидкость плазмы в обойме, глаза, руны и неон-грим ярко горят в темноте, пока сама модель честно реагирует на тени карты (`0` утечек синей каймы `#0000FF`).
  - `✨ Additive + Fullbright` — полупрозрачное свечение, энерго-аура и дымка (индекс `0 = RGB(0,0,0)` строго невидим в CS 1.6).
  - `🎭 Masked` и `🪩 Chrome + Masked` — боевой грим, шрамы, кровь, металлические вставки.
  - `📦 Внешний 3D-меш` — прикрепите любой `.mdl / .obj / .glb / .stl` со своей текстурой и флагами.
- **Визуальный редактор «Подогнать картинку PNG...»:** перетаскивайте готовый `PNG / JPG / WEBP` прямо поверх текстуры + UV-сетки, двигайте/масштабируйте/крутите мышью с **живым 3D-превью**, вырезайте чёрный/белый/угловой фон в 1 клик, включайте **Симметрию X** и подкрашивайте свечение.
- **Экспорт в PNG в 1 клик + Живая авто-синхронизация (`Ctrl+S`):** экспортируйте текстуру, текстуру с UV-сеткой, прозрачный слой или все текстуры модели в папку. При включённой `Авто-синхр.` любое нажатие `Ctrl+S` в Photoshop / Paint.NET / GIMP обновляет 3D-модель в SPARTA Studio за полсекунды!
- **Кнопка «Тёмный тест»** прямо над 3D-окном — мгновенно гасит освещение карты, чтобы проверить яркость свечения в тёмном тоннеле / ZM.

### 👤 2. Модели, Паки скинов, Конструктор без Blender и Оптимизация
- **Пак скинов (`+21-й скин` за 2 клика):** добавить, заменить, переименовать, удалить или извлечь любой скин из готового мульти-пака (`pev_body`) без `studiomdl.exe` с сохранением всех 111 анимаций и 21 хитбокса.
- **Конструктор скина (Skin Kitbash без Blender):** вшить шапку, шлем, крылья, рюкзак или щит прямо в `.mdl` игрока (`0` лишних `precache`, живая примерка на кости в 3D, 6 пресетов зон).
- **Командные скины T / CT / VIP / SPARTA:** 10 пресетов умной перекраски с сохранением теней, складок, кожи и металла — экспорт в 2 файла (`_t / _ct`) или 1 `.mdl` через `SkinFamilies`.
- **3D-текст, реклама и HD-стикеры:** 1 клик «Спина / Грудь / Оружие» — ровная 3D-проекция или прилегающая HD-наклейка (работает даже на зеркальных UV!).
- **Генератор CS:GO-скинов оружия + анимация осмотра (Inspect на `F`)** и **Мастер порта `GLB / FBX / OBJ / DAE / STL → CS 1.6 .mdl`** с запеканием PBR в 256 цветов.
- **QEM-оптимизатор полигонов (8 режимов + LOD1/2/3)** с защитой UV-швов, рук и суставов костей + **Доктор MDL** (ремонт `$bbox`, снятие anti-decompile ловушек, вшивка `*T.mdl`, авто-разбиение `>2048` вершин) + **Контроль честности хитбоксов CS 1.6**.

### 🎞 3. SPARTA Sprite Studio PRO, Прицелы AWP и Спреи
- **Редактор `.spr`:** фото карт в спрайт, нарезка **Sprite Sheet** (`4×4`, `5×5`, `8×2`...), **3D-модель → вращающийся 360° спрайт**, конвертация **Видео (`MP4/WMV/AVI/GIF`) → `.spr`**, пакетная перекраска, точка `Origin`, 3D-примерка над головой игрока и генератор паков **Званий / Killstreak**.
- **Мастер прицелов и снайперских сеток AWP** (`.spr` + `weapon_*.txt` с предпросмотром на `de_dust2`).
- **Конструктор спреев `tempdecal.wad`** — цветной прозрачный спрей строго в лимите `≤ 12288 px` (не слетает в лямбду!).

### 🗺 4. 3D-Карты `.bsp`, Небо 360° и Звуковая студия
- **3D-студия карт `.bsp`:** открывает реальную карту CS 1.6 с текстурами из `.wad`, полёт `WASD`, клик по стене → готовый `.ini` рекламы (`origin`, `angles`) + **прямая замена баннеров/щитов прямо внутри `.bsp`** без Hammer!
- **Skybox Studio:** 6 готовых бесшовных небес + нарезка 360°-панорамы в 6 `.tga` для `cstrike/gfx/env/` с 3D-просмотром.
- **Звуковая студия CS 1.6:** `MP3 / M4A / WAV / OGG / FLAC` → строгий GoldSrc **Mono 22050 / 11025 Hz WAV** с визуальной волной, обрезкой, fade-in/out, нормализацией и пакетной конвертацией папок.

### 🚀 5. Сервер `cstrike/` и Плагины AMXX 1.10 + ReAPI
- **Полный ревизор сборки `cstrike/` + 1-клик авто-починка:** находит битые WAV, потерянные `*T.mdl`, тяжёлые `.spr`, превышение лимита `512 precache`, проблемы FastDL — и чинит автоматически с бэкапом `.bak`.
- **Генератор плагинов AMXX 1.10 + ReAPI (`.sma` + компиляция через `amxxpc`):** готовый чистый Pawn-код под ваши паки скинов, VIP-иконки над головой, баннеры на стенах и эффекты убийств.

---

## 💻 Запуск из исходного кода

Поддерживаются **Python 3.10 – 3.12** (`PySide6` / Qt 6) и **Python 3.8** (`PySide2` / Qt 5.15 — для совместимости с Windows 7 SP1).

```bash
# 1. Клонировать репозиторий
git clone https://github.com/vipclient/SPARTA-3D-Model-Studio-PRO.git
cd SPARTA-3D-Model-Studio-PRO

# 2. Создать виртуальное окружение и установить зависимости
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt

# 3. Запустить студию
python -m sparta_studio.main
```

> **Примечание по компилятору моделей:** большинство функций (Слои/Грим/Плазма, Подгонка PNG, Пак скинов, Skin Kitbash, Командные скины, Спрайты, BSP-карты, Звуки, Ревизор) работают **напрямую на бинарном уровне без `studiomdl.exe`**. Для полной перекомпиляции `.qc` и декомпиляции студия автоматически подхватывает локальные `studiomdl.exe` (Half-Life SDK) и `mdldec` из папки `bin/` или Steam.

### Сборка собственного `.exe` и Linux-архива

```bash
python packaging/build_release.py
```

Скрипт автоматически соберёт `Release x64`, `Portable ZIP`, `Setup EXE`, `1-EXE ZIP`, проведёт PE-аудит совместимости с Windows 7 SP1 и упакует `Linux Edition (.tar.gz)`. Подробнее см. [docs/BUILD_GUIDE.md](docs/BUILD_GUIDE.md).

---

## 📂 Структура проекта

```text
SPARTA_3D_Model_Studio_PRO/
├── sparta_studio/
│   ├── main.py                  # Точка входа, авто-выбор Qt/OpenGL и crash-handler
│   ├── app_info.py              # Версия, пути, atomic I/O, поиск инструментов
│   ├── theme.py                 # Дизайн-система SPARTA Obsidian + Warm Gold (Dark & Light)
│   ├── qt_compat.py             # Единый слой совместимости PySide6 (Qt 6) и PySide2 (Qt 5)
│   ├── i18n.py                  # Локализация RU / EN
│   ├── core/                    # Движки ядра (без зависимости от GUI)
│   │   ├── mdl_v10.py           # Парсер/патчер GoldSrc StudioMDL v10 + RLE-анимации
│   │   ├── v31_overlay_mesh.py  # Многослойные меши (Fullbright/Additive/Masked) + подгонка/экспорт PNG
│   │   ├── v30_skin_kitbash.py  # Бинарная вшивка аксессуаров в .mdl игрока
│   │   ├── v30_bsp_studio.py    # Парсер GoldSrc BSP v30, 3D-расстановка и замена текстур
│   │   ├── v30_sound_studio.py  # Конвертер MP3/WAV → GoldSrc Mono 22kHz WAV
│   │   ├── v30_creative_tools.py# Прицелы/AWP, Skybox 360°, AMXX 1.10 + ReAPI для спрайтов
│   │   ├── v30_server_auditor.py# Ревизор cstrike/ и 1-клик авто-починка
│   │   ├── v19_sprite_studio.py # SPARTA Sprite Studio PRO (.spr, Sprite Sheet, 360°, видео)
│   │   ├── v17_pack_editor.py   # Менеджер паков скинов (+21-й скин без studiomdl)
│   │   ├── poly_optimizer.py    # QEM-оптимизатор полигонов и генератор LOD
│   │   ├── team_recolor.py      # Умная перекраска T / CT / VIP / SPARTA
│   │   ├── paint_decal.py       # 3D-кисть, 3D-текст и HD-стикеры
│   │   ├── texture_uv.py        # UV-сетка, дедупликация, ресайз с PSNR
│   │   └── ...                  # WAD3, валидатор, QC/SMD, хитбоксы, v_/p_/w_
│   └── ui/                      # Интерфейс и аппаратный 3D-рендер
│       ├── main_window.py       # Главное окно (Простой + Профи режимы, Live-Sync PNG)
│       ├── gl_viewport.py       # 3-уровневый OpenGL (GL 3.3 Core / GL 2.1 / Win7 GL 1.1)
│       ├── icons.py             # Движок HiDPI векторных иконок на чистом QPainter
│       ├── dialogs.py           # Студии спрайтов, паков, WAD3, палитр, UV, AMXX
│       └── v30_dialogs.py       # Подгонка PNG, Kitbash, 3D-BSP, Звуки, Skybox, Ревизор
├── tests/                       # Полные E2E-тесты и нагрузочный OpenGL QA
├── packaging/                   # Скрипт универсальной сборки Win 7–11 + Linux и Inno Setup
└── docs/                        # Руководство (RU), Changelog, скриншоты, лицензии
```

---

## 📖 Документация

- 📘 [Руководство пользователя (RU)](docs/USER_MANUAL_RU.md)
- 📋 [Полная история обновлений (CHANGELOG)](docs/CHANGELOG.md)
- 🔧 [Руководство по сборке](docs/BUILD_GUIDE.md)
- ⚖️ [Лицензии сторонних библиотек](docs/LICENSES.md)

---

## ⭐ Поддержите проект

Если **SPARTA 3D Model Studio PRO** сэкономила вам часы работы над сервером или скинами для CS 1.6:
- Поставьте **⭐ Star** этому репозиторию — это помогает другим игрокам и владельцам серверов найти инструмент!
- Нашли баг или есть идея новой функции? Создайте [Issue](../../issues/new/choose) — мы постоянно развиваем студию.

<div align="center">
  <sub>Сделано с любовью к Counter-Strike 1.6 · Автор: <b>SPARTA</b> · <a href="https://cs-sparta.com">CS-SPARTA.COM</a></sub>
</div>
