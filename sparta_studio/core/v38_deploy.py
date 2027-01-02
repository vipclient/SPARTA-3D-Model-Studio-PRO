"""Safe upload of game content to a CS 1.6 server and its FastDL folder over SFTP.

Order of work: compare -> back up every file that will change -> upload under temporary names and verify SHA-256 ->
swap all files at once. Until the swap the players see nothing; a failure during the swap restores what was replaced.
Every upload leaves a journal with the old files, so it can be undone later.
"""

from __future__ import annotations

import bz2
import hashlib
import json
import posixpath
import re
import shlex
import socket
import stat
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from sparta_studio.app_info import atomic_write_bytes

CONTENT_DIRS = ("models", "sprites", "sound", "maps", "gfx", "overviews", "events", "media")
CONTENT_EXT = {".mdl", ".spr", ".wav", ".mp3", ".bsp", ".res", ".txt", ".tga", ".bmp", ".wad", ".sc", ".jpg", ".png", ".nav"}
TMP_NEW, TMP_OLD = ".sparta-new", ".sparta-old"
CHUNK = 256 * 1024
Progress = Callable[[int, int, str], None]


class UnknownHost(Exception):
    """First connection to a server: the user must confirm the key fingerprint."""

    def __init__(self, host: str, fingerprint: str, key) -> None:
        super().__init__(f"Сервер {host} ещё не знаком программе. Отпечаток ключа: {fingerprint}")
        self.host, self.fingerprint, self.key = host, fingerprint, key


class DeployError(RuntimeError):
    pass


class DeployCancelled(DeployError):
    pass


@dataclass
class Target:
    host: str
    user: str
    remote_root: str
    port: int = 22
    key_path: str = ""
    fastdl_root: str = ""
    bz2: bool = True

    def clean(self) -> "Target":
        self.host = re.sub(r"^\w+://", "", self.host.strip()).rstrip("/")
        self.user = self.user.strip()
        self.remote_root = _remote_dir(self.remote_root, "папку cstrike на сервере")
        self.fastdl_root = _remote_dir(self.fastdl_root, "папку FastDL") if self.fastdl_root.strip() else ""
        if not self.host or not self.user:
            raise ValueError("Укажите адрес сервера и имя пользователя SSH.")
        if not 0 < int(self.port) < 65536:
            raise ValueError("Порт SSH должен быть от 1 до 65535.")
        return self


def _remote_dir(path: str, what: str) -> str:
    path = path.strip().replace("\\", "/")
    if not path.startswith("/") or ".." in path.split("/"):
        raise ValueError(f"Укажите полный путь на {what}, например /home/hlds/cstrike.")
    path = posixpath.normpath(path)
    if path.count("/") < 2:
        raise ValueError(f"Путь «{path}» слишком короткий: укажите {what}, а не системную папку.")
    return path


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def fingerprint(key) -> str:
    import base64
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def trust_host(target: Target, key, known_hosts: Path) -> None:
    """Remember the key after the user confirmed the fingerprint."""
    import paramiko
    known_hosts.parent.mkdir(parents=True, exist_ok=True)
    keys = paramiko.HostKeys(str(known_hosts)) if known_hosts.is_file() else paramiko.HostKeys()
    keys.add(_host_id(target), key.get_name(), key)
    keys.save(str(known_hosts))


def _host_id(t: Target) -> str:
    return t.host if int(t.port) == 22 else f"[{t.host}]:{t.port}"


