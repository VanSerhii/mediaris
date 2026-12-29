"""Экран видео и телевидения: плавающая панель управления, панели справа со вкладками, мини-окно."""

import os
import time

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from . import scan
from .art import Cover
from .base import _, cache_path, clock, hhmm, key
from .subs import SubsDialog
from .ui import Chips, List, box, clear, icon_button, label, pill, scrolled
from .bar import Rec, Transport, Volume
from .videoview import VideoView
from .visuals import LineSeek
from .zoom import Zoom

SPEEDS = (.5, .75, 1, 1.25, 1.5, 1.75, 2)
ASPECTS = [("-1", "Как в файле"), ("16:9", "16:9"), ("4:3", "4:3"), ("21:9", "21:9"), ("1:1", "1:1")]
LANGS = {"rus": "Русский", "ru": "Русский", "eng": "English", "en": "English", "ukr": "Українська",
         "uk": "Українська", "pol": "Polski", "pl": "Polski", "ger": "Deutsch", "deu": "Deutsch", "de": "Deutsch",
         "fre": "Français", "fra": "Français", "fr": "Français", "spa": "Español", "es": "Español",
         "ita": "Italiano", "it": "Italiano", "jpn": "日本語", "ja": "日本語", "tur": "Türkçe", "kaz": "Қазақша"}


def track_name(track, index):
    parts = [LANGS.get(track.get("lang") or "", (track.get("lang") or "").upper()), track.get("title") or ""]
    text = " · ".join(p for p in dict.fromkeys(parts) if p)
    channels = track.get("demux-channel-count")
    more = {1: _("моно"), 2: _("стерео"), 6: "5.1", 8: "7.1"}.get(channels, "") if track.get("type") == "audio" else ""
    codec = (track.get("codec") or "").upper().replace("SUBRIP", "SRT").replace("HDMV_PGS_SUBTITLE", "PGS")
    tail = " ".join(x for x in (codec, more) if x)
    return (text or f"{_('Дорожка')} {index}") + (f"  ({tail})" if tail else "")


class ChannelRow(Gtk.Box):
    """Канал в боковом списке: значок, номер, что идёт сейчас."""

    def __init__(self, app):
        super().__init__(spacing=10, css_classes=["mx-track"])
        self.app = app
        self.logo = Cover(app.images, size=36, ratio=1.4, radius=7, icon="mx-tv-symbolic", contain=True)
        self.logo.shade = False
        self.name = label("", "mx-title", cut=True)
        self.show = label("", "mx-note", cut=True)
        self.bar = Gtk.ProgressBar(css_classes=["osd"], visible=False)
        self.append(self.logo)
        self.append(box(self.name, self.show, self.bar, vertical=True, hexpand=True, valign=Gtk.Align.CENTER))

    def put(self, row, _index=0):
        self.logo.show_image(row.logo or "", row.name)
        self.name.set_label(f"{row.num}  {row.name}")
        now = self.app.window.now_map().get(row.epg)
        self.show.set_label(now.title if now else "")
        self.show.set_visible(bool(now))
        self.bar.set_visible(bool(now))
        if now:
            self.bar.set_fraction(min(1, (time.time() - now.start) / max(1, now.stop - now.start)))
        current = self.app.player.current
        on = bool(current and current.kind == "channel" and current.ref == row.id)
        (self.add_css_class if on else self.remove_css_class)("on")


