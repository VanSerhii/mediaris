"""Главная: живые часы суток, разделы с мини-графиками, эфир, неделя. Все цифры - из вашей медиатеки и истории."""
import datetime
import math
import time

from gi.repository import Adw, Gdk, GLib, Gsk, Gtk

from .art import TINTS, Canvas, Paint, dark, fade, mix, moving, plate, point, rect, rgba, rounded, surface, thrift
from . import base
from .base import _, clock, hhmm, initials, number, plural, span
from .ui import Card, Page, box, clamp, clear, context, icon_button, label, pill, scrolled, section, shelf
from .visuals import Donut, Week

KINDS = ("music", "video", "tv", "radio", "podcast", "book")
OWNER = {"air": "tv", "podcasts": "podcasts", "books": "books", "lampa": "lampa", "net": "net", "recent": "music", "albums": "music", "films": "video", "radio": "radio"}  # чей это раздел


PARTS = ("tiles", "air", "going", "books", "podcasts", "later", "lampa", "net", "recent", "week", "albums", "films", "radio")
FORGET = ("going", "books", "podcasts", "recent", "air", "radio", "week")


def titles():
    return {"tiles": _("Плитки разделов"), "air": _("Сейчас в эфире"), "going": _("Продолжить просмотр"), "recent": _("Недавно слушали"),
            "week": _("Ваша неделя"), "albums": _("Новое в музыке"), "films": _("Новое в видео"), "radio": _("Радио"),
            "net": _("Новое на ваших серверах"), "lampa": _("Фильмы из Lampa"), "later": _("Буду смотреть"), "podcasts": _("Подкасты"), "books": _("Аудиокниги")}


def forgets():
    """Что именно сотрётся, простыми словами."""
    return {"going": _("Места, на которых вы остановились в фильмах и сериалах, будут забыты."),
            "books": _("Места в книгах и отметки о прослушанном будут забыты. Закладки останутся."),
            "podcasts": _("Места, на которых вы остановились в подкастах, будут забыты. Подписки останутся."),
            "recent": _("Список недавно игравших альбомов станет пустым."), "air": _("Список недавних каналов станет пустым."),
            "radio": _("Станции, которые вы слушали, исчезнут с главной. Любимые останутся."),
            "week": _("Графики недели и часы суток начнутся с нуля.")}


def names():
    return {"music": _("Музыка"), "video": _("Видео"), "tv": _("ТВ"), "radio": _("Радио"), "podcast": _("Подкасты"), "book": _("Аудиокниги")}


class Lively(Canvas):
    """Рисунок, который плавно вырастает при появлении."""
    __gtype_name__ = "MxLively"

    def __init__(self, width=0, height=0, delay=0, length=1100, **kw):
        super().__init__(width, height, **kw)
        self.grow, self.delay, self.length = 1.0, delay, length
        self.hover = 0.0
        self._up = self._lift = None

    def appear(self):
        if not moving():
            return
        self.grow = 0.0
        self.queue_draw()
        GLib.timeout_add(self.delay, self._go)

    def _go(self):
        self._up = Adw.TimedAnimation.new(self, 0, 1, self.length, Adw.CallbackAnimationTarget.new(self._set))
        self._up.set_easing(Adw.Easing.EASE_OUT_QUART)
        self._up.play()
        return False

    def _set(self, value):
        self.grow = value
        self.queue_draw()

    def clickable(self, action, tip=""):
        """Щелчок, клавиша и плавная подсветка под указателем."""
        self.set_focusable(True)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        self.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        if tip:
            self.update_property([Gtk.AccessibleProperty.LABEL], [tip])
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: action())
        self.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space)
                     and (action() or True))
        self.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_a: self._glow(1))
        motion.connect("leave", lambda *_a: self._glow(0))
        self.add_controller(motion)

    def _glow(self, goal):
        def flow(v):
            self.hover = v
            self.queue_draw()
        self._lift = Adw.TimedAnimation.new(self, self.hover, goal, 220, Adw.CallbackAnimationTarget.new(flow))
        self._lift.play()


class DayClock(Lively):
    """Сутки кругом: цветные дуги - когда и что вы включали сегодня, стрелка - сейчас."""
    __gtype_name__ = "MxDayClock"

    def __init__(self):
        super().__init__(236, 236, 150, 1500, valign=Gtk.Align.CENTER)
        self.parts = []
        self.busy = self.seen = self.node = None

    def set_day(self, rows, busy):
        day = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        self.parts = [(max(0, (r.ts - r.seconds - day) / 86400), min(1, (r.ts - day) / 86400), r.kind) for r in rows if r.ts > day]
        self.busy, self.seen = busy, None
        self.queue_draw()

    def draw(self, paint, w, h):
        """Циферблат меняется раз в минуту, поэтому готовый рисунок хранится, а каждый кадр двигается только точка."""
        ink, t = self.ink, time.localtime()
        now = (t.tm_hour * 60 + t.tm_min) / 1440
        cx, cy, r = w / 2, h / 2, min(w, h) / 2 - 20
        seen = (w, h, now, self.grow, ink.to_string())
        if seen != self.seen:
            snap = Gtk.Snapshot()
            self.face(Paint(self, snap), ink, now, t, cx, cy, r)
            self.seen, self.node = seen, snap.to_node()
        if self.node:
            paint.snap.append_node(self.node)
        a = (now * self.grow - .25) * 2 * math.pi
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        beat = .5 + .5 * math.sin(time.monotonic() * 2.4)
        color = rgba(TINTS[self.busy][1]) if self.busy else self.accent
        paint.dot(x, y, 12 + 4 * beat, fade(color, .3))
        paint.dot(x, y, 8, rgba("#ffffff"))
        paint.dot(x, y, 5, color)

    def face(self, paint, ink, now, t, cx, cy, r):
        paint.arc(cx, cy, r, 0, 1, fade(ink, .08), 15)
        paint.arc(cx, cy, r, 0, now * self.grow, fade(ink, .1), 15)
        for kind in KINDS:
            mine = [(a, min(max(b, a + .004), self.grow), rgba(TINTS[kind][0])) for a, b, k in self.parts if k == kind and a < self.grow]
            paint.ring(cx, cy, r, 15, mine)
        snap = paint.snap
        snap.save()
        snap.translate(point(cx, cy))
        for hour in range(24):
            whole = hour % 6 == 0
            snap.append_color(fade(ink, .55 if whole else .22), rect(-.75, -r + 13, 1.5, 9 if whole else 5))
            snap.rotate(15)
        snap.restore()
        for hour in (0, 6, 12, 18):
            a = (hour / 24 - .25) * 2 * math.pi
            paint.text(str(hour), cx + (r - 34) * math.cos(a), cy + (r - 34) * math.sin(a) - 8, 11, fade(ink, .5), 600, .5)
        paint.text(time.strftime("%H:%M", t), cx, cy - 25, 34, ink, 300, .5)
        paint.text(_("сегодня"), cx, cy + 15, 11.5, fade(ink, .55), 500, .5)


