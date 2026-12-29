"""Место на диске: что сколько занимает и что можно убрать. Медиатека, каналы, серверы, любимое и история не трогаются никогда."""
import os
import shutil
import sqlite3

from . import base
from .base import _

IMAGES = ("logos",)
REST = ("wave", "lyrics", "subs", "tables", "update", "crash")


def weigh(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def cache(*names):
    return sum(weigh(os.path.join(base.CACHE, n)) for n in names)


def guide(path):
    """(программа передач, пустое место, вся база): считает сама SQLite, отдельным подключением только на чтение."""
    whole = sum(os.path.getsize(path + x) for x in ("", "-wal") if os.path.exists(path + x))
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            free = con.execute("PRAGMA freelist_count").fetchone()[0] * con.execute("PRAGMA page_size").fetchone()[0]
            try:
                epg = con.execute("SELECT sum(pgsize) FROM dbstat WHERE name IN ('epg','epg_time') AND aggregate=1").fetchone()[0] or 0
            except sqlite3.OperationalError:  # SQLite собрана без dbstat - по длине текста
                epg = con.execute("SELECT sum(length(CAST(title AS BLOB)) + length(CAST(descr AS BLOB)) + 90) FROM epg").fetchone()[0] or 0
        finally:
            con.close()
        return epg, free, whole
    except sqlite3.Error:
        return 0, 0, whole


def measure(path):
    """Всё разом, в стороне от окна: {ключ: байты}."""
    from . import speech
    epg, free, whole = guide(path)
    out = {"epg": epg + free, "images": cache(*IMAGES), "frames": cache("frames"), "speech": weigh(speech.PLACE), "pods": weigh(os.path.join(base.DATA, "podcasts")), "rest": cache(*REST)}
    if base.lampa():
        out["lampa"] = cache("lampac")
    out["keep"] = max(0, whole - epg - free) + cache("covers", "thumbs") + (weigh(os.path.join(base.DATA, "lampac")) if base.lampa() else 0)
    return out


def names():
    """ключ: (коротко для рисунка, название строки, что будет после очистки)"""
    return {"epg": (_("Передачи"), _("Программа передач"), _("Загрузится снова при следующем обновлении каналов")),
            "images": (_("Картинки"), _("Картинки: афиши, логотипы, фото"), _("Появятся снова, когда понадобятся")),
            "speech": (_("Голос"), _("Голосовой поиск и ответы вслух"), _("Скачается снова, если нажать на микрофон")),
            "pods": (_("Подкасты"), _("Скачанные выпуски подкастов"), _("Подписки и места остановки сохранятся")),
            "lampa": ("Lampa", _("Временные файлы окна Lampa"), _("Вход, закладки и настройки Lampa останутся")),
            "frames": (_("Кадры"), _("Кадры для перемотки"), _("Появятся снова во время просмотра")),
            "rest": (_("Прочее"), _("Тексты песен, субтитры, волны, загрузки"), _("Найдутся и посчитаются заново")),
            "keep": (_("Медиатека"), _("Медиатека, каналы, любимое, история"), _("Это не удаляется"))}


def wipe(app, keys, done):
    """Удаляет выбранное. База сжимается отдельным процессом, чтобы окно не замерло."""
    def work():
        from . import speech
        for key in keys:
            for folder in {"images": IMAGES, "frames": ("frames",), "rest": REST}.get(key, ()):
                shutil.rmtree(os.path.join(base.CACHE, folder), ignore_errors=True)
            if key == "pods":
                shutil.rmtree(os.path.join(base.DATA, "podcasts"), ignore_errors=True)
            if key == "speech":
                shutil.rmtree(speech.PLACE, ignore_errors=True)
            elif key == "lampa" and not app.client:  # при открытом окне чистит сам WebKit
                shutil.rmtree(os.path.join(base.CACHE, "lampac"), ignore_errors=True)

    def after(_r):
        if "pods" in keys:
            app.db.run("UPDATE episodes SET file=''")
            app.pods.tell()
        if "lampa" in keys and app.client:
            app.client.lighten()
        if "epg" in keys:
            app.work(["clean"], lambda _m: None, lambda: (app.guide_gone(), done()))
        else:
            done()
    app.background(work, after)


def clean(db):
    """Задание рабочему процессу: убрать программу передач и вернуть место диску."""
    db.run("DELETE FROM epg")
    db.run("UPDATE channels SET epg='' WHERE epg<>''")
    db.con.execute("VACUUM")
    db.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def trim(limit):
    """Держать картинок не больше limit мегабайт: сначала уходят те, что давно не показывали."""
    if not limit:
        return 0
    files, whole = [], 0
    for folder in IMAGES[:1]:
        for root, _dirs, names_ in os.walk(os.path.join(base.CACHE, folder)):
            for name in names_:
                path = os.path.join(root, name)
                try:
                    s = os.stat(path)
                except OSError:
                    continue
                files.append((max(s.st_atime, s.st_mtime), s.st_size, path))
                whole += s.st_size
    gone = 0
    if whole > limit << 20:
        for _when, size, path in sorted(files):
            if whole - gone <= (limit << 20) * .8:
                break
            try:
                os.unlink(path)
                gone += size
            except OSError:
                pass
    return gone
