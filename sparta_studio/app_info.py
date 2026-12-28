"""Application metadata, runtime paths (source & frozen x64 EXE), tool discovery, and atomic I/O."""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

APP_NAME = "SPARTA 3D Model Studio PRO"
APP_VERSION = "3.9.0"
APP_AUTHOR = "SPARTA"
APP_PROJECT = "CS-SPARTA.COM"
APP_ORG = "SPARTA"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root_dir() -> Path:
    """Directory containing the executable (when frozen) or project root (when running from source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_resource_dir() -> Path:
    """Directory containing bundled read-only data (PyInstaller _MEIPASS or project root)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return app_root_dir()


def user_data_dir() -> Path:
    """Writable app data directory (portable mode if sibling 'portable.flag' exists, else AppData)."""
    root = app_root_dir()
    if (root / "portable.flag").exists() or not is_frozen():
        d = root / "user_data"
    else:
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        d = base / "SPARTA_3D_Model_Studio_PRO"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sessions_dir() -> Path:
    d = user_data_dir() / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def autosave_dir() -> Path:
    d = user_data_dir() / "autosave"
    d.mkdir(parents=True, exist_ok=True)
    return d


def backups_dir() -> Path:
    d = user_data_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def error_log_path() -> Path:
    return user_data_dir() / "studio_error.log"


def _find_first(candidates: list[Path]) -> Path | None:
    for p in candidates:
        try:
            if p and p.is_file():
                return p.resolve()
        except OSError:
            continue
    return None


