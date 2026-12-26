# SPARTA 3D Model Studio PRO v3.6.0 — MCP-сервер для ИИ, Headless 3D-рендер, Lossless QEM и Half-Life 1 (`valve/`)

Крупное обновление **v3.6.0**, объединяющее запросы сообщества (MCP для ИИ-агентов и Half-Life 1) с полностью переписанным движком оптимизации полигонов без потерь качества!

---

## Что нового в v3.6.0

### 1. 🤖 Встроенный zero-dependency MCP-сервер (15 инструментов для ИИ-агентов)
- Запускается из готового EXE (`SPARTA_3D_Model_Studio_PRO.exe --mcp`) или из исходников (`python -m sparta_studio.mcp_server`) по протоколу **MCP JSON-RPC 2.0 over `stdio`** (`2025-03-26` / `2024-11-05`) — **0 внешних SDK, работает без GUI и без GPU на Windows 7–11 и Linux**.
- Реализованы **все 5 приоритетов сообщества**:
  1. **Анализ, валидация и сравнение `.mdl`:** `mdl_inspect`, `mdl_validate`, `mdl_compare`, `hl1_cs16_detect_profile`.
  2. **Headless 3D-рендер с FOV, ракурсом и кадром анимации:** `mdl_render`, `mdl_render_sheet` (возвращают PNG + base64 `image/png` прямо в контекст ИИ!).
  3. **Оптимизация полигонов без потерь:** `mdl_optimize_poly` (новый Attribute-Aware QEM + Direct Binary `.mdl`).
  4. **Текстуры, свечение и аксессуары:** `mdl_textures_export`, `mdl_texture_remaster_or_replace`, `mdl_overlay_glow_layer`, `mdl_attach_accessory`.
  5. **Аудит карт `.bsp`, FastDL и сервера:** `bsp_inspect_and_deps`, `bsp_edit_or_reskin`, `fastdl_audit_and_mirror`, `server_audit_cstrike`.
- В Студии добавлено окно **«🤖 MCP-сервер и Half-Life 1»** с автогенерацией JSON-конфига для Claude / Cursor / Windsurf / Codex / Antigravity, 1-клик копированием и **живым self-test `stdio`**.

### 2. 🖼 Чистый CPU/NumPy Headless 3D-рендерер (`v36_headless_render.py`)
- Z-буферный растеризатор треугольников на чистом NumPy + PIL без OpenGL и Qt (~80–150 мс на кадр):
  - Точный скининг костей для любого `sequence` и `frame`, любой `fov_deg` (`15°..130°`), пресеты камер (`iso / front / back / left / right / top / bottom / fpv` + `cl_righthand 1`), пресеты освещения (`studio / de_dust2 / de_inferno / dark_tunnel / nvg`).
  - Полная поддержка GoldSrc-флагов (`{masked}`, `Fullbright`, `Additive`, `Chrome`, `Flatshade`), скелета, хитбоксов и сетки wireframe.
  - Контакт-листы `2×2` (4 ракурса), ленты анимаций (`4 кадра`) и сравнительные рендеры **ДО vs ПОСЛЕ**.

### 3. 💎 Новый движок оптимизации полигонов без потерь качества (`qem_attribute_engine.py`)
- Полная замена старого `fast_simplification` на собственный **Attribute-Aware Garland-Heckbert QEM + Direct Binary `.mdl` + `GL_TRIANGLE_STRIP`**:
  - Точный объёмный оптимум `p* = -A⁻¹b`, топологический Link Condition (`0` дыр), защита от инверсии нормалей и UV-складок, защита лица и глаз (`5×`), рук `v_`, мелких деталей и стыков костей (`0` шипов в анимациях).
  - **Прямая бинарная запись `.mdl`** — в 10–25× быстрее, без `studiomdl.exe` и `mdldec`, с 100% сохранением текстур, палитр, всех 111 анимаций, хитбоксов и attachments!
  - Режим по умолчанию **`💎 Авто без потерь качества`** с оценкой **Quality Grade (`A+ / A`)** и кнопкой **«👁 Сравнить До / После в 3D»** (с синхронизацией позы и кадрирования обеих моделей).
  - Реальные замеры: 13k `sparta_daenerys_3.mdl` `13 097 → 10 115 (-22.8%)`, `Grade A (90.4%)`, размер `2549 → 2501 КБ`; 54k `cs-sparta_ct_1.mdl` `54 542 → 36 489 (-33.1%)`, `15 613 → 15 258 КБ (-355 КБ)` за `25.8 сек`.

### 4. ☢️ Полноценная поддержка Half-Life 1 (`valve/`)
- Новый профиль валидации **`Half-Life 1 (valve/ · GoldSrc)`** (`hl1_valve`) с корректным учётом нестандартных размеров текстур оригинальных моделей HL1 (`barney.mdl`, `agrunt.mdl`, `scientist.mdl` проходят валидацию с `0` ошибок и `0` ложных предупреждений!).
- Автоматическое обнаружение локальных каталогов Steam `valve/` и `cstrike/` (`models/`, `maps/`, `sprites/`, `.wad`) и автоматическое переключение профиля при открытии модели из `valve/`.

---

## Скачать v3.6.0
- **`SPARTA_3D_Model_Studio_PRO_v3.6.0_Setup_Win7-11_x64.exe`** — Установщик для Windows 7 SP1 / 8 / 10 / 11 x64
- **`SPARTA_3D_Model_Studio_PRO_v3.6.0_Win7-11.zip`** — 1 автономный `.exe` в ZIP (поддерживает и GUI, и `--mcp`!)
- **`SPARTA_3D_Model_Studio_PRO_v3.6.0_Portable_Win7-11_x64.zip`** — Портативная версия (мгновенный запуск, хранит настройки рядом)
- **`SPARTA_3D_Model_Studio_PRO_v3.6.0_Linux.tar.gz`** — Linux Edition (x86_64 / ARM64) с нативным `mdldec` и MCP-сервером
