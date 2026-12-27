"""Automated Universal Release x64 Build Pipeline:
  1. Windows 7 SP1 / 8 / 8.1 / 10 / 11 x64 (Python 3.8.20 + Qt 5.15 PySide2 + PyInstaller 5.13.2 + bundled UCRT/VC++)
  2. Automated pefile Win7 PE-import audit on every built .exe/.dll/.pyd
  3. Portable ZIP (Win 7-11 x64)
  4. Windows GUI Setup Installer EXE (Win 7-11 x64)
  5. Single-EXE Telegram ZIP (Win 7-11 x64)
  6. Separate Linux Edition TAR.GZ (native mdldec_linux-amd64/arm64 + install_linux.sh + run_sparta_studio.sh + build_linux_binary.sh)
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
WS_ROOT = ROOT.parent
RELEASE_DIR = ROOT / "release"
PKG_DIR = ROOT / "packaging"
BIN_STAGE = PKG_DIR / "_staged_bin"
CRT_STAGE = PKG_DIR / "_staged_crt"
ICON_PATH = PKG_DIR / "sparta_studio.ico"
ICON_PNG_PATH = PKG_DIR / "sparta_studio.png"
VERSION = "3.8.0"

# Prefer Python 3.8 Win7+ venv if available; fall back to current interpreter
WIN7_PY = ROOT / ".venv_win7" / "Scripts" / "python.exe"
BUILD_PY = WIN7_PY if WIN7_PY.is_file() else Path(sys.executable)

PYSIDE2_EXCLUDES = [
    "PySide6", "shiboken6",
    "PySide2.QtWebEngineCore", "PySide2.QtWebEngineWidgets", "PySide2.QtWebEngine",
    "PySide2.QtQml", "PySide2.QtQuick", "PySide2.QtQuickWidgets", "PySide2.QtQuickControls2",
    "PySide2.Qt3DCore", "PySide2.Qt3DRender", "PySide2.Qt3DInput", "PySide2.Qt3DLogic",
    "PySide2.Qt3DExtras", "PySide2.Qt3DAnimation",
    "PySide2.QtMultimedia", "PySide2.QtMultimediaWidgets",
    "PySide2.QtCharts", "PySide2.QtDataVisualization",
    "PySide2.QtBluetooth", "PySide2.QtLocation", "PySide2.QtPositioning",
    "PySide2.QtSensors", "PySide2.QtSerialPort", "PySide2.QtSql",
    "PySide2.QtWebSockets", "PySide2.QtWebChannel", "PySide2.QtXml", "PySide2.QtXmlPatterns",
    "PySide2.QtPrintSupport", "PySide2.QtHelp", "PySide2.QtDesigner", "PySide2.QtTest",
    "PySide2.QtScript", "PySide2.QtScriptTools", "PySide2.QtRemoteObjects",
    "PySide2.QtScxml", "PySide2.QtTextToSpeech", "PySide2.QtSvg", "PySide2.QtNetwork",
    "PySide2.QtOpenGLFunctions", "PySide2.QtWinExtras", "PySide2.QtAxContainer",
    "tkinter", "matplotlib", "IPython", "pytest", "pefile",
]

STRICT_WIN8_10_FUNCS = {
    "GetSystemTimePreciseAsFileTime", "PathCchCanonicalizeEx", "PathCchCombineEx",
    "GetDpiForWindow", "GetDpiForSystem", "SetProcessDpiAwarenessContext", "SetProcessDpiAwareness",
    "CreateFile2", "CopyFile2", "WaitOnAddress", "WakeByAddressAll", "WakeByAddressSingle",
    "SetThreadDescription", "GetThreadDescription", "ProcessPrng", "DiscardVirtualMemory",
    "PrefetchVirtualMemory", "GetProcessMitigationPolicy", "SetProcessMitigationPolicy",
    "RoInitialize", "RoUninitialize", "RoGetActivationFactory", "WindowsCreateString",
    "GetCurrentPackageFullName", "AppPolicyGetProcessTerminationMethod",
}

STRICT_WIN8_10_DLLS = {
    "api-ms-win-core-path-l1-1-0.dll", "api-ms-win-core-synch-l1-2-0.dll",
    "bcryptprimitives.dll", "icuuc.dll", "icuin.dll", "shcore.dll", "dcomp.dll",
    "combase.dll", "api-ms-win-core-winrt-l1-1-0.dll", "api-ms-win-core-winrt-string-l1-1-0.dll",
}


def create_app_icon(out_ico: Path, out_png: Path) -> None:
    """Generate crisp multi-resolution SPARTA red-gold 3D shield/cube icon (.ico + .png)."""
    sizes = [256, 128, 64, 48, 32, 16]
    imgs = []
    for sz in sizes:
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        pad = max(2, sz // 14)
        d.rounded_rectangle([pad, pad, sz - pad, sz - pad], radius=sz // 5, fill=(20, 23, 30, 255), outline=(224, 168, 50, 255), width=max(2, sz // 24))
        cx, cy = sz // 2, sz // 2
        r = int(sz * 0.34)
        pts = [
            (cx, cy - r),
            (cx + int(r * 0.87), cy - r // 2),
            (cx + int(r * 0.87), cy + r // 2),
            (cx, cy + r),
            (cx - int(r * 0.87), cy + r // 2),
            (cx - int(r * 0.87), cy - r // 2),
        ]
        d.polygon(pts, fill=(168, 28, 34, 235), outline=(246, 196, 83, 255))
        w_line = max(2, sz // 28)
        d.line([(cx, cy), pts[0]], fill=(255, 224, 130, 255), width=w_line)
        d.line([(cx, cy), pts[2]], fill=(255, 224, 130, 255), width=w_line)
        d.line([(cx, cy), pts[4]], fill=(255, 224, 130, 255), width=w_line)
        imgs.append(img)
    imgs[0].save(out_ico, format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[1:])
    imgs[0].save(out_png, format="PNG")


def stage_goldsrc_binaries() -> None:
    if BIN_STAGE.exists():
        shutil.rmtree(BIN_STAGE, ignore_errors=True)
    (BIN_STAGE / "mdldec").mkdir(parents=True, exist_ok=True)
    studiomdl = Path(r"D:\SteamLibrary\steamapps\common\Half-Life SDK\Model Tools\studiomdl.exe")
    mdldec_dir = WS_ROOT / "tools" / "mdldec3" / "mdldec"
    if studiomdl.is_file():
        shutil.copy2(studiomdl, BIN_STAGE / "studiomdl.exe")
    if (mdldec_dir / "mdldec_win32-amd64.exe").is_file():
        shutil.copy2(mdldec_dir / "mdldec_win32-amd64.exe", BIN_STAGE / "mdldec" / "mdldec_win32-amd64.exe")
    if (mdldec_dir / "activities.txt").is_file():
        shutil.copy2(mdldec_dir / "activities.txt", BIN_STAGE / "mdldec" / "activities.txt")


def stage_win7_crt_dlls() -> list[Path]:
    """Collect UCRT + api-ms-win-crt-* + VC++ 14 runtime DLLs so Windows 7 SP1 works even without KB2999226."""
    if CRT_STAGE.exists():
        shutil.rmtree(CRT_STAGE, ignore_errors=True)
    CRT_STAGE.mkdir(parents=True, exist_ok=True)
    sys32 = Path(r"C:\Windows\System32")
    cands = [
        sys32 / "ucrtbase.dll",
        sys32 / "vcruntime140.dll",
        sys32 / "vcruntime140_1.dll",
        sys32 / "msvcp140.dll",
        sys32 / "msvcp140_1.dll",
    ]
    downlevel = sys32 / "downlevel"
    if downlevel.is_dir():
        cands.extend(sorted(downlevel.glob("api-ms-win-crt-*.dll")))
    staged: list[Path] = []
    for p in cands:
        if p.is_file():
            dst = CRT_STAGE / p.name
            shutil.copy2(p, dst)
            staged.append(dst)
    print(f"Staged {len(staged)} Win7 UCRT/VC++ runtime DLLs.", flush=True)
    return staged


def _pe_direct_imports(path: Path) -> list[str]:
    import pefile
    try:
        pe = pefile.PE(str(path), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        if not hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
            return []
        return [e.dll.decode("ascii", "ignore").lower() for e in pe.DIRECTORY_ENTRY_IMPORT]
    except Exception:
        return []


def prune_unused_qt5_files(app_dir: Path) -> None:
    """
    Safely trim truly unreferenced Qt5/ANGLE bloat DLLs using a full transitive PE import graph!
    NEVER deletes any DLL transitively imported by the EXE, any .pyd (e.g. Qt5Qml.dll / Qt5Network.dll
    hard-linked by pyside2.abi3.dll), any Qt plugin, OR opengl32sw.dll (software OpenGL fallback).
    """
    all_bins = [f for f in app_dir.rglob("*") if f.is_file() and f.suffix.lower() in (".exe", ".dll", ".pyd")]
    by_name: dict[str, list[Path]] = {}
    for f in all_bins:
        by_name.setdefault(f.name.lower(), []).append(f)

    # Roots that must remain working + opengl32sw.dll for Win7-11 software OpenGL fallback
    protected_names: set[str] = {
        "opengl32sw.dll", "qt5qml.dll", "qt5network.dll",
        "ucrtbase.dll", "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll",
    }
    queue: list[Path] = []
    for f in all_bins:
        low = f.name.lower()
        rel_low = f.relative_to(app_dir).as_posix().lower()
        if (
            f.suffix.lower() in (".exe", ".pyd")
            or "/plugins/" in rel_low
            or "pyside2.abi3" in low
            or "shiboken2.abi3" in low
            or low in protected_names
            or low.startswith("api-ms-win-crt-")
        ):
            protected_names.add(low)
            queue.append(f)

    visited: set[Path] = set()
    while queue:
        cur = queue.pop()
        if cur in visited:
            continue
        visited.add(cur)
        for dep in _pe_direct_imports(cur):
            if dep not in protected_names:
                protected_names.add(dep)
                for match_p in by_name.get(dep, []):
                    if match_p not in visited:
                        queue.append(match_p)

    drop_prefixes = (
        "qt5webengine", "qt5quick", "qt53d", "qt5multimedia", "qt5charts",
        "qt5datavisualization", "qt5bluetooth", "qt5location", "qt5positioning",
        "qt5sensors", "qt5serialport", "qt5sql", "qt5websockets", "qt5webchannel",
        "qt5xml", "qt5designer", "qt5help", "qt5test", "qt5script", "qt5remoteobjects",
        "qt5scxml", "qt5texttospeech", "qt5svg", "qt5printsupport",
        "d3dcompiler_", "libegl", "libglesv2",
    )
    removed = 0
    for f in list(app_dir.rglob("*.dll")):
        low = f.name.lower()
        if low in protected_names:
            continue
        if any(low.startswith(pref) for pref in drop_prefixes):
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
    if removed:
        print(f"Pruned {removed} unreferenced Qt5/ANGLE DLLs (PE-dependency safe; kept Qt5Qml/Qt5Network/opengl32sw).", flush=True)


# Standard Windows 7+ system DLLs expected on every Windows x64 installation (not bundled)
_WIN_SYSTEM_DLLS = {
    "kernel32.dll", "user32.dll", "gdi32.dll", "advapi32.dll", "shell32.dll", "ole32.dll",
    "oleaut32.dll", "comdlg32.dll", "comctl32.dll", "ws2_32.dll", "wsock32.dll", "winmm.dll",
    "opengl32.dll", "glu32.dll", "dwmapi.dll", "uxtheme.dll", "imm32.dll", "version.dll",
    "shlwapi.dll", "crypt32.dll", "bcrypt.dll", "ncrypt.dll", "secur32.dll", "netapi32.dll",
    "iphlpapi.dll", "userenv.dll", "psapi.dll", "dbghelp.dll", "setupapi.dll", "cfgmgr32.dll",
    "winspool.drv", "mpr.dll", "wtsapi32.dll", "dnsapi.dll", "rpcrt4.dll", "ntdll.dll",
    "msvcrt.dll", "powrprof.dll", "dxgi.dll", "d3d9.dll", "d3d11.dll", "dwrite.dll",
    "usp10.dll", "oleacc.dll", "msimg32.dll", "winhttp.dll", "wininet.dll", "urlmon.dll",
    "avrt.dll", "propsys.dll", "wintrust.dll", "imagehlp.dll", "normaliz.dll",
    "mfplat.dll", "mf.dll", "mfreadwrite.dll", "evr.dll", "ksuser.dll",
    "pdh.dll", "d2d1.dll", "d3d10.dll", "d3d10_1.dll", "wer.dll",
}


def audit_win7_pe_imports(app_dir: Path) -> None:
    """Audit EVERY .exe, .dll, and .pyd in the built release folder for Windows 7 SP1 compatibility AND zero missing local DLLs."""
    import pefile

    present_dlls = {f.name.lower() for f in app_dir.rglob("*.dll") if f.is_file()}
    issues: list[str] = []
    missing_deps: list[str] = []
    checked = 0
    for f in sorted(app_dir.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".exe", ".dll", ".pyd"):
            continue
        low = f.name.lower()
        if low.startswith("api-ms-win-") or low in ("ucrtbase.dll", "msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
            continue
        try:
            pe = pefile.PE(str(f), fast_load=True)
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        except Exception:
            continue
        checked += 1
        oh = pe.OPTIONAL_HEADER
        if oh.MajorSubsystemVersion > 6 or (oh.MajorSubsystemVersion == 6 and oh.MinorSubsystemVersion > 1):
            issues.append(f"{f.relative_to(app_dir)}: Subsystem={oh.MajorSubsystemVersion}.{oh.MinorSubsystemVersion} (>6.1 Win7!)")
        if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
            for entry in pe.DIRECTORY_ENTRY_IMPORT:
                dn = entry.dll.decode("ascii", "ignore").lower()
                if dn in STRICT_WIN8_10_DLLS:
                    issues.append(f"{f.relative_to(app_dir)}: imports Win8/10-only DLL {dn}")
                if (
                    dn not in present_dlls
                    and dn not in _WIN_SYSTEM_DLLS
                    and not dn.startswith(("api-ms-win-", "ext-ms-win-"))
                ):
                    missing_deps.append(f"{f.relative_to(app_dir)} -> MISSING {dn}")
                for imp in entry.imports:
                    if imp.name:
                        fn = imp.name.decode("ascii", "ignore")
                        if fn in STRICT_WIN8_10_FUNCS:
                            issues.append(f"{f.relative_to(app_dir)}: imports Win8/10-only API {dn}:{fn}")
    print(f"Win7 SP1 PE-Import Audit: scanned {checked} binaries, win7_issues={len(issues)}, missing_dlls={len(missing_deps)}", flush=True)
    for it in issues[:20]:
        print("  [PE ISSUE]", it, flush=True)
    for md in missing_deps[:20]:
        print("  [MISSING DLL]", md, flush=True)
    if issues or missing_deps:
        raise RuntimeError(f"Release PE audit failed: win7_issues={len(issues)}, missing_dlls={len(missing_deps)}!")


def build_main_exe(crt_dlls: list[Path]) -> Path:
    dist_dir = RELEASE_DIR / "dist_build"
    work_dir = PKG_DIR / "_pyi_work"
    if dist_dir.exists(): shutil.rmtree(dist_dir, ignore_errors=True)
    if work_dir.exists(): shutil.rmtree(work_dir, ignore_errors=True)

    cmd = [
        str(BUILD_PY), "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "SPARTA_3D_Model_Studio_PRO",
        "--icon", str(ICON_PATH),
        "--distpath", str(dist_dir),
        "--workpath", str(work_dir),
        "--specpath", str(PKG_DIR),
        "--paths", str(ROOT),
        "--collect-submodules", "OpenGL.platform",
        "--hidden-import", "OpenGL.arrays.numpymodule",
        "--hidden-import", "OpenGL.arrays.ctypesarrays",
        "--hidden-import", "OpenGL.arrays.lists",
        "--hidden-import", "OpenGL.arrays.strings",
        "--hidden-import", "PIL._tkinter_finder",
        "--hidden-import", "PySide2.QtCore",
        "--hidden-import", "PySide2.QtGui",
        "--hidden-import", "PySide2.QtWidgets",
        "--hidden-import", "shiboken2",
        "--hidden-import", "sparta_studio.mcp_server",
        "--hidden-import", "sparta_studio.core.qem_attribute_engine",
        "--hidden-import", "sparta_studio.core.v36_headless_render",
        "--hidden-import", "sparta_studio.core.v36_hl1_profiles",
        "--hidden-import", "sparta_studio.core.v36_bsp_ad_cleaner",
        "--hidden-import", "sparta_studio.core.v37_bsp_suite",
        "--hidden-import", "sparta_studio.core.v37_bsp_wad_sky_preflight",
        "--hidden-import", "sparta_studio.core.v37_mdl_geometry_doctor",
        "--hidden-import", "sparta_studio.core.v37_server_profiler",
        "--hidden-import", "sparta_studio.core.v37_skin_readability",
        "--hidden-import", "sparta_studio.core.v37_hud_motd_studio",
        "--hidden-import", "sparta_studio.core.v37_weaponlist_hud_designer",
        "--hidden-import", "sparta_studio.ui.v36_dialogs",
        "--hidden-import", "sparta_studio.ui.v37_dialogs",
        "--hidden-import", "sparta_studio.ui.v37_hud_weaponlist_dialogs",
        "--hidden-import", "sparta_studio.core.v38_amxx_reader",
        "--hidden-import", "sparta_studio.core.v38_anim_core",
        "--hidden-import", "sparta_studio.core.v38_anim_editor",
        "--hidden-import", "sparta_studio.core.v38_build_diff",
        "--hidden-import", "sparta_studio.core.v38_deploy",
        "--hidden-import", "sparta_studio.core.v38_dump_plugin",
        "--hidden-import", "sparta_studio.core.v38_pose_check",
        "--hidden-import", "sparta_studio.core.v38_precache",
        "--hidden-import", "sparta_studio.core.v38_precache_base",
        "--hidden-import", "sparta_studio.core.v38_sway",
        "--hidden-import", "sparta_studio.ui.v38_anim_dialogs",
        "--hidden-import", "sparta_studio.ui.v38_server_dialogs",
        "--hidden-import", "paramiko",
        "--hidden-import", "cryptography",
        "--hidden-import", "bcrypt",
        "--hidden-import", "nacl",
        "--hidden-import", "nacl.bindings",
        "--hidden-import", "_cffi_backend",
        "--hidden-import", "sparta_studio.ui.kit",
        "--hidden-import", "sparta_studio.ui.catalog",
        "--hidden-import", "sparta_studio.ui.home",
    ]
    for ex in PYSIDE2_EXCLUDES:
        cmd.extend(["--exclude-module", ex])
    cmd.append(str(ROOT / "sparta_studio" / "main.py"))

    print(f"Building Universal Win7/8/8.1/10/11 x64 EXE using {BUILD_PY} ...", flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    app_out = RELEASE_DIR / "SPARTA_3D_Model_Studio_PRO_x64"
    if app_out.exists():
        shutil.rmtree(app_out, ignore_errors=True)
    shutil.move(str(dist_dir / "SPARTA_3D_Model_Studio_PRO"), str(app_out))
    shutil.rmtree(dist_dir, ignore_errors=True)

    prune_unused_qt5_files(app_out)

    # Copy Win7 UCRT / VC++ runtime DLLs alongside EXE if not already present
    for dll in crt_dlls:
        dst = app_out / dll.name
        if not dst.exists():
            shutil.copy2(dll, dst)

    if BIN_STAGE.is_dir():
        shutil.copytree(BIN_STAGE, app_out / "bin", dirs_exist_ok=True)
    if (ROOT / "docs").is_dir():
        shutil.copytree(ROOT / "docs", app_out / "docs", dirs_exist_ok=True)

    exe_path = app_out / "SPARTA_3D_Model_Studio_PRO.exe"
    assert exe_path.is_file(), "EXE was not created!"
    audit_win7_pe_imports(app_out)
    print(f"Universal Win7-11 x64 EXE ready: {exe_path} ({exe_path.stat().st_size / (1024*1024):.2f} MB)", flush=True)
    return app_out


def build_portable_zip(app_dir: Path) -> Path:
    portable_flag = app_dir / "portable.flag"
    portable_flag.write_text("SPARTA Portable Mode (Windows 7/8/8.1/10/11 x64)\n", encoding="utf-8")
    zip_path = RELEASE_DIR / f"SPARTA_3D_Model_Studio_PRO_v{VERSION}_Portable_Win7-11_x64.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in sorted(app_dir.rglob("*")):
            if f.is_file():
                zf.write(f, f"SPARTA_3D_Model_Studio_PRO/{f.relative_to(app_dir)}")
    portable_flag.unlink(missing_ok=True)
    print(f"Portable ZIP ready: {zip_path} ({zip_path.stat().st_size / (1024*1024):.1f} MB)", flush=True)
    return zip_path


def build_telegram_onefile_zip(crt_dlls: list[Path]) -> Path:
    """Build standalone single-file --onefile Win7/8/8.1/10/11 x64 EXE (with GoldSrc tools & UCRT bundled) and pack into ZIP."""
    dist_dir = RELEASE_DIR / "_onefile_dist"
    work_dir = PKG_DIR / "_onefile_work"
    if dist_dir.exists(): shutil.rmtree(dist_dir, ignore_errors=True)
    if work_dir.exists(): shutil.rmtree(work_dir, ignore_errors=True)

    cmd = [
        str(BUILD_PY), "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "SPARTA_3D_Model_Studio_PRO",
        "--icon", str(ICON_PATH),
        "--distpath", str(dist_dir),
        "--workpath", str(work_dir),
        "--specpath", str(PKG_DIR),
        "--paths", str(ROOT),
        "--collect-submodules", "OpenGL.platform",
        "--hidden-import", "OpenGL.arrays.numpymodule",
        "--hidden-import", "OpenGL.arrays.ctypesarrays",
        "--hidden-import", "OpenGL.arrays.lists",
        "--hidden-import", "OpenGL.arrays.strings",
        "--hidden-import", "PIL._tkinter_finder",
        "--hidden-import", "PySide2.QtCore",
        "--hidden-import", "PySide2.QtGui",
        "--hidden-import", "PySide2.QtWidgets",
        "--hidden-import", "shiboken2",
        "--hidden-import", "sparta_studio.mcp_server",
        "--hidden-import", "sparta_studio.core.qem_attribute_engine",
        "--hidden-import", "sparta_studio.core.v36_headless_render",
        "--hidden-import", "sparta_studio.core.v36_hl1_profiles",
        "--hidden-import", "sparta_studio.core.v36_bsp_ad_cleaner",
        "--hidden-import", "sparta_studio.core.v37_bsp_suite",
        "--hidden-import", "sparta_studio.core.v37_bsp_wad_sky_preflight",
        "--hidden-import", "sparta_studio.core.v37_mdl_geometry_doctor",
        "--hidden-import", "sparta_studio.core.v37_server_profiler",
        "--hidden-import", "sparta_studio.core.v37_skin_readability",
        "--hidden-import", "sparta_studio.core.v37_hud_motd_studio",
        "--hidden-import", "sparta_studio.core.v37_weaponlist_hud_designer",
        "--hidden-import", "sparta_studio.ui.v36_dialogs",
        "--hidden-import", "sparta_studio.ui.v37_dialogs",
        "--hidden-import", "sparta_studio.ui.v37_hud_weaponlist_dialogs",
        "--hidden-import", "sparta_studio.core.v38_amxx_reader",
        "--hidden-import", "sparta_studio.core.v38_anim_core",
        "--hidden-import", "sparta_studio.core.v38_anim_editor",
        "--hidden-import", "sparta_studio.core.v38_build_diff",
        "--hidden-import", "sparta_studio.core.v38_deploy",
        "--hidden-import", "sparta_studio.core.v38_dump_plugin",
        "--hidden-import", "sparta_studio.core.v38_pose_check",
        "--hidden-import", "sparta_studio.core.v38_precache",
        "--hidden-import", "sparta_studio.core.v38_precache_base",
        "--hidden-import", "sparta_studio.core.v38_sway",
        "--hidden-import", "sparta_studio.ui.v38_anim_dialogs",
        "--hidden-import", "sparta_studio.ui.v38_server_dialogs",
        "--hidden-import", "paramiko",
        "--hidden-import", "cryptography",
        "--hidden-import", "bcrypt",
        "--hidden-import", "nacl",
        "--hidden-import", "nacl.bindings",
        "--hidden-import", "_cffi_backend",
        "--hidden-import", "sparta_studio.ui.kit",
        "--hidden-import", "sparta_studio.ui.catalog",
        "--hidden-import", "sparta_studio.ui.home",
    ]
    if (BIN_STAGE / "studiomdl.exe").is_file():
        cmd.extend(["--add-binary", f"{BIN_STAGE / 'studiomdl.exe'};bin"])
    if (BIN_STAGE / "mdldec" / "mdldec_win32-amd64.exe").is_file():
        cmd.extend(["--add-binary", f"{BIN_STAGE / 'mdldec' / 'mdldec_win32-amd64.exe'};bin/mdldec"])
    if (BIN_STAGE / "mdldec" / "activities.txt").is_file():
        cmd.extend(["--add-data", f"{BIN_STAGE / 'mdldec' / 'activities.txt'};bin/mdldec"])
    for dll in crt_dlls:
        cmd.extend(["--add-binary", f"{dll};."])
    for ex in PYSIDE2_EXCLUDES:
        cmd.extend(["--exclude-module", ex])
    cmd.append(str(ROOT / "sparta_studio" / "main.py"))

    print("Building Standalone Win7-11 OneFile EXE for Telegram ...", flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    exe_path = dist_dir / "SPARTA_3D_Model_Studio_PRO.exe"
    assert exe_path.is_file(), "OneFile EXE was not created!"
    zip_path = RELEASE_DIR / "SPARTA_3D_Model_Studio_PRO_Telegram.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(exe_path, "SPARTA_3D_Model_Studio_PRO.exe")
    shutil.rmtree(dist_dir, ignore_errors=True)
    shutil.rmtree(work_dir, ignore_errors=True)
    print(f"Telegram Single-EXE ZIP ready: {zip_path} ({zip_path.stat().st_size / (1024*1024):.1f} MB)", flush=True)
    return zip_path


def build_windows_gui_installer(portable_zip: Path, crt_dlls: list[Path]) -> Path:
    """Build standalone Windows 7/8/8.1/10/11 x64 GUI Setup Installer EXE."""
    installer_py = PKG_DIR / "_setup_stub.py"
    installer_py.write_text(
        f'''"""Standalone Windows 7/8/8.1/10/11 GUI Installer for SPARTA 3D Model Studio PRO."""
import os, shutil, subprocess, sys, zipfile
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_NAME = "SPARTA 3D Model Studio PRO"

def create_shortcut(target: Path, link_path: Path, work_dir: Path, icon: Path):
    ps = (
        f'$s = (New-Object -COM WScript.Shell).CreateShortcut("{{link_path}}");'
        f'$s.TargetPath = "{{target}}";'
        f'$s.WorkingDirectory = "{{work_dir}}";'
        f'$s.IconLocation = "{{icon}},0";'
        f'$s.Save()'
    )
    subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

def main():
    root = tk.Tk()
    root.title(f"Установка {{APP_NAME}} v{VERSION} (Win 7/8/8.1/10/11 x64)")
    root.geometry("540x320")
    root.resizable(False, False)
    root.configure(bg="#15181F")

    tk.Label(root, text=APP_NAME, fg="#F6C453", bg="#15181F", font=("Segoe UI", 15, "bold")).pack(pady=(18, 4))
    tk.Label(root, text="CS-SPARTA.COM · 3D-редактор моделей CS 1.6 (Windows 7/8/8.1/10/11 x64)", fg="#A8B3C2", bg="#15181F", font=("Segoe UI", 9)).pack(pady=(0, 14))

    frm = tk.Frame(root, bg="#15181F")
    frm.pack(fill="x", padx=24)
    tk.Label(frm, text="Папка установки:", fg="#E8ECF2", bg="#15181F").pack(anchor="w")
    row = tk.Frame(frm, bg="#15181F")
    row.pack(fill="x", pady=4)
    default_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "SPARTA_3D_Model_Studio_PRO"
    dir_var = tk.StringVar(value=str(default_dir))
    tk.Entry(row, textvariable=dir_var, bg="#0E1014", fg="#FFFFFF", insertbackground="#FFFFFF").pack(side="left", fill="x", expand=True)
    tk.Button(row, text="Обзор...", command=lambda: dir_var.set(filedialog.askdirectory(initialdir=dir_var.get()) or dir_var.get())).pack(side="left", padx=(6, 0))

    v_desk = tk.BooleanVar(value=True)
    v_start = tk.BooleanVar(value=True)
    v_launch = tk.BooleanVar(value=True)
    tk.Checkbutton(frm, text="Создать ярлык на Рабочем столе", variable=v_desk, bg="#15181F", fg="#E8ECF2", selectcolor="#252B36").pack(anchor="w", pady=(8, 0))
    tk.Checkbutton(frm, text="Создать ярлык в меню Пуск", variable=v_start, bg="#15181F", fg="#E8ECF2", selectcolor="#252B36").pack(anchor="w")
    tk.Checkbutton(frm, text="Запустить программу после установки", variable=v_launch, bg="#15181F", fg="#E8ECF2", selectcolor="#252B36").pack(anchor="w")

    pb = ttk.Progressbar(root, mode="determinate", length=490)
    pb.pack(pady=(14, 4))
    lbl = tk.Label(root, text="Готов к установке.", fg="#A8B3C2", bg="#15181F")
    lbl.pack()

    def do_install():
        dst = Path(dir_var.get().strip())
        dst.mkdir(parents=True, exist_ok=True)
        payload = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "payload.zip"
        if not payload.is_file():
            messagebox.showerror("Ошибка", "Архив установки payload.zip не найден.")
            return
        lbl.config(text="Распаковка файлов...")
        root.update()
        with zipfile.ZipFile(payload, "r") as zf:
            members = zf.namelist()
            pb["maximum"] = max(1, len(members))
            for i, m in enumerate(members, 1):
                rel = m.split("/", 1)[1] if "/" in m else m
                if not rel or rel == "portable.flag":
                    continue
                target = dst / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(m))
                if i % 15 == 0 or i == len(members):
                    pb["value"] = i
                    root.update()

        exe = dst / "SPARTA_3D_Model_Studio_PRO.exe"
        uninst = dst / "Uninstall_SPARTA_Studio.bat"
        uninst.write_text(f'@echo off\\necho Removing {{APP_NAME}}...\\ntimeout /t 2 >nul\\nrmdir /s /q "{{dst}}"\\n', encoding="utf-8")

        if v_desk.get():
            desk = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop" / f"{{APP_NAME}}.lnk"
            create_shortcut(exe, desk, dst, exe)
        if v_start.get():
            sm = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME
            sm.mkdir(parents=True, exist_ok=True)
            create_shortcut(exe, sm / f"{{APP_NAME}}.lnk", dst, exe)

        lbl.config(text="Установка успешно завершена!")
        messagebox.showinfo("Готово", f"{{APP_NAME}} успешно установлен в:\\n{{dst}}")
        if v_launch.get() and exe.is_file():
            subprocess.Popen([str(exe)], cwd=str(dst))
        root.destroy()

    tk.Button(root, text="Установить SPARTA 3D Model Studio PRO", bg="#B52026", fg="#FFFFFF", font=("Segoe UI", 10, "bold"), padx=16, pady=6, command=do_install).pack(pady=10)
    root.mainloop()

if __name__ == "__main__":
    main()
''',
        encoding="utf-8",
    )

    (PKG_DIR / "installer.iss").write_text(
        f'''[Setup]
AppName=SPARTA 3D Model Studio PRO
AppVersion={VERSION}
AppPublisher=SPARTA (CS-SPARTA.COM)
MinVersion=6.1sp1
DefaultDirName={{autopf}}\\SPARTA 3D Model Studio PRO
DefaultGroupName=SPARTA 3D Model Studio PRO
OutputDir=..\\release
OutputBaseFilename=SPARTA_3D_Model_Studio_PRO_v{VERSION}_InnoSetup_Win7-11_x64
SetupIconFile=sparta_studio.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes

[Files]
Source: "..\\release\\SPARTA_3D_Model_Studio_PRO_x64\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{group}}\\SPARTA 3D Model Studio PRO"; Filename: "{{app}}\\SPARTA_3D_Model_Studio_PRO.exe"
Name: "{{autodesktop}}\\SPARTA 3D Model Studio PRO"; Filename: "{{app}}\\SPARTA_3D_Model_Studio_PRO.exe"
''',
        encoding="utf-8",
    )

    setup_dist = RELEASE_DIR / "_setup_dist"
    setup_work = PKG_DIR / "_setup_work"
    if setup_dist.exists(): shutil.rmtree(setup_dist, ignore_errors=True)
    if setup_work.exists(): shutil.rmtree(setup_work, ignore_errors=True)

    staged_payload = PKG_DIR / "payload.zip"
    shutil.copy2(portable_zip, staged_payload)

    setup_name = f"SPARTA_3D_Model_Studio_PRO_v{VERSION}_Setup_Win7-11_x64"
    cmd = [
        str(BUILD_PY), "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", setup_name,
        "--icon", str(ICON_PATH),
        "--distpath", str(setup_dist),
        "--workpath", str(setup_work),
        "--specpath", str(PKG_DIR),
        "--add-data", f"{staged_payload};.",
        "--exclude-module", "PySide2", "--exclude-module", "PySide6",
        "--exclude-module", "numpy", "--exclude-module", "scipy", "--exclude-module", "PIL",
    ]
    for dll in crt_dlls:
        cmd.extend(["--add-binary", f"{dll};."])
    cmd.append(str(installer_py))

    print("Building Windows 7-11 x64 GUI Setup Installer EXE ...", flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    staged_payload.unlink(missing_ok=True)
    setup_exe = RELEASE_DIR / f"{setup_name}.exe"
    if setup_exe.exists():
        setup_exe.unlink()
    shutil.move(str(setup_dist / f"{setup_name}.exe"), str(setup_exe))
    shutil.rmtree(setup_dist, ignore_errors=True)
    shutil.rmtree(setup_work, ignore_errors=True)
    print(f"Windows Setup EXE ready: {setup_exe} ({setup_exe.stat().st_size / (1024*1024):.1f} MB)", flush=True)
    return setup_exe


def build_linux_package() -> Path:
    """Build separate standalone Linux Edition (.tar.gz) with native mdldec_linux-amd64/arm64, desktop installer & ELF build script."""
    tar_path = RELEASE_DIR / f"SPARTA_3D_Model_Studio_PRO_v{VERSION}_Linux.tar.gz"
    if tar_path.exists():
        tar_path.unlink()

    prefix = f"SPARTA_3D_Model_Studio_PRO_v{VERSION}_Linux"

    req_linux = "\n".join([
        "PySide6>=6.5.0",
        "PyOpenGL>=3.1.7",
        "numpy>=1.24.0",
        "scipy>=1.10.0",
        "Pillow>=10.0.0",
        "trimesh>=4.0.0",
        "pycollada>=0.8",
        "imageio>=2.31.0",
        "psutil>=5.9.0",
        "fast-simplification>=0.1.7",
        "paramiko>=3.4",
    ]) + "\n"

    run_sh = """#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# Ensure bundled native Linux mdldec binaries are executable
