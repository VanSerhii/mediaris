"""Окно настроек: темы слева, на каждой странице сверху живая схема с настоящими цифрами."""
import math
import os
import shutil

from gi.repository import Adw, GLib, Gtk

from . import VERSION, base, outside, receiver, room, voice
from .art import Canvas, fade, live_accent, mix, point, rect, rgba, rounded, stop
from .base import _, number, plural
from .home import Lively
from .ui import box, clear, label, scrolled

# ключ (он же значок): название, цвета, раздел списка
TOPICS = [("applications-graphics-symbolic", "Вид", ("#7c5cff", "#c06bff"), 0), ("sidebar-show-symbolic", "Боковая панель", ("#4d7dff", "#36b3ff"), 0),
          ("emblem-system-symbolic", "Система", ("#5b6478", "#8b97ad"), 0), ("audio-input-microphone-symbolic", "Голосовое управление", ("#c2307f", "#ff8a5c"), 0), ("input-gaming-symbolic", "С дивана", ("#5b46d6", "#d65bb0"), 0), ("mx-pip-symbolic", "Виджет", ("#12a3a3", "#3fd0b0"), 0),
          ("application-certificate-symbolic", "Код и лицензии", ("#0e7490", "#3ddbc0"), 0),
          ("folder-symbolic", "Медиатека", ("#ff4f81", "#ff8f6b"), 1), ("mx-film-symbolic", "Видео", ("#3b6dff", "#35c0ff"), 1), ("audio-speakers-symbolic", "Звук", ("#e0457b", "#a24dff"), 1),
          ("mx-saver-symbolic", "Скринсейвер", ("#4a2bd6", "#ff3d9a"), 1), ("mx-tv-symbolic", "ТВ", ("#0f9f75", "#6fd06a"), 1), ("mx-podcast-symbolic", "Подкасты", ("#8b35e0", "#ec5fa8"), 1), ("view-reveal-symbolic", "Предпросмотр", ("#e07b1a", "#ffb84d"), 1),
          ("mx-network-symbolic", "Сеть", ("#4b57d6", "#8a7bff"), 2), ("mx-lampa-symbolic", "Lampa", ("#d98a00", "#ffc83d"), 2)]
GROUPS = ("Приложение", "Просмотр", "Онлайн")
WHITE = rgba("#ffffff")


def size_text(n):
    for unit in (_("Б"), _("КБ"), _("МБ"), _("ГБ"), _("ТБ")):
        if n < 1000 or unit == _("ТБ"):
            return f"{n:.0f} {unit}" if n >= 10 or unit == _("Б") else f"{n:.1f} {unit}"
        n /= 1000


def weigh(path):
    total = 0
    for folder, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    return total


def free(path):
    while path and not os.path.isdir(path):
        path = os.path.dirname(path)
    try:
        return shutil.disk_usage(path or "/")
    except OSError:
        return None


class Knob(Canvas):
    """Цветной квадратик со значком темы."""
    __gtype_name__ = "MxKnob"

    def __init__(self, icon, colors, size=30):
        super().__init__(size, size, valign=Gtk.Align.CENTER)
        self.icon, self.colors = icon, [rgba(c) for c in colors]

    def draw(self, paint, w, h):
        paint.gradient(0, 0, w, h, [(0, self.colors[1]), (1, self.colors[0])], w * .28, True)
        paint.icon(self.icon, w * .23, h * .23, w * .54, WHITE)


