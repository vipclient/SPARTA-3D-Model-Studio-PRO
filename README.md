<div align="center">

<img src="packaging/sparta_studio.png" alt="SPARTA 3D Model Studio PRO" width="108" />

# SPARTA 3D Model Studio PRO

**Единая современная 3D-студия для Counter-Strike 1.6 и Half-Life 1 (GoldSrc) — модели, Lossless QEM, слои свечения и грима, MCP-сервер для ИИ-агентов, спрайты, 3D-карты `.bsp`, FastDL, звуки WAV, паки скинов и плагины AMXX 1.10 в одной программе.**

[![Version](https://img.shields.io/badge/Версия-v3.9.1-E5AE3B?style=for-the-badge)](../../releases/latest)
[![Platform](https://img.shields.io/badge/Windows-7%20SP1%20%E2%80%93%2011%20x64-1F6FEB?style=for-the-badge&logo=windows)](../../releases/latest)
[![Linux](https://img.shields.io/badge/Linux-x86__64%20%7C%20arm64%20untested-2EA043?style=for-the-badge&logo=linux)](../../releases/latest)
[![Engine](https://img.shields.io/badge/Engine-GoldSrc%20%2F%20CS%201.6%20%2F%20HL1-B52026?style=for-the-badge)](#-полный-список-всех-возможностей-программы)
[![MCP](https://img.shields.io/badge/MCP%20Server-28%20Tools%20stdio-00B8D9?style=for-the-badge)](docs/MCP_SERVER_RU.md)
[![License](https://img.shields.io/badge/License-MIT-6E7681?style=for-the-badge)](LICENSE)

<h3>
  <a href="../../releases/latest">📥 Скачать готовую программу (.EXE / Linux)</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="docs/USER_MANUAL_RU.md">📘 Подробный гайд</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#-встроенный-mcp-сервер-для-ии-агентов-28-инструментов-в-v390">🤖 MCP для ИИ</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#-галерея-интерфейса">🖼 Скриншоты</a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#-полный-список-всех-возможностей-программы">🚀 Возможности</a>
</h3>

<br />

<img src="docs/screenshots_v371/02_workspace_simple.png" alt="SPARTA 3D Model Studio PRO — Главный экран" width="100%" />

</div>

---

## Зачем это нужно?

Обычно, чтобы сделать скин, светящуюся плазму на оружии, спрайт, спрей, баннер на карте или звук для сервера **CS 1.6**, приходилось держать **10 устаревших программ 2000-х годов** (Jed's HLMV, MilkShape 3D, Crowbar, Wally, SprView, Audacity, Hammer, Paint.NET, конвертеры палитр) и вручную править `.qc`.

**SPARTA 3D Model Studio PRO** объединяет всё это в одном современном, простом и быстром приложении:
- **Понятно новичку с первых секунд** — начальный экран со всеми инструментами, поиск `Ctrl+K`, Простой режим, перетаскивание любых файлов (`.mdl`, `.spr`, `.bsp`, `.mp3`, `.wav`, `.wad`, `.glb`, `.obj`, `.fbx`) прямо в окно и подсказки на каждом шаге.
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

Перейдите на страницу **[Releases (v3.9.1)](../../releases/latest)** и выберите удобный вариант:

| Файл | Для кого | Описание |
|---|---|---|
| **`SPARTA_3D_Model_Studio_PRO_v3.9.1_Setup_Win7-11_x64.exe`** | Windows 7 SP1 – 11 x64 | Классический установщик с ярлыком на рабочем столе и в меню «Пуск» |
| **`SPARTA_3D_Model_Studio_PRO_v3.9.1_Win7-11.zip`** | Windows 7 SP1 – 11 x64 | **1 автономный `.exe` файл** внутри ZIP (поддерживает и GUI, и `--mcp`!) |
| **`SPARTA_3D_Model_Studio_PRO_v3.9.1_Portable_Win7-11_x64.zip`** | Windows 7 SP1 – 11 x64 | Портативная версия (мгновенный старт, хранит настройки рядом с собой) |
| **`SPARTA_3D_Model_Studio_PRO_v3.9.1_Linux.tar.gz`** | Linux (`x86_64`; `arm64` — не тестировалось на железе) | Linux Edition (исходники + `.venv_linux`, `install_linux.sh`, `--onedir` сборка и нативный `mdldec`) |

> **Быстрый старт за 30 секунд:** запустите программу → перетащите любой файл `.mdl / .spr / .bsp / .mp3 / .wav / .wad / .glb` (из **CS 1.6 `cstrike/`** или **Half-Life 1 `valve/`**) в окно → выберите нужную задачу справа → сохраните через `Ctrl+S`.
>
> **Не знаете, с чего начать?** Таблица «задача — куда нажать»: [как пользоваться](docs/USER_MANUAL_RU.md#что-нужно-сделать--куда-нажать).

---

## 🤖 Встроенный MCP-сервер для ИИ-агентов *(28 инструментов в v3.9.0)*

Подключите **SPARTA 3D Model Studio PRO** к **Claude Desktop, Cursor, Windsurf, Codex CLI или Antigravity** — **28 инструментов** по протоколу **MCP JSON-RPC 2.0 (`stdio`)** без внешних SDK, без GUI и без GPU!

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

- **Анализ, лечение и валидация `.mdl`:** `mdl_inspect`, `mdl_validate` (`steam_cs16` / `hl1_valve`), `mdl_compare`, `mdl_geometry_hitbox_doctor` *(пол Z=-36.5 + честные хитбоксы)*, `hl1_cs16_detect_profile`.
- **Headless CPU 3D-рендер для ИИ:** `mdl_render` и `mdl_render_sheet` (точный FOV, FPV, любой кадр анимации, кости/хитбоксы, 2×2 ракурсы и сравнение ДО vs ПОСЛЕ — возвращает PNG + base64 прямо агенту!).
- **Оптимизация полигонов без потерь:** `mdl_optimize_poly` (новый Attribute-Aware QEM + Direct Binary `.mdl`).
- **Текстуры, свечение и аксессуары:** `mdl_textures_export`, `mdl_texture_remaster_or_replace`, `mdl_overlay_glow_layer`, `mdl_attach_accessory`.
- **Карты `.bsp`, CSG-клипноды/коллизии/склейка, реклама, WAD, 2D-радар, спавны, FastDL и сервер:** `bsp_inspect_and_deps`, `bsp_edit_or_reskin`, `bsp_clipnodes_edit`, `bsp_mdl_collider_build`, `bsp_models_merge`, `bsp_clean_and_rebrand_ads`, `bsp_batch_clean_ads`, `bsp_overview_radar`, `bsp_entities_and_spawns`, `bsp_embed_wads`, `maps_preflight_audit`, `server_fps_profiler`, `fastdl_audit_and_mirror`, `server_audit_cstrike`.
- **HUD и оружие для плагинов AMXX:** `weaponlist_generate`, `hud_message_generate`.

👉 Подробная документация и запуск из Python (`python -m sparta_studio.mcp_server`): **[docs/MCP_SERVER_RU.md](docs/MCP_SERVER_RU.md)**

---

## 🖼 Галерея интерфейса

<table>
  <tr>
    <td width="50%" align="center">
      <b>🧱 BSP CSG Студия: клипноды, коллизии .mdl и склейка моделей *N (NEW v3.9.0)</b><br /><br />
      <img src="docs/screenshots_v390/01_bsp_csg_studio.png" alt="BSP CSG Студия — клипноды, коллизии MDL и склейка BSP" />
    </td>
    <td width="50%" align="center">
      <b>🌐 Живое переключение интерфейса RU | EN без перезапуска (NEW v3.9.0)</b><br /><br />
      <img src="docs/screenshots_v390/02_english_ui.png" alt="Живое переключение интерфейса RU | EN" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🧹 1-клик очистка чужой рекламы с .bsp и вставка своего бренда + Авто-зеркало (v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v371/08_map_ads.png" alt="Очистка рекламы и ребрендинг карты BSP" />
    </td>
    <td width="50%" align="center">
      <b>📦 Пакетная очистка всей папки карт maps/*.bsp + FastDL .bz2 (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_01_batch_map_ads.png" alt="Пакетная очистка карт maps/" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🗺️ Автогенератор 2D-радара overviews/&lt;map&gt;.bmp + .txt за 1 сек (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_03_bsp_2d_radar.png" alt="Автогенератор 2D-радара карты" />
    </td>
    <td width="50%" align="center">
      <b>🔬 Визуальный редактор Entities .bsp («Рентген карты» без Hammer/ripent) (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_02_bsp_entity_xray.png" alt="Редактор Entities карты BSP" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🎯 Редактор спавнов с проверкой коллизий (32×32×72) и CSDM (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_04_spawns_csdm.png" alt="Редактор спавнов и CSDM" />
    </td>
    <td width="50%" align="center">
      <b>📦 Вшивание внешних .wad внутрь .bsp (Анти-краш Couldn't open *.wad) (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_09_wad_embed_bsp.png" alt="Вшивание внешних WAD в BSP" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>✅ Pre-Flight аудит всех карт maps/*.bsp + .res и mapcycle.txt (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_10_preflight_maps.png" alt="Pre-Flight аудит карт сервера" />
    </td>
    <td width="50%" align="center">
      <b>📊 Профайлер «FPS и вес сборки» (ТОП-20 + 1-клик оптимизация QEM/WAV) (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_05_fps_profiler.png" alt="Профайлер FPS и веса сборки" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>👕 Мастер читаемости скинов команд (Тест в тёмном тоннеле До → После) (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_06_skin_readability.png" alt="Мастер читаемости скинов команд" />
    </td>
    <td width="50%" align="center">
      <b>🩺 Доктор посадки на пол (Z=-36.5) и честных хитбоксов .mdl (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_11_mdl_geometry_doctor.png" alt="Доктор посадки на пол и хитбоксов MDL" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🔫 Редактор HUD-иконок 640hud*.spr + Силуэт прямо из 3D .mdl (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_07_hud_icon_editor.png" alt="Редактор HUD-иконок и Killfeed" />
    </td>
    <td width="50%" align="center">
      <b>📄 Конструктор motd.txt с эмулятором CS 1.6 и контролем 1536 байт (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_08_motd_builder.png" alt="Конструктор motd.txt CS 1.6" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🌌 Skybox Studio 360° + 1-клик установка на .bsp + .res + FastDL .bz2 (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_13_skybox_apply_bsp.png" alt="Skybox Studio установка на BSP" />
    </td>
    <td width="50%" align="center">
      <b>🛡 Конструктор бренд-спреев tempdecal.wad + Read-Only + Steam (NEW v3.7.0)</b><br /><br />
      <img src="docs/screenshots_v370/v37_12_brand_spray_ro.png" alt="Бренд-спреи tempdecal.wad Read-Only" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🤖 Встроенный MCP-сервер (28 инструментов + живой stdio тест) (v3.6–v3.9)</b><br /><br />
      <img src="docs/screenshots_v360/v36_01_mcp_server_dialog.png" alt="Встроенный MCP-сервер SPARTA Studio" />
    </td>
    <td width="50%" align="center">
      <b>🖼 Headless CPU 3D-рендер для ИИ (HL1 Barney, CS 1.6 FPV, Hitboxes, Lossless QEM) (v3.6.0)</b><br /><br />
      <img src="docs/screenshots_v360/v36_02_headless_render_showcase.png" alt="Headless 3D-рендер для ИИ-агентов" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>💎 Новый Attribute-Aware Lossless QEM + 3D-сравнение До / После (NEW v3.6.0)</b><br /><br />
      <img src="docs/screenshots_v360/v36_03_poly_lossless_qem.png" alt="Оптимизация полигонов без потерь качества" />
    </td>
    <td width="50%" align="center">
      <b>☢️ Поддержка Half-Life 1 (valve/) и CS 1.6 (cstrike/) — профили и автопоиск (NEW v3.6.0)</b><br /><br />
      <img src="docs/screenshots_v360/v36_04_hl1_valve_profile.png" alt="Поддержка Half-Life 1 valve и CS 1.6" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🦴 3D-Кисть привязки костей + Живой тест позы (v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_01_bone_rig_paint.png" alt="3D-Кисть привязки костей" />
    </td>
    <td width="50%" align="center">
      <b>🔫 Симулятор боя CS 1.6 (1-е лицо HUD + Песочница CS 1.6) (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_04_combat_simulator.png" alt="Симулятор боя 1-го лица CS 1.6" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>✨ HD-Ремастер старых текстур До / После + 6 фактур (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_06_texture_remaster.png" alt="HD-Ремастер текстур CS 1.6" />
    </td>
    <td width="50%" align="center">
      <b>❄️ Сезонный рескин карт .bsp и .wad (Зима / Ночь / Хэллоуин) (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_02_bsp_seasonal_reskin.png" alt="Сезонный рескин BSP и WAD" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🎩 Конструктор пака шапок / крыльев (1 Precache + ReAPI /hats) (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_05_hats_pack_builder.png" alt="Конструктор пака шапок" />
    </td>
    <td width="50%" align="center">
      <b>🌐 Менеджер FastDL (.bz2 зеркало + Linux-аудит + URL-тест) (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_03_fastdl_manager.png" alt="Менеджер FastDL" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🎬 Донор анимаций (v_A → v_B) и Твикер поз (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_07_anim_donor_tweaker.png" alt="Донор анимаций и твикер поз" />
    </td>
    <td width="50%" align="center">
      <b>✨ Пресеты сообщества (.s3dpreset) и Обновления GitHub (NEW v3.5.0)</b><br /><br />
      <img src="docs/screenshots_v350/v35_08_presets_and_updates.png" alt="Галерея пресетов и обновления" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🎯 3D-Проекция PNG прямо по 3D-модели (v3.4.0)</b><br /><br />
      <img src="docs/screenshots_v340/v34_01_decal_3d_projector.png" alt="3D-Проекция PNG" />
    </td>
    <td width="50%" align="center">
      <b>🌊 Живая плазма и Анимированное свечение (v3.4.0)</b><br /><br />
      <img src="docs/screenshots_v340/v34_02_animated_living_plasma.png" alt="Живая плазма" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🌙 BSP-редактор: Спавны 32–40, Ночь/Зима Lightmap и Погода (NEW v3.4.0)</b><br /><br />
      <img src="docs/screenshots_v340/v34_03_bsp_spawns_night_weather.png" alt="BSP Спавны 32+ и Ночь Lightmap" />
    </td>
    <td width="50%" align="center">
      <b>🔫 Конструктор кастомного оружия «под ключ» (NEW v3.4.0)</b><br /><br />
      <img src="docs/screenshots_v340/v34_05_weapon_pack_builder.png" alt="Конструктор оружия под ключ" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>🧬 Адаптер CSO / CS:CZ / CS:GO / Mixamo → CS 1.6 (NEW v3.4.0)</b><br /><br />
      <img src="docs/screenshots_v340/v34_06_cso_cs16_adapter.png" alt="Адаптер CSO и Mixamo" />
    </td>
    <td width="50%" align="center">
      <b>📦 Сканер зависимостей .bsp → .res + FastDL ZIP (NEW v3.4.0)</b><br /><br />
      <img src="docs/screenshots_v340/v34_04_bsp_res_fastdl_zip.png" alt="Сканер зависимостей BSP .res и FastDL ZIP" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Редактор анимаций по кадрам (v3.8.0)</b><br /><br />
      <img src="docs/screenshots_v380/01_anim_editor.png" alt="Редактор анимаций по кадрам" />
    </td>
    <td width="50%" align="center">
      <b>Проверка модели на всех анимациях (v3.8.0)</b><br /><br />
      <img src="docs/screenshots_v380/02_pose_check.png" alt="Проверка модели на всех анимациях" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Движение плаща, волос и крыльев (v3.8.0)</b><br /><br />
      <img src="docs/screenshots_v380/03_cloth_sway.png" alt="Движение плаща, волос и крыльев" />
    </td>
    <td width="50%" align="center">
      <b>Счётчик precache по картам (v3.8.0)</b><br /><br />
      <img src="docs/screenshots_v380/04_precache.png" alt="Счётчик precache по картам" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Начальный экран: файлы, примеры и все инструменты (v3.7.1)</b><br /><br />
      <img src="docs/screenshots_v371/01_start.png" alt="Стартовый экран" />
    </td>
    <td width="50%" align="center">
      <b>Поиск инструмента по Ctrl+K (v3.7.1)</b><br /><br />
      <img src="docs/screenshots_v371/06_search.png" alt="Поиск инструмента" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Светлая тема (v3.7.1)</b><br /><br />
      <img src="docs/screenshots_v371/04_light_theme.png" alt="Светлая тема" />
    </td>
    <td width="50%" align="center">
      <b>Редактор WeaponList (v3.7.1)</b><br /><br />
      <img src="docs/screenshots_v370/v37_14_weaponlist_editor.png" alt="Редактор WeaponList" />
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <b>Слои и свечение</b><br /><br />
      <img src="docs/screenshots_v371/05_layers.png" alt="Слои и свечение" />
    </td>
    <td width="50%" align="center">
      <b>Режим «Профи»</b><br /><br />
      <img src="docs/screenshots_v371/03_workspace_pro.png" alt="Профи-режим" />
    </td>
  </tr>
</table>

<details>
  <summary><b>📸 Показать ещё скриншоты встроенных студий (карты, спрайты, HUD, звуки, небо, прицелы)</b></summary>
  <br />
  <table>
    <tr>
      <td width="50%" align="center">
        <b>3D-Студия карт .bsp (расстановка рекламы и замена баннеров)</b><br /><br />
        <img src="docs/screenshots_v371/07_map_studio.png" alt="3D-карты .bsp" />
      </td>
      <td width="50%" align="center">
        <b>SPARTA Sprite Studio PRO (.spr, 360°, сетки, видео)</b><br /><br />
        <img src="docs/screenshots_v371/09_sprites.png" alt="Студия спрайтов" />
      </td>
    </tr>
    <tr>
      <td width="50%" align="center">
        <b>Сообщения HUD и DHUD (v3.7.1)</b><br /><br />
        <img src="docs/screenshots_v370/v37_15_hud_dhud_designer.png" alt="Сообщения HUD и DHUD" />
      </td>
      <td width="50%" align="center">
        <b>Звуковая студия CS 1.6 (MP3/WAV → Mono 22kHz WAV)</b><br /><br />
        <img src="docs/screenshots_v371/10_sound.png" alt="Звуковая студия" />
      </td>
    </tr>
    <tr>
      <td width="50%" align="center">
        <b>Мастер прицелов и AWP-сеток на фоне de_dust2</b><br /><br />
        <img src="docs/screenshots_v371/11_crosshair.png" alt="Мастер прицелов" />
      </td>
      <td width="50%" align="center">
        <b>Небо для карт</b><br /><br />
        <img src="docs/screenshots_v370/v37_13_skybox_apply_bsp.png" alt="Небо для карт" />
      </td>
    </tr>
  </table>
</details>

---

## 🚀 Полный список всех возможностей программы

### Новое в v3.9.1: Body Value (HLAM), синхронизация связанных частей, фикс обновлений и аудит безопасности
- **🧩 Общий GoldSrc `Body Value` (`pev_body`) + синхронизация `Trim0 / Trim1 / Trim2`:** спинбокс `Body Value` в левой панели (двусторонняя связь с `Часть` / `Скин`, как в Half-Life Asset Manager), авто-синхронизация связанных частей (и с общим `base=1`, и с раздельными `base`) и сохранение общего `bp.base` при бинарной записи `.mdl`.
- **🤖 `Body Value` и `mode="body_variants"` в MCP-рендере:** `mdl_inspect` отдаёт `max_body_value` и `body_variants`, `mdl_render` / `mdl_render_sheet` рендерят любой `body_value` или сразу сетку всех вариантов модели (`mode="body_variants"`) с общей камерой.
- **🔒 Фикс проверки обновлений GitHub и полный аудит:** вшит Mozilla CA bundle `certifi` (исправлен `_ssl.c:1149` на Windows), починен показ даты и полного списка изменений, добавлен fallback при лимите API 403, закрыты Zip-Slip / Path Traversal, риск `texturechain`-зависания при склейке в `worldspawn`, краш `sparta-3d-studio` на Linux и сброс динамических подписей при `RU | EN`.

### Новое в v3.9.0: BSP CSG Студия, живой RU | EN, 28 MCP-инструментов, HL1/HLDM и Hausdorff
- **🧱 BSP CSG Студия без Hammer (`Карты и звук → BSP CSG: клипноды, коллизии .mdl и склейка`):**
  - **Редактор клипнод `.bsp` (Hull 1–3):** пробитие проходимых проходов/коридоров `A → B` и установка клип-стен с интерактивным 2D-срезом карты мышью.
  - **Коллизии `.mdl` → BSP Nodes & Clipnodes:** генерация точных GoldSrc Hull 0–3 по геометрии `.mdl` (выпуклая оболочка, по бодипартам или AABB) с запеканием в `worldspawn *0`, новой `func_wall` или пересборкой `*N`.
  - **Склейка моделей BSP (`*A + *B → *A` и `*N → worldspawn *0`):** перенос граней, `LUMP_MARKSURFACES`, перепаковка RLE PVS, CSG-объединение Hull 0–3 и каноническая компактификация BSP-деревьев `compact_bsp_trees()` (проверено в живом 3D на ReHLDS + Xash3D FWGS).
- **🌐 Живой переключатель языка `RU | EN` без перезапуска:** кнопка `RU | EN` на верхней панели и стартовом экране + `Ctrl+Shift+L` мгновенно переводят меню, стартовый экран, все 70+ карточек инструментов, поиск `Ctrl+K` и диалоги.
- **🤖 28 MCP-инструментов и улучшения для HL1/HLDM и анализа моделей:** добавлены `bsp_clipnodes_edit`, `bsp_mdl_collider_build`, `bsp_models_merge`; динамическая проверка хитбоксов (`compare_hitboxes_dynamic` по фазам `0.0..1.0` с Max/RMS и произвольным эталоном); симметричный **Hausdorff Distance** в QEM; `animation_phase`, `shared_camera` и точный GoldSrc `V_CalcRefdef` 4:3 FOV (`90 → 73.74°`); автоопределение карт **HLDM** (`crossfire.bsp`) и игроков `valve/models/player/*`.
- **📦 Улучшенная упаковка Windows и Linux:** вынесенные скрипты `packaging/setup_stub.py` и `packaging/linux/`, сборка `--onedir` по умолчанию на Linux (совместимо с `/tmp noexec` на Ubuntu 26.04+).

### Новое в v3.8.0: анимации, живая ткань, precache и сервер
- **Редактор анимаций по кадрам:** поворот костей мышью в 3D, ключевые кадры, плавные переходы, свои draw, reload и inspect. Запись прямо в `.mdl`, без Blender и пересборки.
- **Проверка модели на всех анимациях:** показывает кадры, где рвутся плечи, локти, ноги и плащ. 111 анимаций игрока примерно за 4 секунды.
- **Движение плаща, волос, крыльев и хвоста:** новые кости и покачивание в стойке, беге и прыжке.
- **Счётчик precache:** кто занял 511 мест на каждой карте, чего нет на диске и что объединить. Плагин замера даёт точный список с сервера.
- **Сравнение двух сборок `cstrike/`:** что добавилось, изменилось и пропало, и готовая папка обновления.
- **Отправка на сервер и FastDL по SFTP:** список изменений, копия прежних файлов, сверка и откат. Пароль не сохраняется.

### 🗺️ 0. Комбайн карт CS 1.6, Очистка рекламы, 2D-Радар, Вшить .wad, Pre-Flight, FPS-Профайлер, HUD и MOTD *(NEW v3.7.0)*
- **🧹 Очистка чужой рекламы с `.bsp` и ребрендинг под свой сервер (1 карта и вся папка `maps/*.bsp`):**
  - Умный автопоиск чужих баннеров/логотипов/поворотных щитов (`0` ложных срабатываний на стоковой `de_dust2.bsp`), точное математическое авто-зеркало обратной стороны щитов (`dot(N, cross(S, T)) > 0`), встроенный генератор фирменных баннеров (5 стилей), чистка `LUMP_ENTITIES` и `.txt`, копирование `.res` и автоматическая упаковка FastDL `.bz2`.
- **📦 Вшивание внешних `.wad` внутрь `.bsp` («Анти-краш `Couldn't open *.wad`»):** эффект `-nowadtextures` без перекомпиляции — подтягивает текстуры из внешних `.wad` (`cstrike/` и `valve/halflife.wad`), вшивает с родной палитрой в `LUMP_TEXTURES`, очищает `worldspawn["wad"]` + умеет выгрузить текстуры карты в `.wad`.
- **🔬 Визуальный редактор Entities `.bsp` («Рентген карты» без Hammer и ripent):** 8 категорий, поиск, редактирование/клонирование/удаление любых ключей и сущностей, 1-клик отключение музыки `ambient_generic` и прямая бинарная запись `.bsp`.
- **🗺️ Автогенератор 2D-радара (`overviews/<map>.bmp` + `.txt`) за 1 секунду:** ортографический рендер из 3D-геометрии `.bsp` со срезом крыш, метками `T/CT/A/B`, строгим 8-битным BMP (`1024×768`, индекс `255 = #00FF00`) и готовой калибровкой `ZOOM / ORIGIN / ROTATED / HEIGHT`.
- **🎯 Редактор спавнов `.bsp` + CSDM (`*.spawns.cfg`):** проверка каждой точки T/CT по реальному BSP-дереву коллизий (`32×32×72`), добавление/редактирование/сохранение в `.bsp` и экспорт/импорт DeathMatch-спавнов CSDM.
- **✅ Pre-Flight Аудит всей папки `maps/*.bsp` перед заливкой на сервер:** проверка всех зависимостей (`.wad`, модели, спрайты, звуки, 6 граней неба), заглавных букв Linux, спавнов `<32`, `.res` → 1-клик генератор Linux-чистых `.res` + `mapcycle.txt` и `maps.ini` без краш-карт.
- **📊 Профайлер «FPS и вес сборки» (`cstrike/` и `valve/`):** ТОП-20 пожирателей FPS и трафика FastDL + 1-клик авто-оптимизация без потерь (Lossless QEM для `.mdl` + `22050 Hz Mono` для `.wav` с `.bak`).
- **👕 Мастер читаемости скинов команд (`ESL / Neon Rim / Анти-невидимка`):** оценка видимости в тёмном тоннеле (0–100) + 1-клик Fullbright-контуры команды с защитой лица/рук и превью «До → После».
- **🩺 Доктор геометрии, посадки на пол (`Z = -36.5 / 0.0`) и честных хитбоксов `.mdl`:** чинит проваливающиеся в пол модели и «не регает» — 1-клик бинарный сдвиг корневых костей + подгонка хитбоксов строго по реальным вершинам костей с 3D-превью «До → После».
- **🔫 Визуальный редактор HUD-иконок и Killfeed (`640hud*.spr` + `weapon_*.txt`):** сетка слотов, 1-клик рендер силуэта прямо из 3D `.mdl` (авто-вырезка рук `v_*`) или PNG, сборка нового пака и точечный патч существующих `640hud*.spr`.
- **📄 Конструктор `motd.txt` CS 1.6 (контроль лимита `1536` байт `SVC_MOTD`):** 4 шаблона под встроенный браузер CS 1.6, живое превью, счётчик байт UTF-8, минимизатор HTML и генератор веб-редиректа (`<300` байт).
- **🌌 Усиленный Skybox Studio & 🛡 Бренд-спреи `tempdecal.wad`:** Valve-точный 24-bit TGA + `.bmp`, инспектор `gfx/env/*.tga`, 1-клик установка неба прямо на `.bsp` + `.res` + FastDL `.bz2`; генератор бренд-спреев (4 стиля герба) с автоустановкой флага **Read-Only** и 1-клик установкой в Steam `cstrike/`.

### 🎭 1. Многослойные меши, 3D-Проекция PNG и «Живая плазма» *(v3.1 – v3.4)*
- **🎯 3D-Проекция PNG прямо по 3D-модели *(NEW v3.4.0)*:** бесшовное наложение готовых PNG/JPG/WEBP (логотипов, рун, шрамов, плазмы) прямо по 3D-поверхности через все швы UV и даже сразу на несколько текстур (4 режима вырезки фона, цилиндрическая обёртка по изгибу, отсечка угла, симметрия на обе стороны, живое 3D-превью, запись в слой `Fullbright/Additive/Masked/Chrome` или прямо на базовую текстуру).
- **🌊 Анимированное свечение и «Живая плазма» *(NEW v3.4.0)*:** 6 процедурных бесшовных циклов (`Пульсация плазмы`, `Текущая жидкость в обойме`, `Огонь / Лава`, `Неон-сканер`, `RGB-перелив`, `Электрические разряды`) + импорт `GIF / WebP / MP4` → 4–16 кадров `SkinFamilies (pev_skin)` прямо в `.mdl` (остальные текстуры модели остаются в 1 копии!) + 1-клик генератор/компилятор **AMXX 1.10 + ReAPI** и нативные анимированные баннеры `+0..+9` для `.wad` и `.bsp`.
- **Новые меши поверх существующей модели без изменения базовых текстур:** оригинал остаётся 100% бит-в-бит нетронутым (честные тени карты), а сверху добавляются независимые слои со своими 256-цветными текстурами и флагами:
  - `🔥 Fullbright + {masked}` — светящаяся жидкость плазмы в обойме, глаза, руны и неон-грим ярко горят в темноте (`0` утечек синей каймы `#0000FF`).
  - `✨ Additive + Fullbright` — мягкое полупрозрачное свечение, энерго-аура и дымка (индекс `0 = RGB(0,0,0)` строго невидим в CS 1.6).
  - `🎭 Masked` и `🪩 Chrome + Masked` — боевой грим, шрамы, кровь, камуфляж, блестящие металлические/хром-вставки.
  - `📦 Внешний 3D-меш` — прикрепите любой `.mdl / .obj / .glb / .stl / .dae / .ply` со своей текстурой, костью и флагами.
- **Визуальный редактор «Подогнать картинку PNG...»:** перетаскивайте готовый `PNG / JPG / WEBP / TGA / BMP` прямо поверх текстуры + UV-сетки; двигайте ЛКМ, тяните за 4 золотых угла, масштабируйте колёсиком, крутите `Shift + колёсико` с **живым 3D-превью**, включайте **Симметрию X (обе стороны)**, накладывайте несколько картинок (`Закрепить + ещё PNG`), убирайте фон в 1 клик (`Чёрный фон — Плазма/Неон`, `Белый фон — Грим/Тату`, `По углам — Авто`), смягчайте край и подкрашивайте свечение.
- **Экспорт в PNG в 1 клик + Живая авто-синхронизация (`Ctrl+S`):** кнопки **`Экспорт PNG`** / **`Все PNG`** прямо в левой панели текстур + меню **`Экспорт PNG ▾`** во вкладке «Слои» (база, база + UV-сетка, прозрачный слой, все текстуры в папку). При включённой **`Авто-синхр.`** любое сохранение `Ctrl+S` в Photoshop / Paint.NET / GIMP обновляет 3D-модель в SPARTA Studio за полсекунды!
- **Выделение цвета детали в 1 клик** (клик по жидкости в обойме или глазам → мгновенное выделение в светящийся слой), **3D-кисть / ластик**, инспектор и удаление вшитых слоёв внутри `.mdl`, кнопка **«Тёмный тест»** прямо над 3D-окном.

### 🦴 2. 3D-Кисть костей, HD-Ремастер, Донор анимаций, Симулятор боя и Паки скинов *(NEW v3.5.0)*
- **🦴 3D-Кисть привязки к костям + Живой тест позы + T/A-pose корректор *(NEW v3.5.0)*:** GoldSrc привязывает каждую вершину к 1 кости — теперь рвущиеся плечи, локти и руки чинятся прямо в 3D без MilkShape/Blender! Радужная карта весов с подсветкой активной кости, режим **3D-сферы** и **1-клик остров (весь кусок целиком)**, **зеркало L ↔ R**, живое проигрывание любой анимации во время правки, T/A-pose корректор рук и мгновенная бинарная запись `.mdl`.
- **✨ HD-Ремастер старых текстур CS 1.6 (`128/256 → 512×512`) *(NEW v3.5.0)*:** интерактивный ползунок сравнения **«До / После ◀▶»**, подавление квадратов старого сжатия, резкость, контраст, 6 процедурных фактур (`Шлифованный металл`, `Карбон`, `Ткань Ripstop`, `Микро-камуфляж`, `Потёртости`, `Золотой отлив`), живая оценка качества **PSNR (dB)** в реальных 256 цветах GoldSrc и пакетный ремастер всех текстур модели в 1 клик.
- **🎬 Донор анимаций (`v_A.mdl → v_B.mdl`) и Визуальный твикер поз *(NEW v3.5.0)*:** чистый Python бинарный **GoldSrc RLE `mstudioanim_t`** кодировщик без `studiomdl.exe`! Поправляйте позицию (`ΔX/Y/Z`), угол (`ΔRX/RY/RZ`), добавляйте живое «дыхание» в `idle` и настраивайте силу отдачи (`0.1×..3.0×`), либо переносите готовые анимации (`draw / reload / inspect / shoot` + события `5004`) с любого донора.
- **🔫 Симулятор боя CS 1.6 от 1-го лица + 1-клик тест в CS 1.6 *(NEW v3.5.0)*:** настоящий HUD CS 1.6 (`HP / Броня / Патроны / Деньги / Радар / Динамический прицел`), стрельба (`Space`), очередь, отдача, дульная вспышка, `cl_righthand 0` и звуки `event 5004` + безопасный 1-клик запуск в настоящей CS 1.6 через песочницу **`cstrike_addon/`** (оригинальный Steam `cstrike/` никогда не затрагивается!).
- **🧬 Адаптер и фиксер моделей CSO / CS:CZ / CS:GO / Mixamo → CS 1.6 *(v3.4.0)*:** полная диагностика совместимости со Steam CS 1.6, 1-клик пересадка игрока (из CSO, CS:CZ, Mixamo или `.glb/.obj/.fbx`) на стандартный 55-костный скелет CS 1.6 со всеми **111 анимациями и 21 хитбоксом**, авто-подогонкой роста (`70u`) и пола (`Z=-36`), сжатием текстур `≤512×512`, вшивкой `*T.mdl`, разбиением `>2044` вершин и фиксом звуков `event 5004`.
- **Менеджер пака скинов (`+21-й скин` за 2 клика):** добавить, заменить, переименовать, удалить (или очистить в `blank`, чтобы не сбить номера `pev_body`) и извлечь любой скин в отдельный `.mdl` напрямую без `studiomdl.exe` — работает даже на 15+ МБ паках с 111 анимациями и 21 хитбоксом.
- **Объединение 10–20 моделей в 1 `.mdl`:** режимы `Bodygroups (pev_body)`, `SkinFamilies (pev_skin)` и `Hybrid`, общие руки `v_`, авто-выравнивание доноров, умный атлас текстур и готовый AMXX-пакет.
- **Конструктор скина (Skin Kitbash без Blender):** вшить шапку, шлем, крылья, рюкзак или щит прямо в `.mdl` игрока (`0` лишних `precache`, живая 3D-примерка на кости, 6 пресетов зон, режимы «Вшить намертво» и «Добавить `$bodygroup`»).
- **Командные скины T / CT / VIP / SPARTA:** 10 пресетов умной перекраски с сохранением теней, складок, лица/кожи и металла — экспорт в 2 файла (`_t / _ct`) или в 1 `.mdl` через `SkinFamilies`.
- **Генератор CS:GO-скинов оружия** (Fade, Doppler, Gold Arabesque + мульти-скин `pev_skin`) и **Мастер осмотра оружия (Inspect по кнопке `F`) + перенос анимаций**.

### ✏️ 3. 3D-Текст, Реклама, 3D-Кисть, UV, Палитры 256 цв. и WAD3
- **Нанесение рекламы, надписей и PNG-логотипов в 1 клик:** авто-зоны (`Спина`, `Грудь`, `Обе`, `Оружие`, `Плечо`) — ровный горизонт, обёртка по изгибу, подложка-баннер, 5 эффектов (Металл / Неон / Гравировка / Рельеф), объёмный 3D-текст и **HD 3D-стикер** (идеально читается даже на зеркальных UV!).
- **Многослойная 3D-покраска поверхности (Texture Paint):** Кисть, **Заплатка / Клон (`Alt+ЛКМ` — стирает чужой логотип с модели)**, Ластик, Заливка, Пипетка, Градиент, Размытие, Восстановление оригинала, Симметрия X.
- **2D UV-редактор и Box Unwrap:** экспорт UV-шаблонов PNG для Photoshop/GIMP, сдвиг/масштаб/зеркало/поворот UV-координат, авторазвёртка Box Unwrap.
- **Конвертер палитр GoldSrc (256 цветов) + `*T.mdl`:** 3 алгоритма квантизации (`MedianCut`, `Octree`, `MaxCoverage`) × 3 режима дизеринга (`None`, `Floyd-Steinberg`, `Bayer 4×4`), диагностика, разделение и вшивка внешних **`*T.mdl`** обратно в основной `.mdl`.
- **WAD3-менеджер:** просмотр `cstrike.wad` / `halflife.wad` / любых `.wad`, распаковка в BMP/PNG/TGA, сборка собственных 4-mip `.wad` и привязка текстуры из WAD прямо к `.mdl`.
- **Мастер материалов GoldSrc** (`{masked}` / `Chrome` / `Fullbright` / `Additive` / `Flatshade`), изменение размера текстур с оценкой качества **PSNR** и дедупликация дублирующихся текстур.

### ⚡ 4. Attribute-Aware Lossless QEM (Poly), Half-Life 1 (`valve/`), Порт 14+ 3D-форматов и Хитбоксы *(обновлено в v3.6.0)*
- **💎 Новый движок оптимизации Poly без потерь качества (`Attribute-Aware QEM + Direct Binary .mdl`) *(NEW v3.6.0)*:** режим по умолчанию **`Авто без потерь качества`**, точный Garland-Heckbert QEM с Link Condition (`0` дыр), защитой лица/глаз (`5×`), рук `v_`, UV-швов и стыков костей (`0` шипов в анимациях), прямой бинарной записью `.mdl` + `GL_TRIANGLE_STRIP` (в 10–25× быстрее, без `studiomdl.exe`!), оценкой качества **`Grade A+ / A`**, генератором **`LOD1 / LOD2 / LOD3`** и 1-клик 3D-сравнением **До / После**.
- **☢️ Полноценная поддержка Half-Life 1 (`valve/`) *(NEW v3.6.0)*:** автопоиск Steam `valve/` и `cstrike/`, автоопределение NPC/монстров/оружия HL1 (`barney.mdl`, `agrunt.mdl`, `v_crowbar.mdl`) и специальный профиль валидации `Half-Life 1 (valve/ · GoldSrc)` без ложных предупреждений на оригинальных текстурах Valve.
- **Универсальный импорт/экспорт 14+ форматов и Мастер порта CS:GO / Sketchfab:** `MDL`, `SMD`, `QC`, `GLB`, `GLTF`, `FBX`, `OBJ`, `STL`, `DAE (COLLADA)`, `PLY`, `PNG`, `BMP`, `TGA`, `JPG`, `WebP` с автоматическим запеканием PBR-материалов в 256 цветов GoldSrc.
- **Редактор 3D-геометрии:** создание 5 примитивов с нуля (`Куб`, `Сфера`, `Цилиндр`, `Конус`, `Плоскость`), живые 3D-трансформации (сдвиг, поворот, масштаб, зеркало X/Y/Z, центрирование XY, укладка на пол `Z=0`, точное измерение размеров) и **10 операций топологии** (`Extrude`, `Bevel`, `Subdivide`, `Smooth`, `Merge Verts`, `Symmetry X`, `Fill Holes`, `Fix Damaged`, `Duplicate`, `Delete Mat`).
- **Скелет, Хитбоксы, Attachments и Таймлайн анимаций:**
  - Переименование, добавление и удаление костей.
  - Интерактивный 3D-редактор хитбоксов (`Ctrl+клик` прямо в 3D) + **Контроль честности хитбоксов (Fair-Play & Auto-Fit)** со сравнением с эталоном Steam `sas.mdl`.
  - Полный редактор **Attachments** (`Дуло`, `Гильзы`, `Голова`, `Спина`, `П.Рука` + постановка кликом по 3D-модели).
  - Редактор FPS, `Loop`, обрезки кадров и **событий/звуков анимации (`event 5004 / 5001 / 5011`)** с синхронной прослушкой WAV и автозаменой на стандартные звуки CS 1.6 для экономии FastDL.
- **Спец-мастера CS 1.6:**
  - Примерка шапок/крыльев/`p_`-моделей на анимированном манекене игрока (`MOVETYPE_FOLLOW`).
  - **Мастер `v_`-оружия (1-е лицо FPV):** прицел CS 1.6, рамки 4:3 / 16:9, FOV `74° / 90° / 105°`, предпросмотр `cl_righthand 0`, живой сдвиг `$origin` и зеркало руки (`LH ↔ RH`).
  - Замена рук и перчаток на `v_`-оружии, генератор комплекта **`v_ / p_ / w_`**, авто-укладка `w_`-модели плашмя на пол (`Z = 0`).
- **Доктор MDL, Умный валидатор и Сравнение До / После:**
  - 3 профиля валидации (`Steam CS 1.6`, `Classic GoldSrc`, `Extended Engine`), авто-ремонт `$bbox / $cbox`, снятие **anti-decompile ловушек**, авто-разбиение `>2048` вершин на безопасные чанки.
  - **Глубокий Diff-инспектор двух `.mdl`** (Оригинал vs Мод) и живое 3D-сравнение (`Side-by-Side` рядом и `Ghost Overlay` наложение).

### 🎞 5. SPARTA Sprite Studio PRO, Прицелы AWP и Спреи
- **Редактор `.spr`:** фото карт в спрайт (готовые рамки и подписи), нарезка **Sprite Sheet** (`4×4`, `5×5`, `8×2`...), **3D-модель → вращающийся 360° спрайт** (Dual-Background Alpha Matting без цветовой каймы), **Видео (`MP4 / WMV / AVI / GIF`) → `.spr`**, ручная доводка (Волшебная палочка, Ластик, откат, поворот/зеркало), пакетная перекраска, точка привязки **`Origin`**, Auto-Crop, **живая 3D-примерка над головой игрока**, генератор паков **Званий / Killstreak** и экспорт `maps_sprites.ini`.
- **Мастер прицелов и снайперских сеток AWP:** 6 пресетов + конструктор (`.spr` + `weapon_*.txt`) с проверкой на фоне `de_dust2`.
- **Конструктор спреев `tempdecal.wad`:** цветной прозрачный спрей строго в лимите `≤ 12288 px` без синей каймы `#0000FF` (не слетает в лямбду!).

### 🗺 6. 3D-Карты `.bsp` (Сезонный рескин Зима/Ночь, Спавны 32+, `.res` ZIP), Небо 360° и Звуковая студия
- **SPARTA BSP Map Studio *(обновлено в v3.5.0)*:**
  - **❄️ Сезонный рескин целых карт `.bsp` и `.wad` в 1 клик *(NEW v3.5.0)*:** `Зима / Снег`, `Кибер-Ночь`, `Хэллоуин`, `Джунгли / Мох`, `Золотая пустыня` — с живым превью, автоматической защитой прозрачных `{решёток}`, воды `!water`, анимированных `+0..+9` и служебных текстур (`CLIP / SKY / AAATRIGGER`), плюс синхронным Lightmap, погодой (`env_snow/env_rain`) и `skyname`!
  - Открывает реальную карту CS 1.6 `.bsp` с автоподгрузкой текстур из `.wad`, полёт `WASD + мышь`, телепорт по спавнам, клик по любой стене/полу → готовый `.ini` рекламы (`origin`, `angles`) + **прямая бинарная замена баннеров и щитов внутри `.bsp`** (включая **анимированные `+0..+9`**) без Hammer!
  - **Спавны до 32–40 слотов без застревания:** проверяет реальное BSP-дерево коллизий (`LUMP_NODES/PLANES/LEAVES`) и стоячий хитбокс игрока `32×32×72` + твёрдый пол.
  - **Ночь / Сумерки / Закат / Зима / Хоррор за <0.2 сек:** прямая бинарная тонировка `LUMP_LIGHTING` (lightmaps) с сохранением ярких фонарей + смена `skyname` + `env_snow` / `env_rain` / `env_fog` + отключение `ambient_generic`.
  - **Сканер зависимостей `.bsp` → `maps/<map>.res` + готовый FastDL ZIP** без потерянных `.wad`, неба, моделей, спрайтов и звуков.
- **Skybox Studio:** 6 бесшовных процедурных небес + конвертер 360°-панорамы в 6 файлов `.tga` для `cstrike/gfx/env/` с интерактивным 3D-просмотром мышью.
- **Звуковая студия CS 1.6:** `MP3 / M4A / WAV / OGG / FLAC / WMA` → строгий GoldSrc **Mono 22050 / 11025 Hz WAV** с визуальной волной, обрезкой, fade-in/out, нормализацией, прослушкой и пакетной конвертацией целых папок.

### 🚀 7. Паки шапок (1 Precache), FastDL-менеджер, Конструктор оружия, Пресеты и AMXX 1.10 + ReAPI *(NEW v3.5.0)*
- **🎩 Конструктор пака шапок / крыльев / масок (`1..40 → 1 precache слот`) *(NEW v3.5.0)*:** объединяет до 40 аксессуаров (`.mdl/.obj/.glb/.stl`) в единый `sparta_hats_pack.mdl` со слотом `0 = blank` и привязкой к костям игрока + генерирует и компилирует **AMXX 1.10 + ReAPI** плагин меню `/hats` (`MOVETYPE_FOLLOW`, `var_body`, VIP-флаг) и готовый ZIP `cstrike/`.
- **🌐 Менеджер FastDL: Инкрементальное `.bz2` зеркало + Аудит Linux + Живой тест `sv_downloadurl` *(NEW v3.5.0)*:** пережимает в `.bz2` только новые/изменённые файлы (экономия времени и трафика), ловит ошибки верхнего регистра и пробелы для Linux-хостингов, и проверяет живой HTTP-ответ вашего `sv_downloadurl` (`200 OK .bz2 / raw / 404 / 403 / 503` + пинг мс).
- **✨ Галерея пресетов сообщества (`.s3dpreset`) и Проверка обновлений GitHub *(NEW v3.5.0)*:** 10 встроенных готовых рецептов (плазма, неон, зима, ночь ZM, HD-ремастер, FastDL), экспорт/импорт `.s3dpreset` JSON и 1-клик проверка свежих версий с GitHub Releases.
- **🔫 Конструктор кастомного оружия «под ключ» *(v3.4.0)*:** единый мастер для 15 базовых оружий CS 1.6 — собирает `v_ / p_ / w_`, авто-конвертирует любые MP3/WAV в GoldSrc `Mono 22050 Hz WAV`, генерирует HUD-спрайт + killfeed (`640hud_*.spr` + `weapon_*.txt`), готовый компилируемый плагин **AMXX 1.10 + ReAPI** (урон, обойма, запас, скорострельность, цена, флаг доступа, живая анимация `var_skin`, сохранение при выбросе `w_`) и архив `cstrike/` + `INSTALL_RU.txt`!
- **Полный ревизор сборки `cstrike/` + 1-клик авто-починка:** оценка состояния сервера `0–100`, контроль лимита `512 precache`, FastDL, автоматическое исправление битых WAV, `*T.mdl` и тяжёлых `.spr` (с бэкапом `.bak`).
- **Оптимизатор папки `models/`**, **Пакетная обработка (100+ моделей)**, **Менеджер коллекций (Библиотека с поиском)** и **Экспорт структуры FastDL + AMXX**.
- **Render Studio:** студийные карточки `PNG / WebP / JPEG` и **360° вращающиеся GIF** для сайта / GameCMS с градиентным фоном и водяным знаком.
- **Генератор плагинов AMXX 1.10 + ReAPI (`.sma` + компиляция через `amxxpc`):** готовый компилируемый Pawn-код под паки скинов, VIP-иконки над головой, баннеры на стенах и эффекты убийств.
- **Аппаратный 3-уровневый OpenGL-вьюпорт** (`GL 3.3 Core` / `GL 2.1` / Win7 `GL 1.1` + Software fallback), **симулятор освещения карт CS 1.6** (`Студия`, `de_dust2`, `de_inferno`, `Тёмный тоннель / ZM`, `Ночное видение NVG`, `Вспышка выстрела`), **Undo / Redo**, редактируемые проекты **`.s3dproj`** с автосохранением и **Crash Recovery**, декомпилятор/компилятор **QC / SMD** и запуск в HLMV / HLAM.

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
│   ├── main.py                  # Точка входа, --mcp headless режим, авто-выбор Qt/OpenGL
│   ├── mcp_server.py            # Zero-dependency MCP JSON-RPC 2.0 stdio сервер (28 инструментов)
│   ├── app_info.py              # Версия, профили CS 1.6 / Half-Life 1, пути, atomic I/O
│   ├── theme.py                 # Дизайн-система SPARTA Obsidian + Warm Gold (Dark & Light)
│   ├── qt_compat.py             # Единый слой совместимости PySide6 (Qt 6) и PySide2 (Qt 5)
│   ├── i18n.py                  # Локализация RU / EN
│   ├── core/                    # Движки ядра (без зависимости от GUI)
│   │   ├── mdl_v10.py                 # Парсер/патчер GoldSrc StudioMDL v10 + RLE-анимации
│   │   ├── qem_attribute_engine.py    # Attribute-Aware Lossless QEM + GL_TRIANGLE_STRIP (v3.6.0)
│   │   ├── v36_headless_render.py     # Чистый CPU/NumPy Headless 3D-рендерер для ИИ (v3.6.0)
│   │   ├── v36_hl1_profiles.py        # Детектор и профили Half-Life 1 (valve/) и CS 1.6 (v3.6.0)
│   │   ├── v36_bsp_ad_cleaner.py      # 1-клик очистка и ребрендинг рекламы .bsp + авто-зеркало (v3.7.0)
│   │   ├── v37_bsp_suite.py           # Пакет карт, Entities X-Ray, 2D-Радар, Спавны и CSDM (v3.7.0)
│   │   ├── v37_bsp_wad_sky_preflight.py # Вшить .wad в .bsp, Skybox, Бренд-спрей, Pre-Flight (v3.7.0)
│   │   ├── v37_mdl_geometry_doctor.py # Доктор посадки на пол (Z=-36.5) и честных хитбоксов .mdl (v3.7.0)
│   │   ├── v37_server_profiler.py     # Профайлер FPS и веса сборки cstrike/ + авто-оптимизация (v3.7.0)
│   │   ├── v37_skin_readability.py    # Мастер читаемости скинов команд в темноте (v3.7.0)
│   │   ├── v37_hud_motd_studio.py     # Редактор HUD-иконок 640hud*.spr и конструктор motd.txt (v3.7.0)
│   │   ├── v38_anim_*.py              # Редактор анимаций: позы, ключи, запись прямо в .mdl (v3.8.0)
│   │   ├── v38_pose_check.py, v38_sway.py # Разрывы сетки на анимациях, движение ткани (v3.8.0)
│   │   ├── v38_precache*.py, v38_amxx_reader.py # Счётчик precache по картам и плагинам (v3.8.0)
│   │   ├── v38_build_diff.py, v38_deploy.py # Сравнение сборок, отправка по SFTP с откатом (v3.8.0)
│   │   ├── v39_bsp_csg.py             # BSP CSG: клипноды, коллизии .mdl и склейка *N (v3.9.0)
│   │   ├── v35_bone_rig_paint.py      # 3D-кисть привязки костей + L↔R симметрия + T/A-pose
│   │   ├── v35_bsp_seasonal_reskin.py # Сезонный рескин карт .bsp и .wad (Зима/Ночь/Хэллоуин)
│   │   ├── v35_fastdl_manager.py      # Инкрементальное .bz2 зеркало + аудит Linux + HTTP-тест
│   │   ├── v35_combat_sim.py          # Симулятор боя 1-го лица (HUD) + песочница cstrike_addon/
│   │   ├── v35_hats_pack_builder.py   # Пак 1..40 шапок → 1 .mdl (1 precache) + ReAPI /hats
│   │   ├── v35_texture_remaster.py    # HD-ремастер текстур 512px + 6 фактур + PSNR
│   │   ├── v35_anim_donor_tweaker.py  # Чистый RLE-кодировщик анимаций + донор v_A → v_B
│   │   ├── v35_updates_presets.py     # Пресеты сообщества (.s3dpreset) + GitHub Releases
│   │   ├── v31_overlay_mesh.py        # Многослойные меши (Fullbright/Additive/Masked) + PNG
│   │   └── ...                        # v34_*, WAD3, валидатор, QC/SMD, хитбоксы, v_/p_/w_
│   └── ui/                            # Интерфейс и аппаратный 3D-рендер
│       ├── main_window.py             # Главное окно (Простой + Профи режимы, Live-Sync PNG)
│       ├── gl_viewport.py             # 3-уровневый OpenGL (GL 3.3 Core / GL 2.1 / Win7 GL 1.1)
│       ├── kit.py, catalog.py, home.py # Элементы интерфейса, каталог команд, начальный экран
│       ├── icons.py                   # Движок HiDPI векторных иконок на чистом QPainter
│       ├── dialogs.py                 # Студии спрайтов, паков, WAD3, палитр, UV, AMXX
│       ├── v30_dialogs.py             # Подгонка PNG, Kitbash, 3D-BSP + Сезоны, Звуки, Skybox
│       ├── v34_dialogs.py             # 3D-Проекция PNG, Живая плазма, Оружие под ключ, CSO
│       ├── v35_dialogs.py             # Кисть костей, FastDL, Симулятор боя, Шапки, HD, Донор, Пресеты
│       ├── v36_dialogs.py             # Диалог MCP-сервера (28 инструментов) и профиля Half-Life 1
│       ├── v37_hud_weaponlist_dialogs.py # Редакторы WeaponList и сообщений HUD/DHUD
│       ├── v38_anim_dialogs.py        # Анимации, проверка поз, движение ткани
│       ├── v38_server_dialogs.py      # Precache, сравнение сборок, отправка на сервер
│       ├── v39_bsp_csg_dialog.py      # BSP CSG Студия с 2D-срезом клипнод (v3.9.0)
│       └── v37_dialogs.py             # Карты PRO (6 вкладок), Профайлер, Скины, HUD, MOTD, Доктор MDL
├── tests/                       # Полные E2E-тесты (v3.9/v3.8/v3.7/v3.6/v3.5/v3.4/MCP/QEM/HL1)
├── packaging/                   # Сборка Win 7–11 + setup_stub.py + linux/ + Inno Setup
└── docs/                        # Руководство (RU), MCP_SERVER_RU.md, Changelog, скриншоты, лицензии
```

---

## 📖 Документация

- 🤖 [Встроенный MCP-сервер для ИИ-агентов (28 инструментов)](docs/MCP_SERVER_RU.md)
- 📘 **[Подробный гайд по всем функциям v3.9.0 (RU)](docs/USER_MANUAL_RU.md)**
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
