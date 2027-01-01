"""Справка с живыми картинками, горячие клавиши, отчёт о проблеме."""
import math
import os
import platform
import urllib.parse

import numpy as np
from gi.repository import Adw, GLib, Gtk

from . import NAME, REPO, VERSION, base, voice
from .analyze import BANDS
from .art import Canvas, TINTS, fade, rgba
from .base import _
from .guide import GROUPS, topics
from .ui import box, clear, label, pill, scrolled
from .visuals import EqCurve, Visual, WaveSeek

YELLOW, DARK = rgba("#ffc21a"), rgba("#201a00")


def mark(paint, x, y, n):
    paint.dot(x, y, 13, fade(DARK, .35))
    paint.dot(x, y, 11.5, YELLOW)
    paint.text(str(n), x, y - 9, 13, DARK, 700, .5)


class Picture(Canvas):
    """Схема экрана с пронумерованными местами."""
    __gtype_name__ = "MxPicture"

    def __init__(self, scene, height=230):
        super().__init__(300, height, hexpand=True)
        self.scene = scene

    def draw(self, paint, w, h):
        width = min(w, 620)
        paint.snap.save()
        from .art import point
        paint.snap.translate(point((w - width) / 2, 0))
        self.scene(self, paint, width, h)
        paint.snap.restore()


def _wave(i, n):
    return .25 + .7 * abs(math.sin(i * 12.9 / n * 3) * math.sin(i / n * 5 + .6))


def scene_window(c, p, w, h):
    ink = c.ink
    p.box(0, 0, w, h, fade(ink, .06), 14)
    p.box(0, 0, w * .2, h, fade(ink, .05), 14)
    for i, k in enumerate(("home", "music", "video", "tv", "radio")):
        y = 22 + i * 26
        if i == 1:
            p.box(8, y - 7, w * .2 - 16, 24, fade(ink, .1), 7)
        p.dot(22, y + 5, 5, rgba(TINTS[k][0]))
        p.box(34, y + 2, w * .2 - 54, 6, fade(ink, .3), 3)
    for i in range(5):
        x = w * .2 + 20 + i * (w * .8 - 30) / 5
        side = (w * .8 - 30) / 5 - 12
        kind = list(TINTS.values())[i % 5]
        p.gradient(x, 22, side, side, [(0, rgba(kind[0])), (1, rgba(kind[1]))], 9, True)
        p.box(x, 30 + side, side * .7, 6, fade(ink, .4), 3)
        p.box(x, 40 + side, side * .45, 5, fade(ink, .2), 3)
    p.box(0, h - 48, w, 48, fade(ink, .08), 14)
    p.box(12, h - 40, 32, 32, rgba(TINTS["music"][0]), 7)
    p.dot(w * .32, h - 24, 13, c.accent)
    n = 70
    for i in range(n):
        t = _wave(i, n) * 26
        p.box(w * .4 + i * (w * .42 / n), h - 24 - t * .6, 2.4, t, c.accent if i < 26 else fade(ink, .3))
    p.gradient(w - 150, h - 130, 138, 74, [(0, rgba(TINTS["video"][0])), (1, rgba(TINTS["video"][1]))], 10)
    p.icon("media-playback-start-symbolic", w - 91, h - 103, 20, rgba("#ffffff"))
    for i, (x, y) in enumerate(((w * .2 - 14, 62), (w * .2 + 24, 26), (w * .4 + 70, h - 44), (w - 148, h - 128)), 1):
        mark(p, x, y, i)


def scene_live(c, p, w, h):
    ink, red, y = c.ink, rgba("#e5383b"), h * .42
    p.text(_("Передача началась"), 20, y - 58, 12, fade(ink, .6))
    p.box(20, y, w - 40, 10, fade(ink, .12), 5)
    live = w * .72
    p.box(20, y, live * .5 - 20, 10, fade(rgba(TINTS["video"][0]), .7), 5)
    p.box(live * .5, y, live * .5, 10, rgba(TINTS["tv"][0]), 5)
    p.dot(live, y + 5, 9, red)
    p.text(_("ЭФИР"), live, y - 34, 13, red, 700, .5)
    p.text(_("ещё не показали"), live + 24, y + 22, 12, fade(ink, .5))
    p.text(_("есть в архиве оператора"), 24, y + 22, 12, fade(ink, .7), width=live * .5 - 30)
    p.text(_("есть в памяти программы"), live * .5 + 4, y + 22, 12, fade(ink, .7), width=live * .5)
    mark(p, live * .25, y + 5, 1)
    mark(p, live * .75, y + 5, 2)
    mark(p, live + 42, y - 25, 3)


