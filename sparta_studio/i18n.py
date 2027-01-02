"""Live Russian / English localization engine for SPARTA 3D Model Studio PRO.

Supports instantaneous 1-click RU <-> EN switching with zero restart:
  - Exact command catalogue translations (all 70+ tools, categories, descriptions)
  - Exact menu, toolbar, home screen, dock, nav rail, and dialog phrase translations
  - Lossless Qt widget tree translator (`apply_language_to_widget`) that remembers
    each widget's original Russian text in Qt property `_i18n_ru`, so RU -> EN -> RU
    always restores the exact original Russian copy.
"""

from __future__ import annotations

import re
from typing import Any

_CURRENT_LANG = "ru"

# ---------------------------------------------------------------------------
# Key-based UI strings
# ---------------------------------------------------------------------------

STRINGS: dict[str, dict[str, str]] = {
    "app_title": {
        "ru": "SPARTA 3D Model Studio PRO — CS 1.6 / GoldSrc (CS-SPARTA.COM)",
        "en": "SPARTA 3D Model Studio PRO — CS 1.6 / GoldSrc (CS-SPARTA.COM)",
    },
    # Menus
    "menu_file": {"ru": "Файл", "en": "File"},
    "menu_edit": {"ru": "Правка", "en": "Edit"},
    "menu_view": {"ru": "Вид", "en": "View"},
    "menu_tools": {"ru": "Инструменты CS 1.6", "en": "CS 1.6 Tools"},
    "menu_server": {"ru": "Сервер и AMXX", "en": "Server & AMXX"},
    "menu_settings": {"ru": "Настройки", "en": "Settings"},
    # Docks
    "dock_scene": {"ru": "Модель и текстуры", "en": "Model & Textures"},
    "dock_inspector": {"ru": "Инструменты", "en": "Tools"},
    "dock_timeline": {"ru": "Анимация", "en": "Animation"},
    # Inspector tabs
    "tab_optimize": {"ru": "Poly", "en": "Poly"},
    "tab_merge": {"ru": "Слияние", "en": "Merge"},
    "tab_team": {"ru": "T / CT", "en": "T / CT"},
    "tab_decal": {"ru": "Текст/Лого", "en": "Text/Logo"},
    "tab_paint": {"ru": "Кисть/UV", "en": "Paint/UV"},
    "tab_geom": {"ru": "Геометрия", "en": "Geometry"},
    "tab_rig": {"ru": "Кости/Хитб.", "en": "Rig/Hitbox"},
    "tab_cs16": {"ru": "CS 1.6", "en": "CS 1.6"},
    "tab_valid": {"ru": "Валидатор", "en": "Validator"},
    "tab_qc": {"ru": "QC / AMXX", "en": "QC / AMXX"},
    # Language toggle status
    "lang_switched": {
        "ru": "Язык интерфейса: Русский",
        "en": "Interface language: English",
    },
    "lang_tooltip": {
        "ru": "Сменить язык интерфейса: Русский / English (Ctrl+Shift+L)",
        "en": "Switch interface language: English / Русский (Ctrl+Shift+L)",
    },
}

# ---------------------------------------------------------------------------
# Categories & Command Catalogue Translations (RU -> EN)
# ---------------------------------------------------------------------------

CATEGORY_EN: dict[str, str] = {
    "model": "Model",
    "skin": "Skins & Textures",
    "sprite": "Sprites & HUD",
    "map": "Maps & Sound",
    "server": "Server",
}

