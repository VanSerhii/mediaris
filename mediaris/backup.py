"""Всё своё - одним файлом: настройки, серверы, ТВ, подписки, любимое, история и закладки. И обратно, на этот или другой компьютер."""
import hashlib
import io
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile
import time
import zipfile

from . import VERSION, base
from .base import _

FORM = 1
MARK = b"MEDIARIS-LOCKED-1\n"  # зашифрованный файл начинается с этой строки
WAIT = os.path.join(base.DATA, "bring")  # сюда кладётся то, что встанет на место при следующем запуске
SAFE = os.path.join(base.DATA, "before")  # что было до переноса
LOCAL = ("width", "height", "maximized", "last_page", "audio_device", "mini_video", "mini_audio", "scale_base")  # относится к одному компьютеру
SECRETS = ("subs_key", "subs_user", "catalog_key", "sync_token", "pin")
PATHS = {"tracks": ("path",), "videos": ("path",), "playlist_items": ("path",), "resume": ("path",), "history": ("ref",), "timers": ("file",), "sources": ("url",),
         "episodes": ("file", "url", "guid"), "pods": ("link", "feed", "image")}
COUNTS = (("servers", "SELECT count(*) FROM servers"), ("tv", "SELECT count(*) FROM sources"), ("pods", "SELECT count(*) FROM pods WHERE sub=1"), ("books", "SELECT count(*) FROM pods WHERE sub=5"),
          ("lists", "SELECT count(*) FROM playlists"), ("loved", "SELECT (SELECT count(*) FROM tracks WHERE fav>0)+(SELECT count(*) FROM channels WHERE fav>0)+(SELECT count(*) FROM stations WHERE fav>0)"),
          ("history", "SELECT count(*) FROM history"))


class Trouble(Exception):
    """Понятная человеку причина."""


def usual_name():
    return time.strftime("mediaris-%Y-%m-%d.mediaris")


def _openssl(data, password, back):
    """Шифр AES-256 системным OpenSSL. Пароль уходит через трубу: в списке процессов его не видно."""
    read, write = os.pipe()
    os.write(write, password.encode() + b"\n")
    os.close(write)
    try:
        done = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "600000", *(["-d"] if back else ["-salt"]), "-pass", f"fd:{read}"],
                              input=data, capture_output=True, pass_fds=(read,), timeout=120)
    except FileNotFoundError:
        raise Trouble(_("Для пароля нужна программа openssl, а её в системе нет")) from None
    finally:
        os.close(read)
    if done.returncode:
        raise Trouble(_("Пароль не подошёл") if back else _("Не удалось зашифровать файл"))
    return done.stdout


def save(target, db_path, settings, keys=True, password=""):
    """Собрать файл. keys - вместе с паролями и ключами серверов."""
    with tempfile.TemporaryDirectory(prefix="mediaris-") as folder:
        copy = os.path.join(folder, "mediaris.db")
        con = sqlite3.connect(db_path, timeout=20)
        try:
            con.execute("VACUUM INTO ?", (copy,))  # цельный снимок, даже если программа в это время пишет
        finally:
            con.close()
        con = sqlite3.connect(copy, isolation_level=None)
        try:
            con.execute("DELETE FROM epg")  # программа передач скачается заново
            con.execute("UPDATE sources SET epg_updated=0, updated=0")
            con.execute("DELETE FROM timers WHERE state!='wait'")
            con.execute("DELETE FROM episodes WHERE pod IN (SELECT id FROM pods WHERE sub=0) AND position=0 AND done=0 AND last=0 AND later=0 AND id NOT IN (SELECT episode FROM marks)")
            con.execute("UPDATE pods SET etag='', modified='', checked=0")
            if not keys:
                con.execute("DELETE FROM servers")
                con.execute("DELETE FROM sources")
                con.execute("DELETE FROM channels")
            counts = {name: con.execute(sql).fetchone()[0] for name, sql in COUNTS}
            con.execute("VACUUM")
        finally:
            con.close()
        kept = {k: v for k, v in settings.items() if k not in LOCAL and (keys or k not in SECRETS)}
        about = {"form": FORM, "version": VERSION, "made": time.time(), "home": base.HOME, "host": platform.node(), "keys": bool(keys), "counts": counts}
        with open(copy, "rb") as f:
            about["sum"] = hashlib.sha256(f.read()).hexdigest()
        pack = io.BytesIO()
        with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("about.json", json.dumps(about, ensure_ascii=False, indent=1))
            z.writestr("settings.json", json.dumps(kept, ensure_ascii=False, indent=1))
            z.write(copy, "mediaris.db")
            logos = os.path.join(base.DATA, "logos")
            for name in sorted(os.listdir(logos)) if os.path.isdir(logos) else []:
                path = os.path.join(logos, name)
                if os.path.isfile(path) and os.path.getsize(path) < 2 << 20:
                    z.write(path, "logos/" + name)
        data = pack.getvalue()
    if password:
        data = MARK + _openssl(data, password, False)
    base.write_atomic(target, data)
    os.chmod(target, 0o600)
    return counts


def locked(path):
    try:
        with open(path, "rb") as f:
            return f.read(len(MARK)) == MARK
    except OSError:
        return False


def look(path, password=""):
    """Открыть и проверить. -> (сведения, содержимое)."""
    try:
        if os.path.getsize(path) > 2 << 30:
            raise Trouble(_("Файл слишком большой, это не перенос Mediaris"))
        with open(path, "rb") as f:
            data = f.read()
    except OSError as error:
        raise Trouble(error.strerror or str(error)) from None
    if data.startswith(MARK):
        data = _openssl(data[len(MARK):], password, True)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            about = json.loads(z.read("about.json"))
            if about["form"] > FORM:
                raise Trouble(f"{_('Файл сделан в более новой версии')}: Mediaris {about['version']}. {_('Сначала обновите программу')}")
            if hashlib.sha256(z.read("mediaris.db")).hexdigest() != about["sum"]:
                raise Trouble(_("Файл повреждён"))
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError):
        raise Trouble(_("Пароль не подошёл") if password else _("Это не перенос Mediaris или файл повреждён")) from None
    return about, data


