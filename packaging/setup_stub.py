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
    return "3.8.0"


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def create_shortcut(target: Path, link_path: Path, work_dir: Path, icon: Path) -> None:
    ps = (
        f"$s = (New-Object -COM WScript.Shell).CreateShortcut({_ps_single_quote(str(link_path))});"
        f"$s.TargetPath = {_ps_single_quote(str(target))};"
        f"$s.WorkingDirectory = {_ps_single_quote(str(work_dir))};"
        f"$s.IconLocation = {_ps_single_quote(f'{icon},0')};"
        f"$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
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
                # Guard against zip-slip path traversal
                if dst_resolved not in target.parents and target != dst_resolved:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(m))
                if i % 15 == 0 or i == len(members):
                    pb["value"] = i
                    root.update()

        exe = dst / "SPARTA_3D_Model_Studio_PRO.exe"
        uninst = dst / "Uninstall_SPARTA_Studio.bat"
        uninst.write_text(
            f'@echo off\necho Removing {APP_NAME}...\ntimeout /t 2 >nul\nrmdir /s /q "{dst}"\n',
            encoding="utf-8",
        )

        if v_desk.get():
            desk = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop" / f"{APP_NAME}.lnk"
            create_shortcut(exe, desk, dst, exe)
        if v_start.get():
            sm = (
                Path(os.environ.get("APPDATA", ""))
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
