"""«Как смотреть» на странице фильма: онлайн через Lampac или торрентом. Видно, откуда придёт фильм, что лучшее нашлось и чего от этого ждать."""
from gi.repository import Adw, GLib, Gsk, Gtk

from .art import Canvas, fade, point, rgba
from .base import _, plural
from .premiere import Route
from .ui import box, clear, label, pill
from .watch import Scout, Sources, facts_of, is_torrent, launch, quality_text


class Health(Canvas):
    """Хватает ли раздающих: пять столбиков, как у мобильной связи."""
    __gtype_name__ = "MxHealth"

    def __init__(self, seeds):
        super().__init__(44, 24, valign=Gtk.Align.CENTER)
        self.level = sum(seeds >= n for n in (1, 5, 15, 40, 100))
        self.set_tooltip_text(health_text(seeds))

    def draw(self, paint, w, h):
        color = rgba(("#e5484d", "#e5484d", "#f0a020", "#2fbf71", "#2fbf71", "#2fbf71")[self.level])
        for i in range(5):
            tall = 6 + i * 4
            paint.box(i * 9, h - tall, 6, tall, color if i < self.level else fade(self.ink, .2), 2)


def health_text(seeds):
    return _("Раздающих много, пойдёт быстро") if seeds >= 40 else _("Раздающих хватает") if seeds >= 5 else _("Раздающих мало, может прерываться") if seeds else _("Сейчас никто не раздаёт")


def speed_text(size, seconds):
    """Какая связь нужна серверу, чтобы раздача шла без остановок: размер, делённый на длительность, и немного сверху."""
    if not size or not seconds or seconds < 300:
        return ""
    return f"{_('Нужно от')} {max(1, round(size * 8 / seconds / 1e6 * 1.25))} {_('Мбит/с')}"


class Duo(Gtk.Widget):
    """Две карточки одной высоты: рядом, а где тесно - друг под другом."""
    __gtype_name__ = "MxDuo"
    GAP, LEAST = 16, 760

    def __init__(self, *children):
        super().__init__(hexpand=True)
        self.children = children
        for c in children:
            c.set_parent(self)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return max(c.measure(orientation, -1)[0] for c in self.children), 1000, -1, -1
        side = for_size >= self.LEAST and len(self.children) > 1
        each = (for_size - self.GAP) // 2 if side else for_size
        tall = [c.measure(orientation, each)[1] for c in self.children]
        high = max(tall) if side else sum(tall) + self.GAP
        return high, high, -1, -1

    def do_size_allocate(self, w, h, _b):
        side, y = w >= self.LEAST and len(self.children) > 1, 0
        each = (w - self.GAP) // 2 if side else w
        for i, c in enumerate(self.children):
            c.measure(Gtk.Orientation.HORIZONTAL, -1)
            tall = c.measure(Gtk.Orientation.VERTICAL, each)[1]
            c.allocate(each, h if side else tall, -1, Gsk.Transform().translate(point(i * (each + self.GAP) if side else 0, 0 if side else y)))
            y += tall + self.GAP

    def do_dispose(self):
        for c in self.children:
            if c.get_parent() is self:
                c.unparent()


