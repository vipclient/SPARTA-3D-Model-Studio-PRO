# 🤖 Встроенный MCP-сервер SPARTA 3D Model Studio PRO (v3.9.1 — 28 инструментов)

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

> В самой студии откройте **Сервер → MCP-сервер для ИИ**, чтобы скопировать готовый JSON с точным путём на вашем ПК и выполнить **живой тест `stdio`** одной кнопкой.

---

## Полный список 28 MCP-инструментов (все 5 приоритетов)

| # | Инструмент | Приоритет | Что делает |
|---|---|---|---|
| 1 | `mdl_inspect` | 1. Анализ `.mdl` | Полный разбор GoldSrc `.mdl` v10: полигоны, вершины по сабмоделям, кости, текстуры и флаги, анимации/events, хитбоксы, attachments, классификация CS 1.6 / Half-Life 1 + опциональный `MDL Doctor` |
| 2 | `mdl_validate` | 1. Анализ `.mdl` | Валидация по профилю (`auto`, `steam_cs16`, `hl1_valve`, `classic_goldsrc`, `extended_engine`), произвольный `reference_mdl_path` и динамическая проверка хитбоксов (`dynamic_hitboxes` / `compare_hitboxes_dynamic` по фазам `0.0..1.0` с Max/RMS по каждой хитгруппе) |
| 3 | `mdl_compare` | 1. Анализ `.mdl` | Глубокий Diff двух `.mdl` (оригинал vs модификация, `profile="auto"`): размер, полигоны, кости, SHA-256 текстур, анимации, хитбоксы и Markdown-отчёт |
| 4 | `hl1_cs16_detect_profile` | 1. Анализ `.mdl` | Автопоиск локальных каталогов Steam **Half-Life 1 (`valve/`)** и **CS 1.6 (`cstrike/`)**, подсчёт ассетов и классификация указанной `.mdl` (включая `valve/models/player/*`) |
| 5 | `mdl_render` | 2. Headless 3D-рендер | Чистый CPU/NumPy 3D-рендер `.mdl` в PNG **+ base64 `image/png` прямо в ответ ИИ**: `body_value` (`pev_body` как в HLAM), `body_selection` + `sync_linked_bodyparts`, `fov_deg` / `goldsrc_horizontal_fov` (`V_CalcRefdef` 4:3, `90 → 73.74°`), `camera_preset`, `yaw_deg/pitch_deg`, `sequence`/`frame`/`animation_phase`, `lighting_preset`, `fpv_mirror_x`, `wireframe`, `show_bones`, `show_hitboxes` |
| 6 | `mdl_render_sheet` | 2. Headless 3D-рендер | Контакт-лист `2×2` (`angles`), лента 4 кадров (`anim_strip`), **сетка всех вариантов `Body Value` (`body_variants`)** или сравнение **ДО vs ПОСЛЕ** (`compare` моделей или двух `body_value`) с синхронизацией фазы (`animation_phase`) и общей камерой (`shared_camera=true`) в едином PNG + base64 |
| 7 | `mdl_optimize_poly` | 3. Полигоны без потерь | Attribute-Aware Perceptually Lossless QEM + симметричный **Hausdorff Distance** (`hausdorff_max_units`/`rms`/`pct_diag`) + прямая бинарная запись `.mdl` (сохраняет UV, кости, все анимации, текстуры, хитбоксы; защита лица/глаз `5×` и рук `v_`, оценка `A+ / A`) |
| 8 | `mdl_textures_export` | 4. Текстуры / FX | Экспорт всех текстур `.mdl` в PNG + опциональные UV-развёртки |
| 9 | `mdl_texture_remaster_or_replace` | 4. Текстуры / FX | HD-ремастер текстур (`upscale_2x`/`sharpen`/`material_grain`), бинарная замена текстуры из PNG с GoldSrc 8-bit квантизацией и установка флагов `Fullbright / Additive / Chrome / Masked` |
| 10 | `mdl_overlay_glow_layer` | 4. Текстуры / FX | Анимированная «живая плазма» (`SkinFamilies`) или 3D-проекция PNG-декали/грима в отдельный светящийся оверлей-меш без изменения базовых текстур |
| 11 | `mdl_attach_accessory` | 4. Текстуры / FX | Бинарный Kitbash аксессуара `.mdl` (шапка/маска/крылья) на любую кость игрока (`Bip01 Head`, `Bip01 Spine2` и др.) как `$bodygroup` или `merge` |
| 12 | `bsp_inspect_and_deps` | 5. Карты / FastDL | Анализ `.bsp` v30 (спавны T/CT, skybox, embedded vs WAD текстуры, entities) и сканер всех зависимостей (`.wad/.mdl/.spr/.wav/sky`) с поиском пропавших файлов |
| 13 | `bsp_edit_or_reskin` | 5. Карты / FastDL | Расширение спавнов до 32–40, lightmap/ночь/погода/туман, сезонный рескин (Зима/Ночь/Киберпанк), замена баннера/текстуры и упаковка `.res` + ZIP |
| 14 | `fastdl_audit_and_mirror` | 5. Карты / FastDL | Аудит `cstrike/` и `valve/` на ошибки FastDL и Linux-регистра, сборка инкрементального `.bz2`-зеркала и живой HTTP-тест `sv_downloadurl` |
| 15 | `server_audit_cstrike` | 5. Карты / FastDL | Ревизор сборки `cstrike/` и `valve/` (битые WAV, `*T.mdl`, `.spr`, лимит `512 precache`) с опциональной авто-починкой |
| 16 | `bsp_clean_and_rebrand_ads` | 5. Карты / FastDL | Поиск, очистка и замена чужой рекламы на карте `.bsp` на свой бренд/нейтральный фон с авто-зеркалом щитов, чисткой `.txt` и копией `.res` |
| 17 | `bsp_batch_clean_ads` | 5. Карты / FastDL | Пакетное сканирование, очистка и ребрендинг всей папки `maps/*.bsp` + автоматическая сборка FastDL `.bz2` |
| 18 | `bsp_overview_radar` | 5. Карты / FastDL | Автогенерация 2D-радара (`overviews/<map>.bmp` 8-bit `#00FF00` + калибровка `.txt`) с возвратом PNG + base64 превью |
| 19 | `bsp_entities_and_spawns` | 5. Карты / FastDL | Структурированный разбор `LUMP_ENTITIES`, проверка коллизий всех спавнов T/CT (`32×32×72`) и экспорт CSDM `*.spawns.cfg` |
| 20 | `server_fps_profiler` | 5. Карты / FastDL | Профайлер «FPS и вес сборки» (ТОП-20 пожирателей FPS и трафика FastDL) + опциональная 1-клик авто-оптимизация QEM/WAV |
| 21 | `bsp_embed_wads` | 5. Карты / FastDL | Поиск и вшивание всех внешних `.wad` текстур внутрь `.bsp` (`-nowadtextures` без перекомпиляции — устраняет `Couldn't open *.wad`) |
| 22 | `maps_preflight_audit` | 5. Карты / FastDL | Pre-Flight аудит всех карт `maps/*.bsp` на краш-риски (`.wad`/модели/6 граней неба/Linux регистр/спавны) + генерация `.res` и `mapcycle.txt` |
| 23 | `mdl_geometry_hitbox_doctor` | 1. Анализ `.mdl` | Диагностика и бинарное лечение посадки на пол (`Z = -36.5 / 0.0`) и точная подгонка хитбоксов по реальным вершинам костей |
| 24 | `weaponlist_generate` | 5. Карты / FastDL / сервер | Файл `sprites/weapon_<имя>.txt` и код AMXX 1.10 с `MSG_WeaponList` для любого из 29 стандартных видов оружия CS 1.6 |
| 25 | `hud_message_generate` | 5. Карты / FastDL / сервер | Проверка координат и цвета HUD/DHUD относительно радара, чата, здоровья и прицела, лимита 128 байт DHUD, готовый код AMXX и строки `.cfg` |
| 26 | `bsp_clipnodes_edit` | 5. Карты / BSP CSG | Прямое редактирование клипнод `.bsp` v30 (Hull 1–3): пробитие проходов/коридоров `A → B` (`carve_passage` / `carve_walkable_corridor`) и установка невидимых клип-стен (`add_solid_clip`) с компактификацией BSP-деревьев |
| 27 | `bsp_mdl_collider_build` | 5. Карты / BSP CSG | Построение точных BSP Nodes и Clipnodes (Hull 0–3) по реальной геометрии `.mdl` (выпуклая оболочка, по бодипартам или AABB) — запекание в `worldspawn *0`, новая `func_wall` или пересборка сабмодели `*N` |
| 28 | `bsp_models_merge` | 5. Карты / BSP CSG | Склейка BSP-моделей (`*A + *B → *A`, `*N → worldspawn *0` или импорт модели из внешней `.bsp`) с переносом граней, `LUMP_MARKSURFACES`, перепаковкой PVS и CSG-объединением Hull 0–3 |

---

## Поддерживаемый транспорт и протокол

- **Протокол:** MCP `2025-03-26` и `2024-11-05` (JSON-RPC 2.0)
- **Фрейминг:** стандартный MCP newline-delimited JSON (`\n`) + автоматическая поддержка `Content-Length:` (LSP-фрейминг)
- **Чистота `stdout`:** любой служебный вывод перенаправляется в `stderr`; в `stdout` идут строго валидные JSON-RPC ответы
- **Системные требования:** Python `3.8+` (или готовый `.exe --mcp` на Windows 7 SP1–11), `0` внешних MCP-зависимостей, работает без дисплея и без GPU
