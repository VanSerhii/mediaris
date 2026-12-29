"""Обход папок: теги, обложки, кадры из видео. Запускается отдельным процессом, окно не тормозит."""
import io
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .base import AUDIO, VIDEO, cache_path, ext, film_name, fold, key

COVERS = ("cover", "folder", "front", "album", "albumart", "обложка")


def walk(folders, kinds):
    seen = set()
    for top in folders:
        for folder, dirs, files in os.walk(os.path.expanduser(top), followlinks=True):
            real = os.path.realpath(folder)
            if real in seen:
                dirs[:] = []
                continue
            seen.add(real)
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in files:
                if ext(name) in kinds and not name.startswith("."):
                    path = os.path.join(folder, name)
                    try:
                        info = os.stat(path)
                    except OSError:
                        continue
                    if info.st_size > 1000:
                        yield path, info


def _first(tags, *names):
    for name in names:
        try:
            value = tags.get(name)
        except (KeyError, ValueError):
            continue
        if value:
            value = value[0] if isinstance(value, list) else value
            if str(value).strip():
                return unmess(str(value).strip())
    return ""


def unmess(text):
    """«Ãëàâà 1» -> «Глава 1»: старые MP3 подписаны в Windows-1251, а читаются как латиница."""
    high = sum("\xc0" <= c <= "\xff" or c in "\xa8\xb8" for c in text)
    letters = sum(c.isalpha() or c in "\xa8\xb8" for c in text)
    if high < 4 or high * 10 < letters * 7:
        return text
    try:
        return text.encode("latin-1").decode("cp1251")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _int(text):
    found = re.search(r"\d+", str(text or ""))
    return int(found[0]) if found else 0


def picture_of(path):
    """Встроенная обложка: байты или None."""
    import mutagen
    try:
        media = mutagen.File(path)
    except Exception:
        return None
    if media is None:
        return None
    pictures = getattr(media, "pictures", None)
    if pictures:
        return pictures[0].data
    tags = media.tags or {}
    try:
        for name in tags.keys():
            if str(name).startswith("APIC"):
                return tags[name].data
        if "covr" in tags and tags["covr"]:
            return bytes(tags["covr"][0])
        if "metadata_block_picture" in tags:
            import base64
            from mutagen.flac import Picture
            return Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
    except Exception:
        pass
    return None


def save_cover(data, ident, size=600):
    from PIL import Image
    target = cache_path("covers", ident + ".jpg")
    if os.path.exists(target):
        return target
    try:
        picture = Image.open(io.BytesIO(data) if isinstance(data, bytes) else data)
        picture = picture.convert("RGB")
        side = min(picture.size)
        if max(picture.size) / side < 1.25:  # почти квадрат - обрезаем до квадрата
            left, top = (picture.width - side) // 2, (picture.height - side) // 2
            picture = picture.crop((left, top, left + side, top + side))
        picture.thumbnail((size, size))
        picture.save(target + ".tmp", "JPEG", quality=90)
        os.replace(target + ".tmp", target)
        return target
    except Exception:
        return ""


_covers = threading.Lock()


def folder_cover(folder, memo):
    with _covers:  # песни альбома читаются в несколько потоков
        return _folder_cover(folder, memo)


def _folder_cover(folder, memo):
    if folder not in memo:
        memo[folder] = ""
        try:
            pictures = [n for n in os.listdir(folder) if ext(n) in ("jpg", "jpeg", "png", "webp")]
        except OSError:
            pictures = []
        best = [n for n in pictures if os.path.splitext(n)[0].casefold() in COVERS]
        best = best or [n for n in pictures if any(w in n.casefold() for w in COVERS)]
        best = best or (pictures if len(pictures) == 1 else [])
        if best:
            path = os.path.join(folder, sorted(best)[0])
            memo[folder] = save_cover(path, key(f"{path}{os.path.getmtime(path)}"))
    return memo[folder]


def read_track(path, info, memo):
    import mutagen
    try:
        media = mutagen.File(path, easy=True)
    except Exception:
        media = None
    tags = (media.tags if media is not None else None) or {}
    stem = os.path.splitext(os.path.basename(path))[0]
    folder = os.path.dirname(path)
    title = _first(tags, "title", "Title")
    artist = _first(tags, "artist", "Artist", "Author")
    album = _first(tags, "album", "Album")
    number = _int(_first(tags, "tracknumber", "Track"))
    if not title:
        found = re.match(r"^(\d{1,3})[\s._-]+(.+)$", stem)
        if found:
            number, stem = number or int(found[1]), found[2]
        if not artist and " - " in stem:
            artist, stem = (p.strip() for p in stem.split(" - ", 1))
        title = stem.replace("_", " ").strip()
    albumartist = _first(tags, "albumartist", "album artist", "Album Artist") or artist
    data = picture_of(path)
    cover = save_cover(data, key(data[:4096].hex() + str(len(data)))) if data else ""
    cover = cover or folder_cover(folder, memo)
    about = media.info if media is not None else None
    kind = ext(path).upper()
    row = dict(path=path, mtime=info.st_mtime, size=info.st_size, title=title, artist=artist,
               albumartist=albumartist, album=album, track=number, disc=_int(_first(tags, "discnumber", "Disc")),
               year=_int(_first(tags, "date", "year", "Year", "originaldate"))
               if re.search(r"\d{4}", _first(tags, "date", "year", "Year", "originaldate")) else 0,
               genre=_first(tags, "genre", "Genre"), duration=float(getattr(about, "length", 0) or 0), cover=cover,
               codec=kind, rate=int(getattr(about, "sample_rate", 0) or 0),
               bits=int(getattr(about, "bits_per_sample", 0) or 0), bitrate=int(getattr(about, "bitrate", 0) or 0))
    row["year"] = row["year"] if row["year"] < 3000 else int(str(row["year"])[:4])
    row["search"] = fold(title, artist, albumartist, album, row["genre"], row["year"] or "")
    return row


