"""Раздел «Сеть»: домашние серверы и общие папки, карта дома, страницы фильмов и сериалов."""
import math
import time

from gi.repository import Adw, Gdk, GLib, Gsk, Gtk

from . import find, hall, lampa, later, outside, premiere, talk, trailer, voice
from .art import Canvas, dark, fade, moving, point, rect, rgba, rounded, stop
from . import base
from .base import _, clock, number, plural, span
from .hub import ask
from .preview import Peek
from .person import open_person
from .scenes import hidden
from .watch import is_torrent, picked
from .ways import Ways
from .servers import KINDS, QUALITIES, Item
from .ui import (Card, Chips, Grid, Page, box, clamp, clear, context, empty, icon_button, label, menu_popover, pill, scrolled, section,
                 shelf)

ICONS = {"movies": "mx-film-symbolic", "shows": "mx-tv-symbolic", "music": "mx-music-symbolic", "folders": "folder-symbolic"}
TINT = {"movies": ("#4d7dff", "#35c8ff"), "shows": ("#12b886", "#8fdc5a"), "music": ("#ff4f81", "#ff8f5a"), "folders": ("#7c6cf5", "#b196ff")}


def kind_name(kind):
    return _(KINDS[kind][0])


def item_icon(item):
    return {"album": "mx-album-symbolic", "artist": "mx-artist-symbolic", "track": "mx-music-symbolic", "folder": "folder-symbolic",
            "library": "folder-symbolic"}.get(item["type"], "mx-film-symbolic")


def note_of(item):
    if item["type"] == "episode":
        return f"{_('Сезон')} {item.season}, {_('серия')} {item.episode}"
    if item["type"] in ("album", "track"):
        return item.artist or (plural(item.n, "песня", "песни", "песен") if item.n else "")
    if item["type"] == "show":
        return " · ".join(x for x in (str(item.year or ""), plural(item.n, "серия", "серии", "серий") if item.n else "") if x)
    if item["type"] == "folder":
        return plural(item.n, "объект", "объекта", "объектов") if item.n else ""
    return " · ".join(x for x in (str(item.year or ""), span(item.duration) if item.duration else "") if x)


def part_of(item):
    if item.watched:
        return 1.0
    if item["type"] in ("show", "season") and item.n:
        return (item.seen or 0) / item.n
    return (item.position or 0) / item.duration if item.duration else 0.0


def peek_of(app, item):
    """Предпросмотр фильма или серии; сериал и альбом не показываем - у них нет одного видео."""
    if not item.playable:
        return None
    server = app.hub.get(item["server"])
    if not server or server.state == "off":
        return None
    if server.kind == "lampac":  # источник ещё не выбран: показываем кадр, оценку и о чём фильм
        return Peek("", item.title, " · ".join(x for x in (str(item.year or ""), f"★ {item.rating:.1f}" if item.rating else "") if x), item.summary or "", 0,
                    item.wide or item.cover or "")
    title = item.show if item["type"] == "episode" else item.title
    note = f"{item.season}×{item.episode or 0:02} · {item.title}" if item["type"] == "episode" else note_of(item)
    if server.kind == "lampac":  # видео на сервере нет, а та же картинка крупнее ничего не добавит
        return None
    left = (item.duration or 0) - (item.position or 0)
    more = f"{_('Осталось')} {span(left)}" if (item.position or 0) > 30 else (item.summary or "")
    return Peek("", title, note, more, part_of(item) if not item.watched else 0, item.wide or item.cover or "", find=lambda: server.stream(item, 0),
                start=item.position if (item.position or 0) > 30 else 0)


def put(card, item, shelf_=False):
    episode = item["type"] == "episode"
    title = item.show if episode and shelf_ else f"{item.episode}. {item.title}" if episode else item.title
    note = note_of(item) if not episode or shelf_ else span(item.duration) if item.duration else ""
    wide = card.cover.ratio > 1.2
    image = item.wide if wide else item.cover
    card.cover.icon = item_icon(item)
    card.put(item, image or item.cover or item.wide, title, note, part_of(item), item.quality or "",
             ("✓" if item.watched and item.playable else clock(item.duration) if wide and item.duration else ""))


def make_card(app, item, width=150, ratio=2 / 3, going=False, action=None):
    lampac = str(item["id"])[:1] in "mt" and getattr(app.hub.get(item["server"]), "kind", "") == "lampac"
    card = Card(app, width, ratio, item_icon(item), fixed=True, radius=app.settings["hall_round"] if lampac else 12, menu=lambda r: item_menu(app, r), peek=lambda r: peek_of(app, r))
    put(card, item, True)
    if lampac and not app.settings["hall_names"] and not going:
        card.title.get_parent().set_visible(False)
        card.set_tooltip_text(item.title)
    card.set_cursor(Gdk.Cursor.new_from_name("pointer"))
    card.set_focusable(True)
    go = action or (lambda: start(app, item)) if going else (lambda: open_item(app, item))
    click = Gtk.GestureClick(button=1)
    click.connect("released", lambda *_a: go())
    card.add_controller(click)
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and (go() or True))
    card.add_controller(keys)
    return card


def start(app, item, restart=False, quality=None):
    """Фильм - сразу, серию - вместе со всем сериалом, чтобы следующая включилась сама."""
    server = app.hub.get(item["server"])
    if not server:
        return app.toast(_("Этот сервер отключён"))
    if server.kind == "lampac":
        return start_lampac(app, server, item, restart)
    if item["type"] != "episode" or not item.showid:
        return app.hub.play(server, [item], 0, restart, quality)

    def done(rows):
        at = next((i for i, r in enumerate(rows) if r["id"] == item["id"]), None)
        app.hub.play(server, rows if at is not None else [item], at or 0, restart, quality)
    ask(app, lambda: server.children(server.item(id=item.showid, type="show")), done)


def start_lampac(app, server, item, restart=False):
    from .watch import watch
    episode = item["type"] == "episode"

    def work():
        film = server.details(server.item(id=item.showid, type="show") if episode else item)
        return film, server.children(film) if film["type"] == "show" else []

    def done(result):
        film, episodes = result
        goal = item if episode or film["type"] == "movie" else next_episode(app.hub.overlay(episodes))
        if goal:
            watch(app, server, film, goal, episodes, restart)
    ask(app, work, done)


def next_episode(rows):
    """Что смотреть дальше: начатая серия, иначе первая после последней просмотренной."""
    begun = [r for r in rows if (r.position or 0) > 30 and not r.watched]
    if begun:
        return begun[-1]
    last = max((i for i, r in enumerate(rows) if r.watched), default=-1)
    return rows[last + 1] if last + 1 < len(rows) else rows[0] if rows else None


def open_item(app, item):
    w, server = app.window, app.hub.get(item["server"])
    if not server:
        return app.toast(_("Этот сервер отключён"))
    kind = item["type"]
    if kind in ("movie", "show", "episode", "season"):
        w.push(FilmPage(app, server, item))
    elif kind == "album":
        w.push(AlbumPage(app, server, item))
    elif kind in ("folder", "library", "artist"):
        w.push(LibraryPage(app, server, item))
    else:
        app.hub.play(server, [item])


def item_menu(app, item):
    server = app.hub.get(item["server"])
    if not server:
        return []
    rows = []
    if item.playable or item["type"] == "track":
        rows.append(("media-playback-start-symbolic", _("Смотреть") if item.playable else _("Играть"), lambda: start(app, item)))
    if item.playable and (item.position or 0) > 30:
        rows.append(("view-refresh-symbolic", _("С начала"), lambda: start(app, item, True)))
    if item.playable:
        rows.append(("video-display-symbolic", _("Открыть в другом плеере…"), lambda: outside.ask(app, lambda: start(app, item))))
        rows.append(("object-select-symbolic", _("Не просмотрено") if item.watched else _("Просмотрено"),
                     lambda: app.hub.mark(server, [item], not item.watched, app.window.refresh_page)))
    if later.subject(app, item):
        on = later.has(app, item)
        rows.append(("object-select-symbolic" if on else "bookmark-new-symbolic", _("Убрать из «Буду смотреть»") if on else _("Буду смотреть"), lambda: later.toggle(app, item)))
    if item["type"] == "episode" and item.showid:
        rows.append(("mx-tv-symbolic", _("О сериале"), lambda: open_item(app, server.item(id=item.showid, type="show", title=item.show))))
    return rows


# ---- карта дома -----------------------------------------------------------------