class Remote:
    """One SFTP session."""

    def __init__(self, target: Target, password: str, known_hosts: Path, timeout: float = 15.0) -> None:
        import paramiko

        class Ask(paramiko.MissingHostKeyPolicy):
            def missing_host_key(self, _client, _name, key):
                raise UnknownHost(target.host, fingerprint(key), key)

        self.target = target.clean()
        self._no_exec = False
        self._ssh = paramiko.SSHClient()
        if known_hosts.is_file():
            self._ssh.load_host_keys(str(known_hosts))
        self._ssh.set_missing_host_key_policy(Ask())
        key_path = target.key_path.strip()
        if key_path and not Path(key_path).is_file():
            raise ValueError(f"Файл ключа не найден: {key_path}")
        try:
            self._ssh.connect(
                target.host, int(target.port), target.user, password=None if key_path else password, key_filename=key_path or None,
                passphrase=password if key_path and password else None, timeout=timeout, banner_timeout=timeout, auth_timeout=timeout,
                allow_agent=False, look_for_keys=False,
            )
            self._ssh.get_transport().set_keepalive(20)
            self.sftp = self._ssh.open_sftp()
            self.sftp.get_channel().settimeout(60)
        except UnknownHost:
            self._ssh.close()
            raise
        except paramiko.BadHostKeyException as exc:
            self._ssh.close()
            raise DeployError(
                f"Ключ сервера {target.host} изменился. Так бывает после переустановки системы, но так же выглядит подмена сервера.\n"
                f"Новый отпечаток: {fingerprint(exc.key)}\nСверьте его у хостера. Подключение не выполнено."
            ) from exc
        except paramiko.PasswordRequiredException as exc:
            self._ssh.close()
            raise DeployError("Ключ защищён паролем. Введите его в поле «Пароль».") from exc
        except paramiko.AuthenticationException as exc:
            self._ssh.close()
            raise DeployError("Сервер не принял имя пользователя, пароль или ключ.") from exc
        except (paramiko.SSHException, socket.error, EOFError) as exc:
            self._ssh.close()
            raise DeployError(f"Не удалось подключиться к {target.host}:{target.port}. Проверьте адрес, порт SSH и что сервер включён.\n{exc}") from exc

    def close(self) -> None:
        self._ssh.close()

    def __enter__(self) -> "Remote":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def stat(self, path: str):
        try:
            return self.sftp.stat(path)
        except FileNotFoundError:
            return None

    def names(self, folder: str) -> list[str]:
        try:
            return self.sftp.listdir(folder)
        except FileNotFoundError:
            return []

    def read(self, path: str) -> bytes:
        with self.sftp.open(path, "rb") as fh:
            fh.prefetch()
            return fh.read()

    def write(self, path: str, data: bytes) -> None:
        with self.sftp.open(path, "wb") as fh:
            fh.set_pipelined(True)
            for i in range(0, len(data), CHUNK):
                fh.write(data[i : i + CHUNK])

    def sha(self, path: str) -> str:
        """Hash on the server when a shell is allowed, otherwise by reading the file back."""
        if not self._no_exec:
            try:
                _in, out, _err = self._ssh.exec_command("sha256sum -- " + shlex.quote(path), timeout=60)
                out.channel.settimeout(60)
                text = out.read().decode("ascii", "replace").strip().lstrip("\\")
                if out.channel.recv_exit_status() == 0 and re.match(r"[0-9a-f]{64}\b", text):
                    return text[:64]
            except Exception:       # noqa: BLE001  SFTP-only accounts answer in many different ways
                pass
            self._no_exec = True
        return _sha(self.read(path))

    def make_dirs(self, folder: str, stop: str) -> list[str]:
        """Create missing folders below ``stop``; returns the new ones."""
        todo = []
        while folder != stop and len(folder) > len(stop) and self.stat(folder) is None:
            todo.append(folder)
            folder = posixpath.dirname(folder)
        for d in reversed(todo):
            self.sftp.mkdir(d, 0o755)
        return todo

    def swap(self, tmp: str, path: str) -> None:
        try:
            self.sftp.posix_rename(tmp, path)
            return
        except FileNotFoundError:
            raise
        except IOError:
            pass
        # Servers without the posix-rename extension refuse to overwrite: move the old file aside first
        old = path + TMP_OLD
        had = self.stat(path) is not None
        if had:
            self.remove(old)
            self.sftp.rename(path, old)
        try:
            self.sftp.rename(tmp, path)
        except IOError:
            if had:
                self.sftp.rename(old, path)
            raise
        if had:
            self.remove(old)

    def remove(self, path: str) -> None:
        try:
            self.sftp.remove(path)
        except FileNotFoundError:
            pass


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------

