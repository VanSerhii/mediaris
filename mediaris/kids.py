"""Детский режим: вместо программы - простой экран, на котором только то, что разрешили взрослые. Выход и настройки - по PIN-коду."""
import datetime
import hashlib
import math
import os
import re
import secrets
import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import books
from .art import Canvas, Cover, mix, rgba
from .base import _, plural
from .engine import channel_media, track_media, video_media
from .talk import press
from .ui import box, clear, empty, icon_button, label, pill, scrolled

ICON = "mx-kids-symbolic"
LOOKS = (("#ff6b6b", "#ffb36b"), ("#4d9dff", "#6be0ff"), ("#7bcf5a", "#d6e85a"), ("#b46bff", "#ff8ad8"), ("#ffb000", "#ffe066"), ("#19c3a6", "#7bf0c0"))
HINT = re.compile(r"(?i)дет(?:и|ск|ям)|дитяч|мульт|cartoon|kids?\b|child|junior|kinder|zeichentrick|dzieci|bajk|infantil|enfant|bambin|çocuk|nick|disney")
GUARDED = ("show_settings", "show_search", "show_assist", "show_sound", "show_help", "show_about", "show_report", "show_keys", "show_sections", "show_welcome", "show_phone", "show_advice", "speak", "edit_source",
           "connect_server", "pick_files", "open_link", "save_all", "bring_all", "edit_tags", "new_playlist", "archive_dialog", "seek_archive_here", "beside", "toggle_mini", "record", "screenshot",
           "programme_dialog", "plan_dialog", "watch_from_start", "add_folder", "add_station")
LIMITS = (0, 20, 30, 45, 60, 90, 120, 180)


# ---- PIN -----------------------------------------------------------------------------------
def pin_make(code):
    salt = secrets.token_hex(8)
    return f"{salt}${hashlib.pbkdf2_hmac('sha256', code.encode(), salt.encode(), 200000).hex()}"


def pin_fits(code, kept):
    salt, _d, good = kept.partition("$")
    return secrets.compare_digest(hashlib.pbkdf2_hmac("sha256", code.encode(), salt.encode(), 200000).hex(), good)