class NetMap(Canvas):
    """Компьютер в центре, вокруг - ваши серверы и те, что нашлись рядом. По линиям бежит то, что сейчас играет."""
    __gtype_name__ = "MxNetMap"

    def __init__(self, app):
        super().__init__(300, 236, valign=Gtk.Align.CENTER)
        self.app, self.over, self.places = app, None, []
        self.born = time.monotonic()
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._tip)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self._aim(x, y))
        motion.connect("leave", lambda *_a: self._aim(-1, -1))
        self.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, x, y: self._click(x, y))
        self.add_controller(click)

    def do_measure(self, orientation, for_size):
        return (250, 430, -1, -1) if orientation == Gtk.Orientation.HORIZONTAL else (236, 236, -1, -1)

    def _hit(self, x, y):
        return next((n for n, nx, ny, r in self.places if (x - nx) ** 2 + (y - ny) ** 2 < (r + 8) ** 2), None)

    def _aim(self, x, y):
        over = self._hit(x, y)
        if over is not self.over:
            self.over = over
            self.set_cursor_from_name("pointer" if over is not None else None)
            self.queue_draw()

    def _click(self, x, y):
        node = self._hit(x, y)
        if isinstance(node, dict):
            self.app.window.connect_server(node)
        elif node is not None:
            open_server(self.app, node)

    def _tip(self, _w, x, y, _k, tip):
        node = self._hit(x, y)
        if node is None:
            return False
        tip.set_text(f"{node['name']} · {kind_name(node['kind'])}. {_('Подключить')}" if isinstance(node, dict) else state_text(node))
        return True

    def draw(self, paint, w, h):
        hub, now = self.app.hub, time.monotonic()
        ink, cx, cy = self.ink, w / 2, h / 2
        grow = min(1, (now - self.born) / .9)
        grow = 1 - (1 - grow) ** 3
        ry, rx = h * .37, min(w * .4, h * .92)
        for k in (.42, .72, 1.02):
            self._oval(paint, cx, cy, rx * k * grow, ry * k * grow, fade(ink, .17 if k < 1 else .1))
        if hub.searching:  # радар: волна уходит от компьютера, пока идёт поиск
            for shift in (0, .5):
                k = (now * .55 + shift) % 1
                self._oval(paint, cx, cy, rx * 1.15 * k, ry * 1.15 * k, fade(self.accent, .55 * (1 - k)), 2)
        nodes = [*hub.servers, *hub.found[:max(0, 9 - len(hub.servers))]]
        self.places = []
        p = self.app.player
        playing = p.current.extra.get("server") if p.current and not p.paused else None
        for i, node in enumerate(nodes):
            mine = not isinstance(node, dict)
            a = -math.pi * .82 + i * 2 * math.pi / max(3, len(nodes))
            k = (.86 if mine else 1.0) * grow
            x, y = cx + rx * k * math.cos(a), cy + ry * k * math.sin(a) * .98
            kind = node.kind if mine else node["kind"]
            first, second = (rgba(c) for c in KINDS[kind][1])
            off = mine and node.state == "off"
            r = (21 if mine else 14) + (3 if node is self.over else 0)
            if mine:
                self._link(paint, cx, cy, x, y, fade(ink if off else first, .18 if off else .75), node is playing, now, second)
                paint.shadow(x - r, y - r, 2 * r, 2 * r, r, fade(first, 0 if off else .55), 2, 14)
                snap = paint.snap
                snap.push_rounded_clip(rounded(x - r, y - r, 2 * r, 2 * r, r))
                snap.append_linear_gradient(rect(x - r, y - r, 2 * r, 2 * r), point(x - r, y - r), point(x + r, y + r),
                                            [stop(0, rgba("#8b8b95") if off else first), stop(1, rgba("#6d6d77") if off else second)])
                snap.pop()
                if node.busy:
                    turn = now * .8 % 1
                    paint.ring(x, y, r + 5, 2.5, [(turn, min(1, turn + .3), self.accent)])
            else:
                paint.box(x - r, y - r, 2 * r, 2 * r, fade(ink, .10), r)
                paint.frame(x - r, y - r, 2 * r, 2 * r, fade(first, .9), r, 1.5)
            white = rgba("#ffffff") if mine else ink
            if kind == "share":
                paint.icon("folder-symbolic", x - r * .5, y - r * .5, r, white)
            else:
                paint.text(KINDS[kind][2], x, y - r * .72, r * 1.05, white, 800, .5)
            name = node.title if mine else node["name"]
            paint.text(paint.layout(name if len(name) < 16 else name[:15] + "…", 11.5, 600 if mine else 500), x, y + r + 3 if y > cy - 8 else y - r - 19, 11.5,
                       fade(ink, .95 if mine and not off else .6), align=.5)
            self.places.append((node, x, y, r))
        beat = .5 + .5 * math.sin(now * 2)
        paint.dot(cx, cy, 34 + 3 * beat, fade(self.accent, .14))
        paint.dot(cx, cy, 27, self.accent)
        paint.icon("computer-symbolic", cx - 13, cy - 13, 26, rgba("#ffffff"))

    @staticmethod
    def _oval(paint, x, y, rx, ry, color, width=1.2):
        if rx < 2 or ry < 2:
            return
        shape = Gsk.RoundedRect()
        corner = point(0, 0)
        corner = type(rect(0, 0, 1, 1).size)()
        corner.init(rx, ry)
        shape.init(rect(x - rx, y - ry, 2 * rx, 2 * ry), corner, corner, corner, corner)
        paint.snap.append_border(shape, [width] * 4, [color] * 4)

    @staticmethod
    def _link(paint, x1, y1, x2, y2, color, busy, now, bright):
        snap, length = paint.snap, math.hypot(x2 - x1, y2 - y1)
        snap.save()
        snap.translate(point(x1, y1))
        snap.rotate(math.degrees(math.atan2(y2 - y1, x2 - x1)))
        snap.append_linear_gradient(rect(26, -1, max(1, length - 26), 2), point(26, 0), point(length, 0), [stop(0, fade(color, .2)), stop(1, color)])
        if busy:
            for i in range(4):  # поток идёт от сервера к вам
                x = length - ((now * 46 + i * length / 4) % length)
                paint.dot(x, 0, 3.2, bright)
        snap.restore()


class NetHero(Gtk.Grid):
    def __init__(self, app, page):
        from .home import Sky
        super().__init__(css_classes=["mx-hero"], overflow=Gtk.Overflow.HIDDEN)
        self.app = app
        sky = Sky(app)
        sky.set_vexpand(True)
        self.attach(sky, 0, 0, 1, 1)
        self.date, self.hello, self.line = label(_("ПРОСМОТР ПО СЕТИ"), "mx-herodate"), label("", "mx-hello", wrap=True), label("", "mx-herotext", wrap=True)
        self.totals = Adw.WrapBox(child_spacing=18, line_spacing=6, margin_top=4)
        self.find = pill("", app.hub.discover, icon="system-search-symbolic")
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=12)
        self.main = pill(_("Подключить сервер"), lambda: app.window.connect_server(), "suggested-action", icon="list-add-symbolic")
        buttons.append(self.main)
        buttons.append(self.find)
        self.client = pill(_("Окно Lampa"), app.show_client, icon="mx-pip-symbolic")
        buttons.append(self.client)
        words = box(self.date, self.hello, self.line, self.totals, buttons, vertical=True, spacing=6, hexpand=True, valign=Gtk.Align.CENTER)
        self.clock = NetMap(app)
        self.attach(box(words, self.clock, spacing=16, margin_start=32, margin_end=18, margin_top=16, margin_bottom=16), 0, 0, 1, 1)

    def fill(self):
        hub = self.app.hub
        alive = [s for s in hub.servers if s.state == "on"]
        many = len(hub.servers)
        self.client.set_visible(any(s.kind == "lampac" for s in hub.servers))
        self.hello.set_label(_("Кино со всего дома") if not many else plural(len(alive), "сервер на связи", "сервера на связи", "серверов на связи"))
        if hub.searching:
            text = _("Слушаю домашнюю сеть…")
        elif hub.found:
            text = f"{_('Рядом нашлось')}: {len(hub.found)}. " + _("Щёлкните по кружку, чтобы подключить")
        elif many:
            text = _("Всё, что нашлось рядом, уже подключено")
        else:
            text = base.plain(_("Plex, Jellyfin, Emby, Lampac, Navidrome, DLNA и общие папки"))
        self.line.set_label(text)
        self.find.get_child().set_label(_("Ищу…") if hub.searching else _("Найти снова") if hub.searched else _("Найти рядом"))
        self.find.set_sensitive(not hub.searching)
        clear(self.totals)
        sums = {}
        for s in alive:
            for lib in s.libs:
                if lib.n and lib.content != "folders" and lib["id"] != "lists":
                    sums[lib.content] = sums.get(lib.content, 0) + lib.n
        words = {"movies": ("фильм", "фильма", "фильмов", "video"), "shows": ("сериал", "сериала", "сериалов", "tv"),
                 "music": ("альбом", "альбома", "альбомов", "music")}
        for kind, (one, few, lots, ink) in words.items():
            if sums.get(kind):
                self.totals.append(box(Gtk.Image(icon_name="media-record-symbolic", pixel_size=11, css_classes=[f"mx-ink-{ink}"]),
                                       label(plural(sums[kind], one, few, lots), "mx-herotext"), spacing=6))


