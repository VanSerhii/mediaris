"""Волна песни, спектр, полоса перемотки, кривая эквалайзера, сетка передач, инфографика."""
import math
import subprocess
import threading
import time

import numpy as np
from gi.repository import Adw, Gdk, GLib, GObject, Gsk, Gtk

from .analyze import BANDS, EQ_FREQS, FPS, SIZE, HOP, RATE, Bands, eq_curve
from .art import TINTS, Canvas, dark, fade, mix, moving, plate, point, rect, rgba, surface, thrift
from .base import _, clock, hhmm, initials


class Seek(Canvas):
    """Общая часть полос перемотки: мышь, клавиши, подсказка времени."""
    __gtype_name__ = "MxSeek"
    __gsignals__ = {"seek": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
                    "hover": (GObject.SignalFlags.RUN_FIRST, None, (float, float))}

    def __init__(self, height=44, **kw):
        super().__init__(60, height, hexpand=True, focusable=True, accessible_role=Gtk.AccessibleRole.SLIDER, **kw)
        self.position, self.duration = 0.0, 0.0
        self.pointer = None
        self.stops = []  # главы выпуска: насечки на полосе
        self.dragging = False
        self.pad = 0
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Перемотка")])
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        motion.connect("leave", self._leave)
        self.add_controller(motion)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._begin)
        drag.connect("drag-update", self._update)
        drag.connect("drag-end", self._end)
        self.add_controller(drag)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))

    def part(self, x):
        width = max(1, self.get_width() - 2 * self.pad)
        return max(0.0, min(1.0, (x - self.pad) / width))

    def set_position(self, position, duration):
        if self.dragging or not self.get_mapped():
            self.duration = duration
            if not self.dragging:
                self.position = position
            return
        old = self.position / self.duration if self.duration else 0
        self.position, self.duration = position, duration
        new = position / duration if duration else 0
        if abs(new - old) * self.get_width() >= .5 or new == 0:
            self.queue_draw()

    def _motion(self, _c, x, _y):
        self.pointer = x
        if self.duration:
            self.emit("hover", x, self.part(x) * self.duration)
        self.queue_draw()

    def _leave(self, *_a):
        self.pointer = None
        self.emit("hover", -1, 0)
        self.queue_draw()

    def _begin(self, _g, x, _y):
        self.dragging, self._from = True, x
        self.position = self.part(x) * self.duration
        self.queue_draw()

    def _update(self, _g, dx, _dy):
        x = self._from + dx
        self.pointer = x
        self.position = self.part(x) * self.duration
        if self.duration:
            self.emit("hover", x, self.position)
        self.queue_draw()

    def _end(self, _g, dx, _dy):
        self.dragging = False
        if self.duration:
            self.emit("seek", self.part(self._from + dx) * self.duration)

    def bubble(self, paint, w, y=0):
        """Время под указателем."""
        if self.pointer is None or not self.duration:
            return
        layout = paint.layout(clock(self.part(self.pointer) * self.duration), 11.5, 700)
        lw, _h = layout.get_pixel_size()
        x = max(2, min(w - lw - 14, self.pointer - lw / 2 - 6))
        paint.box(x, y, lw + 12, 20, rgba("#17171c", .92), 6)
        paint.text(layout, x + 6, y + 2, 0, rgba("#ffffff"))


