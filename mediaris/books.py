"""Аудиокниги: какие файлы - одна книга, кто автор и чтец, главы, сколько осталось. Книга хранится там же, где подкасты: pods.sub = 5."""
import json
import os
import re
import subprocess
import time

from .base import AUDIO, HOME, ext, fold
from .scan import _first, folder_cover, key, picture_of, save_cover, walk

KIND = 5
USUAL = ("Audiobooks", "Аудиокниги", "Аудіокниги", "Hörbücher", "Audiolibros", "Livres audio", "Audiolibri", "Audiobooki", "Audiolivros", "Sesli kitaplar")
ALONE = {"m4b"}  # такой файл - книга сам по себе, где бы он ни лежал
PART = re.compile(r"(?i)^(?:cd|dvd|disc|disk|диск|часть|частина|part|teil|том|tom|vol(?:ume)?|книга|book|mp3)[\s._-]*\d{1,3}\b|^\d{1,3}$")


def guess_folders():
    """Папки, которые люди обычно заводят под книги."""
    out = []
    for top in (HOME, *(os.path.join(HOME, n) for n in ("Music", "Музыка", "Музика", "Musik", "Música", "Musique", "Musica", "Muzyka", "Müzik"))):
        out += [p for p in (os.path.join(top, n) for n in USUAL) if os.path.isdir(p)]
    return out