def scene_guide(c, p, w, h):
    ink = c.ink
    rows = [("tv", (.0, .38, .22, .4)), ("music", (.0, .2, .5, .3)), ("video", (.0, .55, .25, .2))]
    for i, text in enumerate(("18:00", "19:00", "20:00", "21:00")):
        p.text(text, w * .2 + i * w * .2, 6, 11.5, fade(ink, .7), 600)
    now = w * .47
    for r, (kind, parts) in enumerate(rows):
        y, x = 32 + r * 54, w * .2
        p.box(0, y, w * .18, 46, fade(ink, .07), 9)
        p.box(12, y + 13, 30, 20, rgba(TINTS[kind][0]), 5)
        for part in parts[1:]:
            width = part * w * .8
            on = x <= now < x + width
            p.box(x, y, width - 4, 46, fade(c.accent, .28) if on else fade(ink, .08), 9)
            p.box(x + 10, y + 12, width * .55, 6, fade(ink, .55 if on else .3), 3)
            p.box(x + 10, y + 26, width * .3, 5, fade(ink, .2), 3)
            x += width
    p.box(now, 24, 2, h - 40, c.accent)
    mark(p, now - 20, 60, 1)
    mark(p, w * .26, 98, 2)
    mark(p, w * .88, 152, 3)
    mark(p, 60, 158, 4)


def scene_mini(c, p, w, h):
    ink = c.ink
    p.box(0, 0, w, h, fade(ink, .07), 12)
    p.box(0, 0, w, 26, rgba("#101012"), 12)
    p.text("20:15", w / 2, 5, 11.5, rgba("#ffffff"), 600, .5)
    p.gradient(w * .6, 6, 14, 14, [(0, rgba(TINTS["music"][0])), (1, rgba(TINTS["music"][1]))], 4)
    p.box(w * .6 + 20, 10, 70, 6, fade(rgba("#ffffff"), .7), 3)
    for i in range(6):
        p.box(30, 54 + i * 24, w * (.5 - .06 * (i % 3)), 7, fade(ink, .2), 3)
    p.shadow(w * .56, h - 140, 210, 118, 12, rgba("#000000", .4))
    p.gradient(w * .56, h - 140, 210, 118, [(0, rgba(TINTS["video"][0])), (1, rgba(TINTS["video"][1]))], 12)
    p.icon("media-playback-pause-symbolic", w * .56 + 91, h - 96, 28, rgba("#ffffff"))
    mark(p, w * .6 - 14, 13, 1)
    mark(p, w * .56, h - 140, 2)


def scene_net(c, p, w, h):
    ink, cx, cy = c.ink, w / 2, h / 2
    p.box(0, 0, w, h, fade(ink, .05), 12)
    spots = [(-.3, -.24, ("#e5a00d", "#f7c948"), "P", 1), (.3, -.18, ("#aa5cc3", "#00a4dc"), "J", 1), (.26, .28, ("#ef5b3c", "#ffa24d"), "D", 0)]
    for x, y, (a, b), letter, on in spots:
        px, py = cx + x * w, cy + y * h
        if on:
            p.path([(cx, cy), (px, py)], fade(rgba(a), .7), 2)
            p.gradient(px - 24, py - 24, 48, 48, [(0, rgba(a)), (1, rgba(b))], 24)
        else:
            p.box(px - 18, py - 18, 36, 36, fade(ink, .1), 18)
            p.frame(px - 18, py - 18, 36, 36, rgba(a), 18, 1.5)
        p.text(letter, px, py - (17 if on else 13), 25 if on else 19, rgba("#ffffff") if on else ink, 800, .5)
    for i in range(3):
        k = .3 + i * .2
        p.dot(cx - .3 * w * k, cy - .24 * h * k, 4, rgba("#f7c948"))
    p.dot(cx, cy, 32, c.accent)
    p.icon("computer-symbolic", cx - 15, cy - 15, 30, rgba("#ffffff"))
    mark(p, cx + 32, cy + 20, 1)
    mark(p, cx - .3 * w - 30, cy - .24 * h - 14, 2)
    mark(p, cx + .26 * w + 26, cy + .28 * h - 14, 3)


