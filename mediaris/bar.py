"""Нижняя панель проигрывателя."""
import time

from gi.repository import GLib, Gtk

from .art import Canvas, Cover
from .base import _, clock, hhmm
from .ui import box, icon_button, label
from .visuals import WaveSeek

REPEATS = {"off": ("media-playlist-consecutive-symbolic",), "all": ("media-playlist-repeat-symbolic",),
           "one": ("media-playlist-repeat-song-symbolic",)}


class Hop(Canvas):
    """Прыжок на несколько секунд: стрелка по кругу и число внутри."""
    __gtype_name__ = "MxHop"

    def __init__(self, side, size=30):
        super().__init__(size, size, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.side, self.n = side, 0

    def put(self, n):
        if n != self.n:
            self.n = n
            self.queue_draw()

    def draw(self, paint, w, h):
        x, y, r, c = w / 2, h / 2 + 1, min(w, h) / 2 - 4, self.ink
        paint.arc(x, y, r, .06, .94, c, 2) if self.side > 0 else paint.arc(x, y, r, .06, .94, c, 2)
        s = self.side
        paint.path([(x - s * 3.4, y - r - 3.8), (x + s * 1.2, y - r), (x - s * 3.4, y - r + 3.8)], c, 2)
        paint.text(str(self.n), x, y - r * .56, r * .82, c, 700, .5)


class Speed(Gtk.MenuButton):
    """Скорость речи. Запоминается у каждого подкаста."""

    def __init__(self, app):
        from .pods import SPEEDS, speed_text
        super().__init__(css_classes=["flat", "mx-speed"], valign=Gtk.Align.CENTER, tooltip_text=_("Скорость этого подкаста ([ и ])"), visible=False)
        self.app, self.text = app, speed_text
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=4, column_spacing=6, row_spacing=6, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
        for v in SPEEDS:
            b = Gtk.Button(label=speed_text(v), css_classes=["mx-chip"])
            b.connect("clicked", lambda _b, v=v: (app.pods.speed(v), self.popdown()))
            flow.append(Gtk.FlowBoxChild(child=b, focusable=False))
        self.set_popover(Gtk.Popover(child=flow))
        for signal in ("state", "media"):
            app.player.connect(signal, lambda *_a: self.look())
        app.player.connect("position", lambda *_a: self.get_visible() and self.look())
        self.look()

    crowded = staticmethod(lambda: False)  # тесно ли там, где стоит кнопка

    def look(self):
        p = self.app.player
        on = bool(p.current and p.current.extra.get("episode")) and not self.crowded()
        self.set_visible(on)
        if on and self.get_label() != self.text(p.speed):
            self.set_label(self.text(p.speed))


class Transport(Gtk.Box):
    """Кнопки «назад, играть, вперёд» - одни и те же в панели и на большом экране."""

    def __init__(self, app, big=False):
        super().__init__(spacing=14 if big else 6, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.app = app
        p = app.player
        step = ["circular", "step"]
        self.shuffle = icon_button("media-playlist-shuffle-symbolic", _("Вперемешку"),
                                   lambda: p.set_shuffle(not app.settings["shuffle"]), step)
        self.back = icon_button("media-skip-backward-symbolic", _("Предыдущее"), p.previous, step)
        self.play = icon_button("media-playback-start-symbolic", _("Играть или пауза (пробел)"), p.toggle, ["play"])
        self.play.remove_css_class("flat")
        self.spinner = Gtk.Spinner()
        self.ahead = icon_button("media-skip-forward-symbolic", _("Следующее"), lambda: p.next(), step)
        self.repeat = icon_button("media-playlist-consecutive-symbolic", _("Повтор"), self._repeat, step)
        self.hops = []
        for side, name, tip in ((-1, "pod_back", _("Назад")), (1, "pod_ahead", _("Вперёд"))):
            face = Hop(side, 34 if big else 30)
            b = Gtk.Button(child=face, css_classes=["flat", *step], tooltip_text=tip, valign=Gtk.Align.CENTER, visible=False)
            b.connect("clicked", lambda _b, s=side, n=name: app.window.skip(s * app.settings[n]))
            b.face, b.name = face, name
            self.hops.append(b)
        for b in (self.shuffle, self.back, self.hops[0], self.play, self.hops[1], self.ahead, self.repeat):
            self.append(b)
        self._busy = 0
        for signal in ("state", "media", "queue"):
            p.connect(signal, lambda *_a: self.refresh())
        self.refresh()

    def _repeat(self):
        order = ["off", "all", "one"]
        self.app.player.set_repeat(order[(order.index(self.app.settings["repeat"]) + 1) % 3])

    def refresh(self):
        p, s = self.app.player, self.app.settings
        live = bool(p.current and p.current.live)
        narrow = getattr(self, "narrow", False)
        talk = bool(p.current and p.current.extra.get("episode"))  # в разговоре прыгают по секундам, а не вперемешку
        self.shuffle.set_visible(not live and not narrow and not talk)
        self.repeat.set_visible(not live and not narrow and not talk)
        for b in self.hops:
            b.set_visible(talk)
            b.face.put(s[b.name])
        self.back.set_visible(not talk or len(p.queue) > 1 and not narrow)
        self.ahead.set_visible(not talk or len(p.queue) > 1 and not narrow)
        (self.shuffle.add_css_class if s["shuffle"] else self.shuffle.remove_css_class)("mx-on")
        (self.repeat.add_css_class if s["repeat"] != "off" else self.repeat.remove_css_class)("mx-on")
        self.repeat.set_icon_name(REPEATS[s["repeat"]][0])
        self.repeat.set_tooltip_text({"off": _("Повтор выключен"), "all": _("Повторять список"),
                                      "one": _("Повторять одну")}[s["repeat"]])
        busy = p.loading and p.current is not None
        if busy and not self._busy:  # крутилка только если ждём заметное время
            self._busy = GLib.timeout_add(350, self._wait)
        elif not busy:
            if self._busy:
                GLib.source_remove(self._busy)
                self._busy = 0
            self.spinner.stop()
            self.play.set_icon_name("media-playback-start-symbolic" if p.paused or not p.active
                                    else "media-playback-pause-symbolic")
        self.set_sensitive(p.current is not None)

    def _wait(self):
        self.play.set_child(self.spinner)
        self.spinner.start()
        return True if self.app.player.loading else self._waited()

    def _waited(self):
        self._busy = 0
        return False


class Volume(Gtk.Box):
    def __init__(self, app, width=110):
        super().__init__(spacing=2, valign=Gtk.Align.CENTER, css_classes=["mx-volume"])
        self.app = app
        self.button = icon_button("audio-volume-high-symbolic", _("Выключить звук (M)"),
                                  lambda: app.player.set_mute(not app.settings["muted"]), ["circular"])
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 2)
        self.scale.set_size_request(width, -1)
        self.scale.set_tooltip_text(_("Громкость. Выше 100 % - усиление"))
        self.scale.update_property([Gtk.AccessibleProperty.LABEL], [_("Громкость")])
        self.scale.set_value(app.settings["volume"])
        self.changing = False
        self.scale.connect("value-changed", self._changed)
        self.append(self.button)
        self.append(self.scale)
        app.player.connect("state", lambda *_a: self.refresh())
        self.refresh()

    def _changed(self, scale):
        if not self.changing:
            value = scale.get_value()
            self.app.player.set_volume(100 if abs(value - 100) < 3 else value)

    def refresh(self):
        value, muted = self.app.settings["volume"], self.app.settings["muted"]
        self.changing = True
        if abs(self.scale.get_value() - value) > .5:
            self.scale.set_value(value)
        self.changing = False
        (self.add_css_class if value > 100 else self.remove_css_class)("loud")
        self.button.set_icon_name("audio-volume-muted-symbolic" if muted or value <= 0 else
                                  "audio-volume-low-symbolic" if value < 34 else
                                  "audio-volume-medium-symbolic" if value < 67 else "audio-volume-high-symbolic")


class Rec(Gtk.Button):
    """Запись эфира одной кнопкой: «Запись», а пока пишется - сколько уже записано."""
    __gtype_name__ = "MxRec"

    def __init__(self, app, window, words=True, kinds=("channel", "station")):
        super().__init__(css_classes=["mx-recbutton"], valign=Gtk.Align.CENTER)
        self.app, self.words, self.kinds, self.short, self.beat = app, words, kinds, False, 0
        self.dot, self.word = Gtk.Box(css_classes=["mx-recdot"], valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER), label("", "mx-title")
        self.set_child(box(self.dot, self.word, spacing=8, halign=Gtk.Align.CENTER))
        self.connect("clicked", lambda *_a: window.record())
        app.player.connect("state", lambda *_a: self.look())
        app.player.connect("streamtitle", lambda *_a: self.look())
        app.player.connect("media", lambda *_a: self.look())
        self.connect("map", lambda *_a: self.look())
        self.look()

    def look(self):
        p = self.app.player
        m, on = p.current, bool(p.recording)
        self.set_visible(m is not None and m.kind in self.kinds)
        (self.add_css_class if on else self.remove_css_class)("on")
        song = m is not None and m.kind == "station" and bool(p.stream_title) and self.app.settings["rec_song"]
        if on:
            self.word.set_label(clock(time.monotonic() - p.rec_at + p.rec_early))
            self.set_tooltip_text((_("Идёт запись песни до её конца. Нажмите, чтобы закончить раньше (R)") if p.rec_song else _("Идёт запись. Нажмите, чтобы закончить (R)")))
        else:
            self.word.set_label(_("Записать песню") if song and self.words == "song" else _("Запись"))
            self.set_tooltip_text(_("Записать эту песню целиком, с начала (R)") if song else _("Записать эфир (R)"))
        self.word.set_visible(on or bool(self.words) and not self.short)
        self.update_property([Gtk.AccessibleProperty.LABEL], [self.get_tooltip_text()])
        if on and not self.beat and self.get_mapped():
            self.beat = GLib.timeout_add(500, self._beat)

    def _beat(self):
        if not self.app.player.recording or not self.get_mapped():
            self.beat = 0
            return False
        self.word.set_label(clock(time.monotonic() - self.app.player.rec_at + self.app.player.rec_early))
        return True


class Bar(Gtk.Box):
    def __init__(self, app, window):
        super().__init__(spacing=18, css_classes=["mx-bar"])
        self.app, self.window = app, window
        p = app.player
        self.cover = Cover(app.images, size=52, radius=10)
        self.cover.set_cursor_from_name("pointer")
        self.cover.set_valign(Gtk.Align.CENTER)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: window.expand())
        self.cover.add_controller(click)
        self.title = label("", "mx-title", cut=True)
        self.note = label("", "mx-note", cut=True)
        names = box(self.title, self.note, vertical=True, valign=Gtk.Align.CENTER, hexpand=True)
        self.heart = icon_button("mx-heart-symbolic", _("В любимые"), window.love, ["circular", "mx-heart"])
        self.left = box(self.cover, names, self.heart, spacing=12)
        self.left.set_size_request(230, -1)
        self.append(self.left)

        self.transport = Transport(app)
        self.append(self.transport)
        self.now = label("0:00", "mx-time", width_chars=6, xalign=1)
        self.wave = WaveSeek(46)
        self.wave.connect("seek", lambda _w, t: window.seek_to(t))
        self.total = label("0:00", "mx-time", width_chars=6)
        self.live = label("", "mx-tag", "mx-live", visible=False, valign=Gtk.Align.CENTER)
        self.append(box(self.live, self.now, self.wave, self.total, spacing=8, hexpand=True))

        self.record = Rec(app, window)
        self.eq = icon_button("mx-eq-symbolic", _("Звук и эквалайзер"), window.show_sound, ["circular"])
        self.queue = icon_button("mx-queue-symbolic", _("Очередь"), lambda: window.show_queue(self.queue), ["circular"])
        self.pip = icon_button("mx-pip-symbolic", _("Компактный вид (I)"), window.toggle_mini, ["circular"])
        self.up = icon_button("go-up-symbolic", _("Развернуть"), window.expand, ["circular"])
        self.volume = Volume(app)
        self.speed = Speed(app)
        self.speed.crowded = lambda: getattr(self, "narrow", False)
        self.append(box(self.record, self.speed, self.volume, self.eq, self.queue, self.pip, self.up, spacing=2))
        p.connect("media", lambda *_a: self.media())
        p.connect("state", lambda *_a: self.state())
        p.connect("streamtitle", lambda *_a: self.media())
        p.connect("position", lambda _p, t: self.position(t))
        app.settings.watchers.append(lambda n, _v: n in ("eq_on", "night", "voice") and self.state())
        self.media()

    def media(self):
        m = self.app.player.current
        self.set_visible(m is not None)
        if not m:
            return
        title, note = self.window.names()
        self.title.set_label(title)
        self.title.set_tooltip_text(title)
        self.note.set_label(note)
        self.cover.icon = {"station": "mx-radio-symbolic", "track": "mx-music-symbolic",
                           "channel": "mx-tv-symbolic", "episode": "mx-book-symbolic" if m.extra.get("book") else "mx-podcast-symbolic"}.get(m.kind, "mx-film-symbolic")
        self.cover.contain = m.live
        self.cover.show_image(m.cover, m.extra.get("album") or m.title)
        self.wave.set_visible(True)
        self.love_state()
        self.state()

    def love_state(self):
        on = self.window.loved()
        self.heart.set_visible(on is not None and not getattr(self, "narrow", False))
        self.heart.set_icon_name("mx-heart-filled-symbolic" if on else "mx-heart-symbolic")
        (self.heart.add_css_class if on else self.heart.remove_css_class)("on")

    def state(self):
        p, s = self.app.player, self.app.settings
        m = p.current
        if not m:
            return
        (self.eq.add_css_class if s["eq_on"] or s["night"] or s["voice"] else self.eq.remove_css_class)("mx-on")
        self.record.short = getattr(self, "narrow", False)
        self.record.look()
        self.live.set_visible(m.live)
        self.position(p.time)

    def position(self, t):
        if not self.get_mapped():
            return
        p = self.app.player
        m = p.current
        if m and m.live:
            text, back = self.window.live_state()
            self.live.set_label(text)
            (self.live.add_css_class if back else self.live.remove_css_class)("back")
            show = self.window.programme if m.kind == "channel" else None
            self.wave.set_visible(True)
            if show:
                now = time.time()
                self.now.set_label(hhmm(show.start))
                self.total.set_label(hhmm(show.stop))
                self.wave.set_position(now - show.start, show.stop - show.start)
            else:
                self.now.set_label(clock(t))
                self.total.set_label("")
                self.wave.set_position(0, 0)
            return
        self.now.set_label(clock(t))
        self.total.set_label(clock(p.duration))
        self.wave.set_position(t, p.duration)
