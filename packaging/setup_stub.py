"""Standalone Windows 7/8/8.1/10/11 x64 GUI Installer for SPARTA 3D Model Studio PRO.

Bundled by packaging/build_release.py together with `payload.zip` and `version.txt`.
"""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_NAME = "SPARTA 3D Model Studio PRO"


def _bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _read_version() -> str:
    ver_file = _bundle_dir() / "version.txt"
    if ver_file.is_file():
        txt = ver_file.read_text(encoding="utf-8").strip()
        if txt:
            return txt
    return "3.9.1"


def create_shortcut(target: Path, link_path: Path, work_dir: Path, icon: Path) -> None:
    """Create a Windows .lnk shortcut via PowerShell -EncodedCommand + env vars (immune to quote/codepage issues)."""
    import base64
    env = os.environ.copy()
    env["SPARTA_LNK_PATH"] = str(link_path)
    env["SPARTA_LNK_TARGET"] = str(target)
    env["SPARTA_LNK_WORKDIR"] = str(work_dir)
    env["SPARTA_LNK_ICON"] = f"{icon},0"
    ps = (
        "$s = (New-Object -COM WScript.Shell).CreateShortcut($env:SPARTA_LNK_PATH);"
        "$s.TargetPath = $env:SPARTA_LNK_TARGET;"
        "$s.WorkingDirectory = $env:SPARTA_LNK_WORKDIR;"
        "$s.IconLocation = $env:SPARTA_LNK_ICON;"
        "$s.Save()"
    )
    enc = base64.b64encode(ps.encode("utf-16le")).decode("ascii")
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )


