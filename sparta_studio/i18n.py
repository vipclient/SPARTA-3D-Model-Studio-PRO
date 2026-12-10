"""Russian and English localization dictionary for SPARTA 3D Model Studio PRO."""

from __future__ import annotations

_CURRENT_LANG = "ru"

STRINGS: dict[str, dict[str, str]] = {
    "app_title": {
        "ru": "SPARTA 3D Model Studio PRO — CS 1.6 / GoldSrc (CS-SPARTA.COM)",
        "en": "SPARTA 3D Model Studio PRO — CS 1.6 / GoldSrc (CS-SPARTA.COM)",
    },
    # Top toolbar buttons (Section 23)
    "btn_open": {"ru": "Открыть", "en": "Open"},
    "btn_new": {"ru": "Создать", "en": "New"},
    "btn_save": {"ru": "Сохранить", "en": "Save"},
    "btn_optimize": {"ru": "Оптимизировать Poly", "en": "Optimize Poly"},
    "btn_merge": {"ru": "Объединить MDL", "en": "Merge MDL"},
    "btn_paint": {"ru": "Покрасить", "en": "Paint"},
    "btn_team": {"ru": "Создать T/CT", "en": "Create T/CT"},
    "btn_text": {"ru": "Текст", "en": "Add Text"},
    "btn_logo": {"ru": "Логотип", "en": "Add Logo"},
    "btn_hands": {"ru": "Руки/Перчатки", "en": "Hands/Gloves"},
    "btn_anims": {"ru": "Анимации", "en": "Animations"},
    "btn_textures": {"ru": "Текстуры/UV", "en": "Textures/UV"},
    "btn_hitboxes": {"ru": "Хитбоксы", "en": "Hitboxes"},
    "btn_validate": {"ru": "Проверить", "en": "Validate"},
    "btn_fix": {"ru": "Исправить", "en": "Fix"},
    "btn_compile": {"ru": "Компилировать", "en": "Compile"},
    "btn_export": {"ru": "Экспорт", "en": "Export"},
    "btn_undo": {"ru": "Отменить", "en": "Undo"},
    "btn_redo": {"ru": "Повторить", "en": "Redo"},
    "btn_server_opt": {"ru": "Оптимизация сервера", "en": "Server Optimizer"},
    "btn_batch": {"ru": "Пакетная обработка", "en": "Batch Queue"},
    "btn_library": {"ru": "Библиотека", "en": "Library"},
    "btn_render": {"ru": "Рендер для сайта", "en": "Site Render"},
    "btn_compare": {"ru": "Сравнение", "en": "Compare"},
    "btn_vpw": {"ru": "Мастер v_/p_/w_", "en": "v_/p_/w_ Wizard"},
    # Menus
    "menu_file": {"ru": "Файл", "en": "File"},
    "menu_edit": {"ru": "Правка", "en": "Edit"},
    "menu_view": {"ru": "Вид", "en": "View"},
    "menu_tools": {"ru": "Инструменты CS 1.6", "en": "CS 1.6 Tools"},
    "menu_server": {"ru": "Сервер и AMXX", "en": "Server & AMXX"},
    "menu_settings": {"ru": "Настройки", "en": "Settings"},
    # Dock titles
    "dock_scene": {"ru": "Модель и Текстуры", "en": "Model & Textures"},
    "dock_inspector": {"ru": "Инструменты", "en": "Tools"},
    "dock_timeline": {"ru": "Анимация", "en": "Timeline"},
    # Tabs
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
}


def set_language(lang: str) -> None:
    global _CURRENT_LANG
    _CURRENT_LANG = "en" if lang.lower().startswith("en") else "ru"


def get_language() -> str:
    return _CURRENT_LANG


def tr(key: str, default: str | None = None) -> str:
    entry = STRINGS.get(key)
    if entry:
        return entry.get(_CURRENT_LANG) or entry.get("ru") or key
    return default if default is not None else key