def collect_local(source: str | Path) -> tuple[list[tuple[str, Path]], list[tuple[str, str]]]:
    """Content files of a cstrike-like folder: ``([(relative path, file)], [(path, why skipped)])``."""
    root = Path(source).resolve()
    if (root / "cstrike").is_dir():
        root = root / "cstrike"
    if not root.is_dir():
        raise FileNotFoundError(f"Папка не найдена: {root}")
    if not any((root / d).is_dir() for d in CONTENT_DIRS) and not any(root.glob("*.wad")):
        raise ValueError("В папке нет models, sprites, sound или maps. Выберите папку, которая повторяет cstrike.")
    take, skip = [], []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        top = rel.split("/", 1)[0]
        if p.is_symlink():
            skip.append((rel, "ссылка на другой файл"))
        elif "/" not in rel and p.suffix.lower() == ".wad" or top in CONTENT_DIRS and p.suffix.lower() in CONTENT_EXT:
            if not rel.isascii() or " " in rel:
                skip.append((rel, "в имени пробел или нелатинские буквы, игра такой файл не скачает"))
            else:
                take.append((rel, p))
        else:
            skip.append((rel, "плагины и настройки отправляются отдельно" if top == "addons" or p.suffix.lower() in (".cfg", ".ini", ".amxx") else "не игровой файл"))
    if not take:
        raise ValueError("В папке нет файлов, которые можно отправить на сервер.")
    return take, skip


def build_plan(remote: Remote, files: list[tuple[str, Path]], progress_cb: Progress | None = None, cancel_event=None) -> list[dict[str, Any]]:
    """Compare local files with the server. Status: new | changed | same."""
    t = remote.target
    for root, what in ((t.remote_root, "Папка сервера"), (t.fastdl_root, "Папка FastDL")):
        if root:
            st = remote.stat(root)
            if st is None or not stat.S_ISDIR(st.st_mode):
                raise DeployError(f"{what} не найдена на сервере: {root}")
    if not {"models", "maps", "liblist.gam"} & set(remote.names(t.remote_root)):
        raise DeployError(f"{t.remote_root} не похожа на папку cstrike: в ней нет models, maps и liblist.gam.")
    plan: list[dict[str, Any]] = []
    listing: dict[str, list[str]] = {}

    def check(side: str, root: str, rel: str, path: Path, packed: bool) -> None:
        target = posixpath.join(root, rel + (".bz2" if packed else ""))
        folder, name = posixpath.split(target)
        if folder not in listing:
            listing[folder] = remote.names(folder)
        plain = _sha_file(path)
        data = bz2.compress(path.read_bytes(), 9) if packed else None
        new_sha = _sha(data) if packed else plain
        size = len(data) if packed else path.stat().st_size
        item = {"side": side, "rel": rel, "remote": target, "root": root, "local": str(path), "packed": packed, "size": size, "sha": new_sha,
                "status": "new", "old_size": 0, "old_sha": "", "mode": 0, "note": ""}
        twin = "" if name in listing[folder] else next((n for n in listing[folder] if n.lower() == name.lower()), "")
        st = remote.stat(target) if twin or name in listing[folder] else None       # a Windows server finds the twin itself
        if st is not None:
            if not stat.S_ISREG(st.st_mode):
                raise DeployError(f"На сервере вместо файла папка: {target}")
            old = remote.sha(target)
            item.update(old_size=st.st_size, old_sha=old, mode=stat.S_IMODE(st.st_mode), status="same" if old == new_sha else "changed")
            if packed and old != new_sha:
                try:
                    if _sha(bz2.decompress(remote.read(target))) == plain:
                        item["status"] = "same"
                except (OSError, ValueError, EOFError):
                    pass
        elif twin:
            item["note"] = f"на сервере уже есть «{twin}»: имя отличается регистром букв"
        plan.append(item)

    for i, (rel, path) in enumerate(files):
        if cancel_event is not None and cancel_event.is_set():
            raise DeployCancelled("Проверка отменена. На сервере ничего не менялось.")
        if progress_cb is not None:
            progress_cb(i, len(files), rel)
        check("server", t.remote_root, rel, path, False)
        if t.fastdl_root:
            if t.fastdl_root != t.remote_root:
                check("fastdl", t.fastdl_root, rel, path, False)
            if t.bz2:
                check("fastdl", t.fastdl_root, rel, path, True)
    return plan


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------