def discover_tools() -> dict[str, str | None]:
    """Locate bundled or locally installed GoldSrc studiomdl, mdldec, Blender (optional FBX), Steam CS 1.6, HLMV/HLAM (Windows & Linux)."""
    root = app_root_dir()
    res = bundle_resource_dir()
    ws = root.parent
    is_linux = platform.system().lower() == "linux"
    arch = platform.machine().lower()

    if is_linux:
        mdldec_names = ["mdldec_linux-arm64", "mdldec_linux-amd64", "mdldec"] if ("arm" in arch or "aarch64" in arch) else ["mdldec_linux-amd64", "mdldec_linux-i386", "mdldec"]
        mdldec_cands: list[Path] = [Path(os.environ.get("SPARTA_MDLDEC", ""))]
        for nm in mdldec_names:
            mdldec_cands.extend([
                root / "bin" / "mdldec" / nm,
                res / "bin" / "mdldec" / nm,
                ws / "tools" / "mdldec3" / "mdldec" / nm,
            ])
        which_m = shutil.which("mdldec")
        if which_m:
            mdldec_cands.append(Path(which_m))
        mdldec = _find_first(mdldec_cands)

        studiomdl_cands: list[Path] = [Path(os.environ.get("SPARTA_STUDIOMDL", ""))]
        for nm in ("studiomdl", "studiomdl_linux", "studiomdl.exe"):
            studiomdl_cands.extend([
                root / "bin" / nm,
                res / "bin" / nm,
                root / "tools" / nm,
            ])
        which_s = shutil.which("studiomdl")
        if which_s:
            studiomdl_cands.append(Path(which_s))
        studiomdl = _find_first(studiomdl_cands)

        blender_w = shutil.which("blender")
        blender = _find_first([Path(os.environ.get("SPARTA_BLENDER", ""))] + ([Path(blender_w)] if blender_w else []))
        home = Path.home()
        cs16_exe = _find_first([
            home / ".steam" / "steam" / "steamapps" / "common" / "Half-Life" / "hl_linux",
            home / ".local" / "share" / "Steam" / "steamapps" / "common" / "Half-Life" / "hl_linux",
            home / ".steam" / "steam" / "steamapps" / "common" / "Half-Life" / "hl.exe",
            home / ".local" / "share" / "Steam" / "steamapps" / "common" / "Half-Life" / "hl.exe",
        ])
    else:
        studiomdl = _find_first([
            Path(os.environ.get("SPARTA_STUDIOMDL", "")),
            root / "bin" / "studiomdl.exe",
            res / "bin" / "studiomdl.exe",
            root / "tools" / "studiomdl.exe",
            Path(r"D:\SteamLibrary\steamapps\common\Half-Life SDK\Model Tools\studiomdl.exe"),
            Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life SDK\Model Tools\studiomdl.exe"),
        ])

        mdldec = _find_first([
            Path(os.environ.get("SPARTA_MDLDEC", "")),
            root / "bin" / "mdldec" / "mdldec_win32-amd64.exe",
            res / "bin" / "mdldec" / "mdldec_win32-amd64.exe",
            ws / "tools" / "mdldec3" / "mdldec" / "mdldec_win32-amd64.exe",
            ws / "tools" / "mdldec3" / "mdldec" / "mdldec_win32-i386.exe",
        ])

        blender = _find_first([
            Path(os.environ.get("SPARTA_BLENDER", "")),
            Path(r"C:\Program Files\Blender Foundation\Blender 5.1\blender.exe"),
            Path(r"C:\Program Files\Blender Foundation\Blender 4.3\blender.exe"),
            Path(r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"),
        ])

        cs16_exe = _find_first([
            Path(r"C:\Program Files (x86)\Steam\steamapps\common\Half-Life\hl.exe"),
            Path(r"D:\SteamLibrary\steamapps\common\Half-Life\hl.exe"),
        ])

    mdldec_act = _find_first([
        root / "bin" / "mdldec" / "activities.txt",
        res / "bin" / "mdldec" / "activities.txt",
        ws / "tools" / "mdldec3" / "mdldec" / "activities.txt",
    ])

    cs16_dir = None
    cs16_models = None
    cs16_maps = None
    hl1_valve_dir = None
    hl1_models = None
    hl1_maps = None
    if cs16_exe:
        hl_root = cs16_exe.parent
        c_dir = hl_root / "cstrike"
        if c_dir.is_dir():
            cs16_dir = c_dir
            m = c_dir / "models"
            if m.is_dir():
                cs16_models = m
            mp = c_dir / "maps"
            if mp.is_dir():
                cs16_maps = mp
        v_dir = hl_root / "valve"
        if v_dir.is_dir():
            hl1_valve_dir = v_dir
            vm = v_dir / "models"
            if vm.is_dir():
                hl1_models = vm
            vmp = v_dir / "maps"
            if vmp.is_dir():
                hl1_maps = vmp

    hlmv = _find_first([Path(r"D:\HLMV_standalone\HLMV_standalone\bin\HLMV.exe")]) if not is_linux else None
    hlam = _find_first([Path(r"C:\Program Files (x86)\Half-Life Asset Manager\HLAM.exe")]) if not is_linux else None
    wine = (shutil.which("wine") or shutil.which("wine64")) if is_linux else None

    return {
        "studiomdl": str(studiomdl) if studiomdl else None,
        "mdldec": str(mdldec) if mdldec else None,
        "mdldec_activities": str(mdldec_act) if mdldec_act else None,
        "blender": str(blender) if blender else None,
        "cs16_exe": str(cs16_exe) if cs16_exe else None,
        "cs16_dir": str(cs16_dir) if cs16_dir else None,
        "cs16_models": str(cs16_models) if cs16_models else None,
        "cs16_maps": str(cs16_maps) if cs16_maps else None,
        "hl1_valve_dir": str(hl1_valve_dir) if hl1_valve_dir else None,
        "hl1_models": str(hl1_models) if hl1_models else None,
        "hl1_maps": str(hl1_maps) if hl1_maps else None,
        "hlmv": str(hlmv) if hlmv else None,
        "hlam": str(hlam) if hlam else None,
        "wine": wine,
    }


def build_studiomdl_cmd(studiomdl_path: str, qc_arg: str) -> list[str]:
    """Build cross-platform command to run studiomdl (native on Windows/Linux, or via Wine on Linux for .exe)."""
    if platform.system().lower() == "linux" and studiomdl_path.lower().endswith(".exe"):
        wine = shutil.which("wine") or shutil.which("wine64")
        if not wine:
            raise RuntimeError(
                "На Linux для компиляции через studiomdl.exe установите Wine (sudo apt install wine) "
                "или укажите нативный studiomdl через переменную SPARTA_STUDIOMDL."
            )
        return [wine, studiomdl_path, qc_arg]
    return [studiomdl_path, qc_arg]


def open_folder_in_file_manager(folder: str | Path) -> None:
    """Open a directory in Explorer (Windows), xdg-open (Linux), or Finder (macOS)."""
    import subprocess
    p = str(Path(folder).resolve())
    sys_name = platform.system().lower()
    if sys_name == "windows":
        os.startfile(p)  # type: ignore[attr-defined]
    elif sys_name == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def write_error_log(header: str, details: str) -> Path | None:
    """Append technical details to the error journal; never raises."""
    try:
        log_p = error_log_path()
        log_p.parent.mkdir(parents=True, exist_ok=True)
        with log_p.open("a", encoding="utf-8", errors="replace") as f:
            f.write(f"\n=== [{time.strftime('%Y-%m-%d %H:%M:%S')}] {header} ===\n{details}\n")
        return log_p
    except Exception:
        return None


def friendly_error(exc: BaseException) -> str:
    """Text for a message box: the reason in plain words, without a Python traceback."""
    text = str(exc).strip()
    if isinstance(exc, PermissionError):
        return f"Нет доступа к файлу. Возможно, он открыт в другой программе или игре.\n{exc.filename or text}"
    if isinstance(exc, FileNotFoundError) and exc.filename:
        return f"Файл не найден:\n{exc.filename}"
    if isinstance(exc, MemoryError):
        return "Не хватило памяти. Закройте лишние программы и повторите."
    if isinstance(exc, UnicodeDecodeError):
        return "Файл повреждён или это файл другого типа: прочитать его не удалось."
    if isinstance(exc, OSError) and exc.filename:
        return f"Не удалось прочитать или записать файл:\n{exc.filename}\n{exc.strerror or text}"
    if isinstance(exc, (ValueError, RuntimeError, FileNotFoundError, IndexError)) and any("а" <= c.lower() <= "я" for c in text):
        return text
    return (
        "Операция не выполнена из-за внутренней ошибки программы.\n"
        f"{type(exc).__name__}: {text or 'без описания'}\nПодробности записаны в журнал ошибок:\n{error_log_path()}"
    )


def atomic_write_bytes(target_path: str | Path, data: bytes, create_backup: bool = True) -> Path:
    """
    Atomically write bytes to target_path using a temp file + os.replace.
    Optionally creates a timestamped backup if target_path already exists so source files are never corrupted.
    """
    target = Path(target_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if create_backup and target.is_file():
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bak = backups_dir() / f"{target.stem}_{stamp}{target.suffix}.bak"
        try:
            shutil.copy2(target, bak)
        except OSError:
            pass

    fd, tmp_name = tempfile.mkstemp(prefix=".sparta_tmp_", suffix=target.suffix, dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def safe_copy_atomic(src_path: str | Path, dst_path: str | Path, create_backup: bool = True) -> Path:
    data = Path(src_path).read_bytes()
    return atomic_write_bytes(dst_path, data, create_backup=create_backup)


def system_hardware_summary() -> dict[str, Any]:
    info: dict[str, Any] = {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": platform.python_version(),
        "cpu_cores_logical": os.cpu_count() or 1,
    }
    try:
        import psutil
        vm = psutil.virtual_memory()
        info["ram_total_gb"] = round(vm.total / (1024 ** 3), 2)
        info["ram_available_gb"] = round(vm.available / (1024 ** 3), 2)
    except Exception:
        pass
    return info


# GoldSrc texture flags & canonical client/compiler limits
STUDIO_NF_FLATSHADE = 0x0001
STUDIO_NF_CHROME = 0x0002
STUDIO_NF_FULLBRIGHT = 0x0004
STUDIO_NF_NOMIPS = 0x0008
STUDIO_NF_ALPHA = 0x0010
STUDIO_NF_ADDITIVE = 0x0020
STUDIO_NF_MASKED = 0x0040

# Profiles (note: ReHLDS/ReGameDLL do NOT expand Steam CS 1.6 client MDL limits!)
COMPATIBILITY_PROFILES: dict[str, dict[str, Any]] = {
    "steam_cs16": {
        "name_ru": "Steam CS 1.6 (Основной)",
        "name_en": "Steam CS 1.6 (Primary)",
        "game_mod": "cstrike",
        "max_verts_per_submodel": 2048,
        "max_tris_per_submodel": 4080,
        "max_bones": 128,
        "max_textures": 100,
        "max_bodyparts": 32,
        "max_submodels_per_part": 32,
        "max_sequences": 256,
        "max_hitboxes": 128,
        "max_attachments": 4,
        "max_texture_dim": 512,
        "max_texture_pixels": 512 * 512,
        "max_file_bytes_warn": 2 * 1024 * 1024,
        "max_file_bytes_hard": 8 * 1024 * 1024,
    },
    "hl1_valve": {
        "name_ru": "Half-Life 1 (valve/ · GoldSrc)",
        "name_en": "Half-Life 1 (valve/ · GoldSrc)",
        "game_mod": "valve",
        "allow_unaligned_tex": True,
        "max_verts_per_submodel": 2048,
        "max_tris_per_submodel": 4080,
        "max_bones": 128,
        "max_textures": 100,
        "max_bodyparts": 32,
        "max_submodels_per_part": 32,
        "max_sequences": 256,
        "max_hitboxes": 64,
        "max_attachments": 4,
        "max_texture_dim": 512,
        "max_texture_pixels": 512 * 512,
        "max_file_bytes_warn": 2 * 1024 * 1024,
        "max_file_bytes_hard": 8 * 1024 * 1024,
    },
    "classic_goldsrc": {
        "name_ru": "Оригинальный GoldSrc / Valve SDK",
        "name_en": "Original GoldSrc / Valve SDK",
        "max_verts_per_submodel": 2048,
        "max_tris_per_submodel": 2048,
        "max_bones": 128,
        "max_textures": 64,
        "max_bodyparts": 32,
        "max_submodels_per_part": 32,
        "max_sequences": 256,
        "max_hitboxes": 64,
        "max_attachments": 4,
        "max_texture_dim": 512,
        "max_texture_pixels": 512 * 512,
        "max_file_bytes_warn": 1800 * 1024,
        "max_file_bytes_hard": 4 * 1024 * 1024,
    },
    "extended_engine": {
        "name_ru": "Расширенный GoldSrc / Xash3D",
        "name_en": "Extended GoldSrc / Xash3D",
        "max_verts_per_submodel": 4096,
        "max_tris_per_submodel": 8192,
        "max_bones": 128,
        "max_textures": 256,
        "max_bodyparts": 64,
        "max_submodels_per_part": 64,
        "max_sequences": 512,
        "max_hitboxes": 128,
        "max_attachments": 16,
        "max_texture_dim": 1024,
        "max_texture_pixels": 1024 * 1024,
        "max_file_bytes_warn": 8 * 1024 * 1024,
        "max_file_bytes_hard": 32 * 1024 * 1024,
    },
}

HAND_MATERIAL_KEYWORDS = (
    "view_finger", "view_glove", "view_skin",
    "neo_finger", "neo_glove", "neo_skin",
    "cso_highq_hand", "driver_glove", "moto_glove",
    "sport_glove", "specialist_glove", "bloodhound",
    "handwrap", "hands", "hand_", "_hand", "glove",
    "sleeve", "arm.bmp", "t_arm", "ct_arm", "v_hands",
)

FACE_SKIN_KEYWORDS = (
    "face", "head", "skin", "eye", "teeth", "mouth",
    "hair", "beard", "ear", "hand", "finger", "arm",
    "glove", "view_skin", "view_finger",
)
