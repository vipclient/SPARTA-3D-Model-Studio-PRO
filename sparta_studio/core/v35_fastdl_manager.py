"""v3.5.0 Feature #3: CS 1.6 FastDL Manager + Incremental .bz2 Mirror Builder + Linux Case Audit + Live URL Probe!

Solves the top 4 CS 1.6 FastDL headaches:
  1. Never leaks private server files (`addons/`, `.cfg`, `.ini`, `.sma`, `.amxx`, `.log`, `.dll`, `.so`).
  2. Audits every downloadable file for Linux Nginx case-sensitivity uppercase hazards, spaces, Cyrillic,
     and >16 MB GoldSrc download ceiling.
  3. Builds an incremental `.bz2` FastDL mirror using a SHA-256 manifest so repeated runs ONLY re-compress
     newly added or modified files via Python stdlib `bz2` (level 9).
  4. Concurrent HTTP `HEAD` probe against a real `sv_downloadurl` verifying `200 OK (.bz2 / raw)`,
     `404 Missing`, `403 Forbidden`, or `503 Rate-Limited` with latency & size reporting!
"""

from __future__ import annotations

import bz2
import concurrent.futures
import hashlib
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from sparta_studio.app_info import atomic_write_bytes

# Only these top-level directories & root .wad files belong on CS 1.6 FastDL!
FASTDL_ALLOWED_DIRS = {"maps", "models", "sprites", "sound", "gfx", "overviews"}
FASTDL_ALLOWED_EXTS = {
    ".bsp", ".res", ".txt", ".nav",
    ".mdl", ".spr", ".wav", ".mp3",
    ".tga", ".bmp", ".wad",
}
FASTDL_FORBIDDEN_EXTS = {".cfg", ".ini", ".sma", ".amxx", ".log", ".bak", ".dll", ".so", ".exe", ".py", ".zip", ".bz2"}
MANIFEST_NAME = ".sparta_fastdl_manifest.json"
MAX_FASTDL_WARN_BYTES = 16 * 1024 * 1024


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(131072), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_cstrike_for_fastdl(
    cstrike_dir: str | Path,
    max_files: int = 5000,
) -> dict[str, Any]:
    """Scan a CS 1.6 `cstrike/` folder for FastDL-eligible files and audit Linux/GoldSrc naming issues."""
    root = Path(cstrike_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Папка не найдена: {root}")

    files: list[dict[str, Any]] = []
    uppercase_count = 0
    bad_chars_count = 0
    oversized_count = 0
    total_bytes = 0

    candidates: list[Path] = []
    # Root .wad files (skip symlinks so FastDL scan cannot exfiltrate files outside cstrike/)
    for f in root.glob("*.wad"):
        if not f.is_symlink() and f.is_file():
            candidates.append(f)
    # Allowed subdirectories (or if user picked a subfolder directly, scan it too!)
    has_std_dirs = any((root / d).is_dir() and not (root / d).is_symlink() for d in FASTDL_ALLOWED_DIRS)
    if has_std_dirs:
        for d in sorted(FASTDL_ALLOWED_DIRS):
            sub = root / d
            if sub.is_dir() and not sub.is_symlink():
                for f in sub.rglob("*"):
                    if not f.is_symlink() and f.is_file():
                        candidates.append(f)
    else:
        for f in root.rglob("*"):
            if not f.is_symlink() and f.is_file():
                candidates.append(f)

    for f in candidates:
        if len(files) >= max_files:
            break
        ext = f.suffix.lower()
        if ext in FASTDL_FORBIDDEN_EXTS or (ext not in FASTDL_ALLOWED_EXTS):
            continue
        rel = f.relative_to(root).as_posix()
        sz = f.stat().st_size
        total_bytes += sz

        issues: list[str] = []
        if any("A" <= ch <= "Z" for ch in rel):
            issues.append("Заглавные буквы (риск 404 на Linux FastDL)")
            uppercase_count += 1
        if " " in rel or not re.fullmatch(r"[A-Za-z0-9_./\-]+", rel):
            issues.append("Пробелы или кириллица в пути (ломает URL/клиент)")
            bad_chars_count += 1
        if sz > MAX_FASTDL_WARN_BYTES:
            issues.append(f"Размер > 16 МБ ({sz / (1024*1024):.1f} МБ)")
            oversized_count += 1

        files.append({
            "rel_path": rel,
            "disk_path": str(f),
            "ext": ext,
            "size": sz,
            "size_kb": round(sz / 1024.0, 1),
            "issues": issues,
        })

    return {
        "ok": True,
        "root": str(root),
        "files": files,
        "total_files": len(files),
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "uppercase_count": uppercase_count,
        "bad_chars_count": bad_chars_count,
        "oversized_count": oversized_count,
    }


def build_incremental_bz2_mirror(
    cstrike_dir: str | Path,
    out_fastdl_dir: str | Path,
    compress_bz2: bool = True,
    keep_raw_copy: bool = False,
    lowercase_paths: bool = False,
) -> dict[str, Any]:
    """
    Build/update an incremental `.bz2` FastDL mirror folder!
    Uses `.sparta_fastdl_manifest.json` (SHA-256) so unchanged files are skipped instantly!
    """
    src_root = Path(cstrike_dir).resolve()
    out_root = Path(out_fastdl_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    manifest_p = out_root / MANIFEST_NAME
    old_manifest: dict[str, str] = {}
    if manifest_p.is_file():
        try:
            old_manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        except Exception:
            old_manifest = {}

    scan = scan_cstrike_for_fastdl(src_root)
    new_manifest: dict[str, str] = {}
    compressed_now = 0
    skipped_unchanged = 0
    raw_bytes_total = 0
    bz2_bytes_total = 0

    need_raw = keep_raw_copy or (not compress_bz2)
    for item in scan["files"]:
        src_f = Path(item["disk_path"])
        rel = item["rel_path"].lower() if lowercase_paths else item["rel_path"]
        raw_bytes_total += int(item["size"])
        digest = _sha256_file(src_f)
        new_manifest[rel] = digest

        dst_bz2 = out_root / f"{rel}.bz2"
        dst_raw = out_root / rel

        unchanged = (
            old_manifest.get(rel) == digest
            and ((not compress_bz2) or dst_bz2.is_file())
            and ((not need_raw) or dst_raw.is_file())
        )
        if unchanged:
            skipped_unchanged += 1
            if dst_bz2.is_file():
                bz2_bytes_total += dst_bz2.stat().st_size
            elif dst_raw.is_file():
                bz2_bytes_total += dst_raw.stat().st_size
            continue

        dst_raw.parent.mkdir(parents=True, exist_ok=True)
        raw_data = src_f.read_bytes()
        if compress_bz2:
            c_bytes = bz2.compress(raw_data, compresslevel=9)
            atomic_write_bytes(dst_bz2, c_bytes, create_backup=False)
            bz2_bytes_total += len(c_bytes)
        if keep_raw_copy or not compress_bz2:
            shutil.copy2(src_f, dst_raw)
            if not compress_bz2:
                bz2_bytes_total += len(raw_data)
        compressed_now += 1

    atomic_write_bytes(manifest_p, json.dumps(new_manifest, indent=2, ensure_ascii=False).encode("utf-8"), create_backup=False)
    saved_mb = max(0.0, (raw_bytes_total - bz2_bytes_total) / (1024 * 1024))
    ratio_pct = round((1.0 - (bz2_bytes_total / float(max(1, raw_bytes_total)))) * 100.0, 1) if raw_bytes_total > 0 else 0.0

    return {
        "ok": True,
        "out_dir": str(out_root),
        "total_files": len(scan["files"]),
        "compressed_now": compressed_now,
        "skipped_unchanged": skipped_unchanged,
        "raw_mb": round(raw_bytes_total / (1024 * 1024), 2),
        "bz2_mb": round(bz2_bytes_total / (1024 * 1024), 2),
        "saved_mb": round(saved_mb, 2),
        "ratio_pct": ratio_pct,
    }


def probe_live_fastdl_url(
    base_url: str,
    rel_paths: list[str],
    timeout_sec: float = 6.0,
    max_workers: int = 6,
) -> dict[str, Any]:
    """
    Concurrently probe a live `sv_downloadurl` using HTTP HEAD requests for each file (`.bz2` first,
    then raw fallback), reporting 200 OK / 404 / 403 / 503 and response latency!
    """
    base = (base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ValueError("URL FastDL должен начинаться с http:// или https://")

    def _head_one(rel: str) -> dict[str, Any]:
        rel_clean = rel.replace("\\", "/").lstrip("/")
        quoted = urllib.parse.quote(rel_clean, safe="/")
        t0 = time.perf_counter()

        for kind, suffix in (("bz2", ".bz2"), ("raw", "")):
            url = f"{base}/{quoted}{suffix}"
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Half-Life/1.1.2.7 SPARTA-FastDL-Check"})
            try:
                from sparta_studio.core.v35_updates_presets import urlopen_tls

                with urlopen_tls(req, timeout=timeout_sec) as resp:
                    ms = int(round((time.perf_counter() - t0) * 1000))
                    clen = int(resp.headers.get("Content-Length") or 0)
                    return {
                        "rel_path": rel_clean,
                        "status": int(resp.status),
                        "mode": kind,
                        "ok": 200 <= int(resp.status) < 300,
                        "ms": ms,
                        "size_kb": round(clen / 1024.0, 1),
                        "note": f"200 OK ({kind})",
                    }
            except urllib.error.HTTPError as he:
                if kind == "bz2" and he.code == 404:
                    continue  # try raw fallback
                ms = int(round((time.perf_counter() - t0) * 1000))
                note = f"HTTP {he.code}"
                if he.code == 404:
                    note = "404 Нет на FastDL!"
                elif he.code in (429, 503):
                    note = f"{he.code} Лимит Nginx (Rate-Limit!)"
                elif he.code == 403:
                    note = "403 Доступ запрещён"
                return {
                    "rel_path": rel_clean,
                    "status": int(he.code),
                    "mode": kind,
                    "ok": False,
                    "ms": ms,
                    "size_kb": 0.0,
                    "note": note,
                }
            except Exception as ex:
                ms = int(round((time.perf_counter() - t0) * 1000))
                return {
                    "rel_path": rel_clean,
                    "status": 0,
                    "mode": kind,
                    "ok": False,
                    "ms": ms,
                    "size_kb": 0.0,
                    "note": f"Ошибка сети: {str(ex)[:60]}",
                }
        return {"rel_path": rel_clean, "status": 404, "mode": "none", "ok": False, "ms": 0, "size_kb": 0.0, "note": "404 Нет на FastDL!"}

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(12, int(max_workers)))) as ex:
        for res in ex.map(_head_one, rel_paths):
            results.append(res)

    ok_bz2 = sum(1 for r in results if r["ok"] and r["mode"] == "bz2")
    ok_raw = sum(1 for r in results if r["ok"] and r["mode"] == "raw")
    failed = sum(1 for r in results if not r["ok"])
    return {
        "ok": True,
        "base_url": base,
        "results": results,
        "total": len(results),
        "ok_bz2": ok_bz2,
        "ok_raw": ok_raw,
        "failed": failed,
    }