chmod +x "$DIR/bin/mdldec/mdldec_linux-amd64" "$DIR/bin/mdldec/mdldec_linux-arm64" 2>/dev/null || true

if [ ! -d "$DIR/.venv_linux" ]; then
    echo "[SPARTA] Первая настройка Linux-окружения (.venv_linux)..."
    PY_BIN="$(command -v python3 || true)"
    if [ -z "$PY_BIN" ]; then
        echo "Ошибка: не найден python3. Установите: sudo apt install python3 python3-venv python3-pip libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0"
        exit 1
    fi
    "$PY_BIN" -m venv "$DIR/.venv_linux"
    "$DIR/.venv_linux/bin/pip" install --upgrade pip
    "$DIR/.venv_linux/bin/pip" install -r "$DIR/requirements_linux.txt"
fi

exec "$DIR/.venv_linux/bin/python" -m sparta_studio.main "$@"
"""

    install_sh = """#!/usr/bin/env bash
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HOME/.local/share/sparta-3d-model-studio-pro"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

echo "[SPARTA] Установка SPARTA 3D Model Studio PRO в $DEST ..."
mkdir -p "$DEST" "$BIN_DIR" "$APP_DIR"
cp -a "$SRC"/. "$DEST"/
chmod +x "$DEST/run_sparta_studio.sh" "$DEST/build_linux_binary.sh"
chmod +x "$DEST/bin/mdldec/mdldec_linux-amd64" "$DEST/bin/mdldec/mdldec_linux-arm64" 2>/dev/null || true