def probe(path, timeout=25):
    try:
        done = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
                              capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return json.loads(done.stdout or b"{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}


def grab(path, second, target, width=480, timeout=25):
    """Кадр из видео по ключевому кадру: быстро даже на больших файлах."""
    part = target + ".part.jpg"
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-noaccurate_seek", "-ss", f"{second:.2f}", "-i", path, "-frames:v", "1", "-an", "-sn",
                        "-vf", f"scale={width}:-2:out_range=full,format=yuvj420p", "-q:v", "4", part],
                       timeout=timeout, capture_output=True, stdin=subprocess.DEVNULL)
        if os.path.exists(part) and os.path.getsize(part) > 500:
            os.replace(part, target)
            return target
    except (OSError, subprocess.TimeoutExpired):
        pass
    if os.path.exists(part):
        os.unlink(part)
    return ""


def _brightness(path):
    from PIL import Image, ImageStat
    try:
        stat = ImageStat.Stat(Image.open(path).convert("L"))
        return stat.mean[0], stat.stddev[0]
    except Exception:
        return 0, 0


def read_video(path, info):
    data = probe(path)
    streams = data.get("streams", [])
    picture = next((s for s in streams if s.get("codec_type") == "video"
                    and not s.get("disposition", {}).get("attached_pic")), {})
    length = float(data.get("format", {}).get("duration") or 0)
    title, year, show, season, episode = film_name(path)
    thumb = ""
    ident = key(f"{path}{info.st_mtime}")
    beside = [os.path.splitext(path)[0] + s for s in (".jpg", "-poster.jpg", ".png")]
    beside = next((p for p in beside if os.path.exists(p)), "")
    if beside:
        thumb = save_cover(beside, ident, 720)
    if not thumb and picture:
        target = cache_path("thumbs", ident + ".jpg")
        for part in (0.12, 0.3, 0.5):  # чёрные и пустые кадры пропускаем
            thumb = grab(path, length * part, target) or thumb
            light, spread = _brightness(target) if thumb else (0, 0)
            if light > 22 and spread > 14:
                break
    row = dict(path=path, mtime=info.st_mtime, size=info.st_size, title=title, year=year, show=show, season=season,
               episode=episode, duration=length, width=int(picture.get("width") or 0),
               height=int(picture.get("height") or 0), vcodec=picture.get("codec_name", ""),
               hdr=int(picture.get("color_transfer") in ("smpte2084", "arib-std-b67")), thumb=thumb)
    row["search"] = fold(title, show, year or "", os.path.basename(path))
    return row


def scan(db, music, films, tell=lambda **k: None, books=()):
    """Сверяет базу с дисками. Возвращает счётчики добавленного и удалённого."""
    result = {"added": 0, "removed": 0, "errors": 0}
    now = time.time()
    for table, folders, kinds, reader in (("tracks", music, AUDIO, None), ("videos", films, VIDEO, None)):
        known = {r.path: r.mtime for r in db.all(f"SELECT path, mtime FROM {table}")}
        files = list(walk(folders, kinds))
        if table == "tracks":  # книги живут в своём разделе
            from .books import is_book_file
            files = [f for f in files if not is_book_file(f[0], books)]
        fresh = [(p, i) for p, i in files if known.get(p) != i.st_mtime]
        alive = {p for p, _i in files}
        # отключённый диск не повод забыть медиатеку: удаляем только там, где папка доступна
        ready = [os.path.join(os.path.expanduser(f), "") for f in folders
                 if os.path.isdir(os.path.expanduser(f)) and any(p.startswith(os.path.expanduser(f)) for p in alive)]
        gone = [p for p in known if p not in alive and
                (any(p.startswith(r) for r in ready)
                 or not any(p.startswith(os.path.join(os.path.expanduser(f), "")) for f in folders))]
        for path in gone:
            db.run(f"DELETE FROM {table} WHERE path=?", path)
        result["removed"] += len(gone)
        memo = {}
        work = (lambda job: read_track(*job, memo)) if table == "tracks" else (lambda job: read_video(*job))
        threads = 4 if table == "tracks" else max(1, min(4, (os.cpu_count() or 2) // 2))
        with ThreadPoolExecutor(threads) as pool:
            batch, done = [], 0
            for row in pool.map(lambda job: _safe(work, job), fresh):
                done += 1
                if row is None:
                    result["errors"] += 1
                else:
                    batch.append(row)
                if len(batch) >= (50 if table == "tracks" else 1) or done == len(fresh):
                    _store(db, table, batch, now)
                    result["added"] += len(batch)
                    batch = []
                    tell(stage=table, done=done, total=len(fresh))
    return result


def _safe(work, job):
    try:
        return work(job)
    except Exception as error:
        print("scan:", job[0], error, file=__import__("sys").stderr)
        return None


def _store(db, table, rows, now):
    if not rows:
        return
    names = list(rows[0])
    sets = ",".join(f"{n}=excluded.{n}" for n in names if n != "path")
    sql = (f"INSERT INTO {table}({','.join(names)},added) VALUES({','.join('?' * len(names))},?) "
           f"ON CONFLICT(path) DO UPDATE SET {sets}")
    db.run("BEGIN IMMEDIATE")
    db.con.executemany(sql, [(*r.values(), min(now, r["mtime"]) if table == "tracks" else now) for r in rows])
    db.run("COMMIT")