class WaveSeek(Seek):
    """Волна песни: низ, середина и верх разными оттенками. Это сам звук файла, а не узор."""
    __gtype_name__ = "MxWaveSeek"

    def __init__(self, height=44, gap=3.0):
        super().__init__(height)
        self.wave, self.gap = None, gap
        self._cache = None
        self.grow = 1.0
        self._anim = None

    def set_wave(self, wave):
        self.wave, self._cache = wave, None
        if wave is not None and moving() and self.get_mapped():
            if self._anim:
                self._anim.pause()
            self._anim = Adw.TimedAnimation.new(self, 0, 1, 600, Adw.CallbackAnimationTarget.new(self._growing))
            self._anim.set_easing(Adw.Easing.EASE_OUT_EXPO)
            self._anim.play()
        self.queue_draw()

    def _growing(self, value):
        self.grow, self._cache = value, None
        self.queue_draw()

    def _nodes(self, w, h):
        accent, ink = self.accent, self.ink
        mark = (w, h, accent.to_string(), ink.to_string(), self.grow, id(self.wave))
        if self._cache and self._cache[0] == mark:
            return self._cache[1]
        count = max(8, int(w / self.gap))
        data = self.wave
        spots = np.linspace(0, len(data), count + 1)
        bars = np.stack([data[int(a):max(int(a) + 1, int(b))].max(0) for a, b in zip(spots, spots[1:])])
        bars = np.sqrt(bars) * self.grow
        total = np.clip(bars.sum(1) / 1.75, .04, 1)
        shares = bars / np.maximum(1e-6, bars.sum(1, keepdims=True))
        middle, room = h * .6, h - 4
        nodes = []
        warm, cold = mix(accent, rgba("#ffffff"), .45), mix(accent, rgba("#000000"), .15)
        for played in (False, True):
            snap = Gtk.Snapshot()
            step = w / count
            wide = max(1.0, step - 1.2)
            for i in range(count):
                x, tall = i * step, max(2.0, total[i] * room)
                up = tall * .6
                if played:
                    low, mid, high = (float(v) for v in shares[i] * up)
                    snap.append_color(accent, rect(x, middle - up, wide, up))
                    if high > .6:
                        snap.append_color(warm, rect(x, middle - up, wide, high))
                    snap.append_color(cold, rect(x, middle - low * .6, wide, low * .6))
                    snap.append_color(fade(accent, .4), rect(x, middle + 1, wide, tall * .32))
                else:
                    snap.append_color(fade(ink, .3), rect(x, middle - up, wide, up))
                    snap.append_color(fade(ink, .13), rect(x, middle + 1, wide, tall * .32))
            nodes.append(snap.to_node())
        self._cache = (mark, nodes)
        return nodes

    def draw(self, paint, w, h):
        part = min(1, self.position / self.duration) if self.duration else 0
        if self.wave is None:
            y = h * .6 - 2
            paint.box(0, y, w, 4, fade(self.ink, .2), 2)
            paint.box(0, y, w * part, 4, self.accent, 2)
            for t in self.stops:
                if self.duration and .004 < t / self.duration < .996:
                    paint.box(w * t / self.duration - 1, y - 4, 2, 12, fade(self.ink, .55), 1)
            if part:
                paint.dot(max(5, w * part), y + 2, 5, self.accent)
        else:
            rest, played = self._nodes(w, h)
            for node, a, b in ((played, 0, w * part), (rest, w * part, w)):
                if node and b > a:
                    paint.snap.push_clip(rect(a, 0, b - a, h))
                    paint.snap.append_node(node)
                    paint.snap.pop()
            if part:
                paint.box(w * part - 1, 0, 2, h, fade(self.ink, .85), 1)
        if self.pointer is not None and self.duration:
            paint.box(self.pointer - .5, 0, 1, h, fade(self.ink, .6))
            self.bubble(paint, w)


class LineSeek(Seek):
    """Полоса для видео и эфира: главы, запас перемотки, границы передачи."""
    __gtype_name__ = "MxLineSeek"

    def __init__(self):
        super().__init__(26)
        self.chapters, self.buffer = [], None
        self.loop = (None, None)
        self.pad = 7

    def draw(self, paint, w, h):
        white, accent = rgba("#ffffff"), self.accent
        full = w - 2 * self.pad
        part = min(1, max(0, self.position / self.duration)) if self.duration else 0
        thick = 6 if self.pointer is not None or self.dragging else 4
        y = h / 2 - thick / 2
        paint.box(self.pad, y, full, thick, fade(white, .25), thick / 2)
        if self.buffer and self.duration:
            a, b = (min(1, max(0, v / self.duration)) for v in self.buffer)
            paint.box(self.pad + full * a, y, full * (b - a), thick, fade(white, .28), thick / 2)
        paint.box(self.pad, y, full * part, thick, accent, thick / 2)
        for c in self.chapters:
            spot = c.get("time", 0) / self.duration if self.duration else 0
            if .002 < spot < .998:
                paint.box(self.pad + full * spot - 1.5, y - 1, 3, thick + 2, rgba("#000000", .75))
        for mark in self.loop:
            if mark is not None and self.duration:
                paint.box(self.pad + full * mark / self.duration - 1.5, y - 6, 3, thick + 12, rgba("#ffd43b"), 1.5)
        if self.pointer is not None:
            paint.box(self.pad + full * self.part(self.pointer) - 1, y - 3, 2, thick + 6, white)
        paint.dot(self.pad + full * part, h / 2, 7 if self.dragging else 6, white)


