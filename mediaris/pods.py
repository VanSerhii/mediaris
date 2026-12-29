"""Подкасты в работающей программе: запуск выпусков, место остановки, скорость, загрузки, проверка нового."""
import json
import os
import time

from gi.repository import Gio, GLib

from . import base, books, net, podcasts
from .base import _, clock, plural
from .engine import Media
from .net import NetError

SPEEDS = (.8, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5)


def speed_text(v):
    return f"{v:.2f}".rstrip("0").rstrip(".") + "×"


class Pods:
    """Один на программу. watchers(номер выпуска или 0) - что-то изменилось, перерисуйтесь."""

    def __init__(self, app):
        self.app, self.watchers, self.loads, self.queue, self.now, self.asking = app, [], {}, [], None, False
        self.alone = 0  # какой выпуск только что начали: его слова и главы уже ищутся
        p = app.player
        p.connect("media", lambda *_a: self._media())
        p.connect("position", self._position)
        p.connect("state", lambda *_a: self._playing() and self.tell(self._playing()))

    def tell(self, ident=0):
        for call in list(self.watchers):
            call(ident)

    def row(self, ident):
        return self.app.db.one(podcasts.JOIN + "WHERE e.id=?", ident)

    def _playing(self):
        m = self.app.player.current
        return m.extra.get("episode", 0) if m else 0

    # ---- запуск --------------------------------------------------------------------
    def book(self, row, spot=None):
        """Глава аудиокниги. spot - откуда; иначе с места остановки, и чем дольше перерыв, тем дальше назад."""
        s = self.app.settings
        end = (row.duration or 0) - 5
        start = spot if spot is not None else max(0, row.position - (books.rewind(time.time() - (row.last or 0)) if s["book_back"] else 3)) if 5 < row.position < (end if end > 0 else 1e9) else 0
        return Media("episode", row.url, row.title, row.pod_title, row.image or row.pod_image or "", f"book:{row.pod}", row.duration or 0, start=start,
                     extra={"episode": row.id, "book": row.pod, "pod": row.pod, "album": row.pod_title, "speed": row.pod_speed or s["book_speed"], "number": row.number, "words": "",
                            "place": lambda position, duration, seen, i=row.id: self.place(i, position, duration, seen)})

    def open_book(self, ident, spot=None):
        """Книга с этой главы и до конца."""
        p, now = self.app.player, self.app.player.current
        if now and now.extra.get("episode") == ident and p.active:
            if spot is None:
                return p.toggle()
            p.seek(spot)
            return p.paused and p.toggle()
        row = self.row(ident)
        if not row:
            return
        if not os.path.exists(row.url):
            return self.app.toast(_("Файл сейчас недоступен. Подключите диск, на котором лежит книга"))
        rows = [self.row(r.id) for r in self.app.db.all("SELECT id FROM episodes WHERE pod=? AND number>? ORDER BY number", row.pod, row.number)]
        self.app.settings["shuffle"] = False
        p.play([self.book(row, spot), *[self.book(r, 0) for r in rows]], 0)

    def media(self, row):
        if row.kind == "book":
            return self.book(row)
        s, file = self.app.settings, row.file if row.file and os.path.exists(row.file) else ""
        video = (row.mime or "").startswith("video") or os.path.splitext(row.url.split("?")[0])[1].lower() in (".mp4", ".m4v", ".mov", ".webm")
        end = (row.duration or 0) - 20
        start = max(0, row.position - 3) if row.position > 30 and (end <= 0 or row.position < end) else row.pod_head or 0
        extra = {} if file or not row.url.startswith("http") else {"late": self._straight, "renew": 1}
        return Media("video" if video else "episode", file or row.url, row.title, row.pod_title, row.image or row.pod_image or "", f"pod:{row.id}", row.duration or 0, start=start,
                     extra={**extra, "episode": row.id, "pod": row.pod, "album": row.pod_title, "speed": row.pod_speed or s["pod_speed"], "tail": row.pod_tail or 0, "date": row.date, "season": row.season,
                            "number": row.number, "words": row.words, "place": lambda position, duration, seen, i=row.id: self.place(i, position, duration, seen)})

    @staticmethod
    def _straight(media):
        """Перед запуском один раз проходим переадресации; дальше плеер ходит прямо туда, где лежит звук."""
        if media.extra.pop("direct", ""):  # этот адрес только что подвёл: узнаём заново
            net._final.pop(media.uri, None)
        try:
            media.extra["direct"] = net.final(media.uri)
        except (net.NetError, OSError, ValueError):
            pass  # попробует сам плеер, по исходному адресу

    def warm(self, row):
        """Страницу выпуска открыли: узнаём адрес заранее, тогда «Слушать» срабатывает быстрее."""
        if row and row.url.startswith("http") and not (row.file and os.path.exists(row.file)):
            self.app.background(lambda: _safe(lambda: net.final(row.url)), lambda _r: None)

    def play(self, rows, at=0):
        """rows - выпуски в том порядке, в каком слушать дальше."""
        rows = [r if "pod_title" in r.keys() else self.row(r.id) for r in rows]
        if not rows:
            return
        now = self.app.player.current
        if now and now.extra.get("episode") == rows[at].id:
            return self.app.player.toggle()
        self.app.settings["shuffle"] = False
        medias = [self.media(r) for r in rows]
        if medias[at].kind == "video":
            return self.app.window.start(medias, at, own=True)
        self.app.player.play(medias, at)

    def play_from(self, row):
        """Выпуск, а следом - следующие по порядку: у сериалов вперёд по сюжету, у остальных более новые."""
        if row.kind == "book":
            return self.open_book(row.id)
        rows = self.app.db.all(podcasts.JOIN + "WHERE e.pod=? AND e.id!=? AND e.done=0 AND e.date>=? AND e.kind!='trailer' ORDER BY e.date, e.id LIMIT 30", row.pod, row.id, row.date or 0)
        self.play([self.row(row.id), *rows], 0)

    def later(self, row, first=False):
        """В очередь, которая сейчас играет."""
        media, p = self.media(self.row(row.id)), self.app.player
        if not p.current:
            return p.play([media])
        p.enqueue([media], first)
        self.app.toast(_("Сыграет следующим") if first else _("Добавлено в очередь"))

    def _media(self):
        old, self.now = self.now, self._playing()
        for ident in {old, self.now} - {0, None}:
            self.tell(ident)
        m = self.app.player.current
        if not self.now:
            return
        row = self.row(self.now)
        if not row:
            return
        self.app.db.run("UPDATE episodes SET fresh=0, last=? WHERE id=?", time.time(), row.id)
        light = dict(row)

        def found(rows):
            m.extra["chapters"] = rows
            p = self.app.player
            if p.current is m and rows and not p.chapters:
                p.chapters = rows
                p.emit("tracks")
        self.app.background(lambda: _safe(lambda: podcasts.chapters(light)), found)

    def _position(self, p, t):
        m = p.current
        tail = m.extra.get("tail") if m else 0
        if tail and p.active and p.duration > tail + 60 and t >= p.duration - tail and not m.extra.get("cut"):
            m.extra["cut"] = True
            p.finish()

    def place(self, ident, position, duration, seen):
        db = self.app.db
        db.run("UPDATE episodes SET position=?, done=max(done, ?), last=?, duration=CASE WHEN ?>0 THEN ? ELSE duration END, fresh=0 WHERE id=?",
               0 if seen else position, int(seen), time.time(), duration or 0, duration or 0, ident)
        if seen:
            row = self.row(ident)
            now = self.app.player.current
            if row and row.file and row.kind != "book" and self.app.settings["pod_erase"] and not (now and now.uri == row.file and self.app.player.active):
                podcasts.erase(db, row)
        self.tell(ident)
        self.sync_soon(90)

    def done(self, rows, on=True):
        self.app.db.con.executemany("UPDATE episodes SET done=?, position=0, fresh=0 WHERE id=?", [(int(on), r.id) for r in rows])
        if on and self.app.settings["sync_kind"]:  # телефон узнаёт о прослушанном по времени
            self.app.db.con.executemany("UPDATE episodes SET last=? WHERE id=?", [(time.time(), r.id) for r in rows])
        self.tell()
        self.sync_soon()

    def speed(self, value):
        """Скорость запоминается у подкаста: один говорит медленно, другой тараторит."""
        p = self.app.player
        value = max(.5, min(3, round(value, 2)))
        p.set_speed(value)
        m = p.current
        if m and m.extra.get("pod"):
            self.app.db.run("UPDATE pods SET speed=? WHERE id=?", value, m.extra["pod"])
            for other in p.queue:
                if other.extra.get("pod") == m.extra["pod"]:
                    other.extra["speed"] = value

    def mark(self):
        """Закладка на этом месте."""
        p = self.app.player
        ident = self._playing()
        if ident:
            self.app.db.insert("marks", episode=ident, time=max(0, p.time - 2), added=time.time())
            self.app.toast(f"{_('Закладка')}: {clock(p.time)}")
            self.tell(ident)

    # ---- подписки ----------------------------------------------------------------------------
    def subscribe(self, pod, on=True):
        podcasts.subscribe(self.app.db, pod.id, on)
        self.app.toast(f"{_('Вы подписаны')}: {pod.title}" if on else f"{_('Подписка снята')}: {pod.title}", "" if on else _("Вернуть"), None if on else lambda: self.subscribe(pod))
        self.tell()
        self.sync_soon(5)
        if on:
            self.auto()

    def refresh(self, ident, done, force=False):
        """Одна лента, отдельным процессом. done(ошибка или пусто)."""
        end = {}
        self.app.work(["pod", str(ident), *(["force"] if force else [])], lambda m: end.update(m) if m.get("done") else None, lambda: done(end.get("error") or ("" if end.get("done") else _("Не получилось прочитать ленту"))))

    def check(self, quiet=True, hours=None):
        """Проверить все подписки и рассказать о новом."""
        s, db = self.app.settings, self.app.db
        hours = s["pod_hours"] if hours is None else hours
        if self.asking or not s["pod_on"] or quiet and not s["pod_hours"] or not db.value("SELECT 1 FROM pods WHERE sub=1 AND checked<? LIMIT 1", time.time() - hours * 3600):
            return
        self.asking, start, wrong = True, time.time() - 1, []
        self.tell()

        def line(m):
            if m.get("error") and not m.get("done"):
                wrong.append(m)

        def end():
            self.asking = False
            rows = db.all(podcasts.JOIN + "WHERE p.sub=1 AND p.bell=1 AND e.fresh=1 AND e.seen>=? ORDER BY e.date DESC", start)
            if rows and s["pod_bell"]:
                self._ring(rows)
            if not quiet:
                self.app.toast(plural(len(rows), "новый выпуск", "новых выпуска", "новых выпусков") if rows else f"{_('Не ответили')}: {len(wrong)}" if wrong else _("Новых выпусков нет"))
            self.auto()
            self.tell()
            self.sync()
        self.app.work(["pods", str(hours)], line, end)

    # ---- вместе с телефоном --------------------------------------------------------------------
    syncing, wait, trouble = False, 0, ""

    def sync_soon(self, seconds=20):
        """Обменяться чуть погодя: одна посылка вместо десяти."""
        if not self.app.settings["sync_kind"] or self.wait:
            return

        def go():
            self.wait = 0
            self.sync()
            return False
        self.wait = GLib.timeout_add_seconds(seconds, go)

    def sync(self, done=None):
        """Подписки и места остановки в обе стороны."""
        s, end = self.app.settings, {}
        if not s["sync_kind"] or self.syncing:
            return done and done(_("Синхронизация уже идёт") if self.syncing else "")
        self.syncing, who = True, (s["sync_url"], s["sync_user"])
        if self.now:
            self.app.save_position()

        def over():
            self.syncing = False
            if who != (s["sync_url"], s["sync_user"]):  # пока шёл обмен, сервер отключили
                return
            self.trouble = end.get("error") or ("" if end.get("done") else _("Не получилось"))
            if end.get("state"):
                s.put("sync_state", end["state"])
                news = end["news"]
                if news["added"] or news["removed"] or news["places"]:
                    self.tell()
                    self.auto()
                if news["added"]:
                    self.app.toast(f"{_('С телефона пришли подписки')}: {news['added']}")
            elif self.trouble:
                print("sync:", self.trouble)
            if done:
                done(self.trouble)
        self.app.work(["pod-sync"], lambda m: end.update(m) if m.get("done") else None, over)

    def _ring(self, rows):
        if not self.app.settings["notify"]:
            return
        names = list(dict.fromkeys(r.pod_title for r in rows))
        note = Gio.Notification.new(rows[0].pod_title if len(rows) == 1 else plural(len(rows), "новый выпуск", "новых выпуска", "новых выпусков"))
        note.set_body(rows[0].title if len(rows) == 1 else ", ".join(names[:4]))
        note.set_default_action("app.podcasts")
        self.app.tell("podcasts", note, 12)

    # ---- загрузки ---------------------------------------------------------------------------------
    def auto(self):
        """Последние выпуски подписок - заранее, если человек так захотел."""
        s, db = self.app.settings, self.app.db
        if not s["pod_on"]:
            return
        for pod in db.all("SELECT * FROM pods WHERE sub=1"):
            n = {0: s["pod_auto"], -1: 0}.get(pod.auto, pod.auto)
            for r in db.all("SELECT * FROM episodes WHERE pod=? AND done=0 AND kind!='trailer' ORDER BY date DESC LIMIT ?", pod.id, n) if n else []:
                if not r.file and r.id not in self.loads and r.date > time.time() - 60 * 86400:
                    self.load(r, True)

    def load(self, row, quiet=False):
        """Скачать выпуск. Идут по два сразу, остальные ждут."""
        if row.id in self.loads:
            return
        self.loads[row.id] = {"part": 0, "job": None, "quiet": quiet}
        self.queue.append(row.id)
        self._pump()
        self.tell(row.id)

    def _pump(self):
        while self.queue and sum(1 for x in self.loads.values() if x["job"]) < 2:
            self._begin(self.queue.pop(0))

    def _begin(self, ident):
        state, end = self.loads[ident], {}

        def line(m):
            if m.get("done"):
                end.update(m)
            elif ident in self.loads:
                state["part"] = m.get("part") or 0
                self.tell(ident)

        def over():
            if self.loads.pop(ident, None) is None:  # отменили
                return self._pump()
            if end.get("error") and not state["quiet"]:
                self.app.toast(f"{_('Не скачалось')}: {end['error']}")
            self.tell(ident)
            self._pump()
        state["job"] = self.app.work(["pod-get", str(ident)], line, over) or True

    def cancel(self, ident):
        state = self.loads.pop(ident, None)
        if ident in self.queue:
            self.queue.remove(ident)
        if state and hasattr(state["job"], "send_signal"):
            state["job"].send_signal(15)
        self.tell(ident)

    def erase(self, row):
        now = self.app.player.current
        if now and row.file and now.uri == row.file:
            return self.app.toast(_("Этот выпуск сейчас играет"))
        podcasts.erase(self.app.db, row)
        self.tell(row.id)

    # ---- перенос ------------------------------------------------------------------------------------
    def bring(self, path, done=None):
        """Подписки из файла OPML другой программы."""
        try:
            with open(path, "rb") as f:
                rows = podcasts.opml_read(f.read(20 << 20))
        except (OSError, NetError) as error:
            return self.app.toast(str(error))
        fresh = [podcasts.add(self.app.db, url, sub=1) for url, _t in rows]
        if not fresh:
            return self.app.toast(_("В файле нет подкастов"))
        self.app.toast(f"{_('Добавляю подкасты')}: {len(fresh)}")
        self.asking = True

        def end():
            self.asking = False
            bad = self.app.db.value(f"SELECT count(*) FROM pods WHERE id IN ({','.join('?' * len(fresh))}) AND title=''", *fresh)
            self.app.toast(f"{_('Добавлено подкастов')}: {len(fresh) - bad}" + (f". {_('Не ответили')}: {bad}" if bad else ""))
            self.tell()
            if done:
                done()
        self.app.work(["pods", "0", *map(str, fresh)], lambda m: self.app.progress(_("Подкасты"), m["part"]) if "part" in m else None, lambda: (self.app.progress(), end()))

    def take(self, path):
        try:
            with open(path, "wb") as f:
                f.write(podcasts.opml_write(self.app.db))
        except OSError as error:
            return self.app.toast(error.strerror or str(error))
        self.app.toast(_("Подписки сохранены"), _("Показать"), lambda: self.app.show_file(path))

    def marks(self, ident):
        return self.app.db.all("SELECT * FROM marks WHERE episode=? ORDER BY time", ident)


def _safe(work):
    try:
        return work()
    except Exception as error:  # без глав и слов выпуск всё равно играет
        print("pods:", type(error).__name__, error)
        return []


def people(row):
    try:
        return [p for p in json.loads(row.people or "[]") if p.get("name")]
    except (ValueError, AttributeError):
        return []


def home_country():
    return podcasts.LANDS.get(base.language, "US")
