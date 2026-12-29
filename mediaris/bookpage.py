"""Раздел «Аудиокниги»: что слушаете, полка, страница книги с картой глав."""
import os
import time

from gi.repository import Adw, GLib, Gtk

from . import books, podcasts, voice
from .art import Canvas, Cover, fade, rgba
from .base import _, clock, plural, span
from .podpage import Backdrop, Dial, long_text, round_button, tinted
from .pods import SPEEDS, speed_text
from .kids import entry as kids_entry
from .talk import press
from .ui import Card, Chips, Page, box, clamp, clear, context, empty, icon_button, label, menu_popover, pill, scrolled, section, shelf

ICON = "mx-book-symbolic"


def sorts():
    return [("last", _("Недавно слушали")), ("added", _("Новые на полке")), ("title", _("По названию")), ("author", _("По автору")), ("long", _("Сначала длинные"))]


def left_words(b, live=0.0):
    """Сколько осталось, словами."""
    if b.finished:
        return _("прослушана")
    rest = max(0, (b.whole or 0) - (b.heard or 0) - live)
    return f"{_('осталось')} {span(max(60, rest))}" if (b.heard or 0) + live > 30 else span(b.whole)


def pace(db):
    """Сколько секунд книг в день человек слушает: по последним двум неделям."""
    total, first = db.con.execute("SELECT sum(seconds), min(ts) FROM history WHERE kind='book' AND ts>?", (time.time() - 14 * 86400,)).fetchone()
    return total / max(1, min(14, (time.time() - first) / 86400 + .5)) if total and total > 1200 else 0


def forecast(db, b, speed):
    """«При 1,25× - 4 ч 10 мин. Если слушать как обычно, хватит на 6 дней»."""
    rest = max(0, (b.whole or 0) - (b.heard or 0))
    if b.finished or rest < 300:
        return ""
    out = []
    if abs(speed - 1) > .01:
        out.append(f"{_('На скорости')} {speed_text(speed)}: {span(rest / speed)}")
    day = pace(db)
    if day:
        n = max(1, round(rest / speed / day))
        out.append(f"{_('В вашем темпе хватит на')} {plural(n, 'день', 'дня', 'дней')}")
    return ". ".join(out)


class Track(Canvas):
    """Карта книги: каждая глава - отрезок своей длины. Прослушанное закрашено, щелчок включает это место."""
    __gtype_name__ = "MxBookTrack"

    def __init__(self, jump, light=False, height=26):
        super().__init__(120, height, hexpand=True)
        self.parts, self.jump, self.light, self.over = [], jump, light, -1.0
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._tip)
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, x, _y: self._press(x))
        self.add_controller(click)
        move = Gtk.EventControllerMotion()
        move.connect("motion", lambda _c, x, _y: self._hover(x))
        move.connect("leave", lambda *_a: self._hover(-1))
        self.add_controller(move)

    def put(self, parts):
        """[(название, длина, сколько прослушано, что передать в jump)]"""
        self.parts = [p for p in parts if p[1] > 0]
        self.whole = sum(p[1] for p in self.parts) or 1
        self.queue_draw()

    def _hover(self, x):
        self.over = x
        self.queue_draw()

    def _at(self, x):
        goal, start = max(0, min(1, x / max(1, self.get_width()))) * self.whole, 0
        for p in self.parts:
            if goal <= start + p[1]:
                return p, goal - start
            start += p[1]
        return (self.parts[-1], self.parts[-1][1]) if self.parts else (None, 0)

    def _tip(self, _w, x, _y, _k, tip):
        part, second = self._at(x)
        if part:
            tip.set_text(f"{part[0]} · {clock(second)}")
        return part is not None

    def _press(self, x):
        part, second = self._at(x)
        if part:
            self.jump(part[3], second)

    def draw(self, paint, w, h):
        if not self.parts:
            return
        ink = rgba("#ffffff") if self.light else self.ink
        full = rgba("#ffffff") if self.light else self.accent
        gap = 2 if len(self.parts) * 5 < w else 0
        x, tall = 0.0, 9
        y = (h - tall) / 2
        for _t, length, heard, _g in self.parts:
            wide = length / self.whole * w
            seen = 0 <= self.over - x < wide
            up = 3 if seen else 0
            body = max(1, wide - gap)
            paint.box(x, y - up / 2, body, tall + up, fade(ink, .3 if seen else .17), min(4, body / 2) if gap else 0)
            if heard > 0:
                paint.box(x, y - up / 2, max(1.5, body * min(1, heard / length)), tall + up, full, min(4, body / 2) if gap else 0)
            x += wide