ln -sf "$DEST/run_sparta_studio.sh" "$BIN_DIR/sparta-3d-studio"

cat > "$APP_DIR/sparta-3d-model-studio-pro.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SPARTA 3D Model Studio PRO
Comment=CS 1.6 / GoldSrc 3D Model Studio (CS-SPARTA.COM)
Exec=$DEST/run_sparta_studio.sh %f
Icon=$DEST/sparta_studio.png
Terminal=false
Categories=Graphics;3DGraphics;Development;
StartupWMClass=SPARTA 3D Model Studio PRO
EOF

update-desktop-database "$APP_DIR" 2>/dev/null || true
echo "[SPARTA] Готово! Запускайте из меню приложений или командой: sparta-3d-studio"
echo "[SPARTA] Совет: для компиляции .qc -> .mdl установите Wine (sudo apt install wine) или нативный studiomdl."
"""

    build_elf_sh = """#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if [ ! -d "$DIR/.venv_linux" ]; then
    python3 -m venv "$DIR/.venv_linux"
    "$DIR/.venv_linux/bin/pip" install --upgrade pip
    "$DIR/.venv_linux/bin/pip" install -r "$DIR/requirements_linux.txt"
fi
"$DIR/.venv_linux/bin/pip" install pyinstaller

"$DIR/.venv_linux/bin/pyinstaller" --noconfirm --clean --onefile --windowed \\
    --name SPARTA_3D_Model_Studio_PRO_Linux_x64 \\
    --paths "$DIR" \\
    --collect-submodules OpenGL.platform \\
    --hidden-import OpenGL.arrays.numpymodule \\
    --hidden-import OpenGL.arrays.ctypesarrays \\
    --hidden-import OpenGL.arrays.lists \\
    --hidden-import OpenGL.arrays.strings \\
    --add-binary "$DIR/bin/mdldec/mdldec_linux-amd64:bin/mdldec" \\
    --add-data "$DIR/bin/mdldec/activities.txt:bin/mdldec" \\
    --add-data "$DIR/bin/studiomdl.exe:bin" \\
    "$DIR/sparta_studio/main.py"

