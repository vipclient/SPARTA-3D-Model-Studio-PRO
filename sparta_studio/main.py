"""Entry point for SPARTA 3D Model Studio PRO (Source & Release x64 EXE)."""

from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

# Headless MCP JSON-RPC 2.0 stdio mode MUST execute BEFORE importing Qt / OpenGL
# so AI agents (Claude Desktop, Cursor, Windsurf, Codex, Antigravity) can spawn
# `SPARTA_3D_Model_Studio_PRO.exe --mcp` with zero GUI window and instant startup!
if "--mcp" in sys.argv:
    from sparta_studio.mcp_server import run_stdio_server
    raise SystemExit(run_stdio_server())
if "--mcp-config" in sys.argv:
    import json as _json
    from sparta_studio.mcp_server import get_mcp_client_config
    print(_json.dumps(get_mcp_client_config("auto"), ensure_ascii=False, indent=2))
    raise SystemExit(0)

from sparta_studio.qt_compat import IS_QT6, QtCore, QtGui, QtWidgets

Qt = QtCore.Qt
QSurfaceFormat = QtGui.QSurfaceFormat
QApplication = QtWidgets.QApplication
QMessageBox = QtWidgets.QMessageBox

from sparta_studio.app_info import APP_AUTHOR, APP_NAME, APP_VERSION, app_root_dir, bundle_resource_dir, error_log_path, friendly_error

# Disable PyOpenGL's automatic per-call glGetError() exceptions!
# On Windows 7 + legacy OpenGL 2.x drivers (e.g. Intel 4 Series / GMA / ig4icd64.dll),
# Qt5's QOpenGLWidget FBO setup leaves a harmless stale GL_INVALID_ENUM (1280) in the GL
# error queue, which otherwise crashes the very first GL.glViewport() call in paintGL()!
try:
    import OpenGL as _pyopengl
    _pyopengl.ERROR_CHECKING = False
except Exception:
    pass

_LEGACY_SW_GPU_TOKENS = (
    "intel(r) 4 series",
    "mobile intel(r) 4 series",
    "intel(r) gma",
    "intel(r) 945",
    "intel(r) 965",
    "intel(r) g31",
    "intel(r) g33",
    "intel(r) g41",
    "intel(r) g45",
    "intel(r) q43",
    "intel(r) q45",
    "intel(r) hd graphics 2000",
    "intel(r) hd graphics 3000",
    "gdi generic",
    "standard vga",
    "microsoft basic display",
    "remote desktop",
    "rdpdd",
    "vmware svga",
    "virtualbox",
    "via chrome",
    "sis mirage",
    "radeon x",
    "radeon 9",
    "geforce 6",
    "geforce 7",
    "geforce 8",
    "geforce 9",
    "geforce 210",
    "geforce gt 2",
)


def _detect_windows_display_adapters() -> list[str]:
    """Enumerate active Windows display adapter names via Win32 EnumDisplayDevicesW (<1 ms, Win7-11)."""
    if os.name != "nt":
        return []
    try:
        import ctypes

        class _DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_uint32),
                ("DeviceName", ctypes.c_wchar * 32),
                ("DeviceString", ctypes.c_wchar * 128),
                ("StateFlags", ctypes.c_uint32),
                ("DeviceID", ctypes.c_wchar * 128),
                ("DeviceKey", ctypes.c_wchar * 128),
            ]

        user32 = ctypes.windll.user32
        dd = _DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(dd)
        active: list[str] = []
        all_devs: list[str] = []
        idx = 0
        while user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dd), 0) and idx < 32:
            name = (dd.DeviceString or "").strip()
            if name:
                all_devs.append(name)
                if dd.StateFlags & 1:  # DISPLAY_DEVICE_ACTIVE
                    active.append(name)
            idx += 1
        return active or all_devs
    except Exception:
        return []


def _should_auto_use_software_gl(adapters: list[str] | None = None) -> tuple[bool, str]:
    """Return (True, reason) when active Windows GPU is a legacy pre-GL3.0 adapter broken with Qt5 FBO."""
    if os.name != "nt":
        return False, ""
    devs = adapters if adapters is not None else _detect_windows_display_adapters()
    if not devs:
        return False, ""
    low_devs = [d.lower() for d in devs]
    # Only auto-switch if EVERY active adapter is legacy/virtual (preserve dual-GPU laptops with RTX/GTX/Radeon)
    matched: list[str] = []
    for raw, low in zip(devs, low_devs):
        if any(tok in low for tok in _LEGACY_SW_GPU_TOKENS):
            matched.append(raw)
        else:
            return False, ""
    return (True, matched[0]) if matched else (False, "")


def _read_saved_software_gl_pref() -> bool:
    try:
        s = QtCore.QSettings("SPARTA", "SPARTA_3D_Model_Studio_PRO")
        v = s.value("force_software_gl", False)
        return str(v).strip().lower() in ("1", "true", "yes")
    except Exception:
        return False