class Stage(Gtk.Overlay):
    def __init__(self, app, window):
        super().__init__(css_classes=["mx-stage"], overflow=Gtk.Overflow.HIDDEN)
        self.app, self.window = app, window
        p = app.player
        self.docked = False
        self.layers, self.factor = [], 1.0
        self.view = VideoView(p.mpv)
        self.holder = Gtk.GraphicsOffload(child=self.view, black_background=True, enabled=Gtk.GraphicsOffloadEnabled.ENABLED
                                          if app.settings["offload"] else Gtk.GraphicsOffloadEnabled.DISABLED)
        self.set_child(self.holder)
        self.note = Adw.StatusPage(css_classes=["compact", "mx-fail"], visible=False, can_target=True)
        self.other = pill(_("Другой источник"), lambda: p.current and "other" in p.current.extra and p.current.extra["other"]())
        self.note.set_child(box(pill(_("Повторить"), lambda: p.play_at(p.at), "suggested-action"), self.other,
                                pill(_("Закрыть"), window.close_media), spacing=10, halign=Gtk.Align.CENTER))
        self._layer(self.note)
        self.spinner = Adw.Spinner(width_request=54, height_request=54, halign=Gtk.Align.CENTER,
                                   valign=Gtk.Align.CENTER, visible=False, can_target=False)
        self._layer(self.spinner)
        self._top()
        self._low()
        self._side()
        self.osd_text = label("", "mx-osdtext")
        self.osd_bar = Gtk.ProgressBar(visible=False, width_request=170)
        self.osd = box(self.osd_text, self.osd_bar, vertical=True, spacing=8, classes=["mx-osd"], halign=Gtk.Align.START, valign=Gtk.Align.START,
                       margin_top=62, margin_start=18, visible=False, can_target=False)
        self._layer(self.osd)
        self.digits = label("", "mx-osd", "mx-digits", halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=70,
                            margin_end=40, visible=False, can_target=False)
        self._layer(self.digits)
        self._leap()
        self._dock_buttons()
        self._osd_timer = self._hide_timer = self._click_timer = 0
        self._thumb_ask = None
        self.shown, self.panel_top, self._drag = True, 0, None

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._moved)
        motion.connect("leave", lambda *_a: self.docked and self._show_dock(False))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect("released", self._clicked)
        self.holder.add_controller(click)
        middle = Gtk.GestureClick(button=3)
        middle.connect("pressed", lambda *_a: None if self.docked else self.open_side("video"))
        self.holder.add_controller(middle)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", self._wheel)
        self.holder.add_controller(wheel)
        p.connect("media", lambda *_a: self.media())
        p.connect("state", lambda *_a: self.state())
        p.connect("tracks", lambda *_a: self.tracks())
        p.connect("position", lambda _p, t: self.position(t))
        p.connect("failed", lambda _p, text: self.fail(text))

    def _layer(self, child):
        layer = Zoom(child)
        self.layers.append(layer)
        self.add_overlay(layer)

    def zoom(self, w, h, factor):
        """Размер надписей и кнопок поверх видео. Если ряд кнопок не помещается, он уменьшается."""
        if self.docked:
            w, factor = w, self.window.deck.factor
            for layer in self.layers:
                layer.scale(factor)
            return
        self.epg_text.set_lines(3 if h / factor > 560 else 2 if h / factor > 420 else 1)
        least = max(self.low.measure(Gtk.Orientation.HORIZONTAL, -1)[0] + (12 if self.window.mini else 28), self.top.measure(Gtk.Orientation.HORIZONTAL, -1)[0], 1)
        tall = self.low.measure(Gtk.Orientation.VERTICAL, -1)[0] + self.top.measure(Gtk.Orientation.VERTICAL, -1)[0] + 26
        self.factor = max(.45, min(factor, w / least, h / tall))
        for layer in self.layers:
            layer.scale(self.factor)
        self.app.player.set("sub-scale", round(min(1, w / h / 1.6), 2))  # узкий высокий экран: субтитры по ширине
        self.thumb.size = round(112 * self.factor)
        self.thumb.queue_resize()
        self._place()
        GLib.timeout_add(120, lambda: self._lift(self.shown and not self.docked) and False)

    def _place(self, spot=None):
        """Вид панели и просьба поставить её заново. Само место считает _spot_of, когда известен размер окна."""
        self._moving = spot
        mini = self.window.mini
        flat = self.app.settings["osc"] == "bottom" and not mini
        (self.low.add_css_class if flat else self.low.remove_css_class)("flat")
        self.low.set_size_request(-1 if flat or mini else 660, -1)
        self.queue_allocate()

    def _spot_of(self, _overlay, child, area):
        """Плавающая панель стоит там, где её оставили; место хранится долями, поэтому годится для любого окна."""
        if child is not self.low_layer:
            return False
        w, h, s, mini, f = self.get_width(), self.get_height(), self.app.settings, self.window.mini, self.factor
        least, best = child.measure(Gtk.Orientation.HORIZONTAL, -1)[:2]
        if self.side.get_reveal_child() and w - self.side_layer.get_width() > least + 28 * f:  # панель справа открыта - управление рядом, а не под ней
            w -= self.side_layer.get_width()
        if s["osc"] == "bottom" and not mini:
            area.width = max(w, least)
            area.height = child.measure(Gtk.Orientation.VERTICAL, area.width)[1]
            area.x, area.y = 0, h - area.height
        else:
            edge, head, foot = round((6 if mini else 14) * f), round(58 * f), round((6 if mini else 24) * f)
            area.width = max(least, min(best, w - 2 * edge))
            area.height = child.measure(Gtk.Orientation.VERTICAL, area.width)[1]
            cx, cy = (.5, 1) if mini else self._moving or s["osc_spot"]
            low = max(edge, h - area.height - foot)
            area.x = max(0, round(edge + max(0, w - area.width - 2 * edge) * cx))
            area.y = round(min(head, low) + max(0, low - head) * cy)
        self.panel_x = area.x
        if self.panel_top != area.y:
            self.panel_top = area.y
            GLib.idle_add(self._around, priority=GLib.PRIORITY_DEFAULT)
        return True

    def _shade(self, *_a):
        self.epg_reveal.set_visible(self.epg.get_visible() and not self.docked and not self.window.mini)

    def _around(self):
        """Описание передачи и «пропустить заставку» держатся над панелью."""
        h, f = self.get_height(), self.factor
        near = self.panel_top > h * .55
        self.epg.set_margin_bottom(round((h - self.panel_top) / f) + 4 if near else 22)
        self.leap.set_margin_bottom(round((h - self.panel_top) / f) + 14 if near else 40)
        self._lift(self.shown and not self.docked)
        return False

    def _grip(self):
        """Панель можно взять за любое пустое место и перетащить; двойной щелчок возвращает её вниз."""
        drag = Gtk.GestureDrag(button=1)

        def where(x, y):
            _ok, spot = self.low.compute_point(self, _p(x, y))
            return spot.x, spot.y

        def begin(g, x, y):
            under = self.low.pick(x, y, Gtk.PickFlags.DEFAULT)
            while under and under is not self.low:
                if isinstance(under, (Gtk.Button, Gtk.Scale, LineSeek)):
                    return g.set_state(Gtk.EventSequenceState.DENIED)
                under = under.get_parent()
            if self.window.mini or self.app.settings["osc"] == "bottom":
                return g.set_state(Gtk.EventSequenceState.DENIED)
            self._drag = (self.panel_x, self.panel_top, *where(x, y))

        def move(g, dx, dy):
            if not self._drag or not self._moving and abs(dx) + abs(dy) < 6:  # пока это просто щелчок
                return
            g.set_state(Gtk.EventSequenceState.CLAIMED)
            left, top, x0, y0 = self._drag  # указатель считаем от окна: сама панель едет вместе с ним
            _ok, x, y = g.get_start_point()
            x, y = where(x + dx, y + dy)
            w, h, f = self.get_width(), self.get_height(), self.factor
            edge, head = 14 * f, 56 * f
            wide, high = self.low_layer.get_width(), self.low_layer.get_height()
            cx = min(1, max(0, (left + x - x0 - edge) / max(1, w - wide - 2 * edge)))
            cy = min(1, max(0, (top + y - y0 - head) / max(1, h - high - 24 * f - head)))
            self._spot = (.5 if abs(cx - .5) < .03 else round(cx, 4), 1 if cy > .97 else round(cy, 4))
            self._place(self._spot)

        def end(*_a):
            if self._drag and getattr(self, "_spot", None):
                self.app.settings.put("osc_spot", list(self._spot))
                self._lift(True)
            self._drag = self._spot = self._moving = None
        drag.connect("drag-begin", begin)
        drag.connect("drag-update", move)
        drag.connect("drag-end", end)
        self.low.add_controller(drag)
        twice = Gtk.GestureClick(button=1)
        twice.connect("pressed", lambda _g, n, x, y: n == 2 and self.low.pick(x, y, Gtk.PickFlags.DEFAULT) in (None, self.low, self.row, self.left, self.right)
                      and (self.app.settings.put("osc_spot", [.5, 1]), self._place()))
        self.low.add_controller(twice)

    def _top(self):
        w = self.window
        self.title = label("", "mx-stagetitle", cut=True, xalign=.5)
        self.sub = label("", "mx-stagesub", cut=True, xalign=.5)
        self.badge = label("", "mx-tag", valign=Gtk.Align.CENTER, visible=False)
        self.rec = label("", "mx-tag", "mx-live", valign=Gtk.Align.CENTER, visible=False)
        self.down = icon_button("go-down-symbolic", _("Свернуть в угол (Esc)"), w.collapse, ["circular"])
        close = icon_button("window-close-symbolic", _("Закрыть"), w.close_or_stop, ["circular"])
        names = box(self.title, self.sub, vertical=True, valign=Gtk.Align.CENTER)
        self.top = Gtk.WindowHandle(valign=Gtk.Align.START, child=Gtk.CenterBox(
            start_widget=box(self.down, self.rec, spacing=8), center_widget=names, end_widget=box(self.badge, close, spacing=8), css_classes=["mx-osctop"]))
        self.top_reveal = Gtk.Revealer(child=self.top, transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                       valign=Gtk.Align.START, reveal_child=True)
        self._layer(self.top_reveal)

    def _low(self):
        app, w = self.app, self.window
        app.settings.watchers.append(lambda n, _v: n == "osc" and self._place())
        self.seek = LineSeek()
        self.seek.connect("seek", lambda _s, t: w.seek_to(t))
        self.seek.connect("hover", self._hover)
        self.now, self.total = label("0:00", "mx-time"), label("0:00", "mx-time")
        self.now.set_size_request(48, -1)
        # про передачу - отдельно от панели, крупно, внизу слева
        self.epg_now = label("", "mx-showname", cut=True)
        self.epg_text = label("", "mx-showtext", wrap=True, lines=3, max_width_chars=95, cut=True)
        self.epg_next = label("", "mx-shownext", cut=True)
        self.epg = box(self.epg_now, self.epg_text, self.epg_next, vertical=True, spacing=5, visible=False, halign=Gtk.Align.START)
        self.epg_reveal = Gtk.Revealer(child=box(self.epg, classes=["mx-shadow-low"]), transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                       valign=Gtk.Align.END, reveal_child=True, can_target=False)
        self._layer(self.epg_reveal)
        self.epg.connect("notify::visible", self._shade)
        self.live = Gtk.Button(css_classes=["mx-tag", "mx-live"], valign=Gtk.Align.CENTER,
                               tooltip_text=_("Вернуться в прямой эфир"))
        self.live.connect("clicked", lambda *_a: w.to_live())
        self.again = Gtk.Button(label=_("С начала"), css_classes=["mx-tag"], valign=Gtk.Align.CENTER, tooltip_text=_("Смотреть передачу с начала"))
        self.again.connect("clicked", lambda *_a: w.watch_from_start())
        self.archive = icon_button("mx-archive-symbolic", _("Архив канала"), w.seek_archive_here, ["circular"])
        self.second = icon_button("mx-mosaic-symbolic", _("Второй канал рядом"), lambda: w.beside(), ["circular"])
        self.has_archive = False
        self.transport = Transport(app)
        self.transport.set_spacing(2)
        self.transport.narrow = True  # порядок и повтор живут в панели «Очередь»
        self.transport.refresh()
        self.back10 = icon_button("media-seek-backward-symbolic", _("Назад на 10 секунд (←)"),
                                  lambda: w.skip(-10), ["circular"])
        self.on30 = icon_button("media-seek-forward-symbolic", _("Вперёд на 30 секунд"), lambda: w.skip(30), ["circular"])
        self.record = Rec(app, w, kinds=("channel",))
        self.shot = icon_button("camera-photo-symbolic", _("Снимок кадра (S)"), w.screenshot, ["circular"])
        self.subs = icon_button("media-view-subtitles-symbolic", _("Субтитры (C)"), w.cycle_subs, ["circular"])
        self.speed = Gtk.Button(label="1×", css_classes=["mx-tag"], valign=Gtk.Align.CENTER, tooltip_text=_("Скорость ([ и ])"), visible=False)
        self.speed.connect("clicked", lambda *_a: self._next_speed())
        self.gear = icon_button("emblem-system-symbolic", _("Картинка, звук, субтитры (P)"), lambda: self.open_side("video"), ["circular"])
        self.lists = icon_button("mx-queue-symbolic", _("Список справа (L)"), lambda: self.open_side("list"), ["circular"])
        self.pip = icon_button("mx-pip-symbolic", _("Мини-окно (I)"), w.toggle_mini, ["circular"])
        self.full = icon_button("view-fullscreen-symbolic", _("Во весь экран (F)"), w.toggle_fullscreen, ["circular"])
        self.volume = Volume(app, 96)
        self.left = box(self.volume, hexpand=True, halign=Gtk.Align.START)
        self.right = box(self.second, self.archive, self.record, self.shot, self.subs, self.gear, self.lists, self.pip, self.full, spacing=0, hexpand=True,
                         halign=Gtk.Align.END)
        center = box(self.back10, self.transport, self.on30, spacing=2)
        self.row = Gtk.CenterBox(start_widget=self.left, center_widget=center, end_widget=self.right)
        line = box(self.live, self.again, self.now, self.seek, self.total, self.speed, spacing=8)
        self.seek.set_hexpand(True)
        self.low = box(self.row, line, vertical=True, spacing=2, classes=["mx-osc"])
        self.low_reveal = Gtk.Revealer(child=self.low, transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                       valign=Gtk.Align.END, reveal_child=True)
        self._layer(self.low_reveal)
        self.low_layer = self.layers[-1]
        self._grip()
        self._moving, self.panel_x = None, 0
        self.connect("get-child-position", self._spot_of)
        self.thumb = Cover(app.images, size=112, ratio=16 / 9, radius=10, icon="mx-film-symbolic")
        self.thumb_time = label("", "mx-peektime", halign=Gtk.Align.CENTER, xalign=.5)
        self.peek = box(self.thumb, self.thumb_time, vertical=True, spacing=4, halign=Gtk.Align.START, valign=Gtk.Align.END, visible=False, can_target=False)
        self.add_overlay(self.peek)

    def _side(self):
        """Панель справа во всю высоту: сверху вкладки, ниже содержимое."""
        self.side_stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти канал"), margin_start=12, margin_end=12, margin_bottom=8)
        self.search.connect("search-changed", lambda *_a: self._fill_channels())
        self.list = List(lambda: ChannelRow(self.app), lambda w, row, i: w.put(row, i), self._pick, single=True)
        self.side_stack.add_named(box(self.search, scrolled(self.list.view), vertical=True), "channels")
        self.queue_box = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE,
                                     margin_start=8, margin_end=8, margin_bottom=10)
        self.queue_box.connect("row-activated", lambda _b, r: self.app.player.play_at(r.get_index()))
        order = Transport(self.app)
        for b in (order.back, order.play, order.ahead):
            b.set_visible(False)
        self.queue_count = label("", "mx-note", hexpand=True)
        self.queue_head = box(self.queue_count, order, margin_start=18, margin_end=12, margin_bottom=4)
        self.side_stack.add_named(box(self.queue_head, scrolled(self.queue_box), vertical=True), "queue")
        self.chapter_box = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE,
                                       margin_start=8, margin_end=8, margin_bottom=10)
        self.chapter_box.connect("row-activated", lambda _b, r: self.app.player.seek(r.time))
        self.side_stack.add_named(scrolled(self.chapter_box), "chapters")
        self.columns = {}
        for name in ("video", "audio", "sub"):
            self.columns[name] = box(vertical=True, spacing=14, margin_start=18, margin_end=18, margin_bottom=18, margin_top=4)
            self.side_stack.add_named(scrolled(self.columns[name]), name)
        self.tabs = box(spacing=4, homogeneous=True, hexpand=True, classes=["mx-tabs"])
        head = box(self.tabs, icon_button("window-close-symbolic", _("Закрыть"), self.close_side, ["circular"]), spacing=6,
                   margin_start=12, margin_end=8, margin_top=8, margin_bottom=10)
        panel = box(head, self.side_stack, vertical=True, classes=["mx-glass", "mx-sidepanel"])
        panel.set_size_request(340, -1)
        panel.set_overflow(Gtk.Overflow.HIDDEN)
        self.side_kind = ""
        self.side = Gtk.Revealer(child=panel, transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT,
                                 halign=Gtk.Align.END, reveal_child=False, visible=False)
        self.side.connect("notify::child-revealed", lambda r, _p: r.get_child_revealed() or r.get_reveal_child()
                          or r.set_visible(False))
        self._layer(self.side)
        self.side_layer = self.layers[-1]

    def _draw_tabs(self, rows):
        clear(self.tabs)
        first = None
        for name, text in rows:
            tab = Gtk.ToggleButton(label=text, css_classes=["mx-tab"], active=name == self.side_kind, group=first)
            tab.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            first = first or tab
            tab.connect("clicked", lambda _b, n=name: self.open_side(n, True))
            self.tabs.append(tab)

    def _leap(self):
        """«Пропустить заставку»: отметки присылает домашний сервер, а если он молчит - открытая база."""
        self.leap = pill("", self._over_mark, "mx-leap", icon="media-skip-forward-symbolic")
        self.leap.set_halign(Gtk.Align.END)
        self.leap.set_valign(Gtk.Align.END)
        self.leap.set_margin_end(26)
        self.leap.set_margin_bottom(150)
        self.leap.set_visible(False)
        self.mark = None
        self._layer(self.leap)

    def _over_mark(self):
        p = self.app.player
        if self.mark and self.mark[2] == "credits" and p._neighbour(1) is not None:
            return p.next()
        if self.mark:
            p.seek(self.mark[1])
            self.leap.set_visible(False)

    def _check_marks(self, t):
        p = self.app.player
        marks = p.current.extra.get("marks") if p.current else None
        self.mark = next((k for k in marks or [] if k[0] <= t < k[1] - 1), None)
        after = self.mark and self.mark[2] == "credits" and p._neighbour(1) is not None
        if self.mark:
            self.leap.get_child().set_label(_("Следующая серия") if after else _("Пропустить титры") if self.mark[2] == "credits" else _("Пропустить") if self.mark[2] in ("ad", "preview") else _("Пропустить пересказ") if self.mark[2] == "recap" else _("Пропустить заставку"))
        self.leap.set_visible(bool(self.mark) and not self.window.mini)

    def _dock_buttons(self):
        w = self.window
        self.dock = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE, valign=Gtk.Align.START,
                                 visible=False, child=box(
            icon_button("go-up-symbolic", _("Развернуть"), w.expand, ["circular"]),
            label("", hexpand=True),
            icon_button("mx-pip-symbolic", _("Мини-окно (I)"), w.toggle_mini, ["circular"]),
            icon_button("window-close-symbolic", _("Закрыть"), w.close_media, ["circular"]), classes=["mx-shadow-top"]))
        self._layer(self.dock)

    def _show_dock(self, on):
        self.dock.set_reveal_child(on)

    # ---- состояние -----------------------------------------------------------
    def set_mode(self, docked, mini=False):
        self.docked = docked
        (self.add_css_class if docked else self.remove_css_class)("docked")
        self.top_reveal.set_visible(not docked)
        self.low_reveal.set_visible(not docked)
        self.dock.set_visible(docked)
        self.down.set_visible(not mini)
        self._shade()
        for b in (self.volume, self.gear, self.lists, self.sub):
            b.set_visible(not mini)
        if docked or mini:
            self.close_side()
            self.side.set_visible(False)
        self.pip.set_icon_name("view-restore-symbolic" if mini else "mx-pip-symbolic")
        self.pip.set_tooltip_text(_("Большое окно (I)") if mini else _("Мини-окно (I)"))
        (self.low.add_css_class if mini else self.low.remove_css_class)("mini")
        self.window.deck.seen = None  # масштаб зависит от вида: угол, окно, весь экран
        self.window.deck.queue_allocate()
        self.tracks()
        self.programme()
        self.total.set_visible(not mini)
        self.state()
        self.wake()

    def wake(self):
        """Показать управление и спрятать, когда мышь замрёт."""
        self.shown = True
        self.top_reveal.set_reveal_child(True)
        self.low_reveal.set_reveal_child(True)
        self.epg_reveal.set_reveal_child(True)
        self._lift(not self.docked)
        self.set_cursor(None)
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
        self._hide_timer = GLib.timeout_add(2600, self._hide)

    def _lift(self, on):
        """Субтитры поднимаются над панелью, пока она видна."""
        h = max(200, self.get_height())
        spot = max(45, round(100 * self.panel_top / h) - 1) if on and not self.window.mini and self.panel_top > h * .55 else 100
        if spot != getattr(self, "_subs_at", 100):
            self._subs_at = spot
            self.app.player.set("sub-pos", spot)

    def _hide(self):
        self._hide_timer = 0
        p = self.app.player
        if p.paused or not p.active or self.side.get_reveal_child() or self.seek.dragging or self.docked or self._drag:
            return False
        self.shown = False
        self._lift(False)
        self.top_reveal.set_reveal_child(False)
        self.low_reveal.set_reveal_child(False)
        self.epg_reveal.set_reveal_child(False)
        self.peek.set_visible(False)
        if self.get_mapped() and self.window.stage_full:
            self.set_cursor(Gdk.Cursor.new_from_name("none"))
        return False

    def _moved(self, _c, x, y):
        if getattr(self, "_last", None) == (x, y):
            return
        self._last = (x, y)
        if self.docked:
            self._show_dock(True)
        else:
            self.wake()

    def _clicked(self, _g, count, _x, _y):
        if self.docked:
            return self.window.expand()
        if self.side.get_reveal_child():
            return self.close_side()
        if self._click_timer:
            GLib.source_remove(self._click_timer)
            self._click_timer = 0
        if count >= 2:
            return self.window.toggle_fullscreen()

        def single():
            self._click_timer = 0
            self.app.player.toggle()
            self.wake()
            return False
        self._click_timer = GLib.timeout_add(230, single)

    def _wheel(self, _c, _dx, dy):
        if self.docked:
            return False
        s = self.app.settings
        self.app.player.set_volume(s["volume"] - dy * 4, save=False)
        self.window.say_volume()
        return True

    def say(self, text, seconds=1.1, part=None):
        """Подсказка в углу; part - полоска под текстом: громкость или место в фильме."""
        if self.docked or not self.get_mapped():
            return
        self.osd_text.set_label(text)
        self.osd_bar.set_visible(part is not None)
        if part is not None:
            self.osd_bar.set_fraction(min(1, max(0, part)))
        self.osd.set_visible(True)
        if self._osd_timer:
            GLib.source_remove(self._osd_timer)

        def off():
            self._osd_timer = 0
            self.osd.set_visible(False)
            return False
        self._osd_timer = GLib.timeout_add(int(seconds * 1000), off)

    def media(self):
        m = self.app.player.current
        self.note.set_visible(False)
        self.leap.set_visible(False)
        self.seek.chapters, self.seek.loop, self.seek.buffer = [], (None, None), None
        self.peek.set_visible(False)
        if not m:
            return
        title, sub = self.window.names()
        self.title.set_label(title)
        self.sub.set_label(sub)
        self.sub.set_visible(bool(sub))
        self.has_archive = m.kind == "archive" or m.kind == "channel" and bool(
            self.app.db.value("SELECT catchup FROM channels WHERE id=?", m.ref))
        self.programme()
        if self.side.get_reveal_child():
            self.open_side(self.side_kind if self.side_kind in self.columns else "list", True)
        self.wake()

    def programme(self):
        m, w = self.app.player.current, self.window
        self.again.set_visible(bool(m and m.kind == "channel" and self.has_archive and w.programme and not w.mini))
        if not m or m.kind not in ("channel", "archive"):
            return self.epg.set_visible(False)
        now, then = w.programme, w.programme_next
        if m.kind == "archive":
            p = self.app.player
            now, spot = m.extra["item"], p.at + 1
            then = p.queue[p.order[spot]].extra.get("item") if spot < len(p.order) else None
        self.epg.set_visible(bool(now) and not w.mini)
        if now:
            self.epg_now.set_label(now.title)
            self.epg_text.set_label((now.descr or "").replace("\n", " "))
            self.epg_text.set_visible(bool(now.descr))
            self.epg_next.set_label(f"{_('Далее')} {hhmm(then.start)}  {then.title}" if then else "")

    def state(self):
        p = self.app.player
        m = p.current
        if not m:
            return
        live, mini = m.kind == "channel", self.window.mini
        self.spinner.set_visible(p.loading)
        self.live.set_visible(live or m.kind == "archive")
        if m.kind == "archive":
            self.live.set_label(_("К эфиру"))
            self.live.add_css_class("back")
        self.archive.set_visible(self.has_archive and not mini)
        self.record.short = self.get_width() < 900
        self.record.look()
        self.record.set_visible(live and (not mini or bool(p.recording)))
        self.second.set_visible(live and not mini)
        self.rec.set_visible(bool(p.recording))
        self.rec.set_label("● " + _("ЗАПИСЬ"))
        for b in (self.back10, self.on30):
            b.set_visible(not live and not mini)
        self.speed.set_visible(not live and abs(p.speed - 1) > .01)
        self.shot.set_visible(not mini)
        self.speed.set_label(f"{p.speed:g}×")
        self.seek.loop = (p.loop_a, p.loop_b)
        if p.paused and not self.docked:
            self.wake()
        self.position(p.time)
        if self.window.kids.on:
            self.window.kids.trim()

    def tracks(self):
        p = self.app.player
        self.seek.chapters = p.chapters
        self.subs.set_visible(bool(p.tracks("sub")) and not self.window.mini)
        w, h = p.video_size
        text = ""
        if h:
            text = "8K" if w > 5000 else "4K" if w > 3000 else "Full HD" if w > 1700 else "HD" if w > 1100 else f"{h}p"
        self.badge.set_label(text)
        self.badge.set_visible(bool(text))
        if self.side.get_reveal_child() and self.side_kind in (*self.columns, "chapters"):
            self.open_side(self.side_kind, True, False)

    def position(self, t):
        if self.docked or not self.get_mapped():
            return
        p, w = self.app.player, self.window
        m = p.current
        if m and m.kind == "channel":
            text, back = w.live_state()
            self.live.set_label(text)
            (self.live.add_css_class if back else self.live.remove_css_class)("back")
            show = w.programme
            if show:
                now = time.time()
                length = show.stop - show.start
                behind = w.behind()
                self.now.set_label(hhmm(show.start))
                self.total.set_label(hhmm(show.stop))
                window = p.cache_range
                self.seek.buffer = (max(0, now - show.start - (window[1] - window[0])), now - show.start) if window else None
                self.seek.set_position(max(0, now - show.start - behind), length)
            else:
                self.now.set_label("")
                self.total.set_label("")
                window = p.cache_range or (0, 0)
                self.seek.buffer = None
                self.seek.set_position(max(0, t - window[0]), max(1, window[1] - window[0]))
            return
        self._check_marks(t)
        self.now.set_label(clock(t))
        rest = p.duration - t
        self.total.set_label(f"{clock(p.duration)}  ·  {_('конец в')} {hhmm(time.time() + rest / max(.1, p.speed))}"
                             if p.duration and not w.mini else clock(p.duration))
        self.seek.set_position(t, p.duration)

    def fail(self, text):
        m = self.app.player.current
        if m and m.visual:
            self.note.set_icon_name("network-error-symbolic" if "://" in m.uri else "dialog-error-symbolic")
            self.note.set_title(GLib.markup_escape_text(text))
            self.note.set_description(GLib.markup_escape_text(m.title))
            self.other.set_visible("other" in m.extra)
            self.note.set_visible(not self.docked)

    # ---- кадр под указателем -------------------------------------------------
    def _hover(self, _s, x, second):
        p = self.app.player
        m = p.current
        if x < 0 or not m or m.kind != "video" or not p.duration or p.duration < 20:
            self._thumb_ask = None
            return self.peek.set_visible(False)
        step = max(2, p.duration / 150)
        spot = round(second / step) * step
        width = self.thumb.size * 16 / 9
        ok, point = self.seek.compute_point(self, _p(x, 0))
        if ok:
            self.peek.set_margin_start(int(max(10, min(self.get_width() - width - 10, point.x - width / 2))))
            above = self.panel_top > self.thumb.size + 60  # панель у самого верха - кадр показываем под ней
            self.peek.set_margin_bottom(int(self.get_height() - self.panel_top + 8) if above else
                                        int(max(10, self.get_height() - self.panel_top - self.low_layer.get_height() - self.thumb.size - 50)))
        part = next((c.get("title") for c in reversed(p.chapters) if c.get("time", 0) <= second), "")
        self.thumb_time.set_label(clock(second) + (f"  {part}" if part else ""))
        self.peek.set_visible(True)
        target = cache_path("frames", key(f"{m.uri}|{spot:.0f}") + ".jpg")
        if os.path.exists(target):
            self.thumb.show_image(target, "")
        elif self._thumb_ask != spot:
            self._thumb_ask = spot
            self.app.images.pool.submit(self._grab, m.uri, spot, target)

    def _grab(self, uri, spot, target):
        if self._thumb_ask == spot and scan.grab(uri, spot, target, 320, 8):
            GLib.idle_add(lambda: self._thumb_ask == spot and self.thumb.show_image(target, "") and False)

    # ---- боковая панель ------------------------------------------------------
    def open_side(self, kind, again=False, rise=True):
        """kind: list - каналы или очередь; chapters; video, audio, sub - настройки того, что на экране."""
        m, p = self.app.player.current, self.app.player
        live = bool(m and m.kind == "channel")
        if kind in ("list", "channels", "queue"):
            kind = "channels" if live else "queue"
        group = "settings" if kind in self.columns else "list"
        if self.side.get_reveal_child() and not again and (kind == self.side_kind or kind not in ("audio", "sub")) and ("settings" if self.side_kind in self.columns else "list") == group:
            return self.close_side()
        if kind == "chapters" and not p.chapters:
            kind = "queue"
        self.side_kind = kind
        if group == "settings":
            self._draw_tabs([("video", _("Видео")), ("audio", _("Звук")), ("sub", _("Субтитры"))])
            self._fill_controls(kind)
        else:
            self._draw_tabs([("channels", _("Каналы"))] if live else [("queue", _("Очередь"))] + ([("chapters", _("Главы"))] if p.chapters else []))
            {"channels": self._fill_channels, "queue": self._fill_queue, "chapters": self._fill_chapters}[kind]()
        self.side_stack.set_visible_child_name(kind)
        self.side.set_visible(True)
        self.side.set_reveal_child(True)
        if rise:
            self.wake()

    def close_side(self):
        self.side.set_reveal_child(False)
        self.window.grab()
        self.wake()

    def _fill_channels(self):
        group = self.app.settings["tv_group"]
        rows = self.app.db.channels("live", "" if self.search.get_text() else group, self.search.get_text(), 3000)
        self.list.fill(rows)
        m = self.app.player.current
        spot = next((i for i, r in enumerate(rows) if m and r.id == m.ref), None)
        if spot is not None:
            GLib.idle_add(lambda: self.list.view.scroll_to(max(0, spot - 3), Gtk.ListScrollFlags.NONE, None) and False)

    def _pick(self, _row, index):
        rows = self.list.rows()
        self.window.play_channels(rows, index)

    def _fill_queue(self):
        p = self.app.player
        clear(self.queue_box)
        self.queue_head.set_visible(len(p.queue) > 1)
        self.queue_count.set_label(f"{p.at + 1} {_('из')} {len(p.queue)}")
        for i, spot in enumerate(p.order[:400]):
            m = p.queue[spot]
            cover = Cover(self.app.images, size=40, ratio=16 / 9, radius=6, icon="mx-film-symbolic")
            cover.show_image(m.cover, m.title)
            row = box(cover, box(label(m.title, "mx-title", cut=True), label(m.subtitle, "mx-note", cut=True),
                                 vertical=True, hexpand=True, valign=Gtk.Align.CENTER),
                      label(clock(m.duration) if m.duration else "", "mx-time"), spacing=10,
                      classes=["mx-track"] + (["on"] if i == p.at else []))
            self.queue_box.append(row)

    def _fill_chapters(self):
        p = self.app.player
        clear(self.chapter_box)
        rows = p.chapters
        for i, c in enumerate(rows):
            start, after = c.get("time", 0), rows[i + 1].get("time", 0) if i + 1 < len(rows) else p.duration or 1e9
            row = Gtk.ListBoxRow(child=box(label(c.get("title") or f"{_('Глава')} {i + 1}", "mx-title", cut=True, hexpand=True), label(clock(start), "mx-time"),
                                           spacing=10, classes=["mx-track"] + (["on"] if start <= p.time < after else [])))
            row.time = start
            self.chapter_box.append(row)

    def _choice(self, title, kind, none):
        p = self.app.player
        rows = p.tracks(kind)
        column = box(label(title, "heading"), vertical=True, spacing=4)
        first = None
        chosen = next((t["id"] for t in rows if t.get("selected")), 0)
        options = ([(0, none)] if none else []) + [(t["id"], track_name(t, i)) for i, t in enumerate(rows, 1)]
        for ident, text in options:
            check = Gtk.CheckButton(label=text, active=ident == chosen, group=first)
            inside = check.get_last_child()
            if isinstance(inside, Gtk.Label):
                inside.set_wrap(True)
                inside.set_lines(2)
                inside.set_ellipsize(Pango.EllipsizeMode.END)
            check.set_tooltip_text(text)
            first = first or check
            check.connect("toggled", lambda c, i=ident: c.get_active() and p.set_track(kind, i))
            column.append(check)
        return column

    def _slider(self, title, prop, low, high, step, unit="", digits=0):
        value = float(self.app.player.get(prop, 0) or 0)
        shown = label(f"{value:.{digits}f}{unit}", "mx-time", hexpand=True, xalign=1)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
        scale.set_value(value)
        scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
        if low < 0:
            scale.add_mark(0, Gtk.PositionType.BOTTOM, None)

        def change(s):
            self.app.player.set(prop, s.get_value())
            shown.set_label(f"{s.get_value():.{digits}f}{unit}")
        scale.connect("value-changed", change)
        return box(box(label(title), shown), scale, vertical=True)

    def _switch(self, title, name):
        s = self.app.settings
        switch = Gtk.Switch(active=s[name], valign=Gtk.Align.CENTER)
        switch.connect("notify::active", lambda w, _p: s.put(name, w.get_active()))
        return box(label(title, hexpand=True, wrap=True), switch, spacing=10)

    def _fill_controls(self, name):
        p, c, s = self.app.player, self.columns[name], self.app.settings
        clear(c)
        live = bool(p.current and p.current.live)

        def reset(*props):
            for prop in props:
                p.set(prop, 0)
            p.set("video-aspect-override", "-1") if name == "video" else None
            self._fill_controls(name)
        if name == "video":
            if not live:
                speeds = Chips([(v, f"{v:g}") for v in SPEEDS], p.speed, p.set_speed)
                speeds.set_spacing(3)
                for b in speeds.buttons.values():
                    b.set_hexpand(True)
                    b.get_child().set_xalign(.5)
                    b.add_css_class("flat")
                c.append(box(label(_("Скорость"), "heading"), speeds, vertical=True, spacing=6))
            now = str(p.get("video-aspect-override", "-1"))
            shapes = Chips([(v, _("Как есть") if v == "-1" else t) for v, t in ASPECTS], next((v for v, _t in ASPECTS if v == now), "-1"),
                           lambda v: p.set("video-aspect-override", v))
            shapes.set_spacing(3)
            for b in shapes.buttons.values():
                b.set_hexpand(True)
                b.get_child().set_xalign(.5)
                b.add_css_class("flat")
            c.append(box(label(_("Пропорции"), "heading"), shapes, vertical=True, spacing=6))
            c.append(self._slider(_("Заполнить экран"), "panscan", 0, 1, .05, "", 2))
            c.append(Gtk.Separator())
            for title, prop in ((_("Яркость"), "brightness"), (_("Контраст"), "contrast"), (_("Насыщенность"), "saturation"), (_("Гамма"), "gamma")):
                c.append(self._slider(title, prop, -50, 50, 1))
            c.append(pill(_("Вернуть как было"), lambda: reset("brightness", "contrast", "saturation", "gamma", "panscan")))
            c.append(Gtk.Separator())
            places = Chips([("float", _("Плавает")), ("bottom", _("Внизу"))], s["osc"], lambda v: s.put("osc", v))
            c.append(box(label(_("Панель управления"), "heading"), places, vertical=True, spacing=6))
            if live:
                c.append(pill(_("Записать по расписанию…"), lambda: self.window.plan_dialog(self.app.db.channel(p.current.ref)), icon="media-record-symbolic"))
            c.append(box(label(_("Выключить через"), hexpand=True), self.window.sleep_button()))
        elif name == "audio":
            if p.tracks("audio"):
                c.append(self._choice(_("Звуковая дорожка"), "audio", ""))
            c.append(self._slider(_("Сдвиг звука"), "audio-delay", -5, 5, .05, " " + _("с"), 2))
            c.append(Gtk.Separator())
            c.append(self.window.output_brief())
            c.append(Gtk.Separator())
            c.append(label(_("Сделать звук лучше"), "heading"))
            c.append(self._switch(_("Чёткий голос"), "voice"))
            c.append(self._switch(_("Ночной режим: тихое громче, громкое тише"), "night"))
            if live:
                c.append(self._switch(_("Одинаковая громкость каналов"), "level_tv"))
            c.append(pill(_("Эквалайзер"), self.window.show_sound, icon="mx-eq-symbolic"))
        else:
            c.append(self._choice(_("Субтитры"), "sub", _("Выключены")))
            c.append(pill(_("Открыть файл субтитров…"), self.window.pick_subs))
            if not live:
                c.append(pill(_("Найти в интернете…"), lambda: SubsDialog(self.app).present(self.window), icon="system-search-symbolic"))
            if p.tracks("sub"):
                c.append(self._slider(_("Сдвиг субтитров"), "sub-delay", -20, 20, .1, " " + _("с"), 1))
            size = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 24, 90, 2)
            size.set_value(s["sub_size"])
            size.connect("value-changed", lambda r: s.put("sub_size", int(r.get_value())))
            c.append(box(label(_("Размер букв")), size, vertical=True))

    def _next_speed(self):
        p = self.app.player
        spots = [s for s in SPEEDS if s > p.speed + .01]
        p.set_speed(spots[0] if spots else SPEEDS[0])


def _p(x, y):
    from .art import point
    return point(x, y)