def _save_journal(folder: Path, journal: dict[str, Any]) -> None:
    atomic_write_bytes(folder / "journal.json", json.dumps(journal, ensure_ascii=False, indent=1).encode("utf-8"), create_backup=False)


def list_history(history_dir: str | Path) -> list[dict[str, Any]]:
    """All uploads, the newest first."""
    out = []
    for f in Path(history_dir).glob("*/journal.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
            out.append({**j, "folder": str(f.parent)})
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda j: j.get("time", ""), reverse=True)


# ---------------------------------------------------------------------------
# Upload and undo
# ---------------------------------------------------------------------------

def _put_checked(remote: Remote, tmp: str, data: bytes, sha: str, like) -> None:
    remote.write(tmp, data)
    if remote.sha(tmp) != sha:
        raise DeployError(f"Файл дошёл до сервера с ошибкой: {tmp}. Проверьте свободное место на сервере.")
    try:
        remote.sftp.chmod(tmp, stat.S_IMODE(like.st_mode) if like is not None and stat.S_ISREG(like.st_mode) else 0o644)
        if like is not None:
            remote.sftp.chown(tmp, like.st_uid, like.st_gid)
    except IOError:
        pass            # not the owner: the file keeps the rights of the SSH user


def execute_plan(
    remote: Remote, plan: list[dict[str, Any]], history_dir: str | Path, progress_cb: Progress | None = None, cancel_event=None,
) -> dict[str, Any]:
    """Upload new and changed files. Either everything is replaced or the server stays as it was."""
    items = [dict(i) for i in plan if i["status"] in ("new", "changed")]
    if not items:
        raise ValueError("Отправлять нечего: на сервере уже такие же файлы.")
    if len({i["remote"] for i in items}) != len(items):
        raise ValueError("Два файла ведут в одно место на сервере. Проверьте папки.")
    t = remote.target
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = Path(history_dir) / f"{stamp}_{re.sub(r'[^A-Za-z0-9.-]', '_', t.host)}"
    n = 1
    while folder.exists():
        n += 1
        folder = folder.with_name(f"{stamp}-{n}_{re.sub(r'[^A-Za-z0-9.-]', '_', t.host)}")
    (folder / "old").mkdir(parents=True)
    for k, it in enumerate(items):
        it["backup"] = f"old/{k:04d}_{posixpath.basename(it['remote'])}" if it["status"] == "changed" else ""
        it["done"] = False
    journal = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "target": asdict(t), "state": "started", "items": items, "new_dirs": []}
    _save_journal(folder, journal)
    total, step = len(items) * 3, 0

    def tick(text: str) -> None:
        nonlocal step
        step += 1
        if progress_cb is not None:
            progress_cb(step, total, text)

    def stop_here() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DeployCancelled("Отправка отменена. На сервере ничего не изменилось.")

    uploaded: list[str] = []
    try:
        for it in items:
            stop_here()
            if it["backup"]:
                data = remote.read(it["remote"])
                if _sha(data) != it["old_sha"]:
                    raise DeployError(f"{it['rel']}: файл на сервере изменился после проверки. Нажмите «Проверить» ещё раз.")
                atomic_write_bytes(folder / it["backup"], data, create_backup=False)
            elif remote.stat(it["remote"]) is not None:
                raise DeployError(f"{it['rel']}: файл появился на сервере после проверки. Нажмите «Проверить» ещё раз.")
            tick("Копия: " + it["rel"])
        for it in items:
            stop_here()
            data = Path(it["local"]).read_bytes()
            if it["packed"]:
                data = bz2.compress(data, 9)
            if _sha(data) != it["sha"]:
                raise DeployError(f"{it['rel']}: файл на диске изменился после проверки. Нажмите «Проверить» ещё раз.")
            parent = posixpath.dirname(it["remote"])
            made = remote.make_dirs(parent, it["root"])
            if made:
                journal["new_dirs"] += made
                _save_journal(folder, journal)
            uploaded.append(it["remote"] + TMP_NEW)
            _put_checked(remote, it["remote"] + TMP_NEW, data, it["sha"], remote.stat(it["remote"]) or remote.stat(parent))
            tick("Загрузка: " + it["rel"])
        stop_here()
    except BaseException as exc:
        clean = _cleanup(remote, uploaded, journal["new_dirs"])
        journal["state"] = "cancelled"
        _save_journal(folder, journal)
        if isinstance(exc, DeployError):
            raise
        raise DeployError(
            f"Отправка прервана: {exc}\nФайлы игры на сервере не менялись."
            + ("" if clean else f" Могли остаться временные файлы *{TMP_NEW}, их можно удалить.")
        ) from exc

    journal["state"] = "swapping"
    _save_journal(folder, journal)
    try:
        for it in items:
            remote.swap(it["remote"] + TMP_NEW, it["remote"])
            it["done"] = True
            _save_journal(folder, journal)
            tick("Замена: " + it["rel"])
        for it in items:
            if remote.sha(it["remote"]) != it["sha"]:
                raise DeployError(f"{it['rel']}: проверка после замены не прошла.")
    except BaseException as exc:
        try:
            back = _restore(remote, folder, journal, force_restore_mismatch=True)
            _cleanup(remote, uploaded + [i["remote"] + TMP_OLD for i in items], [])
        except Exception:       # noqa: BLE001  the link is down: the journal stays for a later undo
            raise DeployError(
                f"Связь пропала во время замены файлов: {exc}\nЧасть файлов уже новая. Откройте «Прошлые отправки» и нажмите «Откатить»."
            ) from exc
        journal["state"] = "partial" if back["conflicts"] else "failed"
        _save_journal(folder, journal)
        extra = f" Конфликтов: {len(back['conflicts'])} — можно повторить откат." if back["conflicts"] else ""
        raise DeployError(f"Замена не удалась: {exc}\nПрежние файлы возвращены ({back['restored'] + back['removed']}).{extra}") from exc
    journal["state"] = "done"
    _save_journal(folder, journal)
    return {"folder": str(folder), "uploaded": len(items), "new": sum(i["status"] == "new" for i in items),
            "changed": sum(i["status"] == "changed" for i in items), "bytes": sum(i["size"] for i in items)}