def state_text(server):
    if server.busy and not server.state:
        return f"{kind_name(server.kind)} · {_('подключаюсь…')}"
    if server.state == "on":
        return f"{kind_name(server.kind)} · {_('на связи')}, {server.ms} {_('мс')}"
    return f"{kind_name(server.kind)} · {server.problem or _('не отвечает')}"


class Badge(Canvas):
    """Цветной знак вида сервера."""
    __gtype_name__ = "MxNetBadge"

    def __init__(self, kind, size=46, off=False):
        super().__init__(size, size, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.kind, self.off = kind, off

    def draw(self, paint, w, h):
        a, b = (rgba(c) for c in (("#8b8b95", "#6d6d77") if self.off else KINDS[self.kind][1]))
        paint.snap.push_rounded_clip(rounded(0, 0, w, h, w * .28))
        paint.snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w, h), [stop(0, a), stop(1, b)])
        paint.snap.pop()
        if self.kind == "share":
            paint.icon("folder-remote-symbolic", w * .24, h * .24, w * .52, rgba("#ffffff"))
        else:
            paint.text(KINDS[self.kind][2], w / 2, h * .5 - w * .36, w * .52, rgba("#ffffff"), 800, .5)


class LibTile(Canvas):
    """Библиотека: коллаж из её обложек, название и сколько всего."""
    __gtype_name__ = "MxLibTile"

    def __init__(self, app, lib, action):
        super().__init__(210, 124, hexpand=True, focusable=True)
        self.app, self.lib, self.hover = app, lib, 0
        self.pictures = {}
        for i, uri in enumerate((lib.covers or [])[:4]):
            ready = app.images.get(uri, lambda t, i=i: self._ready(i, t))
            if ready:
                self.pictures[i] = ready
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        self.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        self.update_property([Gtk.AccessibleProperty.LABEL], [lib.title])
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: action())
        self.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Return, Gdk.KEY_space) and (action() or True))
        self.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_a: self._glow(1))
        motion.connect("leave", lambda *_a: self._glow(0))
        self.add_controller(motion)

    def _ready(self, i, texture):
        self.pictures[i] = texture
        self.queue_draw()

    def _glow(self, goal):
        def flow(v):
            self.hover = v
            self.queue_draw()
        self._lift = Adw.TimedAnimation.new(self, self.hover, goal, 200, Adw.CallbackAnimationTarget.new(flow))
        self._lift.play()

    def draw(self, paint, w, h):
        a, b = (rgba(c) for c in TINT[self.lib.content or "folders"])
        paint.shadow(0, 0, w, h, 18, fade(a, .22 + .3 * self.hover), 4, 12 + 10 * self.hover)
        snap = paint.snap
        snap.push_rounded_clip(rounded(0, 0, w, h, 18))
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w, h), [stop(0, a), stop(1, b)])
        size = h * .62
        for i in sorted(self.pictures, reverse=True):  # обложки веером справа
            picture = self.pictures[i]
            tall = size * min(1.5, picture.get_height() / max(1, picture.get_width()))
            snap.save()
            snap.translate(point(w - 50 - i * (22 + 5 * self.hover), h * .60))
            snap.rotate(10 - i * 9)
            paint.shadow(-size / 2, -tall / 2, size, tall, 8, rgba("#000000", .45), 2, 8)
            snap.push_rounded_clip(rounded(-size / 2, -tall / 2, size, tall, 8))
            snap.append_scaled_texture(picture, Gsk.ScalingFilter.TRILINEAR, rect(-size / 2, -tall / 2, size, tall))
            snap.pop()
            snap.restore()
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w * .8, 0), [stop(0, fade(a, .95)), stop(.45, fade(a, .75)), stop(1, fade(a, 0))])
        white = rgba("#ffffff")
        paint.icon(ICONS[self.lib.content or "folders"], 16, 15, 20, white)
        paint.text(self.lib.title or "", 16, h - (58 if self.lib.n else 40), 17, white, 700, width=w * .62)
        if self.lib.n:
            paint.text(number(self.lib.n), 16, h - 35, 17, fade(white, .85), 400)
        snap.pop()


def flow(children, columns=4, least=1):
    out = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=columns, min_children_per_line=least, homogeneous=True,
                      column_spacing=14, row_spacing=14, margin_top=4)
    for child in children:
        out.append(Gtk.FlowBoxChild(child=child, focusable=False))
    return out


def open_server(app, server, inside=False):
    """Библиотеки сервера. Lampac по настройке открывается страницей Lampa в своём окне, inside - каталог в самой программе."""
    if server.kind == "lampac" and server.state != "off" and app.settings["lampa_window"] and not inside:
        return app.show_client()
    if server.state == "off" and server.kind == "share":
        return app.window.mount_share(server)
    if server.state == "off":
        app.hub.load(server)
        return app.toast(f"{server.title}: {server.problem}", _("Войти заново"), lambda: app.window.connect_server(
            {"kind": server.kind, "name": server.name, "url": server.url, "extra": server.extra}))
    app.window.push(ServerPage(app, server))


def server_menu(app, server):
    own = [("mx-pip-symbolic", _("Открыть окно Lampa"), app.show_client),
           ("mx-film-symbolic", _("Каталог в программе"), lambda: open_server(app, server, True))] if server.kind == "lampac" else []
    return own + [("view-refresh-symbolic", _("Обновить"), lambda: app.hub.load(server)),
            ("document-edit-symbolic", _("Переименовать"), lambda: app.window._ask_name(_("Имя сервера"), server.title,
                                                                                         lambda t: app.hub.rename(server, t))),
            ("dialog-password-symbolic", _("Войти заново"), lambda: app.window.connect_server(
                {"kind": server.kind, "name": server.name, "url": server.url, "extra": server.extra})), None,
            ("user-trash-symbolic", _("Отключить сервер"), lambda: remove(app, server))]


def remove(app, server):
    row = {"kind": server.kind, "name": server.name, "url": server.url, "user": server.user, "token": server.token, "extra": server.extra}
    app.hub.remove(server)
    app.toast(f"{_('Сервер отключён')}: {server.title}", _("Вернуть"), lambda: app.hub.add(row))


class Net(Page):
    """Первая страница раздела."""

    def __init__(self, app):
        super().__init__(app, _("Сеть"), "net")
        self.body = box(vertical=True)
        self.scroll = scrolled(clamp(self.body, 1500))
        self.put(self.scroll)
        self.hero = None
        self.header.pack_end(icon_button("list-add-symbolic", _("Подключить сервер"), lambda: app.window.connect_server(), ["circular"]))
        self.header.pack_end(icon_button("view-refresh-symbolic", _("Обновить"), lambda: (app.hub.refresh(True), app.hub.discover()), ["circular"]))
        app.hub.watchers.append(self._later)
        self._wait = 0
        self.connect("map", lambda *_a: self._shown())

    def _shown(self):
        hub = self.app.hub
        self.refresh()
        hub.refresh()
        if not hub.searched and not hub.searching:
            hub.discover(False)

    def _later(self):
        """Серверы отвечают один за другим: перерисовываем не чаще раза в четверть секунды."""
        if not self._wait and self.get_mapped():
            def go():
                self._wait = 0
                if self.get_mapped():
                    self.refresh()
                return False
            self._wait = GLib.timeout_add(250, go)

    def refresh(self):
        app, hub = self.app, self.app.hub
        spot = self.scroll.get_vadjustment().get_value()
        if not self.hero:
            self.hero = NetHero(app, self)
            self.body.append(self.hero)
        while self.hero.get_next_sibling():
            self.body.remove(self.hero.get_next_sibling())
        self.hero.fill()
        going = [i for s in hub.servers if s.state == "on" for what, _t, rows in s.parts if what == "going" for i in rows]
        own = [i for i in hub.going(12) if not (hub.get(i["server"]) and hub.get(i["server"]).reports)]
        if own or going:
            self.body.append(section(_("Продолжить просмотр"), shelf([make_card(app, i, 248, 16 / 9, True) for i in (own + going)[:20]])))
        if hub.servers:
            self.body.append(section(_("Мои серверы"), flow([self._server(s) for s in hub.servers])))
        if hub.found:
            self.body.append(section(_("Найдены рядом"), flow([self._found(f) for f in hub.found])))
        for s in hub.servers:
            for what, title, rows in s.parts:
                if what == "new" and rows and s.state == "on":
                    self.body.append(section(title, self._shelf(rows), (_("Открыть"), lambda s=s: open_server(app, s, True)), s.title))
        if not hub.servers:
            self.body.append(section(_("Что можно подключить"), flow([self._offer(*o) for o in (
                ("plex", _("Вход через сайт Plex, все ваши серверы подключатся сразу")), ("jellyfin", _("По коду или по имени и паролю")),
                ("emby", _("По имени и паролю")), ("subsonic", _("Музыка: Navidrome, Gonic, Airsonic и другие")),
                ("lampac", _("Свой сервер для кино: по адресу дома или по ссылке")), ("dlna", _("Телевизоры, роутеры и NAS находятся сами")), ("share", "SMB, NFS, SFTP, FTP, WebDAV")) if o[0] != "lampac" or base.lampa()], 3)))
        GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(spot) and False)

    def _shelf(self, rows):
        music = rows[0]["type"] == "album"
        return shelf([make_card(self.app, i, 164 if music else 150, 1 if music else 2 / 3) for i in rows])

    def _tile(self, badge, title, note, action, tail=None, tip=""):
        words = box(label(title, "mx-title", cut=True), label(note, "mx-note", wrap=True, lines=2, cut=True), vertical=True, spacing=2, hexpand=True,
                    valign=Gtk.Align.CENTER)
        tile = Gtk.Button(css_classes=["flat", "mx-tile"], child=box(badge, words, tail, spacing=14))
        tile.set_size_request(270, 82)
        tile.connect("clicked", lambda *_a: action())
        return tile

    def _server(self, s):
        off = s.state == "off"
        libs = " · ".join(f"{lib.title} {number(lib.n)}" for lib in s.libs[:3] if lib.n)
        tail = Adw.Spinner(width_request=18, height_request=18) if s.busy else None
        tile = self._tile(Badge(s.kind, off=off), s.title, state_text(s) + (f"\n{libs}" if libs and not off else ""), lambda: open_server(self.app, s), tail)
        context(tile, lambda: server_menu(self.app, s))
        return tile

    def _found(self, f):
        kind = {"smb": "SMB", "nfs": "NFS", "sftp": "SFTP", "dav": "WebDAV", "davs": "WebDAV"}.get(f["extra"].get("proto"), "")
        return self._tile(Badge(f["kind"]), f["name"], kind_name(f["kind"]) + (f" · {kind}" if kind else ""),
                          lambda: self.app.window.connect_server(f), Gtk.Image(icon_name="list-add-symbolic"))

    def _offer(self, kind, note):
        return self._tile(Badge(kind), kind_name(kind), note, self.app.hub.discover if kind == "dlna" else
                          lambda: self.app.window.connect_server({"kind": kind, "name": "", "url": "", "extra": {}}))


