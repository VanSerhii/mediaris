"""Приложение: служебные процессы, история, напоминания, записи, фоновая работа."""
import ctypes
import gc
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, VERSION, advise, art, base, consent, helper, later, pods, radio, recorder, room, say
from .aid import Aid
from .base import SHARE, _
from . import backup, books, day
from .db import DB
from .hub import Hub
from .output import Output
from .phone import Phone
from .images import Images

ICONS = [os.path.join(SHARE, "data/icons"), os.path.join(SHARE, "icons")]
WIDGET = "mediaris@VanSerhii"


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = self.client = None  # большое окно и отдельное окно Lampac
        self.only_client, self.consent = False, None
        self.brought = backup.settle()  # перенос настроек встаёт на место, пока базу никто не держит
        self.settings = base.Settings()
        self.newcomer = not self.settings["dirs_ready"] and not self.settings["met"]  # программу открыли впервые
        self.settings["couch"] = False  # режим «с дивана» каждый раз включают заново
        base.set_language(self.settings["language"])
        art.thrift(self.settings["thrift"])
        self.settings.watchers.append(lambda name, value: name == "thrift" and art.thrift(value))
        self.pool = ThreadPoolExecutor(4, "work")
        self.busy, self.children, self.shown = {}, set(), set()
        self.cookie, self.awake = 0, None
        self.add_main_option("version", ord("v"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE, _("Показать версию"), None)
        self.add_main_option("lampa", 0, GLib.OptionFlags.NONE if base.lampa() else GLib.OptionFlags.HIDDEN, GLib.OptionArg.NONE, _("Открыть Lampa в отдельном окне"), None)
        self.add_main_option("lampac", 0, GLib.OptionFlags.HIDDEN, GLib.OptionArg.NONE, "", None)  # так называлось в 1.5.0
        self.add_main_option("couch", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, _("Открыть в режиме «с дивана»"), None)
        self.want_couch = False
        self.connect("handle-local-options", self._options)

    def _options(self, _app, options):
        if options.contains("version"):
            print(f"Mediaris {VERSION}")
            return 0
        if options.contains("couch"):
            self.register(None)
            if self.get_is_remote():
                self.activate_action("couch", None)
                return 0
            self.want_couch = True
        if options.contains("lampa") or options.contains("lampac"):
            self.register(None)
            if self.get_is_remote():
                self.activate_action("lampac", None)
                return 0
            self.only_client = True
        return -1

    def do_startup(self):
        Adw.Application.do_startup(self)
        base.watch_crash()
        gc.disable()
        GLib.timeout_add_seconds(5, self._waste)
        self.db = DB()
        self.images = Images()
        from .engine import Player
        self.player = Player(self.settings)
        display = Gdk.Display.get_default()
        theme = Gtk.IconTheme.get_for_display(display)
        for path in ICONS:
            if os.path.isdir(path):
                theme.add_search_path(path)
        Gtk.Window.set_default_icon_name(APP_ID)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(os.path.dirname(__file__), "style.css"))
        self.css_live, self.css_size = Gtk.CssProvider(), Gtk.CssProvider()
        extra = Gtk.CssProvider()
        extra.load_from_string(self._tints())
        for provider in (css, extra, self.css_live, self.css_size):
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.scheme()
        for name, call in (("quit", self.leave), ("show", self.activate), ("lampac", self.show_client), ("couch", lambda: (self.show_main(), self.window.couch.toggle(True))), ("toggle", lambda: self.player.toggle()),
                           ("next", lambda: self.player.next()), ("podcasts", lambda: (self.show_main(), self.window.go("podcasts"))), ("stop", lambda: self.player.pause())):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _v, c=call: c())
            self.add_action(action)
        watch = Gio.SimpleAction.new("watch", GLib.VariantType.new("i"))
        watch.connect("activate", lambda _a, v: self._watch(v.get_int32()))
        self.add_action(watch)
        show = Gio.SimpleAction.new("file", GLib.VariantType.new("s"))
        show.connect("activate", lambda _a, v: self.show_file(v.get_string()))
        self.add_action(show)
        film = Gio.SimpleAction.new("film", GLib.VariantType.new("s"))
        film.connect("activate", lambda _a, v: later.open_ref(self, v.get_string()))
        self.add_action(film)
        self.player.connect("finished", self._finished)
        self.hub = Hub(self)
        self.aid = Aid(self)
        self.phone = Phone(self)
        self.watch_voice, self.held = [], None
        self.voice = say.Voice(self)
        self.helper = helper.Helper(self)
        self.pods = pods.Pods(self)
        self.output = Output(self)
        from .common_volume import Common
        self.common = Common(self)
        self.release = None  # новая версия, если она есть
        self.player.connect("position", lambda _p, t: self.hub.follow(t))
        self._sweep()

    @staticmethod
    def _tints():
        from .art import PALETTES, TINTS
        from .scene import INKS
        out = [f".mx-ink-{k} {{ color: {a}; }}" for k, (a, _b) in TINTS.items()]
        out += [f".mx-pick-{k} {{ color: {a}; }}" for k, (a, _b) in INKS.items()]
        for name, colors in PALETTES.items():
            if colors == "system":
                look = "var(--accent-bg-color)"
            elif colors is None:
                look = "conic-gradient(#ff4f81, #ff9f1c, #12b886, #4d7dff, #9b8cff, #ff4f81)"
            else:
                look = f"linear-gradient(135deg, {colors[0]}, {colors[1]})"
            kind = "background-color" if look.startswith("var") else "background-image"
            out.append(f".mx-pal-{name}, .mx-pal-{name}:hover, .mx-pal-{name}:checked {{ {kind}: {look}; }}")
        return "\n".join(out)

    def _window(self):
        if self.window is None:
            from .window import Window
            from .mpris import Mpris
            Window(self)
            self.mpris = Mpris(self)
            GLib.timeout_add_seconds(10, self._timers)
            GLib.timeout_add_seconds(15, self._save_tick)
            GLib.timeout_add(900, self._later)

    def do_activate(self):
        self._window()
        if self.only_client:
            self.only_client = False
            return self.show_client()
        self.show_main()
        if self.want_couch or self.settings["couch_start"] and not getattr(self, "_couched", False):
            GLib.timeout_add(700, lambda: self.window.couch.toggle(True) and False)
        self.want_couch, self._couched = False, True

    def _waste(self):
        """Мусор собираем только здесь, в главном потоке: сборка в фоновом удаляла бы окна оттуда, где GTK этого не выносит."""
        self._swept = getattr(self, "_swept", 0) + 1
        gc.collect(2 if self._swept % 20 == 0 else 0)
        return True

    def tidy(self):
        """После большой работы отдаёт системе освободившуюся память."""
        def go():
            self._tidy = 0
            gc.collect()
            try:
                ctypes.CDLL(None).malloc_trim(0)
            except (OSError, AttributeError):
                pass
            return False
        if not getattr(self, "_tidy", 0):
            self._tidy = GLib.timeout_add_seconds(4, go)

    def show_client(self):
        """Отдельное окно Lampa."""
        if self.window and self.window.kids.on:
            return
        from .client import show
        show(self)

    def show_main(self):
        self.window.set_visible(True)
        self.window.present()
        self._surface()
        self.greet()

    def _surface(self):
        """libmpv не начнёт показ, пока нет поверхности для кадров."""
        view = self.window.stage.view
        if not view.get_realized():
            self.window.realize()
            view.realize()
            if view.problem:
                self.toast(_("Видео недоступно: нет OpenGL"))

    def greet(self):
        if not self.window.quick:  # маленькому плееру со своим файлом предупреждать не о чем
            consent.ask(self, self.window)
            if self.settings["kids_on"] and not self.window.kids.on:  # закрыть программу и открыть снова - не способ выйти
                self.window.kids.start()
                return
            if self.consent:
                self.consent.connect("closed", lambda *_a: self.settings["terms"] and GLib.idle_add(lambda: self.greet() and False))
            elif self.newcomer:
                self.newcomer = False
                self.window.show_welcome()
            elif self.brought:
                self.toast(_("Готово: всё из файла на месте") if self.brought == "done" else _("Всё вернулось, как было"))
                self.brought = ""
                self.scan(quiet=True)

    def do_open(self, files, _n, _hint):
        """Файлы из проводника. Окно сначала готовится, потом показывается: большое не мелькает перед маленьким."""
        self._window()
        self._surface()
        if self.settings["kids_on"]:
            return self.show_main()
        self.window.open_files(files, True)
        self.show_main()

    def _later(self):
        """После показа окна: стандартные папки, обход дисков, свежая программа."""
        s = self.settings
        if not s["dirs_ready"]:
            s["book_dirs"] = s["book_dirs"] or books.guess_folders()[:1]
            for name, kind in (("music_dirs", GLib.UserDirectory.DIRECTORY_MUSIC), ("video_dirs", GLib.UserDirectory.DIRECTORY_VIDEOS)):
                path = GLib.get_user_special_dir(kind)
                if path and os.path.isdir(path) and path != base.HOME and not s[name]:
                    s[name] = [path]
            s["dirs_ready"] = True
            s.save()
        from .client import hush
        hush()
        self.background(lambda: room.trim(s["images_limit"]), lambda _n: None)
        advise.start_background(self)
        self.scan(quiet=True)
        self._watch_dirs()
        s.watchers.append(lambda n, _v: n in ("music_dirs", "video_dirs", "book_dirs") and self._watch_dirs())
        self._tv_due()
        GLib.timeout_add_seconds(1800, self._tv_due)
        GLib.timeout_add_seconds(3, lambda: self.pods.sync() and False)  # телефон мог уйти вперёд
        GLib.timeout_add_seconds(900, lambda: self.pods.sync() or True)
        GLib.timeout_add_seconds(12, lambda: self.pods.check() and False)
        GLib.timeout_add_seconds(900, lambda: self.pods.check() or True)
        from .about import check_daily
        GLib.timeout_add_seconds(20, lambda: check_daily(self) and False)
        GLib.timeout_add_seconds(25, lambda: later.check(self) and False)
        GLib.timeout_add_seconds(1800, lambda: later.check(self) or True)
        if s["phone"]:
            self.phone.start()
        base.sweep()
        GLib.timeout_add_seconds(3 * 3600, lambda: check_daily(self) or True)
        return False

    def _tv_due(self):
        hours = self.settings["tv_hours"]
        if hours and self.db.value("SELECT 1 FROM sources WHERE updated < ? LIMIT 1", time.time() - hours * 3600):
            self.refresh_tv(quiet=True)
        return True

    def _watch_dirs(self):
        """Новые файлы появляются сами: следим за верхними папками и их ближайшими подпапками."""
        self.monitors, self._dirty = [], 0
        for top in self.settings["music_dirs"] + self.settings["video_dirs"] + self.settings["book_dirs"]:
            places = [top]
            try:
                places += [e.path for e in os.scandir(top) if e.is_dir() and not e.name.startswith(".")][:200]
            except OSError:
                continue
            for path in places:
                try:
                    monitor = Gio.File.new_for_path(path).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
                except GLib.Error:
                    break
                monitor.connect("changed", self._touched)
                self.monitors.append(monitor)

    def _touched(self, _m, _f, _o, event):
        if event in (Gio.FileMonitorEvent.CHANGED, Gio.FileMonitorEvent.ATTRIBUTE_CHANGED):
            return
        if self._dirty:
            GLib.source_remove(self._dirty)

        def go():
            self._dirty = 0
            self.scan(quiet=True)
            return False
        self._dirty = GLib.timeout_add_seconds(6, go)

    # ---- фоновые дела ----------------------------------------------------------
    def background(self, work, done):
        job = [work, done]  # забирает только главный поток: иначе последняя ссылка на окно могла пропасть в фоновом, а GTK этого не выносит
        del work, done

        def finish(good, result=None):
            call = job[1]
            job.clear()
            if good:
                call(result)
            return False

        def run():
            good, result = False, None
            try:
                result = job[0]()
                good = True
            finally:
                GLib.idle_add(finish, good, result, priority=GLib.PRIORITY_DEFAULT)
        try:
            self.pool.submit(run)
        except RuntimeError:  # программа уже закрывается
            pass

    def work(self, args, line, end=None):
        """Задание отдельному процессу; line(dict) на каждую строку ответа."""
        launcher = Gio.SubprocessLauncher(flags=Gio.SubprocessFlags.STDOUT_PIPE)
        launcher.setenv("PYTHONPATH", SHARE, True)
        launcher.setenv("PYTHONDONTWRITEBYTECODE", "1", True)
        try:
            process = launcher.spawnv([sys.executable, "-m", "mediaris.worker", *args])
        except GLib.Error as error:
            print("worker:", error.message, file=sys.stderr)
            return end and end()
        self.children.add(process)
        stream = Gio.DataInputStream(base_stream=process.get_stdout_pipe())

        def ready(source, result):
            try:
                raw, _n = source.read_line_finish_utf8(result)
            except GLib.Error:
                raw = None
            if raw is None:
                self.children.discard(process)
                process.wait_async(None, lambda p, r: p.wait_finish(r))
                return end and end()
            try:
                line(json.loads(raw))
            except ValueError:
                pass
            source.read_line_async(GLib.PRIORITY_DEFAULT, None, ready)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, ready)
        return process

    def progress(self, text="", part=-1):
        w = self.window
        w.job.set_visible(bool(text))
        w.job.set_label(text)
        w.job_bar.set_visible(part >= 0)
        if part >= 0:
            w.job_bar.set_fraction(part)

    def scan(self, quiet=False):
        if self.busy.get("scan"):
            self.busy["scan"] = 2  # папки изменились во время обхода - пройдём ещё раз
            return
        self.busy["scan"] = 1
        shown = [0.0]

        def line(d):
            if d.get("stage"):
                name = {"tracks": _("Музыка"), "books": _("Аудиокниги")}.get(d["stage"], _("Видео"))
                self.progress(f"{name}: {d['done']} {_('из')} {d['total']}", d["done"] / max(1, d["total"]))
                if time.time() - shown[0] > 3:
                    shown[0] = time.time()
                    self.window.refresh_page()
            elif d.get("done"):
                if d["added"] or d["removed"]:
                    self.window.refresh_page()
                elif not quiet:
                    self.toast(_("Всё уже на месте, новых файлов нет"))

        def end():
            again = self.busy.pop("scan", 0) == 2
            self.progress()
            if again:
                self.scan(True)
        self.work(["scan"], line, end)

    def refresh_tv(self, ident=None, quiet=False):
        if self.busy.get("tv"):
            return GLib.timeout_add_seconds(3, lambda: self.refresh_tv(ident, quiet) and False)
        self.busy["tv"] = True
        self.progress(_("Загружаю каналы…"))

        def line(d):
            stage = d.get("stage")
            if stage in ("list", "listed"):
                self.progress(_("Загружаю программу передач…"))
                self.window.refresh_page()
            elif stage == "logos":
                self.progress(_("Подбираю логотипы…"))
            elif stage == "epg":
                self.progress(f"{_('Программа передач')}: {base.number(d['done'])}")
            elif stage == "error" and not quiet:
                self.toast(f"{d['name']}: {d['text']}")

        def end():
            self.busy.pop("tv", None)
            self.progress()
            self.window._now_at = 0
            self.window.refresh_page()
        self.work(["tv"] + ([str(ident)] if ident else []), line, end)

    def check_channels(self, idents):
        def line(d):
            if d.get("done") is True:
                self.toast(f"{_('Отвечают')} {d['alive']} {_('из')} {d['total']}. {_('Остальные бледнее')}")
            else:
                self.progress(f"{_('Проверяю каналы')}: {d['done']} {_('из')} {d['total']}", d["done"] / d["total"])
        self.work(["check", *map(str, idents)], line, lambda: (self.progress(), self.window.refresh_page()))

    # ---- история и места остановки ----------------------------------------------
    def _finished(self, _p, media, seconds, whole):
        kinds = {"track": "music", "video": "video", "movie": "video", "url": "video", "channel": "tv", "archive": "tv",
                 "station": "radio", "episode": "podcast"}
        db, now = self.db, time.time()
        if seconds > 3:
            db.listened("book" if media.extra.get("book") else "podcast" if media.extra.get("episode") else kinds[media.kind], media.ref or "", media.title, media.subtitle, seconds)
        if media.kind == "track" and (whole or seconds > min(240, (media.duration or 480) / 2)):
            db.run("UPDATE tracks SET plays=plays+1, last=? WHERE path=?", now, media.uri)
        if whole and media.extra.get("server"):
            self.hub.whole(media)
        if whole:
            self._place(media, media.duration or _p.duration, media.duration or _p.duration)
        elif _p.active:
            self._place(media, _p.time, _p.duration)

    def _place(self, media, position, duration):
        """Запоминает место. Последние 5 процентов считаются просмотренными."""
        if media.kind not in ("video", "movie", "episode") or not duration:
            return
        db = self.db
        seen = position > duration * .95 or duration - position < 20 and duration > 120
        if media.extra.get("place"):  # место хранит страница Lampa
            return media.extra["place"](position, duration, seen)
        if media.extra.get("server"):
            return self.hub.place(media, position, duration, seen)
        if media.kind == "video" and db.video(media.uri):
            db.run("UPDATE videos SET position=?, watched=max(watched, ?), last=? WHERE path=?", 0 if seen else position, int(seen),
                   time.time(), media.uri)
        elif position > 30 and not seen:
            db.run("INSERT OR REPLACE INTO resume VALUES(?,?,?,?,?)", media.uri, position, duration, media.title, time.time())
        elif seen:
            db.run("DELETE FROM resume WHERE path=?", media.uri)
        if media.kind == "movie" and media.ref:
            db.run("UPDATE channels SET position=? WHERE id=?", 0 if seen else position / duration, media.ref)

    def save_position(self):
        p = self.player
        if p.current and p.active and p.time > 5:
            self._place(p.current, p.time, p.duration)

    def guide_gone(self):
        """Программу передач убрали: списки каналов больше не должны на неё опираться."""
        self.window._now_at = 0
        self.window.refresh_page()

    def _save_tick(self):
        if not self.player.paused:
            self.save_position()
        return True

    # ---- любимое и станции --------------------------------------------------------
    def love_track(self, path):
        on = self.db.toggle_fav("tracks", "path", path)
        if self.player.current and self.player.current.uri == path:
            self.window.bar.love_state()
        return on

    def remember_station(self, row):
        self.db.run("""INSERT INTO stations(uuid,name,url,icon,tags,country,codec,bitrate,votes) VALUES(?,?,?,?,?,?,?,?,0)
            ON CONFLICT(uuid) DO UPDATE SET url=excluded.url, name=excluded.name, icon=excluded.icon""",
                    *(row[k] for k in ("uuid", "name", "url", "icon", "tags", "country", "codec", "bitrate")))

    def love_station(self, row):
        self.remember_station(row)
        return self.db.toggle_fav("stations", "uuid", row["uuid"])

    def station_played(self, row):
        self.remember_station(row)
        self.db.run("UPDATE stations SET plays=plays+1, last=? WHERE uuid=?", time.time(), row["uuid"])
        if re.fullmatch(r"[0-9a-f-]{36}", row["uuid"]):
            self.pool.submit(radio.clicked, row["uuid"])

    def play_favourite(self, kind, ident):
        if kind == "radio":
            row = self.db.one("SELECT * FROM stations WHERE uuid=?", ident)
            return row and self.window.play_station(row)
        rows = self.db.channels("live", "*fav")
        at = next((i for i, r in enumerate(rows) if str(r.id) == ident), None)
        if at is not None:
            self.activate()
            self.window.play_channels(rows, at)

    # ---- напоминания и запись по расписанию -----------------------------------------
    def _timers(self):
        if self.settings["scheme"] == "clock":
            self.scheme()
        now, db = time.time(), self.db
        before = self.settings["rec_before"] * 60
        for t in db.all("SELECT * FROM timers WHERE state='wait' AND start<?", now + before + 60):
            row = db.channel(t.channel)
            if t.kind == "record":
                # срок наступил: обычно запись уже взял systemd, иначе начинаем сами
                if not row or t.stop < now or t.start - before <= now - (12 if os.path.exists(recorder.SERVICE) else 0):
                    self._spawn(t.id)
            elif t.stop < now or not row:
                db.run("UPDATE timers SET state='miss' WHERE id=?", t.id)
            elif t.start < now + 60:
                db.run("UPDATE timers SET state='done' WHERE id=?", t.id)
                note = Gio.Notification.new(t.title)
                note.set_body(f"{row.name} · {base.hhmm(t.start)}")
                note.set_priority(Gio.NotificationPriority.HIGH)
                note.set_default_action_and_target("app.watch", GLib.Variant("i", row.id))
                note.add_button_with_target(_("Смотреть"), "app.watch", GLib.Variant("i", row.id))
                self.tell(f"t{t.id}", note, 60)
        self._sweep()
        if self.window and self.window.pages["tv"].mode == "records" and self.window.pages["tv"].get_mapped():
            self.window.pages["tv"].records.refresh()
        return True

    def _sweep(self):
        """Запись, чей процесс пропал (сбой, выключение), не должна вечно числиться идущей."""
        for t in self.db.all("SELECT * FROM timers WHERE state='work'"):
            if not recorder.alive(t.pid):
                good = t.file and os.path.exists(t.file) and os.path.getsize(t.file) > 100000
                self.db.run("UPDATE timers SET state=?, pid=0 WHERE id=? AND state='work' AND pid=?", "done" if good else "fail", t.id,
                            t.pid)

    def _spawn(self, ident):
        """Отдельный сеанс: запись доживёт до конца, даже если программу закроют."""
        env = {**os.environ, "PYTHONPATH": SHARE}
        subprocess.Popen([sys.executable, "-m", "mediaris.recorder", str(ident)], env=env, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def plan_record(self, channel, title, start, stop, repeat=""):
        ident = recorder.add(self.db, self.settings, channel, title, start, stop, repeat)
        if start - self.settings["rec_before"] * 60 <= time.time() + 5:
            self._spawn(ident)
            self.toast(f"{_('Запись началась')}: {title}")
        else:
            self.toast(f"{_('Запишу')}: {title}")
        return ident

    def drop_timer(self, ident):
        recorder.drop(self.db, ident)

    def _watch(self, ident):
        row = self.db.channel(ident)
        self.activate()
        if row:
            self.window.play_channels([row], 0)

    # ---- система ---------------------------------------------------------------------
    def say(self, title, text, path=""):
        if not self.settings["notify"]:
            return
        note = Gio.Notification.new(title)
        note.set_body(text)
        if path:
            note.set_default_action_and_target("app.file", GLib.Variant("s", path))
        self.tell("news", note)

    def open_again(self):
        """После обновления: новая копия ждёт, пока эта закроется."""
        subprocess.Popen(["sh", "-c", f"while kill -0 {os.getpid()} 2>/dev/null; do sleep .2; done; exec mediaris"], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.leave()

    def tell_background(self):
        self.tidy()
        if not getattr(self, "_told", False):
            self._told = True
            note = Gio.Notification.new(_("Музыка играет дальше"))
            note.set_body(_("Управление - в панели GNOME. Окно вернётся по щелчку на значке программы."))
            note.set_default_action("app.show")
            note.add_button(_("Выключить"), "app.quit")
            self.tell("background", note)

    def tell(self, ident, note, seconds=9):
        """Уведомление показали - и убрали: иначе док рисует на значке программы число непрочитанных."""
        self.send_notification(ident, note)
        self.shown.add(ident)
        GLib.timeout_add_seconds(seconds, lambda: self.withdraw(ident))

    def withdraw(self, *idents):
        for ident in idents or list(self.shown):
            self.withdraw_notification(ident)
            self.shown.discard(ident)
        return False

    def keep_awake(self):
        """Не даём экрану гаснуть при видео и компьютеру засыпать при музыке и записи."""
        p = self.player
        want = None
        if p.current and not p.paused and p.active:
            want = "screen" if p.has_video and p.current and not p.paused else "sleep"
        if want == self.awake:
            return
        if self.cookie:
            self.uninhibit(self.cookie)
            self.cookie = 0
        self.awake = want
        if want:
            flags = Gtk.ApplicationInhibitFlags.SUSPEND
            if want == "screen":
                flags |= Gtk.ApplicationInhibitFlags.IDLE
            self.cookie = self.inhibit(self.window, flags, _("Идёт воспроизведение"))

    def scheme(self):
        mode = self.settings["scheme"]
        if mode == "clock":  # светлая днём, тёмная вечером
            mode = "dark" if day.night(self.settings) else "light"
        goal = {"dark": Adw.ColorScheme.FORCE_DARK, "light": Adw.ColorScheme.FORCE_LIGHT}.get(mode, Adw.ColorScheme.DEFAULT)
        if Adw.StyleManager.get_default().get_color_scheme() != goal:
            Adw.StyleManager.get_default().set_color_scheme(goal)

    def mpris_changed(self):
        if hasattr(self, "mpris"):
            self.mpris.changed()

    window_state = mpris_changed

    def toast(self, text, button="", action=None):
        toast = Adw.Toast(title=GLib.markup_escape_text(text), timeout=4)
        if button:
            toast.set_button_label(button)
            toast.connect("button-clicked", lambda *_a: action())
        self.window.toasts.add_toast(toast)

    def copy(self, text):
        self.window.get_clipboard().set(text)
        self.toast(_("Скопировано"))

    def show_file(self, path):
        Gtk.FileLauncher.new(Gio.File.new_for_path(path)).open_containing_folder(self.window, None, lambda l, r: _finish(l, r))

    def record_dir(self, sound=False):
        return recorder.folder(self.settings, sound)

    @staticmethod
    def pictures_dir():
        return os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or base.HOME, "Mediaris")

    # ---- виджет GNOME и программа по умолчанию ------------------------------------------
    def widget_row(self, dialog):
        row = Adw.SwitchRow(title=_("Показывать виджет"))
        schema = Gio.SettingsSchemaSource.get_default()
        shell = Gio.Settings.new("org.gnome.shell") if schema and schema.lookup("org.gnome.shell", True) else None
        if not shell or not os.path.isdir(f"/usr/share/gnome-shell/extensions/{WIDGET}"):
            row.set_sensitive(False)
            row.set_subtitle(_("Доступен в GNOME после установки пакета .deb"))
            return row
        row.set_subtitle(_("Обложка, управление, любимые каналы и мини-окно поверх всех. После первого включения выйдите из "
                           "системы и войдите снова"))
        row.set_active(WIDGET in shell.get_strv("enabled-extensions"))

        def change(r, _p):
            names = [n for n in shell.get_strv("enabled-extensions") if n != WIDGET]
            shell.set_strv("enabled-extensions", names + ([WIDGET] if r.get_active() else []))
            if r.get_active():
                shell.set_strv("disabled-extensions", [n for n in shell.get_strv("disabled-extensions") if n != WIDGET])
        row.connect("notify::active", change)
        return row

    def default_row(self):
        row = Adw.ActionRow(title=_("Открывать музыку и видео в Mediaris"),
                            subtitle=_("Сделать программой по умолчанию для этих файлов"))
        button = Gtk.Button(label=_("Назначить"), valign=Gtk.Align.CENTER)
        info = _desktop()
        button.set_sensitive(info is not None)

        def assign(_b):
            for kind in info.get_supported_types() or []:
                if kind.startswith(("audio/", "video/")):
                    try:
                        info.set_as_default_for_type(kind)
                    except GLib.Error:
                        pass
            button.set_label(_("Готово"))
            button.set_sensitive(False)
        button.connect("clicked", assign)
        row.add_suffix(button)
        return row

    def leave(self):
        if getattr(self, "_leaving", False):
            return
        self._leaving = True
        self.save_position()
        self.settings.save()
        self.withdraw()
        self.output.close()
        if self.client:
            self.client.close()
        if self.window:
            self.window.set_visible(False)
            self.window.pages["tv"].mosaic.stop()
            self.window.preview.stop()
            self.window.now.visual.sleep()
            self.window.stage.view.release()
        self.hub.close()
        self.common.close()
        self.player.close()
        for process in list(self.children):
            process.force_exit()
        self.pool.shutdown(False, cancel_futures=True)
        self.images.pool.shutdown(False, cancel_futures=True)
        self.quit()


def _desktop():
    try:
        import gi
        gi.require_version("GioUnix", "2.0")
        from gi.repository import GioUnix
        return GioUnix.DesktopAppInfo.new(APP_ID + ".desktop")
    except (ImportError, ValueError, TypeError):
        return None


def _finish(launcher, result):
    try:
        launcher.open_containing_folder_finish(result)
    except GLib.Error:
        pass


def main():
    try:  # меньше отдельных куч у потоков - меньше памяти, которую программа держит про запас
        ctypes.CDLL(None).mallopt(-8, 3)
    except (OSError, AttributeError):
        pass
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Mediaris")
    os.environ.setdefault("PULSE_PROP_media.role", "music")
    app = App()
    return app.run(sys.argv)
