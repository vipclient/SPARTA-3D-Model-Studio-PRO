# 🤖 Встроенный MCP-сервер SPARTA 3D Model Studio PRO (v3.6.0)

**SPARTA 3D Model Studio PRO** содержит встроенный **zero-dependency MCP-сервер (Model Context Protocol, JSON-RPC 2.0 over `stdio`)**, позволяющий подключать Claude Desktop, Cursor, Windsurf, OpenAI Codex CLI, Antigravity и любые другие ИИ-агенты напрямую к движкам студии **без установки сторонних MCP SDK, без Qt-окна и без GPU/OpenGL**.

---

## Быстрое подключение (1 минута)

### Вариант A — через готовый Windows `.exe` (без Python)

```json
{
  "mcpServers": {
    "sparta-3d-studio": {
      "command": "C:\\Program Files\\SPARTA 3D Model Studio PRO\\SPARTA_3D_Model_Studio_PRO.exe",
      "args": ["--mcp"]
    }
  }
}
```

### Вариант B — из исходников Python (Windows / Linux)

```json
{
  "mcpServers": {
    "sparta-3d-studio": {
      "command": "python",
      "args": ["-m", "sparta_studio.mcp_server"],
      "cwd": "/path/to/SPARTA_3D_Model_Studio_PRO"
    }
  }
}
```

> В самой студии откройте **Сервер и AMXX → 🤖 MCP-сервер для ИИ-агентов**, чтобы скопировать готовый JSON с точным путём на вашем ПК и выполнить **живой тест `stdio`** одной кнопкой.

---

## Полный список 15 MCP-инструментов (все 5 приоритетов)

| # | Инструмент | Приоритет | Что делает |
|---|---|---|---|
| 1 | `mdl_inspect` | 1. Анализ `.mdl` | Полный разбор GoldSrc `.mdl` v10: полигоны, вершины по сабмоделям, кости, текстуры и флаги, анимации/events, хитбоксы, attachments, классификация CS 1.6 / Half-Life 1 + опциональный `MDL Doctor` |
| 2 | `mdl_validate` | 1. Анализ `.mdl` | Валидация по профилю (`auto`, `steam_cs16`, `hl1_valve`, `classic_goldsrc`, `extended_engine`) + опциональная проверка честности хитбоксов FairPlay |
| 3 | `mdl_compare` | 1. Анализ `.mdl` | Глубокий Diff двух `.mdl` (оригинал vs модификация): размер, полигоны, кости, SHA-256 текстур, анимации, хитбоксы и Markdown-отчёт |
| 4 | `hl1_cs16_detect_profile` | 1. Анализ `.mdl` | Автопоиск локальных каталогов Steam **Half-Life 1 (`valve/`)** и **CS 1.6 (`cstrike/`)**, подсчёт ассетов и классификация указанной `.mdl` |
| 5 | `mdl_render` | 2. Headless 3D-рендер | Чистый CPU/NumPy 3D-рендер `.mdl` в PNG **+ base64 `image/png` прямо в ответ ИИ**: любой `fov_deg`, `camera_preset` (`iso/front/back/left/right/top/bottom/fpv`), `yaw_deg/pitch_deg`, `sequence`/`frame`, `lighting_preset` (`studio/de_dust2/dark_tunnel/nvg`), `fpv_mirror_x`, `wireframe`, `show_bones`, `show_hitboxes` |
| 6 | `mdl_render_sheet` | 2. Headless 3D-рендер | Контакт-лист `2×2` с 4 ракурсов (`angles`), лента 4 кадров анимации (`anim_strip`) или сравнение **ДО vs ПОСЛЕ** (`compare`) в едином PNG + base64 |
| 7 | `mdl_optimize_poly` | 3. Полигоны без потерь | Attribute-Aware Perceptually Lossless QEM + прямая бинарная запись `.mdl` (сохраняет UV, кости, все анимации, текстуры, хитбоксы; защита лица/глаз `5×` и рук `v_`, оценка качества `A+ / A`) |
| 8 | `mdl_textures_export` | 4. Текстуры / FX | Экспорт всех текстур `.mdl` в PNG + опциональные UV-развёртки |
| 9 | `mdl_texture_remaster_or_replace` | 4. Текстуры / FX | HD-ремастер текстур (`upscale_2x`/`sharpen`/`material_grain`), бинарная замена текстуры из PNG с GoldSrc 8-bit квантизацией и установка флагов `Fullbright / Additive / Chrome / Masked` |
| 10 | `mdl_overlay_glow_layer` | 4. Текстуры / FX | Анимированная «живая плазма» (`SkinFamilies`) или 3D-проекция PNG-декали/грима в отдельный светящийся оверлей-меш без изменения базовых текстур |
| 11 | `mdl_attach_accessory` | 4. Текстуры / FX | Бинарный Kitbash аксессуара `.mdl` (шапка/маска/крылья) на любую кость игрока (`Bip01 Head`, `Bip01 Spine2` и др.) как `$bodygroup` или `merge` |
| 12 | `bsp_inspect_and_deps` | 5. Карты / FastDL | Анализ `.bsp` v30 (спавны T/CT, skybox, embedded vs WAD текстуры, entities) и сканер всех зависимостей (`.wad/.mdl/.spr/.wav/sky`) с поиском пропавших файлов |
| 13 | `bsp_edit_or_reskin` | 5. Карты / FastDL | Расширение спавнов до 32–40, lightmap/ночь/погода/туман, сезонный рескин (Зима/Ночь/Киберпанк), замена баннера/текстуры и упаковка `.res` + ZIP |
| 14 | `fastdl_audit_and_mirror` | 5. Карты / FastDL | Аудит `cstrike/` и `valve/` на ошибки FastDL и Linux-регистра, сборка инкрементального `.bz2`-зеркала и живой HTTP-тест `sv_downloadurl` |
| 15 | `server_audit_cstrike` | 5. Карты / FastDL | Ревизор сборки `cstrike/` и `valve/` (битые WAV, `*T.mdl`, `.spr`, лимит `512 precache`) с опциональной авто-починкой |

---

## Поддерживаемый транспорт и протокол

- **Протокол:** MCP `2025-03-26` и `2024-11-05` (JSON-RPC 2.0)
- **Фрейминг:** стандартный MCP newline-delimited JSON (`\n`) + автоматическая поддержка `Content-Length:` (LSP-фрейминг)
- **Чистота `stdout`:** любой служебный вывод перенаправляется в `stderr`; в `stdout` идут строго валидные JSON-RPC ответы
- **Системные требования:** Python `3.8+` (или готовый `.exe --mcp` на Windows 7 SP1–11), `0` внешних MCP-зависимостей, работает без дисплея и без GPU
