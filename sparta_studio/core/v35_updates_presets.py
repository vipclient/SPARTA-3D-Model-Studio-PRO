"""v3.5.0 Feature #9: GitHub Releases Version Update Checker & Shareable Community Presets Gallery (`.s3dpreset`)!

Zero background telemetry: update checks happen ONLY when clicked by the user (reading GitHub's
public `/releases/latest` JSON endpoint). Presets are plain human-readable JSON `.s3dpreset` files
that users on `hlds.run` and GitHub can freely export, import, and share!
"""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any

from sparta_studio.app_info import APP_VERSION, atomic_write_bytes, user_data_dir

GITHUB_REPO = "vipclient/SPARTA-3D-Model-Studio-PRO"
PRESET_FORMAT_VERSION = 1


def _parse_semver(tag: str) -> tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", tag or "0.0.0")[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def check_github_latest_release(
    repo: str = GITHUB_REPO,
    current_version: str = APP_VERSION,
    timeout_sec: float = 6.0,
) -> dict[str, Any]:
    """Query GitHub public Releases API to check whether a newer SPARTA Studio version is available."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"SPARTA-3D-Model-Studio-PRO/{current_version}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        tag = str(data.get("tag_name") or "").strip()
        cur_t = _parse_semver(current_version)
        rem_t = _parse_semver(tag)
        has_update = rem_t > cur_t
        assets = [
            {"name": a.get("name", ""), "size_mb": round(int(a.get("size", 0)) / (1024 * 1024), 2), "url": a.get("browser_download_url", "")}
            for a in (data.get("assets") or [])
        ]
        return {
            "ok": True,
            "current_version": current_version,
            "latest_tag": tag,
            "has_update": has_update,
            "title": str(data.get("name") or tag),
            "html_url": str(data.get("html_url") or f"https://github.com/{repo}/releases/latest"),
            "notes": str(data.get("body") or "")[:3000],
            "assets": assets,
        }
    except Exception as ex:
        return {
            "ok": False,
            "current_version": current_version,
            "latest_tag": "",
            "has_update": False,
            "error": str(ex),
            "html_url": f"https://github.com/{repo}/releases",
        }


# 10 Built-in Starter Community Presets (ready to apply or export as .s3dpreset!)
BUILTIN_COMMUNITY_PRESETS: list[dict[str, Any]] = [
    {
        "id": "plasma_mag_cyan",
        "name": "💧 Живая плазма в обойме (Циан Fullbright)",
        "category": "Живая плазма / Слои",
        "author": "SPARTA",
        "description": "Светящаяся переливающаяся плазма в обойме/колбе оружия (8 кадров SkinFamilies, Fullbright + Masked).",
        "tool_action": "animated_glow",
        "params": {"effect_key": "flowing_liquid", "primary_hex": "#00F0FF", "secondary_hex": "#0066FF", "num_frames": 8, "fps": 8.0, "material_key": "fullbright_masked"},
    },
    {
        "id": "toxic_eyes_glow",
        "name": "☢ Светящиеся глаза / Руны (Токсик Fullbright)",
        "category": "Живая плазма / Слои",
        "author": "SPARTA",
        "description": "Пульсирующие в темноте неоново-зелёные глаза или руны на маске игрока (ZM / VIP).",
        "tool_action": "animated_glow",
        "params": {"effect_key": "plasma_pulse", "primary_hex": "#39FF14", "secondary_hex": "#00D47E", "num_frames": 8, "fps": 6.0, "material_key": "fullbright_masked"},
    },
    {
        "id": "lava_blade_fire",
        "name": "🔥 Огненный клинок / Лава-скин (Fire)",
        "category": "Живая плазма / Слои",
        "author": "SPARTA",
        "description": "Раскалённые прожилки лавы на лезвии ножа или стволе оружия (8 кадров, Fullbright).",
        "tool_action": "animated_glow",
        "params": {"effect_key": "fire_lava", "primary_hex": "#FF4500", "secondary_hex": "#FFE040", "num_frames": 8, "fps": 9.0, "material_key": "fullbright_masked"},
    },
    {
        "id": "vip_rgb_rainbow",
        "name": "🌈 VIP RGB-перелив (Нож / AWP / Перчатки)",
        "category": "Живая плазма / Слои",
        "author": "SPARTA",
        "description": "Плавный 360° перелив радуги для топовых VIP-скинов (12 кадров SkinFamilies).",
        "tool_action": "animated_glow",
        "params": {"effect_key": "rainbow_rgb", "primary_hex": "#FF3B5C", "secondary_hex": "#00F0FF", "num_frames": 12, "fps": 10.0, "material_key": "fullbright_solid"},
    },
    {
        "id": "winter_dust2_full",
        "name": "❄️ Новогодняя зима для карт (.bsp Снег + Холод + Небо)",
        "category": "Карты .bsp",
        "author": "SPARTA",
        "description": "Полное зимнее преображение de_dust2 / de_inferno: снег на земле, морозный свет и env_snow.",
        "tool_action": "bsp_studio",
        "params": {"theme_key": "winter_snow", "strength": 1.0, "also_patch_lightmap": True, "also_add_weather": True, "also_set_sky": True},
    },
    {
        "id": "zombie_night_map",
        "name": "🌙 Ночная карта для Zombie Mod (Лунная ночь + Туман)",
        "category": "Карты .bsp",
        "author": "SPARTA",
        "description": "Затемняет дневную карту в лунную ночь, сохраняя яркие фонари и добавляя атмосферный туман.",
        "tool_action": "bsp_studio",
        "params": {"lightmap_preset": "night_moon", "fog_enabled": True, "expand_spawns_per_team": 16},
    },
    {
        "id": "hd_carbon_weapon",
        "name": "🖤 HD-Ремастер оружия 512px + Карбон",
        "category": "HD-Ремастер текстур",
        "author": "SPARTA",
        "description": "Апскейл старых текстур оружия до 512×512 с карбоновым переплетением и чётким контрастом.",
        "tool_action": "texture_remaster",
        "params": {"target_mode": "auto_512", "denoise": 0.35, "sharpen": 0.75, "material_grain": "carbon", "grain_strength": 0.28},
    },
    {
        "id": "hd_tactical_player",
        "name": "👕 HD-Ремастер игрока 512px + Тактическая ткань Ripstop",
        "category": "HD-Ремастер текстур",
        "author": "SPARTA",
        "description": "Чёткая реставрация камуфляжа и экипировки 2000-х с фактурой армейской ткани Ripstop.",
        "tool_action": "texture_remaster",
        "params": {"target_mode": "auto_512", "denoise": 0.40, "sharpen": 0.65, "material_grain": "fabric_ripstop", "grain_strength": 0.24},
    },
    {
        "id": "vip_plasma_ak_pack",
        "name": "🔫 VIP Plasma AK-47 (Оружие под ключ x1.25 урон)",
        "category": "Оружие и Сервер",
        "author": "SPARTA",
        "description": "Сбалансированный пресет VIP-оружия: обойма 35, запас 120, урон x1.25, HUD циан, флаг t.",
        "tool_action": "weapon_pack",
        "params": {"base_weapon_key": "ak47", "damage_mult": 1.25, "clip_size": 35, "bpammo_size": 120, "hud_tint_hex": "#00F0FF"},
    },
    {
        "id": "pro_fastdl_mirror",
        "name": "🌐 Стандартное FastDL .bz2 зеркало (Linux lowercase)",
        "category": "Оружие и Сервер",
        "author": "SPARTA",
        "description": "Инкрементальное сжатие level-9 .bz2 с авто-проверкой регистра для Nginx/Linux FastDL.",
        "tool_action": "fastdl_manager",
        "params": {"compress_bz2": True, "keep_raw_copy": False, "lowercase_paths": True},
    },
]


def presets_storage_dir() -> Path:
    d = user_data_dir() / "presets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_all_presets() -> list[dict[str, Any]]:
    """Return all built-in presets plus user-imported `.s3dpreset` files from user_data/presets/."""
    out = [dict(p, builtin=True) for p in BUILTIN_COMMUNITY_PRESETS]
    for fp in sorted(presets_storage_dir().glob("*.s3dpreset")):
        try:
            obj = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and obj.get("name"):
                obj["builtin"] = False
                obj["disk_path"] = str(fp)
                out.append(obj)
        except Exception:
            continue
    return out


def export_preset_file(preset: dict[str, Any], out_path: str | Path) -> Path:
    """Save a preset dict as a shareable `.s3dpreset` JSON file."""
    p = Path(out_path).resolve()
    if p.suffix.lower() != ".s3dpreset":
        p = p.with_suffix(".s3dpreset")
    payload = {
        "format": "SPARTA_S3D_PRESET",
        "format_version": PRESET_FORMAT_VERSION,
        "studio_version": APP_VERSION,
        "id": str(preset.get("id") or p.stem),
        "name": str(preset.get("name") or p.stem),
        "category": str(preset.get("category") or "Пользовательские"),
        "author": str(preset.get("author") or "Community"),
        "description": str(preset.get("description") or ""),
        "tool_action": str(preset.get("tool_action") or ""),
        "params": preset.get("params") or {},
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(p, json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"), create_backup=False)
    return p


def import_preset_file(src_path: str | Path) -> dict[str, Any]:
    """Validate & import an external `.s3dpreset` file into user_data/presets/."""
    p = Path(src_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Файл пресета не найден: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != "SPARTA_S3D_PRESET":
        raise ValueError("Файл не является корректным пресетом SPARTA (.s3dpreset).")
    safe_nm = re.sub(r"[^a-zA-Z0-9_\-]", "_", str(data.get("id") or p.stem))[:40] or "custom_preset"
    dst = presets_storage_dir() / f"{safe_nm}.s3dpreset"
    atomic_write_bytes(dst, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"), create_backup=False)
    data["builtin"] = False
    data["disk_path"] = str(dst)
    return data