def _cleanup(remote: Remote, temps: list[str], dirs: list[str]) -> bool:
    ok = True
    for p in temps:
        try:
            remote.remove(p)
        except Exception:       # noqa: BLE001
            ok = False
    for d in sorted(dirs, key=len, reverse=True):
        try:
            remote.sftp.rmdir(d)
        except Exception:       # noqa: BLE001  not empty or already gone
            pass
    return ok


def _restore(
    remote: Remote,
    folder: Path,
    journal: dict[str, Any],
    progress_cb: Progress | None = None,
    *,
    force_restore_mismatch: bool = False,
    cancel_event=None,
) -> dict[str, Any]:
    """Return every file that still is what we uploaded; a file changed by somebody later is left alone."""
    out: dict[str, Any] = {"restored": 0, "removed": 0, "kept": 0, "conflicts": []}
    items = journal["items"]
    for i, it in enumerate(items):
        if cancel_event is not None and cancel_event.is_set():
            raise DeployCancelled("Откат остановлен пользователем.")
        if progress_cb is not None:
            progress_cb(i, len(items), it["rel"])
        st = remote.stat(it["remote"])
        now = remote.sha(it["remote"]) if st is not None else ""
        if now == it["old_sha"]:
            out["kept"] += 1            # the swap never reached this file
        elif now == "" and it["backup"] or now == it["sha"] or force_restore_mismatch:
            if it["backup"]:
                data = (folder / it["backup"]).read_bytes()
                if _sha(data) != it["old_sha"]:
                    raise DeployError(f"Копия файла {it['rel']} на этом компьютере повреждена.")
                tmp = it["remote"] + TMP_NEW
                _put_checked(remote, tmp, data, it["old_sha"], st)
                if it.get("mode"):
                    try:
                        remote.sftp.chmod(tmp, it["mode"])
                    except IOError:
                        pass
                remote.swap(tmp, it["remote"])
                out["restored"] += 1
            else:
                remote.remove(it["remote"])
                out["removed"] += 1
        else:
            out["conflicts"].append(it["remote"])
    _cleanup(remote, [i["remote"] + TMP_NEW for i in items] + [i["remote"] + TMP_OLD for i in items], journal.get("new_dirs", []))
    return out