def parts_of(app, b, rows):
    """Отрезки для карты: у книги одним файлом - главы внутри него."""
    p, mine = app.player, app.pods.now
    out = []
    for r in rows:
        spot = p.time if mine == r.id and p.active else r.position
        inner = podcasts.chapters(r) if len(rows) == 1 or r.marks else []
        if inner and r.duration:
            for i, c in enumerate(inner):
                end = inner[i + 1]["time"] if i + 1 < len(inner) else r.duration
                out.append((c["title"], end - c["time"], end - c["time"] if r.done else max(0, min(end, spot) - c["time"]), (r.id, c["time"])))
        else:
            out.append((r.title, r.duration, r.duration if r.done else spot, (r.id, 0)))
    return out


def jump(app, goal, second):
    ident, start = goal
    app.pods.open_book(ident, start + second)


def play(app, ident):
    now = app.player.current
    if now and now.extra.get("book") == ident:
        return app.player.toggle()
    row = books.spot(app.db, ident)
    if row:
        app.pods.open_book(row.id)


def book_menu(app, b):
    db, w = app.db, app.window

    def mark(on):
        db.run("UPDATE episodes SET done=?, position=0 WHERE pod=?", int(on), b.id)
        app.pods.tell()

    def again():
        db.run("UPDATE episodes SET done=0, position=0 WHERE pod=?", b.id)
        first = db.one("SELECT * FROM episodes WHERE pod=? ORDER BY number LIMIT 1", b.id)
        app.pods.tell()
        if first:
            app.pods.open_book(first.id, 0)
    return [("media-playback-start-symbolic", _("Слушать"), lambda: play(app, b.id)), (ICON, _("Открыть книгу"), lambda: w.push(book_page(app, b.id))), None,
            ("view-refresh-symbolic", _("Слушать сначала"), again),
            ("object-select-symbolic", _("Отметить непрослушанной") if b.finished else _("Отметить прослушанной"), lambda: mark(not b.finished)), kids_entry(app, "book", b.id, b.title, b.image), None,
            ("folder-open-symbolic", _("Показать в папке"), lambda: app.show_file(b.link))]


def book_card(app, b, width=156):
    card = Card(app, width, 1, ICON, menu=lambda x: book_menu(app, x), radius=14, fixed=True)
    card.put(b, b.image, b.title, f"{b.author} · {left_words(b)}" if b.author else left_words(b), progress=0 if b.finished else (b.heard or 0) / b.whole if b.whole else 0,
             badge="✓" if b.finished else "", name=b.title)
    press(card, lambda: app.window.push(book_page(app, b.id)))
    return card


