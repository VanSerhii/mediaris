"""Выбор темы кружками: как в системе, светлая, тёмная, светлая днём и тёмная вечером."""
import cairo
import math

from gi.repository import Gtk

from . import day
from .art import live_accent
from .base import _
from .ui import box, label

MODES = ("system", "light", "dark", "clock")


def names():
    return {"system": _("Как в системе"), "light": _("Светлая"), "dark": _("Тёмная"), "clock": _("Днём и вечером")}


def explain(settings):
    """Одна строка о том, что сейчас выбрано."""
    if settings["scheme"] != "clock":
        return names()[settings["scheme"]]
    edge = day.bounds(settings)
    if not edge:
        return _("Сегодня солнце не всходит: тема тёмная") if edge == 0 else _("Сегодня солнце не заходит: тема светлая")
    return f"{_('Светлая с')} {day.text(edge[0])}, {_('тёмная с')} {day.text(edge[1])}"


class Disc(Gtk.DrawingArea):
    """Кружок темы: половинки, белый, чёрный или небо с солнцем и месяцем."""
    __gtype_name__ = "MxThemeDisc"

    def __init__(self, mode, size=40):
        super().__init__(content_width=size, content_height=size, halign=Gtk.Align.CENTER)
        self.mode, self.on = mode, False
        self.set_draw_func(self._draw)

    def _draw(self, _a, c, w, h):
        r, x, y = min(w, h) / 2 - 3, w / 2, h / 2
        accent = live_accent(self)

        def disc(red, green, blue, start=0, stop=math.tau):
            c.new_path()
            c.arc(x, y, r, start, stop)
            c.close_path()
            c.set_source_rgb(red, green, blue)
            c.fill()
        if self.mode == "light":
            disc(1, 1, 1)
        elif self.mode == "dark":
            disc(.13, .13, .16)
        elif self.mode == "system":
            disc(1, 1, 1, math.pi * .75, math.pi * 1.75)
            disc(.13, .13, .16, -math.pi * .25, math.pi * .75)
        else:
            sky = cairo.LinearGradient(x - r, y - r, x + r, y + r)
            for at, tone in ((0, (1, .80, .36)), (.42, (.98, .55, .42)), (.62, (.36, .28, .62)), (1, (.08, .09, .22))):
                sky.add_color_stop_rgb(at, *tone)
            c.arc(x, y, r, 0, math.tau)
            c.set_source(sky)
            c.fill()
            c.arc(x - r * .36, y - r * .36, r * .24, 0, math.tau)
            c.set_source_rgb(1, .97, .84)
            c.fill()
            c.push_group()
            c.arc(x + r * .38, y + r * .36, r * .27, 0, math.tau)
            c.set_source_rgb(1, 1, 1)
            c.fill()
            c.set_operator(cairo.OPERATOR_CLEAR)
            c.arc(x + r * .52, y + r * .26, r * .24, 0, math.tau)
            c.fill()
            c.pop_group_to_source()
            c.paint()
        c.arc(x, y, r + (1.5 if self.on else 0), 0, math.tau)
        c.set_line_width(3 if self.on else 1)
        c.set_source_rgba(accent.red, accent.green, accent.blue, 1) if self.on else c.set_source_rgba(.5, .5, .5, .55)
        c.stroke()


class Themes(Gtk.Box):
    """Ряд кружков; под ним словами, что выбрано."""
    __gtype_name__ = "MxThemes"

    def __init__(self, app, size=40):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["mx-themes"])
        self.app, self.discs = app, {}
        row, first = box(spacing=6, homogeneous=True), None
        for mode in MODES:
            disc = Disc(mode, size)
            button = Gtk.ToggleButton(child=disc, css_classes=["flat", "circular", "mx-theme"], tooltip_text=names()[mode], group=first)
            button.update_property([Gtk.AccessibleProperty.LABEL], [names()[mode]])
            first = first or button
            self.discs[mode] = (button, disc)
            row.append(button)
        self.word = label("", "mx-note", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=26)
        self.append(row)
        self.append(self.word)
        self.look()
        for mode, (button, _d) in self.discs.items():
            button.connect("toggled", lambda b, m=mode: b.get_active() and app.settings.put("scheme", m))
        self.connect("map", lambda *_a: app.settings.watchers.append(self._changed))
        self.connect("unmap", lambda *_a: self._changed in app.settings.watchers and app.settings.watchers.remove(self._changed))

    def _changed(self, name, _value):
        if name.startswith("scheme"):
            self.look()

    def look(self):
        for mode, (button, disc) in self.discs.items():
            disc.on = mode == self.app.settings["scheme"]
            button.set_active(disc.on)
            disc.queue_draw()
        self.word.set_label(explain(self.app.settings))
