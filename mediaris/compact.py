"""Компактный вид музыки и радио: маленькое окно с обложкой, волной и главными кнопками."""
from gi.repository import Gtk

from .art import Ambient, Cover
from .bar import Rec, Transport
from .base import _, clock
from .ui import box, icon_button, label
from .visuals import Visual, WaveSeek


class Compact(Gtk.Overlay):
    SIZE = (460, 172)
    TALL = (320, 470)  # окно вытянули вверх: большая обложка сверху, кнопки под ней

    def __init__(self, app, window):
        super().__init__(css_classes=["mx-now", "mx-compact", "background"], overflow=Gtk.Overflow.HIDDEN)
        self.app, self.window = app, window
        p = app.player
        self.ambient = Ambient()
        self.ambient.strength = 1.9
        self.set_child(self.ambient)
        self.cover = Cover(app.images, size=140, radius=16, valign=Gtk.Align.CENTER)
        self.title, self.note = label("", "mx-h2", cut=True), label("", "mx-note", cut=True)
        self.heart = icon_button("mx-heart-symbolic", _("В любимые"), window.love, ["circular", "mx-heart"])
        top = box(box(self.title, self.note, vertical=True, hexpand=True, valign=Gtk.Align.CENTER),
                  icon_button("view-fullscreen-symbolic", _("Большое окно (I)"), window.toggle_mini, ["circular"]),
                  icon_button("window-close-symbolic", _("Закрыть"), window.close_or_stop, ["circular"]), spacing=0)
        self.wave = WaveSeek(40)
        self.wave.connect("seek", lambda _w, t: window.seek_to(t))
        self.visual = Visual("strip")
        self.visual.set_size_request(-1, 40)
        self.visual.set_vexpand(False)
        self.visual.clock = window.play_clock
        self.time = label("", "mx-time", width_chars=11, xalign=1)
        self.transport = Transport(app)
        self.record = Rec(app, window, False, ("station",))
        low = box(self.heart, self.transport, self.record, self.time, spacing=4)
        self.transport.set_hexpand(True)
        right = box(top, self.wave, self.visual, low, vertical=True, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        self.tall = False
        self.body = box(self.cover, right, spacing=16, margin_start=16, margin_end=12, margin_top=10, margin_bottom=10)
        self.add_overlay(Gtk.WindowHandle(child=self.body))
        for signal in ("media", "streamtitle", "state"):
            p.connect(signal, lambda *_a: self.refresh())
        p.connect("position", lambda _p, t: self.position(t))
        self.connect("map", lambda *_a: self.refresh())

    def shape(self, w, h):
        """Лёжа или стоя - по форме окна. Возвращает True, если вид сменился."""
        tall = h > 260 and h > w * .8
        if tall == self.tall:
            return False
        self.tall = tall
        self.body.set_orientation(Gtk.Orientation.VERTICAL if tall else Gtk.Orientation.HORIZONTAL)
        self.body.set_margin_end(16 if tall else 12)
        self.body.set_margin_top(16 if tall else 10)
        self.cover.size = 288 if tall else 140
        self.cover.set_halign(Gtk.Align.CENTER if tall else Gtk.Align.FILL)
        self.cover.queue_resize()
        return True

    def refresh(self):
        m = self.app.player.current
        if not m or not self.get_mapped():
            return
        title, note = self.window.names()
        self.title.set_label(title)
        self.title.set_tooltip_text(title)
        self.note.set_label(note)
        station = m.kind == "station"
        self.cover.contain = station
        self.cover.icon = "mx-radio-symbolic" if station else ("mx-book-symbolic" if m.extra.get("book") else "mx-podcast-symbolic") if m.kind == "episode" else "mx-music-symbolic"
        self.cover.show_image(m.cover, m.extra.get("album") or m.title)
        self.wave.set_visible(not station)
        self.visual.set_visible(station)
        self.transport.shuffle.set_visible(False)
        self.transport.repeat.set_visible(False)
        on = self.window.loved()
        self.heart.set_visible(on is not None)
        self.heart.set_icon_name("mx-heart-filled-symbolic" if on else "mx-heart-symbolic")
        (self.heart.add_css_class if on else self.heart.remove_css_class)("on")
        self.visual.animate(station and not self.app.player.paused or station and self.visual.level.max() > .004)
        self.position(self.app.player.time)

    def position(self, t):
        if self.get_mapped():
            p = self.app.player
            live = p.current and p.current.live
            self.time.set_label(self.window.live_state()[0] if live else f"{clock(t)} / {clock(p.duration)}")
            self.wave.set_position(t, p.duration)
