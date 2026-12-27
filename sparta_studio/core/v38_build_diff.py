"""Compares two cstrike folders: what was added, changed, moved or lost between two server builds."""

from __future__ import annotations

import csv
import hashlib
import shutil
from pathlib import Path
from typing import Any, Callable

KINDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "model": ("Модели", (".mdl",)),
    "sprite": ("Спрайты", (".spr",)),
    "sound": ("Звуки", (".wav", ".mp3")),
    "map": ("Карты", (".bsp", ".res", ".nav", ".wad", ".ent")),
    "image": ("Картинки", (".tga", ".bmp", ".png", ".jpg")),
    "plugin": ("Плагины и настройки", (".amxx", ".sma", ".inc", ".cfg", ".ini", ".json", ".so", ".dll")),
    "other": ("Остальное", ()),
}
CONTENT = ("model", "sprite", "sound", "map", "image")
STATUS = {"added": "Новый", "changed": "Изменён", "missing": "Пропал", "moved": "Перенесён", "case": "Другой регистр", "same": "Одинаковый"}
_SKIP_DIRS = {"logs", "backups", ".git", "__pycache__"}


def kind_of(rel: str) -> str:
    ext = "." + rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
    return next((k for k, (_t, exts) in KINDS.items() if ext in exts), "other")


def _root(path: str | Path) -> Path:
    p = Path(path).resolve()
    if (p / "cstrike").is_dir():
        p = p / "cstrike"
    if not p.is_dir():
        raise FileNotFoundError(f"Папка не найдена: {p}")
    return p


def _files(root: Path, content_only: bool) -> dict[str, Path]:
    out = {}
    for p in root.rglob("*"):
        parts = p.relative_to(root).parts
        if p.is_file() and not _SKIP_DIRS & {x.lower() for x in parts[:-1]} and p.suffix.lower() not in (".bak", ".tmp", ".ztmp"):
            rel = "/".join(parts)
            if not content_only or kind_of(rel) in CONTENT:
                out[rel] = p
    return out


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def compare_builds(
    old_dir: str | Path, new_dir: str | Path, content_only: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None, cancel_event=None,
) -> dict[str, Any]:
    """Rows ``{rel, kind, status, old_size, new_size, note}``; unchanged files are only counted."""
    old_root, new_root = _root(old_dir), _root(new_dir)
    if old_root == new_root:
        raise ValueError("Выбрана одна и та же папка. Укажите две разные сборки.")
    old, new = _files(old_root, content_only), _files(new_root, content_only)
    if not old or not new:
        raise ValueError(f"В папке нет игровых файлов: {old_root if not old else new_root}")
    rows: list[dict[str, Any]] = []
    same = 0
    common = [r for r in old if r in new]
    for i, rel in enumerate(common):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Сравнение отменено.")
        if progress_cb is not None and i % 25 == 0:
            progress_cb(i, len(common), rel)
        a, b = old[rel], new[rel]
        sa, sb = a.stat().st_size, b.stat().st_size
        if sa == sb and _digest(a) == _digest(b):
            same += 1
        else:
            rows.append({"rel": rel, "kind": kind_of(rel), "status": "changed", "old_size": sa, "new_size": sb, "note": ""})
    gone, came = [r for r in old if r not in new], [r for r in new if r not in old]
    # A lost and a new file with the same contents are one renamed file
    sizes = {old[r].stat().st_size for r in gone} & {new[r].stat().st_size for r in came}
    by_hash: dict[str, list[str]] = {}
    for r in gone:
        if old[r].stat().st_size in sizes:
            by_hash.setdefault(_digest(old[r]), []).append(r)
    moved: set[str] = set()
    for r in came:
        size = new[r].stat().st_size
        srcs = by_hash.get(_digest(new[r]), []) if size in sizes else []
        src = next((x for x in srcs if x.lower() == r.lower()), None) or next((x for x in srcs if x.rsplit("/", 1)[-1] == r.rsplit("/", 1)[-1]), None) or (srcs[0] if srcs else None)
        if src:
            srcs.remove(src)
            moved.add(src)
            case = src.lower() == r.lower()
            rows.append({"rel": r, "kind": kind_of(r), "status": "case" if case else "moved", "old_size": size, "new_size": size, "note": f"раньше {src}"})
        else:
            twin = next((x for x in gone if x.lower() == r.lower()), "")
            rows.append({"rel": r, "kind": kind_of(r), "status": "added", "old_size": 0, "new_size": size, "note": f"раньше {twin}" if twin else ""})
    rows += [{"rel": r, "kind": kind_of(r), "status": "missing", "old_size": old[r].stat().st_size, "new_size": 0, "note": ""} for r in gone if r not in moved]
    order = {s: i for i, s in enumerate(("missing", "changed", "added", "case", "moved"))}
    rows.sort(key=lambda r: (order[r["status"]], r["kind"], r["rel"].lower()))
    return {"old": str(old_root), "new": str(new_root), "rows": rows, "same": same, "old_files": len(old), "new_files": len(new),
            "counts": {s: sum(r["status"] == s for r in rows) for s in order}}


def export_csv(report: dict[str, Any], path: str | Path) -> Path:
    out = Path(path)
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Что произошло", "Тип", "Файл", "Было, байт", "Стало, байт", "Примечание"])
        for r in report["rows"]:
            w.writerow([STATUS[r["status"]], KINDS[r["kind"]][0], r["rel"], r["old_size"] or "", r["new_size"] or "", r["note"]])
    return out


def collect_update(report: dict[str, Any], out_dir: str | Path, rels: list[str] | None = None) -> dict[str, Any]:
    """Copy new and changed files into a folder shaped like cstrike, ready for upload. Nothing is overwritten."""
    out = Path(out_dir).resolve()
    new_root, old_root = Path(report["new"]), Path(report["old"])
    if any(out == r or r in out.parents for r in (new_root, old_root)):
        raise ValueError("Выберите папку вне сравниваемых сборок.")
    if out.exists() and any(out.iterdir()):
        raise ValueError("Папка для обновления не пустая. Укажите новую или пустую папку.")
    want = [r["rel"] for r in report["rows"] if r["status"] != "missing" and (rels is None or r["rel"] in set(rels))]
    if not want:
        raise ValueError("Новых и изменённых файлов нет.")
    size = 0
    for rel in want:
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(new_root / rel, dst)
        size += dst.stat().st_size
    return {"folder": str(out), "files": len(want), "bytes": size}
