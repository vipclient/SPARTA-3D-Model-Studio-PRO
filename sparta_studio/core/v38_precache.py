"""Exact precache budget of a CS 1.6 server for one map: who takes the 512 model and sound slots.

Sources, from certain to likely:
  map      - the world, brush models used by entities, models and sounds of map entities
  game     - what the game library loads on every map
  plugin   - constant arguments of precache_model / precache_sound inside the enabled .amxx files
  array    - paths a plugin keeps in a list and precaches in a loop
  config   - paths and names taken from the config files the plugin opens
A dump made by the bundled measuring plugin replaces the estimate with the real list.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any, Callable

from sparta_studio.core.v38_amxx_reader import read_amxx
from sparta_studio.core.v38_precache_base import BASE_MODELS, BASE_SOUNDS

LIMIT = 511             # 512 entries, the first one is reserved by the engine
MODEL_EXT = (".mdl", ".spr", ".bsp")
SOUND_EXT = (".wav", ".mp3")
SURE = ("map", "game", "plugin", "dump")

_GIBS = {"0": "glass", "1": "wood", "2": "metalplate", "3": "flesh", "4": "cinder", "5": "ceiling", "6": "computer", "7": "glass", "8": "rock"}
_BUST = {"0": ("bustglass", 2), "1": ("bustcrate", 2), "2": ("bustmetal", 2), "3": ("bustflesh", 2), "4": ("bustconcrete", 2),
         "5": ("bustceiling", 0), "6": ("bustmetal", 2), "7": ("bustglass", 2), "8": ("bustconcrete", 2)}
_HIT = {"0": ("glass", (1, 2, 3)), "1": ("wood", (1, 2, 3)), "2": ("metal", (1, 2, 3)), "3": ("flesh", (1, 2, 3, 5, 6, 7)),
        "4": ("concrete", (1, 2, 3)), "6": ("metal", (1, 2, 3)), "7": ("glass", (1, 2, 3)), "8": ("concrete", (1, 2, 3))}
_BUTTONS = {**{str(i): f"buttons/button{i}.wav" for i in range(1, 12)}, "12": "buttons/latchlocked1.wav", "13": "buttons/latchunlocked1.wav",
            "14": "buttons/lightswitch2.wav", **{str(20 + i): f"buttons/lever{i}.wav" for i in range(1, 6)}}
_ENTITY_MODEL = ("env_sprite", "env_glow", "cycler", "cycler_sprite", "cycler_wreckage", "env_laser", "env_beam", "monster_generic", "monster_furniture",
                 "item_generic", "gibshooter", "env_shooter", "env_explosion", "env_model")


def _entities(text: str) -> list[dict[str, str]]:
    return [dict(re.findall(r'"([^"]*)"\s+"([^"]*)"', block)) for block in re.findall(r"\{([^{}]*)\}", text)]


def read_map_entities(bsp: str | Path) -> tuple[list[dict[str, str]], int]:
    """Entities and the number of brush models of a GoldSrc map, without loading textures."""
    with open(bsp, "rb") as fh:
        head = fh.read(4 + 15 * 8)
        if len(head) < 124 or struct.unpack_from("<i", head, 0)[0] != 30:
            raise ValueError(f"{Path(bsp).name}: это не карта CS 1.6.")
        off, size = struct.unpack_from("<2i", head, 4)
        _moff, msize = struct.unpack_from("<2i", head, 4 + 14 * 8)
        fh.seek(off)
        text = fh.read(size).split(b"\0", 1)[0].decode("cp1252", "replace")
    return _entities(text), max(1, msize // 64)


def map_precache(bsp: str | Path, ent_file: str | Path | None = None, rehlds: bool = True) -> dict[str, dict[str, str]]:
    """``{"models": {name: why}, "sounds": {name: why}}`` used by the map itself."""
    ents, brushes = read_map_entities(bsp)
    if ent_file is not None:
        ents = _entities(Path(ent_file).read_text(encoding="cp1252", errors="replace"))
    models: dict[str, str] = {f"maps/{Path(bsp).name}": "сама карта"}
    sounds: dict[str, str] = {}
    if not rehlds:
        models.update({f"*{i}": "часть карты" for i in range(1, brushes)})
    for e in ents:
        cls, model = e.get("classname", ""), e.get("model", "").replace("\\", "/")
        if model.startswith("*"):
            models.setdefault(model, cls)
        elif model.lower().endswith((".mdl", ".spr")) and (cls.startswith(_ENTITY_MODEL) or cls in ("hostage_entity", "monster_scientist")):
            models.setdefault(model, cls)
        if cls in ("hostage_entity", "monster_scientist"):
            models.setdefault("models/hostage.mdl", cls)
            models.setdefault("sprites/smoke.spr", cls)
            sounds.update({f"hostage/hos{i}.wav": cls for i in range(1, 6)})
        elif cls in ("func_breakable", "func_pushable"):
            mat = e.get("material", "0")
            if mat in _GIBS:
                models.setdefault(e.get("gibmodel") or f"models/{_GIBS[mat]}gibs.mdl", cls)
                name, count = _BUST[mat]
                sounds.update({f"debris/{name}{i or ''}.wav": cls for i in (range(1, count + 1) if count else [0])})
                hit, nums = _HIT.get(mat, ("", ()))
                sounds.update({f"debris/{hit}{i}.wav": cls for i in nums})
            if mat == "6":
                sounds.update({"buttons/spark5.wav": cls, "buttons/spark6.wav": cls})
        elif cls in ("func_door", "func_door_rotating", "func_water", "momentary_door"):
            mv, st = e.get("movesnd", "0"), e.get("stopsnd", "0")
            if mv.isdigit() and 1 <= int(mv) <= 10:
                sounds[f"doors/doormove{int(mv)}.wav"] = cls
            if st.isdigit() and 1 <= int(st) <= 8:
                sounds[f"doors/doorstop{int(st)}.wav"] = cls
        elif cls in ("func_button", "func_rot_button", "momentary_rot_button", "button_target"):
            if e.get("sounds") in _BUTTONS:
                sounds[_BUTTONS[e["sounds"]]] = cls
        elif cls == "env_spark":
            sounds.update({f"buttons/spark{i}.wav": cls for i in range(1, 7)})
        elif cls == "ambient_generic" and e.get("message", "").lower().endswith(".wav"):
            sounds[e["message"].replace("\\", "/")] = cls
    return {"models": models, "sounds": sounds}


# ---------------------------------------------------------------------------
# Plugins
# ---------------------------------------------------------------------------

def enabled_plugins(amxx_dir: Path, map_name: str) -> list[dict[str, Any]]:
    """Plugins in load order: plugins.ini, plugins-*.ini and the lists of this map."""
    cfg = amxx_dir / "configs"
    files = [cfg / "plugins.ini", *sorted(cfg.glob("plugins-*.ini"))]
    maps = cfg / "maps"
    if maps.is_dir():
        prefix = map_name.split("_", 1)[0] if "_" in map_name else ""
        files += [maps / f"plugins-{map_name}.ini"] + ([maps / f"plugins-{prefix}.ini"] if prefix else [])
    out, seen = [], set()
    for f in files:
        if not f.is_file():
            continue
        for line in f.read_text(encoding="cp1251", errors="replace").splitlines():
            m = re.match(r"\s*\"?([^\s;\"]+\.amxx)\"?(.*)", line, re.I)
            if not m or line.lstrip().startswith((";", "//")) or re.search(r"\bdisabled\b", m.group(2).split(";")[0]):
                continue
            name = m.group(1)
            if name.lower() not in seen:
                seen.add(name.lower())
                out.append({"name": name, "path": amxx_dir / "plugins" / name, "list": f.name})
    return out


def _tokens(text: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        line = re.split(r"(?:^|\s)(?:;|//)", line, maxsplit=1)[0]
        if line.lstrip().startswith("#"):
            continue
        line = line.replace("\\/", "/")          # JSON escapes slashes
        out.update(t.replace("\\", "/") for t in re.split(r"[\s\"'=,|{}()\[\]:]+", line) if t)
    return out


class _Disk:
    """Case-exact file list of models/, sprites/ and sound/ of the mod and of the valve folder next to it."""

    def __init__(self, root: Path) -> None:
        self.files: set[str] = set()
        self.sounds: set[str] = set()
        for base in (root, root.parent / "valve"):
            for d in ("models", "sprites"):
                if (base / d).is_dir():
                    self.files.update(p.relative_to(base).as_posix() for p in (base / d).rglob("*") if p.suffix.lower() in (".mdl", ".spr"))
            if (base / "sound").is_dir():
                self.sounds.update(p.relative_to(base / "sound").as_posix() for p in (base / "sound").rglob("*") if p.suffix.lower() in SOUND_EXT)

    def by_mask(self, mask: str, words: set[str], sounds: bool = False) -> set[str]:
        parts = re.split(r"(%[0-9.]*[a-z])", mask)
        if len(parts) < 2:
            return set()
        rx = "".join({"d": r"(\d+)", "i": r"(\d+)", "c": r"([a-z])"}.get(p[-1], r"([^/]+)") if p.startswith("%") else re.escape(p) for p in parts)
        comp, out = re.compile(rx + r"\Z"), set()
        for f in self.sounds if sounds else self.files:
            m = comp.match(f)
            if m and all(len(g) == 1 or g.isdigit() or g in words for g in m.groups()):
                out.add(f)
        return out


def plugin_precache(plugin: dict[str, Any], disk: _Disk, configs: dict[str, list[Path]], map_name: str) -> dict[str, Any]:
    """Models and sounds of one plugin: ``{"models": {name: source}, "sounds": {...}, "open": reason or ""}``."""
    try:
        info = read_amxx(plugin["path"])
    except FileNotFoundError:
        return {"models": {}, "sounds": {}, "open": "файл плагина не найден", "missing": True}
    except (ValueError, struct.error, IndexError, OSError) as exc:
        return {"models": {}, "sounds": {}, "open": str(exc)}
    models: dict[str, str] = {}
    sounds: dict[str, str] = {}
    texts = {s.replace("\\", "/").strip() for s in info["strings"].values()}
    generic = {a.replace("\\", "/") for n, a in info["calls"] if n == "precache_generic" and a}
    loose = {"model": False, "sound": False}
    for native, arg in info["calls"]:
        arg = arg.replace("\\", "/")
        if native == "precache_model":
            if arg and "%" not in arg:
                models[arg] = "plugin"
            else:
                loose["model"] = True
        elif native == "precache_sound":
            if arg and "%" not in arg:
                sounds[arg] = "plugin"
            else:
                loose["sound"] = True
    if "engfunc" in info["natives"] and not loose["model"]:
        # engfunc(EngFunc_PrecacheModel, ...) passes its arguments by reference
        loose["model"] = any(t.lower().endswith((".mdl", ".spr")) for t in texts) and "precache_model" not in info["natives"] and "register_forward" not in info["natives"]
    if not (loose["model"] or loose["sound"]):
        return {"models": models, "sounds": sounds, "open": ""}

    words, opened, per_map = set(), set(), False
    stem = Path(plugin["name"]).stem.lower()
    for t in texts:
        m = re.search(r"([^/\s\"%]*(?:%s)?[^/\s\"%]*\.(?:ini|cfg|txt|json))\b", t, re.I)
        if m and not t.lower().startswith("sprites/"):
            by_map = configs.get(m.group(1).replace("%s", map_name).lower(), []) if "%s" in m.group(1) else []
            per_map = per_map or bool(by_map) or "maps/" in t and "%s" in t
            opened.update(by_map, configs.get(m.group(1).replace("%s", stem).lower(), []))
    for base in (f"{stem}.ini", f"{stem}.cfg", f"{stem}.json"):
        opened.update(configs.get(base, []))
    for f in opened:
        words |= _tokens(f.read_text(encoding="utf-8", errors="replace"))
    all_words = words | texts

    def add(store: dict[str, str], known: set[str], prefix: str, found: set[str], source: str) -> None:
        for w in found:
            name = w if w in known else prefix + w if prefix and prefix + w in known else ""
            if name:
                store.setdefault(name, source)

    if loose["model"]:
        ext = (".mdl", ".spr")
        add(models, disk.files, "models/", {t for t in texts - generic if t.lower().endswith(ext) and "%" not in t}, "array")
        add(models, disk.files, "models/", {t for t in words if t.lower().endswith(ext)}, "config")
        for mask in texts:
            if "%" in mask and mask.lower().endswith(ext):
                for f in disk.by_mask(mask, all_words):
                    models.setdefault(f, "config")
    if loose["sound"]:
        add(sounds, disk.sounds, "", {t[6:] if t.startswith("sound/") else t for t in texts if t.lower().endswith(SOUND_EXT) and "%" not in t}, "array")
        add(sounds, disk.sounds, "", {t[6:] if t.startswith("sound/") else t for t in words if t.lower().endswith(SOUND_EXT)}, "config")
        for mask in texts:
            if "%" in mask and mask.lower().endswith(SOUND_EXT):
                for f in disk.by_mask(mask, all_words, sounds=True):
                    sounds.setdefault(f, "config")
    empty = loose["model"] and not any(s != "plugin" for s in models.values())
    return {"models": models, "sounds": sounds, "open": "имена моделей приходят из другого плагина или из базы" if empty else "",
            "configs": sorted(f.name for f in opened), "per_map": per_map}


# ---------------------------------------------------------------------------
# Whole server
# ---------------------------------------------------------------------------

def parse_dump(path: str | Path) -> dict[str, Any]:
    """Read the file written by the measuring plugin."""
    lines = Path(path).read_text(encoding="cp1251", errors="replace").splitlines()
    if not lines or not lines[0].startswith("SPARTA_PRECACHE"):
        raise ValueError("Это не файл замера SPARTA. Он лежит в addons/amxmodx/data/sparta_precache/.")
    if lines[-1].strip() != "END":
        raise ValueError("Файл замера записан не до конца. Скопируйте его с сервера ещё раз.")
    out: dict[str, Any] = {"map": lines[0].split()[-1], "models": {}, "sounds": {}, "plugins": {}}
    for ln in lines[1:-1]:
        kind, num, text = (ln.split(" ", 2) + ["", ""])[:3]
        if kind in ("M", "S") and num.lstrip("-").isdigit():
            out["models" if kind == "M" else "sounds"].setdefault(text.replace("\\", "/"), int(num))
        elif kind == "P":
            out["plugins"][text] = num
    return out


def _cvar_on(root: Path, name: str) -> bool:
    for f in ("server.cfg", "game.cfg"):
        p = root / f
        if p.is_file():
            hits = re.findall(rf"^\s*{name}\s+\"?([0-9.]+)", p.read_text(encoding="cp1251", errors="replace"), re.M)
            if hits:
                return float(hits[-1]) > 0
    return False


def unprecacher_rules(root: Path, map_name: str) -> dict[str, tuple[str, str]]:
    """``{path: (flags, replacement)}`` of the Unprecacher module for this map; empty when the module is not loaded."""
    base = root / "addons" / "unprecacher"
    mm = root / "addons" / "metamod" / "plugins.ini"
    if not (base / "list.ini").is_file() or not mm.is_file():
        return {}
    if not re.search(r"^\s*(?:linux|win32)\s+\S*unprecacher", mm.read_text(encoding="cp1251", errors="replace"), re.M | re.I):
        return {}

    def load(first: Path, folder: Path) -> dict[str, tuple[str, str]]:
        files = [first]
        if folder.is_dir():
            files += [f for f in sorted(folder.glob("prefix-*.ini")) if map_name.lower().startswith(f.stem[7:].lower())] + [folder / f"{map_name}.ini"]
        out = {}
        for f in files:
            if f.is_file():
                for line in f.read_text(encoding="cp1251", errors="replace").splitlines():
                    parts = line.split("//", 1)[0].split()
                    if parts and not parts[0].startswith((";", "#")):
                        out[parts[0].replace("\\", "/")] = (parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else "")
        return out

    rules = load(base / "list.ini", base / "maps")
    for name in load(base / "whitelist.ini", base / "whitelist_maps"):
        rules.pop(name, None)
    return rules


def analyze_precache(
    cstrike_dir: str | Path,
    map_name: str,
    dump: str | Path | None = None,
    rehlds: bool = True,
    cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Slot usage for one map. ``cache`` keeps the parsed plugins between maps."""
    root = Path(cstrike_dir).resolve()
    bsp = root / "maps" / f"{map_name}.bsp"
    if not bsp.is_file():
        raise FileNotFoundError(f"Карта {map_name}.bsp не найдена в папке maps.")
    cache = {} if cache is None else cache
    amxx = root / "addons" / "amxmodx"
    if "disk" not in cache:
        cache["disk"] = _Disk(root)
    disk: _Disk = cache["disk"]
    if "configs" not in cache:
        idx: dict[str, list[Path]] = {}
        if (amxx / "configs").is_dir():
            for p in (amxx / "configs").rglob("*"):
                if p.suffix.lower() in (".ini", ".cfg", ".txt", ".json") and p.is_file() and p.stat().st_size < 2_000_000 and not p.name.lower().startswith("plugins"):
                    idx.setdefault(p.name.lower(), []).append(p)
        cache["configs"] = idx

    ent = bsp.with_suffix(".ent")
    rows: dict[str, dict[str, dict[str, Any]]] = {"models": {}, "sounds": {}}

    def put(kind: str, name: str, owner: str, source: str) -> None:
        r = rows[kind].setdefault(name, {"name": name, "owners": [], "source": source})
        if owner not in r["owners"]:
            r["owners"].append(owner)

    use_ent = ent if ent.is_file() and _cvar_on(root, "sv_use_entity_file") else None
    own = map_precache(bsp, use_ent, rehlds)
    for kind in rows:
        for n in own[kind]:
            put(kind, n, "Карта", "map")
    for n in BASE_MODELS:
        put("models", n, "Игра", "game")
    for n in BASE_SOUNDS:
        put("sounds", n, "Игра", "game")

    plugins, notes = [], []
    measured = parse_dump(dump) if dump else None
    if measured and measured["map"].lower() != map_name.lower():
        raise ValueError(f"Замер сделан на карте {measured['map']}, а выбрана {map_name}.")
    for pl in enabled_plugins(amxx, map_name) if amxx.is_dir() else []:
        res = cache.setdefault("plugins", {}).get(pl["name"])
        if res is None:
            res = plugin_precache(pl, disk, cache["configs"], map_name)
            if not res.get("per_map"):
                cache["plugins"][pl["name"]] = res
        for kind in rows:
            for n, src in res[kind].items():
                put(kind, n, pl["name"], src)
        plugins.append({"name": pl["name"], "models": len(res["models"]), "sounds": len(res["sounds"]), "open": res["open"]})
        if res["open"]:
            notes.append(f"{pl['name']}: {res['open']}")

    removed = 0
    if not measured:
        for name, (flags, other) in unprecacher_rules(root, map_name).items():
            kind = "sounds" if name.lower().endswith(SOUND_EXT) else "models"
            if name in rows[kind] and (not flags or ("b" if kind == "sounds" else "c") in flags):
                row = rows[kind].pop(name)
                removed += 1
                if other:
                    put(kind, other, row["owners"][0], row["source"])

    if measured:
        # The dump is the truth: keep owners from the analysis, drop what was not loaded, add what was missed
        for kind, extra in (("models", {n for n in rows["models"] if n.startswith(("*", "maps/"))}), ("sounds", set())):
            real = {}
            for n in measured[kind]:
                r = rows[kind].get(n)
                real[n] = {**r, "source": "dump"} if r else {"name": n, "owners": ["Плагин не определён"], "source": "dump"}
            for n in extra:
                real[n] = rows[kind][n]
            rows[kind] = real
        first = min(measured["models"].values(), default=2)
        for i in range(2, first):
            put("models", f"(модуль Metamod, место {i})", "Модули Metamod", "dump")

    for kind in rows:
        folded: dict[str, list[str]] = {}
        for n, r in rows[kind].items():
            folded.setdefault(n.lower(), []).append(n)
            if n.startswith(("*", "maps/", "(")) or r["owners"] == ["Игра"]:
                r["missing"] = False
            else:
                r["missing"] = "Игра" not in r["owners"] and n not in (disk.files if kind == "models" else disk.sounds)
        for names in folded.values():
            if len(names) > 1:
                notes.append("Одно и то же имя в разном регистре занимает лишнее место: " + ", ".join(names))

    def total(kind: str) -> dict[str, Any]:
        rs = list(rows[kind].values())
        by: dict[str, int] = {}
        for r in rs:
            by[r["owners"][0]] = by.get(r["owners"][0], 0) + 1
        return {"used": len(rs), "sure": sum(r["source"] in SURE for r in rs), "limit": LIMIT, "free": LIMIT - len(rs),
                "by_owner": sorted(by.items(), key=lambda x: -x[1])}

    return {
        "map": map_name, "root": str(root), "measured": bool(measured),
        "models": total("models"), "sounds": total("sounds"),
        "rows": {k: sorted(v.values(), key=lambda r: (r["owners"][0].lower(), r["name"].lower())) for k, v in rows.items()},
        "plugins": sorted(plugins, key=lambda p: -p["models"]), "notes": notes, "unprecached": removed,
        "missing": [r["name"] for k in rows for r in rows[k].values() if r["missing"]],
    }


