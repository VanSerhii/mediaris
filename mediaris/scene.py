"""Живая картина для «Знакомства»: значки разделов перелетают со страницы на страницу и на каждой складываются в новую
инфографику. Все числа и состояния настоящие: из медиатеки и настроек."""
import math
import time

from gi.repository import Adw, GLib, Gtk

from . import APP_ID, base
from .art import TINTS, Canvas, dark, fade, mix, moving, point, rect, rgba, thrift
from .base import _, number, plural
from .carry import section_names

INKS = {"music": TINTS["music"], "video": TINTS["video"], "tv": TINTS["tv"], "radio": TINTS["radio"], "podcasts": TINTS["podcast"], "books": TINTS["book"],
        "net": ("#06b6d4", "#3b82f6"), "lampa": ("#f5b301", "#f97316")}
SKIES = (("#7c5cff", "#ff4f81", "#22b8cf"), ("#a855f7", "#4d7dff", "#ec5fa8"), ("#ff4f81", "#4d7dff", "#e8a53a"), ("#12b886", "#06b6d4", "#7c5cff"),
         ("#ff9f1c", "#7c5cff", "#35c8ff"), ("#12b886", "#7c5cff", "#ff4f81"))
WHEEL = [rgba(c) for c in ("#ff4f81", "#ff9f1c", "#ffd43b", "#12b886", "#22b8cf", "#4d7dff", "#a855f7", "#ff4f81")]
HELLO, SECTIONS, FILES, ONLINE, LOOK, DONE = range(6)