def _move_home(db_path, old, new):
    """Другое имя пользователя - другие пути. Заодно просим обойти папки заново: обложки остались на том компьютере."""
    con = sqlite3.connect(db_path, isolation_level=None)
    try:
        if old and old != new:
            for table, names in PATHS.items():
                for name in names:
                    for lead in ("", "book:"):
                        con.execute(f"UPDATE OR IGNORE {table} SET {name}=? || substr({name}, ?) WHERE {name} LIKE ? ESCAPE '\\'",
                                    (lead + new, len(lead + old) + 1, (lead + old).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"))
        con.execute("UPDATE tracks SET mtime=0")
        con.execute("UPDATE videos SET mtime=0")
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Trouble(_("Файл повреждён"))
    except sqlite3.DatabaseError:
        raise Trouble(_("Файл повреждён")) from None
    finally:
        con.close()


def prepare(path, password=""):
    """Разложить перенос рядом. На место он встанет при запуске, когда базу никто не держит."""
    about, data = look(path, password)
    shutil.rmtree(WAIT, ignore_errors=True)
    os.makedirs(WAIT, mode=0o700)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            with open(os.path.join(WAIT, "mediaris.db"), "wb") as f:
                f.write(z.read("mediaris.db"))
            settings = json.loads(z.read("settings.json"))
            old = about.get("home") or ""

            def moved(value):
                if isinstance(value, str) and old and (value == old or value.startswith(old + "/")):
                    return base.HOME + value[len(old):]
                return [moved(v) for v in value] if isinstance(value, list) else value
            settings = {k: moved(v) for k, v in settings.items() if k in base.DEFAULTS and k not in LOCAL}
            settings["dirs_ready"] = True
            for name in z.namelist():
                if name.startswith("logos/") and "/" not in name[6:] and name[6:] not in ("", ".", ".."):
                    os.makedirs(os.path.join(WAIT, "logos"), exist_ok=True)
                    with open(os.path.join(WAIT, "logos", name[6:]), "wb") as f:
                        f.write(z.read(name))
        _move_home(os.path.join(WAIT, "mediaris.db"), old, base.HOME)
        with open(os.path.join(WAIT, "settings.json"), "w") as f:
            json.dump(settings, f, ensure_ascii=False)
        with open(os.path.join(WAIT, "ready"), "w") as f:  # без этой отметки запуск ничего не тронет
            f.write(f"done {os.getpid()}")
    except BaseException:
        shutil.rmtree(WAIT, ignore_errors=True)
        raise
    return about


def _swap(source, keep):
    """Положить source на место, а то, что было, - в keep."""
    config, db = os.path.join(base.CONFIG, "settings.json"), os.path.join(base.DATA, "mediaris.db")
    if keep:
        shutil.rmtree(keep, ignore_errors=True)
        os.makedirs(keep, mode=0o700)
        if os.path.exists(db):  # в журнале WAL могут лежать последние записи
            con = sqlite3.connect(db, timeout=20)
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.close()
            shutil.copy2(db, os.path.join(keep, "mediaris.db"))
        if os.path.exists(config):
            shutil.copy2(config, os.path.join(keep, "settings.json"))
    here = {}
    try:
        with open(config) as f:
            here = {k: v for k, v in json.load(f).items() if k in LOCAL}
    except (OSError, ValueError):
        pass
    for tail in ("-wal", "-shm"):
        if os.path.exists(db + tail):
            os.unlink(db + tail)
    if os.path.exists(os.path.join(source, "mediaris.db")):
        os.makedirs(base.DATA, mode=0o700, exist_ok=True)
        os.replace(os.path.join(source, "mediaris.db"), db)
        os.chmod(db, 0o600)
    with open(os.path.join(source, "settings.json")) as f:
        base.write_atomic(config, json.dumps({**json.load(f), **here}, ensure_ascii=False, indent=1))
    if os.path.isdir(os.path.join(source, "logos")):
        shutil.copytree(os.path.join(source, "logos"), os.path.join(base.DATA, "logos"), dirs_exist_ok=True)


def settle():
    """При запуске, до открытия базы. -> 'done', 'back' или ''."""
    if not os.path.exists(os.path.join(WAIT, "ready")):
        return ""
    with open(os.path.join(WAIT, "ready")) as f:
        what, _s, pid = f.read().partition(" ")
    back = what == "back"
    try:  # прежняя копия программы ещё закрывается и держит базу
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            if int(pid) != os.getpid() and b"mediaris" in f.read():
                return ""
    except (OSError, ValueError):
        pass
    try:
        _swap(WAIT, "" if back else SAFE)
    except (OSError, ValueError, sqlite3.Error) as error:
        print("backup:", error)
        return ""
    finally:
        shutil.rmtree(WAIT, ignore_errors=True)
    if back:
        shutil.rmtree(SAFE, ignore_errors=True)
    return "back" if back else "done"


def can_undo():
    """Когда был перенос, если его ещё можно отменить."""
    path = os.path.join(SAFE, "settings.json")
    return os.path.getmtime(SAFE) if os.path.exists(path) and os.path.exists(os.path.join(SAFE, "mediaris.db")) else 0


def undo():
    shutil.rmtree(WAIT, ignore_errors=True)
    shutil.copytree(SAFE, WAIT)
    with open(os.path.join(WAIT, "ready"), "w") as f:
        f.write(f"back {os.getpid()}")