class Hero(Gtk.Grid):
    """Верх главной: плывущий свет, приветствие и часы суток. Если играет музыка - её спектр."""

    def __init__(self, app):
        super().__init__(css_classes=["mx-hero"], overflow=Gtk.Overflow.HIDDEN)
        self.app = app
        self.sky = Sky(app)
        self.sky.set_vexpand(True)
        self.attach(self.sky, 0, 0, 1, 1)  # оба слоя в одной клетке: свет снизу, слова сверху
        self.hello, self.line, self.date = label("", "mx-hello"), label("", "mx-herotext", wrap=True), label("", "mx-herodate")
        self.buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=12)
        self.totals = Adw.WrapBox(child_spacing=18, line_spacing=6, margin_top=4)
        words = box(self.date, self.hello, self.line, self.totals, self.buttons, vertical=True, spacing=6, hexpand=True,
                    valign=Gtk.Align.CENTER)
        self.clock = DayClock()
        row = box(words, self.clock, spacing=20, margin_start=32, margin_end=26, margin_top=18, margin_bottom=18)
        self.attach(row, 0, 0, 1, 1)

    def fill(self, rows, today):
        app, db, w = self.app, self.app.db, self.app.window
        hour = time.localtime().tm_hour
        self.hello.set_label(_("Доброй ночи") if hour < 5 else _("Доброе утро") if hour < 12 else _("Добрый день") if hour < 18
                             else _("Добрый вечер"))
        t = datetime.date.today()
        months = [_("января"), _("февраля"), _("марта"), _("апреля"), _("мая"), _("июня"), _("июля"), _("августа"), _("сентября"),
                  _("октября"), _("ноября"), _("декабря")]
        week = [_("понедельник"), _("вторник"), _("среда"), _("четверг"), _("пятница"), _("суббота"), _("воскресенье")]
        self.date.set_label(base.long_date(t, months, week))
        whole = sum(today.values())
        self.line.set_label(f"{_('Сегодня с вами')} {span(whole)}" if whole > 60 else _("Включите что-нибудь, и круг справа начнёт заполняться"))
        clear(self.totals)
        for kind in KINDS:
            if today.get(kind, 0) > 60:
                self.totals.append(box(Gtk.Image(icon_name="media-record-symbolic", pixel_size=11, css_classes=[f"mx-ink-{kind}"]),
                                       label(f"{names()[kind]} {span(today[kind])}", "mx-herotext"), spacing=6))
        clear(self.buttons)
        p = app.player
        if p.current:
            self.buttons.append(pill(_("Развернуть"), w.expand, "suggested-action", icon="go-up-symbolic"))
        else:
            last = db.one("SELECT * FROM videos WHERE position>30 AND watched=0 ORDER BY last DESC LIMIT 1")
            channel = db.one("SELECT * FROM channels WHERE last>0 AND kind='live' ORDER BY last DESC LIMIT 1")
            if last and (not channel or last.last > channel.last):
                self.buttons.append(pill(f"{_('Досмотреть')}: {(last.show or last.title)[:28]}", lambda: w.play_video(last), "suggested-action",
                                         icon="media-playback-start-symbolic"))
            elif channel:
                self.buttons.append(pill(f"{_('Включить')} {channel.name[:28]}", lambda: w.play_channels([channel], 0), "suggested-action",
                                         icon="media-playback-start-symbolic"))
        if db.value("SELECT 1 FROM tracks LIMIT 1"):
            from .pages import surprise
            button = pill(_("Случайная песня"), lambda: surprise(app), icon="media-playlist-shuffle-symbolic")
            button.set_tooltip_text(_("Включить любую песню из вашей музыки, а следом похожие на неё"))
            self.buttons.append(button)
        self.buttons.append(pill(_("Что посмотреть?"), w.show_advice, icon="starred-symbolic"))
        if not app.settings["home_find"]:
            self.buttons.append(pill(_("Найти"), w.show_search, icon="system-search-symbolic"))
        kinds = {"track": "music", "station": "radio", "channel": "tv", "archive": "tv", "episode": "podcast"}
        self.clock.set_day(rows, ("book" if p.current.extra.get("book") else kinds.get(p.current.kind, "video")) if p.current and not p.paused else None)