def order(path):
    """«Глава 2» раньше «Главы 10»."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|\D+", path.casefold())]


def is_book_file(path, folders):
    """Этот файл - книга, в музыке ему делать нечего."""
    return ext(path) in ALONE or any(path.startswith(os.path.join(os.path.expanduser(f), "")) for f in folders)


def group(files, folders):
    """Файлы -> книги: {место книги: [файлы по порядку]}. Место - папка или сам файл."""
    tops = {os.path.realpath(os.path.expanduser(f)) for f in folders}
    out = {}
    for path in files:
        folder = os.path.dirname(path)
        spot = folder
        if ext(path) in ALONE:
            spot = path
        else:
            while PART.match(os.path.basename(spot)) and os.path.realpath(os.path.dirname(spot)) not in tops and os.path.realpath(spot) not in tops:
                spot = os.path.dirname(spot)  # «CD1», «Часть 2» - куски одной книги
            if os.path.realpath(folder) in tops:
                spot = path  # файл прямо в папке с книгами
        out.setdefault(spot, []).append(path)
    for spot, paths in list(out.items()):
        paths.sort(key=order)
        if len(paths) > 1 and all(ext(p) in ALONE for p in paths):
            del out[spot]
            out.update({p: [p] for p in paths})
    return out


def split_name(name):
    """«Автор - Книга», «Книга (читает Имя)», «Автор_Книга_2019»."""
    name = re.sub(r"[_]+", " ", name).strip()
    reader = re.search(r"(?i)[\[(]\s*(?:чит(?:ает|ал|ала|ець)?|исп(?:олнитель)?|озвуч\w*|read by|gelesen von|narrated by|lu par|narrado por|czyta)[\s.:]*([^\])]+)[\])]", name)
    name = re.sub(r"\s*[\[(][^\])]*[\])]\s*", " ", name)
    name = re.sub(r"\s+(?:19|20)\d\d$", "", name).strip(" -–—.")
    parts = re.split(r"\s+[-–—]\s+", name, maxsplit=1)
    return (parts[0].strip() if len(parts) == 2 else "", parts[-1].strip(), reader[1].strip() if reader else "")


def inner_chapters(path):
    """Главы внутри файла: [{time, title}]."""
    try:
        done = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", path], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        rows = json.loads(done.stdout or b"{}").get("chapters") or []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    out = [{"time": round(float(c.get("start_time") or 0), 2), "title": ((c.get("tags") or {}).get("title") or "").strip() or str(i)} for i, c in enumerate(rows, 1)]
    return out if len(out) > 1 else []


def read(spot, paths, folders, memo):
    """Всё о книге: из подписей файлов, а чего в них нет - из названий папок."""
    import mutagen
    rows, tags_all, full = [], [], {}
    for i, path in enumerate(paths, 1):
        try:
            easy = mutagen.File(path, easy=True)
        except Exception:
            easy = None
        tags = (easy.tags if easy is not None else None) or {}
        info = os.stat(path)
        tags_all.append(tags)
        name = os.path.splitext(os.path.basename(path))[0].replace("_", " ").strip()
        rows.append({"path": path, "title": _first(tags, "title", "Title") or name, "name": name, "duration": float(getattr(getattr(easy, "info", None), "length", 0) or 0), "size": info.st_size,
                     "mtime": info.st_mtime, "number": i, "marks": ""})
    if ext(paths[0]) in ("m4b", "m4a"):  # у MP4 чтец, описание и автор лежат в полных подписях
        try:
            full = mutagen.File(paths[0]).tags or {}
        except Exception:
            full = {}

    def common(*names):
        """Подпись, одинаковая у большинства файлов."""
        words = [w for w in (_first(t, *names) for t in tags_all) if w]
        best = max(set(words), key=words.count) if words else ""
        return best if best and words.count(best) * 2 > len(paths) else ""

    def deep(name):
        try:
            value = full.get(name)
        except (KeyError, ValueError):
            return ""
        value = value[0] if isinstance(value, list) and value else value
        return (value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value or "")).strip()
    place = os.path.splitext(os.path.basename(spot))[0] if os.path.isfile(spot) else os.path.basename(spot)
    writer, name, reader = split_name(place)
    tops = {os.path.realpath(os.path.expanduser(f)) for f in folders}
    above = os.path.dirname(spot)
    if not writer and os.path.realpath(above) not in tops and any(os.path.realpath(above).startswith(t + os.sep) for t in tops):
        writer = os.path.basename(above)  # «Автор/Книга»
    album = common("album", "Album")
    title = album or (rows[0]["title"] if len(paths) == 1 and _first(tags_all[0], "title", "Title") else "") or name
    author = common("albumartist", "album artist") or common("artist", "Artist", "Author") or writer
    reader = common("composer", "Composer") or deep("\xa9nrt") or deep("\xa9wrt") or deep("----:com.apple.iTunes:NARRATOR") or reader
    if fold(reader) == fold(author):
        reader = ""
    if len({r["title"] for r in rows}) < len(rows) or len(rows) > 1 and all(fold(r["title"]) == fold(title) for r in rows):
        for r in rows:  # у всех частей одна подпись: имена файлов говорят больше
            r["title"] = r["name"]
    for r in rows:
        if fold(r["title"]).isdigit():
            r["title"] = f"№ {int(r['title'])}"
    if len(rows) == 1 or any(r["duration"] > 2400 for r in rows):
        for r in rows:
            r["marks"] = json.dumps(inner_chapters(r["path"]), ensure_ascii=False) if len(rows) == 1 or r["duration"] > 2400 else ""
            r["marks"] = "" if r["marks"] == "[]" else r["marks"]
    data = picture_of(paths[0])
    cover = save_cover(data, key(data[:4096].hex() + str(len(data)))) if data else ""
    cover = cover or folder_cover(os.path.dirname(paths[0]), memo) or (folder_cover(spot, memo) if os.path.isdir(spot) else "")
    words = deep("ldes") or deep("desc") or deep("\xa9cmt") or common("comment", "description")
    for side in () if os.path.isfile(spot) else ("desc.txt", "description.txt", "описание.txt", "about.txt"):
        try:
            with open(os.path.join(spot, side), "rb") as f:
                raw = f.read(20000)
            words = raw.decode("utf-8") if _utf(raw) else raw.decode("cp1251", "replace")
            break
        except OSError:
            continue
    year = common("date", "year", "originaldate")
    found = re.search(r"\d{4}", year)
    return {"title": title, "author": author, "voice": reader, "descr": words, "image": cover, "year": int(found[0]) if found else 0, "genre": common("genre", "Genre"), "rows": rows}


def _utf(raw):
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def scan(db, folders, music, tell=lambda **k: None):
    """Сверяет книги с дисками. Место, на котором остановились, переживает переименование подписей и новые главы."""
    result = {"added": 0, "removed": 0}
    files = [(p, i) for p, i in walk(folders, AUDIO)]
    have = {p for p, _i in files}
    files += [(p, i) for p, i in walk(music, ALONE) if p not in have]
    stamps = {p: f"{i.st_mtime:.0f}-{i.st_size}" for p, i in files}
    books = group([p for p, _i in files], folders)
    known = {r.feed: r for r in db.all("SELECT id, feed, etag, image FROM pods WHERE sub=?", KIND)}
    memo, now = {}, time.time()
    fresh = []
    for spot, paths in books.items():
        print_ = key("|".join(f"{p}{stamps[p]}" for p in paths))
        old = known.get("book:" + spot)
        if not old or old.etag != print_ or old.image and not os.path.exists(old.image):
            fresh.append((spot, paths, print_, old))
    for n, (spot, paths, print_, old) in enumerate(fresh, 1):
        try:
            b = read(spot, paths, folders, memo)
        except Exception as error:
            print("books:", spot, error, file=__import__("sys").stderr)
            continue
        whole = dict(title=b["title"], author=b["author"], voice=b["voice"], descr=b["descr"], image=b["image"], year=b["year"], cats=b["genre"], link=spot, etag=print_, serial=1,
                     search=fold(b["title"], b["author"], b["voice"], b["genre"]), sub=KIND, bell=0)
        db.run("BEGIN IMMEDIATE")
        try:
            if old:
                ident = old.id
                db.run(f"UPDATE pods SET {','.join(k + '=?' for k in whole)} WHERE id=?", *whole.values(), ident)
            else:
                ident = db.insert("pods", feed="book:" + spot, added=now, **whole)
            for r in b["rows"]:
                db.run("""INSERT INTO episodes(pod,guid,title,descr,url,mime,size,duration,date,image,season,number,kind,link,marks,map,words,people,search,seen)
                    VALUES(?,?,?,'',?,'',?,?,?,?,0,?,'book','',?,'','','',?,?) ON CONFLICT(pod,guid) DO UPDATE SET title=excluded.title, size=excluded.size, duration=excluded.duration,
                    date=excluded.date, image=excluded.image, number=excluded.number, marks=excluded.marks, search=excluded.search""",
                       ident, r["path"], r["title"], r["path"], r["size"], r["duration"], r["number"], b["image"], r["number"], r["marks"], fold(r["title"]), now)
            names = {r["path"] for r in b["rows"]}
            for e in db.all("SELECT id, guid FROM episodes WHERE pod=?", ident):
                if e.guid not in names:
                    db.run("DELETE FROM marks WHERE episode=?", e.id)
                    db.run("DELETE FROM episodes WHERE id=?", e.id)
            db.run("COMMIT")
        except BaseException:
            db.run("ROLLBACK")
            raise
        result["added"] += 1
        tell(stage="books", done=n, total=len(fresh))
    ready = [os.path.join(os.path.expanduser(f), "") for f in [*folders, *music] if os.path.isdir(os.path.expanduser(f)) and any(p.startswith(os.path.expanduser(f)) for p in stamps)]
    chosen = [os.path.join(os.path.expanduser(f), "") for f in [*folders, *music]]
    for feed, old in known.items():  # отключённый диск - не повод забывать книгу
        spot = feed[5:]
        if spot not in books and (any(spot.startswith(r) for r in ready) or not any(spot.startswith(c) for c in chosen)):
            forget(db, old.id)
            result["removed"] += 1
    return result


def forget(db, ident):
    db.run("DELETE FROM marks WHERE episode IN (SELECT id FROM episodes WHERE pod=?)", ident)
    db.run("DELETE FROM episodes WHERE pod=?", ident)
    db.run("DELETE FROM pods WHERE id=?", ident)


LIST = """SELECT p.*, count(e.id) n, sum(e.duration) whole, sum(CASE WHEN e.done=1 THEN e.duration ELSE min(e.position, e.duration) END) heard, max(e.last) last,
    min(e.done) finished FROM pods p JOIN episodes e ON e.pod=p.id WHERE p.sub=5 """


def listing(db, search="", sort="last", state="", limit=-1, author=None):
    cond, args = "", []
    for word in fold(search).split():
        cond += " AND p.search LIKE ?"
        args.append(f"%{word}%")
    if author is not None:
        cond += " AND p.author=?"
        args.append(author)
    having = {"now": "HAVING finished=0 AND heard>30", "new": "HAVING finished=0 AND heard<=30", "done": "HAVING finished=1"}.get(state, "")
    by = {"last": "coalesce(max(e.last), 0) DESC, p.added DESC", "title": "p.title COLLATE NOCASE", "author": "p.author COLLATE NOCASE, p.year, p.title COLLATE NOCASE",
          "added": "p.added DESC", "long": "whole DESC"}[sort]
    return db.all(LIST + f"{cond} GROUP BY p.id {having} ORDER BY {by} LIMIT {int(limit)}", *args)


def one(db, ident):
    return db.one(LIST + "AND p.id=? GROUP BY p.id", ident)


def spot(db, ident):
    """Откуда слушать дальше: начатая глава, иначе следующая за последней прослушанной, иначе первая."""
    return (db.one("SELECT * FROM episodes WHERE pod=? AND done=0 AND position>0 ORDER BY last DESC LIMIT 1", ident)
            or db.one("""SELECT * FROM episodes WHERE pod=? AND done=0 AND number>coalesce((SELECT max(number) FROM episodes WHERE pod=? AND done=1), 0)
                ORDER BY number LIMIT 1""", ident, ident)
            or db.one("SELECT * FROM episodes WHERE pod=? AND done=0 ORDER BY number LIMIT 1", ident)
            or db.one("SELECT * FROM episodes WHERE pod=? ORDER BY number LIMIT 1", ident))


def rewind(gap):
    """Чем дольше перерыв, тем дальше назад: вспомнить, на чём остановились."""
    return 3 if gap < 1800 else 10 if gap < 86400 else 20 if gap < 7 * 86400 else 40