# ---- страницы сервера ------------------------------------------------------------------

def headliners(server):
    """Что показать в афише сервера: новинки, по очереди фильм и сериал. Без картинки в афишу не попадают."""
    if server.kind not in ("plex", "jellyfin", "emby", "lampac"):
        return []
    lists = [[r for r in rows if r["type"] in ("movie", "show") and (r.back or r.wide)] for what, _t, rows in server.parts if what == "new"]
    out = [rows[i] for i in range(8) for rows in lists if i < len(rows)]
    return list({r["id"]: r for r in out}.values())[:8]


def sign(app, server, glass=False):
    """Подпись сервера: знак, название и что на нём есть. Скорость, вход и версия - в подсказке, действия - по щелчку."""
    sums = {}
    for lib in server.libs:
        if lib.n and lib.content in ("movies", "shows", "music") and server.kind != "lampac":
            sums[lib.content] = sums.get(lib.content, 0) + lib.n
    words = {"movies": ("фильм", "фильма", "фильмов"), "shows": ("сериал", "сериала", "сериалов"), "music": ("альбом", "альбома", "альбомов")}
    has = " · ".join(plural(sums[k], *words[k]) for k in words if k in sums)
    live = label("●", "mx-signon" if server.state == "on" else "mx-signoff", valign=Gtk.Align.CENTER)
    row = box(Badge(server.kind, 30 if glass else 52), box(label(server.title, "mx-signname" if glass else "mx-big", cut=True), label(has, "mx-note", "numeric", cut=True, visible=bool(has)),
              vertical=True, valign=Gtk.Align.CENTER), live, spacing=12)
    button = Gtk.Button(child=row, css_classes=["mx-sign", "mx-billkey"] if glass else ["flat", "mx-sign"], tooltip_text="\n".join(
        x for x in (state_text(server), server.extra.get("login") or "", server.extra.get("version") or "") if x))
    button.connect("clicked", lambda b: menu_popover(b, server_menu(app, server)))
    return button