class Sky(Canvas):
    """Плывущие пятна света; при музыке внизу играет её настоящий спектр."""
    __gtype_name__ = "MxSky"

    def __init__(self, app):
        super().__init__(200, 250, hexpand=True)
        self.app, self.timer, self.pace, self.minute = app, 0, 66, 0
        self.set_can_target(False)
        self.connect("map", lambda *_a: self._run(True))
        self.connect("unmap", lambda *_a: self._run(False))

    def _run(self, on):
        if on and not self.timer:
            self.pace = 66
            self.timer = GLib.timeout_add(66, self._beat)
        elif not on and self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _beat(self):
        """Движется - 15 кадров в секунду, спит - проверка раз в секунду и перерисовка раз в минуту."""
        w, low = self.app.window, thrift()
        hidden = not w or w.stage_full or w.now_open or w.mini or not w.is_active() or not moving()
        playing = self.app.player.current is not None and not self.app.player.paused
        still = not self.app.settings["home_motion"] or low or time.monotonic() - w.touched > 40 if w else True
        fast = not hidden and not (still and not playing)
        minute = int(time.time() // 60)
        if fast or not hidden and minute != self.minute:
            self.minute = minute
            self.queue_draw()
            clock = getattr(self.get_parent(), "clock", None)
            if clock:
                clock.queue_draw()
        pace = (250 if low else 66) if fast else 1000
        if pace != self.pace:  # будильник заводится заново, только когда меняется темп
            self.pace = pace
            self.timer = GLib.timeout_add(pace, self._beat)
            return False
        return True

    def draw(self, paint, w, h):
        t = (time.monotonic() if self.app.settings["home_motion"] else 40) * .16
        k = .62 if dark() else .5
        paint.box(0, 0, w, h, rgba("#17142b") if dark() else rgba("#efeafd"))
        for i, kind in enumerate(KINDS[:4]):
            a, b = TINTS[kind]
            x = w * (.12 + .27 * i + .07 * math.sin(t * (1 + .3 * i) + i * 2))
            y = h * (.45 + .5 * math.sin(t * (.8 + .22 * i) + i * 1.7))
            paint.glow(x, y, h * (1.05 + .18 * math.sin(t * 1.3 + i)), fade(mix(rgba(a), rgba(b), .5 + .5 * math.sin(t + i)), k))
        win = self.app.window
        visual = win.now.visual if win else None
        now, playing = win.play_clock() if win else (0, False)
        if playing and visual is not None and visual.bands is not None and len(visual.bands):
            level = visual.bands[min(len(visual.bands) - 1, max(0, int(now * 30)))] / 255
            step = w / len(level)
            for i, v in enumerate(level):
                tall = float(v) ** 1.5 * h * .55
                paint.gradient(i * step + 1, h - tall, step - 2, tall, [(0, rgba("#ffffff", .3)), (1, rgba("#ffffff", .05))], down=True)


class Tile(Lively):
    """Раздел: число набегает, рядом маленький график из ваших данных."""
    __gtype_name__ = "MxTile"

    def __init__(self, kind, icon, delay):
        super().__init__(200, 148, delay, 1300, hexpand=True)
        self.kind, self.icon = kind, icon
        self.count, self.word, self.note, self.data = 0, "", "", []

    def put(self, count, word, note, data):
        self.count, self.word, self.note, self.data = count, word, note, data
        self.queue_draw()

    def draw(self, paint, w, h):
        a, b = (rgba(c) for c in TINTS[self.kind])
        lift = 3 * self.hover
        paint.shadow(0, 0, w, h, 20, fade(a, .25 + .3 * self.hover), 4, 14 + 10 * self.hover)
        snap = paint.snap
        snap.push_rounded_clip(rounded(0, 0, w, h, 20))
        paint.snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w, h), _stops(a, b))
        paint.glow(w * .95, h * -.05, h * (.9 + .25 * self.hover), rgba("#ffffff", .22))
        white = rgba("#ffffff")
        getattr(self, "_" + self.kind)(paint, w, h, white)
        paint.icon(self.icon, 18, 18 - lift, 24, white)
        paint.text(names()[self.kind], 52, 19 - lift, 15, white, 700)
        shown = round(self.count * self.grow)
        nw, _nh = paint.text(number(shown), 18, 52 - lift, 38, white, 300)
        paint.text(self.word, 24 + nw, 74 - lift, 13, fade(white, .85), 500)
        paint.text(self.note, 18, h - 30, 12.5, fade(white, .85), 500, width=w - 36)
        snap.pop()

    def _music(self, paint, w, h, white):
        """Жанры: столбики по числу песен."""
        top = max([n for _g, n in self.data] or [1])
        for i, (_g, n) in enumerate(self.data[:7]):
            tall = 62 * n / top * self.grow
            paint.box(w - 24 - i * 15, h - 44 - tall, 10, tall, fade(white, .85 - .09 * i), 4)

    def _video(self, paint, w, h, white):
        """Доля просмотренного."""
        part = self.data[0] if self.data else 0
        paint.arc(w - 54, h - 82, 30, 0, 1, fade(white, .25), 9)
        paint.arc(w - 54, h - 82, 30, 0, part * self.grow, white, 9)
        paint.text(f"{round(part * 100 * self.grow)}%", w - 54, h - 91, 13, white, 700, .5)

    def _tv(self, paint, w, h, white):
        """Самые большие группы каналов."""
        top = max([n for _g, n in self.data] or [1])
        for i, (_g, n) in enumerate(self.data[:5]):
            wide = 78 * n / top * self.grow
            paint.box(w - 22 - wide, 40 + i * 14, wide, 8, fade(white, .9 - .13 * i), 4)

    def _radio(self, paint, w, h, white):
        """Волны расходятся от антенны, быстрее - под указателем."""
        t = (time.monotonic() * .5) % 1 if self.hover else .35
        for i in range(4):
            part = ((i + t) / 4) * self.grow
            paint.arc(w - 40, h - 60, 8 + 58 * part, .07, .43, fade(white, .8 * (1 - part)), 4)
            paint.arc(w - 40, h - 60, 8 + 58 * part, .57, .93, fade(white, .8 * (1 - part)), 4)
        paint.dot(w - 40, h - 60, 6, white)


def _stops(a, b):
    out = []
    for offset, color in ((0, a), (1, b)):
        s = Gsk.ColorStop()
        s.offset, s.color = offset, color
        out.append(s)
    return out


class AirCard(Lively):
    """Передача в эфире: логотип в кольце времени, сколько осталось и что дальше."""
    __gtype_name__ = "MxAirCard"

    def __init__(self, app, row, now, after, delay):
        super().__init__(286, 104, delay, 900)
        self.app, self.row, self.now, self.after = app, row, now, after
        self.logo = app.images.get(row.logo, self._ready) if row.logo else None
        self.set_tooltip_text((now.descr or now.title)[:300] if now else row.name)

    def _ready(self, texture):
        self.logo = texture
        self.queue_draw()

    def draw(self, paint, w, h):
        ink, accent = self.ink, rgba(TINTS["tv"][0])
        paint.box(0, 0, w, h, surface(ink, .06 + .06 * self.hover), 18)
        cx, cy, r = 52, h / 2, 37
        stamp, p = time.time(), self.now
        part = min(1, max(0, (stamp - p.start) / max(1, p.stop - p.start))) if p else 0
        paint.arc(cx, cy, r, 0, 1, fade(ink, .1), 5)
        paint.arc(cx, cy, r, 0, part * self.grow, accent, 5)
        if self.logo:
            tw, th = self.logo.get_width(), self.logo.get_height()
            k = min(46 / tw, 36 / th, 52 / math.hypot(tw, th))
            top, low = plate(self.row.name, self.app.images.tones.get(self.row.logo))
            paint.gradient(cx - 31, cy - 31, 62, 62, [(0, top), (1, low)], 31, True)
            paint.snap.append_scaled_texture(self.logo, Gsk.ScalingFilter.TRILINEAR,
                                             rect(cx - tw * k / 2, cy - th * k / 2, tw * k, th * k))
        else:
            paint.text(initials(self.row.name), cx, cy - 13, 19, fade(ink, .7), 700, .5)
        room = w - 116
        paint.text(p.title if p else self.row.name, 102, 14, 14.5, ink, 700, width=room)
        paint.text(self.row.name if p else self.row.grp or "", 102, 36, 12, fade(ink, .6), width=room)
        if p:
            left = max(0, p.stop - stamp)
            text = f"{_('ещё')} {span(left)}" if left >= 60 else _("заканчивается")
            paint.text(text, 102, 55, 12, accent if dark() else mix(accent, rgba("#000000"), .35), 700, width=room)
        if self.after:
            paint.text(f"{hhmm(self.after.start)}  {self.after.title}", 102, 74, 12, fade(ink, .55), width=room)


