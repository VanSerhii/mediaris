"""Текст песни: из файла .lrc рядом, из тегов или, по просьбе, с lrclib.net."""
import os
import re
import urllib.parse

from . import net
from .base import cache_path, key

_MARK = re.compile(r"\[(\d{1,3}):(\d{2}(?:[.:]\d{1,3})?)\]")


def parse(text):
    """Возвращает [(секунда или None, строка)]."""
    lines, shift = [], 0.0
    found = re.search(r"\[offset:\s*([+-]?\d+)\]", text)
    if found:
        shift = int(found[1]) / 1000
    for raw in text.splitlines():
        marks = _MARK.findall(raw)
        words = re.sub(r"<\d+:\d+(\.\d+)?>", "", _MARK.sub("", raw)).strip()
        if marks:
            lines += [(int(m) * 60 + float(s.replace(":", ".")) - shift, words) for m, s in marks]
        elif not re.match(r"^\[\w+:.*\]$", raw.strip()):
            lines.append((None, raw.strip()))
    if any(t is not None for t, _w in lines):
        return sorted((t, w) for t, w in lines if t is not None)
    while lines and not lines[-1][1]:
        lines.pop()
    return lines


def local(path):
    beside = os.path.splitext(path)[0] + ".lrc"
    saved = cache_path("lyrics", key(path) + ".lrc")
    for name in (beside, saved):
        try:
            with open(name, "rb") as f:
                data = f.read()
            try:
                return parse(data.decode("utf-8-sig"))
            except UnicodeDecodeError:
                return parse(data.decode("cp1251", "replace"))
        except OSError:
            continue
    try:
        import mutagen
        tags = mutagen.File(path).tags or {}
        for name in tags.keys():
            if str(name).startswith("USLT"):
                return parse(tags[name].text)
        for name in ("lyrics", "LYRICS", "unsyncedlyrics", "syncedlyrics", "\xa9lyr"):
            if name in tags:
                value = tags[name]
                return parse(str(value[0] if isinstance(value, list) else value))
    except Exception:
        pass
    return []


def online(path, title, artist, album, duration):
    """Уходят только название, исполнитель, альбом и длительность."""
    rows = net.fetch_json("https://lrclib.net/api/search?" + urllib.parse.urlencode(
        {"track_name": title, "artist_name": artist}), timeout=15)
    good = [r for r in rows if not duration or abs((r.get("duration") or 0) - duration) < 6]
    good.sort(key=lambda r: (not r.get("syncedLyrics"), (r.get("albumName") or "") != album))
    for row in good:
        text = row.get("syncedLyrics") or row.get("plainLyrics")
        if text:
            with open(cache_path("lyrics", key(path) + ".lrc"), "w") as f:
                f.write(text)
            return parse(text)
    return []