COMMANDS_EN: dict[str, tuple[str, str, str]] = {
    # key: (en_title, en_desc, extra_en_keywords)
    # --- Model ---
    "optimize": ("Reduce Polygons", "Lossless mesh decimation protecting face, hands, and UV seams", "qem poly lod reduce decimate"),
    "merge_models": ("Merge Models", "Combine 10–20 skins into one .mdl via bodygroups or skin families", "merge pack bodygroup pev_body"),
    "skin_pack": ("Skin Pack Editor", "Add, replace, or remove a skin inside an existing pack", "submodel pack skin"),
    "skin_kitbash": ("Attach Accessory", "Bake hat, wings, or backpack directly into a player model without Blender", "kitbash hat wings backpack"),
    "geometry": ("Geometry Editor", "Move, rotate, scale, normals, and topology tools", "transform vertices normals"),
    "rig": ("Bones, Hitboxes & Attachments", "Precision editing of skeleton, hitboxes, and attachment points", "skeleton bone hitbox attach"),
    "bone_rig_paint": ("Bone Weight Brush", "Fix torn shoulders and elbows, verify live on animations", "rig weights t-pose a-pose"),
    "pose_check": ("Pose Tear Checker", "Find frames where shoulders, elbows, or cloaks tear across all animations", "pose animation stretch check"),
    "cloth_sway": ("Cloth & Hair Sway", "Add bones and sway motion for cloaks, hair, wings, and tails", "cloth jiggle physics cape hair"),
    "mdl_geom_doctor": ("Floor & Hitbox Doctor", "Lift sunk models to Z=-36.5 and fit fair hitboxes to the body", "floor ground z -36.5 hitbox"),
    "hitbox_fairplay": ("Hitbox Fair-Play", "Compare against CS 1.6 reference hitboxes and auto-align", "fairplay hitbox standard"),
    "anim_donor": ("Animation Donor", "Transfer draw, reload, and inspect sequences from another model", "sequences transfer pose"),
    "inspect_anim": ("Weapon Inspect Anim", "Add F-key inspect animation, transfer or rename sequences", "inspect sequence f-key"),
    "anim_editor": ("Animation Editor", "Rotate bones with mouse, keyframes, custom draw/reload/inspect", "keyframe sequence animation"),
    "seq_events": ("Animation Events & Sounds", "Edit 5004, 5001, and 5011 events and preview WAV sounds", "event 5004 sound"),
    "combat_sim": ("Combat Simulator", "First-person preview, firing recoil, and launch in CS 1.6", "fpv hud recoil test"),
    "doctor_fairplay": ("MDL Doctor & Repair", "Fix $bbox, embed *T.mdl textures, remove decompile locks", "repair broken 2048 bbox"),
    "validate": ("Validate for CS 1.6", "Check GoldSrc engine limits, textures, bones, and animations", "validator audit limits"),
    "mdl_diff": ("Compare Two .mdl Files", "Detailed diff between original and modified model", "diff compare"),
    "compare": ("3D Side-by-Side Compare", "Inspect two models next to each other: before and after", "split before after 3d"),
    "port_3d": ("Import from CS:GO / Sketchfab", "Convert GLB, FBX, and OBJ into .mdl with PBR baking", "import glb fbx obj pbr"),
    "cso_adapter": ("CSO / CS:CZ / Mixamo Adapter", "Retarget models onto the 55-bone CS 1.6 skeleton", "auto-rig cso mixamo"),
    "vpw_wizard": ("v_ / p_ / w_ Weapon Wizard", "Generate view, player, and world weapon models from one mesh", "wizard weapon set"),
    "qc_editor": ("Decompile & QC Editor", "Decompile model, edit QC script, and recompile with studiomdl", "decompile studiomdl smd qc"),
    # --- Skins & Textures ---
    "overlay_meshes": ("Overlay & Glow Layers", "Add makeup, plasma, or neon mesh over original without editing base textures", "fullbright additive masked neon aura"),
    "animated_glow": ("Animated Living Plasma", "4–16 frame animated glow skinfamilies + ready AMXX plugin", "rgb fire plasma animated"),
    "decal_logo": ("Text & Logo Decal", "Stamp clan text or emblem on back, chest, or weapon", "banner text logo stamp"),
    "decal_3d_proj": ("3D Image Projection", "Project a PNG cleanly across all UV seams on the 3D model", "project png decal uv"),
    "team_recolor": ("Recolor Team Skin", "T, CT, VIP, and SPARTA presets keeping shadows and skin tone", "recolor team color"),
    "paint_3d": ("3D Texture Paint", "Paint directly onto the 3D model with layers and clone patch", "brush paint texture"),
    "weapon_skins": ("CS:GO Weapon Finishes", "Fade, Doppler, Gold Arabesque, and custom weapon patterns", "fade doppler finish"),
    "skin_readability": ("Skin Readability Check", "Check visibility in dark tunnels and tune team contrast", "esl visibility contrast"),
    "texture_remaster": ("HD Texture Remaster", "Upscale up to 512 px and apply crisp surface materials", "upscale sharpen hd"),
    "material_master": ("GoldSrc Materials", "Configure {masked} transparency, Chrome, and Fullbright flags", "chrome masked fullbright"),
    "uv_editor": ("UV Layout & Photoshop", "Inspect UV unwrap and export PNG template for Photoshop", "uv unwrap template"),
    "palette": ("256-Color Palettes", "Convert 8-bit palettes and repair external *T.mdl textures", "8bit palette bmp"),
    "wad_manager": ("WAD3 Archives", "Browse, extract, build, and inspect GoldSrc .wad files", "wad3 textures archive"),
    # --- Sprites & HUD ---
    "sprite_studio": ("Sprite Studio (.spr)", "Convert images, videos, and 360° spins into GoldSrc .spr", "spr sheet animation"),
    "crosshair_studio": ("Crosshairs & AWP Scopes", "Design crosshairs and sniper reticles with live map preview", "crosshair scope awp"),
    "spray_creator": ("Spray Creator", "Build tempdecal.wad within the strict 12,288 px CS 1.6 limit", "spray tempdecal lambda"),
    "hud_icon_editor": ("HUD & Killfeed Icons", "Generate 640hud*.spr from image or straight from a 3D model", "hud killfeed weapon icon"),
    "weaponlist_editor": ("WeaponList Editor", "Drag sprite frames visually, generate weapon_*.txt and AMXX code", "msg_weaponlist sprite rect"),
    "hud_message_designer": ("HUD & DHUD Designer", "Place colored HUD/DHUD text on screen and export AMXX code", "set_hudmessage set_dhudmessage"),
    # --- Maps & Sound ---
    "bsp_studio": ("BSP Map Studio", "Banners, billboards, winter/night relight, and 32+ spawns", "bsp map banner night"),
    "bsp_ad_cleaner": ("Remove Map Ads", "Find third-party map banners and replace with your own brand", "bsp ad cleaner rebrand"),
    "bsp_batch_ads": ("Batch Map Rebrander", "Apply one brand across all maps/*.bsp and build FastDL .bz2", "batch maps rebrand"),
    "bsp_csg_studio": ("BSP Clipnodes, CSG & Merger", "Carve walkable passages, add clip barriers, rebuild .mdl hulls & merge models into worldspawn", "clipnode csg carve passage mdl hull merge worldspawn bsp"),
    "bsp_entities": ("BSP Entity Editor", "Edit doors, buyzones, and ambient sounds without Hammer", "ripent entities ambient"),
    "bsp_spawns_csdm": ("Spawns & CSDM Editor", "Verify every spawn hull clearance and import/export CSDM cfg", "spawns csdm deathmatch"),
    "bsp_overview": ("2D Map Radar Overview", "Generate overviews/<map>.bmp + .txt radar in 1 second", "overview radar bmp"),
    "bsp_embed_wads": ("Embed .wad into .bsp", "Pack external WAD textures inside .bsp to prevent client crashes", "nowadtextures embed wad"),
    "maps_preflight": ("Maps Folder Pre-Flight", "Detect crash causes, missing files, .res, and mapcycle.txt", "preflight audit maps"),
    "skybox_studio": ("Skybox Studio", "Build 6-face .tga skyboxes from panoramas or presets", "skybox env tga"),
    "sound_studio": ("Sound Studio", "Convert MP3/WAV to CS 1.6 PCM format and trim on waveform", "wav mp3 roundsound audio"),
    # --- Server ---
    "server_auditor": ("cstrike/ Server Auditor", "Detect bad WAVs, *T.mdl issues, and excess precache", "audit precache 512"),
    "precache_counter": ("Precache Counter", "See what uses the 512 precache slots per map and what to merge", "precache 512 limit host_error"),
    "build_diff": ("Compare Two Builds", "See what was added, changed, or removed between two folders", "diff compare update"),
    "fps_profiler": ("FPS & Traffic Profiler", "Top-20 heaviest models, maps, and sounds by FPS and download size", "fps profiler heavy"),
    "server_opt": ("Optimize models/ Folder", "Analyze and batch-optimize server player & weapon models", "server optimize models"),
    "batch": ("Batch Queue", "Run one operation across hundreds of models automatically", "batch queue bulk"),
    "fastdl_manager": ("FastDL Manager", "Build .bz2 mirror, check Linux case sensitivity, and probe URLs", "fastdl sv_downloadurl bz2"),
    "deploy": ("SFTP Server Upload", "Upload to game server & FastDL with backup, verification, and rollback", "ssh sftp deploy rollback"),
    "motd_builder": ("MOTD Builder", "Design HTML motd.txt with live preview and 1536-byte limit check", "motd html 1536"),
    "export_amxx": ("Export Server Package", "Ready FastDL folder tree + AMXX plugin in one click", "export amxx fastdl"),
    "weapon_pack": ("Turnkey Weapon Pack", "Models, sounds, HUD, AMXX plugin, and server archive in one bundle", "custom weapon vip pack"),
    "hats_pack": ("Hats Pack Builder", "Merge up to 40 accessories into one .mdl + /hats AMXX plugin", "hats wings masks precache"),
    "amxx_plugin": ("AMXX Plugin Generator", "Generate ready-to-compile .sma plugins for skins and sprites", "amxx reapi pawn"),
    "library": ("Model Library", "Search, tag, and deduplicate your local model collection", "library collection"),
    "render": ("Website Preview Render", "Render PNG, WebP, and 360° turntable GIF for GameCMS / store", "render preview gif"),
    "presets_updates": ("Presets & Updates", "Share .s3dpreset configs and check for studio updates", "presets updates gallery"),
    "mcp_server": ("MCP Server for AI Agents", "Connect studio tools to Claude Desktop, Cursor, and Codex", "mcp claude cursor codex ai"),
    "hl1_profile": ("Half-Life 1 Profile", "Work with valve/ assets and validate HL1 models", "hl1 valve half-life"),
}