def ring():
    v = Visual("ring")
    v.set_size_request(-1, 260)
    v.hole = 62
    x = np.linspace(0, 1, BANDS)
    v.level = (.78 * np.exp(-((x - .12) / .16) ** 2) + .5 * np.exp(-((x - .5) / .12) ** 2) + .32 + .12 * np.sin(x * 40)).astype(np.float32).clip(0, 1)
    v.beat = .5
    v.wake = lambda: None
    return v


def wave():
    w = WaveSeek(80, 3.4)
    t = np.linspace(0, 1, 900)
    env = .35 + .6 * np.abs(np.sin(t * 7)) * (.6 + .4 * np.sin(t * 90) ** 2)
    w.wave = np.stack([env * .5 * (1 - .4 * t), env * .3, env * (.1 + .25 * t)], 1).astype(np.float32)
    w.set_position(76, 214)
    w.set_can_target(False)
    return w


def scene_home(c, p, w, h):
    ink = c.ink
    p.gradient(0, 0, w, h * .52, [(0, rgba("#3a2a6a")), (.5, rgba("#1f5c86")), (1, rgba("#8a4a2a"))], 14)
    p.box(24, 26, w * .3, 16, fade(rgba("#ffffff"), .9), 6)
    p.box(24, 52, w * .22, 8, fade(rgba("#ffffff"), .5), 4)
    x, y, r = w * .82, h * .26, h * .19
    p.arc(x, y, r, 0, 1, fade(rgba("#ffffff"), .2), 8)
    p.ring(x, y, r, 8, [(.3, .42, rgba(TINTS["music"][0])), (.46, .5, rgba(TINTS["radio"][0])), (.7, .83, rgba(TINTS["video"][0]))])
    p.text("20:15", x, y - 13, 19, rgba("#ffffff"), 400, .5)
    for i, k in enumerate(("music", "video", "tv", "radio")):
        wide = (w - 36) / 4
        p.gradient(i * (wide + 12), h * .56, wide, h * .2, [(0, rgba(TINTS[k][0])), (1, rgba(TINTS[k][1]))], 10)
        for n in range(4):
            p.box(i * (wide + 12) + wide - 44 + n * 9, h * .72 - 8 - n * 4, 6, 8 + n * 4, fade(rgba("#ffffff"), .7), 2)
    for i in range(3):
        wide = (w - 24) / 3
        p.box(i * (wide + 12), h * .8, wide, h * .2, fade(ink, .08), 10)
        p.ring(i * (wide + 12) + 26, h * .9, 14, 4, [(0, .35 + .2 * i, rgba(TINTS["tv"][0]))])
        p.box(i * (wide + 12) + 52, h * .88 - 6, wide * .4, 7, fade(ink, .4), 3)
    mark(p, x - r - 16, y, 1)
    mark(p, 12, h * .56, 2)
    mark(p, 26, h * .8, 3)