class Tap:
    """Звук радио и эфиров для спектра: слушаем то, что уходит на колонки. Ничего не сохраняется."""

    def __init__(self):
        self.level = np.zeros(BANDS, np.float32)
        self.process, self.alive = None, False

    def start(self):
        if self.alive:
            return
        try:
            self.process = subprocess.Popen(
                ["pw-record", "-P", '{ stream.capture.sink=true node.name="Mediaris" media.name="spectrum" '
                 'stream.monitor=true node.passive=true }', "--rate", str(RATE), "--channels", "1", "--format", "s16",
                 "--latency", "30ms", "--raw", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return
        self.alive = True
        threading.Thread(target=self._run, args=(self.process,), daemon=True).start()

    def _run(self, process):
        maker, tail = Bands(), np.zeros(SIZE, np.float32)
        while self.alive and process is self.process:
            raw = process.stdout.read(HOP * 2)
            if len(raw) < HOP * 2:
                break
            tail = np.concatenate([tail[HOP:], np.frombuffer(raw, "<i2").astype(np.float32) / 32768])
            self.level = maker.levels(tail)
        process.kill()
        process.wait()
        self.level = np.zeros(BANDS, np.float32)

    def stop(self):
        self.alive = False
        if self.process:
            self.process.kill()
            self.process = None


SOFT = np.array([1, 3, 6, 9, 11, 12, 11, 9, 6, 3, 1], np.float32)
SOFT /= SOFT.sum()


class Visual(Canvas):
    """Спектр: кольцо вокруг обложки, столбики или сияние. Данные - из самого звука."""
    __gtype_name__ = "MxVisual"

    def __init__(self, style="ring"):
        super().__init__(40, 40, hexpand=True, vexpand=True)
        self.style, self.bands, self.tap = style, None, Tap()
        self.level, self.peaks, self.soft = (np.zeros(BANDS, np.float32) for _i in range(3))
        self.clock = lambda: (0.0, False)
        self.live = False
        self.hole, self.top = 150, 0
        self.beat, self._last, self._gap = 0.0, 0.0, 1.0
        self.colors = None
        self.set_can_target(False)
        self.connect("map", lambda *_a: self.wake())
        self.connect("unmap", lambda *_a: self.sleep())

    def wake(self):
        if self.live:
            self.tap.start()
        self.animate(True)

    def sleep(self):
        self.tap.stop()
        self.animate(False)

    def set_source(self, bands, live):
        self.bands, self.live = bands, live
        if self.get_mapped():
            self.tap.start() if live else self.tap.stop()
            self.animate(True)

    def _frame(self, _widget, clock):
        """Данные спектра идут 30 раз в секунду, чаще рисовать незачем: на экране 60-144 Гц это в 2-5 раз меньше работы."""
        if getattr(self.get_root(), "saver", None):  # поверх скринсейвер: под ним рисовать незачем
            return True
        now = clock.get_frame_time() / 1e6
        gap = now - self._last
        if 0 <= gap < (.062 if thrift() else .0315):
            return True
        self._last, self._gap = now, min(6, gap * 60) if gap > 0 else 1
        return super()._frame(_widget, clock)

    def step(self):
        now, playing = self.clock()
        goal = np.zeros(BANDS, np.float32)
        if playing:
            if self.live:
                goal = self.tap.level
            elif self.bands is not None and len(self.bands):
                spot = now * FPS
                i = int(spot)
                if 0 <= i < len(self.bands):
                    after = self.bands[min(i + 1, len(self.bands) - 1)].astype(np.float32)
                    goal = (self.bands[i] + (after - self.bands[i]) * (spot - i)) / 255
        k = self._gap  # сглаживание не зависит от частоты кадров
        rise = np.where(goal > self.level, 1 - .45 ** k, 1 - .84 ** k)
        self.level = self.level + (goal - self.level) * rise
        self.peaks = np.maximum(self.level, self.peaks - .008 * k)
        self.beat += (float(self.level[:7].mean()) - self.beat) * (1 - .7 ** k)
        if not playing and self.level.max() < .004:
            self.level[:] = 0
            self.queue_draw()
            return False
        return True

    def draw(self, paint, w, h):
        a, b = self.colors or (self.accent, mix(self.accent, rgba("#ffffff"), .35))
        getattr(self, "_" + self.style, self._ring)(paint, w, h, a, b)

    def _ring(self, paint, w, h, a, b):
        cx, cy = w / 2, h / 2
        r = self.hole + 14
        room = max(10, min(w, h) / 2 - r - 4)
        paint.glow(cx, cy, r * (1.55 + .5 * self.beat), fade(a, .25 + .5 * self.beat))
        snap, both = paint.snap, np.concatenate([self.level, self.level[::-1]])
        count = len(both)
        wide = max(2.0, 2 * math.pi * r / count * .52)
        snap.save()
        snap.translate(point(cx, cy))
        snap.rotate(180)
        turn = 360 / count
        for i, value in enumerate(both):
            t = i / BANDS if i < BANDS else (count - i) / BANDS
            tall = 3 + float(value) ** 1.4 * room
            snap.append_color(fade(mix(a, b, t), .55 + .45 * float(value)), rect(-wide / 2, r, wide, tall))
            snap.rotate(turn)
        snap.restore()

    def _bars(self, paint, w, h, a, b):
        step = w / BANDS
        top = min(self.top, h * .7)
        wide, base = max(2, step * .68), top + (h - top) * .78
        for i, value in enumerate(self.level):
            x, value = i * step + (step - wide) / 2, float(value)
            tall = 3 + value ** 1.2 * (base - top - 12)
            color = mix(a, b, i / BANDS)
            paint.gradient(x, base - tall, wide, tall, [(0, color), (1, fade(color, .45))], down=True)
            paint.gradient(x, base + 3, wide, tall * .3, [(0, fade(color, .28)), (1, fade(color, 0))], down=True)
            paint.box(x, base - 6 - float(self.peaks[i]) ** 1.2 * (base - top - 12), wide, 2.5, fade(self.ink, .7))

    def _strip(self, paint, w, h, a, b):
        """Тонкая полоса для компактного вида."""
        step = w / BANDS
        for i, value in enumerate(self.level):
            tall = max(3, float(value) ** 1.2 * h)
            paint.box(i * step + 1, (h - tall) / 2, max(2, step - 2.5), tall, mix(a, b, i / BANDS), 2)

    RIBBONS = ((0.0, 1.0, 5.0, .32, .62), (2.1, .82, 7.5, -.25, .7), (4.0, .62, 10.0, .19, .8))  # сдвиг, высота, волн на ширину, ход, яркость

    def _aurora(self, paint, w, h, a, b):
        """Северное сияние: ленты мягких лучей. Музыка поднимает лучи, ленты медленно колышутся, края тают.
        Считаем маленькую картинку, а растягивает её видеокарта: выходит мягко и почти ничего не стоит."""
        t = time.monotonic() if moving() else 0
        smooth = np.convolve(np.pad(self.level, 5, mode="edge"), SOFT, "same")[5:-5]  # соседние частоты плавно переходят друг в друга
        self.soft = self.soft + (smooth - self.soft) * .25
        cols, rows = 200, 100
        x = np.linspace(-1, 1, cols, dtype=np.float32)
        y = np.linspace(0, 1, rows, dtype=np.float32)[:, None]
        # басы в середине, верхние частоты к краям: рисунок ровный, а не скошен влево
        power = np.interp(np.abs(x) * BANDS * .82, np.arange(BANDS), self.soft).astype(np.float32)
        edge = np.clip((1 - np.abs(x)) / .34, 0, 1)
        edge = edge * edge * (3 - 2 * edge)
        glow, light = np.zeros((rows, cols, 3), np.float32), np.zeros((rows, cols), np.float32)
        one, two = (np.array([c.red, c.green, c.blue], np.float32) for c in (a, b))
        night = dark()
        for k, (shift, lift, waves, pace, bright) in enumerate(self.RIBBONS):
            sway = .5 * np.sin(x * waves + t * pace * 2 + shift) + .5 * np.sin(x * waves * .43 - t * pace * 1.3 + shift * 2)
            foot = .82 - (k - 1) * .05 + sway * .045
            tall = .04 + .74 * lift * edge * (.1 + .05 * sway + power * (.95 + .28 * sway))
            up = (foot - y) / tall
            rays = .78 + .22 * np.sin(x * 47 + t * 1.9 + shift * 3 + 3 * np.sin(x * 9 - t * .6))
            veil = np.where(up >= 0, np.clip(1 - up, 0, 1) ** 1.7, np.exp(up * tall / .028))  # вверх тает долго, вниз быстро
            veil = veil * edge * rays * bright * (.3 + .7 * np.clip(power * 1.5, 0, 1))
            mixed = np.clip(np.abs(x) * .7 + k * .3, 0, 1)[:, None]
            color = one + (two - one) * mixed
            core = (np.exp(-np.abs(up) * tall / .016) * .5 if night else np.zeros_like(veil))[:, :, None]  # светлая кромка ленты
            color = color[None] + (1 - color[None]) * core
            glow = glow * (1 - veil[:, :, None] * .55) + color * veil[:, :, None]
            light = light * (1 - veil * .55) + veil
        alpha = np.clip(light, 0, 1)
        body = np.minimum(glow / np.maximum(light, 1e-4)[:, :, None], 1) * alpha[:, :, None]
        picture = (np.dstack((body, alpha)) * 255).astype(np.uint8)
        texture = Gdk.MemoryTexture.new(cols, rows, Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED, GLib.Bytes.new(picture.tobytes()), cols * 4)
        paint.glow(w / 2, h * .82, w * (.3 + .16 * self.beat), fade(a, .12 + .4 * self.beat))
        paint.snap.append_scaled_texture(texture, Gsk.ScalingFilter.LINEAR, rect(0, 0, w, h))


class EqCurve(Canvas):
    """Кривая эквалайзера. Рисует ту же формулу, что считает фильтр: что видно, то и слышно."""
    __gtype_name__ = "MxEqCurve"
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}
    TOP = 14.0

    def __init__(self, gains):
        super().__init__(420, 250, hexpand=True, focusable=True)
        self.gains, self.active, self.hot = list(gains), True, -1
        self.level = None
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", lambda _g, x, y: self._take(x, y))
        drag.connect("drag-update", self._drag)
        self.add_controller(drag)
        click = Gtk.GestureClick()
        click.connect("pressed", self._pressed)
        self.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._hover)
        motion.connect("leave", lambda *_a: self._mark(-1))
        self.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.set_tooltip_text(_("Тяните точки. Двойной щелчок обнуляет полосу, стрелки меняют точно"))

    def set_gains(self, gains):
        self.gains = list(gains)
        self.queue_draw()

    def _x(self, freq, w):
        return 34 + (w - 48) * math.log(freq / 20) / math.log(1000)

    def _y(self, gain, h):
        return (h - 26) * (.5 - gain / (2 * self.TOP)) + 4

    def _near(self, x):
        w = self.get_width()
        return min(range(10), key=lambda i: abs(self._x(EQ_FREQS[i], w) - x))

    def _mark(self, i):
        if self.hot != i:
            self.hot = i
            self.queue_draw()

    def _hover(self, _c, x, _y):
        self._mark(self._near(x))

    def _pressed(self, _g, count, x, _y):
        if count == 2:
            self.gains[self._near(x)] = 0.0
            self._tell()

    def _take(self, x, y):
        self.grab_focus()
        self._from = (x, y)
        self._pulled = self._near(x)
        self._put(y)

    def _drag(self, _g, _dx, dy):
        self._put(self._from[1] + dy)

    def _put(self, y):
        gain = (.5 - (y - 4) / (self.get_height() - 26)) * 2 * self.TOP
        gain = 0.0 if abs(gain) < .35 else gain
        self.gains[self._pulled] = round(max(-12, min(12, gain)), 1)
        self.hot = self._pulled
        self._tell()

    def _key(self, _c, code, _n, _s):
        i = max(0, self.hot)
        if code in (Gdk.KEY_Left, Gdk.KEY_Right):
            self._mark(max(0, min(9, i + (1 if code == Gdk.KEY_Right else -1))))
            return True
        if code in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.gains[i] = max(-12, min(12, round(self.gains[i] + (.5 if code == Gdk.KEY_Up else -.5), 1)))
            self.hot = i
            self._tell()
            return True
        return False

    def _tell(self):
        self.queue_draw()
        self.emit("changed")

    def draw(self, paint, w, h):
        ink, accent = self.ink, self.accent if self.active else fade(self.ink, .4)
        left, right = 34, w - 14
        for gain in (-12, -6, 0, 6, 12):
            y = self._y(gain, h)
            paint.box(left, y, right - left, 1, fade(ink, .22 if gain == 0 else .09))
            paint.text(f"{gain:+d}" if gain else "0", left - 6, y - 8, 10.5, fade(ink, .5), align=1)
        for freq in EQ_FREQS:
            x = self._x(freq, w)
            paint.box(x, 4, 1, h - 26, fade(ink, .07))
            paint.text(f"{freq // 1000}k" if freq >= 1000 else str(freq), x, h - 18, 10.5, fade(ink, .55), align=.5)
        xs = np.arange(left, right + 3, 3.0)
        freqs = 20 * 1000 ** ((xs - 34) / (w - 48))
        ys = [self._y(v, h) for v in eq_curve(self.gains, freqs)]
        line = list(zip(xs.tolist(), ys))
        zero = self._y(0, h)
        paint.path([(line[0][0], zero)] + line + [(line[-1][0], zero)], None, closed=True,
                   fill=lambda: paint.box(0, 0, w, h, fade(accent, .2)))
        paint.path(line, accent, 2.5)
        for i, (freq, gain) in enumerate(zip(EQ_FREQS, self.gains)):
            x, y = self._x(freq, w), self._y(gain, h)
            hot = i == self.hot
            paint.dot(x, y, 9 if hot else 7, accent)
            paint.dot(x, y, 4 if hot else 3, rgba("#ffffff"))
            if hot:
                paint.text(f"{gain:+.1f} " + _("дБ"), x, y - 30 if y > 40 else y + 14, 12, ink, 700, .5)