class Pin(Adw.Dialog):
    """Четыре цифры: клавиатурой или крупными кнопками. fresh - придумать новый."""
    __gtype_name__ = "MxPin"
    wrong, until = 0, 0.0  # попытки общие для всех окон

    def __init__(self, app, done, fresh=False):
        super().__init__(title=_("PIN-код"), content_width=320)
        self.app, self.done, self.fresh, self.code, self.first = app, done, fresh, "", ""
        self.word = label(_("Придумайте PIN из четырёх цифр") if fresh else _("Введите PIN"), "mx-h2", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER)
        self.dots = label("○ ○ ○ ○", "mx-pindots", xalign=.5)
        self.note = label("", "mx-note", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER)
        grid = Gtk.Grid(row_spacing=8, column_spacing=8, halign=Gtk.Align.CENTER, row_homogeneous=True, column_homogeneous=True)
        for i, key in enumerate("123456789⌫0"):
            button = Gtk.Button(label=key, css_classes=["circular", "mx-pinkey"], focusable=False)
            if key == "⌫":
                button.set_tooltip_text(_("Стереть"))
            button.connect("clicked", lambda _b, k=key: self.press(k))
            grid.attach(button, *((i % 3, i // 3) if i < 9 else (2, 3) if key == "⌫" else (1, 3)), 1, 1)
        forgot = Gtk.Button(label=_("Забыли PIN?"), css_classes=["flat"], halign=Gtk.Align.CENTER, visible=not fresh)
        forgot.connect("clicked", lambda *_a: self.forgot())
        view = Adw.ToolbarView(content=scrolled(box(self.word, self.dots, self.note, grid, forgot, vertical=True, spacing=14, margin_start=24, margin_end=24, margin_bottom=22), propagate_natural_height=True))
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_child(view)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

    def _key(self, _c, code, _n, _s):
        char = chr(Gdk.keyval_to_unicode(code) or 0)
        if char.isdigit() and char.isascii():
            self.press(char)
            return True
        if code == Gdk.KEY_BackSpace:
            self.press("⌫")
            return True
        return False

    def press(self, key):
        left = Pin.until - time.time()
        if left > 0 and not self.fresh:
            return self.note.set_label(f"{_('Слишком много попыток. Подождите')} {math.ceil(left)} {_('с')}")
        self.code = self.code[:-1] if key == "⌫" else (self.code + key)[:4]
        self._dots()
        if len(self.code) == 4:
            GLib.timeout_add(120, lambda: self._try() and False)

    def _dots(self):
        self.dots.set_label(" ".join("●" if i < len(self.code) else "○" for i in range(4)))

    def _try(self):
        code, self.code = self.code, ""
        if len(code) < 4:
            return
        self._dots()
        if self.fresh:
            if not self.first:
                self.first = code
                return self.word.set_label(_("Повторите PIN"))
            if code != self.first:
                self.first = ""
                self.word.set_label(_("Придумайте PIN из четырёх цифр"))
                return self.note.set_label(_("Не совпало, попробуйте ещё раз"))
            self.app.settings.put("pin", pin_make(code))
        elif not pin_fits(code, self.app.settings["pin"]):
            Pin.wrong += 1
            if Pin.wrong % 3 == 0:
                Pin.until = time.time() + 30 * (Pin.wrong // 3)
            return self.note.set_label(_("Не подходит"))
        Pin.wrong = 0
        self.close()
        self.done()

    def forgot(self):
        """Пароль от компьютера знает взрослый: он и сбрасывает PIN."""
        self.note.set_label(_("Введите пароль от компьютера в окне системы"))
        try:
            process = Gio.Subprocess.new(["pkexec", "/bin/true"], Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return self.note.set_label(_("Не получилось спросить пароль системы"))

        def over(p, result):
            try:
                p.wait_finish(result)
            except GLib.Error:
                pass
            if p.get_if_exited() and p.get_exit_status() == 0:
                self.app.settings.put("pin", "")
                self.close()
                Pin(self.app, self.done, True).present(self.app.window)
            else:
                self.note.set_label(_("Пароль не подошёл или окно закрыли"))
        process.wait_async(None, over)


def ask(app, done):
    """Действие только для взрослых."""
    Pin(app, done, not app.settings["pin"]).present(app.window)


# ---- что разрешено ------------------------------------------------------------------------------
def allowed(db, kind, ref):
    return bool(db.value("SELECT 1 FROM kids WHERE kind=? AND ref=?", kind, str(ref)))


def allow(app, kind, ref, title, image="", on=True):
    if on:
        app.db.run("INSERT OR REPLACE INTO kids VALUES(?,?,?,?,?)", kind, str(ref), title, image or "", time.time())
    else:
        app.db.run("DELETE FROM kids WHERE kind=? AND ref=?", kind, str(ref))


def entry(app, kind, ref, title, image=""):
    """Строка для меню: показывать детям или убрать."""
    on = allowed(app.db, kind, ref)

    def turn():
        allow(app, kind, ref, title, image, not on)
        app.toast(f"{_('Убрано из детского режима')}: {title}" if on else f"{_('Теперь видно в детском режиме')}: {title}")
    return (ICON, _("Убрать из детского режима") if on else _("Показывать детям"), turn)


def names():
    return {"show": _("Сериалы"), "video": _("Фильмы и мультфильмы"), "channel": _("Каналы"), "group": _("Группы каналов"), "album": _("Альбомы"), "playlist": _("Плейлисты"), "pod": _("Подкасты"), "book": _("Аудиокниги")}


def suggest(db):
    """Что похоже на детское и ещё не добавлено: [(вид, ссылка, название, картинка)]"""
    out = [("group", r.name, r.name, "") for r in db.groups() if r.name and HINT.search(r.name)]
    out += [("video", r.path, r.title, r.thumb or "") for r in db.all("SELECT path, title, thumb FROM videos WHERE show='' ORDER BY title") if HINT.search(os.path.dirname(r.path))]
    out += [("show", r.show, r.show, r.thumb or "") for r in db.all("SELECT show, max(thumb) thumb, max(path) path FROM videos WHERE show!='' GROUP BY show") if HINT.search(os.path.dirname(r.path))]
    out += [("pod", r.id, r.title, r.image or "") for r in db.all("SELECT * FROM pods WHERE sub=1") if HINT.search(f"{r.cats} {r.title}")]
    return [x for x in out if not allowed(db, x[0], x[1])]


def shelves(db):
    """Что показать детям: [(ключ, название, [карточки])]. Пропавшее с дисков не показываем."""
    films, channels, listen = [], [], []
    for r in db.all("SELECT * FROM kids ORDER BY added DESC"):
        if r.kind == "show" and db.value("SELECT 1 FROM videos WHERE show=?", r.ref):
            films.append((r.kind, r.ref, r.title, db.value("SELECT max(thumb) FROM videos WHERE show=?", r.ref) or ""))
        elif r.kind == "video":
            row = db.video(r.ref)
            if row:
                films.append((r.kind, r.ref, row.title, row.thumb or ""))
        elif r.kind == "channel":
            row = db.channel(int(r.ref))
            if row:
                channels.append((r.kind, r.ref, row.name, row.logo or ""))
        elif r.kind == "group":
            channels += [("channel", str(c.id), c.name, c.logo or "") for c in db.channels("live", r.ref, limit=200)]
        elif r.kind == "album":
            artist, _s, album = r.ref.partition("\n")
            rows = db.album(artist, album)
            if rows:
                listen.append((r.kind, r.ref, album, rows[0].cover or ""))
        elif r.kind == "playlist" and db.value("SELECT 1 FROM playlists WHERE id=?", int(r.ref)):
            listen.append((r.kind, r.ref, r.title, next((t.cover for t in db.playlist(int(r.ref)) if t.cover), "")))
        elif r.kind in ("pod", "book"):
            row = db.one("SELECT * FROM pods WHERE id=?", int(r.ref))
            if row:
                listen.append((r.kind, r.ref, row.title, row.image or ""))
    seen, unique = set(), []
    for c in channels:
        if c[1] not in seen:
            seen.add(c[1])
            unique.append(c)
    return [(k, t, rows) for k, t, rows in (("films", _("Смотреть"), films), ("channels", _("Каналы"), unique), ("listen", _("Слушать"), listen)) if rows]


# ---- время -------------------------------------------------------------------------------------------
def today():
    return datetime.date.today().isoformat()


def spent(settings):
    kept = settings["kids_spent"]
    return kept.get(today(), 0) if isinstance(kept, dict) else 0


def left(settings, now=None):
    """Сколько секунд ещё можно сегодня. None - без ограничений."""
    now, out = now or datetime.datetime.now(), []
    if settings["kids_minutes"]:
        out.append(settings["kids_minutes"] * 60 + settings["kids_extra"].get(today(), 0) - spent(settings))
    if settings["kids_until"]:
        h, m = map(int, settings["kids_until"].split(":"))
        end = now.replace(hour=h, minute=m, second=0) + datetime.timedelta(seconds=settings["kids_extra"].get(today(), 0))
        rest = (end - now).total_seconds()
        out.append(0 if now.hour < 5 else rest)  # глубокой ночью тоже нельзя
    return None if not out else max(0, min(out))


class Clock(Canvas):
    """Сколько времени осталось: кольцо, которое понемногу тает. Читать для этого не нужно."""
    __gtype_name__ = "MxKidsClock"

    def __init__(self, app, size=64):
        super().__init__(size, size, valign=Gtk.Align.CENTER)
        self.app = app

    def draw(self, paint, w, h):
        rest, s = left(self.app.settings), self.app.settings
        if rest is None:
            return
        whole = max(60, (s["kids_minutes"] or 120) * 60)
        part = max(0, min(1, rest / whole))
        color = rgba("#7bf0a0" if part > .35 else "#ffd166" if part > .12 else "#ff7b6b")
        r = min(w, h) / 2 - 5
        paint.arc(w / 2, h / 2, r, 0, 1, rgba("#ffffff", .22), 7)
        if part > .004:
            paint.arc(w / 2, h / 2, r, 0, part, color, 7)
        paint.text(str(math.ceil(rest / 60)), w / 2, h / 2 - 12, 18, rgba("#ffffff"), 800, .5)


class Sky(Canvas):
    """Небо за карточками: днём облака, вечером звёзды."""
    __gtype_name__ = "MxKidsSky"

    def __init__(self):
        super().__init__(100, 100, hexpand=True, vexpand=True)

    def draw(self, paint, w, h):
        night = not 6 <= time.localtime().tm_hour < 19
        a, b, c = (rgba(x) for x in (("#1b1f4b", "#3a2a78", "#0f1433") if night else ("#4aa8ff", "#7ed0ff", "#b388ff")))
        paint.gradient(0, 0, w, h, [(0, a), (.6, mix(a, b, .8)), (1, c)], 0, True)
        if night:
            for i in range(60):
                x, y = (i * 137.5) % w, (i * 71.3) % (h * .7)
                paint.dot(x, y, 1 + i % 3 * .6, rgba("#ffffff", .35 + i % 4 * .13))
            paint.dot(w - 90, 90, 38, rgba("#ffe9a8"))
            paint.dot(w - 74, 78, 34, mix(a, b, .1))
        else:
            paint.snap.push_opacity(.24)
            for x, y, s in ((.12, .2, 1), (.55, .12, 1.4), (.86, .3, .9), (.3, .62, 1.2), (.75, .7, 1.5)):
                for dx, dy, r in ((0, 0, 34), (34, 8, 26), (-34, 10, 24), (14, -16, 26)):
                    paint.dot(w * x + dx * s, h * y + dy * s, r * s, rgba("#ffffff"))
            paint.snap.pop()


class Tile(Gtk.Box):
    """Большая цветная карточка: картинка и крупное название."""
    __gtype_name__ = "MxKidsTile"

    def __init__(self, app, title, image, look, action, contain=False, done=False, icon=ICON, wide=264):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["mx-kidtile", f"mx-kid{look % len(LOOKS)}"])
        self.set_size_request(wide, -1)
        cover = Cover(app.images, ratio=1.45, radius=18, icon=icon, contain=contain)
        cover.show_image(image, title, corner="✓" if done else "")
        self.append(cover)
        name = label(title, "mx-kidname", xalign=.5, wrap=True, lines=2, ellipsize=3, justify=Gtk.Justification.CENTER)
        name.set_size_request(-1, 52)
        self.append(name)
        press(self, action)


class Kids(Gtk.Overlay):
    """Весь детский экран."""
    __gtype_name__ = "MxKids"

    def __init__(self, app, window):
        super().__init__(child=Sky(), hexpand=True, vexpand=True)
        self.app, self.window, self.on, self.ours, self.tab, self.told, self.beat = app, window, False, False, "", 0, 0
        self.inside, self.grace, self.phone = None, 0, False
        self.back = icon_button("go-previous-symbolic", _("Назад"), lambda: self.open(None), ["circular", "mx-kidbtn"])
        self.title = label("", "mx-kidhead", cut=True, hexpand=True)
        self.clock = Clock(app)
        self.lock = icon_button("system-lock-screen-symbolic", _("Для взрослых"), lambda: ask(app, self.grown), ["circular", "mx-kidbtn"])
        self.full = icon_button("view-fullscreen-symbolic", _("Во весь экран (F)"), lambda: window.unfullscreen() if window.is_fullscreen() else window.fullscreen(), ["circular", "mx-kidbtn"])
        head = Gtk.WindowHandle(child=box(self.back, self.title, self.clock, self.full, self.lock, spacing=14, margin_start=26, margin_end=26, margin_top=18, margin_bottom=10))
        self.tabs = box(spacing=12, halign=Gtk.Align.CENTER, margin_bottom=12)
        self.body = Adw.Bin(vexpand=True)
        self.now = self._player()
        self.add_overlay(box(head, self.tabs, self.body, self.now, vertical=True))
        app.player.connect("media", lambda *_a: self.on and self._playing())
        app.player.connect("state", lambda *_a: self.on and self._playing())
        app.player.connect("position", lambda _p, t: self.on and self.line.set_fraction(min(1, t / app.player.duration) if app.player.duration else 0))

    def _player(self):
        """Для музыки и сказок: одна большая кнопка."""
        p = self.app.player
        self.face = Cover(self.app.images, 74, radius=14, icon="mx-music-symbolic")
        self.song, self.line = label("", "mx-kidname", cut=True), Gtk.ProgressBar(css_classes=["mx-podbar"], margin_top=6)
        self.play = icon_button("media-playback-pause-symbolic", _("Играть или пауза (пробел)"), p.toggle, ["circular", "mx-kidplay"])
        bar = box(self.face, box(self.song, self.line, vertical=True, hexpand=True, valign=Gtk.Align.CENTER), icon_button("media-skip-backward-symbolic", _("Предыдущее"), p.previous, ["circular", "mx-kidbtn"]), self.play,
                  icon_button("media-skip-forward-symbolic", _("Следующее"), lambda: p.next(), ["circular", "mx-kidbtn"]), spacing=16, classes=["mx-kidbar"], margin_start=26, margin_end=26, margin_bottom=18, visible=False)
        return bar

    def _playing(self):
        p, m = self.app.player, self.app.player.current
        shown = m is not None and not m.visual
        self.now.set_visible(shown)
        if shown:
            self.face.show_image(m.cover, m.title)
            self.song.set_label(m.title)
            self.play.set_icon_name("media-playback-start-symbolic" if p.paused else "media-playback-pause-symbolic")
        self.trim()

    def trim(self):
        """В детском плеере только нужные кнопки."""
        stage = self.window.stage
        for b in (stage.archive, stage.record, stage.shot, stage.gear, stage.lists, stage.pip, stage.second, stage.again):
            b.set_visible(False)

    # ---- вкл и выкл --------------------------------------------------------------------------
    def start(self):
        app, w, s = self.app, self.window, self.app.settings
        if self.on:
            return
        if w.couch.on:
            w.couch.toggle(False)
        if w.mini:
            w.toggle_mini()
        d = w.get_visible_dialog()
        while d:
            d.force_close()
            after = w.get_visible_dialog()
            d = after if after is not d else None
        w.close_media()
        w.collapse()
        if app.client:
            app.client.close()
        w.pages["tv"].mosaic.stop()
        self.phone = s["phone"]
        if self.phone:
            app.phone.stop()
        self.on = True
        s.put("kids_on", True)
        app.player.gate = lambda: self.ours
        for name in GUARDED:
            if hasattr(w, name):
                setattr(w, name, lambda *_a, **_k: None)
        w.media_menu = lambda: []
        w.stage.open_side = lambda *_a, **_k: None
        w.room.set_visible_child_name("kids")
        self.inside = None
        self.told = self.grace = 0
        self.refresh()
        w.set_focus(None)

    def stop(self):
        app, w = self.app, self.window
        if not self.on:
            return
        self.on = False
        app.settings.put("kids_on", False)
        app.player.gate = None
        for name in (*GUARDED, "media_menu"):
            w.__dict__.pop(name, None)
        w.stage.__dict__.pop("open_side", None)
        w.close_media()
        w.collapse()
        w.room.set_visible_child_name("all")
        if self.phone:
            app.phone.start()
        w.stage.media()
        w.refresh_page()

    def grown(self):
        """PIN верный: выйти, добавить время или настроить."""
        app, s = self.app, self.app.settings
        d = Adw.AlertDialog(heading=_("Для взрослых"), body="" if left(s) is None else f"{_('Осталось на сегодня')}: {math.ceil(left(s) / 60)} {_('мин')}")
        d.add_response("no", _("Отмена"))
        if left(s) is not None:
            d.add_response("more", _("Ещё 15 минут"))
        d.add_response("out", _("Выйти из детского режима"))
        d.set_response_appearance("out", Adw.ResponseAppearance.SUGGESTED)
        d.set_close_response("no")

        def answer(_d, what):
            if what == "out":
                self.stop()
            elif what == "more":
                rest = left(s)
                extra = {today(): s["kids_extra"].get(today(), 0) + 900}
                if rest == 0:  # после конца отсчёт начинается заново, а не с долга
                    s["kids_extra"] = extra
                    while left(s) < 840 and extra[today()] < 86400:
                        extra[today()] += 60
                s.put("kids_extra", dict(extra))
                s.save()
                self.told = self.grace = 0
                self.refresh()
        d.connect("response", answer)
        d.present(self.window)

    # ---- что на экране ---------------------------------------------------------------------------
    def refresh(self):
        s, db = self.app.settings, self.app.db
        over = left(s) == 0
        self.clock.set_visible(left(s) is not None)
        self.clock.queue_draw()
        clear(self.tabs)
        parts = shelves(db)
        self.back.set_visible(self.inside is not None and not over)
        if over:
            self.title.set_label("")
            self.tabs.set_visible(False)
            return self.body.set_child(box(label("🌙", "mx-kidmoon", xalign=.5), label(_("На сегодня всё"), "mx-kidbig", xalign=.5), label(_("Увидимся завтра!"), "mx-kidname", xalign=.5), vertical=True, spacing=14,
                                           valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER))
        if not parts:
            self.title.set_label("")
            self.tabs.set_visible(False)
            return self.body.set_child(empty(ICON, _("Здесь пока пусто"), _("Взрослые, добавьте сюда мультфильмы, каналы, музыку или сказки: правая кнопка на карточке, «Показывать детям».")))
        if self.inside:
            return self._episodes(self.inside)
        self.title.set_label(_("Привет!"))
        keys = [k for k, _t, _r in parts]
        self.tab = self.tab if self.tab in keys else keys[0]
        self.tabs.set_visible(len(parts) > 1)
        first = None
        for key, title, _rows in parts:
            b = Gtk.ToggleButton(label=title, active=key == self.tab, group=first, css_classes=["pill", "mx-kidtab"])
            first = first or b
            b.connect("toggled", lambda w, k=key: w.get_active() and (setattr(self, "tab", k), GLib.idle_add(lambda: self.refresh() and False)))
            self.tabs.append(b)
        rows = next(r for k, _t, r in parts if k == self.tab)
        self._fill([Tile(self.app, title, image, i, lambda k=kind, r=ref: self.go(k, r), kind == "channel", icon={"channel": "mx-tv-symbolic", "show": "mx-film-symbolic", "video": "mx-film-symbolic"}.get(kind, "mx-music-symbolic"))
                    for i, (kind, ref, title, image) in enumerate(rows)])

    def _fill(self, tiles):
        flow = Adw.WrapBox(child_spacing=20, line_spacing=20, align=.5, margin_start=26, margin_end=26, margin_bottom=26, margin_top=4)
        for t in tiles:
            if self.window.narrow:
                t.set_size_request(150, -1)
            flow.append(t)
        self.body.set_child(scrolled(flow))

    def open(self, show):
        self.inside = show
        self.refresh()

    def _episodes(self, show):
        rows = self.app.db.all("SELECT * FROM videos WHERE show=? ORDER BY season, episode, title", show)
        if not rows:
            self.inside = None
            return self.refresh()
        self.title.set_label(show)
        self.tabs.set_visible(False)
        self._fill([Tile(self.app, f"{r.episode}. {r.title}" if r.episode else r.title, r.thumb or "", i, lambda i=i: self._play([video_media(x) for x in rows], i, rows[i]), done=bool(r.watched), icon="mx-film-symbolic") for i, r in enumerate(rows)])

    # ---- запуск ----------------------------------------------------------------------------------------
    def go(self, kind, ref):
        db, pods = self.app.db, self.app.pods
        if left(self.app.settings) == 0:
            return self.refresh()
        if kind == "show":
            return self.open(ref)
        if kind == "video":
            row = db.video(ref)
            return self._play([video_media(row)], 0, row)
        if kind == "channel":
            rows = next((r for k, _t, r in shelves(db) if k == "channels"), [])
            ids = [r[1] for r in rows]
            return self._play([channel_media(db.channel(int(i))) for i in ids], ids.index(str(ref)) if str(ref) in ids else 0)
        if kind == "album":
            artist, _s, album = ref.partition("\n")
            return self._play([track_media(r) for r in db.album(artist, album)], 0)
        if kind == "playlist":
            return self._play([track_media(r) for r in db.playlist(int(ref)) if r.path], 0)
        if kind == "book":
            row = books.spot(db, int(ref))
            rows = db.all("SELECT id FROM episodes WHERE pod=? AND number>? ORDER BY number", int(ref), row.number)
            return self._play([pods.book(pods.row(row.id)), *[pods.book(pods.row(r.id), 0) for r in rows]], 0)
        if kind == "pod":
            rows = db.all("SELECT id FROM episodes WHERE pod=? AND kind!='trailer' ORDER BY done, position>0 DESC, date DESC LIMIT 20", int(ref))
            return self._play([pods.media(pods.row(r.id)) for r in rows], 0)

    def _play(self, medias, at, row=None):
        if not medias:
            return
        if row is not None and row.position > 30 and not row.watched:
            medias[at].start = max(0, row.position - 3)
        s = self.app.settings
        s["shuffle"], s["repeat"] = False, "off"
        self.ours = True
        try:
            self.app.player.play(medias, at)
        finally:
            self.ours = False
        if medias[at].visual:
            self.window.expand()

    # ---- раз в секунду -------------------------------------------------------------------------------------
    def tick(self):
        """Считаем время, пока что-то играет. За пять минут предупреждаем, в конце даём досмотреть."""
        if not self.on:
            return
        s, p, w = self.app.settings, self.app.player, self.window
        self.beat += 1
        if p.current and p.active and not p.paused:
            s["kids_spent"] = {today(): spent(s) + 1}
            if self.beat % 20 == 0:
                s.save()
        rest = left(s)
        if rest is None:
            return
        if self.beat % 10 == 0:
            self.clock.queue_draw()
        if 0 < rest <= 300 and not self.told and p.current:
            self.told = 1
            text = _("Осталось 5 минут")
            w.stage.say(text, 4) if w.stage_full else self.app.toast(text)
        if rest > 0:
            return
        m = p.current
        if m and m.visual and not m.live and p.duration and p.duration - p.time < 1200 and self.grace < 1200 and not p.paused:
            self.grace += 1  # серия скоро закончится: досмотрим
            p.halt = True
            return
        if m:
            w.close_media()
            w.collapse()
        if self.title.get_label() or self.tabs.get_visible():
            self.inside = None
            self.refresh()


# ---- настройки ----------------------------------------------------------------------------------------------
class Setup(Adw.PreferencesDialog):
    """Для взрослых: что видно детям, сколько времени и PIN."""
    __gtype_name__ = "MxKidsSetup"

    def __init__(self, app):
        super().__init__(title=_("Детский режим"), content_width=app.window.fitted(600, True), content_height=app.window.fitted(740))
        self.app, s = app, app.settings
        page = Adw.PreferencesPage()
        go = Adw.PreferencesGroup(description=_("Вместо программы откроется простой экран только с тем, что вы добавили ниже. Выйти из него можно по PIN-коду"))
        start = Adw.ButtonRow(title=_("Включить детский режим"), start_icon_name=ICON)
        start.add_css_class("suggested-action")  # свои классы строки не затираем
        start.connect("activated", lambda *_a: self._go())
        go.add(start)
        limits = Adw.PreferencesGroup(title=_("Время"), description=_("Считается, только пока что-то играет. За пять минут программа предупредит, а начатую серию даст досмотреть"))
        span = Adw.ComboRow(title=_("В день не больше"), model=Gtk.StringList.new([_("Без ограничения") if not n else f"{n} {_('мин')}" for n in LIMITS]), selected=LIMITS.index(s["kids_minutes"]) if s["kids_minutes"] in LIMITS else 0)
        span.connect("notify::selected", lambda r, _p: s.put("kids_minutes", LIMITS[r.get_selected()]))
        hours = [""] + [f"{h}:{m:02}" for h in range(18, 24) for m in (0, 30)]
        until = Adw.ComboRow(title=_("Вечером до"), model=Gtk.StringList.new([_("Без ограничения"), *hours[1:]]), selected=hours.index(s["kids_until"]) if s["kids_until"] in hours else 0)
        until.connect("notify::selected", lambda r, _p: s.put("kids_until", hours[r.get_selected()]))
        spent_ = Adw.ActionRow(title=_("Сегодня уже"), subtitle=f"{spent(s) // 60} {_('мин')}")
        for r in (span, until, spent_):
            limits.add(r)
        lock = Adw.PreferencesGroup(title=_("PIN-код"))
        change = Adw.ButtonRow(title=_("Сменить PIN") if s["pin"] else _("Придумать PIN"), start_icon_name="dialog-password-symbolic")
        change.connect("activated", lambda *_a: Pin(app, lambda: app.toast(_("PIN сохранён")), True).present(app.window))
        lock.add(change)
        self.list = Adw.PreferencesGroup(title=_("Что видно детям"), description=_("Добавляйте правой кнопкой на карточке канала, фильма, сериала, альбома, книги или подкаста: «Показывать детям»"))
        self.more = Adw.PreferencesGroup(title=_("Похоже на детское"), description=_("Нашлось по названиям папок и групп. Проверьте сами, прежде чем добавлять"))
        self.rows = []
        for g in (go, self.list, self.more, limits, lock):
            page.add(g)
        self.add(page)
        self.fill()

    def _go(self):
        if not self.app.db.value("SELECT 1 FROM kids LIMIT 1"):
            return self.add_toast(Adw.Toast(title=_("Сначала добавьте, что можно детям")))
        go = lambda: (self.force_close(), GLib.timeout_add(250, lambda: self.app.window.kids.start() and False))
        go() if self.app.settings["pin"] else Pin(self.app, go, True).present(self.app.window)

    def fill(self):
        for group, row in self.rows:
            group.remove(row)
        self.rows, db, titles = [], self.app.db, names()

        def add(group, title, note, button):
            row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=GLib.markup_escape_text(note))
            if button:
                row.add_suffix(button)
            group.add(row)
            self.rows.append((group, row))
        have = db.all("SELECT * FROM kids ORDER BY kind, title COLLATE NOCASE")
        for r in have:
            add(self.list, r.title, titles.get(r.kind, ""), icon_button("user-trash-symbolic", _("Убрать"), lambda r=r: (allow(self.app, r.kind, r.ref, "", on=False), self.fill()), ["circular"]))
        if not have:
            add(self.list, _("Пока ничего"), "", None)
        ideas = suggest(db)
        self.more.set_visible(bool(ideas))
        for kind, ref, title, image in ideas[:30]:
            note = titles[kind] + (f" · {plural(db.value('SELECT count(*) FROM channels WHERE grp=? AND kind=?', ref, 'live'), 'канал', 'канала', 'каналов')}" if kind == "group" else "")
            add(self.more, title, note, pill_add(lambda k=kind, r=ref, t=title, i=image: (allow(self.app, k, r, t, i), self.fill())))


def pill_add(action):
    b = pill(_("Добавить"), action)
    b.set_valign(Gtk.Align.CENTER)
    return b