def scene_player(c, p, w, h):
    p.gradient(0, 0, w, h, [(0, rgba("#27406e")), (1, rgba("#141826"))], 12, True)
    white, glass = rgba("#ffffff"), rgba("#202027", .82)
    p.text(base._("Название фильма"), w / 2 - 62, 10, 15, white, 700)
    wide = min(w - 40, 430)
    x, y = (w - wide) / 2, h - 88
    p.box(x, y, wide, 72, glass, 14)
    p.icon("audio-volume-high-symbolic", x + 14, y + 13, 17, white)
    p.box(x + 38, y + 20, 48, 4, fade(white, .5), 2)
    for i, n in enumerate(("media-skip-backward-symbolic", "media-playback-pause-symbolic", "media-skip-forward-symbolic")):
        size = 26 if i == 1 else 17
        p.icon(n, w / 2 - 44 + i * 44 - size / 2, y + 21 - size / 2, size, white)
    right = x + wide - 14
    for i, n in enumerate(("media-view-subtitles-symbolic", "emblem-system-symbolic", "mx-queue-symbolic", "view-fullscreen-symbolic")):
        p.icon(n, right - 108 + i * 30, y + 13, 17, white)
    line = y + 52
    p.box(x + 16, line, wide - 32, 5, fade(white, .3), 2)
    p.box(x + 16, line, (wide - 32) * .42, 5, c.accent, 2)
    spot = x + 16 + (wide - 32) * .42
    p.dot(spot, line + 2, 7, white)
    p.gradient(spot - 44, y - 62, 88, 50, [(0, rgba("#e06b4f")), (1, rgba("#5b2a4c"))], 8)
    mark(p, spot + 62, y - 36, 1)
    mark(p, x + 62, y - 2, 2)
    mark(p, right - 98, y - 2, 3)
    mark(p, right - 38, y - 2, 4)


def scene_preview(c, p, w, h):
    ink = c.ink
    for i in range(4):
        for j in range(2):
            wide = (w - 36) / 4
            p.box(i * (wide + 12), j * (h / 2), wide, h * .34, fade(ink, .09), 10)
            p.box(i * (wide + 12), j * (h / 2) + h * .38, wide * .6, 6, fade(ink, .25), 3)
    x, y, wide = w * .28, h * .08, w * .4
    p.shadow(x, y, wide, h * .84, 14, rgba("#000000", .55), 8, 30)
    p.box(x, y, wide, h * .84, rgba("#17171d"), 14)
    p.gradient(x, y, wide, h * .54, [(0, rgba("#e8b04a")), (1, rgba("#7a3b2e"))], 14, True)
    p.dot(x + wide * .68, y + h * .16, h * .07, rgba("#fff4d8"))
    p.box(x + 12, y + 12, 50, 18, rgba("#e5383b"), 6)
    p.text(_("ЭФИР"), x + 37, y + 14, 10.5, rgba("#ffffff"), 700, .5)
    p.box(x, y + h * .54 - 4, wide * .6, 4, c.accent)
    for i, k in enumerate((.5, .7, .42)):
        p.box(x + 16, y + h * .61 + i * 15, wide * k, 7, fade(rgba("#ffffff"), .85 - .25 * i), 3)
    mark(p, x + wide - 8, y + 10, 1)
    mark(p, x + wide - 8, y + h * .68, 2)


def scene_lampac(c, p, w, h):
    ink = c.ink
    p.box(0, 0, w, h, fade(ink, .06), 12)
    p.arc(34, 34, 19, 0, 1, fade(ink, .15), 5)
    p.arc(34, 34, 19, 0, .7, c.accent, 5)
    p.text("8", 34, 23, 16, ink, 700, .5)
    p.box(68, 22, w * .24, 10, fade(ink, .7), 4)
    p.box(68, 40, w * .15, 7, fade(ink, .3), 3)
    left = w * .3
    p.box(left, 66, 1, h - 66, fade(ink, .12))
    for i, tag in enumerate(("4K", "1080p", "1080p", "720p")):
        y = 76 + i * 36
        if not i:
            p.box(8, y, left - 16, 32, fade(c.accent, .25), 8)
        p.box(16, y + 12, max(12, left - 84), 8, fade(ink, .6), 4)
        p.text(tag, left - 18, y + 8, 11, fade(ink, .7), 700, 1)
    chips = [(w - left - 50) * k for k in (.3, .4, .26)]
    for i, wide in enumerate(chips):
        x = left + 18 + sum(chips[:i]) + i * 8
        p.box(x, 76, wide, 24, c.accent if not i else fade(ink, .1), 12)
        p.box(x + 16, 85, wide - 32, 6, rgba("#ffffff") if not i else fade(ink, .45), 3)
    for i in range(3):
        y = 114 + i * 34
        p.icon("media-playback-start-symbolic", left + 20, y + 4, 16, c.accent)
        p.box(left + 48, y + 8, w * (.34 - .05 * i), 8, fade(ink, .5), 4)
    mark(p, 58, 14, 1)
    mark(p, left + 14, 72, 2)
    mark(p, w - 22, 126, 3)