def _bind_pyopengl_software_dll() -> bool:
    """Bind both Qt5 and PyOpenGL Win32Platform directly to bundled opengl32sw.dll (Mesa LLVMpipe GL 3.0)."""
    if os.name != "nt":
        return False
    import ctypes
    cands = [
        bundle_resource_dir() / "PySide2" / "opengl32sw.dll",
        app_root_dir() / "PySide2" / "opengl32sw.dll",
        bundle_resource_dir() / "opengl32sw.dll",
        app_root_dir() / "opengl32sw.dll",
    ]
    try:
        import PySide2
        cands.append(Path(PySide2.__file__).parent / "opengl32sw.dll")
    except Exception:
        pass
    sw_dll = next((p for p in cands if p.is_file()), None)
    if sw_dll is None:
        return False
    try:
        # Ensure Qt5's LoadLibraryW("opengl32sw.dll") also resolves the exact bundled DLL inside _MEIPASS/PySide2
        sw_dir = str(sw_dll.parent)
        cur_path = os.environ.get("PATH", "")
        if sw_dir.lower() not in cur_path.lower():
            os.environ["PATH"] = sw_dir + os.pathsep + cur_path
        sw_handle = ctypes.WinDLL(str(sw_dll))
        import OpenGL.platform as _gl_plat
        import OpenGL.platform.win32 as _w32
        _w32.Win32Platform.GL = property(lambda _self, _h=sw_handle: _h)
        if getattr(_gl_plat, "PLATFORM", None) is not None:
            _gl_plat.PLATFORM.__dict__["GL"] = sw_handle
            _gl_plat.PLATFORM.__dict__["OpenGL"] = sw_handle
        return True
    except Exception:
        return False


def _write_error_log(header: str, tb_text: str) -> Path | None:
    try:
        log_p = error_log_path()
        log_p.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with log_p.open("a", encoding="utf-8", errors="replace") as f:
            f.write(f"\n=== [{stamp}] {header} ===\n{tb_text}\n")
        return log_p
    except Exception:
        return None


def _install_exception_hook() -> None:
    orig_hook = sys.excepthook
    state = {"busy": False, "last_popup": 0.0}

    def _hook(exc_type, exc_value, exc_tb):
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _write_error_log(f"Unhandled {exc_type.__name__}", tb_text)
        now = time.monotonic()
        if not state["busy"] and (now - state["last_popup"]) >= 5.0:
            state["busy"] = True
            state["last_popup"] = now
            try:
                if QApplication.instance() is not None:
                    QMessageBox.critical(
                        None,
                        f"{APP_NAME} — Ошибка",
                        friendly_error(exc_value),
                    )
            except Exception:
                pass
            finally:
                state["busy"] = False
        try:
            orig_hook(exc_type, exc_value, exc_tb)
        except Exception:
            pass

    sys.excepthook = _hook


def _parse_initial_file(argv: list[str]) -> str | None:
    for raw in argv[1:]:
        arg = raw.strip().strip('"').strip("'")
        if not arg or arg.startswith("-"):
            continue
        try:
            p = Path(arg)
            if p.is_file():
                return str(p.resolve())
        except OSError:
            continue
    return None


def main() -> int:
    if "--mcp" in sys.argv:
        from sparta_studio.mcp_server import run_stdio_server
        return run_stdio_server()
    if "--mcp-config" in sys.argv:
        import json as _json
        from sparta_studio.mcp_server import get_mcp_client_config
        print(_json.dumps(get_mcp_client_config("auto"), ensure_ascii=False, indent=2))
        return 0
    if "--check-update" in sys.argv:
        import json as _json
        from sparta_studio.core.v35_updates_presets import check_github_latest_release
        res = check_github_latest_release(current_version=APP_VERSION, timeout_sec=10.0)
        print(_json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    # High-DPI & cross-GPU OpenGL setup BEFORE QApplication is created
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    force_hw_gl = ("--hardware-gl" in sys.argv) or (os.environ.get("SPARTA_HARDWARE_GL", "").strip() == "1")
    cli_sw_gl = ("--software-gl" in sys.argv) or (os.environ.get("SPARTA_SOFTWARE_GL", "").strip() == "1")
    saved_sw_gl = _read_saved_software_gl_pref()
    auto_sw_gl, auto_sw_reason = (False, "") if force_hw_gl else _should_auto_use_software_gl()
    use_sw_gl = (not force_hw_gl) and (cli_sw_gl or saved_sw_gl or auto_sw_gl)

    if not IS_QT6:
        try:
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
            if use_sw_gl and hasattr(Qt.ApplicationAttribute, "AA_UseSoftwareOpenGL") and _bind_pyopengl_software_dll():
                QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL, True)
                os.environ["SPARTA_ACTIVE_SW_GL"] = auto_sw_reason or "user"
            else:
                QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL, True)
        except Exception:
            pass
    if hasattr(QApplication, "setHighDpiScaleFactorRoundingPolicy") and hasattr(Qt, "HighDpiScaleFactorRoundingPolicy"):
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    # Request a universal OpenGL format (do NOT force strict CoreProfile 3.3 + MSAA 4x which fails on Intel HD 2000/3000, VMs, RDP, Win7)
    try:
        fmt = QSurfaceFormat()
        fmt.setDepthBufferSize(24)
        fmt.setAlphaBufferSize(8)
        fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
        QSurfaceFormat.setDefaultFormat(fmt)
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_AUTHOR)
    _install_exception_hook()

    from sparta_studio.ui.main_window import SpartaMainWindow

    initial_file = _parse_initial_file(sys.argv)
    win = SpartaMainWindow(initial_file=initial_file)
    win.show_fitted()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