class Heat(Lively):
    """Когда вы слушаете и смотрите: дни недели и часы."""
    __gtype_name__ = "MxHeat"

    def __init__(self):
        super().__init__(330, 196, 200, 1200, hexpand=True)
        self.cells = {}

    def set_rows(self, rows):
        cells = {}
        for r in rows:
            at, left = r.ts - r.seconds, r.seconds
            while left > 0:  # длинный фильм раскладываем по часам
                t = time.localtime(at)
                step = min(left, 3600 - t.tm_min * 60 - t.tm_sec)
                cells[(t.tm_wday, t.tm_hour)] = cells.get((t.tm_wday, t.tm_hour), 0) + step
                at, left = at + step, left - step
        self.cells = cells
        self.queue_draw()

    def draw(self, paint, w, h):
        ink, top = self.ink, max([*self.cells.values(), 1800])
        days = [_("Пн"), _("Вт"), _("Ср"), _("Чт"), _("Пт"), _("Сб"), _("Вс")]
        left, head = 30, 18
        cw, ch = (w - left) / 24, (h - head) / 7
        cold, hot, peak = rgba("#7c5cff"), rgba("#ff4f81"), rgba("#ffb02e")
        for hour in range(0, 24, 3):
            paint.text(str(hour), left + hour * cw + cw / 2, 0, 10, fade(ink, .5), align=.5)
        for d in range(7):
            paint.text(days[d], 0, head + d * ch + ch / 2 - 8, 11, fade(ink, .6))
            for hour in range(24):
                rise = min(1, max(0, self.grow * 2 - (hour + d) / 30))  # волной слева направо
                v = (self.cells.get((d, hour), 0) / top) ** .6
                color = fade(ink, .06) if v <= 0 else mix(cold, hot, v * 2) if v < .5 else mix(hot, peak, v * 2 - 1)
                pad = 1.5 + (1 - rise) * min(cw, ch) * .4
                paint.box(left + hour * cw + pad, head + d * ch + pad, cw - 2 * pad, ch - 2 * pad, fade(color, rise * (.35 + .65 * v) if v else rise), 4)


class Top(Lively):
    """Чаще всего на неделе: полосы растут от обложек."""
    __gtype_name__ = "MxTop"

    def __init__(self, app, rows):
        super().__init__(260, 30 * max(1, len(rows)), 250, 1200, hexpand=True)
        self.app, self.rows = app, rows
        self.art = [app.images.get(r[2], lambda _t: self._again()) if r[2] else None for r in rows]

    def _again(self):
        self.art = [self.app.images.get(r[2], lambda _t: None) if r[2] else None for r in self.rows]
        self.queue_draw()

    def draw(self, paint, w, h):
        top, ink = max([r[1] for r in self.rows] or [1]), self.ink
        for i, (name, seconds, _c, kind) in enumerate(self.rows):
            y = i * 30
            a, b = (rgba(c) for c in TINTS[kind])
            if self.art[i]:
                paint.snap.push_rounded_clip(rounded(0, y + 2, 26, 26, 7))
                paint.snap.append_scaled_texture(self.art[i], Gsk.ScalingFilter.TRILINEAR, rect(0, y + 2, 26, 26))
                paint.snap.pop()
            else:
                paint.box(0, y + 2, 26, 26, fade(a, .3), 7)
                paint.text(initials(name)[:1], 13, y + 6, 12, a, 700, .5)
            paint.text(name, 36, y + 1, 12.5, ink, 600, width=w - 110)
            paint.text(span(seconds), w, y + 1, 11.5, fade(ink, .6), align=1)
            paint.box(36, y + 20, w - 36, 5, fade(ink, .07), 3)
            paint.gradient(36, y + 20, (w - 36) * seconds / top * self.grow, 5, [(0, a), (1, b)], 3)


