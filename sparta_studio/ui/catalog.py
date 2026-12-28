"""Single catalogue of studio commands.

Menus, the home screen, the task centre and the command palette (Ctrl+K) are all built from ``COMMANDS``,
so a tool has one name, one icon and one description everywhere. ``key`` is resolved to a handler by
``SpartaMainWindow._run_command``.
"""

from __future__ import annotations

from typing import NamedTuple

from sparta_studio.i18n import COMMANDS_EN, tr_category, tr_cmd

# id, title, accent token
CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("model", "Модель", "gold"),
    ("skin", "Скины и текстуры", "orange"),
    ("sprite", "Спрайты и HUD", "green"),
    ("map", "Карты и звук", "blue"),
    ("server", "Сервер", "cyan"),
)
CATEGORY_TITLE = {cid: title for cid, title, _ in CATEGORIES}
CATEGORY_ACCENT = {cid: accent for cid, _, accent in CATEGORIES}


class Command(NamedTuple):
    key: str
    cat: str
    group: int          # commands of one group are kept together in a menu
    title: str
    desc: str
    icon: str
    keywords: str = ""
    needs_model: bool = False
    shortcut: str = ""


COMMANDS: tuple[Command, ...] = (
    # --- Модель -------------------------------------------------------------------------------------------------
    Command("optimize", "model", 0, "Уменьшить полигоны", "Сжатие сетки без потери вида, с защитой лица, рук и UV-швов", "poly", "poly qem сжать лаги вес lod оптимизация", True),
    Command("merge_models", "model", 0, "Объединить модели", "10–20 скинов в одном .mdl через bodygroups или skin families", "merge", "слияние пак bodygroup pev_body"),
    Command("skin_pack", "model", 0, "Пак скинов", "Добавить, заменить или удалить скин в готовом паке", "pack", "21-й скин сабмодель", True),
    Command("skin_kitbash", "model", 0, "Вшить аксессуар", "Шапка, крылья или рюкзак внутри модели игрока, без Blender", "kitbash", "шапка крылья рюкзак kitbash", True),
    Command("geometry", "model", 0, "Редактор геометрии", "Сдвиг, поворот, масштаб, нормали и топология", "ruler", "трансформация вершины нормали", True),
    Command("rig", "model", 1, "Кости, хитбоксы и аттачи", "Точная правка скелета, хитбоксов и точек крепления", "bones", "attachment hitbox скелет", True),
    Command("bone_rig_paint", "model", 1, "Кисть привязки костей", "Исправить рвущиеся плечи и локти, проверить на анимации", "brush", "веса риг t-pose a-pose", True),
    Command("pose_check", "model", 1, "Проверка на всех анимациях", "Найти кадры, где рвутся плечи, локти и плащ", "film", "растяжение разрыв риг 111", True),
    Command("cloth_sway", "model", 1, "Движение плаща и волос", "Кости и покачивание для плаща, волос, крыльев и хвоста", "aura", "ткань физика jiggle крылья хвост", True),
    Command("mdl_geom_doctor", "model", 1, "Посадка на пол и хитбоксы", "Поднять провалившуюся модель и подогнать хитбоксы по телу", "stand", "z -36.5 не регает летает"),
    Command("hitbox_fairplay", "model", 1, "Честность хитбоксов", "Сравнение с эталоном CS 1.6 и автоподгонка", "hitbox", "fair play", True),
    Command("anim_donor", "model", 2, "Донор анимаций", "Перенести draw, reload и inspect с другой модели, настроить позу", "film", "секвенции дыхание отдача", True),
    Command("inspect_anim", "model", 2, "Осмотр оружия", "Анимация Inspect, перенос и переименование секвенций", "eye", "inspect f", True),
    Command("anim_editor", "model", 2, "Редактор анимаций", "Поворот костей мышью, ключевые кадры, свои draw, reload и inspect", "sliders", "keyframe кадры секвенция анимация достать перезарядка", True),
    Command("seq_events", "model", 2, "События и звуки анимации", "События 5004, 5001 и 5011, прослушивание WAV", "sound", "event 5004", True),
    Command("combat_sim", "model", 2, "Симулятор боя", "Вид от первого лица, стрельба и запуск в CS 1.6", "target", "hud отдача тест", ),
    Command("doctor_fairplay", "model", 3, "Починить модель", "Исправить $bbox, вшить *T.mdl, снять защиту от декомпиляции", "doctor", "доктор сломанный 2048 bbox", True),
    Command("validate", "model", 3, "Проверить для CS 1.6", "Лимиты движка, текстуры, кости и анимации", "auditor", "валидатор ошибки", True, "F7"),
    Command("mdl_diff", "model", 3, "Сравнить два файла .mdl", "Подробные отличия оригинала и мода", "copy", "diff"),
    Command("compare", "model", 3, "Сравнить в 3D", "Две модели рядом: до и после", "split", "до после", True),
    Command("port_3d", "model", 4, "Импорт из CS:GO и Sketchfab", "GLB, FBX и OBJ в .mdl с запеканием PBR", "import3d", "порт glb fbx obj"),
    Command("cso_adapter", "model", 4, "Адаптер CSO, CS:CZ и Mixamo", "Пересадка на скелет CS 1.6 из 55 костей", "user", "auto-rig csgo"),
    Command("vpw_wizard", "model", 4, "Комплект v_ / p_ / w_", "Три модели оружия из одной", "weapon", "мастер"),
    Command("qc_editor", "model", 4, "Декомпиляция и QC", "Разобрать модель, поправить QC и собрать обратно", "code", "studiomdl smd компилятор", True),

    # --- Скины и текстуры ---------------------------------------------------------------------------------------
    Command("overlay_meshes", "skin", 0, "Слои и свечение", "Грим, плазма и неон поверх модели, оригинал не меняется", "layers", "fullbright additive masked неон аура", True),
    Command("animated_glow", "skin", 0, "Живая плазма", "Анимированное свечение из 4–16 кадров и плагин", "bolt", "rgb огонь skinfamilies"),
    Command("decal_logo", "skin", 0, "Текст и логотип", "Надпись или эмблема на спине, груди или оружии", "text", "реклама надпись", True),
    Command("decal_3d_proj", "skin", 0, "3D-проекция картинки", "PNG ложится на модель через все UV-швы", "image_fit", "png логотип", True),
    Command("team_recolor", "skin", 1, "Перекрасить скин", "Готовые цвета T, CT, VIP и SPARTA, тени и кожа сохраняются", "palette", "цвет команда", True),
    Command("paint_3d", "skin", 1, "Рисовать кистью", "Покраска прямо по 3D-модели, слои и заплатка", "brush", "texture paint клон", True),
    Command("weapon_skins", "skin", 1, "Скины оружия CS:GO", "Fade, Doppler, Gold Arabesque и другие узоры", "weapon", "fade doppler", True),
    Command("skin_readability", "skin", 1, "Читаемость скинов", "Видно ли игрока в тёмном тоннеле, подсветка команды", "eye", "esl неон невидимка"),
    Command("texture_remaster", "skin", 2, "HD-ремастер текстур", "Увеличение до 512 px и новые фактуры", "simple", "апскейл резкость", True),
    Command("material_master", "skin", 2, "Материалы GoldSrc", "Прозрачность {masked}, Chrome и Fullbright", "aura", "chrome masked", True),
    Command("uv_editor", "skin", 2, "UV-редактор", "Развёртка и шаблон PNG для Photoshop", "vertices", "uv развёртка", True),
    Command("palette", "skin", 2, "Палитры 256 цветов", "Конвертер палитр и починка *T.mdl", "swatches", "8 бит bmp"),
    Command("wad_manager", "skin", 2, "Архивы WAD3", "Просмотр, распаковка, сборка и привязка", "pack", "wad"),

    # --- Спрайты и HUD ------------------------------------------------------------------------------------------
    Command("sprite_studio", "sprite", 0, "Студия спрайтов", "Фото карт, анимации, видео и вращение 360° в .spr", "sprites", "spr sheet ранги"),
    Command("crosshair_studio", "sprite", 0, "Прицелы и сетки AWP", "Крест, точка, снайперская сетка с проверкой на карте", "target", "crosshair red dot"),
    Command("spray_creator", "sprite", 0, "Спреи", "tempdecal.wad в пределах 12288 пикселей", "spray", "спрей лямбда"),
    Command("hud_icon_editor", "sprite", 1, "Иконки HUD и Killfeed", "640hud*.spr из картинки или прямо из модели", "hud", "weapon txt иконка"),
    Command("weaponlist_editor", "sprite", 1, "Редактор WeaponList", "Рамки на спрайте мышью, weapon_*.txt и код AMXX", "list", "msg_weaponlist"),
    Command("hud_message_designer", "sprite", 1, "Сообщения HUD и DHUD", "Расстановка текста на экране и готовый код", "text", "set_hudmessage координаты"),

    # --- Карты и звук -------------------------------------------------------------------------------------------
    Command("bsp_studio", "map", 0, "Студия карт", "Реклама, щиты, зима и ночь, спавны 32+", "maps", "bsp баннер сезон"),
    Command("bsp_ad_cleaner", "map", 0, "Убрать чужую рекламу", "Найти чужие баннеры на карте и поставить свои", "eraser", "bsp баннер"),
    Command("bsp_batch_ads", "map", 0, "Ребрендинг папки карт", "Единый бренд на всех картах и пакет FastDL", "copy", "maps пакетная"),
    Command("bsp_csg_studio", "map", 1, "Клипноды, CSG и слияние BSP", "Пробить проход, добавить клип-барьер, ноды для .mdl и слияние моделей в worldspawn", "layers", "clipnode csg проход барьер клипноды ноды worldspawn слияние bsp"),
    Command("bsp_entities", "map", 1, "Редактор Entities", "Двери, зоны покупки и звуки карты без Hammer", "sliders", "ripent ambient_generic"),
    Command("bsp_spawns_csdm", "map", 1, "Спавны и CSDM", "Проверка каждой точки и обмен с DeathMatch", "pin", "spawns cfg"),
    Command("bsp_overview", "map", 1, "2D-радар карты", "Изображение overviews и настройки к нему", "target", "overview bmp"),
    Command("bsp_embed_wads", "map", 1, "Вшить .wad в карту", "Игроки не вылетают из-за отсутствующего .wad", "pack", "nowadtextures couldn't open"),
    Command("maps_preflight", "map", 1, "Проверка папки карт", "Причины вылетов, .res и mapcycle.txt", "auditor", "pre-flight аудит"),
    Command("skybox_studio", "map", 2, "Небо для карт", "Шесть граней .tga из панорамы или готового набора", "sky", "skybox env"),
    Command("sound_studio", "map", 2, "Звуковая студия", "MP3 и WAV в формат CS 1.6, обрезка на волне", "sound", "музыка конец раунда roundsound"),

    # --- Сервер -------------------------------------------------------------------------------------------------
    Command("server_auditor", "server", 0, "Ревизор cstrike", "Битые WAV, *T.mdl и лишний precache, починка", "auditor", "precache 512"),
    Command("precache_counter", "server", 0, "Счётчик precache", "Кто занял 512 мест на каждой карте и что объединить", "list", "лимит 512 слоты host_error"),
    Command("build_diff", "server", 0, "Сравнить две сборки", "Что добавилось, изменилось и пропало между папками", "split", "отличия сборка обновление diff"),
    Command("fps_profiler", "server", 0, "Профайлер сборки", "20 самых тяжёлых файлов по FPS и трафику", "chart", "fps вес топ-20"),
    Command("server_opt", "server", 0, "Оптимизация папки models", "Анализ и сжатие моделей сервера", "bolt", "models"),
    Command("batch", "server", 0, "Пакетная обработка", "Одна операция для сотен моделей", "list", "очередь"),
    Command("fastdl_manager", "server", 1, "Менеджер FastDL", "Зеркало .bz2, регистр имён Linux и проверка ссылок", "globe", "sv_downloadurl bz2"),
    Command("deploy", "server", 1, "Отправка на сервер", "Загрузка по SFTP с проверкой, копией и откатом", "server", "ssh sftp залить обновить откат"),
    Command("motd_builder", "server", 1, "Конструктор MOTD", "Шаблоны, предпросмотр и лимит 1536 байт", "file", "motd.txt html"),
    Command("export_amxx", "server", 1, "Выгрузка для сервера", "Структура FastDL и плагин одной папкой", "export", "экспорт amxx"),
    Command("weapon_pack", "server", 2, "Оружие под ключ", "Модели, звуки, HUD, плагин и архив для сервера", "weapon", "vip кастомное"),
    Command("hats_pack", "server", 2, "Пак шапок", "До 40 аксессуаров в одном файле и плагин /hats", "hat", "крылья маски precache"),
    Command("amxx_plugin", "server", 2, "Генератор плагинов", "Готовый .sma под ваши скины и спрайты", "plugin", "amxx reapi"),
    Command("library", "server", 3, "Библиотека моделей", "Поиск, метки и дубликаты в вашей коллекции", "hub", "коллекция"),
    Command("render", "server", 3, "Рендер для сайта", "PNG, WebP и вращение 360° в GIF", "camera", "превью gamecms gif", True),
    Command("presets_updates", "server", 3, "Пресеты сообщества", "Обмен настройками .s3dpreset", "star", "галерея"),
    Command("mcp_server", "server", 3, "MCP-сервер для ИИ", "Подключение к Claude, Cursor и Codex", "command", "claude cursor codex агент"),
    Command("hl1_profile", "server", 3, "Профиль Half-Life 1", "Работа с valve/ и проверка моделей HL1", "cube", "valve"),
)

BY_KEY: dict[str, Command] = {c.key: c for c in COMMANDS}


def commands_in(cat: str) -> list[Command]:
    return [c for c in COMMANDS if c.cat == cat]


def command_title(cmd: Command) -> str:
    return tr_cmd(cmd.key, cmd.title, cmd.desc)[0]


def command_desc(cmd: Command) -> str:
    return tr_cmd(cmd.key, cmd.title, cmd.desc)[1]


def category_title(cid: str) -> str:
    return tr_category(cid, CATEGORY_TITLE.get(cid, cid))


def matches(cmd: Command, query: str) -> bool:
    """All words of the query occur in the command (both RU and EN titles/descriptions/keywords)."""
    en_t, en_d, en_k = COMMANDS_EN.get(cmd.key, ("", "", ""))
    hay = (
        f"{cmd.title} {cmd.desc} {cmd.keywords} {CATEGORY_TITLE[cmd.cat]} "
        f"{en_t} {en_d} {en_k} {tr_category(cmd.cat, CATEGORY_TITLE[cmd.cat])}"
    ).lower().replace("ё", "е")
    return all(word in hay for word in query.lower().replace("ё", "е").split())
