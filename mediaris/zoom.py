"""Масштаб под размер окна: чем больше окно, тем крупнее всё внутри. Увеличивается сам рисунок, а не картинка с него,
поэтому текст остаётся чётким."""
import math

from gi.repository import Gsk, Gtk

SIZES = [(.8, "Мельче"), (1.0, "Обычный"), (1.15, "Крупнее"), (1.3, "Крупный"), (1.5, "Очень крупный")]
STEP = .05
BASE = .85  # размер, который в программе называется «обычный, 100 %»


def rounded(value):
    """Ступеньками: при растягивании окна размеры не дрожат."""
    return round(value / STEP) * STEP


def screen(w, h, want=1.0):
    """Разделы и музыка: рассчитаны на окно 1440x810."""
    return rounded(max(1.0, min(2.8, min(w / 1440, h / 810))) * BASE * want)


def player(w, h, want=1.0):
    """Видео и ТВ смотрят издалека, поэтому крупнее: рассчитаны на 1180x660."""
    return rounded(max(.9, min(3.6, min(w / 1180, h / 660))) * want)


class Zoom(Gtk.Widget):
    """Показывает содержимое увеличенным. Щелчки и перетаскивание GTK пересчитывает сам."""
    __gtype_name__ = "MxZoom"

    def __init__(self, child, **kw):
        super().__init__(**kw)
        self.factor, self.child = 1.0, child
        child.set_parent(self)
        self.set_halign(child.get_halign())
        self.set_valign(child.get_valign())
        self.set_can_target(child.get_can_target())
        child.bind_property("visible", self, "visible", 2)  # SYNC_CREATE

    def scale(self, factor):
        if abs(factor - self.factor) > .001:
            self.factor = factor
            self.queue_resize()

    def do_get_request_mode(self):
        return self.child.get_request_mode()

    def do_contains(self, _x, _y):
        return False  # пустое место пропускает щелчки к видео

    def do_measure(self, orientation, for_size):
        low, nat, _a, _b = self.child.measure(orientation, math.ceil(for_size / self.factor) if for_size > 0 else -1)
        return math.ceil(low * self.factor), math.ceil(nat * self.factor), -1, -1

    def do_size_allocate(self, w, h, _baseline):
        least = self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        f = max(.2, min(self.factor, w / max(1, least)))  # надписи стали длиннее - чуть мельче, но целиком
        cw = max(least, math.floor(w / f + .01))
        ch = max(self.child.measure(Gtk.Orientation.VERTICAL, cw)[0], math.floor(h / f + .01))
        self.child.allocate(cw, ch, -1, Gsk.Transform().scale(f, f))

    def do_dispose(self):
        if self.child:
            if self.child.get_parent() is self:
                self.child.unparent()
            self.child = None