class Home(Page):
    def __init__(self, app):
        self.columns, self.tiles = 4, None
        super().__init__(app, _("Главная"), "home")
        self.body = box(vertical=True)
        from .assist import HomeFind
        self.find = Adw.Clamp(child=HomeFind(app), maximum_size=980, tightening_threshold=700, margin_bottom=16, visible=app.settings["home_find"])
        self.scroll = scrolled(clamp(box(self.find, self.body, vertical=True), 1560))
        self.put(self.scroll)
        self.fresh = True
        self.hero = None
        self.connect("map", lambda *_a: self.refresh(True))
        from . import later
        later.watchers.append(lambda: self.get_mapped() and self.keep())
        self.minute = GLib.timeout_add_seconds(30, self._minute)

    def _minute(self):
        """Кольца эфира двигаются сами; когда передача кончилась, карточки обновляются."""
        if self.get_mapped() and self.app.window.is_active():
            if any(c.now and c.now.stop < time.time() for c in getattr(self, "air", [])):
                self.refresh()
            for c in getattr(self, "air", []):
                c.queue_draw()
        return True

    def _add(self, child, animate):
        if animate and moving():
            child.add_css_class("mx-in")
            child.add_css_class(f"mx-in{min(7, self.count)}")
            self.count += 1
        self.body.append(child)

    def refresh(self, animate=False):
        app, db, w = self.app, self.app.db, self.app.window
        if not w:
            return
        self.find.set_visible(app.settings["home_find"])
        clear(self.body)
        self.count = 0
        tracks, videos = db.value("SELECT count(*) FROM tracks"), db.value("SELECT count(*) FROM videos")
        channels = db.value("SELECT count(*) FROM channels WHERE kind='live'")
        today = datetime.date.today()
        start = time.mktime((today - datetime.timedelta(days=6)).timetuple())
        rows = db.all("SELECT ts, kind, ref, title, extra, seconds FROM history WHERE ts>=? ORDER BY ts", start)
        midnight, day = time.mktime(today.timetuple()), {}
        for r in rows:
            if r.ts >= midnight:
                day[r.kind] = day.get(r.kind, 0) + r.seconds
        self.hero = Hero(app)
        self.hero.fill(rows, day)
        self._add(self.hero, animate)
        lively = [self.hero.clock]

        self.week_rows, self.sums = rows, (tracks, videos, channels)
        shown = []
        for name in self.order():
            if name not in app.settings["home_hidden"] and (name not in OWNER or base.shows(app.settings, OWNER[name])):
                part = getattr(self, "_make_" + name)(lively)
                if part:
                    shown.append(name)
                    self._add(part, animate)
        self.shown = shown
        self._add(pill(_("Настроить главную"), self.tune, "flat", icon="emblem-system-symbolic"), False)
        self.body.get_last_child().set_halign(Gtk.Align.CENTER)
        self.body.get_last_child().set_margin_top(26)
        if animate:
            for item in lively:
                item.appear()

    # ---- разделы: порядок, скрытие, история --------------------------------------
    def order(self):
        """Порядок из настроек; разделы, о которых они не знают, встают на свои обычные места."""
        saved = [n for n in self.app.settings["home_order"] if n in PARTS and (n != "lampa" or base.lampa())]
        for i, name in enumerate(PARTS):
            if name not in saved and (name != "lampa" or base.lampa()):
                saved.insert(i, name)
        return saved

    def shift(self, name, step):
        """Выше или ниже соседа, которого видно на экране."""
        order, shown = self.order(), self.shown
        spot = shown.index(name) + step
        if 0 <= spot < len(shown):
            order.remove(name)
            order.insert(order.index(shown[spot]) + (step > 0), name)
            self.app.settings.put("home_order", order)
            self.keep(name)

    def keep(self, name=""):
        """Перерисовать, оставив экран на месте; раздел name - подвести под глаза."""
        area = self.scroll.get_vadjustment()
        spot = area.get_value()
        self.refresh()

        def back():
            goal = spot
            if name in getattr(self, "shown", []):
                child = self.body.get_first_child()
                for _i in range(self.shown.index(name) + 1):
                    child = child.get_next_sibling()
                ok, r = child.compute_bounds(self.body)
                if ok and not spot <= r.get_y() <= spot + area.get_page_size() * .6:
                    goal = r.get_y() - area.get_page_size() * .25
            area.set_value(max(0, min(goal, area.get_upper() - area.get_page_size())))
            return False
        GLib.timeout_add(40, back)

    def hide(self, name):
        s = self.app.settings
        s.put("home_hidden", [*s["home_hidden"], name])
        self.keep()
        self.app.toast(f"{_('Раздел скрыт')}: {titles()[name]}", _("Вернуть"),
                       lambda: (s.put("home_hidden", [n for n in s["home_hidden"] if n != name]), self.keep(name)))

    def part_menu(self, name):
        spot = self.shown.index(name)
        rows = []
        if spot:
            rows.append(("go-up-symbolic", _("Поднять выше"), lambda: self.shift(name, -1)))
        if spot + 1 < len(self.shown):
            rows.append(("go-down-symbolic", _("Опустить ниже"), lambda: self.shift(name, 1)))
        rows += [("view-conceal-symbolic", _("Скрыть раздел"), lambda: self.hide(name)),
                 ("emblem-system-symbolic", _("Настроить главную"), self.tune)]
        if name in FORGET and self.has_history(name):
            rows += [None, ("user-trash-symbolic", _("Очистить историю…"), lambda: self.forget(name))]
        return rows

    def has_history(self, name):
        return bool(self.app.db.value({
            "going": "SELECT 1 FROM videos WHERE position>0 OR watched=1 AND last>0 UNION SELECT 1 FROM resume UNION SELECT 1 FROM remote UNION SELECT 1 FROM lampa WHERE position>0 LIMIT 1",
            "podcasts": "SELECT 1 FROM episodes WHERE position>0 AND kind!='book' LIMIT 1", "books": "SELECT 1 FROM episodes WHERE kind='book' AND (position>0 OR done=1) LIMIT 1", "recent": "SELECT 1 FROM tracks WHERE last>0 LIMIT 1", "air": "SELECT 1 FROM channels WHERE last>0 AND kind='live' LIMIT 1",
            "radio": "SELECT 1 FROM stations WHERE last>0 OR plays>0 LIMIT 1", "week": "SELECT 1 FROM history LIMIT 1"}[name]))

    def forget(self, *names, after=None):
        """Очистка с вопросом: вернуть историю потом нельзя."""
        d = Adw.AlertDialog(heading=_("Очистить историю?"), body="\n".join(forgets()[n] for n in names) + "\n\n"
                            + _("Файлы, любимое, плейлисты и подборки останутся."))
        d.add_response("no", _("Отмена"))
        d.add_response("yes", _("Очистить"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_close_response("no")

        def answer(_d, what):
            if what == "yes":
                for n in names:
                    self.app.db.forget(n)
                if "going" in names:  # вкусы посчитаны по этой же истории
                    self.app.db.run("DELETE FROM taste WHERE ref NOT LIKE 'no:%'")
                self.keep()
                self.app.toast(_("История очищена"))
                if after:
                    after()
        d.connect("response", answer)
        d.present(self.app.window)

    def drop(self, text, table, column, where, *args):
        """Убирает одну карточку: стирает отметку времени или места, с возможностью вернуть."""
        db = self.app.db
        old = db.all(f"SELECT id, {column} v FROM {table} WHERE {where}", *args)
        db.run(f"UPDATE {table} SET {column}=0 WHERE {where}", *args)
        self.keep()

        def back():
            db.con.executemany(f"UPDATE {table} SET {column}=? WHERE id=?", [(r["v"], r["id"]) for r in old])
            self.keep()
            self.app.window.refresh_page()
        self.app.toast(text, _("Вернуть"), back)

    def fit(self, width):
        """Четыре плитки в ряд или две по две - без одинокой последней."""
        columns = 4 if width >= 940 else 2
        if columns != self.columns:
            self.columns = columns
            if self.tiles:
                self._tile_columns()

    def _tile_columns(self):
        n = self._across()
        self.tiles.set_max_children_per_line(max(n, self.tiles.get_min_children_per_line()))
        self.tiles.set_min_children_per_line(n)
        self.tiles.set_max_children_per_line(n)

    def _across(self):
        """Сколько плиток в ряд, если часть разделов скрыта."""
        return self.columns if self.tiled == 4 else self.tiled if self.columns == 4 else 2 if self.tiled == 2 else 1

    def tune(self):
        TuneDialog(self).present(self.app.window)

    def _part(self, name, content, action=None, title=""):
        return section(title or titles()[name], content, action, menu=lambda: self.part_menu(name))

    def _make_tiles(self, lively):
        w, (tracks, videos, channels) = self.app.window, self.sums
        kinds = [k for k in (("music", "mx-music-symbolic"), ("video", "mx-film-symbolic"), ("tv", "mx-tv-symbolic"), ("radio", "mx-radio-symbolic")) if base.shows(self.app.settings, k[0])]
        self.tiled = len(kinds)
        if not kinds:
            self.tiles = None
            return None
        tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=self._across(), min_children_per_line=self._across(),
                            homogeneous=True, column_spacing=14, row_spacing=14, margin_top=16)
        for i, (kind, icon) in enumerate(kinds):
            tile = Tile(kind, icon, 250 + i * 110)
            self._tile(tile, tracks, videos, channels)
            action = {"music": lambda: w.go("music") if tracks else w.add_folder("music_dirs"),
                      "video": lambda: w.go("video") if videos else w.add_folder("video_dirs"),
                      "tv": lambda: w.go("tv") if channels else w.edit_source(), "radio": lambda: w.go("radio")}[kind]
            tile.clickable(action, names()[kind])
            context(tile, lambda: self.part_menu("tiles"))
            tiles.append(Gtk.FlowBoxChild(child=tile, focusable=False))
            lively.append(tile)
        self.tiles = tiles
        return tiles

    def _make_air(self, lively):
        self.air = self._air()
        if not self.air:
            return None
        cards = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=5, min_children_per_line=1, homogeneous=True,
                            column_spacing=12, row_spacing=12, margin_top=4)
        for card in self.air:
            card.set_hexpand(True)
            cards.append(Gtk.FlowBoxChild(child=card, focusable=False))
        lively += self.air
        return self._part("air", cards, (_("Вся программа"), self._guide), self.air_title)

    def _make_going(self, _lively):
        db = self.app.db
        going = db.all("SELECT * FROM videos WHERE position > 30 AND watched=0 ORDER BY last DESC LIMIT 12")
        for show in db.all("SELECT show, max(season*1000+episode) at, max(last) last FROM videos WHERE show!='' AND watched=1 AND last>0 "
                           "GROUP BY show ORDER BY last DESC LIMIT 8"):  # у сериалов показываем следующую серию
            after = db.one("SELECT * FROM videos WHERE show=? AND season*1000+episode>? AND watched=0 AND position<=30 "
                           "ORDER BY season, episode LIMIT 1", show["show"], show.at)
            if after:
                going.append(after)
        cards = [(r.last or 0, r, False) for r in going] + [(r["last"], r, True) for r in self.app.hub.going()]
        cards.sort(key=lambda c: -c[0])
        return self._part("going", shelf([self._remote(r) if far else self._video(r, True) for _t, r, far in cards])) if cards else None

    def _make_books(self, _lively):
        from .bookpage import home_shelf
        row = home_shelf(self.app)
        return self._part("books", row, (_("Все книги"), lambda: self.app.window.go("books"))) if row else None

    def _make_podcasts(self, _lively):
        from .podpage import home_shelf
        row = home_shelf(self.app)
        return self._part("podcasts", row, (_("Все подкасты"), lambda: self.app.window.go("podcasts"))) if row else None

    def _make_later(self, _lively):
        from . import later
        if not self.app.settings["net_on"]:
            return None
        cards = later.cards(self.app)
        return self._part("later", shelf(cards)) if cards else None

    def _remote(self, r):
        """Начатое на домашнем сервере."""
        from .network import make_card
        return make_card(self.app, r, 248, 16 / 9, True)

    def _make_lampa(self, _lively):
        from .lampa import make_shelf
        row = make_shelf(self.app) if self.app.settings["net_on"] else None
        return self._part("lampa", row, (_("Открыть Lampa"), self.app.show_client)) if row else None

    def _make_net(self, _lively):
        from .network import make_card, new_on_servers
        if not self.app.settings["net_on"]:
            return None
        self.app.hub.refresh()
        rows = new_on_servers(self.app)
        return self._part("net", shelf([make_card(self.app, r) for r in rows]), (_("Все серверы"), lambda: self.app.window.go("net"))) if rows else None

    def _make_recent(self, _lively):
        recent = self.app.db.all("""SELECT album, albumartist aa, max(cover) cover, max(last) last, max(year) year FROM tracks
            WHERE last > 0 AND album != '' GROUP BY albumartist, album ORDER BY last DESC LIMIT 14""")
        return self._part("recent", shelf([self._album(r, True) for r in recent])) if recent else None

    def _make_week(self, lively):
        charts = self._charts(self.week_rows, lively)
        return self._part("week", charts) if charts else None

    def _make_albums(self, _lively):
        albums = self.app.db.albums("added")[:14]
        return self._part("albums", shelf([self._album(r) for r in albums]),
                          (_("Все альбомы"), lambda: self.app.window.go("music"))) if albums else None

    def _make_films(self, _lively):
        films = self.app.db.all("SELECT * FROM videos WHERE position <= 30 AND watched=0 ORDER BY added DESC LIMIT 14")
        return self._part("films", shelf([self._video(r) for r in films]),
                          (_("Всё видео"), lambda: self.app.window.go("video"))) if films else None

    def _make_radio(self, _lively):
        stations = self.app.db.all("SELECT * FROM stations WHERE fav>0 OR plays>0 ORDER BY fav>0 DESC, last DESC LIMIT 14")
        return self._part("radio", shelf([self._station(r) for r in stations]),
                          (_("Все станции"), lambda: self.app.window.go("radio"))) if stations else None

    def _guide(self):
        page = self.app.window.pages["tv"]
        self.app.window.go("tv")
        page.chips.choose("guide")
        page.refresh()

    def _tile(self, tile, tracks, videos, channels):
        db = self.app.db
        if tile.kind == "music":
            data = [(g.name, g.n) for g in db.genres()[:7]]
            length = db.value("SELECT sum(duration) FROM tracks") or 0
            note = f"{_('Звучит')} {span(length) if length < 2 * 86400 else plural(round(length / 86400), 'день', 'дня', 'дней')}" \
                if tracks else _("Выберите папку с музыкой")
            tile.put(tracks, _word(tracks, "песня", "песни", "песен"), note, data)
        elif tile.kind == "video":
            seen = db.value("SELECT count(*) FROM videos WHERE watched=1")
            length = db.value("SELECT sum(duration) FROM videos WHERE watched=0") or 0
            note = f"{_('Впереди')} {span(length)}" if videos else _("Выберите папку с видео")
            tile.put(videos, _("видео"), note, [seen / videos if videos else 0])
        elif tile.kind == "tv":
            data = sorted(((g.name, g.n) for g in db.groups()), key=lambda g: -g[1])[:5]
            live = len(self.app.window.now_map())
            note = (f"{_('С программой')}: {number(live)}" if live else plural(len(db.groups()), "группа", "группы", "групп")) \
                if channels else _("Подключите список каналов")
            tile.put(channels, _word(channels, "канал", "канала", "каналов"), note, data)
        else:
            mine = db.value("SELECT count(*) FROM stations WHERE fav>0")
            last = db.one("SELECT name FROM stations WHERE last>0 ORDER BY last DESC LIMIT 1")
            tile.put(mine, _word(mine, "своя станция", "свои станции", "своих станций"),
                     f"{_('Последняя')}: {last.name}" if last else _("Весь мир в эфире"), [])

    def _air(self):
        """Любимые каналы, затем недавние; если их нет - то, что началось только что."""
        app, db, w = self.app, self.app.db, self.app.window
        now = w.now_map()
        rows = db.channels("live", "*fav", limit=10)
        self.air_title = _("Любимые каналы сейчас")
        if not rows:
            rows = [r for r in db.channels("live", "*last", limit=10)]
            self.air_title = _("Сейчас в эфире")
        if len(rows) < 3 and now:
            stamp, have = time.time(), {r.id for r in rows}
            fresh = sorted((p for p in now.values() if p.title), key=lambda p: abs(stamp - p.start - 300))[:60]
            marks = ",".join("?" * len(fresh))
            more = {r.epg: r for r in db.all(f"SELECT * FROM channels WHERE kind='live' AND epg IN ({marks}) ORDER BY logo='' DESC",
                                             *[p.ch for p in fresh])}
            taken = {now[r.epg].title for r in rows if r.epg in now}
            for p in sorted(fresh, key=lambda p: p.ch in more and not more[p.ch].logo):
                r = more.get(p.ch)
                if r and r.id not in have and p.title not in taken and len(rows) < 10:
                    rows.append(r)
                    taken.add(p.title)
            self.air_title = _("Только что началось")
        out = []
        for i, r in enumerate(rows[:10]):
            p = now.get(r.epg)
            after = db.one("SELECT * FROM epg WHERE ch=? AND start>=? ORDER BY start LIMIT 1", r.epg, p.stop - 60) if p else None
            card = AirCard(app, r, p, after, 450 + i * 60)
            card.clickable(lambda i=i: w.play_channels(rows, i), r.name)
            context(card, lambda r=r: w.channel_menu(r))
            out.append(card)
        return out

    def _charts(self, rows, lively):
        whole = sum(r.seconds for r in rows)
        if whole < 120:
            return None
        today = datetime.date.today()
        days = [today - datetime.timedelta(days=i) for i in range(6, -1, -1)]
        week = [_("Пн"), _("Вт"), _("Ср"), _("Чт"), _("Пт"), _("Сб"), _("Вс")]
        table, total, best = {d: {} for d in days}, {}, {}
        for r in rows:
            d = datetime.date.fromtimestamp(r.ts)
            if d in table:
                table[d][r.kind] = table[d].get(r.kind, 0) + r.seconds
            total[r.kind] = total.get(r.kind, 0) + r.seconds
            name = (r.extra if r.kind in ("music", "podcast", "book") else r.title) or ""
            if name and r.kind in KINDS:
                best[(name, r.kind)] = best.get((name, r.kind), 0) + r.seconds
        bars, ring, heat = Week(), Donut(), Heat()
        bars.set_days([(week[d.weekday()], table[d]) for d in days])
        ring.set_parts([(total.get(k, 0), TINTS[k][0]) for k in KINDS], span(whole), _("за неделю"))
        heat.set_rows(rows)
        legend = box(vertical=True, spacing=6, valign=Gtk.Align.CENTER)
        for k in KINDS:
            if total.get(k):
                legend.append(box(Gtk.Image(icon_name="media-record-symbolic", pixel_size=10, css_classes=[f"mx-ink-{k}"]),
                                  label(names()[k], hexpand=True), label(span(total[k]), "mx-note"), spacing=8))
        legend.set_size_request(140, -1)
        panels = [self._panel(_("По дням"), bars), self._panel(_("Что именно"), box(ring, legend, spacing=18)),
                  self._panel(_("В какие часы"), heat)]
        rows_ = []
        for (name, kind), seconds in sorted(best.items(), key=lambda x: -x[1])[:6]:
            db = self.app.db
            cover = {"music": lambda: db.value("SELECT max(cover) FROM tracks WHERE artist=? OR albumartist=?", name, name),
                     "tv": lambda: db.value("SELECT logo FROM channels WHERE name=? AND logo!='' LIMIT 1", name),
                     "book": lambda: db.value("SELECT image FROM pods WHERE title=? AND sub=5 LIMIT 1", name),
                     "podcast": lambda: db.value("SELECT coalesce(nullif(e.image,''), p.image) FROM episodes e JOIN pods p ON p.id=e.pod WHERE e.title=? OR p.title=? LIMIT 1", name, name),
                     "radio": lambda: db.value("SELECT icon FROM stations WHERE name=?", name),
                     "video": lambda: db.value("SELECT thumb FROM videos WHERE title=?", name)}[kind]()
            rows_.append((name, seconds, cover or "", kind))
        if rows_:
            top = Top(self.app, rows_)
            panels.append(self._panel(_("Чаще всего"), top))
            lively.append(top)
        lively += [heat, bars, ring]
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=1, homogeneous=True,
                           column_spacing=14, row_spacing=14, margin_top=4)
        for p in panels:
            flow.append(Gtk.FlowBoxChild(child=p, focusable=False))
        return flow

    @staticmethod
    def _panel(title, child):
        return box(label(title, "heading"), child, vertical=True, spacing=12, classes=["mx-panel"])

    # ---- карточки полок -------------------------------------------------------
    def _click(self, card, action):
        card.set_focusable(True)
        card.set_cursor_from_name("pointer")
        g = Gtk.GestureClick()
        g.connect("released", lambda *_a: action())
        card.add_controller(g)
        k = Gtk.EventControllerKey()
        k.connect("key-pressed", lambda _c, code, _n, _s: code in (0xff0d, 0xff8d) and (action() or True))
        card.add_controller(k)
        return card

    def _video(self, r, going=False):
        from .pages import quality, video_note, video_part, video_peek

        def drop():
            if r.position > 30:
                self.drop(_("Убрано из «Продолжить просмотр»"), "videos", "position", "path=?", r.path)
            else:  # следующая серия: забываем, что сериал смотрели недавно
                self.drop(_("Убрано из «Продолжить просмотр»"), "videos", "last", "show=? AND watched=1", r.show)
        menu = lambda row: self.app.window.video_menu(row) + (
            [None, ("user-trash-symbolic", _("Убрать отсюда"), drop),
             ("edit-clear-all-symbolic", _("Очистить историю…"), lambda: self.forget("going"))] if going else [])
        c = Card(self.app, 248, 16 / 9, "mx-film-symbolic", fixed=True, menu=menu, peek=video_peek)
        c.put(r, r.thumb, r.show or r.title, video_note(r), video_part(r), quality(r), clock(r.duration))
        return self._click(c, lambda: self.app.window.play_video(r))

    def _album(self, r, recent=False):
        drop = lambda: self.drop(_("Убрано из «Недавно слушали»"), "tracks", "last", "albumartist=? AND album=? AND last>0", r.aa, r.album)
        menu = lambda row: self.app.window.album_menu(row) + (
            [None, ("user-trash-symbolic", _("Убрать отсюда"), drop),
             ("edit-clear-all-symbolic", _("Очистить историю…"), lambda: self.forget("recent"))] if recent else [])
        c = Card(self.app, 164, fixed=True, menu=menu)
        c.put(r, r.cover, r.album, r.aa)
        return self._click(c, lambda: self.app.window.open_album(r.aa, r.album))

    def _station(self, r):
        db = self.app.db

        def drop():
            old = (r.fav, r.plays, r.last)
            db.run("UPDATE stations SET fav=0, plays=0, last=0 WHERE uuid=?", r.uuid)
            self.keep()
            self.app.toast(_("Станция убрана"), _("Вернуть"), lambda: (
                db.run("UPDATE stations SET fav=?, plays=?, last=? WHERE uuid=?", *old, r.uuid), self.keep()))
        menu = lambda _row: [("media-playback-start-symbolic", _("Играть"), lambda: self.app.window.play_station(r)), None,
                             ("user-trash-symbolic", _("Убрать отсюда"), drop)]
        c = Card(self.app, 132, 1, "mx-radio-symbolic", True, fixed=True, menu=menu)
        c.put(r, r.icon, r.name, r.country)
        return self._click(c, lambda: self.app.window.play_station(r))