class Hero(Gtk.Grid):
    """Книга, которую слушают: обложка, карта глав, сколько осталось."""
    __gtype_name__ = "MxBookHero"

    def __init__(self, app, b):
        super().__init__(css_classes=["mx-hero", "mx-podhero"], overflow=Gtk.Overflow.HIDDEN)
        self.app, self.b = app, b
        back, small = Backdrop(), bool(app.window.narrow)
        self.attach(back, 0, 0, 1, 1)
        cover = Cover(app.images, size=112 if small else 190, radius=16, icon=ICON, valign=Gtk.Align.CENTER)
        cover.show_image(b.image, b.title)
        if b.image:
            app.images.palette(b.image, back.set_colors)
        self.where, self.note = label("", "mx-herotext", cut=True), label("", "mx-herotext", valign=Gtk.Align.CENTER, cut=True)
        self.track = Track(lambda g, s: jump(app, g, s), True)
        self.play = pill(_("Слушать"), lambda: play(app, b.id), "suggested-action", icon="media-playback-start-symbolic")
        about = pill(_("О книге"), lambda: app.window.push(book_page(app, b.id)), "mx-podpill")
        about.set_visible(not small)
        words = box(label((_("Слушаете") if b.heard else _("Начните с этой")).upper(), "mx-herodate"), label(b.title, "mx-podbig", wrap=True, lines=2, ellipsize=3),
                    label(b.author, "mx-herotext", cut=True, visible=bool(b.author)), self.track, self.where, *([self.note] if small else []),
                    box(self.play, about, *([] if small else [self.note]), spacing=12, margin_top=8), vertical=True, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        edge = 16 if small else 28
        self.attach(box(cover, words, spacing=edge, margin_start=edge, margin_end=edge, margin_top=edge - 4, margin_bottom=edge - 4), 0, 0, 1, 1)
        self.look()

    def look(self):
        app = self.app
        self.b = b = books.one(app.db, self.b.id) or self.b
        rows = app.db.all("SELECT * FROM episodes WHERE pod=? ORDER BY number", b.id)
        parts = parts_of(app, b, rows)
        self.track.put(parts)
        spot, playing = books.spot(app.db, b.id), app.player.current
        mine = playing is not None and playing.extra.get("book") == b.id
        at = max((i for i, p in enumerate(parts) if p[2] > 0), default=0)
        self.where.set_label(parts[at][0] if parts else spot.title if spot else "")
        on = mine and not app.player.paused
        self.play.get_child().set_label(_("Пауза") if on else _("Продолжить") if b.heard else _("Слушать"))
        self.play.get_child().set_icon_name("media-playback-pause-symbolic" if on else "media-playback-start-symbolic")
        self.note.set_label(left_words(b))


class Books(Page):
    __gtype_name__ = "MxBooks"

    def __init__(self, app):
        super().__init__(app, _("Аудиокниги"), "books")
        self.author, self.hero = None, None
        self.search = Gtk.SearchEntry(placeholder_text=_("Название, автор или чтец"), hexpand=True)
        self.search.set_search_delay(250)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        self.names = [n for n, _t in sorts()]
        self.sort = Gtk.DropDown.new_from_strings([t for _n, t in sorts()])
        self.sort.set_selected(self.names.index(app.settings["book_sort"]) if app.settings["book_sort"] in self.names else 0)
        self.sort.connect("notify::selected", lambda *_a: (app.settings.put("book_sort", self.names[self.sort.get_selected()]), self.refresh()))
        more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, self._menu()), ["circular"])
        tools = clamp(box(voice.beside(app, self.search, True), self.sort, more, spacing=10), 760)
        tools.get_child().set_margin_bottom(12)
        self.body = box(vertical=True)
        self.scroll = scrolled(clamp(self.body, 1240))
        self.put(box(tools, self.scroll, vertical=True))
        self.connect("map", lambda *_a: (app.pods.watchers.append(self._changed), self.refresh()))
        self.connect("unmap", lambda *_a: self._changed in app.pods.watchers and app.pods.watchers.remove(self._changed))

    def _changed(self, ident):
        if not ident:
            GLib.idle_add(lambda: self.get_mapped() and self.refresh(True) and False)
        elif self.hero and self.hero.get_mapped():
            self.hero.look()

    def _menu(self):
        w = self.app.window
        return [("list-add-symbolic", _("Добавить папку с книгами"), lambda: w.add_folder("book_dirs")), ("view-refresh-symbolic", _("Проверить папки сейчас"), self.app.scan),
                ("emblem-system-symbolic", _("Настройки медиатеки"), lambda: w.show_settings("folder-symbolic"))]

    def refresh(self, keep=False):
        app, db, s = self.app, self.app.db, self.app.settings
        spot = self.scroll.get_vadjustment().get_value() if keep else 0
        clear(self.body)
        self.hero = None
        text, sort = self.search.get_text().strip(), s["book_sort"] if s["book_sort"] in self.names else "last"
        self.sort.set_visible(not app.window.narrow)
        if text:
            rows = books.listing(db, text, sort)
            self.body.append(self._flow(rows) if rows else empty("system-search-symbolic", _("Такой книги нет"), _("Попробуйте одно слово из названия или фамилию автора.")))
        elif not db.value("SELECT 1 FROM pods WHERE sub=5 LIMIT 1"):
            self.body.append(self._hello())
        else:
            self._shelves(sort)
        if spot:
            GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(spot) and False)

    def _hello(self):
        w, s = self.app.window, self.app.settings
        found = [p for p in books.guess_folders() if p not in s["book_dirs"]]
        buttons = [pill(_("Добавить папку с книгами"), lambda: w.add_folder("book_dirs"), "suggested-action", icon="list-add-symbolic")]
        for path in found[:1]:
            buttons.insert(0, pill(f"{_('Взять папку')} «{os.path.basename(path)}»", lambda p=path: (s.put("book_dirs", [*s["book_dirs"], p]), self.app.scan()), "suggested-action"))
        text = _("Книга - это папка с файлами MP3 или один файл M4B. Программа сама соберёт главы по порядку и запомнит место в каждой книге.") if not s["book_dirs"] \
            else _("В выбранных папках книг пока нет. Положите туда папку с MP3 или файл M4B.")
        return empty(ICON, _("Послушаем книгу?"), text, *buttons)

    def _flow(self, rows):
        flow = Adw.WrapBox(child_spacing=18, line_spacing=18, margin_top=8)
        for b in rows:
            flow.append(book_card(self.app, b, 140 if self.app.window.narrow else 164))
        return flow

    def _shelves(self, sort):
        app, db = self.app, self.app.db
        now, new, done = (books.listing(db, "", "last" if state == "now" else sort, state) for state in ("now", "new", "done"))
        first = (now or new or [None])[0]
        if first:
            self.hero = Hero(app, first)
            self.body.append(self.hero)
        if len(now) > 1:
            self.body.append(section(_("Начатые"), shelf([book_card(app, b) for b in now[1:]])))
        names = [r.author for r in db.all("SELECT author, count(*) n FROM pods WHERE sub=5 AND author!='' GROUP BY author ORDER BY n DESC, author LIMIT 14")]
        if self.author not in names:
            self.author = None
        fresh = [b for b in new if b.id != (first.id if first and not now else 0)]
        chosen = [b for b in fresh if self.author in (None, b.author)]
        if fresh:
            holder = box(vertical=True, spacing=10)
            if len(names) > 1 and len(fresh) > 6:
                holder.append(Chips([("", _("Все авторы"))] + [(n, n) for n in names if any(b.author == n for b in fresh)], self.author or "", self._author))
            self.flow = Adw.Bin(child=self._flow(chosen))
            self.fresh = fresh
            holder.append(self.flow)
            self.body.append(section(_("Ждут своей очереди"), holder, note=str(len(fresh))))
        if done:
            self.body.append(section(_("Прослушанные"), self._flow(done), note=str(len(done))))

    def _author(self, name):
        self.author = name or None
        self.flow.set_child(self._flow([b for b in self.fresh if self.author in (None, b.author)]))