class Guide(Canvas):
    """Программа передач сеткой: каналы сверху вниз, время слева направо. Рисует только видимое."""
    __gtype_name__ = "MxGuide"
    __gsignals__ = {"programme": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
                    "channel": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
                    "moved": (GObject.SignalFlags.RUN_FIRST, None, ())}
    SIDE, HEAD, ROW, HOUR = 190, 40, 62, 250

    def __init__(self, app):
        super().__init__(400, 200, hexpand=True, vexpand=True, focusable=True)
        self.app = app
        self.rows, self.cache = [], {}
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.top = 0.0
        self.start = time.time() - 1800
        self.hot = None
        self.logos = {}
        self.timers = set()
        self.layouts = {}
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES
                                           | Gtk.EventControllerScrollFlags.KINETIC)
        scroll.connect("scroll", self._scroll)
        scroll.connect("decelerate", self._throw)
        self.add_controller(scroll)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._begin)
        drag.connect("drag-update", self._drag)
        drag.connect("drag-end", self._drop)
        self.add_controller(drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._hover)
        motion.connect("leave", lambda *_a: self._set_hot(None))
        self.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self._speed = (0, 0)
        self._fly = None

    def set_rows(self, rows):
        self.rows, self.top = rows, 0
        self.forget()

    def forget(self):
        self.cache.clear()
        self.queue_draw()

    def go(self, stamp):
        """Плавно к нужному времени."""
        goal = stamp - (self.get_width() - self.SIDE) * .22 / self.HOUR * 3600
        if not moving() or not self.get_mapped():
            self.start = goal
            self.queue_draw()
            return self.emit("moved")
        begin = self.start

        def flow(t):
            self.start = begin + (goal - begin) * t
            self.queue_draw()
            self.emit("moved")
        self._fly = Adw.TimedAnimation.new(self, 0, 1, 420, Adw.CallbackAnimationTarget.new(flow))
        self._fly.play()

    def middle(self):
        return self.start + (self.get_width() - self.SIDE) * .22 / self.HOUR * 3600

    def _shift(self, dx, dy):
        self.start += dx / self.HOUR * 3600
        now = time.time()
        self.start = max(now - 8 * 86400, min(now + 9 * 86400, self.start))
        limit = max(0, len(self.rows) * self.ROW - (self.get_height() - self.HEAD))
        self.top = max(0, min(limit, self.top + dy))
        self.queue_draw()
        self.emit("moved")

    def _scroll(self, control, dx, dy):
        k = 1 if control.get_unit() == Gdk.ScrollUnit.SURFACE else 60
        if control.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK and not dx:
            dx, dy = dy, 0
        self._speed = (0, 0)
        self._shift(dx * k, dy * k)
        return True

    def _throw(self, _c, vx, vy):
        if moving():
            self._speed = (vx / 60, vy / 60)
            self.animate(True)

    def step(self):
        vx, vy = (v * .94 for v in self._speed)
        self._speed = (vx, vy)
        if abs(vx) + abs(vy) < .4:
            return False
        self._shift(vx, vy)
        return True

    def _begin(self, _g, x, y):
        self.grab_focus()
        self._old, self._pulled = (0, 0), False
        self._down = (x, y)
        self._speed = (0, 0)

    def _drag(self, _g, dx, dy):
        if not self._pulled and abs(dx) + abs(dy) < 9:
            return
        self._pulled = True
        self._shift(self._old[0] - dx, self._old[1] - dy)
        self._old = (dx, dy)

    def _drop(self, _g, _dx, _dy):
        if self._pulled:
            return
        x, y = self._down
        row, item = self._at(x, y)
        if row is None:
            return
        if x < self.SIDE or item is None:
            self.emit("channel", row)
        else:
            self.emit("programme", row, item)

    def _at(self, x, y):
        index = int((y - self.HEAD + self.top) // self.ROW)
        if y < self.HEAD or not 0 <= index < len(self.rows):
            return None, None
        row = self.rows[index]
        if x < self.SIDE:
            return row, None
        moment = self.start + (x - self.SIDE) / self.HOUR * 3600
        return row, next((p for p in self._items(row) if p.start <= moment < p.stop), None)

    def _hover(self, _c, x, y):
        row, item = self._at(x, y)
        self._set_hot((row.id, item.start if item else 0) if row else None)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer") if row else None)

    def _set_hot(self, hot):
        if hot != self.hot:
            self.hot = hot
            self.queue_draw()

    def _key(self, _c, code, _n, _s):
        moves = {Gdk.KEY_Left: (-120, 0), Gdk.KEY_Right: (120, 0), Gdk.KEY_Up: (0, -self.ROW),
                 Gdk.KEY_Down: (0, self.ROW), Gdk.KEY_Page_Up: (0, -self.get_height() + 100),
                 Gdk.KEY_Page_Down: (0, self.get_height() - 100)}
        if code in moves:
            self._shift(*moves[code])
            return True
        if code == Gdk.KEY_Home:
            self.go(time.time())
            return True
        return False

    def _items(self, row):
        day = int(self.start // 43200)
        key = (row.epg, day)
        if key not in self.cache:
            if len(self.cache) > 600:
                self.cache.clear()
            self.cache[key] = self.app.db.programme(row.epg, day * 43200, (day + 2) * 43200)
        return self.cache[key]

    def _label(self, paint, text, size, weight, width):
        key = (text, size, weight, int(width / 4))
        if key not in self.layouts:
            if len(self.layouts) > 1500:
                self.layouts.clear()
            self.layouts[key] = paint.layout(text, size, weight, width)
        return self.layouts[key]

    def draw(self, paint, w, h):
        ink, accent, now = self.ink, self.accent, time.time()
        scale = self.HOUR / 3600
        place = lambda t: self.SIDE + (t - self.start) * scale
        snap = paint.snap
        first, tv = int(self.top // self.ROW), rgba(TINTS["tv"][0 if dark() else 1])
        snap.push_clip(rect(0, self.HEAD, w, h - self.HEAD))
        for index in range(first, min(len(self.rows), int((self.top + h) // self.ROW) + 1)):
            row = self.rows[index]
            y = self.HEAD + index * self.ROW - self.top
            snap.push_clip(rect(self.SIDE, y, w - self.SIDE, self.ROW))
            items = self._items(row)
            for p in items:
                a, b = place(p.start), place(p.stop)
                if b < self.SIDE or a > w or b - a < 2:
                    continue
                live, past = p.start <= now < p.stop, p.stop <= now
                hot = self.hot == (row.id, p.start)
                archive = past and row.catchup and p.start > now - row.days * 86400
                fill = fade(accent, .3 if hot else .22) if live else fade(tv, .34 if hot else .17) if archive else \
                    fade(ink, .05) if past and not hot else surface(ink, .15 if hot else .085)
                paint.box(a + 1.5, y + 3, b - a - 3, self.ROW - 6, fill, 9)
                if live:
                    paint.box(a + 1.5, y + self.ROW - 6, max(2, (b - a - 3) * (now - p.start) / (p.stop - p.start)), 3,
                              accent)
                left = max(a, self.SIDE) + 11
                space = b - left - 8
                if space > 26:
                    tone = fade(ink, .5) if past and not archive else ink
                    paint.text(self._label(paint, p.title, 13.5, 600 if live else 500, space), left, y + 11, 0, tone)
                    paint.text(self._label(paint, f"{hhmm(p.start)} – {hhmm(p.stop)}", 11, 400, space), left, y + 32, 0,
                               fade(ink, .55))
                if archive and space > 95:
                    paint.icon("media-playback-start-symbolic", b - 25, y + 31, 15, tv)
                if (row.id, p.start) in self.timers:
                    paint.dot(b - 14, y + 14, 4, rgba("#ff5e3a"))
            if not items:
                paint.text(_("Нет программы"), self.SIDE + 14, y + 21, 13, fade(ink, .35))
            snap.pop()
            hot = self.hot and self.hot[0] == row.id
            paint.box(0, y + 3, self.SIDE - 8, self.ROW - 6, surface(ink, .11 if hot else .05), 9)
            self._logo(paint, row, 10, y + 13, 50, 36)
            paint.text(self._label(paint, row.name, 13, 600, self.SIDE - 84), 70, y + 12, 0, ink)
            nw, _nh = paint.text(str(row.num), 70, y + 32, 11, fade(ink, .5))
            if row.catchup:
                paint.icon("mx-archive-symbolic", 76 + nw, y + 32, 12, tv)
        snap.pop()
        x = place(now)
        if self.SIDE <= x <= w:
            paint.box(x - 1, self.HEAD - 6, 2, h, accent)
            paint.dot(x, self.HEAD - 6, 5, accent)
        snap.push_clip(rect(self.SIDE, 0, w - self.SIDE, self.HEAD))
        mark = int(self.start // 1800) * 1800
        while place(mark) < w:
            text = hhmm(mark)
            whole = mark % 3600 == 0
            paint.text(text, place(mark) + 4, 8, 12.5 if whole else 11.5, fade(ink, .85 if whole else .5),
                       700 if whole else 400)
            paint.box(place(mark), 10, 1, 14, fade(ink, .25))
            mark += 1800
        snap.pop()

    def _logo(self, paint, row, x, y, w, h):
        texture = self.logos.get(row.logo)
        if texture is None and row.logo:
            self.logos[row.logo] = self.app.images.get(row.logo, lambda t, u=row.logo: self._got(u, t)) or False
            texture = self.logos[row.logo]
        if texture:
            tw, th = texture.get_width(), texture.get_height()
            top, low = plate(row.name, self.app.images.tones.get(row.logo))
            paint.gradient(x - 3, y - 3, w + 6, h + 6, [(0, top), (1, low)], 8, True)
            k = min((w - 6) / tw, (h - 6) / th)
            paint.snap.append_scaled_texture(texture, Gsk.ScalingFilter.TRILINEAR,
                                             rect(x + (w - tw * k) / 2, y + (h - th * k) / 2, tw * k, th * k))
        else:
            letters = initials(row.name)
            paint.box(x, y, w, h, fade(self.accent, .2), 7)
            paint.text(letters, x + w / 2, y + 8, 15, self.accent, 700, .5)

    def _got(self, uri, texture):
        self.logos[uri] = texture
        self.queue_draw()


class _Grow:
    """Плавный рост графика при появлении."""
    grow = 1.0

    def appear(self):
        if not moving():
            return
        self.grow = 0.0

        def flow(value):
            self.grow = value
            self.queue_draw()
        self._up = Adw.TimedAnimation.new(self, 0, 1, 1300, Adw.CallbackAnimationTarget.new(flow))
        self._up.set_easing(Adw.Easing.EASE_OUT_QUART)
        self._up.play()


class Week(_Grow, Canvas):
    """Сколько часов слушали и смотрели по дням, по видам."""
    __gtype_name__ = "MxWeek"

    def __init__(self):
        super().__init__(260, 170, hexpand=True)
        self.days = []

    def set_days(self, days):
        """[(подпись, {вид: секунды})]"""
        self.days = days
        self.queue_draw()

    def draw(self, paint, w, h):
        from .art import TINTS
        ink = self.ink
        top = max([sum(d.values()) for _n, d in self.days] + [1800])
        unit = next(u for u in (900, 1800, 3600, 7200, 10800, 14400, 21600, 86400) if top / u <= 4)
        base, room = h - 24, h - 40
        levels = math.ceil(top / unit)
        for i in range(levels + 1):
            y = base - room * i / levels
            paint.box(38, y, w - 38, 1, fade(ink, .1))
            value = unit * i
            text = "0" if not i else f"{value // 60} " + _("мин") if unit < 3600 else f"{value // 3600} " + _("ч")
            paint.text(text, 32, y - 7, 10, fade(ink, .5), align=1)
        step = (w - 44) / max(1, len(self.days))
        for i, (name, data) in enumerate(self.days):
            x, y = 44 + i * step + step * .2, base
            for kind in ("music", "radio", "video", "tv"):
                tall = room * data.get(kind, 0) / (unit * levels) * min(1, max(0, self.grow * 1.6 - i * .09))
                if tall > .5:
                    paint.gradient(x, y - tall, step * .6, tall, [(0, rgba(TINTS[kind][1])), (1, rgba(TINTS[kind][0]))],
                                   3, True)
                    y -= tall + 1
            last = i == len(self.days) - 1
            paint.text(name, x + step * .3, base + 6, 11, fade(ink, 1 if last else .55), 700 if last else 400, .5)


class Donut(_Grow, Canvas):
    """Доли по видам вокруг общего времени."""
    __gtype_name__ = "MxDonut"

    def __init__(self):
        super().__init__(150, 150)
        self.parts, self.title, self.note = [], "", ""

    def set_parts(self, parts, title, note):
        self.parts, self.title, self.note = parts, title, note
        self.queue_draw()

    def draw(self, paint, w, h):
        r, total = min(w, h) / 2 - 10, sum(v for v, _c in self.parts)
        cx, cy, at = w / 2, h / 2, 0
        paint.arc(cx, cy, r, 0, 1, fade(self.ink, .09), 13)
        shown = [(v, c) for v, c in self.parts if v > 0]
        gap = .008 if len(shown) > 1 else 0
        for value, color in shown:
            part = value / total
            if at < self.grow:
                paint.arc(cx, cy, r, at + gap / 2, min(self.grow, at + max(.002, part - gap / 2)), rgba(color), 13)
            at += part
        paint.text(self.title, cx, cy - 17, 17, self.ink, 500, .5)
        paint.text(self.note, cx, cy + 8, 11, fade(self.ink, .6), 400, .5)