def main() -> None:
    version = _read_version()
    root = tk.Tk()
    root.title(f"Установка {APP_NAME} v{version} (Win 7/8/8.1/10/11 x64)")
    root.geometry("540x320")
    root.resizable(False, False)
    root.configure(bg="#15181F")

    tk.Label(
        root, text=APP_NAME, fg="#F6C453", bg="#15181F", font=("Segoe UI", 15, "bold")
    ).pack(pady=(18, 4))
    tk.Label(
        root,
        text="CS-SPARTA.COM · 3D-редактор моделей и карт CS 1.6 (Windows 7/8/8.1/10/11 x64)",
        fg="#A8B3C2",
        bg="#15181F",
        font=("Segoe UI", 9),
    ).pack(pady=(0, 14))

    frm = tk.Frame(root, bg="#15181F")
    frm.pack(fill="x", padx=24)
    tk.Label(frm, text="Папка установки:", fg="#E8ECF2", bg="#15181F").pack(anchor="w")
    row = tk.Frame(frm, bg="#15181F")
    row.pack(fill="x", pady=4)
    default_dir = (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        / "Programs"
        / "SPARTA_3D_Model_Studio_PRO"
    )
    dir_var = tk.StringVar(value=str(default_dir))
    tk.Entry(
        row, textvariable=dir_var, bg="#0E1014", fg="#FFFFFF", insertbackground="#FFFFFF"
    ).pack(side="left", fill="x", expand=True)
    tk.Button(
        row,
        text="Обзор...",
        command=lambda: dir_var.set(
            filedialog.askdirectory(initialdir=dir_var.get()) or dir_var.get()
        ),
    ).pack(side="left", padx=(6, 0))

    v_desk = tk.BooleanVar(value=True)
    v_start = tk.BooleanVar(value=True)
    v_launch = tk.BooleanVar(value=True)
    tk.Checkbutton(
        frm,
        text="Создать ярлык на Рабочем столе",
        variable=v_desk,
        bg="#15181F",
        fg="#E8ECF2",
        selectcolor="#252B36",
    ).pack(anchor="w", pady=(8, 0))
    tk.Checkbutton(
        frm,
        text="Создать ярлык в меню Пуск",
        variable=v_start,
        bg="#15181F",
        fg="#E8ECF2",
        selectcolor="#252B36",
    ).pack(anchor="w")
    tk.Checkbutton(
        frm,
        text="Запустить программу после установки",
        variable=v_launch,
        bg="#15181F",
        fg="#E8ECF2",
        selectcolor="#252B36",
    ).pack(anchor="w")

    pb = ttk.Progressbar(root, mode="determinate", length=490)
    pb.pack(pady=(14, 4))
    lbl = tk.Label(root, text="Готов к установке.", fg="#A8B3C2", bg="#15181F")
    lbl.pack()

    def do_install() -> None:
        raw_dst = dir_var.get().strip()
        if not raw_dst:
            messagebox.showerror("Ошибка", "Укажите папку установки.")
            return
        dst = Path(raw_dst)
        dst.mkdir(parents=True, exist_ok=True)
        payload = _bundle_dir() / "payload.zip"
        if not payload.is_file():
            messagebox.showerror("Ошибка", "Архив установки payload.zip не найден.")
            return
        lbl.config(text="Распаковка файлов...")
        root.update()
        dst_resolved = dst.resolve()
        installed_rel_files: list[str] = []
        with zipfile.ZipFile(payload, "r") as zf:
            members = zf.namelist()
            pb["maximum"] = max(1, len(members))
            for i, m in enumerate(members, 1):
                if m.endswith("/"):
                    continue
                rel = m.split("/", 1)[1] if "/" in m else m
                if not rel or rel == "portable.flag":
                    continue
                target = (dst / rel).resolve()
                # Strict zip-slip guard: extracted file must be strictly inside dst_resolved
                if dst_resolved not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(m))
                installed_rel_files.append(str(target.relative_to(dst_resolved)))
                if i % 15 == 0 or i == len(members):
                    pb["value"] = i
                    root.update()

        exe = dst / "SPARTA_3D_Model_Studio_PRO.exe"
        manifest_p = dst / ".sparta_installed_files.txt"
        manifest_p.write_text("\n".join(installed_rel_files) + "\n", encoding="utf-8")
        uninst = dst / "Uninstall_SPARTA_Studio.bat"
        # Safe manifest-based uninstaller: UTF-8 codepage, only deletes installed files + empty subdirs
        uninst.write_text(
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            f"echo Removing {APP_NAME}...\r\n"
            "timeout /t 2 >nul\r\n"
            'set "BASE=%~dp0"\r\n'
            'if exist "%BASE%.sparta_installed_files.txt" (\r\n'
            '  for /f "usebackq delims=" %%F in ("%BASE%.sparta_installed_files.txt") do (\r\n'
            '    if exist "%BASE%%%F" del /f /q "%BASE%%%F" >nul 2>&1\r\n'
            "  )\r\n"
            '  del /f /q "%BASE%.sparta_installed_files.txt" >nul 2>&1\r\n'
            ")\r\n"
            'for /f "delims=" %%D in (\'dir /ad /b /s "%BASE%" 2^>nul ^| sort /r\') do rmdir "%%D" >nul 2>&1\r\n'
            'start "" /b cmd /c "timeout /t 1 >nul & del /f /q ""%~f0"" & rmdir ""%BASE:~0,-1%"" >nul 2>&1"\r\n',
            encoding="utf-8",
        )

        if v_desk.get():
            desk = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop" / f"{APP_NAME}.lnk"
            create_shortcut(exe, desk, dst, exe)
        if v_start.get():
            appdata = os.environ.get("APPDATA", "").strip()
            if appdata:
                sm = (
                    Path(appdata)
                    / "Microsoft"
                    / "Windows"
                    / "Start Menu"
                    / "Programs"
                    / APP_NAME
                )
                sm.mkdir(parents=True, exist_ok=True)
                create_shortcut(exe, sm / f"{APP_NAME}.lnk", dst, exe)

        lbl.config(text="Установка успешно завершена!")
        messagebox.showinfo("Готово", f"{APP_NAME} успешно установлен в:\n{dst}")
        if v_launch.get() and exe.is_file():
            subprocess.Popen([str(exe)], cwd=str(dst))
        root.destroy()

    tk.Button(
        root,
        text="Установить SPARTA 3D Model Studio PRO",
        bg="#B52026",
        fg="#FFFFFF",
        font=("Segoe UI", 10, "bold"),
        padx=16,
        pady=6,
        command=do_install,
    ).pack(pady=10)
    root.mainloop()


if __name__ == "__main__":
    main()