# ---------------------------------------------------------------------------
# Exact Russian -> English UI Phrase Dictionary (Menus, Toolbar, Home, Docks, Dialogs)
# ---------------------------------------------------------------------------

PHRASES_RU_TO_EN: dict[str, str] = {
    # Categories
    "Модель": "Model",
    "Скины и текстуры": "Skins & Textures",
    "Спрайты и HUD": "Sprites & HUD",
    "Карты и звук": "Maps & Sound",
    "Сервер": "Server",
    "Все": "All",
    # Main Menus
    "Файл": "File",
    "Правка": "Edit",
    "Вид": "View",
    "Настройки": "Settings",
    "Основная панель": "Main Toolbar",
    # File / Edit / View / Settings Actions
    "Открыть": "Open",
    "Открыть...": "Open...",
    "Открыть файл": "Open File",
    "Открыть файл (Ctrl+O). Стрелка справа: недавние файлы": "Open file (Ctrl+O). Right arrow: recent files",
    "Недавние файлы": "Recent Files",
    "Создать 3D-примитив...": "Create 3D Primitive...",
    "Сохранить": "Save",
    "Сохранить модель...": "Save Model...",
    "Сохранить модель (Ctrl+S)": "Save Model (Ctrl+S)",
    "Экспорт в OBJ, GLB, FBX, STL, SMD...": "Export to OBJ, GLB, FBX, STL, SMD...",
    "Открыть проект...": "Open Project...",
    "Сохранить проект...": "Save Project...",
    "Выход": "Exit",
    "Отменить": "Undo",
    "Отменить (Ctrl+Z)": "Undo (Ctrl+Z)",
    "Повторить": "Redo",
    "Повторить (Ctrl+Y)": "Redo (Ctrl+Y)",
    "Панель модели": "Model Panel",
    "Панель инструментов": "Tools Panel",
    "Анимация": "Animation",
    "Модель и текстуры": "Model & Textures",
    "Инструменты": "Tools",
    "Вернуть панели на место": "Reset Panels Layout",
    "Начальный экран": "Home Screen",
    "Показать модель целиком": "Fit Model to View",
    "Только 3D-окно": "3D Viewport Only",
    "Найти инструмент": "Find Tool",
    "Найти инструмент...": "Find Tool...",
    "Найти инструмент    Ctrl+K": "Find Tool    Ctrl+K",
    "Поиск инструмента": "Find Tool",
    "Поиск по всем инструментам": "Search across all tools",
    "Все инструменты...": "All Tools...",
    "Простой режим": "Simple Mode",
    "Простой": "Simple",
    "Профи": "Pro",
    "Оставить только основные панели": "Show essential panels only",
    "Только основные панели": "Essential panels only",
    "Все панели и инженерные вкладки": "All panels and engineering tabs",
    "Сменить тему": "Switch Theme",
    "Светлая или тёмная тема": "Light or dark theme",
    "Язык меню: русский / English": "Interface Language: Русский / English",
    "Язык интерфейса: Русский / English": "Interface Language: Русский / English",
    "Совместимость 3D для старых видеокарт": "3D Compatibility Mode for Older GPUs",
    "Проверить обновления...": "Check for Updates...",
    "Скрыть панель": "Hide Panel",
    "Скрыть панель. Вернуть её можно в меню «Вид».": "Hide panel. Restore it anytime from the View menu.",
    # Toolbar short captions
    "Слои": "Layers",
    "Пак скинов": "Skin Pack",
    "Спрайты": "Sprites",
    "Карты": "Maps",
    "Звуки": "Sounds",
    "Ещё": "More",
    "Проверка, сравнение, UV, WAD и рендер": "Validate, Compare, UV, WAD, and Render",
    # Home Screen
    "Модели, текстуры, спрайты, карты и звуки для Counter-Strike 1.6": "Models, textures, sprites, maps, and sounds for Counter-Strike 1.6",
    "Перетащите файл в окно": "Drop a file into the window",
    "Модели .mdl, .glb, .fbx, .obj · спрайты .spr · карты .bsp · звуки .mp3, .wav · архивы .wad": "Models .mdl, .glb, .fbx, .obj · sprites .spr · maps .bsp · audio .mp3, .wav · archives .wad",
    "Пример: игрок": "Sample: Player",
    "Пример: оружие": "Sample: Weapon",
    "Открыть стандартную модель из установленной CS 1.6": "Open a standard model from installed CS 1.6",
    "Здесь появятся файлы, с которыми вы работали.": "Files you work with will appear here.",
    "Ничего не найдено": "Nothing found",
    "Ничего не найдено. Попробуйте другое слово: «свечение», «карта», «звук».": "Nothing found. Try another keyword: \"glow\", \"map\", \"sound\".",
    "Что нужно сделать? Например: свечение, радар, пак скинов": "What do you want to do? e.g. glow, radar, clipnodes, skin pack",
    "↑ ↓  выбрать      Enter  открыть      Esc  закрыть": "↑ ↓  select      Enter  open      Esc  close",
    "Пока пусто": "Empty so far",
    # Left Dock / Viewport / Inspector
    "Модель не открыта": "No model loaded",
    "Перетащите .mdl в окно": "Drop a .mdl file here",
    "Полигоны, всего": "Total Triangles",
    "Вершины": "Vertices",
    "Анимации": "Animations",
    "Размер": "File Size",
    "Сабмодели (Bodygroups)": "Submodels (Bodygroups)",
    "Скины и сабмодели": "Skins & Submodels",
    "Часть": "Bodypart",
    "Скин": "Submodel",
    "Цвет": "Skin",
    "Синхр. связанные части": "Sync linked bodyparts",
    "Общий GoldSrc Body Value (pev_body), как в Half-Life Asset Manager. Переключает все части модели синхронно.": "Global GoldSrc Body Value (pev_body), matching Half-Life Asset Manager. Switches all bodyparts synchronously.",
    "Автоматически переключать связанные части модели (например Trim0 / Trim1 / Trim2) вместе, как в HLAM.": "Automatically switch linked bodyparts (e.g. Trim0 / Trim1 / Trim2) together, matching HLAM.",
    "Скины (Skin Families)": "Skins (Skin Families)",
    "Текстуры": "Textures",
    "Скелет и кости": "Skeleton & Bones",
    "Слияние": "Merge",
    "Текст/Лого": "Text/Logo",
    "Кисть/UV": "Paint/UV",
    "Геометрия": "Geometry",
    "Кости/Хитб.": "Rig/Hitbox",
    "Валидатор": "Validator",
    "Сетка": "Wireframe",
    "Кости": "Bones",
    "Хитбоксы": "Hitboxes",
    "Оси": "Axes",
    "Пол": "Grid Floor",
    "Фон": "Background",
    "Камера": "Camera",
    "Сбросить вид": "Reset View",
    "Пауза": "Pause",
    "Играть": "Play",
    "Кадр": "Frame",
    "Скорость": "Speed",
    # Common Dialog Controls
    "Выбрать…": "Browse...",
    "Выбрать...": "Browse...",
    "Обзор…": "Browse...",
    "Обзор...": "Browse...",
    "Закрыть": "Close",
    "Отмена": "Cancel",
    "Применить": "Apply",
    "Сохранить как…": "Save As...",
    "Сохранить как...": "Save As...",
    "Сохранить .bsp": "Save .bsp",
    "Сохранить .mdl": "Save .mdl",
    "Обновить": "Refresh",
    "Проверить": "Check",
    "Запустить": "Run",
    "Выполнить": "Execute",
    "Сбросить": "Reset",
    "Удалить": "Delete",
    "Добавить": "Add",
    "Создать": "Create",
    "Экспорт": "Export",
    "Импорт": "Import",
    "Готово": "Done",
    "Ошибка": "Error",
    "Предупреждение": "Warning",
    "Информация": "Information",
    "Открыть папку": "Open Folder",
    "Копировать": "Copy",
    "Копировать код": "Copy Code",
    "Результат": "Result",
    "Параметры": "Parameters",
    "Предпросмотр": "Preview",
    "По умолчанию": "Default",
    "Создавать резервную копию (.bak)": "Create backup (.bak)",
    "Создать резервную копию (.bak)": "Create backup (.bak)",
    # BSP CSG & Clipnodes Studio Dialog (v3.9.0)
    "BSP Клипноды, CSG и Слияние моделей (GoldSrc BSP v30)": "BSP Clipnodes, CSG & Model Merger (GoldSrc BSP v30)",
    "Карта .bsp:": "Map .bsp:",
    "1. Редактор клипнод (Проходы / Барьеры)": "1. Clipnode Editor (Passages / Barriers)",
    "2. Ноды и клипноды для .mdl": "2. MDL -> BSP Nodes & Clipnodes",
    "3. Слияние BSP-моделей (*N → worldspawn)": "3. Merge BSP Models (*N -> worldspawn)",
    "Пробить проходимый проход (CSG Вычитание)": "Carve Walkable Passage (CSG Subtract)",
    "Добавить невидимый клип-барьер (CSG Объединение)": "Add Solid Clip Barrier (CSG Union)",
    "Пробить туннель от точки A до точки B": "Carve Walkable Tunnel A -> B",
    "Режим пробивки:": "Carve Mode:",
    "Проход для игрока (авто-снятие Minkowski-отступа)": "Player Tunnel (auto-clear Minkowski apron)",
    "Точные координаты центров (Raw Hull Space)": "Exact Hull Center Space (Raw)",
    "Ось прохода:": "Pass Axis:",
    "Авто (по тонкой стороне стены)": "Auto (thinnest wall axis)",
    "Также обновить Hull 0 (пули / лучи / гранаты)": "Also edit Hull 0 (bullets / tracelines / grenades)",
    "Срез Z (высота):": "Z Slice Height:",
    "Халл (Hull):": "Collision Hull:",
    "Hull 1 — Стоящий игрок (32×32×72)": "Hull 1 — Standing Player (32x32x72)",
    "Hull 3 — Сидящий игрок (32×32×36)": "Hull 3 — Crouching Player (32x32x36)",
    "Hull 2 — Крупный (64×64×64)": "Hull 2 — Large Hull (64x64x64)",
    "Hull 0 — Визуальные ноды / пули": "Hull 0 — Visual Nodes / Tracelines",
    "Проверить проходимость A → B (PM_RecursiveHullCheck)": "Test Walkability A -> B (PM_RecursiveHullCheck)",
    "Выполнить операцию и сохранить .bsp": "Execute & Save .bsp",
    "Файл .mdl:": "Model .mdl:",
    "Взять .mdl-энтити с карты:": "Pick .mdl Entity from Map:",
    "Разбиение геометрии:": "Hull Decomposition:",
    "Выпуклая оболочка (Convex Hull + Bevel-плоскости)": "Convex Hull (+ GoldSrc Bevel Planes)",
    "По частям / мешам (сохраняет проёмы и арки)": "Per Bodypart (preserves arches & concavities)",
    "Простой бокс (AABB — минимум клипнод)": "Simple Box (AABB — minimal clipnodes)",
    "Куда записать коллизию:": "Target Placement:",
    "Впечь прямо в worldspawn (*0) — 0 лишних entity": "Bake into worldspawn (*0) — zero extra entities",
    "Создать новую сабмодель *N + невидимый func_wall": "Create new *N submodel + invisible func_wall",
    "Пересобрать халлы существующей сабмодели *N": "Rebuild existing *N submodel hulls",
    "Построить ноды/клипноды из .mdl и сохранить .bsp": "Build MDL Nodes/Clipnodes & Save .bsp",
    "Пересобрать Hull 0–3 выбранной сабмодели *N по её граням": "Rebuild Hull 0–3 of Selected *N from Its Faces",
    "Источник слияния:": "Merge Source:",
    "Сабмодель внутри этой карты (*N)": "Submodel inside this map (*N)",
    "Модель из другого файла .bsp": "Model from another .bsp file",
    "Исходная модель:": "Source Model:",
    "Целевая модель:": "Target Model:",
    "worldspawn (*0) — впечь прямо в мир + пересчитать PVS": "worldspawn (*0) — bake into world + repack PVS",
    "Новая сабмодель (*N) + func_wall": "New submodel (*N) + func_wall",
    "Внешний файл .bsp:": "External .bsp File:",
    "Объединять клипноды коллизии (Hull 1/2/3)": "Merge collision clipnodes (Hull 1/2/3)",
    "Удалить старую entity слитой сабмодели": "Remove merged source entity",
    "Объединить модели и сохранить .bsp": "Merge Models & Save .bsp",
    "Проверить структуру и лимиты BSP": "Validate BSP Structure & Limits",
    "Подсказка: тяните мышью по 2D-срезу, чтобы выделить область прохода или клип-барьера.": "Tip: drag on the 2D slice to select a passage or clip-barrier box.",
}