class Board(Lively):
    """Схема страницы. Слева - главное словами, справа - рисунок."""
    __gtype_name__ = "MxBoard"

    def __init__(self, app, key, colors):
        super().__init__(280, 168, 60, 900, hexpand=True)
        self.app, self.key, self.colors, self.more = app, key, [rgba(c) for c in colors], {}
        self.add_css_class("mx-board")
        self.connect("map", self._shown)
        self.connect("unmap", lambda *_a: app.settings.watchers.remove(self._setting) if self._setting in app.settings.watchers else None)

    def _shown(self, *_a):
        self.app.settings.watchers.append(self._setting)
        self.appear()
        self.measure_up()

    def _setting(self, *_a):
        self.queue_draw()
        GLib.timeout_add(700, lambda: self.queue_draw() or False)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 280, 560, -1, -1
        tall = 268 if 0 < for_size < 500 else 168
        return tall, tall, -1, -1

    def measure_up(self, sizes=None):
        """Что нужно посчитать на диске - считаем в стороне. Место программы присылает её страница."""
        key, app = self.key, self.app
        if key == "emblem-system-symbolic":
            if sizes is not None:
                rows = sorted(((names[0], sizes[k]) for k, names in room.names().items() if sizes.get(k)), key=lambda r: -r[1])
                if len(rows) > 5:  # мелочь складываем в «Прочее»
                    big = [r for r in rows if r[0] != _("Прочее")][:4]
                    rows = big + [(_("Прочее"), sum(n for _t, n in rows) - sum(n for _t, n in big))]
                self.more = {"parts": rows, "memory": resident()}
                self.queue_draw()
            return

        def work():
            if key == "folder-symbolic":
                return {"disk": free(next(iter(app.settings["video_dirs"] or app.settings["music_dirs"]), base.HOME))}
            if key == "mx-tv-symbolic":
                return {"disk": free(app.record_dir())}
            return {}

        def done(found):
            self.more = found
            self.queue_draw()
        app.background(work, done)

    # ---- рисование ---------------------------------------------------------------------
    def draw(self, paint, w, h):
        a, b = self.colors
        snap = paint.snap
        snap.push_rounded_clip(rounded(0, 0, w, h, 20))
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w, h), [stop(0, mix(a, rgba("#000000"), .18)), stop(1, mix(b, a, .35))])
        paint.dot(w * .96, -h * .1, h * .8, fade(WHITE, .07))
        paint.dot(w * .82, h * 1.15, h * .5, fade(WHITE, .06))
        big, lines, scene = {
            "applications-graphics-symbolic": self.look, "sidebar-show-symbolic": self.panel, "emblem-system-symbolic": self.system, "audio-input-microphone-symbolic": self.speech, "mx-podcast-symbolic": self.podcasts, "input-gaming-symbolic": self.couch, "mx-pip-symbolic": self.widget, "folder-symbolic": self.library,
            "mx-film-symbolic": self.video, "audio-speakers-symbolic": self.sound, "mx-tv-symbolic": self.tv, "view-reveal-symbolic": self.peek,
            "mx-network-symbolic": self.net, "mx-lampa-symbolic": self.lampa, "mx-saver-symbolic": self.saver, "application-certificate-symbolic": self.legal}[self.key]()
        tight = w < 500
        room = w - 44 if tight else w * .45 - 26
        many = 1 if tight else 2
        parts = [paint.layout(big, 23, 800, room, many)] + [paint.layout(t, 14, 500, room, many) for t in lines if t]
        tall = [p.get_pixel_size()[1] + (7 if not i else 4) for i, p in enumerate(parts)]
        y = 20 if tight else max(12, (h - sum(tall)) / 2)
        for i, part in enumerate(parts):
            paint.text(part, 22, y, 0, fade(WHITE, 1 if not i else .93))
            y += tall[i]
        if tight:
            snap.save()
            snap.translate(point(0, h - 150))
            scene(paint, 16, w - 32, 138)
            snap.restore()
        else:
            scene(paint, w * .47, w * .53 - 20, h)
        snap.pop()

    def flow(self, paint, x, w, h, stops, moving=True):
        """Путь: кружки со значками, между ними линия. stops: (значок, подпись, горит ли)."""
        n, y, r = len(stops), h * .42, min(27, w / len(stops) * .3)
        gap = w / n
        for i in range(n - 1):
            x0, x1 = x + gap * (i + .5) + r + 5, x + gap * (i + 1.5) - r - 5
            lit = stops[i][2] and stops[i + 1][2]
            paint.box(x0, y - 1.5, (x1 - x0) * self.grow, 3, fade(WHITE, .85 if lit else .3), 2)
            if lit and x1 - x0 > 14:
                paint.path([(x1 - 7, y - 5), (x1, y), (x1 - 7, y + 5)], fade(WHITE, .85 * self.grow), 2.4)
        for i, (icon, text, on) in enumerate(stops):
            cx = x + gap * (i + .5)
            paint.dot(cx, y, r, fade(WHITE, .95 if on else .2))
            paint.icon(icon, cx - r * .5, y - r * .5, r, mix(self.colors[0], rgba("#000000"), .25) if on else fade(WHITE, .8))
            for j, part in enumerate(text.split("\n")[:2]):
                layout = paint.layout(part, 13 if not j else 12, 700 if not j else 500, gap - 6)
                paint.text(layout, cx - min(gap - 6, layout.get_pixel_size()[0]) / 2, y + r + 9 + j * 18, 0, fade(WHITE, 1 if not j else .85))

    def bars(self, paint, x, w, h, rows):
        """Полосы с подписями: (подпись, доля, цифра)."""
        step = min(34, (h - 24) / max(1, len(rows)))
        y = (h - step * len(rows)) / 2
        for name, part, text in rows:
            paint.text(name, x, y + 2, 13, WHITE, 600, width=w * .32)
            paint.box(x + w * .34, y + 7, w * .4, 9, fade(WHITE, .22), 5)
            paint.box(x + w * .34, y + 7, max(9, w * .4 * min(1, part)) * self.grow if part else 0, 9, WHITE, 5)
            paint.text(text, x + w * .77, y + 2, 13, WHITE, 700, width=w * .23)
            y += step

    def window(self, paint, x, w, h, side=.2, tint=None, ink=None, body=None, ambient=True):
        """Маленькое окно программы с настоящими цветами."""
        from .art import dark
        wide = min(w, 300)
        x, y, tall = x + (w - wide) / 2, 20, h - 40
        body = body or rgba("#1d1d22" if dark() else "#fafafb")
        ink = ink or rgba("#ffffff" if dark() else "#1a1a1e")
        paint.shadow(x, y, wide, tall, 12, rgba("#000000", .4), 4, 18)
        paint.snap.push_rounded_clip(rounded(x, y, wide, tall, 12))
        paint.box(x, y, wide, tall, body)
        colors = self.app.window.ambient.now
        if ambient and self.app.settings["ambient"]:
            for (gx, gy), c in zip(((.1, 0), (1, .1), (.6, 1)), colors):
                paint.glow(x + wide * gx, y + tall * gy, wide * .55, fade(c, .4))
        sw = wide * side * self.grow
        if sw > 1:
            paint.box(x, y, sw, tall, tint or fade(ink, .06))
        self.inside = (x, y, wide, tall, sw)
        left, n = x + sw + 12, 4
        cell = (wide - sw - 24) / n
        for i in range(n):
            a, b = [("#ff4f81", "#ff9f6b"), ("#4d7dff", "#36c0ff"), ("#12b886", "#7bd86a"), ("#ff9f1c", "#ff6a3d")][i]
            paint.gradient(left + i * cell, y + tall * .30, cell - 7, tall * .34, [(0, rgba(a)), (1, rgba(b))], 6)
            paint.box(left + i * cell, y + tall * .70, (cell - 7) * .8, 4, fade(ink, .5), 2)
            paint.box(left + i * cell, y + tall * .77, (cell - 7) * .5, 3, fade(ink, .28), 2)
        paint.box(left, y + 13, wide * .3, 7, fade(ink, .75), 3)
        paint.box(x + wide - 52, y + 11, 40, 11, live_accent(self), 6)
        paint.snap.pop()
        return x, y, wide, tall, sw, ink

    def look(self):
        s = self.app.settings
        from .art import dark
        names = {"live": _("Живая"), "system": _("Как в системе"), "aurora": _("Аврора"), "sunset": _("Закат"), "ocean": _("Океан"), "forest": _("Лес"), "graphite": _("Графит")}
        return _("Тёмная тема") if dark() else _("Светлая тема"), [f"{_('Палитра')}: {names.get(s['palette'], '')}", f"{_('Размер')}: {s['ui_scale'] * 100:.0f} %"], lambda p, x, w, h: self.window(p, x, w, h)

    def panel(self):
        from .side import color_names, modes, style
        s = self.app.settings
        mode, clear_ = s["side_mode"], s["side_clear"]

        def scene(p, x, w, h):
            css = style(s, live_accent(self))
            tint = rgba(css.split("background: ")[1].split(";")[0])
            x, y, wide, tall, sw, ink = self.window(p, x, w, h, {"full": .27, "compact": .1, "hidden": 0}[mode], tint)
            pen = rgba("#ffffff") if "color: white" in css else rgba("#000000", .85) if "rgba(0, 0, 0" in css else ink
            for i in range(6 if sw > 4 else 0):
                yy = y + 14 + i * (tall - 26) / 6
                p.box(x + 8, yy, 9, 9, fade(pen, .9 if not i else .6), 3)
                if sw > 46:
                    p.box(x + 23, yy + 2, (sw - 32) * (.9, .7, .8, .5, .65, .75)[i], 5, fade(pen, .7 if not i else .45), 2)
            if not sw:
                p.box(x, y, 4, tall, fade(live_accent(self), .9))
        return dict(modes())[mode].split(",")[0], [f"{_('Цвет')}: {color_names()[s['side_color']]}", f"{_('Прозрачность')}: {clear_} %"], scene

    def legal(self):
        from .legal import modules
        count = sum(len(m[3]) for m in modules())
        return _("Открытый код"), ["GPL-3.0", f"{_('Модулей')}: {count}", _("Скрытых частей нет")], lambda p, x, w, h: self.flow(p, x, w, h, [
            ("application-x-addon-symbolic", _("Модули"), True), ("text-x-generic-symbolic", _("Код"), True), ("application-certificate-symbolic", "GPL", True), ("system-users-symbolic", _("Для всех"), True)])

    def system(self):
        parts, memory = self.more.get("parts") or [], self.more.get("memory") or 0
        total = sum(n for _t, n in parts)
        shades = [1, .76, .56, .4, .26]

        def scene(p, x, w, h):
            r, cx, cy = min(42, h * .3), x + 50, h / 2
            at, arcs = 0, []
            for i, (_name, n) in enumerate(parts):
                if n:
                    arcs.append((at, at + n / total * self.grow, fade(WHITE, shades[i])))
                    at += n / total
            p.ring(cx, cy, r, 12, arcs or [(0, 1, fade(WHITE, .2))])
            p.text(size_text(total) if parts else "…", cx, cy - 10, 14, WHITE, 800, .5)
            for i, (name, n) in enumerate(parts):
                yy = cy - len(parts) * 13.5 + 2 + i * 27
                p.dot(cx + r + 24, yy + 10, 5, fade(WHITE, shades[i]))
                p.text(name, cx + r + 36, yy, 14, WHITE, 600, width=w - r - 152)
                p.text(size_text(n), x + w - 4, yy, 14, WHITE, 700, 1)
        return f"{_('Занято')} {size_text(total)}" if parts else _("Считаю…"), [f"Mediaris {VERSION}", f"{_('Память сейчас')}: {size_text(memory)}" if memory else ""], scene

    def widget(self):
        s = self.app.settings
        place = {"left": _("Слева"), "center": _("По середине"), "right": _("Справа")}[s["widget_place"]]

        def scene(p, x, w, h):
            y = 24
            p.box(x, y, w, 24, rgba("#0c0c0f"), 8)
            p.text("12:30", x + w * .42, y + 4, 12, WHITE, 700, .5)
            wide = 92 if s["widget_title"] else 40
            left = {"left": x + 10, "center": x + w * .42 + 24, "right": x + w - wide - 8}[s["widget_place"]]
            p.box(left, y + 4, 16, 16, rgba("#ff4f81"), 4)
            if s["widget_bars"]:
                for i, k in enumerate((.5, .9, .6, 1)):
                    tall = 13 * k * self.grow
                    p.box(left + 21 + i * 4, y + 18 - tall, 3, tall, WHITE, 1)
            if s["widget_title"]:
                p.box(left + 42, y + 10, 48, 5, fade(WHITE, .85), 2)
            menu, mw = min(max(x, left - 50), x + w - 170), 170
            tall = h - y - 24 - 26
            p.box(menu, y + 32, mw, tall, rgba("#17171d", s["widget_opacity"] / 100), 12)
            p.frame(menu, y + 32, mw, tall, fade(WHITE, .25), 12)
            p.gradient(menu + 10, y + 42, 42, 42, [(0, rgba("#ff4f81")), (1, rgba("#ff9f6b"))], 8)
            p.box(menu + 62, y + 48, 84, 6, WHITE, 3)
            p.box(menu + 62, y + 60, 56, 5, fade(WHITE, .6), 2)
            for i, n in enumerate(("media-skip-backward-symbolic", "media-playback-pause-symbolic", "media-skip-forward-symbolic")):
                p.icon(n, menu + 62 + i * 28, y + 71, 14, WHITE)
        return place, [f"{_('Непрозрачность')}: {s['widget_opacity']} %", _("Меню в панели GNOME")], scene

    def library(self):
        db = self.app.db
        songs, music = db.one("SELECT count(*), coalesce(sum(size),0) FROM tracks")
        films, video = db.one("SELECT count(*), coalesce(sum(size),0) FROM videos")
        disk = self.more.get("disk")
        rows = [(_("Музыка"), music / max(1, music + video), size_text(music)), (_("Видео"), video / max(1, music + video), size_text(video))]
        if disk:
            rows.append((_("Диск занят"), disk.used / disk.total, f"{disk.used / disk.total * 100:.0f} %"))
        return plural(songs, "песня", "песни", "песен"), [f"{number(films)} {_('видео')}", f"{_('Свободно на диске')}: {size_text(disk.free)}" if disk else ""], lambda p, x, w, h: self.bars(p, x, w, h, rows)

    def video(self):
        s, p = self.app.settings, self.app.player
        now = p.get("hwdec-current") if p.active and p.has_video else None
        card = now not in (None, "", "no") if now is not None else s["hwdec"]
        size = p.video_size[1] if p.active and p.has_video else 0
        lines = [f"{_('Играет')}: {p.video_size[0]}×{size}" if size else _("Включите фильм, и здесь будет видно, как он идёт"), f"{_('Субтитры')}: {s['sub_size']}"]
        stops = [("mx-film-symbolic", _("Фильм"), True), ("video-display-symbolic" if card else "computer-symbolic", f"{_('Видеокарта') if card else _('Процессор')}\n{_('легко') if card else _('больше нагрузка')}", True),
                 ("view-fullscreen-symbolic", _("Экран"), True)]
        return _("Раскодирует видеокарта") if card else _("Раскодирует процессор"), lines, lambda q, x, w, h: self.flow(q, x, w, h, stops)

    def sound(self):
        o = self.app.output
        here = o.current()
        rows = o.choices()
        name, icon, title, text = next((r for r in rows if r[0] == here), rows[0])
        main = next((r for r in o.sinks if r["main"]), None)
        sink = next((r for r in o.sinks if "pipewire/" + r["name"] == here), main)
        stops = [("mx-music-symbolic", "Mediaris", True)]
        if sink and sink["kind"] == "effect":
            stops.append((receiver.KINDS["effect"][0], sink["title"], True))
            stops.append(("audio-speakers-symbolic", _("Колонки"), True))
        elif sink:
            stops.append((receiver.KINDS[sink["kind"]][0], o.words(sink)[1], True))
        else:
            stops.append(("audio-speakers-symbolic", _("Выход не найден"), False))
        big = o.words(sink)[1] if sink else _("Выход не найден")
        return big, [title if name == "auto" else text, f"{_('Сейчас')}: {o.now()}" if o.now() else _("Ничего не играет")], lambda p, x, w, h: self.flow(p, x, w, h, stops)

    def tv(self):
        db, s = self.app.db, self.app.settings
        total = db.value("SELECT count(*) FROM channels WHERE kind='live'") or 0
        guided = db.value("SELECT count(*) FROM channels WHERE kind='live' AND epg!=''") or 0
        marks = db.value("SELECT count(*) FROM channels WHERE kind='live' AND logo!=''") or 0
        arch = db.value("SELECT count(*) FROM channels WHERE kind='live' AND catchup!=''") or 0
        disk = self.more.get("disk")
        rows = [(name, n / max(1, total), number(n)) for name, n in ((_("Программа"), guided), (_("Логотипы"), marks), (_("Архив"), arch))]
        lines = [f"{_('Перемотка эфира')}: {s['tv_buffer']} {_('МБ')}", f"{_('Места для записи')}: ~{number(int(disk.free / 3.6e9))} {_('ч')}" if disk else ""]
        return plural(total, "канал", "канала", "каналов"), lines, lambda p, x, w, h: self.bars(p, x, w, h, rows)

    def podcasts(self):
        """Обложки подписок веером и сколько ждёт."""
        db, s = self.app.db, self.app.settings
        subs = db.all("SELECT * FROM pods WHERE sub=1 ORDER BY newest DESC LIMIT 5")
        n, new = db.value("SELECT count(*) FROM pods WHERE sub=1"), db.value("SELECT count(*) FROM episodes e JOIN pods p ON p.id=e.pod WHERE p.sub=1 AND e.fresh=1 AND e.done=0")
        have = db.value("SELECT count(*) FROM episodes WHERE file!=''")

        def scene(p, x, w, h):
            from .art import rounded
            side = min(h * .62, w * .36)
            rows = subs or [None] * 3
            gap = min(side * .72, (w - side - 20) / max(1, len(rows) - 1))
            for i, r in reversed(list(enumerate(rows))):
                k = 1 - i * .07
                size, left = side * k, x + 6 + i * gap * self.grow
                top = (h - size) / 2
                p.shadow(left, top, size, size, 14, rgba("#000000", .35), 3, 14)
                p.snap.push_rounded_clip(rounded(left, top, size, size, 14))
                image = self.app.images.get(r.image, lambda _t: self.queue_draw()) if r else None
                if image:
                    p.snap.append_texture(image, rect(left, top, size, size))
                else:
                    p.box(left, top, size, size, mix(self.colors[1], WHITE, .25 + .1 * i))
                    p.icon("mx-podcast-symbolic", left + size * .28, top + size * .28, size * .44, WHITE)
                p.snap.pop()
        return plural(n, "подписка", "подписки", "подписок") if n else _("Подписок пока нет"), [f"{_('Новых выпусков')}: {new}" if n else "", f"{_('Скачано')}: {have}" if have else "", f"{_('Скорость')} {s['pod_speed']:g}×"], scene

    def speech(self):
        """Сказали - поняла - ответила: волна голоса и два облачка разговора."""
        from . import say, speech
        s = self.app.settings
        ears, mouth = speech.possible() and speech.ready(), say.possible() and say.ready()

        def scene(p, x, w, h):
            r = min(h * .27, w * .16)
            cx, cy = x + r + 14, h * .5
            p.glow(cx, cy, r * 1.9, fade(WHITE, .35 if ears else .12))
            p.dot(cx, cy, r, fade(WHITE, .96 if ears and s["voice_on"] else .35))
            p.icon("audio-input-microphone-symbolic", cx - r * .45, cy - r * .45, r * .9, mix(self.colors[0], rgba("#000000"), .15))
            left = cx + r + 16
            for i in range(7):
                tall = (10 + 26 * abs(math.sin(i * 1.7 + 1))) * self.grow
                p.box(left + i * 8, cy - tall / 2, 4, tall, fade(WHITE, .9 if ears else .35), 2)
            left += 70
            wide = x + w - left - 6
            if wide > 90:
                for i, (text, on) in enumerate(((_("Включи радио джаз"), ears), (_("Включаю"), mouth and s["voice_answer"] != "off"))):
                    y = cy - 46 + i * 52
                    p.box(left + (0 if not i else 14), y, wide - 14, 40, fade(WHITE, .95 if on else .3), 14)
                    p.text(p.layout(text, 13, 700, wide - 34), left + 11 + (0 if not i else 14), y + 11, 0, rgba("#5a1038") if on else fade(WHITE, .8))
        return _("Выключено") if not s["voice_on"] else _("Слушаю и отвечаю") if ears and mouth else _("Слушаю") if ears else _("Голос ещё не скачан"), [
            _("Ctrl+Shift+K из любого места"), _("Речь не покидает этот компьютер"), _("Беседа без нажатий") if s["voice_keep"] else ""], scene

    def couch(self):
        """Телевизор, а перед ним телефон-пульт и геймпад."""
        s, w = self.app.settings, self.app.window
        on, pads = w.couch.on, w.couch.pads

        def scene(p, x, w_, h):
            tw = min(w_ * .72, 230)
            th = tw * .56
            left, top = x + (w_ - tw) / 2, h * .12
            p.box(left, top, tw, th, rgba("#101018"), 10)
            p.gradient(left + 5, top + 5, tw - 10, th - 10, [(0, rgba("#3b2a7a")), (1, rgba("#ff7f9c"))], 7, True)
            for i in range(3):
                cw = (tw - 46) / 3
                chosen = i == int(self.grow * 2.99) if on else i == 1
                p.box(left + 13 + i * (cw + 10), top + th * .42, cw, th * .4, fade(WHITE, .9 if chosen else .35), 6)
            p.box(left + tw * .36, top + th + 5, tw * .28, 5, fade(WHITE, .5), 3)
            y = min(h - 58, top + th + 16)
            p.box(left - 4, y, 30, 52, fade(WHITE, .95 if s["phone"] else .35), 7)
            ink = rgba("#5b46d6")
            p.dot(left + 11, y + 22, 8, ink)
            p.icon("input-gaming-symbolic", left + tw - 40, y + 8, 40, fade(WHITE, 1 if pads else .4))
        return _("Включён") if on else "F10", [_("Стрелки, Enter и «Назад» водят по всей программе"), _("Телефон-пульт включён") if s["phone"] else "", _("Геймпад подключён") if pads else ""], scene

    def peek(self):
        s = self.app.settings
        on = [t for k, t in (("preview_tv", _("Каналы")), ("preview_video", _("Фильмы"))) if s[k]]

        def scene(p, x, w, h):
            cell, y = min(92, (w - 20) / 3), h * .28
            left = x + (w - cell * 3 - 20) / 2
            for i in (0, 2):
                p.box(left + i * (cell + 10), y, cell, cell * .62, fade(WHITE, .22), 10)
            k = (1.0 if not on else 1 + .32 * self.grow)
            bw, bh = cell * k, cell * .62 * k
            bx, by = left + cell + 10 - (bw - cell) / 2, y - (bh - cell * .62) / 2
            p.shadow(bx, by, bw, bh, 12, rgba("#000000", .4 if on else 0), 4, 16)
            p.gradient(bx, by, bw, bh, [(0, rgba("#5a2a7a")), (1, rgba("#ff8f5c"))], 12, True) if on else p.box(bx, by, bw, bh, fade(WHITE, .22), 10)
            if on:
                p.dot(bx + bw * .68, by + bh * .36, bh * .15, rgba("#fff1d6"))
                p.icon("audio-volume-high-symbolic" if s["preview_sound"] else "audio-volume-muted-symbolic", bx + bw - 25, by + bh - 24, 16, WHITE)
            tip = (bx + bw * .5, by + bh * .62)
            p.path([tip, (tip[0], tip[1] + 24), (tip[0] + 6, tip[1] + 18), (tip[0] + 15, tip[1] + 17)], rgba("#101014"), 1.5, True, lambda: p.box(tip[0] - 2, tip[1] - 2, 30, 34, WHITE))
        delay = {300: _("Почти сразу"), 600: _("Чуть подождать"), 1200: _("Через секунду")}.get(s["preview_delay"], "")
        return _("Включён") if on else _("Выключен"), [", ".join(on) if on else _("Плитки стоят спокойно"), delay if on else "", (_("Со звуком") if s["preview_sound"] else _("Без звука")) if on else ""], scene

    def saver(self):
        from . import light
        from .saver import chosen, picture
        s, on = self.app.settings, chosen(self.app.settings)
        if "pictures" not in self.more:
            self.more["pictures"] = {n: picture(n) for n in light.SCENES}

        def scene(p, x, w, h):
            shown = (on * 3)[:3]
            wide = min(w * .5, 210)
            tall = wide * .58
            for i, name in ((0, shown[0]), (2, shown[2]), (1, shown[1])):  # средняя картина впереди
                k = 1.0 if i == 1 else .8
                cw, ch = wide * k, tall * k
                cx = x + w / 2 + (i - 1) * wide * .56 * self.grow - cw / 2
                p.shadow(cx, (h - ch) / 2, cw, ch, 12, rgba("#000000", .45), 4, 18)
                p.snap.push_rounded_clip(rounded(cx, (h - ch) / 2, cw, ch, 12))
                p.snap.append_texture(self.more["pictures"][name], rect(cx, (h - ch) / 2, cw, ch))
                p.snap.pop()
        auto = f"{_('Включается сам')}: {number(s['saver_auto'])} {_('мин')}" if s["saver_auto"] else _("Включается кнопкой в плеере")
        return f"{_('Картин')}: {len(on)}", [auto, _("Цвета с обложки песни") if s["saver_tones"] == "cover" else _("У каждой картины свои цвета")], scene

    def net(self):
        hub = self.app.hub
        alive = [x for x in hub.servers if x.state == "on"]
        sums = {}
        for x in alive:
            for lib in x.libs:
                if lib.n and lib.content != "folders":
                    sums[lib.content] = sums.get(lib.content, 0) + lib.n
        top = max([*sums.values(), 1])
        rows = [(name, sums.get(k, 0) / top, number(sums.get(k, 0))) for k, name in (("movies", _("Фильмы")), ("shows", _("Сериалы")), ("music", _("Альбомы")))]
        big = plural(len(alive), "сервер на связи", "сервера на связи", "серверов на связи") if hub.servers else _("Серверов пока нет")
        return big, [f"{_('Подключено')}: {len(hub.servers)}", f"{_('Найдено рядом')}: {len(hub.found)}"], lambda p, x, w, h: self.bars(p, x, w, h, rows)

    def lampa(self):
        db, s = self.app.db, self.app.settings
        server = next((x for x in self.app.hub.servers if x.kind == "lampac"), None)
        on = bool(server and server.state == "on")
        stops = [("network-server-symbolic", _("Ваш Lampac"), on), ("mx-lampa-symbolic", _("Окно Lampa") if s["lampa_window"] else _("Каталог"), on),
                 ("mx-film-symbolic", _("Плеер страницы") if s["client_player"] == "page" else dict(outside.options()).get(s["film_player"], "Mediaris") if s["film_player"] != "app" else "Mediaris", on)]
        films = db.value("SELECT count(*) FROM lampa WHERE hidden=0 AND (own=1 OR position>60)") or 0
        return _("Сервер на связи") if on else _("Сервер не отвечает") if server else _("Сервер не подключён"), [
            f"{_('Фильмов на главной')}: {films}", f"{_('Запомнено источников')}: {db.value('SELECT count(*) FROM picks') or 0}"], lambda p, x, w, h: self.flow(p, x, w, h, stops)