def rollback(remote: Remote, history_folder: str | Path, progress_cb: Progress | None = None, cancel_event=None) -> dict[str, Any]:
    """Undo one upload by its journal."""
    folder = Path(history_folder)
    journal = json.loads((folder / "journal.json").read_text(encoding="utf-8"))
    if (journal["target"]["host"], int(journal["target"]["port"])) != (remote.target.host, int(remote.target.port)):
        raise DeployError(f"Эта отправка была на другой сервер: {journal['target']['host']}.")
    if journal["state"] not in ("done", "swapping", "partial"):
        raise DeployError("Откатывать нечего: эта отправка не меняла файлы сервера или уже отменена.")
    res = _restore(remote, folder, journal, progress_cb, cancel_event=cancel_event)
    journal["state"] = "partial" if res["conflicts"] else "rolled_back"
    _save_journal(folder, journal)
    return res


# ---------------------------------------------------------------------------
# Whole operations for the worker thread: each opens its own session
# ---------------------------------------------------------------------------

def run_check(target: Target, password: str, known_hosts: Path, source: str | Path, progress_cb: Progress | None = None, cancel_event=None) -> dict[str, Any]:
    files, skipped = collect_local(source)
    with Remote(target, password, known_hosts) as r:
        return {"plan": build_plan(r, files, progress_cb, cancel_event), "skipped": skipped}


def run_upload(target: Target, password: str, known_hosts: Path, plan: list[dict[str, Any]], history_dir: Path,
               progress_cb: Progress | None = None, cancel_event=None) -> dict[str, Any]:
    with Remote(target, password, known_hosts) as r:
        return execute_plan(r, plan, history_dir, progress_cb, cancel_event)


def run_rollback(target: Target, password: str, known_hosts: Path, folder: str | Path, progress_cb: Progress | None = None, cancel_event=None) -> dict[str, Any]:
    with Remote(target, password, known_hosts) as r:
        return rollback(r, folder, progress_cb, cancel_event)


__all__ = [
    "DeployCancelled", "DeployError", "Remote", "Target", "UnknownHost", "build_plan", "collect_local", "execute_plan", "fingerprint",
    "list_history", "rollback", "run_check", "run_rollback", "run_upload", "trust_host",
]