echo "Готовый нативный Linux ELF бинарник: $DIR/dist/SPARTA_3D_Model_Studio_PRO_Linux_x64"
"""

    readme_linux = f"""# SPARTA 3D Model Studio PRO v{VERSION} — Linux Edition

Полноценная кроссплатформенная версия **SPARTA 3D Model Studio PRO** для **Ubuntu / Debian / Linux Mint / Arch / Fedora (x86_64 и ARM64)**.

## Быстрый запуск (1 команда)
```bash
tar -xzf SPARTA_3D_Model_Studio_PRO_v{VERSION}_Linux.tar.gz
cd SPARTA_3D_Model_Studio_PRO_v{VERSION}_Linux
./run_sparta_studio.sh
```

## Установка в меню приложений Linux (.desktop + команда `sparta-3d-studio`)
```bash
./install_linux.sh
```

## Системные пакеты (если не установлены)
- **Ubuntu / Debian / Mint:**
  ```bash
  sudo apt update
  sudo apt install -y python3 python3-venv python3-pip libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0 wine
  ```
- **Arch Linux:**
  ```bash
  sudo pacman -S python python-pip mesa libxkbcommon-x11 xcb-util-cursor wine
  ```
- **Fedora:**
  ```bash
  sudo dnf install python3 python3-pip mesa-libGL libxkbcommon-x11 xcb-util-cursor wine
  ```