def scan_all_maps(
    cstrike_dir: str | Path, rehlds: bool = True, progress_cb: Callable[[int, int, str], None] | None = None, cancel_event=None,
    cache: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Usage on every map of the server, the most crowded first."""
    root = Path(cstrike_dir)
    maps = sorted((root / "maps").glob("*.bsp"))
    if not maps:
        raise FileNotFoundError("В папке maps нет карт .bsp. Выберите папку cstrike целиком.")
    cache = {} if cache is None else cache
    out = []
    for i, bsp in enumerate(maps):
        if cancel_event is not None and cancel_event.is_set():
            break
        if progress_cb is not None:
            progress_cb(i, len(maps), bsp.stem)
        try:
            r = analyze_precache(root, bsp.stem, rehlds=rehlds, cache=cache)
            out.append({"map": bsp.stem, "models": r["models"]["used"], "sounds": r["sounds"]["used"], "error": "",
                        "map_models": sum(1 for x in r["rows"]["models"] if x["owners"][0] == "Карта")})
        except (ValueError, OSError, struct.error) as exc:
            out.append({"map": bsp.stem, "models": 0, "sounds": 0, "map_models": 0, "error": str(exc)})
    out.sort(key=lambda r: -max(r["models"], r["sounds"]))
    return out


# ---------------------------------------------------------------------------
# Advice
# ---------------------------------------------------------------------------

def _skeleton(path: Path) -> tuple[str, ...] | None:
    with open(path, "rb") as fh:
        head = fh.read(244)
        if len(head) < 244 or head[:4] != b"IDST":
            return None
        count, at = struct.unpack_from("<2i", head, 140)
        if not 0 < count <= 128:
            return None
        fh.seek(at)
        raw = fh.read(count * 112)
    return tuple(raw[i * 112 : i * 112 + 32].split(b"\0", 1)[0].decode("latin-1").lower() for i in range(len(raw) // 112))


def merge_advice(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Groups of plugin models with the same skeleton that can live in one file as bodygroups."""
    root = Path(report["root"])
    groups: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for r in report["rows"]["models"]:
        name = r["name"]
        if not name.lower().endswith(".mdl") or r["owners"][0] in ("Карта", "Игра") or r["missing"]:
            continue
        base = name.rsplit("/", 1)[-1].lower()
        if base.startswith("v_"):
            continue            # first-person models: the client predicts them and ignores the submodel chosen by the server
        kind = "player" if name.lower().startswith("models/player/") else "world" if base.startswith("w_") else "hand" if base.startswith("p_") else "prop"
        try:
            bones = _skeleton(root / name)
        except OSError:
            continue
        if bones:
            groups.setdefault((kind, bones if kind in ("player", "hand") else ("*",) if kind == "world" and len(bones) == 1 else bones), []).append(name)
    titles = {
        "player": ("Модели игроков", "Соберите в один файл командой «Объединить модели», плагин выбирает скин через pev_body."),
        "world": ("Модели на земле (w_)", "Один .mdl с подмоделями, плагин ставит нужную через pev_body."),
        "hand": ("Модели в руках (p_)", "Один файл возможен, если оружие показывает отдельный объект, прикреплённый к игроку."),
        "prop": ("Предметы и украшения", "Один .mdl с подмоделями. Для шапок и крыльев есть команда «Пак шапок»."),
    }
    out = [
        {"kind": kind, "title": titles[kind][0], "how": titles[kind][1], "models": sorted(names), "saves": len(names) - 1}
        for (kind, _bones), names in groups.items() if len(names) > 1
    ]
    return sorted(out, key=lambda g: -g["saves"])