def weigh_file(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def resident():
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


class SettingsDialog(Adw.Dialog):
    """Темы слева, поиск по всем настройкам, страница справа."""

    def __init__(self, window):
        super().__init__(title=_("Настройки"), content_width=window.fitted(1000, True), content_height=window.fitted(760))
        self.window, self.pages, self.boards, self.rows, self.goal = window, {}, {}, [], ""
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти настройку"), hexpand=True)
        self.search.connect("search-changed", lambda *_a: self._fill())
        self.names = Gtk.ListBox(css_classes=["navigation-sidebar", "mx-setnav"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.names.connect("row-activated", lambda _l, row: self._pick(row))
        self.names.set_header_func(self._head)
        side = Adw.ToolbarView(content=scrolled(box(box(voice.beside(window.app, self.search, True), margin_start=12, margin_end=12, margin_bottom=8), self.names, vertical=True)))
        side.add_top_bar(Adw.HeaderBar(title_widget=label(_("Настройки"), "mx-h2")))
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=160, hhomogeneous=False)
        self.title = label("", "mx-h2")
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar(title_widget=self.title))
        self.page = Adw.NavigationPage(title=_("Настройки"), child=view)
        self.split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(title=_("Настройки"), child=side), content=self.page, min_sidebar_width=236, max_sidebar_width=280, sidebar_width_fraction=.28)
        self.set_child(self.split)
        self.set_size_request(320, 300)
        self.add_css_class("mx-settings")
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 680px"))
        narrow.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(narrow)

    def add(self, key, *groups):
        """Страница темы: схема, ниже группы настроек."""
        _k, name, colors, _g = next(t for t in TOPICS if t[0] == key)
        page = Adw.PreferencesPage()
        top = Adw.PreferencesGroup()
        self.boards[key] = Board(self.window.app, key, colors)
        top.add(self.boards[key])
        page.add(top)
        for group in groups:
            page.add(group)
        self.pages[key] = page
        self.stack.add_named(page, key)

    def ready(self, goal=""):
        """Все страницы собраны: запоминаем, что на них есть, для поиска."""
        def walk(widget, key, trail):
            child = widget.get_first_child()
            while child:
                title = child.get_title() if isinstance(child, Adw.PreferencesRow) else ""
                if title:
                    self.rows.append((child, key, title, child.get_subtitle() if hasattr(child, "get_subtitle") else "", trail))
                walk(child, key, [*trail, child] if isinstance(child, Adw.ExpanderRow) else trail)
                child = child.get_next_sibling()
        for key, page in self.pages.items():
            walk(page, key, [])
        self._fill()
        self.set_focus(self.names)
        self.show(goal if goal in self.pages else TOPICS[0][0], bool(goal))

    def _head(self, row, before):
        group = getattr(row, "group", None)
        row.set_header(label(_(GROUPS[group]), "mx-side-title") if group is not None and group != getattr(before, "group", None) else None)

    def _fill(self):
        clear(self.names)
        words = base.fold(self.search.get_text()).split()
        if not words:
            for key, name, colors, group in TOPICS:
                if key in self.pages:
                    row = Gtk.ListBoxRow(child=box(Knob(key, colors), label(_(name), "mx-setname", cut=True), spacing=12))
                    row.key, row.group, row.target = key, group, None
                    self.names.append(row)
                    if key == self.goal:
                        self.names.select_row(row)
            return
        found = 0
        for widget, key, title, text, trail in self.rows:
            topic = next(t for t in TOPICS if t[0] == key)
            whole = base.fold(title, text or "", _(topic[1]))
            if all(w in whole for w in words) and widget.get_visible():
                row = Gtk.ListBoxRow(child=box(Knob(key, topic[2], 24), box(label(GLib.markup_escape_text(title).replace("&amp;", "&"), "mx-setname", wrap=True), label(_(topic[1]), "mx-note"), vertical=True), spacing=12))
                row.key, row.group, row.target = key, None, (widget, trail)
                self.names.append(row)
                found += 1
        if not found:
            self.names.append(Gtk.ListBoxRow(selectable=False, activatable=False, child=label(_("Ничего не нашлось"), "mx-note", xalign=.5)))

    def _pick(self, row):
        if not hasattr(row, "key"):
            return
        self.show(row.key)
        if row.target:
            widget, trail = row.target
            for parent in trail:
                parent.set_expanded(True)

            def lead():
                widget.child_focus(Gtk.DirectionType.TAB_FORWARD) or widget.grab_focus()
                widget.add_css_class("mx-found")
                GLib.timeout_add(1800, lambda: widget.remove_css_class("mx-found") or False)
                return False
            GLib.timeout_add(320, lead)

    def show(self, key, content=True):
        self.goal = key
        name = _(next(t[1] for t in TOPICS if t[0] == key))
        self.stack.set_visible_child_name(key)
        self.title.set_label(name)
        self.page.set_title(name)
        self.split.set_show_content(content)
        row = self.names.get_first_child()
        while row:
            if getattr(row, "key", "") == key and getattr(row, "target", None) is None:
                self.names.select_row(row)
            row = row.get_next_sibling()