class Ways(Gtk.Box):
    """Две карточки рядом; в узком окне одна под другой."""
    __gtype_name__ = "MxWays"

    def __init__(self, app, server, film, item, episodes):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=22)
        self.app, self.server, self.film, self.item, self.episodes = app, server, film, item, list(episodes)
        self.scout, self.timer, self.asking, self.looks = None, 0, 0, {}
        episode = item["type"] == "episode"
        self.append(box(label(_("Как смотреть"), "mx-h2"), label(f"{item.season}×{item.episode or 0:02}  {item.title or ''}" if episode else "", "mx-note", cut=True, valign=Gtk.Align.END, margin_bottom=2, visible=episode), spacing=10))
        self.sides = {}
        for way in ("net", "torrent") if app.settings["lampac_torrents"] else ("net",):
            self.sides[way] = box(vertical=True, spacing=10, classes=["mx-way", f"mx-way-{way}"])
        self.append(Duo(*self.sides.values()))
        self.connect("map", lambda *_a: self._wake())
        self.connect("unmap", lambda *_a: self._sleep())
        self._draw()

    def _wake(self):
        if self.app.settings["lampac_scout"] and not self.asking and not self.scout:
            self.asking = GLib.timeout_add(700, self.look)  # пролистнули страницу мимо - сервер не тревожим

    def _sleep(self):
        for name in ("asking", "timer"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)
        if self.scout:
            self.scout.leave(self._later)
            self.scout = None

    def look(self):
        self.asking = 0
        if not self.scout and self.get_mapped():
            self.scout = Scout.of(self.app, self.server, self.film, self.item)
            self.scout.join(self._later)
            self._later()
        return False

    def _later(self):
        if not self.timer:
            self.timer = GLib.timeout_add(250, self._redraw)

    def _redraw(self):
        self.timer = 0
        self._draw()
        return False

    def _draw(self):
        for way, side in self.sides.items():
            torrent, c = way == "torrent", self.scout
            rows = c.ranked(way) if c else []
            rows = [v for v in rows if not v.broken]
            best = rows[0] if rows else None
            found = [r for r in c.found if not is_torrent(r)] if c and not torrent else []
            off = torrent and c and c.over and not c.torrents
            busy = bool(c and c.busy and not off)
            look = (bool(c), busy, off, id(best), best and best.was, len(rows), len(found), c and (c.checked, c.total) if busy and not best else 0, bool(c and c.problem))
            if self.looks.get(way) == look:
                continue
            self.looks[way] = look
            self._fill(way, side, rows, best, found, busy, off)

    def _fill(self, way, side, rows, best, found, busy, off):
        torrent, c = way == "torrent", self.scout
        clear(side)
        title = _("Торрент") if torrent else _("Онлайн через Lampac")
        if not c:
            state = _("ещё не искали")
        elif off:
            state = _("не включён")
        elif torrent:
            state = plural(len(rows), "раздача", "раздачи", "раздач") if rows else _("ищу…") if busy else _("не нашлось")
        else:
            state = plural(len(found), "источник", "источника", "источников") if found else f"{_('проверяю')} {c.checked} / {c.total}" if busy and c.total else _("ищу…") if busy else _("не нашлось")
        side.append(box(label(title, "mx-waytitle", cut=True, hexpand=True), label(state, "mx-waystate", valign=Gtk.Align.CENTER), spacing=10))
        live = bool(best) or busy
        if torrent:
            seeds = best.seeds if best and best.seeds is not None else 0
            stops = [("mx-network-symbolic", plural(seeds, "раздаёт", "раздают", "раздают") if best and best.seeds is not None else _("Раздающие")), ("mx-home-symbolic", _("Ваш сервер")), ("video-display-symbolic", _("Экран"))]
        else:
            seeds, stops = 0, [("mx-film-symbolic", best.name if best else _("Источник")), ("mx-lampa-symbolic", _("Ваш Lampac")), ("video-display-symbolic", _("Экран"))]
        side.append(Route(torrent, stops, seeds, live and not off))
        if best:
            side.append(self._best(best, torrent))
        elif off:
            side.append(label(_("На этом сервере торренты не включены. Их включает владелец сервера: нужны модули PidTor и TorrServer."), "mx-soft", wrap=True, vexpand=True))
        elif busy:
            side.append(box(Adw.Spinner(width_request=26, height_request=26), label(_("Ищу раздачи…") if torrent else _("Спрашиваю источники…"), "mx-soft"), spacing=12, vexpand=True, margin_top=10, margin_bottom=10))
        elif c:
            side.append(label(c.problem or (_("Раздач этого фильма не нашлось") if torrent else _("Ни один источник этого не нашёл")), "mx-soft", wrap=True, vexpand=True))
        else:
            side.append(label(_("Фильм скачивает по частям ваш сервер, а вы смотрите сразу") if torrent else _("Источники и озвучки, которые отдаёт ваш сервер"), "mx-soft", wrap=True, vexpand=True))
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=4)
        if best:
            buttons.append(pill(_("Смотреть торрент") if torrent else _("Смотреть онлайн"), lambda: self._play(best), "mx-waygo", icon="media-playback-start-symbolic"))
            buttons.append(pill(f"{_('Все раздачи')} ({len(rows)})" if torrent else _("Все варианты"), lambda: self._choose(way)))
        elif not c:
            buttons.append(pill(_("Найти"), self.look, "mx-waygo", icon="system-search-symbolic"))
        elif not torrent and not busy and c.unclear:
            buttons.append(pill(_("Похожие названия"), lambda: self._choose("")))
        if buttons.get_first_child():
            side.append(buttons)
        side.append(label(_("Начнётся не сразу: сервер сначала собирает файл. Пока смотрите, он раздаёт скачанное другим.") if torrent else _("Начинается сразу, на диск ничего не скачивается."), "mx-note", wrap=True))

    def _best(self, v, torrent):
        step = Sources._step(v)
        text = quality_text(v.height)
        mark = label(text if v.sure else f"≈{text}" if text else "?", "mx-quality", f"mx-q-{step}", "mid", xalign=.5, valign=Gtk.Align.CENTER)
        speed = speed_text(v.size, self.item.duration or self.film.duration) if self.item["type"] == "movie" else ""
        facts = box(spacing=10)
        if torrent:
            if v.seeds is not None:
                facts.append(Health(v.seeds))
            facts.append(label("  ·  ".join(x for x in (facts_of(v, False), speed) if x), "mx-note", wrap=True, lines=2, hexpand=True))
        else:
            facts.append(label(v.note or v.name, "mx-note", cut=True))
        return box(mark, box(label(_("Как в прошлый раз") if v.was else _("Лучшее из найденного"), "mx-why", cut=True), label(v.voice or _("Озвучка не указана"), "mx-title", cut=True, tooltip_text=v.voice), facts, vertical=True, spacing=3, hexpand=True, valign=Gtk.Align.CENTER), spacing=16, vexpand=True)

    def _play(self, v):
        for side in self.sides.values():
            side.set_sensitive(False)
        GLib.timeout_add(1500, lambda: [side.set_sensitive(True) for side in self.sides.values()] and False)
        launch(self.app, self.server, self.film, self.item, self.episodes, v, fail=lambda: (self.looks.clear(), self._later()))

    def _choose(self, way):
        Sources(self.app, self.server, self.film, self.item, self.episodes, False, way).present(self.app.window)