def scene_update(c, p, w, h):
    ink, y = c.ink, h * .46
    spots = [(w * .16, "web-browser-symbolic", "GitHub"), (w * .5, "security-high-symbolic", "SHA-256"), (w * .84, "computer-symbolic", "Mediaris")]
    for (a, _i, _t), (b, _j, _u) in zip(spots, spots[1:]):
        p.gradient(a + 40, y - 1.5, b - a - 80, 3, [(0, fade(c.accent, .3)), (1, c.accent)], 1)
        p.icon("go-next-symbolic", (a + b) / 2 - 8, y - 22, 16, c.accent)
    for i, (x, icon, text) in enumerate(spots):
        p.dot(x, y, 36, fade(c.accent, .18))
        p.dot(x, y, 28, c.accent)
        p.icon(icon, x - 14, y - 14, 28, rgba("#ffffff"))
        p.text(text, x, y + 46, 13, ink, 600, .5)
        mark(p, x + 26, y - 28, i + 1)


def picture(name):
    def eq():
        curve = EqCurve([6, 5, 2, 0, -2, 0, 1, 2, 4, 5])
        curve.set_can_target(False)
        curve.min_w = 240
        return curve
    return {"window": lambda: Picture(scene_window), "ring": ring, "wave": wave, "eq": eq, "live": lambda: Picture(scene_live, 150), "guide": lambda: Picture(scene_guide, 200),
            "net": lambda: Picture(scene_net, 230), "mini": lambda: Picture(scene_mini, 220), "home": lambda: Picture(scene_home, 270), "player": lambda: Picture(scene_player, 230),
            "preview": lambda: Picture(scene_preview, 240), "lampac": lambda: Picture(scene_lampac, 226), "update": lambda: Picture(scene_update, 170)}.get(name, lambda: None)()