# Also inject all catalogue Russian titles & descriptions into PHRASES_RU_TO_EN lazily
_CATALOG_INDEXED = False


def _ensure_catalog_phrases() -> None:
    global _CATALOG_INDEXED
    if _CATALOG_INDEXED:
        return
    _CATALOG_INDEXED = True
    try:
        from sparta_studio.ui.catalog import COMMANDS
        for cmd in COMMANDS:
            en = COMMANDS_EN.get(cmd.key)
            if en:
                PHRASES_RU_TO_EN.setdefault(cmd.title, en[0])
                PHRASES_RU_TO_EN.setdefault(cmd.desc, en[1])
                PHRASES_RU_TO_EN.setdefault(f"{cmd.title}. {cmd.desc}", f"{en[0]}. {en[1]}")
    except Exception:
        pass


# Word/phrase fallback pairs for untranslated dialog strings when switching to English
_FALLBACK_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bСинхр\.\s*\("), "Sync ("),
    (re.compile(r"\bШаг (\d+) из (\d+)\b"), r"Step \1 of \2"),
    (re.compile(r"\bна экране\b"), "on screen"),
    (re.compile(r"\bполиг\."), "tris"),
    (re.compile(r"\bМБ\b"), "MB"),
    (re.compile(r"\bКБ\b"), "KB"),
    (re.compile(r"\bБ\b"), "B"),
)


def set_language(lang: str) -> None:
    global _CURRENT_LANG
    _CURRENT_LANG = "en" if str(lang).lower().startswith("en") else "ru"


def get_language() -> str:
    return _CURRENT_LANG


def tr(key: str, default: str | None = None) -> str:
    entry = STRINGS.get(key)
    if entry:
        return entry.get(_CURRENT_LANG) or entry.get("ru") or key
    return default if default is not None else key


def tr_category(cid: str, ru_title: str) -> str:
    if _CURRENT_LANG == "en":
        return CATEGORY_EN.get(cid, ru_title)
    return ru_title


def tr_cmd(key: str, ru_title: str, ru_desc: str) -> tuple[str, str]:
    if _CURRENT_LANG == "en":
        en = COMMANDS_EN.get(key)
        if en:
            return en[0], en[1]
    return ru_title, ru_desc


def translate_text(text: str) -> str:
    """Translate a Russian UI string into the active language (exact match + light fallback)."""
    if not text or _CURRENT_LANG == "ru":
        return text
    _ensure_catalog_phrases()
    direct = PHRASES_RU_TO_EN.get(text)
    if direct is not None:
        return direct

    stripped = text.strip()
    if stripped in PHRASES_RU_TO_EN:
        return text.replace(stripped, PHRASES_RU_TO_EN[stripped], 1)

    # Try stripping trailing punctuation (:, ..., …)
    for suffix in ("...", "…", ":"):
        if stripped.endswith(suffix):
            base = stripped[:-len(suffix)].strip()
            if base in PHRASES_RU_TO_EN:
                return PHRASES_RU_TO_EN[base] + suffix

    # Line-by-line lookup for multi-line tooltips/labels
    if "\n" in text:
        lines = text.split("\n")
        translated = [translate_text(ln) for ln in lines]
        if translated != lines:
            return "\n".join(translated)

    out = text
    for pat, repl in _FALLBACK_PATTERNS:
        out = pat.sub(repl, out)
    return out


# ---------------------------------------------------------------------------
# Lossless Live Qt Widget Tree Translator
# ---------------------------------------------------------------------------

def _sync_prop_text(obj: Any, prop_key: str, getter, setter, escape_amp: bool = False) -> None:
    last_key = f"{prop_key}_last"
    orig = obj.property(prop_key)
    last_applied = obj.property(last_key)
    cur = getter()
    # If app dynamically updated text (e.g. opened a new model or updated metrics), refresh cached source!
    if orig is None or (last_applied is not None and cur != str(last_applied)):
        if cur:
            obj.setProperty(prop_key, cur)
            orig = cur
        else:
            obj.setProperty(prop_key, None)
            obj.setProperty(last_key, None)
            return
    orig_s = str(orig)
    target = orig_s if _CURRENT_LANG == "ru" else translate_text(orig_s)
    if escape_amp and _CURRENT_LANG == "en" and "&" in target and "&&" not in target:
        target = target.replace("&", "&&")
    obj.setProperty(last_key, target)
    if target != cur:
        setter(target)


def apply_language_to_widget(root: Any) -> None:
    """Apply the active RU/EN language live to an entire Qt widget/window/dialog tree."""
    from sparta_studio.qt_compat import QAction, QtWidgets

    if root is None:
        return

    # Root window title
    if isinstance(root, QtWidgets.QWidget) and root.isWindow():
        _sync_prop_text(root, "_i18n_ru_title", root.windowTitle, root.setWindowTitle)

    # Actions (menus, toolbars, shortcuts)
    for act in root.findChildren(QAction):
        if act.isSeparator():
            continue
        _sync_prop_text(act, "_i18n_ru_text", act.text, act.setText, escape_amp=True)
        _sync_prop_text(act, "_i18n_ru_tip", act.toolTip, act.setToolTip)
        _sync_prop_text(act, "_i18n_ru_status", act.statusTip, act.setStatusTip)

    # Menus (title bar labels)
    for menu in root.findChildren(QtWidgets.QMenu):
        _sync_prop_text(menu, "_i18n_ru_menu", menu.title, menu.setTitle, escape_amp=True)

    # Buttons (QPushButton, QToolButton, QCheckBox, QRadioButton)
    for btn in root.findChildren(QtWidgets.QAbstractButton):
        if not btn.property("_i18n_skip"):
            _sync_prop_text(btn, "_i18n_ru_text", btn.text, btn.setText, escape_amp=True)
        _sync_prop_text(btn, "_i18n_ru_tip", btn.toolTip, btn.setToolTip)

    # Labels
    for lbl in root.findChildren(QtWidgets.QLabel):
        if not lbl.property("_i18n_skip"):
            _sync_prop_text(lbl, "_i18n_ru_text", lbl.text, lbl.setText)
        _sync_prop_text(lbl, "_i18n_ru_tip", lbl.toolTip, lbl.setToolTip)

    # Group boxes
    for gb in root.findChildren(QtWidgets.QGroupBox):
        _sync_prop_text(gb, "_i18n_ru_title", gb.title, gb.setTitle)

    # Dock widgets
    for dock in root.findChildren(QtWidgets.QDockWidget):
        _sync_prop_text(dock, "_i18n_ru_title", dock.windowTitle, dock.setWindowTitle)

    # Line edits (placeholder + tooltip)
    for le in root.findChildren(QtWidgets.QLineEdit):
        _sync_prop_text(le, "_i18n_ru_ph", le.placeholderText, le.setPlaceholderText)
        _sync_prop_text(le, "_i18n_ru_tip", le.toolTip, le.setToolTip)

    # Tabs
    for tabs in root.findChildren(QtWidgets.QTabWidget):
        orig_tabs = tabs.property("_i18n_ru_tabs")
        if orig_tabs is None or len(orig_tabs) != tabs.count():
            orig_tabs = [tabs.tabText(i) for i in range(tabs.count())]
            tabs.setProperty("_i18n_ru_tabs", orig_tabs)
        for i, orig_t in enumerate(orig_tabs):
            if i < tabs.count():
                tgt = orig_t if _CURRENT_LANG == "ru" else translate_text(orig_t)
                if _CURRENT_LANG == "en" and "&" in tgt and "&&" not in tgt:
                    tgt = tgt.replace("&", "&&")
                if tabs.tabText(i) != tgt:
                    tabs.setTabText(i, tgt)

    # ComboBox items (non-editable dropdowns; refresh cache whenever app repopulated items dynamically)
    for cb in root.findChildren(QtWidgets.QComboBox):
        if cb.isEditable() or cb.property("_i18n_skip"):
            continue
        cur_items = [cb.itemText(i) for i in range(cb.count())]
        orig_items = cb.property("_i18n_ru_items")
        last_items = cb.property("_i18n_ru_items_last")
        if orig_items is None or len(orig_items) != len(cur_items) or (last_items is not None and list(last_items) != cur_items):
            orig_items = list(cur_items)
            cb.setProperty("_i18n_ru_items", orig_items)
        new_applied: list[str] = []
        for i, orig_it in enumerate(orig_items):
            tgt = orig_it if _CURRENT_LANG == "ru" else translate_text(orig_it)
            new_applied.append(tgt)
            if i < cb.count() and cb.itemText(i) != tgt:
                cb.setItemText(i, tgt)
        cb.setProperty("_i18n_ru_items_last", new_applied)

    # Table headers
    for tbl in root.findChildren(QtWidgets.QTableWidget):
        cols = tbl.columnCount()
        orig_hdr = tbl.property("_i18n_ru_headers")
        if orig_hdr is None or len(orig_hdr) != cols:
            orig_hdr = [
                (tbl.horizontalHeaderItem(c).text() if tbl.horizontalHeaderItem(c) else "")
                for c in range(cols)
            ]
            tbl.setProperty("_i18n_ru_headers", orig_hdr)
        for c, oh in enumerate(orig_hdr):
            it = tbl.horizontalHeaderItem(c)
            if it is not None and oh:
                tgt = oh if _CURRENT_LANG == "ru" else translate_text(oh)
                if it.text() != tgt:
                    it.setText(tgt)

    # Repaint custom painted ToolCard widgets (they read live tr_cmd in paintEvent!)
    for w in root.findChildren(QtWidgets.QWidget):
        if type(w).__name__ == "ToolCard":
            w.update()