def book_page(app, ident):
    page = Page(app, " ")
    BookView(app, page, ident)
    return page


class Part(Gtk.Box):
    """Строка главы."""

    def __init__(self, app, r, i):
        super().__init__(spacing=14, css_classes=["mx-track", "mx-episode"])
        self.app, self.r = app, r
        self.time = label(span(r.duration), "mx-note")
        self.append(label(str(i), "mx-time", width_chars=3, xalign=1))
        self.append(label(r.title, "mx-title", wrap=True, hexpand=True, lines=2, ellipsize=3))
        self.append(self.time)
        self.dial = Dial(36)
        self.append(round_button(self.dial, _("Слушать отсюда"), lambda: app.pods.open_book(self.r.id)))
        context(self, self._menu)

    def _menu(self):
        r, app = self.r, self.app

        def upto():
            app.db.run("UPDATE episodes SET done=1, position=0 WHERE pod=? AND number<?", r.pod, r.number)
            app.db.run("UPDATE episodes SET done=0 WHERE pod=? AND number>=?", r.pod, r.number)
            app.pods.tell()
        return [("media-playback-start-symbolic", _("Слушать отсюда"), lambda: app.pods.open_book(r.id)), ("object-select-symbolic", _("Всё до этой главы я слушал"), upto),
                ("object-select-symbolic", _("Отметить непрослушанной") if r.done else _("Отметить прослушанной"), lambda: app.pods.done([r], not r.done))]

    def look(self, r):
        self.r = r
        p = self.app.player
        mine = self.app.pods.now == r.id and p.current is not None
        spot = p.time if mine and p.active else r.position
        (self.add_css_class if r.done else self.remove_css_class)("mx-heard")
        (self.add_css_class if mine else self.remove_css_class)("on")
        self.time.set_label(f"{_('осталось')} {span(max(60, r.duration - spot))}" if spot > 30 and not r.done else span(r.duration))
        self.dial.put(spot / r.duration if r.duration and not r.done else 0, mine and not p.paused, bool(r.done), mine and p.loading)


