"""Half-Life 1 (valve/) & Counter-Strike 1.6 (cstrike/) GoldSrc environment & model profile detector (v3.6.0)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sparta_studio.app_info import COMPATIBILITY_PROFILES, discover_tools
from sparta_studio.core.mdl_v10 import MdlModel, parse_mdl

HL1_KNOWN_NPCS_AND_PLAYERS: frozenset[str] = frozenset({
    "barney", "scientist", "gman", "gordon", "gina", "helmet", "robo", "hgrunt", "agrunt",
    "headcrab", "zombie", "bullsquid", "houndeye", "islave", "vortigaunt", "barnacle",
    "ichthyosaur", "garg", "nihilanth", "apache", "osprey", "tentacle", "snark",
    "hassassin", "controller", "big_mom", "turret", "miniturret", "sentry", "leech",
    "hornet", "gonarch", "otis", "rosenberg", "loader", "roach", "rat", "boid",
    "aflock", "kingpin", "baby_voltigore", "voltigore", "pit_drone", "shocktrooper",
    "player", "holo", "doctor", "construction", "massn", "drill", "recruit",
})

HL1_WEAPON_STEMS: frozenset[str] = frozenset({
    "crowbar", "9mmhandgun", "9mmar", "357", "shotgun", "crossbow", "rpg",
    "gauss", "egon", "hgun", "tripmine", "satchel", "squeak", "grenade",
    "pipe_wrench", "spore_launcher", "displacer", "penguin", "shock",
})

CS16_PLAYER_STEMS: frozenset[str] = frozenset({
    "arctic", "gign", "gsg9", "guerilla", "leet", "sas", "terror", "urban", "vip", "militia", "spetsnaz",
})

CS16_WEAPON_STEMS: frozenset[str] = frozenset({
    "ak47", "m4a1", "awp", "deagle", "usp", "glock18", "famas", "galil", "mp5",
    "p90", "ump45", "mac10", "tmp", "aug", "sg552", "sg550", "g3sg1", "scout",
    "m3", "xm1014", "m249", "p228", "fiveseven", "elite", "hegrenade", "flashbang",
    "smokegrenade", "c4", "knife", "shield",
})


def _path_mod_hint(path: str | Path) -> str | None:
    parts = [p.lower() for p in Path(path).resolve().parts]
    for p in reversed(parts):
        if p in ("valve", "valve_hd", "valve_addon", "gearbox", "bshift", "ag", "agmini"):
            return "hl1_valve"
        if p in ("cstrike", "cstrike_hd", "cstrike_downloads", "cstrike_russian", "czero"):
            return "steam_cs16"
    return None


def resolve_profile_for_path(path: str | Path, fallback: str = "steam_cs16") -> str:
    """Choose the best GoldSrc compatibility profile ('hl1_valve' vs 'steam_cs16') for a file path."""
    hint = _path_mod_hint(path)
    if hint:
        return hint
    stem = Path(path).stem.lower()
    base = stem[2:] if stem.startswith(("v_", "p_", "w_")) else stem
    if stem in HL1_KNOWN_NPCS_AND_PLAYERS or base in HL1_WEAPON_STEMS:
        return "hl1_valve"
    if stem in CS16_PLAYER_STEMS or base in CS16_WEAPON_STEMS:
        return "steam_cs16"
    return fallback if fallback in COMPATIBILITY_PROFILES else "steam_cs16"


def classify_goldsrc_model(mdl_or_path: MdlModel | str | Path) -> dict[str, Any]:
    """Classify a GoldSrc v10 MDL across Counter-Strike 1.6 (cstrike/) and Half-Life 1 (valve/)."""
    mdl = parse_mdl(mdl_or_path, decode_animations=False) if not isinstance(mdl_or_path, MdlModel) else mdl_or_path
    stem = mdl.path.stem.lower()
    base = stem[2:] if stem.startswith(("v_", "p_", "w_")) else stem
    path_hint = _path_mod_hint(mdl.path)
    bone_names_low = [b.name.lower() for b in mdl.bones]
    seq_names_low = [s.label.lower() for s in mdl.sequences]
    has_bip01 = any("bip01" in bn for bn in bone_names_low)
    has_hl1_mouth = any(any(c == 4 for c in b.bonecontroller) for b in mdl.bones)  # HL1 mouth controller = 4
    has_hl1_npc_seq = any(any(k in sn for k in ("barnacle", "headcrab", "cower", "fear", "dieforward", "scientist", "barney", "draw", "holster")) for sn in seq_names_low)
    has_cs16_anim = any(sn in ("ref_aim_ak47", "crouch_aim_ak47", "ref_aim_c4", "ref_aim_shieldgun", "gut_flinch", "head_flinch") for sn in seq_names_low)

    reasons: list[str] = []
    if path_hint == "hl1_valve":
        reasons.append("Расположена в каталоге Half-Life 1 (valve/)")
    elif path_hint == "steam_cs16":
        reasons.append("Расположена в каталоге CS 1.6 (cstrike/)")

    if stem in HL1_KNOWN_NPCS_AND_PLAYERS:
        reasons.append(f"Известная модель Half-Life 1: {stem}.mdl")
    if base in HL1_WEAPON_STEMS:
        reasons.append(f"Оружие Half-Life 1: {stem}.mdl")
    if has_hl1_mouth:
        reasons.append("Присутствует HL1 контроллер мимики (mouth controller #4)")
    if has_cs16_anim:
        reasons.append("Скелет/анимации игрока CS 1.6 (ref_aim_ak47/c4)")
    if stem in CS16_PLAYER_STEMS or base in CS16_WEAPON_STEMS:
        reasons.append(f"Известное имя модели CS 1.6: {stem}.mdl")

    # Determine game & recommended profile
    if path_hint == "hl1_valve":
        game = "hl1_valve"
    elif path_hint == "steam_cs16":
        game = "cs16_cstrike"
    elif has_cs16_anim or stem in CS16_PLAYER_STEMS or base in CS16_WEAPON_STEMS:
        game = "cs16_cstrike"
    elif stem in HL1_KNOWN_NPCS_AND_PLAYERS or base in HL1_WEAPON_STEMS or (has_hl1_mouth and not has_cs16_anim):
        game = "hl1_valve"
    else:
        game = "goldsrc_shared"

    recommended_profile = "hl1_valve" if game == "hl1_valve" else "steam_cs16"

    # Determine detailed role
    path_parts_low = [p.lower() for p in mdl.path.resolve().parts]
    in_player_dir = "player" in path_parts_low and "models" in path_parts_low
    if stem.startswith("v_"):
        role_key = "viewmodel"
        role_ru = "Оружие от 1-го лица (v_*)"
    elif stem.startswith("p_"):
        role_key = "playermodel_weapon"
        role_ru = "Оружие в руках (p_*)"
    elif stem.startswith("w_"):
        role_key = "worldmodel"
        role_ru = "Мировая модель / предмет (w_*)"
    elif in_player_dir or (stem in ("player", "gordon", "gina", "helmet", "robo") and has_bip01):
        role_key = "player"
        role_ru = "Модель игрока (Half-Life 1)" if game == "hl1_valve" else "Модель игрока (CS 1.6)"
    elif game == "hl1_valve" and (stem in HL1_KNOWN_NPCS_AND_PLAYERS or has_hl1_mouth or has_hl1_npc_seq):
        role_key = "hl1_npc_monster"
        role_ru = "NPC / монстр Half-Life 1"
    elif len(mdl.hitboxes) >= 15 and has_bip01:
        role_key = "player"
        role_ru = "Модель игрока (Half-Life 1)" if game == "hl1_valve" else "Модель игрока (CS 1.6)"
    else:
        role_key = "prop_entity"
        role_ru = "Объект / сущность GoldSrc"

    if not reasons:
        reasons.append("Универсальная модель GoldSrc StudioMDL v10 (IDST) — совместима с CS 1.6 и Half-Life 1")

    return {
        "file": str(mdl.path),
        "name": mdl.path.name,
        "game": game,
        "recommended_profile": recommended_profile,
        "recommended_profile_name": COMPATIBILITY_PROFILES[recommended_profile]["name_ru"],
        "role_key": role_key,
        "role_ru": role_ru,
        "is_hl1": game == "hl1_valve",
        "is_cs16": game == "cs16_cstrike",
        "has_bip01": has_bip01,
        "has_hl1_mouth_controller": has_hl1_mouth,
        "has_t_mdl": mdl.t_mdl_path is not None,
        "bones": len(mdl.bones),
        "hitboxes": len(mdl.hitboxes),
        "sequences": len(mdl.sequences),
        "textures": len(mdl.textures),
        "triangles": mdl.total_triangles(),
        "vertices": mdl.total_vertices(),
        "reasons": reasons,
    }


def _count_assets_quick(mod_dir: Path) -> dict[str, Any]:
    def _cnt(sub: str, pattern: str) -> int:
        d = mod_dir / sub
        if not d.is_dir():
            return 0
        try:
            return sum(1 for _ in d.rglob(pattern))
        except OSError:
            return 0

    return {
        "path": str(mod_dir),
        "exists": mod_dir.is_dir(),
        "mdl_count": _cnt("models", "*.mdl"),
        "bsp_count": _cnt("maps", "*.bsp"),
        "spr_count": _cnt("sprites", "*.spr"),
        "wad_count": sum(1 for _ in mod_dir.glob("*.wad")) if mod_dir.is_dir() else 0,
    }


def detect_goldsrc_installations(extra_root: str | Path | None = None) -> dict[str, Any]:
    """Discover local Steam Half-Life 1 (valve/) & Counter-Strike 1.6 (cstrike/) directories and asset counts."""
    tools = discover_tools()
    roots: list[Path] = []
    if extra_root:
        p = Path(extra_root)
        if p.is_dir():
            roots.append(p.resolve())
    if tools.get("cs16_exe"):
        roots.append(Path(tools["cs16_exe"]).resolve().parent)

    mods: dict[str, dict[str, Any]] = {}
    seen_dirs: set[str] = set()
    for r in roots:
        for mod_name in ("cstrike", "valve", "czero", "valve_hd", "cstrike_hd"):
            md = r / mod_name
            key = str(md.resolve()).lower() if md.is_dir() else ""
            if md.is_dir() and key not in seen_dirs:
                seen_dirs.add(key)
                mods[mod_name] = _count_assets_quick(md)
        # If user passed a mod folder directly (e.g. .../valve or .../cstrike)
        low_name = r.name.lower()
        if low_name in ("cstrike", "valve", "czero", "valve_hd", "cstrike_hd") and low_name not in mods:
            mods[low_name] = _count_assets_quick(r)

    return {
        "hl_exe": tools.get("cs16_exe"),
        "studiomdl": tools.get("studiomdl"),
        "mdldec": tools.get("mdldec"),
        "detected_mods": mods,
        "has_cs16": "cstrike" in mods,
        "has_hl1": "valve" in mods,
        "profiles": {
            k: {
                "name_ru": v["name_ru"],
                "max_verts_per_submodel": v["max_verts_per_submodel"],
                "max_tris_per_submodel": v["max_tris_per_submodel"],
                "max_textures": v["max_textures"],
                "max_hitboxes": v["max_hitboxes"],
            }
            for k, v in COMPATIBILITY_PROFILES.items()
        },
    }