class ServerPage(Page):
    def __init__(self, app, server):
        super().__init__(app, server.title)
        self.server, self.poster = server, None
        self.top, self.place, self.body = box(vertical=True), box(vertical=True), box(vertical=True)
        self.found = box(vertical=True, visible=False)
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти фильм или сериал") if server.kind == "lampac" else _("Найти на этом сервере"), css_classes=["mx-search"], hexpand=True, visible=False,
                                      margin_top=10, margin_bottom=4)
        self.search.set_search_delay(400)
        self.search.connect("search-changed", lambda *_a: self._find())
        self.asked, self.look = 0, None
        line = voice.beside(app, self.search)
        self.owned = find.Results(app, lambda: None, ("lampac",), True) if server.kind == "lampac" else None  # «зачем искать в Lampac, если это есть у вас»
        if self.owned:
            self.owned.set_visible(False)
        self.put(scrolled(clamp(box(self.top, self.place, clamp(line, 820), self.owned and clamp(self.owned, 820), self.found, self.body, vertical=True), 1760 if server.kind == "lampac" else 1500)))
        more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, server_menu(app, self.server)), ["circular"])
        self.header.pack_end(more)
        self.connect("map", lambda *_a: (app.hub.watchers.append(self._changed), hall.watchers.append(self._dressed), later.watchers.append(self.refresh), self._dress(), self.refresh()))
        self.connect("unmap", lambda *_a: (app.hub.watchers.remove(self._changed), hall.watchers.remove(self._dressed), later.watchers.remove(self.refresh), server.kind == "lampac" and app.window.untint(self)))

    def _changed(self):
        if self.get_mapped():
            self.refresh()

    def _dress(self):
        if self.server.kind == "lampac":
            hall.dress(self.app, self)

    def _dressed(self):
        self._dress()
        self.refresh()

    def _find(self):
        """Поиск прямо на странице: пока в поле что-то есть, вместо полок - находки."""
        text = self.search.get_text().strip()
        self.asked += 1
        token, on = self.asked, len(text) > 1
        self.found.set_visible(on)
        self.place.set_visible(not on)
        if self.owned:
            self.owned.search(text, self.search.wish) if on else self.owned.reset()
            self.search.wish = ""
        self.body.set_visible(not on)
        if not on:
            return
        if not self.found.get_first_child():
            self.found.append(Adw.Spinner(width_request=40, height_request=40, margin_top=60, halign=Gtk.Align.CENTER))

        def show(rows, problem=""):
            if token != self.asked:
                return
            clear(self.found)
            rows = [r for r in rows if r["type"] in ("movie", "show", "episode", "album", "artist", "track", "video")]
            if not rows:
                return self.found.append(empty("system-search-symbolic", _("Ничего не нашлось"), problem or _("Попробуйте другое название или его часть")))
            cards = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=10, min_children_per_line=2, homogeneous=True, column_spacing=14, row_spacing=16, margin_top=12)
            for r in rows:
                cards.append(Gtk.FlowBoxChild(child=make_card(self.app, r, 150, 1 if r["type"] in ("album", "artist", "track") else 2 / 3), focusable=False, halign=Gtk.Align.CENTER))
            self.found.append(section(_("Нашлось"), cards, note=plural(len(rows), "название", "названия", "названий")))
        ask(self.app, lambda: self.server.find(text), show, lambda e: show([], str(e)))

    def refresh(self):
        app, s = self.app, self.app.hub.get(self.server.id)
        started = [i for i in app.hub.going(40) if i["server"] == s.id][:12] if s and s.kind == "lampac" else []
        look = s and (s.id, s.title, s.state, bool(s.searches), app.settings["server_poster"], [(p[0], p[1], [i["id"] for i in p[2]]) for p in s.parts], [(x["id"], x.n) for x in s.libs],
                      [(i["id"], int(i.position or 0) // 60) for i in started], [(i["id"], f, a) for i, f, a in later.rows(app, s)] if s.kind == "lampac" else 0, [app.settings[k] for k in app.settings if k.startswith("hall_") and k != "hall_theme"])
        if look and look == self.look:  # на сервере ничего не изменилось: страницу не трогаем, иначе она мигает
            return
        self.look = look
        clear(self.body)
        clear(self.top)
        if not s:
            clear(self.place)
            self.poster = None
            return self.body.append(empty("mx-network-symbolic", self.server.title, _("Этот сервер отключён")))
        self.server = s
        rows = headliners(s) if app.settings["server_poster"] and not (s.kind == "lampac" and app.settings["hall_hero"] == "off") else []
        keys = [pill(_("Окно Lampa"), app.show_client, icon="mx-pip-symbolic"), pill(_("Настроить"), lambda: hall.HallDialog(app).present(app.window), icon="emblem-system-symbolic")] if s.kind == "lampac" else []
        if rows:  # афиша остаётся на месте: обновление страницы не прерывает видео
            if not self.poster or self.poster.server is not s or [r["id"] for r in self.poster.rows] != [r["id"] for r in rows[:8]]:
                clear(self.place)
                for k in keys:
                    k.add_css_class("mx-billmore")
                self.poster = premiere.Premiere(app, s, rows, keys) if s.kind == "lampac" else trailer.Billboard(app, s, rows)
                self.place.append(self.poster)
            clear(self.poster.sign)
            self.poster.sign.append(sign(app, s, True))
        else:
            clear(self.place)
            self.poster = None
            self.top.append(box(sign(app, s), Gtk.Box(hexpand=True), *keys, spacing=18, margin_top=8, margin_bottom=8))
        self.search.set_visible(bool(s.searches and s.state == "on"))
        if self.poster:
            self.poster.queue_resize()
        if s.kind == "lampac":
            return self._hall(s, started)
        if s.libs:
            self.body.append(section(_("Библиотеки"), flow([LibTile(app, lib, lambda lib=lib: app.window.push(LibraryPage(app, s, lib)))
                                                            for lib in s.libs])))
        names = {"going": _("Продолжить просмотр"), "heard": _("Недавно слушали"), "often": _("Слушаете чаще всего")}
        for what, title, rows in s.parts:
            if not rows:
                continue
            if what == "going":
                content = shelf([make_card(app, i, 248, 16 / 9, True) for i in rows])
            else:
                music = rows[0]["type"] == "album"
                content = shelf([make_card(app, i, 164 if music else 150, 1 if music else 2 / 3) for i in rows])
            self.body.append(section(names.get(what) or (title if s.kind == "lampac" else f"{_('Новое')}: {title}"), content))


    def _hall(self, s, started):
        """Полки кинозала - те и в том порядке, что выбраны в «Настроить»."""
        app, parts, wide = self.app, [p for p in s.parts if p[2]], self.app.settings["hall_cards"]
        films = next((rows for what, _t, rows in parts if what == "new" and rows[0]["type"] == "movie"), [])
        shows = next((rows for what, _t, rows in parts if what == "new" and rows[0]["type"] == "show"), [])
        fresh, best = ([rows for what, _t, rows in parts if what == "more"] + [[], []])[:2]
        everyone, used = [r for _w, _t, rows in parts for r in rows], set()
        simple = lambda rows: shelf([make_card(app, i, wide, 2 / 3) for i in rows])
        ten = lambda rows: shelf(premiere.top_ten(app, rows, make_card, wide), 10) if app.settings["hall_digits"] else simple(rows[:10])

        def still(fits):
            """Кадр, которого на странице ещё не было."""
            row = next((r for r in everyone if r.wide and r.wide not in used and fits(r)), None) or next((r for r in everyone if r.wide and fits(r)), None)
            used.add(row.wide if row else "")
            return row.wide if row else ""

        def libs():
            out = []
            for lib in s.libs:
                uri = next((u for u in lib.get("wides") or [] if u not in used), "")
                used.add(uri)
                out.append(premiere.Frame(app, lib.title, uri, lambda lib=lib: app.window.push(LibraryPage(app, s, lib)), {"shows": "mx-tv-symbolic"}.get(lib.content, "mx-film-symbolic"), 150, TINT[lib.content or "folders"][0]))
            return section(_("Разделы"), flow(out, 4)) if out else None

        def tiles():
            from .lampac import COUNTRIES, GENRES
            out = []
            for g in hall.tiles(app, s):
                kind, _s, key = g["id"].partition(":")
                if kind == "genre":
                    _n, film, tv = GENRES[key]
                    uri = still(lambda r, film=film, tv=tv: (film if r["type"] == "movie" else tv) in (r.get("gids") or []))
                else:
                    codes = set(COUNTRIES[key][1].split("|"))
                    uri = still(lambda r, codes=codes: bool(codes & set(r.get("countries") or [])) or r.language == {"RU": "ru", "UA": "uk", "PL": "pl", "FR": "fr", "DE": "de", "IT": "it", "ES": "es", "TR": "tr"}.get(key, "?"))
                out.append(premiere.Frame(app, g.title, uri, lambda g=g: app.window.push(LibraryPage(app, s, g))))
            more = (_("Изменить"), lambda: hall.HallDialog(app, "tiles").present(app.window))
            return section(_("Жанры и страны"), flow(out, 6, 2), more) if out else None

        def week():
            from .lampac import GENRES
            rows, names, shares = films + shows, {n: _(t) for t, a, b in GENRES.values() for n in (a, b) if n}, {}
            for r in rows:
                for title in {names[g] for g in r.get("gids") or [] if g in names}:
                    shares[title] = shares.get(title, 0) + 1
            scores = [r.rating for r in rows if r.rating]
            if len(shares) > 2 and scores:
                return section(_("Неделя в кино"), premiere.Pulse(sorted(shares.items(), key=lambda x: -x[1])[:6], sum(scores) / len(scores), len(rows)), note=_("жанры самых популярных"))

        def own(ident):
            """Полка, которую человек добавил сам: приходит отдельным запросом и помнится, пока открыта программа."""
            item = next((g for g in s.genres() if g["id"] == ident.replace(":tv", "")), None)
            if not item:
                return None
            item = type(item)(item, shows=ident.endswith(":tv"))
            place, known = box(vertical=True), s.__dict__.setdefault("own_rows", {})
            title = hall.name_of("row:" + ident, s)

            def show(rows):
                known[ident] = rows
                if rows:
                    place.append(section(title, simple(rows), (_("Все"), lambda: app.window.push(LibraryPage(app, s, item)))))
            if ident in known:
                show(known[ident])
            else:
                ask(app, lambda: [r for r in s.browse(item, 0, 20)[0] if r["cover"]], show, lambda _e: None)
            return place
        def wait():
            cards = later.cards(app, s, wide)
            return cards and section(_("Буду смотреть"), shelf(cards))
        make = {"going": lambda: started and section(_("Продолжить просмотр"), shelf([make_card(app, i, 248, 16 / 9, True) for i in started])),
                "later": wait, "films": lambda: films and section(_("Первая десятка фильмов"), ten(films), note=_("за неделю")), "shows": lambda: shows and section(_("Первая десятка сериалов"), ten(shows), note=_("за неделю")),
                "fresh": lambda: fresh and section(_("Свежие премьеры"), shelf([make_card(app, i, wide * 2, 16 / 9) for i in fresh])), "best": lambda: best and section(_("Лучшие фильмы всех времён"), simple(best)),
                "libs": libs, "tiles": tiles, "week": week}
        for name in hall.order(app):
            if name not in app.settings["hall_hidden"]:
                part = own(name[4:]) if name.startswith("row:") else make[name]()
                if part:
                    self.body.append(part)


class LibraryPage(Page):
    """Библиотека или папка: подгружается по мере прокрутки, поэтому и десятки тысяч фильмов открываются сразу."""
    STEP = 120

    def __init__(self, app, server, item):
        super().__init__(app, item.title or server.title)
        self.server, self.item = server, item
        self.rows, self.total, self.token, self.loading = [], 0, 0, False
        folders = item["type"] == "folder" or item.content == "folders"
        music = item.content == "music" or item["type"] == "artist"
        width, ratio = (164, 1) if music else (210, 16 / 9) if folders else (150, 2 / 3)
        self.grid = Grid(lambda: Card(app, width, ratio, "mx-film-symbolic", menu=lambda r: item_menu(app, r), peek=lambda r: peek_of(app, r)),
                         lambda c, r, _i: put(c, r), self._open, 10)
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти в библиотеке"), hexpand=True)
        self.search.set_search_delay(350)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        names = {"popular": _("Популярное"), "added": _("Недавно добавленные") if server.kind != "lampac" else _("Новинки"), "title": _("По названию"), "year": _("Сначала новые по году"), "rating": _("По оценке")}
        self.orders = [k for k in server.sorts if not (folders and server.kind in ("jellyfin", "emby", "plex"))]
        self.sort = Gtk.DropDown(model=Gtk.StringList.new([names[k] for k in self.orders]), tooltip_text=_("Порядок"), visible=len(self.orders) > 1)
        self.sort.connect("notify::selected", lambda *_a: self.refresh())
        self.fresh = Gtk.ToggleButton(icon_name="view-conceal-symbolic", tooltip_text=_("Только непросмотренное"), css_classes=["flat", "circular"],
                                      valign=Gtk.Align.CENTER, visible=server.reports and not music and not folders)
        self.fresh.connect("toggled", lambda *_a: self.refresh())
        play = icon_button("media-playback-start-symbolic", _("Играть всё в этой папке"), self._all, ["circular"], visible=folders)
        self.count = label("", "mx-note", "numeric", valign=Gtk.Align.CENTER)
        self.kind = None
        if item["id"] and str(item["id"]).startswith(("genre:", "country:")):
            from .lampac import GENRES
            if item["id"].startswith("country:") or GENRES[item["id"][6:]][2]:
                self.kind = Chips([("", _("Фильмы")), ("tv", _("Сериалы"))], "tv" if item.get("shows") else "", self._kind)
                self.kind.set_valign(Gtk.Align.CENTER)
            self.search.set_visible(False)  # каталог не умеет искать внутри жанра
        tools = clamp(box(self.kind, voice.beside(app, self.search, True), self.sort, self.fresh, play, self.count, spacing=10), 760)
        tools.get_child().set_margin_bottom(6)
        self.stack = Gtk.Stack(vexpand=True)
        self.area = scrolled(self.grid.view)
        self.area.get_vadjustment().connect("value-changed", self._near)
        self.area.get_vadjustment().connect("changed", self._near)
        self.stack.add_named(Adw.Spinner(width_request=48, height_request=48, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER), "wait")
        self.stack.add_named(self.area, "grid")
        self.none = empty("folder-symbolic", _("Здесь пусто"), "", pill(_("Повторить"), self.refresh))
        self.stack.add_named(self.none, "none")
        self.put(box(tools, self.stack, vertical=True))
        self.first = True
        self.connect("map", lambda *_a: (server.kind == "lampac" and hall.dress(app, self), self._shown()))
        self.connect("unmap", lambda *_a: server.kind == "lampac" and app.window.untint(self))

    def _kind(self, value):
        self.item["shows"] = value == "tv"
        self.refresh()

    def _shown(self):
        if self.first:
            self.first = False
            self.refresh()
        else:  # вернулись из фильма: отметки и места могли измениться
            self.app.hub.overlay(self.rows)
            self.grid.fill(self.rows)

    def refresh(self):
        if self.first:
            return
        self.token += 1
        self.rows, self.total, self.loading = [], 0, False
        if not self.grid.store.get_n_items():
            self.stack.set_visible_child_name("wait")
        self._more()

    def _more(self):
        if self.loading:
            return
        self.loading = True
        token, start_ = self.token, len(self.rows)
        sort = self.orders[self.sort.get_selected()] if self.orders and self.sort.get_selected() < len(self.orders) else "title"
        text, fresh = self.search.get_text().strip(), self.fresh.get_active()

        def done(result):
            if token != self.token:
                return
            rows, self.total = result
            self.loading = False
            self.app.hub.overlay(rows)
            if start_:
                from .ui import Item as Cell
                self.grid.store.splice(self.grid.store.get_n_items(), 0, [Cell(r) for r in rows])
            else:
                self.grid.fill(rows)
            self.rows += rows
            if not rows:
                self.total = len(self.rows)
            self.count.set_label(number(self.total) if self.server.kind != "subsonic" else "")
            self.none.set_title(_("Ничего не нашлось") if text else _("Здесь пусто"))
            self.none.set_description("")
            self.stack.set_visible_child_name("grid" if self.rows else "none")

        def fail(error):
            if token != self.token:
                return
            self.loading = False
            if error.code == 1 and self.server.kind == "share" and not getattr(self, "asked", False):
                self.asked = True  # папка другого компьютера: сначала её подключает GNOME
                return self.app.hub.mount(self.item["id"], lambda text: self.refresh() if not text else fail(type(error)(text)))
            self.none.set_title(_("Не получилось открыть"))
            self.none.set_description(GLib.markup_escape_text(str(error)))
            self.stack.set_visible_child_name("none")
        ask(self.app, lambda: self.server.browse(self.item, start_, self.STEP, sort, text, fresh), done, fail)

    def _near(self, a):
        if self.rows and len(self.rows) < self.total and a.get_value() + a.get_page_size() * 2.2 > a.get_upper():
            self._more()

    def _open(self, item, _i):
        if item["type"] in ("video", "track"):
            same = [r for r in self.rows if r["type"] == item["type"]]
            return self.app.hub.play(self.server, same, same.index(item))
        open_item(self.app, item)

    def _all(self):
        rows = [r for r in self.rows if r["type"] == "video"] or [r for r in self.rows if r["type"] == "track"]
        if rows:
            self.app.hub.play(self.server, rows)


class Backdrop(Canvas):
    """Кадр фильма за страницей: книзу растворяется в фоне окна."""
    __gtype_name__ = "MxBackdrop"

    def __init__(self, app, height=470):
        super().__init__(200, height, valign=Gtk.Align.START, hexpand=True, can_target=False)
        self.app, self.texture, self.uri, self.show_ = app, None, "", 0.0

    def set_image(self, uri):
        if not uri or uri == self.uri:
            return
        self.uri = uri
        ready = self.app.images.get(uri + "#big", self._ready)
        if ready:
            self._ready(ready)

    def _ready(self, texture):
        self.texture = texture

        def flow(v):
            self.show_ = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 500 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def draw(self, paint, w, h):
        if not self.texture:
            return
        tw, th = self.texture.get_width(), self.texture.get_height()
        k = max(w / tw, h / th)
        snap, black = paint.snap, rgba("#000000")
        snap.push_mask(Gsk.MaskMode.ALPHA)
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(0, h), [stop(0, fade(black, .9)), stop(.45, fade(black, .62)), stop(1, fade(black, 0))])
        snap.pop()
        snap.push_opacity(self.show_ * (.8 if dark() else .55))
        snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR, rect((w - tw * k) / 2, (h - th * k) * .25, tw * k, th * k))
        snap.pop()
        snap.pop()


def dollars(n):
    return f"{n / 1e9:.2f} {_('млрд')} $" if n >= 1e9 else f"{n / 1e6:.0f} {_('млн')} $" if n >= 1e6 else f"{n / 1e3:.0f} {_('тыс.')} $"


class Money(Canvas):
    """Во что обошёлся фильм и сколько собрал в кино."""
    __gtype_name__ = "MxMoney"

    def __init__(self, spent, earned):
        super().__init__(240, 92, hexpand=True, can_target=False)
        self.spent, self.earned, self.grown = spent, earned, 0.0
        self.update_property([Gtk.AccessibleProperty.LABEL], [f"{_('Бюджет')} {dollars(spent)}, {_('Сборы')} {dollars(earned)}"])
        self.connect("map", lambda *_a: self.grown < 1 and self._grow())

    _grow = premiere.Pulse._grow

    def draw(self, paint, w, h):
        most, room = max(self.spent, self.earned), w - 230
        for i, (title, n, color) in enumerate(((_("Бюджет"), self.spent, fade(self.ink, .45)), (_("Сборы"), self.earned, rgba("#2fbf71") if self.earned >= self.spent else rgba("#e5484d")))):
            y = 6 + i * 32
            paint.text(title, 0, y, 15, self.ink, 600, width=90)
            paint.box(94, y + 4, max(8, room * n / most * self.grown), 13, color, 6)
            paint.text(dollars(n), 104 + max(8, room * n / most * self.grown), y, 15, self.ink, 700)
        paint.text(f"{_('Сборы больше бюджета в')} {self.earned / self.spent:.1f} {_('раза')}" if self.earned >= self.spent * 1.1 else _("Сборы не покрыли бюджет") if self.earned < self.spent else _("Сборы примерно равны бюджету"), 0, 72, 13, fade(self.ink, .8), 500, width=w)


class Front(Canvas):
    """Кадр фильма во всю ширину страницы: слева и снизу растворяется, чтобы слова читались на любой теме."""
    __gtype_name__ = "MxFront"

    def __init__(self, app):
        super().__init__(200, 300, hexpand=True, can_target=False)
        self.app, self.texture, self.uri, self.show_ = app, None, "", 0.0

    set_image, _ready = Backdrop.set_image, Backdrop._ready

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 200, 200, -1, -1
        high = int(for_size * 9 / 16) if 0 < for_size < 900 else int(max(500, min(760, for_size * .42)))
        return high, high, -1, -1

    def draw(self, paint, w, h):
        if not self.texture:
            return
        tw, th = self.texture.get_width(), self.texture.get_height()
        wide = w >= 900
        high = h if wide else w * 9 / 16
        k = max(w / tw, high / th)
        snap, black = paint.snap, rgba("#000000")
        snap.push_mask(Gsk.MaskMode.ALPHA)
        snap.append_linear_gradient(rect(0, 0, w, high), point(0, 0), point(0, high), [stop(0, black), stop(.5, black), stop(1, fade(black, 0))])
        snap.pop()
        if wide:
            snap.push_mask(Gsk.MaskMode.ALPHA)
            low = .16 if dark() else .1
            snap.append_linear_gradient(rect(0, 0, w, high), point(0, 0), point(w * .72, 0), [stop(0, fade(black, low)), stop(.42, fade(black, low + .1)), stop(1, black)])
            snap.pop()
        snap.push_opacity(self.show_ * (.95 if dark() else .85))
        snap.push_clip(rect(0, 0, w, high))
        snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR, rect((w - tw * k) / 2, (high - th * k) * .22, tw * k, th * k))
        snap.pop()
        snap.pop()
        if wide:
            snap.pop()
        snap.pop()