class BookView:
    def __init__(self, app, page, ident):
        self.app, self.page, self.ident, self.rows = app, page, ident, []
        page.keep = self
        b = books.one(app.db, ident)
        if not b:
            return page.put(empty(ICON, _("Книга пропала"), _("Её файлов больше нет в папках.")))
        page.set_title(b.title)
        small = bool(app.window.narrow)
        cover = Cover(app.images, size=128 if small else 232, radius=16, icon=ICON, valign=Gtk.Align.START)
        cover.show_image(b.image, b.title)
        self.start = pill("", lambda: play(app, ident), "suggested-action", icon="media-playback-start-symbolic")
        more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, book_menu(app, books.one(app.db, ident) or b)), ["circular"])
        self.speed = Gtk.MenuButton(css_classes=["mx-speed"], tooltip_text=_("Скорость этой книги"), valign=Gtk.Align.CENTER)
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=14)
        for x in (self.start, self.speed, more):
            buttons.append(x)
        self.left, self.plan = label("", "mx-title"), label("", "mx-note", wrap=True)
        self.track = Track(lambda g, s: jump(app, g, s), height=30)
        facts = " · ".join(x for x in (f"{_('Читает')} {b.voice}" if b.voice else "", str(b.year or ""), b.cats, plural(b.n, "часть", "части", "частей") if b.n > 1 else "", span(b.whole)) if x)
        head = [label(b.title, "mx-podbig" if small else "mx-big", wrap=True, lines=3, ellipsize=3), label(b.author, "mx-title", visible=bool(b.author), cut=True), label(facts, "mx-note", wrap=True)]
        rest = [self.track, self.left, self.plan, buttons]
        self.track.set_margin_top(10)
        body = box(vertical=True)
        body.append(box(cover, box(*head, *([] if small else rest), vertical=True, spacing=4, hexpand=True, valign=Gtk.Align.CENTER), spacing=18 if small else 32, margin_top=6))
        for x in rest if small else ():
            body.append(x)
        if b.descr:
            body.append(long_text(app, podcasts.notes(b.descr, False), 4, 20))
        self.marks = Adw.Bin()
        body.append(self.marks)
        self.list = Gtk.ListBox(css_classes=["mx-tracks", "mx-episodes"], selection_mode=Gtk.SelectionMode.NONE)
        self.single = b.n == 1
        body.append(section(_("Главы"), self.list))
        self.list.connect("row-activated", lambda _l, row: row.go())
        page.put(scrolled(clamp(body, 1060)))
        self.fill()
        tinted(app, page, b.image)
        page.connect("map", lambda *_a: (self._hear not in app.pods.watchers and app.pods.watchers.append(self._hear), self.look()))
        page.connect("unmap", lambda *_a: self._hear in app.pods.watchers and app.pods.watchers.remove(self._hear))

    def _hear(self, ident):
        self.look()

    def _all(self):
        return self.app.db.all("SELECT * FROM episodes WHERE pod=? ORDER BY number", self.ident)

    def fill(self):
        app, rows = self.app, self._all()
        clear(self.list)
        self.rows, self.inner = [], []
        chapters = podcasts.chapters(rows[0]) if self.single and rows else []
        if chapters:  # один файл с главами внутри
            for i, c in enumerate(chapters):
                end = chapters[i + 1]["time"] if i + 1 < len(chapters) else rows[0].duration
                line = box(label(str(i + 1), "mx-time", width_chars=3, xalign=1), label(c["title"], "mx-title", wrap=True, hexpand=True), label(span(end - c["time"]), "mx-note"), spacing=14,
                           classes=["mx-track", "mx-episode"])
                row = Gtk.ListBoxRow(child=line)
                row.go = lambda t=c["time"], r=rows[0]: app.pods.open_book(r.id, t)
                self.inner.append((line, c["time"], end))
                self.list.append(row)
        else:
            for i, r in enumerate(rows, 1):
                part = Part(app, r, i)
                row = Gtk.ListBoxRow(child=part)
                row.go = lambda p=part: app.pods.open_book(p.r.id)
                self.rows.append(part)
                self.list.append(row)
        self.look()

    def look(self):
        app = self.app
        b, rows = books.one(app.db, self.ident), self._all()
        if not b:
            return
        speed = b.speed or app.settings["book_speed"]
        self.track.put(parts_of(app, b, rows))
        fresh = {r.id: r for r in rows}
        for part in self.rows:
            if part.r.id in fresh:
                part.look(fresh[part.r.id])
        p = app.player
        if self.inner:
            r = rows[0]
            spot = p.time if app.pods.now == r.id and p.active else r.position
            for line, start, end in self.inner:
                (line.add_css_class if r.done or spot >= end - 1 else line.remove_css_class)("mx-heard")
                (line.add_css_class if start <= spot < end and (spot > 1 or app.pods.now == r.id) and not r.done else line.remove_css_class)("on")
        on = p.current is not None and p.current.extra.get("book") == self.ident and not p.paused
        self.start.set_child(Adw.ButtonContent(label=_("Пауза") if on else _("Слушать ещё раз") if b.finished else _("Продолжить") if b.heard > 30 else _("Слушать"),
                                               icon_name="media-playback-pause-symbolic" if on else "media-playback-start-symbolic"))
        self.left.set_label(left_words(b)[:1].upper() + left_words(b)[1:])
        words = forecast(app.db, b, speed)
        self.plan.set_label(words)
        self.plan.set_visible(bool(words))
        self.speed.set_label(speed_text(speed))
        self._speeds(speed)
        self._bookmarks()

    def _speeds(self, now):
        if getattr(self, "shown", None) == now:
            return
        self.shown = now
        column = box(vertical=True)
        holder = Gtk.Popover(child=column, css_classes=["menu", "mx-menu"])
        for v in SPEEDS:
            row = Gtk.Button(label=speed_text(v), css_classes=["flat", "mx-menuitem", *(["mx-on"] if abs(v - now) < .01 else [])])
            row.connect("clicked", lambda _b, v=v: (holder.popdown(), self._speed(v)))
            column.append(row)
        self.speed.set_popover(holder)

    def _speed(self, value):
        now = self.app.player.current
        if now and now.extra.get("book") == self.ident:
            self.app.pods.speed(value)
        else:
            self.app.db.run("UPDATE pods SET speed=? WHERE id=?", value, self.ident)
        self.look()

    def _bookmarks(self):
        db, app = self.app.db, self.app
        rows = db.all("SELECT m.*, e.title part, e.number FROM marks m JOIN episodes e ON e.id=m.episode WHERE e.pod=? ORDER BY e.number, m.time", self.ident)
        if len(rows) == getattr(self, "marked", -1):
            return
        self.marked = len(rows)
        if not rows:
            return self.marks.set_child(None)
        line = Adw.WrapBox(child_spacing=8, line_spacing=8)
        for m in rows:
            b = Gtk.Button(css_classes=["mx-chip"], child=label(f"{clock(m.time)} · {m.note or m.part}", cut=True, max_width_chars=34), tooltip_text=_("Правая кнопка удаляет закладку"))
            b.connect("clicked", lambda _b, m=m: app.pods.open_book(m.episode, m.time))
            context(b, lambda m=m: [("user-trash-symbolic", _("Удалить закладку"), lambda: (db.run("DELETE FROM marks WHERE id=?", m.id), self._bookmarks()))])
            line.append(b)
        self.marks.set_child(section(_("Закладки"), line))


def home_shelf(app):
    rows = books.listing(app.db, "", "last", "now", 12)
    rows += books.listing(app.db, "", "added", "new", 12 - len(rows)) if len(rows) < 4 else []
    if not rows:
        return None
    cards = []
    for b in rows:
        card = book_card(app, b)
        cards.append(card)
    return shelf(cards)