## Декомпиляция и компиляция GoldSrc MDL на Linux
- **Декомпиляция (`.mdl` → `.qc` + `.smd` + `.bmp`)**: работает **нативно на Linux** без Wine — в комплект вшиты `bin/mdldec/mdldec_linux-amd64` и `bin/mdldec/mdldec_linux-arm64`.
- **Компиляция (`.qc` → `.mdl`)**: автоматически использует встроенный `bin/studiomdl.exe` через `wine` (или нативный Linux `studiomdl`, если он есть в `PATH` / переменной `SPARTA_STUDIOMDL`).

## Сборка одного автономного Linux ELF-файла (по желанию)
```bash
./build_linux_binary.sh
```
Готовый бинарник появится в `dist/SPARTA_3D_Model_Studio_PRO_Linux_x64`.
"""

    def _add_bytes(tf: tarfile.TarFile, arcname: str, data: bytes, mode: int = 0o644) -> None:
        ti = tarfile.TarInfo(name=f"{prefix}/{arcname}")
        ti.size = len(data)
        ti.mode = mode
        tf.addfile(ti, io.BytesIO(data))

    mdldec_src = WS_ROOT / "tools" / "mdldec3" / "mdldec"
    studiomdl_src = Path(r"D:\SteamLibrary\steamapps\common\Half-Life SDK\Model Tools\studiomdl.exe")

    with tarfile.open(tar_path, "w:gz") as tf:
        # 1. Full sparta_studio Python source (clean, no __pycache__)
        for f in sorted((ROOT / "sparta_studio").rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                rel = f.relative_to(ROOT).as_posix()
                _add_bytes(tf, rel, f.read_bytes(), mode=0o644)
        # 2. Docs
        if (ROOT / "docs").is_dir():
            for f in sorted((ROOT / "docs").rglob("*")):
                if f.is_file():
                    rel = f.relative_to(ROOT).as_posix()
                    _add_bytes(tf, rel, f.read_bytes(), mode=0o644)
        # 3. Native Linux mdldec binaries + activities.txt + studiomdl.exe (for Wine)
        for name, mode in [
            ("mdldec_linux-amd64", 0o755),
            ("mdldec_linux-arm64", 0o755),
            ("activities.txt", 0o644),
        ]:
            p = mdldec_src / name
            if p.is_file():
                _add_bytes(tf, f"bin/mdldec/{name}", p.read_bytes(), mode=mode)
        if studiomdl_src.is_file():
            _add_bytes(tf, "bin/studiomdl.exe", studiomdl_src.read_bytes(), mode=0o644)
        # 4. Icon + Linux scripts + README
        if ICON_PNG_PATH.is_file():
            _add_bytes(tf, "sparta_studio.png", ICON_PNG_PATH.read_bytes(), mode=0o644)
        _add_bytes(tf, "requirements_linux.txt", req_linux.encode("utf-8"), mode=0o644)
        _add_bytes(tf, "run_sparta_studio.sh", run_sh.replace("\r\n", "\n").encode("utf-8"), mode=0o755)
        _add_bytes(tf, "install_linux.sh", install_sh.replace("\r\n", "\n").encode("utf-8"), mode=0o755)
        _add_bytes(tf, "build_linux_binary.sh", build_elf_sh.replace("\r\n", "\n").encode("utf-8"), mode=0o755)
        _add_bytes(tf, "README_LINUX_RU.md", readme_linux.replace("\r\n", "\n").encode("utf-8"), mode=0o644)

    print(f"Linux Edition TAR.GZ ready: {tar_path} ({tar_path.stat().st_size / (1024*1024):.2f} MB)", flush=True)
    return tar_path


def main() -> None:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    create_app_icon(ICON_PATH, ICON_PNG_PATH)
    stage_goldsrc_binaries()
    crt_dlls = stage_win7_crt_dlls()

    app_dir = build_main_exe(crt_dlls)
    portable = build_portable_zip(app_dir)
    setup_exe = build_windows_gui_installer(portable, crt_dlls)
    tg_zip = build_telegram_onefile_zip(crt_dlls)
    versioned_zip = RELEASE_DIR / f"SPARTA_3D_Model_Studio_PRO_v{VERSION}_Win7-11.zip"      # the name listed in README and Releases
    shutil.copy2(tg_zip, versioned_zip)
    linux_pkg = build_linux_package()

    # Clean stale previous-version archives if present
    for old_name in (
        "SPARTA_3D_Model_Studio_PRO_v1.0.0_Portable_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.0.0_Setup_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.1.0_Portable_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.1.0_Setup_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.2.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.2.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.2.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.2.1_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.2.1_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.2.1_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.2.1_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.3.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.3.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.3.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.3.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.3.1_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.3.1_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.3.1_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.3.1_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.4.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.4.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.4.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.4.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.5.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.5.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.5.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.5.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.6.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.6.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.6.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.6.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.7.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.7.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.7.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.7.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.8.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.8.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.8.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.8.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.9.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v1.9.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v1.9.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v1.9.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v2.0.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v2.0.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v2.0.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v2.0.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v3.0.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v3.0.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v3.0.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v3.0.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v3.1.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v3.1.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v3.1.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v3.1.0_Win7-11.zip",
        "SPARTA_3D_Model_Studio_PRO_v3.2.0_Portable_Win7-11_x64.zip",
        "SPARTA_3D_Model_Studio_PRO_v3.2.0_Setup_Win7-11_x64.exe",
        "SPARTA_3D_Model_Studio_PRO_v3.2.0_Linux.tar.gz",
        "SPARTA_3D_Model_Studio_PRO_v3.2.0_Win7-11.zip",
    ):
        old_p = RELEASE_DIR / old_name
        if old_p.exists():
            old_p.unlink()

    shutil.rmtree(BIN_STAGE, ignore_errors=True)
    shutil.rmtree(CRT_STAGE, ignore_errors=True)
    shutil.rmtree(PKG_DIR / "_pyi_work", ignore_errors=True)

    print(f"\n=== RELEASE x64 v{VERSION} (Win 7/8/8.1/10/11 + Linux) BUILD COMPLETE ===")
    print("1. Release x64 EXE :", app_dir / "SPARTA_3D_Model_Studio_PRO.exe")
    print("2. Portable ZIP    :", portable)
    print("3. Setup Installer :", setup_exe)
    print("4. Telegram 1-EXE  :", tg_zip)
    print("5. Single-EXE ZIP  :", versioned_zip)
    print("6. Linux Edition   :", linux_pkg)


if __name__ == "__main__":
    main()