class FilmPage(Page):
    """Фильм, серия или сериал целиком: кадр во всю ширину, как смотреть, серии, артисты, кто снял, что говорят и что посмотреть ещё."""

    def __init__(self, app, server, item):
        super().__init__(app, (item.show if item["type"] == "episode" else item.title) or " ")
        self.server, self.item, self.episodes = server, item, []
        if item["type"] in ("episode", "season") and item.showid:  # серия открывается на странице своего сериала
            self.focus_season = item.season
            self.item = server.item(id=item.showid, type="show", title=item.show, cover=item.cover if item["type"] == "episode" else "",
                                    back=item.back, wide=item.back)
        else:
            self.focus_season = None
        self.season, self.ways, self.more, self.parts_ = None, None, None, []
        self.owned = []
        self.front = Front(app)
        self.voices = talk.Voices(app, server)
        self.words = box(vertical=True, spacing=10, valign=Gtk.Align.END, halign=Gtk.Align.FILL)
        self.body = box(vertical=True)
        over = Gtk.Overlay(child=self.front)
        holder = clamp(self.words, 1500)
        holder.set_valign(Gtk.Align.END)
        over.add_overlay(holder)
        over.set_measure_overlay(holder, True)
        self.put(scrolled(box(over, clamp(self.body, 1500), vertical=True)))
        self.view.set_extend_content_to_top_edge(True)
        self.connect("map", lambda *_a: (picked.append(self._picked), hall.watchers.append(self._redress), self._load()))
        self.connect("unmap", lambda *_a: (picked.remove(self._picked), hall.watchers.remove(self._redress), app.window.untint(self)))
        self.draw_page()

    def _load(self):
        show = self.item["type"] == "show"

        def work():
            film = self.server.details(self.item)
            return film, self.server.children(self.item) if show else [], self.server.collection(film) if film.get("series") else []

        def done(result):
            self.item, self.episodes, self.parts_ = result
            self.app.hub.overlay([self.item, *self.episodes])
            later.remember(self.app, self.item)
            later.seen(self.app, self.item)
            self.set_title(self.item.title or " ")
            self.draw_page()
            self.voices.load(self.item)
            self._tint()
            self._look_home()
        ask(self.app, work, done)

    refresh = _load

    def _look_home(self):
        """Фильм из каталога Lampac: нет ли его уже на диске или домашнем сервере."""
        film = self.item
        if self.server.kind != "lampac" or not film.title:
            return
        self.owned = []

        def got(place, note, go):
            if self.item is film:
                self.owned.append((place, note, go))
                self.draw_page()
        find.owned(self.app, film.title, film.year or 0, str(film["id"])[1:], film.original or "", film["type"], got)

    def _tint(self):
        if self.server.kind == "lampac":
            hall.dress(self.app, self)
        if self.server.kind != "lampac" or self.app.settings["hall_theme"] == "app":
            self.app.images.palette(self.item.cover or self.item.wide or "", lambda c: self.get_mapped() and self.app.window.tint(c, False, self))

    def _redress(self):
        self.ways = None
        self._tint()
        self.draw_page()

    def _picked(self):
        self.draw_page()
        if self.ways:
            self.ways._later()

    def _next(self):
        return next_episode(self.episodes)

    def _trailers(self, button):
        """Список роликов, как в Lampa: на языке программы первыми."""
        rows = [("media-playback-start-symbolic", f"{name or _('Трейлер')}{'' if lang == base.language or not lang else '  ·  ' + lang.upper()}", lambda key=key: trailer.watch(self.app, self.item, ("yt", key))) for key, name, lang in self.item.tubes]
        menu_popover(button, rows + [None, ("system-search-symbolic", _("Найти на VK Видео и Rutube"), lambda: trailer.watch(self.app, self.item, ("find", self.server, ("vk", "rutube"))))])

    def _trailer(self, clip):
        if self.server.kind == "lampac":
            return trailer.watch(self.app, self.item, ("find", self.server))
        if clip:
            return trailer.watch(self.app, self.item, clip)
        ask(self.app, lambda: self.server.trailer(self.item), lambda found: found and trailer.watch(self.app, self.item, found))

    def draw_page(self):
        app, item = self.app, self.item
        clear(self.body)
        clear(self.words)
        self.front.set_image(item.back or item.wide or item.cover)
        show, narrow, hall_ = item["type"] == "show", app.window.narrow, self.server.kind == "lampac"
        words = box(vertical=True, spacing=10, hexpand=True, valign=Gtk.Align.END)
        words.set_margin_top(int(app.window.get_width() / app.window.deck.factor * .38) if narrow else 110)
        name = label(item.title or "", "mx-filmtitle", wrap=True, lines=3)
        words.append(name)
        if item.logo:
            words.append(trailer.logo_of(app, item, name, 140))
        if item.tagline and item.tagline != item.title:
            words.append(label(item.tagline, "mx-tagline", wrap=True, lines=2))
        facts = Adw.WrapBox(child_spacing=8, line_spacing=6)
        seasons = sorted({r.season or 0 for r in self.episodes})
        texts = [str(item.year or ""), f"{plural(len(seasons), 'сезон', 'сезона', 'сезонов')}, {plural(len(self.episodes), 'серия', 'серии', 'серий')}"
                 if show and self.episodes else span(item.duration) if item.duration else "", ", ".join((item.genres or [])[:3])]
        for text in texts:
            if text:
                facts.append(label(text, "mx-filmfact"))
        for text in (item.quality, item.codec, item.age):
            if text:
                facts.append(label(text, "mx-tag", valign=Gtk.Align.CENTER))
        facts.set_valign(Gtk.Align.CENTER)
        facts.set_hexpand(True)
        words.append(box(premiere.Gauge(item.rating), facts, spacing=14) if item.rating else facts)
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=6)
        goal = self._next() if show else item
        main_ = watch_ = None
        if goal:
            spot = app.hub.position(goal)
            text = f"{_('Продолжить')} {goal.season}×{goal.episode or 0:02}" if show and spot > 30 else \
                f"{_('Смотреть')} {goal.season}×{goal.episode or 0:02}" if show else f"{_('Продолжить с')} {clock(spot)}" if spot > 30 else _("Смотреть")
            main_ = pill(text, lambda: self._play(goal), "suggested-action", "mx-main", icon="media-playback-start-symbolic")
            buttons.append(main_)
            if spot > 30:
                buttons.append(pill(_("С начала"), lambda: self._play(goal, True), icon="view-refresh-symbolic"))
        clip = ("yt", item.tube) if item.tube else ("file", f"{self.server.url}{item.clip}?X-Plex-Token={self.server.token}") if item.clip else None
        if clip or item.clips or hall_:
            many = hall_ and len(item.tubes or []) > 1
            watch_ = pill(_("Трейлеры") if many else _("Трейлер"), lambda: self._trailers(watch_) if many else self._trailer(clip), icon="mx-film-symbolic")
            buttons.append(watch_)
        seen = all(r.watched for r in self.episodes) if show and self.episodes else bool(item.watched)
        buttons.append(icon_button("object-select-symbolic", _("Отметить непросмотренным") if seen else _("Отметить просмотренным"),
                                   lambda: self._seen(not seen), ["circular", "mx-round"] + (["mx-on"] if seen else [])))
        if hall_:
            card = lampa.from_item(item, self.server)
            on = bool(card) and lampa.mine(app.db, lampa.ref(card["kind"], card["id"]))
            if card:
                buttons.append(icon_button("mx-home-symbolic", _("Убрать с главной") if on else _("Добавить на главную"),
                                           lambda: (app.toast(_("Добавлено на главную") if lampa.toggle(app, card) else _("Убрано с главной")), self.draw_page()),
                                           ["circular", "mx-round"] + (["mx-on"] if on else [])))
        listed = later.has(app, item)
        keep = pill(_("В списке") if listed else _("Буду смотреть"), lambda: self._later(), icon="object-select-symbolic" if listed else "bookmark-new-symbolic")
        keep.set_tooltip_text(_("Убрать из списка «Буду смотреть»") if listed else _("В список на главной. О новых сериях программа сообщит сама") if show else _("В список на главной"))
        buttons.insert_child_after(keep, watch_ if clip or item.clips or hall_ else main_)
        if self.server.kind in ("plex", "jellyfin", "emby") and goal:
            now = app.settings["net_quality"]
            quality = icon_button("network-transmit-receive-symbolic", _("Качество: меньше поток - для слабой сети"), None, ["circular", "mx-round"])
            quality.connect("clicked", lambda b: menu_popover(b, [
                ("object-select-symbolic" if rate == now else "mx-film-symbolic", _(text), lambda rate=rate: self._play(goal, quality=rate))
                for rate, text in QUALITIES]))
            buttons.append(quality)
        if item.summary:
            words.append(label(item.summary, "mx-filmtext", wrap=True, lines=6 if narrow else 4, cut=True, max_width_chars=64, tooltip_text=item.summary if len(item.summary) > 260 else None))
        words.append(buttons)
        if self.owned:
            line = Adw.WrapBox(child_spacing=8, line_spacing=6)
            line.append(label(_("Уже есть у вас"), "mx-ownedhead", valign=Gtk.Align.CENTER))
            for place, note, go in self.owned:
                line.append(pill(f"{place} · {note}" if note else place, go, "mx-ownedgo", icon="media-playback-start-symbolic"))
            words.append(line)
        last = app.db.one("SELECT * FROM picks WHERE ref=?", item.ref) if hall_ and goal else None
        if last and not hidden(app, last.source):
            source = _("Торрент") if is_torrent({"balanser": last.source}) else last.name
            told = f"{source}, {last.voice}" if last.voice and last.voice != item.title else source
            words.append(label(f"{_('«Смотреть» включит как в прошлый раз')}: {told}", "mx-note", cut=True))
        if narrow:
            self.words.append(words)
        else:  # справа остаётся сам кадр
            self.words.append(Adw.Clamp(child=words, maximum_size=700, halign=Gtk.Align.START))
        if hall_ and goal:
            if not self.ways or self.ways.item["id"] != goal["id"] or self.ways.film is not item:  # перерисовка страницы не начинает поиск заново
                self.ways = Ways(app, self.server, item, goal, self.episodes)
            self.body.append(self.ways)
        if show and self.episodes:
            self._draw_seasons(seasons)
        if item.cast:
            self.body.append(talk.people(app, item.cast, self.server))
        self._draw_about()
        if self.parts_:
            self.body.append(section(_("Все части"), shelf([make_card(app, r, app.settings["hall_cards"]) for r in self.parts_]), note=plural(len(self.parts_), "фильм", "фильма", "фильмов")))
        self.body.append(self.voices)
        if item.similar:
            self.body.append(section(_("Похожее"), shelf([make_card(app, r, app.settings["hall_cards"]) for r in item.similar])))

    def _draw_about(self):
        """Кто снял, где и когда вышел, во что обошёлся и сколько собрал."""
        app, item = self.app, self.item
        cells = []
        for role, people in item.crew or []:
            row = Adw.WrapBox(child_spacing=6, line_spacing=6)
            for name, ident in people:
                b = Gtk.Button(label=name, css_classes=["mx-chip"], tooltip_text=_("Вся фильмография"))
                b.connect("clicked", lambda _b, name=name, ident=ident: open_person(app, self.server, ident, name))
                row.append(b)
            cells.append((_(role), row))
        text = lambda t: label(t, "mx-title", wrap=True)
        if item.date and item.date.count("-") == 2:
            cells.append((_("Премьера"), text(".".join(reversed(item.date.split("-"))))))
        lands = [self.server.land(c) for c in item.countries or []] if self.server.kind == "lampac" else []
        if any(lands):
            cells.append((_("Страна"), text(", ".join(x for x in lands if x))))
        if item.studios:
            cells.append((_("Студия"), text(", ".join(item.studios))))
        if item.original and item.original != item.title:
            cells.append((_("В оригинале"), text(item.original)))
        spent, earned = item.money or (0, 0)
        if not cells:
            return
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=1, homogeneous=True, column_spacing=22, row_spacing=16, css_classes=["mx-flow"])
        for title, content in cells:
            cell = box(label(title, "mx-note"), content, vertical=True, spacing=5, valign=Gtk.Align.START)
            cell.set_size_request(250, -1)
            grid.append(Gtk.FlowBoxChild(child=cell, focusable=False))
        self.body.append(section(_("О фильме") if item["type"] == "movie" else _("О сериале"), box(grid, Money(spent, earned) if spent > 1e5 and earned > 1e5 else None, vertical=True, spacing=18, classes=["mx-tile", "mx-voice"])))

    def _draw_seasons(self, seasons):
        goal = self._next()
        if self.season not in seasons:
            self.season = self.focus_season if self.focus_season in seasons else goal.season if goal else seasons[0]
        holder = box(vertical=True)

        def fill(season):
            self.season = int(season)
            clear(holder)
            cards = Adw.WrapBox(child_spacing=16, line_spacing=18, margin_top=6)
            for r in (r for r in self.episodes if (r.season or 0) == self.season):
                card = Card(self.app, 272, 16 / 9, "mx-film-symbolic", fixed=True, menu=lambda x: item_menu(self.app, x), peek=lambda x: peek_of(self.app, x), radius=self.app.settings["hall_round"] if self.server.kind == "lampac" else 12)
                put(card, r)
                card.note.set_label(" · ".join(x for x in (span(r.duration) if r.duration else "", (r.summary or "")) if x))
                card.note.set_lines(2)
                card.note.set_wrap(True)
                card.note.set_tooltip_text(r.summary or None)
                talk.press(card, lambda r=r: self._play(r))
                cards.append(card)
            holder.append(cards)
        title = _("Серии") if len(seasons) == 1 else _("Сезоны")
        if len(seasons) > 1:
            chips = Chips([(str(s), f"{_('Сезон')} {s}" if s else _("Дополнительно")) for s in seasons], str(self.season), fill)
            view = Gtk.ScrolledWindow(child=chips, vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                      hscrollbar_policy=Gtk.PolicyType.EXTERNAL, margin_bottom=8)
            holder_all = box(view, holder, vertical=True)
        else:
            holder_all = holder
        self.body.append(section(title, holder_all))
        fill(self.season)

    def _play(self, item, restart=False, quality=None, choose=False):
        if self.server.kind == "lampac":
            from .watch import watch
            return watch(self.app, self.server, self.item, item, self.episodes, restart, choose)
        rows = self.episodes or [item]
        self.app.hub.play(self.server, rows, next((i for i, r in enumerate(rows) if r["id"] == item["id"]), 0), restart, quality)

    def _later(self):
        on = later.toggle(self.app, self.item)
        self.app.toast(_("Добавлено в «Буду смотреть»") if on else _("Убрано из «Буду смотреть»"))
        self.draw_page()

    def _seen(self, on):
        rows = self.episodes if self.item["type"] == "show" else [self.item]
        self.app.hub.mark(self.server, [r for r in rows if bool(r.watched) != on or (r.position or 0) > 0] or rows[:1], on, self._load)
        self.draw_page()