def smooth(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


def spring(t):
    """Влетает, чуть перелетает и садится на место."""
    t = min(1, max(0, t))
    return 1 + 2.4 * (t - 1) ** 3 + 1.4 * (t - 1) ** 2


def hue(t):
    t = t % 1 * (len(WHEEL) - 1)
    return mix(WHEEL[int(t)], WHEEL[int(t) + 1], t - int(t))


class Scene(Canvas):
    __gtype_name__ = "MxGreeting"

    def __init__(self, app):
        super().__init__(hexpand=True, vexpand=True)
        self.set_can_target(False)
        self.sized, self.skip = None, 0
        self.app, self.names = app, section_names()
        self.all = [n for n in base.sections(app.settings) if n in INKS]
        self.src = self.dst = 0
        self.f, self.born, self.last, self.flight = 1.0, 0.0, 0.0, None
        self.on = {n: 1.0 if base.shows(app.settings, n) else 0.0 for n in self.all}
        self.values, self.day = {}, 0.0 if dark() else 1.0
        self.count(True)
        self.connect("map", lambda *_a: self._begin())
        self.connect("unmap", lambda *_a: self.animate(False))

    def do_size_allocate(self, w, h, _line):
        if self.sized:
            GLib.idle_add(self.sized, priority=GLib.PRIORITY_DEFAULT)

    # ---------- время

    def _begin(self):
        self.born = self.born or time.monotonic()
        self.last = time.monotonic()
        self.animate(moving())
        self.queue_draw()

    def go(self, page):
        self.src, self.dst, self.f = (self.dst if self.f > .5 else self.src), page, 0.0
        if self.flight:
            self.flight.pause()
        if not moving():
            self.f = 1.0
            return self.queue_draw()
        self.flight = Adw.TimedAnimation.new(self, 0, 1, 900, Adw.CallbackAnimationTarget.new(self._fly))
        self.flight.set_easing(Adw.Easing.EASE_IN_OUT_CUBIC)
        self.flight.play()

    def _fly(self, t):
        self.f = t
        self.queue_draw()

    def _frame(self, widget, clock):
        """В экономном режиме рисуем каждый третий кадр: движение остаётся, а нагрузка втрое меньше."""
        self.skip = (self.skip + 1) % 3
        return True if self.skip and thrift() and not (self.flight and self.f < 1) else super()._frame(widget, clock)

    def step(self):
        now = time.monotonic()
        k = 1 - math.exp(-(now - self.last) * 7)
        self.last = now
        self._ease(k)
        return True

    def _ease(self, k):
        s = self.app.settings
        for n in self.all:
            self.on[n] += ((1 if base.shows(s, n) else 0) - self.on[n]) * k
        self.day += ((0 if dark() else 1) - self.day) * k * .6
        for name, (shown, goal) in self.values.items():
            self.values[name] = (shown + (goal - shown) * k, goal)

    def count(self, first=False):
        """Числа для инфографики. Зовут при открытии и когда что-то добавили."""
        db = self.app.db
        ask = {"music": "SELECT count(*) FROM tracks", "video": "SELECT count(*) FROM videos", "books": "SELECT count(*) FROM pods WHERE sub=5",
               "tv": "SELECT count(*) FROM channels WHERE kind='live'", "net": "SELECT count(*) FROM servers", "podcasts": "SELECT count(*) FROM pods WHERE sub=1"}
        for name, query in ask.items():
            goal = db.value(query) or 0
            self.values[name] = (0 if first and moving() else self.values.get(name, (goal,))[0] if moving() else goal, goal)
        self.queue_draw()

    def changed(self):
        """Без анимации картина сама не догонит настройки."""
        if not moving():
            self._ease(1)
            self.queue_draw()

    # ---------- где что стоит

    def spot(self, page, w, h):
        """Место картины на странице: середина и радиус."""
        if page == HELLO:
            return w / 2, h * (.33 if h > 560 else .3), min(w * .36, h * .235, 210)
        if w >= 760:
            return w * .235, h * .47, min(w * .185, h * .34, 200)
        return w / 2, 132, 92

    def place(self, page, i, name, w, h, t):
        """Значок раздела на странице: x, y, размер, видимость, глубина."""
        x, y, r = self.spot(page, w, h)
        n, on = max(1, len(self.all)), self.on[name]
        small = r < 110
        if page in (HELLO, DONE):
            a = 2 * math.pi * i / n + t * (.16 if page == HELLO else -.12)
            deep = math.sin(a)
            wide = r * (1.42 if page == HELLO and w > 560 else 1.2 if page == HELLO else 1.0)
            return x + math.cos(a) * wide, y + deep * r * (.44 if page == HELLO else .5) + math.sin(t * 1.3 + i) * 3, r * (.36 + .1 * deep), (.62 + .38 * (deep + 1) / 2) * (.25 + .75 * on if page == HELLO else on), deep
        if page == SECTIONS:
            a = -math.pi / 2 + 2 * math.pi * i / n + math.sin(t * .35) * .05
            return x + math.cos(a) * r * .98, y + math.sin(a) * r * .98, r * (.32 + .1 * on), .28 + .72 * on, 1
        if page == FILES and name in ("music", "video", "books"):
            k, top = ("music", "video", "books").index(name), self.pillar(name, r)
            return x + (k - 1) * r * .74, y + r * .8 - top, r * .4, .3 + .7 * on, 1
        if page == ONLINE and name in ("tv", "net", "radio", "podcasts"):
            dx, dy = {"tv": (-1, -.62), "radio": (1, -.62), "net": (-1, .62), "podcasts": (1, .62)}[name]
            return x + dx * r * (.86 if not small else 1.25), y + dy * r + math.sin(t * 1.1 + i) * 2.5, r * (.42 if not small else .46), .3 + .7 * on, 1
        if page == LOOK:  # встают в боковую панель нарисованного окна
            row = sum(self.on[n] for n in self.all[:i])
            return x - r * .8, y - r * .4 + r * .15 * row, r * .105, on * (1 if row < 6.5 else 0), 1
        return x, y, r * .1, 0, -1

    def pillar(self, name, r):
        value = self.values[name][0]
        return r * (.34 + 1.0 * min(1, math.log10(1 + value) / 4))

    # ---------- рисунок

    def draw(self, p, w, h):
        t = time.monotonic() - self.born if moving() and self.born else 0.0
        f, night = self.f, dark()
        came = t if moving() else 9.0
        ink = rgba("#ffffff") if night else rgba("#1b1430")
        a, b = (rgba("#0c0a18"), rgba("#171029")) if night else (rgba("#fbf9ff"), rgba("#efeafb"))
        p.gradient(0, 0, w, h, [(0, a), (1, b)], down=True)
        sky = [mix(rgba(x), rgba(y), f) for x, y in zip(SKIES[self.src], SKIES[self.dst])]
        k, big = (.42 if night else .24), max(w, h)
        p.snap.push_clip(rect(0, 0, w, h))
        p.glow(w * (.12 + .04 * math.sin(t * .21)), h * (.04 + .05 * math.cos(t * .17)), big * .6, fade(sky[0], k))
        p.glow(w * (.95 + .04 * math.cos(t * .19)), h * (.22 + .06 * math.sin(t * .23)), big * .5, fade(sky[1], k * .72))
        p.glow(w * (.55 + .07 * math.sin(t * .13)), h * 1.08, big * .55, fade(sky[2], k * .8))
        self._dust(p, w, h, t, ink)
        for page in {self.src, self.dst}:
            alpha = f if page == self.dst else 1 - f
            if self.src == self.dst:
                alpha = 1
            alpha = smooth(alpha * 1.6 - .6)
            if alpha > .01:
                x, y, r = self.spot(page, w, h)
                p.snap.push_opacity(alpha)
                (self._hello, self._sections, self._files, self._online, self._look, self._done)[page](p, x, y, r, t, ink, w, h)
                p.snap.pop()
        orbs = []
        for i, name in enumerate(self.all):
            one, two = self.place(self.src, i, name, w, h, t), self.place(self.dst, i, name, w, h, t)
            x, y, size, alpha, z = (u + (v - u) * f for u, v in zip(one, two))
            y -= math.sin(math.pi * f) * 26 * (1 + i % 3 * .5) if self.src != self.dst else 0  # летят дугой
            if came < 2.2:  # первый вылет из середины
                go = spring((came - .35 - i * .07) / .95)
                cx, cy, _r = self.spot(HELLO, w, h)
                x, y, size, alpha = cx + (x - cx) * go, cy + (y - cy) * go, size * max(0, go), alpha * smooth(came * 2 - .5 - i * .1)
            orbs.append((z, name, x, y, size, alpha))
        orbs.sort(key=lambda o: o[0])
        logo = self._logo_at(w, h)
        front = False
        for z, name, x, y, size, alpha in orbs:
            if z >= 0 and not front:
                front = True
                self._logo(p, *logo, came, t)
            self._orb(p, name, x, y, size, alpha)
        if not front:
            self._logo(p, *logo, came, t)
        p.snap.pop()

    def _dust(self, p, w, h, t, ink):
        """Пылинки: у каждой свой неспешный ход."""
        for i in range(34):
            x, y = (i * .6180339 + t * .0022 * (1 + i % 4)) % 1, (i * .7548777 - t * .0035 * (1 + i % 3)) % 1
            p.dot(x * w, y * h, .8 + i % 3 * .55, fade(ink, (.13 if i % 2 else .22) * (.6 + .4 * math.sin(t * .9 + i * 2))))

    def _orb(self, p, name, x, y, size, alpha):
        if alpha < .015 or size < 3:
            return
        one, two = (rgba(c) for c in INKS[name])
        dim = 1 - self.on[name]
        if dim > .02:
            grey = rgba("#6d6a78" if dark() else "#b9b5c6")
            one, two = mix(one, grey, dim), mix(two, grey, dim)
        half, radius = size / 2, size * .3
        p.snap.push_opacity(min(1, alpha))
        p.shadow(x - half, y - half, size, size, radius, fade(one, .5), size * .1, size * .34)
        p.gradient(x - half, y - half, size, size, [(0, mix(two, rgba("#ffffff"), .12)), (1, one)], radius, True)
        p.gradient(x - half, y - half, size, size * .5, [(0, rgba("#ffffff", .28)), (1, rgba("#ffffff", 0))], radius, True)
        p.frame(x - half, y - half, size, size, rgba("#ffffff", .26), radius, max(1, size * .014))
        icon = size * .52
        p.icon(self.names[name][1], x - icon / 2, y - icon / 2, icon, rgba("#ffffff"))
        p.snap.pop()

    def _logo_at(self, w, h):
        def at(page):
            x, y, r = self.spot(page, w, h)
            return {HELLO: (x, y, r * .92, 1), ONLINE: (x, y, r * .62, 1), LOOK: (x - r * .8, y - r * .62, r * .13, 1)}.get(page, (x, y, r * .5, 0))
        return [u + (v - u) * self.f for u, v in zip(at(self.src), at(self.dst))]

    def _logo(self, p, x, y, size, alpha, came, t):
        if alpha < .02:
            return
        size *= max(.01, spring(came / .9)) * (1 + .012 * math.sin(t * 2.1))
        theme = Gtk.IconTheme.get_for_display(self.get_display())
        art = theme.lookup_icon(APP_ID, None, int(max(16, size)), self.get_scale_factor(), Gtk.TextDirection.NONE, 0)
        p.snap.push_opacity(min(1, alpha))
        p.glow(x, y, size * .95, rgba("#8b5cf6", .5 if dark() else .3))
        p.snap.save()
        p.snap.translate(point(x - size / 2, y - size / 2))
        art.snapshot(p.snap, size, size)
        p.snap.restore()
        p.snap.pop()

    # ---------- страницы

    def _hello(self, p, x, y, r, t, ink, w, h):
        """Круговой эквалайзер вокруг значка и две орбиты."""
        grow = spring((t - .15) / 1.1) if moving() else 1
        inner, bars = r * .66, 84
        for i in range(bars):
            a = i / bars
            wave = .5 + .5 * math.sin(a * 25.13 + t * 2.3) * math.sin(a * 12.57 - t * 1.4)
            wave = wave * .7 + .3 * (.5 + .5 * math.sin(a * 62.8 - t * 3.7))
            long = r * (.045 + .23 * wave) * max(0, grow)
            p.snap.save()
            p.snap.translate(point(x, y))
            p.snap.rotate(a * 360)
            p.box(-r * .0125, -inner - long, r * .025, long, fade(hue(a + t * .02), .92 if dark() else .85), r * .0125)
            p.snap.restore()
        for k, (radius, alpha) in enumerate(((1.02, .16), (1.3, .09))):
            p.ring(x, y, r * radius * max(.01, grow), 1.4, [(0, 1, fade(ink, alpha))])
            a = t * (.5 - k * .85) + k * 2
            p.dot(x + math.cos(a) * r * radius * grow, y + math.sin(a) * r * radius * grow, r * .022, hue(k * .45 + t * .03))

    def _sections(self, p, x, y, r, t, ink, w, h):
        """Круг разделов; дуга показывает, сколько из них оставили."""
        live = sum(self.on.values())
        part = live / max(1, len(self.all))
        p.ring(x, y, r * .62, r * .055, [(0, 1, fade(ink, .1))])
        steps = 40
        p.ring(x, y, r * .62, r * .055, [(i / steps * part, min(part, (i + 1.25) / steps * part), hue(i / steps * .85 + t * .02)) for i in range(steps)] if part > .02 else [])
        p.text(str(round(live)), x, y - r * .4, r * .52, ink, 800, .5)
        p.text(_("из {n}").format(n=len(self.all)), x, y + r * .2, max(13, r * .125), fade(ink, .74), 600, .5)

    def _files(self, p, x, y, r, t, ink, w, h):
        """Столбики: сколько песен, видео и книг программа уже нашла."""
        base_y, wide = y + r * .8, r * .46
        words = {"music": ("песня", "песни", "песен"), "video": ("видео", "видео", "видео"), "books": ("книга", "книги", "книг")}
        for k, name in enumerate(("music", "video", "books")):
            on, cx = self.on.get(name, 0), x + (k - 1) * r * .74
            top, shown = self.pillar(name, r), round(self.values[name][0])
            one, two = (rgba(c) for c in INKS[name])
            p.snap.push_opacity(.25 + .75 * on)
            p.box(cx - wide / 2, base_y - r * 1.36, wide, r * 1.36, fade(ink, .06), wide / 2)
            p.gradient(cx - wide / 2, base_y - top - wide * .5, wide, top + wide * .5, [(0, fade(two, .95)), (1, fade(one, .35))], wide / 2, True)
            for i in range(4):  # пузырьки поднимаются в столбике
                go = (t * .16 + i * .27 + k * .11) % 1
                if go * top < top - wide * .55:
                    p.dot(cx + math.sin(i * 2.4 + t) * wide * .2, base_y - wide * .3 - go * top, wide * .035 * (1 + i % 2), rgba("#ffffff", .5 * (1 - go)))
            p.text(number(shown), cx, base_y + r * .07, max(17, r * .16), ink, 800, .5)
            word = plural(self.values[name][1], *words[name]).split(" ", 1)[-1]
            p.text(word, cx, base_y + r * .07 + max(22, r * .205), max(12.5, r * .088), fade(ink, .76), 600, .5, width=r * .72)
            p.snap.pop()

    def _online(self, p, x, y, r, t, ink, w, h):
        """Что подключено: по живым линиям бегут огоньки, до неподключённого идёт пунктир."""
        for i, name in enumerate(self.all):
            if name not in ("tv", "net", "radio", "podcasts"):
                continue
            ox, oy, size, _a, _z = self.place(ONLINE, i, name, w, h, t)
            ready = name in ("radio", "podcasts") or self.values[name][1] > 0
            far, turn = math.hypot(ox - x, oy - y), math.degrees(math.atan2(oy - y, ox - x))
            one = rgba(INKS[name][0])
            on = self.on[name]
            p.snap.save()
            p.snap.translate(point(x, y))
            p.snap.rotate(turn)
            if ready:
                p.gradient(0, -1.5, far, 3, [(0, fade(one, .12 * on)), (1, fade(one, .85 * on))], 1.5)
                for j in range(3):
                    go = 1 - (t * .34 + j / 3 + i * .13) % 1
                    p.glow(far * go, 0, r * .07, fade(one, .8 * on))
                    p.dot(far * go, 0, r * .018, rgba("#ffffff", on) if dark() else fade(one, on))
            else:
                step = 11
                for j in range(int(far / step)):
                    p.box(j * step, -1, 5, 2, fade(ink, .24), 1)
            p.snap.restore()
            if name == "tv" and ready:
                words = plural(self.values["tv"][1], "канал", "канала", "каналов")
            elif name == "net" and ready:
                words = plural(self.values["net"][1], "сервер", "сервера", "серверов")
            else:
                words = _("уже работает") if ready else _("не подключено")
            if on > .5:
                p.text(words, ox, oy + size * .5 + 5, max(12.5, r * .078), fade(ink, .85 if ready else .7), 600, .5, width=r * 1.05)

    def _look(self, p, x, y, r, t, ink, w, h):
        """Окно программы в выбранной теме, над ним солнце или луна."""
        day = self.day
        for up, sun in ((day, True), (1 - day, False)):  # одно всходит, другое заходит
            if up < .02:
                continue
            a = math.pi * (1.0 - .32 * up if sun else .32 * up)
            sx, sy, size = x + math.cos(a) * r * 1.0, y - r * .55 - math.sin(a) * r * .62, r * .15
            tint = rgba("#ffb627") if sun else rgba("#c9d4ff")
            p.glow(sx, sy, size * 3.2, fade(tint, .55 * up))
            p.dot(sx, sy, size, fade(tint, up))
            if not sun:
                for dx, dy, q in ((-.3, -.2, .2), (.25, .28, .26), (.3, -.35, .13)):
                    p.dot(sx + dx * size, sy + dy * size, size * q, rgba("#8f9ed8", .75 * up))
        wx, wy, ww, wh = x - r * .95, y - r * .8 + r * .05, r * 1.9, r * 1.45
        paper, side = mix(rgba("#1d1830"), rgba("#ffffff"), day), mix(rgba("#2a2342"), rgba("#efeaf9"), day)
        line = mix(rgba("#ffffff"), rgba("#2a2140"), day)
        p.shadow(wx, wy, ww, wh, r * .1, rgba("#000000", .45 - .25 * day), r * .08, r * .3)
        p.box(wx, wy, ww, wh, paper, r * .1)
        p.snap.push_clip(rect(wx, wy, r * .5, wh))
        p.box(wx, wy, r * .7, wh, side, r * .1)
        p.snap.pop()
        for i, name in enumerate(self.all):
            row = sum(self.on[n] for n in self.all[:i])
            if row >= 6.5:
                break
            p.box(x - r * .7, y - r * .425 + r * .15 * row, r * (.13 + .035 * (i * 5 % 3)), r * .045, fade(line, .4 * self.on[self.all[i]]), r * .02)
        for i in range(3):
            p.dot(wx + ww - r * (.1 + .1 * i), wy + r * .1, r * .028, fade(line, .35))
        hx, hy, hw, hh = wx + r * .58, wy + r * .2, ww - r * .68, r * .52
        p.gradient(hx, hy, hw, hh, [(0, rgba("#7c5cff")), (.55, rgba("#ff4f81")), (1, rgba("#ff9f1c"))], r * .07)
        for i in range(19):
            tall = hh * (.14 + .46 * abs(math.sin(i * .7 + t * 2.2) * math.cos(i * .33 - t * 1.1)))
            p.box(hx + hw * (.06 + .047 * i), hy + hh * .86 - tall, hw * .027, tall, rgba("#ffffff", .85), hw * .013)
        for i, name in enumerate(("video", "tv", "podcasts", "books", "net", "radio")):
            cw, ch = (hw - r * .12) / 3, r * .26
            cx, cy = hx + (i % 3) * (cw + r * .06), hy + hh + r * .08 + (i // 3) * (ch + r * .06)
            one, two = (rgba(c) for c in INKS[name])
            p.gradient(cx, cy, cw, ch, [(0, fade(two, .9)), (1, one)], r * .045, True)
            p.gradient(cx + cw * (((t * .22 + i * .17) % 1.6) * 1.6 - .8), cy, cw * .5, ch, [(0, rgba("#ffffff", 0)), (.5, rgba("#ffffff", .12)), (1, rgba("#ffffff", 0))]) if 0 < ((t * .22 + i * .17) % 1.6) * 1.6 - .8 < .5 else None

    def _done(self, p, x, y, r, t, ink, w, h):
        """Кольцо замыкается, внутри галочка, вокруг расходятся искры."""
        whole = self.f if self.dst == DONE else 1 - self.f
        whole = 1 if self.src == self.dst else smooth(whole * 1.5 - .5)
        p.glow(x, y, r * .95, rgba("#12b886", .4))
        steps = 40
        p.ring(x, y, r * .6, r * .07, [(i / steps * whole, min(whole, (i + 1.25) / steps * whole), hue(i / steps + t * .04)) for i in range(steps)] if whole > .02 else [])
        for i in range(26):
            go = (t * .22 + i * .6180339) % 1
            a = i * 2.39996
            p.dot(x + math.cos(a) * r * (.68 + go * .7), y + math.sin(a) * r * (.68 + go * .7), r * .02 * (1 - go) + .6, fade(hue(i / 26), (1 - go) * .9 * whole))
        q = r * .3
        p.path([(x - q * .85, y + q * .05), (x - q * .22, y + q * .66), (x + q * .92, y - q * .62)], fade(rgba("#12b886"), whole), r * .1)


class Steps(Canvas):
    """Точки страниц: открытая вытянута в полоску. Нажатие открывает страницу."""
    __gtype_name__ = "MxSteps"

    def __init__(self, scene, n, turn):
        super().__init__(n * 20 + 22, 26, valign=Gtk.Align.CENTER)
        self.scene, self.n = scene, n
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _c, x, _y: turn(min(n - 1, max(0, int((x - 6) / 20)))))
        self.add_controller(click)
        self.connect("map", lambda *_a: self.animate(moving()))
        self.connect("unmap", lambda *_a: self.animate(False))

    def step(self):
        return True

    def draw(self, p, w, h):
        s = self.scene
        at = s.src + (s.dst - s.src) * s.f
        x = 6
        for i in range(self.n):
            near = max(0, 1 - abs(i - at))
            long = 8 + 16 * near
            p.box(x, h / 2 - 4, long, 8, mix(fade(self.ink, .28), self.accent, near), 4)
            x += long + 10
