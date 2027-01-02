"""v3.5.0 Feature #9: GitHub Releases Version Update Checker & Shareable Community Presets Gallery (`.s3dpreset`)!

Zero background telemetry: update checks happen ONLY when clicked by the user (reading GitHub's
public `/releases/latest` JSON endpoint). Presets are plain human-readable JSON `.s3dpreset` files
that users on `hlds.run` and GitHub can freely export, import, and share!
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from sparta_studio.app_info import APP_VERSION, atomic_write_bytes, user_data_dir

GITHUB_REPO = "vipclient/SPARTA-3D-Model-Studio-PRO"
PRESET_FORMAT_VERSION = 1


def _build_tls_contexts() -> list[ssl.SSLContext]:
    """Build strict TLS verification contexts resilient against OpenSSL 1.1.1 + legacy Windows CA stores.

    On Windows 7/10, OpenSSL 1.1.1w (Python 3.8) using only the Windows CA store can fail on
    Let's Encrypt / Sectigo chains with `certificate has expired (_ssl.c:1149)` due to stale
    cross-signed roots (e.g. DST Root CA X3). Preferring Mozilla's fresh `certifi` bundle with
    VERIFY_X509_TRUSTED_FIRST fixes this while keeping full certificate verification, and falling
    back to the OS trust store preserves custom corporate/proxy root CAs.
    """
    trusted_first = getattr(ssl, "VERIFY_X509_TRUSTED_FIRST", 0)
    contexts: list[ssl.SSLContext] = []
    try:
        import certifi

        cafile = certifi.where()
        if cafile and Path(cafile).is_file():
            ctx_certifi = ssl.create_default_context(cafile=cafile)
            ctx_certifi.verify_flags |= trusted_first
            contexts.append(ctx_certifi)
    except Exception:
        pass

    ctx_sys = ssl.create_default_context()
    ctx_sys.verify_flags |= trusted_first
    contexts.append(ctx_sys)
    return contexts


def urlopen_tls(req: urllib.request.Request | str, timeout: float = 6.0):
    """Open an HTTP/HTTPS URL using strict TLS verification (certifi first, then OS CA store).

    Rejects non-HTTP(S) schemes and installs an HTTPSHandler on the opener so HTTP -> HTTPS
    redirects also use the strict certifi/VERIFY_X509_TRUSTED_FIRST context.
    """
    url_str = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    if not url_str.lower().startswith(("http://", "https://")):
        raise ValueError(f"Неподдерживаемая схема URL (разрешены только http/https): {url_str}")

    last_ssl_err: Exception | None = None
    for ctx in _build_tls_contexts():
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
        try:
            return opener.open(req, timeout=timeout)
        except urllib.error.URLError as ue:
            if isinstance(ue.reason, ssl.SSLError):
                last_ssl_err = ue
                continue
            raise
        except ssl.SSLError as se:
            last_ssl_err = se
            continue
    assert last_ssl_err is not None
    raise last_ssl_err


def _safe_github_release_url(url: str, repo: str = GITHUB_REPO) -> str:
    fallback = f"https://github.com/{repo}/releases"
    s = str(url or "").strip()
    if s.startswith(f"https://github.com/{repo}/"):
        return s
    return fallback


def _parse_semver(tag: str) -> tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", tag or "0.0.0")[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def _format_published_at(raw_iso: str) -> str:
    s = str(raw_iso or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", s)
    if m:
        return f"{m.group(1)} {m.group(2)} UTC"
    return s


def _fallback_check_release_via_web_redirect(
    repo: str,
    current_version: str,
    timeout_sec: float,
) -> dict[str, Any] | None:
    """Fallback when GitHub REST API hits unauthenticated HTTP 403 rate-limit (shared IP/VPN).

    Follows https://github.com/<repo>/releases/latest redirect to .../releases/tag/<tag>.
    """
    web_url = f"https://github.com/{repo}/releases/latest"
    req = urllib.request.Request(
        web_url,
        method="HEAD",
        headers={"User-Agent": f"SPARTA-3D-Model-Studio-PRO/{current_version}"},
    )
    try:
        with urlopen_tls(req, timeout=timeout_sec) as resp:
            final_url = str(resp.geturl() or "")
        m = re.search(r"/releases/tag/([^/?#]+)", final_url)
        if not m:
            return None
        tag = m.group(1).strip()
        cur_t = _parse_semver(current_version)
        rem_t = _parse_semver(tag)
        note = "Получено через веб-редирект GitHub (лимит REST API временно исчерпан для вашего IP — полный список изменений доступен по кнопке «Открыть страницу релизов GitHub»)."
        return {
            "ok": True,
            "source": "github_web_redirect",
            "current_version": current_version,
            "latest_tag": tag,
            "has_update": rem_t > cur_t,
            "title": f"SPARTA 3D Model Studio PRO {tag}",
            "published_at": "",
            "html_url": _safe_github_release_url(final_url, repo),
            "body": note,
            "notes": note,
            "assets": [],
        }
    except Exception:
        return None


def check_github_latest_release(
    repo: str = GITHUB_REPO,
    current_version: str = APP_VERSION,
    timeout_sec: float = 8.0,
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
        with urlopen_tls(req, timeout=timeout_sec) as resp:
            raw_bytes = resp.read(2 * 1024 * 1024)  # hard 2 MB safety cap
            data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        tag = str(data.get("tag_name") or "").strip()
        cur_t = _parse_semver(current_version)
        rem_t = _parse_semver(tag)
        has_update = rem_t > cur_t
        assets = [
            {
                "name": str(a.get("name") or ""),
                "size_mb": round(int(a.get("size", 0)) / (1024 * 1024), 2),
                "url": _safe_github_release_url(str(a.get("browser_download_url") or ""), repo),
            }
            for a in (data.get("assets") or [])
        ]
        body_text = str(data.get("body") or "")[:8000]
        pub_at = _format_published_at(str(data.get("published_at") or data.get("created_at") or ""))
        return {
            "ok": True,
            "source": "github_api",
            "current_version": current_version,
            "latest_tag": tag,
            "has_update": has_update,
            "title": str(data.get("name") or tag),
            "published_at": pub_at,
            "html_url": _safe_github_release_url(str(data.get("html_url") or ""), repo),
            "body": body_text,
            "notes": body_text[:3000],
            "assets": assets,
        }
    except urllib.error.HTTPError as he:
        if he.code in (403, 429):
            fb = _fallback_check_release_via_web_redirect(repo, current_version, timeout_sec)
            if fb is not None:
                return fb
        err_msg = f"HTTP {he.code}: {he.reason}"
        if he.code in (403, 429):
            err_msg += " (превышен часовой лимит GitHub API для вашего IP — откройте страницу релизов в браузере)"
        return {
            "ok": False,
            "current_version": current_version,
            "latest_tag": "",
            "has_update": False,
            "error": err_msg,
            "html_url": f"https://github.com/{repo}/releases",
        }
    except Exception as ex:
        err_msg = str(ex)
        if "CERTIFICATE_VERIFY_FAILED" in err_msg or "certificate has expired" in err_msg.lower():
            err_msg += " (Проверьте системную дату/время ПК и HTTPS-прокси/антивирус)"
        return {
            "ok": False,
            "current_version": current_version,
            "latest_tag": "",
            "has_update": False,
            "error": err_msg,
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