class AlbumPage(Page):
    def __init__(self, app, server, item):
        super().__init__(app, item.title or " ")
        self.server, self.item, self.songs = server, item, []
        self.hook = 0
        self.connect("map", lambda *_a: self._shown(True))
        self.connect("unmap", lambda *_a: self._shown(False))
        self.put(Adw.Spinner(width_request=48, height_request=48, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER))

        def done(rows):
            self.songs = [r for r in rows if r["type"] == "track"]
            self.fill()
        ask(app, lambda: server.children(item), done, lambda e: self.put(empty("mx-album-symbolic", _("Не получилось открыть"), str(e))))

    def _shown(self, on):
        app = self.app
        if on:
            app.images.palette(self.item.cover or "", lambda c: self.get_mapped() and app.window.tint(c))
            self.hook = app.player.connect("media", lambda *_a: self.fill())
        else:
            app.player.disconnect(self.hook)
            app.window.untint(self)

    def _play(self, at=0, mix=False):
        import random
        rows = list(self.songs)
        if mix:
            random.shuffle(rows)
        self.app.hub.play(self.server, rows, at)

    def fill(self):
        from .pages import head
        app, item, rows = self.app, self.item, self.songs
        playing = app.player.current.ref if app.player.current else None
        facts = " · ".join(x for x in (str(item.year or ""), plural(len(rows), "песня", "песни", "песен"), span(sum(r.duration or 0 for r in rows))) if x)
        listing = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE)
        for i, r in enumerate(rows):
            on = r.ref == playing
            number_ = Gtk.Image(icon_name="mx-visual-symbolic", css_classes=["accent"], width_request=30) if on else label(
                str(r.track or i + 1), "mx-note", "numeric", xalign=.5, width_chars=3)
            listing.append(Gtk.ListBoxRow(child=box(number_, box(label(r.title, "mx-title", cut=True), label(r.artist or "", "mx-note", cut=True),
                                                                 vertical=True, hexpand=True, valign=Gtk.Align.CENTER), label(r.codec or "", "mx-note"),
                                                    label(clock(r.duration), "mx-note", "numeric", width_chars=6, xalign=1), spacing=12,
                                                    classes=["mx-track", *(["on"] if on else [])])))
        listing.connect("row-activated", lambda _l, row: self._play(row.get_index()))
        self.put(scrolled(clamp(box(head(app, item.cover, item.title, [item.artist or self.server.title, facts], [
            pill(_("Играть"), self._play, "suggested-action", icon="media-playback-start-symbolic"),
            pill(_("Вперемешку"), lambda: self._play(0, True), icon="media-playlist-shuffle-symbolic")]), listing, vertical=True), 1000)))


def new_on_servers(app):
    """Полка «Новое на ваших серверах» для главной: по очереди с каждой библиотеки."""
    lists = [rows for s in app.hub.servers if s.state == "on" for what, _t, rows in s.parts if what == "new" and rows and rows[0]["type"] in ("movie", "show")]
    out = []
    for i in range(16):
        out += [rows[i] for rows in lists if i < len(rows)]
    return [Item(i) for i in out[:16]]