class HelpDialog(Adw.Dialog):
    """Справка: темы слева, поиск, картинки с цифрами и кнопка, которая открывает сам раздел."""

    def __init__(self, window, topic="start"):
        super().__init__(title=_("Справка"), content_width=window.fitted(980, True), content_height=window.fitted(720))
        self.window, self.word = window, topic
        self.say = lambda pair: pair[0] if base.language == "ru" else pair[1] if base.language == "en" else base._(pair[0])
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти в справке"), hexpand=True)
        self.search.connect("search-changed", lambda *_a: self._fill())
        self.names = Gtk.ListBox(css_classes=["navigation-sidebar", "mx-guidenav"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.names.connect("row-activated", lambda _l, row: self._pick(row))
        self.names.set_header_func(self._head)
        side = Adw.ToolbarView(content=scrolled(box(box(voice.beside(window.app, self.search, True), margin_start=10, margin_end=10, margin_bottom=6), self.names, vertical=True)))
        side.add_top_bar(Adw.HeaderBar(show_title=False))
        self.page = Adw.NavigationPage(title=_("Справка"))
        self.body = box(vertical=True, spacing=18, margin_bottom=30, margin_top=4)
        edge = 16 if window.get_width() < 640 else 28
        self.body.set_margin_start(edge)
        self.body.set_margin_end(edge)
        self.area = scrolled(Adw.Clamp(child=self.body, maximum_size=760))
        view = Adw.ToolbarView(content=self.area)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.page.set_child(view)
        self.split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(title=_("Справка"), child=side), content=self.page, min_sidebar_width=230, max_sidebar_width=280,
                                             sidebar_width_fraction=.3)
        self.set_child(self.split)
        self.set_size_request(320, 300)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640px"))
        narrow.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(narrow)
        self._fill()
        self.show_topic(topic)

    def _head(self, row, before):
        group = getattr(row, "group", "")
        if group and group != getattr(before, "group", ""):
            row.set_header(label(self.say(dict(GROUPS)[group]), "mx-side-title"))
        else:
            row.set_header(None)

    def _fill(self):
        words = base.fold(self.search.get_text()).split()
        clear(self.names)
        for p in topics():
            whole = base.fold(self.say(p[3]), self.say(p[4]), *(self.say(m) for m in p[6]), *(self.say(t) + " " + " ".join(map(self.say, rows)) for t, rows in p[7]), self.say(p[8]))
            if not all(w in whole for w in words):
                continue
            row = Gtk.ListBoxRow(child=box(Gtk.Image(icon_name=p[1]), label(self.say(p[3]), cut=True), spacing=12))
            row.topic, row.group = p[0], "" if words else p[2]
            self.names.append(row)
            if p[0] == self.word:
                self.names.select_row(row)
        first = self.names.get_row_at_index(0)
        if first and words and not self.names.get_selected_row():
            self.show_topic(first.topic)
        if not first:
            self.names.append(Gtk.ListBoxRow(selectable=False, activatable=False, child=label(_("Ничего не нашлось"), "mx-note", xalign=.5)))

    def _pick(self, row):
        if hasattr(row, "topic"):
            self.show_topic(row.topic)
            self.split.set_show_content(True)

    def show_topic(self, name):
        self.word = name
        say = self.say
        _k, icon, _g, title, lead, scene, marks, parts, tip, goal = next((p for p in topics() if p[0] == name), topics()[0])
        clear(self.body)
        self.page.set_title(say(title))
        head = box(Gtk.Image(icon_name=icon, pixel_size=34, css_classes=["accent"]), label(say(title), "mx-big", wrap=True, hexpand=True), spacing=14)
        if goal:
            button = pill(_("Сообщить о проблеме") if goal == "report" else _("Открыть"), lambda: self._go(goal), "suggested-action")
            head.append(button)
        self.body.append(head)
        self.body.append(label(say(lead), "mx-lead", wrap=True))
        drawn = picture(scene)
        if drawn:
            self.body.append(box(drawn, classes=["mx-panel"], vertical=True))
        if marks:
            legend = box(vertical=True, spacing=10)
            for i, words in enumerate(marks, 1):
                legend.append(box(Badge(i), label(say(words), "mx-step", wrap=True, hexpand=True), spacing=12))
            self.body.append(legend)
        for words, rows in parts:
            part = box(label(say(words), "mx-h2"), vertical=True, spacing=8, classes=["mx-panel"])
            for text in rows:
                part.append(box(Gtk.Image(icon_name="media-record-symbolic", pixel_size=9, css_classes=["accent"], valign=Gtk.Align.START, margin_top=7),
                                label(say(text), "mx-step", wrap=True, hexpand=True, selectable=True), spacing=12))
            self.body.append(part)
        if tip:
            self.body.append(box(Gtk.Image(icon_name="dialog-information-symbolic", css_classes=["accent"], valign=Gtk.Align.START, margin_top=2),
                                 label(say(tip), "mx-step", wrap=True, hexpand=True), spacing=12, classes=["mx-tip"]))
        pages = topics()
        keys = [p[0] for p in pages]
        spot, feet = keys.index(name if name in keys else keys[0]), box(spacing=10, homogeneous=True, margin_top=4)
        for step, arrow in ((-1, "go-previous-symbolic"), (1, "go-next-symbolic")):
            if 0 <= spot + step < len(keys):
                other = pages[spot + step]
                b = pill(say(other[3]), lambda n=other[0]: self.show_topic(n), icon=arrow)
                b.set_can_shrink(True)
                b.get_child().set_can_shrink(True)
                b.set_halign(Gtk.Align.START if step < 0 else Gtk.Align.END)
                feet.append(b)
            else:
                feet.append(box())
        self.body.append(feet)
        self.area.get_vadjustment().set_value(0)
        row = self.names.get_first_child()
        while row:
            if getattr(row, "topic", "") == name:
                self.names.select_row(row)
            row = row.get_next_sibling()

    def _go(self, goal):
        w = self.window
        call = {"sound": w.show_sound, "report": w.show_report, "kids": w.show_kids, "update": w.show_about, "records": w.pages["tv"].show_records}.get(goal)
        if goal.startswith("settings:"):
            call = lambda: w.show_settings(goal.split(":")[1])
        elif not call:
            call = lambda: w.go(goal, True)
        self.close()
        GLib.timeout_add(220, lambda: call() and False)


class Badge(Canvas):
    __gtype_name__ = "MxBadge"

    def __init__(self, n):
        super().__init__(26, 26, valign=Gtk.Align.START)
        self.n = n

    def draw(self, paint, w, h):
        mark(paint, 13, 13, self.n)


KEYS = [
    ("Везде", [("Ctrl K", "Найти что угодно"), ("Ctrl Shift K", "Помощник"), ("Ctrl 1…6", "Разделы"), ("Ctrl 7", "Окно Lampa"), ("Ctrl O", "Открыть файлы"), ("Ctrl U", "Открыть ссылку"),
               ("Ctrl E", "Звук и эквалайзер"), ("Ctrl ,", "Настройки"), ("Ctrl B", "Спрятать или вернуть боковую панель"), ("Ctrl ← →", "Предыдущее и следующее"), ("Ctrl L", "В любимые"),
               ("Ctrl + −", "Крупнее и мельче"), ("Ctrl 0", "Обычный размер"), ("F1", "Справка"), ("F10", "Режим «с дивана»"), ("Ctrl Q", "Выйти")]),
    ("Воспроизведение", [("Пробел", "Играть или пауза"), ("← →", "Назад и вперёд на 10 секунд, с Shift на минуту"),
                         ("↑ ↓", "Громкость"), ("+ −", "Громкость"), ("M", "Выключить звук"), ("F", "Во весь экран"), ("I", "Мини-окно"), ("V", "Скринсейвер под музыку"),
                         ("Esc", "Свернуть в угол")]),
    ("Видео", [("C", "Следующие субтитры"), ("P", "Картинка, дорожки, субтитры"), ("[ ]", "Скорость"), (", .", "По кадру"),
               ("S", "Снимок кадра"), ("A", "Повтор отрезка")]),
    ("ТВ", [("↑ ↓", "Соседний канал"), ("0…9", "Канал по номеру"), ("Backspace", "Предыдущий канал"), ("L", "Список каналов"),
            ("R", "Записать эфир или песню с радио")])]


def keys_dialog(window):
    flow = Adw.WrapBox(child_spacing=26, line_spacing=18, margin_start=24, margin_end=24, margin_bottom=24, margin_top=6)
    for title, rows in KEYS:
        column = box(label(_(title), "mx-h2"), vertical=True, spacing=7)
        column.set_size_request(330, -1)
        for combo, words in rows:
            if words == "Окно Lampa" and not base.lampa():
                continue
            caps = box(spacing=4)
            for part in combo.split():
                caps.append(label(_(part), "mx-tag"))
            caps.set_size_request(110, -1)
            column.append(box(caps, label(_(words), wrap=True, hexpand=True), spacing=10))
        flow.append(column)
    view = Adw.ToolbarView(content=scrolled(flow))
    view.add_top_bar(Adw.HeaderBar())
    return Adw.Dialog(title=_("Горячие клавиши"), content_width=window.fitted(760, True), content_height=window.fitted(600), child=view)


def collect(window):
    """Только технические факты: без имён файлов, адресов и паролей."""
    app = window.app
    p, s, db = app.player, app.settings, app.db

    system = {}
    try:
        with open("/etc/os-release") as f:
            system = dict(x.strip().split("=", 1) for x in f if "=" in x)
    except OSError:
        pass
    api = window.stage.view.get_context()
    version = api.get_version() if api else None
    m = p.current
    rows = [
        f"{NAME} {VERSION}, Python {platform.python_version()}, GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}."
        f"{Gtk.get_micro_version()}, libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}",
        f"{system.get('PRETTY_NAME', '?').strip(chr(34))}, Linux {platform.release()}, "
        f"{os.environ.get('XDG_CURRENT_DESKTOP', '?')}, {os.environ.get('XDG_SESSION_TYPE', '?')}",
        f"{p.get('mpv-version', 'mpv ?')}, ffmpeg {p.get('ffmpeg-version', '?')}",
        f"OpenGL: {f'{version.major}.{version.minor}' if version else '-'}; {type(window.get_display()).__name__}; "
        f"GSK: {type(window.get_renderer()).__name__}; {window.stage.view.problem or 'OK'}",
        f"GPU: {window.stage.view.renderer or '?'}",
        f"Декодер: {p.get('hwdec-current', 'no')}; видео {p.get('video-codec', '-')} {p.video_size}; звук {p.get('audio-codec', '-')}, "
        f"вывод {p.get('current-ao', '-')}; пропущено кадров {p.get('frame-drop-count', 0)}",
        f"Играет: {m.kind if m else '-'}, фильтры: {len(p.get('af', []) or [])}",
        "Медиатека: " + ", ".join(f"{t} {db.value(f'SELECT count(*) FROM {t}')}" for t in
                                  ("tracks", "videos", "sources", "channels", "epg", "stations")),
        "Настройки: " + ", ".join(f"{k}={s[k]}" for k in ("hwdec", "deinterlace", "offload", "eq_on", "night", "voice", "level_tv",
                                                          "palette", "scheme", "tv_buffer", "language")),
        "", "Последние сообщения проигрывателя:"] + (p.log[-12:] or ["-"])
    crash = base.last_crash()
    if crash:
        rows += ["", "Последнее падение:"] + crash
    return base.hide_secrets("\n".join(rows))


class ReportDialog(Adw.Dialog):
    """Человек видит отчёт целиком и отправляет его сам."""

    def __init__(self, window):
        super().__init__(title=_("Сообщить о проблеме"), content_width=window.fitted(680, True), content_height=window.fitted(720))
        self.window = window
        body = box(vertical=True, spacing=10, margin_start=20, margin_end=20, margin_bottom=20, margin_top=4)
        body.append(label(_("В отчёте только технические сведения. Названия файлов, адреса каналов и пароли в него не попадают."),
                          wrap=True))
        body.append(label(_("Само ничего не отправляется. Кнопка откроет новое обращение на GitHub, и отправите его вы. Обращения "
                            "видны всем, нужна бесплатная учётная запись."), "mx-note", wrap=True))
        body.append(label(_("Что случилось? Можно оставить пустым"), "heading", margin_top=8))
        self.note, frame = self._area(90, "")
        body.append(frame)
        body.append(label(_("Весь отчёт, его можно править"), "heading", margin_top=8))
        self.text, frame = self._area(220, collect(window), True)
        frame.set_vexpand(True)
        body.append(frame)
        send = pill(_("Открыть на GitHub"), self._open, "suggested-action")
        send.set_hexpand(True)
        send.set_halign(Gtk.Align.END)
        body.append(box(pill(_("Скопировать"), lambda: window.app.copy(self._full())), send, spacing=10))
        view = Adw.ToolbarView(content=body)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)

    @staticmethod
    def _area(height, text, mono=False):
        view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, monospace=mono, top_margin=8, bottom_margin=8, left_margin=10,
                            right_margin=10)
        view.get_buffer().set_text(text)
        return view, Gtk.ScrolledWindow(child=view, min_content_height=height, css_classes=["card"],
                                        hscrollbar_policy=Gtk.PolicyType.NEVER)

    def _full(self):
        def words(view):
            b = view.get_buffer()
            return b.get_text(*b.get_bounds(), False).strip()
        note = words(self.note)
        return (note + "\n\n" if note else "") + "```\n" + words(self.text) + "\n```"

    def _open(self):
        text = self._full()
        self.window.get_clipboard().set(text)
        url = f"{REPO}/issues/new?" + urllib.parse.urlencode({"title": "", "body": text[:5500]})
        Gtk.UriLauncher.new(url).launch(self.window, None, None)
