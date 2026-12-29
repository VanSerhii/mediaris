"""Помощник плеера: возвращает выбранные раньше субтитры и находит, где заставка и титры, если сервер об этом не сказал."""
import json
import urllib.parse

from gi.repository import GLib

from . import net, subs
from .base import _
from .hub import ask
from .net import NetError
from .servers import number

BASE = "https://api.theintrodb.org/v4/media"  # открытая база меток, их ставят сами зрители
NAMES = {"intro": "intro", "recap": "recap", "credits": "credits", "preview": "preview"}


def place(media):
    """По каким номерам искать метки: каталог TMDB, а для серии ещё сезон и номер."""
    item = media.extra.get("net") or {}
    lampac, kind = item.get("kind") == "lampac", item.get("type")
    digits = lambda t: str(t or "")[1:] if str(t or "")[1:].isdigit() else ""
    if kind == "episode":
        ident = digits(item.get("showid")) if lampac else ""
        return {"tmdb_id": ident, "season": item.get("season"), "episode": item.get("episode")} if ident and item.get("season") and item.get("episode") else None
    if kind == "movie":
        ident = digits(item.get("id")) if lampac else str(item.get("tmdb") or "")
        return {"tmdb_id": ident} if ident.isdigit() else {"imdb_id": item["imdb"]} if str(item.get("imdb") or "").startswith("tt") else None
    return None


def read(data, duration):
    """Ответ базы -> [(начало, конец, вид)] в секундах. Пустое начало - от начала фильма, пустой конец - до конца."""
    out = []
    for name, kind in NAMES.items():
        for s in data.get(name) or []:
            a, b = number(s.get("start_ms")) / 1000, number(s.get("end_ms")) / 1000 if s.get("end_ms") else duration
            if 3 < b - a < 1500 and a < duration and (kind == "credits" or b < duration * .9):
                out.append((a, min(b, duration), kind))
    return sorted(out)


class Aid:
    def __init__(self, app):
        self.app, self.media, self.memory = app, None, {}
        app.player.connect("state", lambda *_a: self._state())

    def _state(self):
        p = self.app.player
        m = p.current
        if m is None:
            self.media = None
        elif m is not self.media and p.active and m.kind == "video":
            self.media = m
            path = subs.known(m)
            if path:
                p.add_subtitles(path, _("Из интернета"))
            GLib.timeout_add(2500, lambda: self._marks(m) and False)  # сначала пусть ответит сам сервер

    def _marks(self, m):
        p = self.app.player
        if p.current is not m or m.extra.get("marks") or not self.app.settings["skip_net"] or p.duration < 300:
            return
        query = place(m)
        if not query:
            return
        length = p.duration
        url = BASE + "?" + urllib.parse.urlencode({**query, "duration_ms": int(length * 1000)})

        def work():
            if url not in self.memory:
                try:
                    self.memory[url] = json.loads(net.fetch(url, subs.AGENT, 12, 1 << 20))
                except NetError as error:
                    if error.code != 404:
                        raise
                    self.memory[url] = {}
            return read(self.memory[url], length)

        def got(marks):
            if p.current is m and not m.extra.get("marks"):
                m.extra["marks"] = marks
        ask(self.app, work, got, lambda _e: None)
