"""Подключённые серверы: проверка связи, содержимое, отчёты о просмотре."""
import json
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Gio, GLib, Gtk

from . import base, servers
from .base import _
from .engine import Media
from .net import NetError
from .servers import Item


def ask(app, work, done, fail=None):
    """Работа в фоне; done(результат) или fail(ошибка) - в главном потоке."""
    def run():
        try:
            return work(), None
        except NetError as error:
            return None, error
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            return None, NetError(_("Сервер прислал непонятный ответ") + f" ({type(error).__name__})")
    app.background(run, lambda r: (fail(r[1]) if fail else app.toast(str(r[1]))) if r[1] else done(r[0]))


class Hub:
    FRESH = 300

    def __init__(self, app):
        self.app, self.db = app, app.db
        if not app.settings["client_id"]:
            app.settings.put("client_id", servers.new_client())
        self.client = app.settings["client_id"]
        self.watchers, self.found = [], []
        self.searching = self.searched = False
        self.line = ThreadPoolExecutor(1, "report")   # отчёты уходят строго по очереди
        self.servers = []
        self.reload()
        self.now = None
        self._beat = 0
        p = app.player
        p.connect("media", lambda *_a: self._media())
        p.connect("state", lambda *_a: self._state())
        GLib.timeout_add_seconds(10, self._tick)

    def reload(self):
        """Список серверов по настройкам: выключенный Lampac остаётся в памяти программы, но не работает; то же на языках, где его нет."""
        have, s = {x.id: x for x in self.servers}, self.app.settings
        rows = [r for r in self.db.all("SELECT * FROM servers ORDER BY added") if r.kind in servers.MAKERS and (r.kind != "lampac" or s["lampac_on"] and base.lampa())]
        self.servers = [have.get(r.id) or self._ready(servers.make(r, self.client)) for r in rows]
        for x in self.servers:
            if x.kind == "lampac":
                x.extra["catalog_own"] = s["catalog_key"].strip()
        self.changed()

    @staticmethod
    def _ready(server):
        server.libs, server.parts, server.at, server.busy = [], [], 0, False
        return server

    def changed(self):
        for s in self.servers:
            s.twin = any(o is not s and o.kind == s.kind for o in self.servers)
        for call in list(self.watchers):
            call()

    def get(self, ident):
        return next((s for s in self.servers if s.id == ident), None)

    # ---- список серверов ---------------------------------------------------------
    def add(self, row):
        """Новый сервер или новый вход на прежний."""
        fresh = servers.make({"id": 0, **row}, self.client)
        old = next((s for s in self.servers if self.same(s, row)), None)
        facts = dict(kind=fresh.kind, name=fresh.name, url=fresh.url, user=fresh.user, token=fresh.token, extra=json.dumps(fresh.extra))
        if old:
            self.db.run("UPDATE servers SET kind=?, name=?, url=?, user=?, token=?, extra=? WHERE id=?", *facts.values(), old.id)
            fresh.id = old.id
            self.servers[self.servers.index(old)] = self._ready(fresh)
        else:
            fresh.id = self.db.insert("servers", **facts, added=time.time())
            self.servers.append(self._ready(fresh))
        self.found = [f for f in self.found if not self.same(fresh, f)]
        if fresh.kind == "lampac":
            fresh.extra["catalog_own"] = self.app.settings["catalog_key"].strip()
            self.app.settings.put("lampac_on", True)
        self.load(fresh)
        return fresh

    @staticmethod
    def same(server, row):
        if server.kind != row["kind"]:
            return False
        mine, other = server.extra, row.get("extra") or {}
        for name in ("machine", "UDN"):
            if mine.get(name) and other.get(name):
                return mine[name] == other[name]
        return server.url.rstrip("/") == (row.get("url") or "").rstrip("/")

    def save(self, server):
        self.db.run("UPDATE servers SET url=?, name=?, user=?, token=?, extra=? WHERE id=?", server.url, server.name, server.user, server.token,
                    json.dumps(server.extra), server.id)

    def rename(self, server, name):
        server.name = name
        server.extra["named"] = True
        self.save(server)
        self.changed()

    def remove(self, server):
        self.servers.remove(server)
        self.db.run("DELETE FROM servers WHERE id=?", server.id)
        self.db.run("DELETE FROM remote WHERE server=?", server.id)
        self.db.run("DELETE FROM later WHERE server=?", server.id)
        self.changed()

    # ---- содержимое -----------------------------------------------------------------
    def refresh(self, force=False):
        for s in self.servers:
            if force or time.time() - s.at > self.FRESH:
                self.load(s)

    def load(self, server):
        if server.busy:
            return
        server.busy = True
        self.changed()

        def work():
            before = (server.url, json.dumps(server.extra))
            if server.kind == "share" and not server.check():
                self._silent(server.url)
            if server.check():
                libs = server.libraries()
                return libs, server.home(), before
            return server.libs, server.parts, before

        def done(result):
            server.busy, server.at = False, time.time()
            server.libs, server.parts = result[0], result[1]
            if result[2] != (server.url, json.dumps(server.extra)):
                self.save(server)
            self.changed()

        def fail(error):
            server.busy, server.at = False, time.time()
            server.problem = str(error)
            self.changed()
        ask(self.app, work, done, fail)

    def search(self, text, line):
        """line(сервер, находки) - по мере ответов."""
        for s in self.servers:
            if s.searches and s.state == "on":
                ask(self.app, lambda s=s: s.search(text), lambda rows, s=s: line(s, rows), lambda _e: None)

    def discover(self, asked=True):
        if self.searching or not asked and not self.app.settings["net_search"]:
            return
        self.searching = True
        self.changed()

        def found(row):
            GLib.idle_add(add, row, priority=GLib.PRIORITY_DEFAULT)

        def add(row):
            if row["kind"] == "lampac" and (not base.lampa() or not self.app.settings["lampac_on"] or any(s.kind == "lampac" for s in self.servers)):
                return False
            if not any(self.same(s, row) for s in self.servers) and not any(f["mark"] == row["mark"] for f in self.found):
                self.found.append(row)
                self.changed()
            return False

        def done(_r):
            self.searching, self.searched = False, True
            self.changed()
        ask(self.app, lambda: servers.discover(found), done, done)

    # ---- подключение общих папок ---------------------------------------------------------
    @staticmethod
    def _silent(uri):
        """Пробует подключить папку без вопросов: пароль может уже лежать в связке ключей."""
        import threading
        gate = threading.Event()
        operation = Gio.MountOperation()
        operation.connect("ask-password", lambda o, *_a: o.reply(Gio.MountOperationResult.ABORTED))
        operation.connect("ask-question", lambda o, *_a: o.reply(Gio.MountOperationResult.ABORTED))

        def go():
            Gio.File.new_for_uri(uri).mount_enclosing_volume(0, operation, None, lambda f, r: (_finish(f, r), gate.set()))
            return False
        GLib.idle_add(go, priority=GLib.PRIORITY_DEFAULT)
        gate.wait(15)

    def mount(self, uri, done):
        """Подключает папку; о пароле спрашивает обычное окно GNOME. done("" или текст ошибки)."""
        operation = Gtk.MountOperation(parent=self.app.window)
        Gio.File.new_for_uri(uri).mount_enclosing_volume(0, operation, None, lambda f, r: done(_finish(f, r)))

    # ---- просмотр --------------------------------------------------------------------------
    def media(self, server, item, quality=None):
        """Item -> то, что умеет играть проигрыватель. Может обратиться к серверу, поэтому вызывается в фоне."""
        quality = self.app.settings["net_quality"] if quality is None else quality
        uri = server.stream(item, quality)
        extra = {"net": item, "server": server}
        if item["type"] == "track":
            return Media("track", uri, item.title, item.artist or "", item.cover or "", item.ref, item.duration or 0, extra={
                **extra, "album": item.album or "", "albumartist": item.artist or "", "year": item.year, "codec": item.codec or "", "rate": 0, "bits": 0,
                "bitrate": item.bitrate or 0, "genre": ""})
        if item["type"] == "episode":
            sub = f"{item.show} · {item.season}×{item.episode or 0:02}"
        else:
            sub = str(item.year or server.title)
        return Media("video", uri, item.title, sub, item.wide or item.cover or "", item.ref, item.duration or 0, extra=extra)

    def play(self, server, items, at=0, restart=False, quality=None):
        """Очередь с сервера; остановка в прошлый раз - из ответа сервера или из своей памяти."""
        item = items[at]

        def work():
            return [self.media(server, i, quality) for i in items]

        ask(self.app, work, lambda medias: self.start(medias, at, item, restart))

    def start(self, medias, at, item, restart=False):
        w = self.app.window
        if self.app.settings["resume"] and not restart and item["type"] != "track":
            spot = self.position(item)
            if spot > 30:
                medias[at].start = spot - 3
                from .base import clock
                GLib.timeout_add(900, lambda: w.stage.say(f"{_('Продолжаю с')} {clock(spot)}", 2.2) and False)
        self.app.settings["shuffle"] = False
        if item["type"] == "track":
            self.app.player.play(medias, at)
        else:
            w.start(medias, at)

    def position(self, item):
        known = self.db.one("SELECT * FROM remote WHERE ref=?", item.ref)
        server = self.get(item["server"])
        if server and server.reports:
            return 0 if item.watched else item.position or 0
        return known.position if known and not known.watched else 0

    def overlay(self, items):
        """Серверам без памяти (DLNA, папки) подставляет места остановки, которые помнит сама программа."""
        known = {}
        refs = [i.ref for i in items if i.playable]
        for start in range(0, len(refs), 400):
            some = refs[start:start + 400]
            for r in self.db.all(f"SELECT * FROM remote WHERE ref IN ({','.join('?' * len(some))})", *some):
                known[r.ref] = r
        for i in items:
            r = known.get(i.ref)
            if r:
                i["position"], i["watched"] = r.position, bool(r.watched)
                i["duration"] = i.duration or r.duration
        return items

    def going(self, limit=12):
        """Начатое на серверах - для «Продолжить просмотр» на главной."""
        out = []
        for r in self.db.all("SELECT * FROM remote WHERE position>30 AND watched=0 ORDER BY last DESC LIMIT ?", limit):
            if self.get(r.server):
                out.append(Item(json.loads(r.item), position=r.position, duration=r.duration, last=r.last))
        return out

    def place(self, media, position, duration, seen):
        item = media.extra["net"]
        if item["type"] == "track":
            return
        item["position"], item["watched"], item["duration"] = 0 if seen else position, seen, duration
        if seen:
            from . import later
            later.done(self.app, item)
        self.db.run("INSERT OR REPLACE INTO remote VALUES(?,?,?,?,?,?,?)", item.ref, item["server"], json.dumps(item), 0 if seen else position,
                    duration, int(seen), time.time())

    def mark(self, server, items, seen, done=None):
        for i in items:
            i["watched"], i["position"] = seen, 0
            self.db.run("INSERT OR REPLACE INTO remote VALUES(?,?,?,0,?,?,?)", i.ref, server.id, json.dumps(i), i.duration or 0, int(seen), time.time())
        ask(self.app, lambda: [server.mark(i, seen) for i in items], lambda _r: done and done())

    # ---- отчёты серверу ------------------------------------------------------------------------
    def _send(self, now, state, position):
        server, item, length = now["server"], now["item"], now["length"] or now["item"].duration or 0

        def go():
            try:
                server.report(item, state, position, length)
            except Exception as error:
                print("report:", type(error).__name__, file=sys.stderr)
        self.line.submit(go)

    def _media(self):
        p = self.app.player
        m, old = p.current, self.now
        if old:
            self._send(old, "stopped", old["time"])
        self.now = None
        if m and m.extra.get("net") and m.extra.get("server"):
            self.now = {"server": m.extra["server"], "item": m.extra["net"], "media": m, "time": 0, "length": 0, "paused": False, "sent": False}
            if m.kind == "video" and "late" not in m.extra:
                server, item = self.now["server"], self.now["item"]

                def got(result):
                    m.extra["marks"] = result[1]
                    m.extra["subs"] = result[0]
                    if p.current is m and p.active:
                        p.outer_subs()
                ask(self.app, lambda: server.extras(item), got, lambda _e: None)

    def _state(self):
        p, now = self.app.player, self.now
        if not now or p.current is not now["media"] or not p.active:
            return
        now["length"] = p.duration or now["length"]
        if not now["sent"]:
            now["sent"] = True
            self._send(now, "start", p.time)
        elif p.paused != now["paused"]:
            self._send(now, "paused" if p.paused else "playing", p.time)
        now["paused"] = p.paused

    def _tick(self):
        p, now = self.app.player, self.now
        if now and p.current is now["media"] and p.active and not p.paused:
            self._send(now, "playing", p.time)
        return True

    def follow(self, t):
        if self.now and not self.now.get("done"):
            self.now["time"] = t

    def whole(self, media):
        """Досмотрено или дослушано до конца."""
        server, item = media.extra["server"], media.extra["net"]
        if self.now and self.now["media"] is media:
            self.now["time"], self.now["done"] = self.now["length"] or media.duration, True

        def go():
            try:
                server.report(item, "whole", media.duration, media.duration) if server.kind == "subsonic" else server.mark(item, True)
            except Exception as error:
                print("report:", type(error).__name__, file=sys.stderr)
        self.line.submit(go)

    def close(self):
        if self.now:
            self._send(self.now, "stopped", self.now["time"])
        self.line.shutdown(wait=True)


def _finish(file, result):
    try:
        file.mount_enclosing_volume_finish(result)
        return ""
    except GLib.Error as error:
        if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
            return ""
        if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED):
            return _("Нет поддержки сетевых папок. Установите пакеты gvfs-backends и gvfs-fuse")
        return error.message