class TuneDialog(Adw.PreferencesDialog):
    """Порядок разделов главной (стрелками или мышью), что показывать и очистка истории."""

    def __init__(self, home):
        super().__init__(title=_("Главная"), content_width=home.app.window.fitted(560, True), content_height=home.app.window.fitted(700))
        self.home, self.rows = home, []
        page = Adw.PreferencesPage()
        self.group = Adw.PreferencesGroup(title=_("Разделы"), description=_("Перетащите строку или нажимайте стрелки"))
        again = Gtk.Button(label=_("Вернуть как было"), css_classes=["flat"], valign=Gtk.Align.CENTER)
        again.connect("clicked", lambda *_a: (home.app.settings.put("home_order", []), home.app.settings.put("home_hidden", []),
                                             home.refresh(), self.fill()))
        self.group.set_header_suffix(again)
        page.add(self.group)
        self.past = Adw.PreferencesGroup(title=_("История"))
        self.wipes = []
        page.add(self.past)
        self.add(page)
        self.fill()
        self.history()

    def fill(self):
        home, s = self.home, self.home.app.settings
        for row in self.rows:
            self.group.remove(row)
        self.rows, order = [], home.order()
        for i, name in enumerate(order):
            row = Adw.ActionRow(title=titles()[name])
            row.add_prefix(Gtk.Image(icon_name="list-drag-handle-symbolic", css_classes=["dim-label"]))
            up = icon_button("go-up-symbolic", _("Поднять выше"), lambda i=i: self.move(i, i - 1), ["circular"], sensitive=i > 0)
            down = icon_button("go-down-symbolic", _("Опустить ниже"), lambda i=i: self.move(i, i + 1), ["circular"],
                               sensitive=i + 1 < len(order))
            show = Gtk.Switch(active=name not in s["home_hidden"], valign=Gtk.Align.CENTER, margin_start=8, tooltip_text=_("Показывать"))
            show.connect("notify::active", lambda w, _p, n=name: (s.put("home_hidden", [x for x in s["home_hidden"] if x != n]
                                                                        + ([] if w.get_active() else [n])), home.refresh()))
            for part in (up, down, show):
                row.add_suffix(part)
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect("prepare", lambda _d, _x, _y, n=name: Gdk.ContentProvider.new_for_value(n))
            drag.connect("drag-begin", lambda d, _g, r=row: d.set_icon(Gtk.WidgetPaintable.new(r), 20, 20))
            row.add_controller(drag)
            target = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
            target.connect("drop", lambda _t, what, _x, _y, i=i: what in PARTS and (self.move(home.order().index(what), i) or True))
            row.add_controller(target)
            self.group.add(row)
            self.rows.append(row)

    def move(self, old, new):
        order = self.home.order()
        if old != new and 0 <= new < len(order):
            order.insert(new, order.pop(old))
            self.home.app.settings.put("home_order", order)
            self.home.refresh()
            self.fill()

    def history(self):
        for row in self.wipes:
            self.past.remove(row)
        self.wipes = []
        have = [n for n in FORGET if self.home.has_history(n)]
        words = {**titles(), "air": _("Недавние каналы"), "radio": _("Недавние станции")}
        for name in have:
            row = Adw.ActionRow(title=words[name])
            wipe = Gtk.Button(label=_("Очистить"), valign=Gtk.Align.CENTER)
            wipe.connect("clicked", lambda _b, n=name: self.home.forget(n, after=self.history))
            row.add_suffix(wipe)
            self.past.add(row)
            self.wipes.append(row)
        if have:
            whole = Adw.ButtonRow(title=_("Очистить всю историю"), start_icon_name="user-trash-symbolic")
            whole.add_css_class("destructive-action")  # свои классы строки не затираем
            whole.connect("activated", lambda *_a: self.home.forget(*have, after=self.history))
        else:
            whole = Adw.ActionRow(title=_("История пуста"), css_classes=["dim-label"])
        self.past.add(whole)
        self.wipes.append(whole)


def _word(n, one, few, many):
    return plural(n, one, few, many).split(" ", 1)[1]
