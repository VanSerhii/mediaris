"""Страница артиста: кто это и вся фильмография - роли, режиссура, сценарии. Данные из каталога TMDB, через сервер Lampac."""
import datetime

from gi.repository import Adw, Gtk

from .art import Canvas, Cover, fade, moving
from .base import _, plural
from .hub import ask
from .ui import Chips, Page, box, clamp, clear, empty, label, pill, scrolled, section

STEP = 60


def open_person(app, server, ident, name):
    app.window.push(PersonPage(app, server, ident, name))


def age(born, died=""):
    """Сколько лет, считая день рождения."""
    try:
        a = datetime.date.fromisoformat(born)
        b = datetime.date.fromisoformat(died) if died else datetime.date.today()
    except ValueError:
        return 0
    return b.year - a.year - ((b.month, b.day) < (a.month, a.day))


def years(works):
    """[(десятилетие, сколько работ)] без пропусков."""
    found = [int(r["year"]) // 10 * 10 for r in works if r.get("year")]
    return [(y, found.count(y)) for y in range(min(found), max(found) + 1, 10)] if found else []


class Career(Canvas):
    """Работы по десятилетиям: столбики вырастают при открытии."""
    __gtype_name__ = "MxCareer"

    def __init__(self, rows):
        super().__init__(60 * len(rows), 132, can_target=False, halign=Gtk.Align.START)
        self.rows, self.grown = rows, 0.0
        self.update_property([Gtk.AccessibleProperty.LABEL], [", ".join(f"{y}: {n}" for y, n in rows)])
        self.connect("map", lambda *_a: self.grown < 1 and self._grow())

    def _grow(self):
        def flow(v):
            self.grown = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 900 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def draw(self, paint, w, h):
        most = max(n for _y, n in self.rows)
        for i, (year, n) in enumerate(self.rows):
            x, tall = i * 60 + 8, max(4 if n else 1, (h - 56) * n / most * self.grown)
            paint.gradient(x, h - 28 - tall, 44, tall, [(0, self.accent), (1, fade(self.accent, .45))], 7, True)
            if n:
                paint.text(str(n), x + 22, h - 28 - tall - 21, 14, self.ink, 700, .5)
            paint.text(str(year), x + 22, h - 22, 13, fade(self.ink, .75), 500, .5)


class PersonPage(Page):
    def __init__(self, app, server, ident, name):
        super().__init__(app, name or " ")
        self.server, self.ident, self.name, self.data = server, ident, name, None
        self.kind, self.order, self.shown = "", "old", STEP
        self.body = box(vertical=True)
        self.body.append(Adw.Spinner(width_request=44, height_request=44, margin_top=120, halign=Gtk.Align.CENTER))
        self.put(scrolled(clamp(self.body, 1500)))
        self.connect("map", lambda *_a: self._load())
        self.connect("unmap", lambda *_a: app.window.untint(self))

    def _load(self):
        from .hall import dress
        dress(self.app, self)
        if self.data:
            return

        def done(data):
            self.data = data
            self.set_title(data["name"])
            self.draw_page()

        def fail(error):
            clear(self.body)
            self.body.append(empty("avatar-default-symbolic", self.name, str(error)))
        ask(self.app, lambda: self.server.person(self.ident, self.name), done, fail)

    def draw_page(self):
        app, d = self.app, self.data
        clear(self.body)
        photo = Cover(app.images, size=330, ratio=2 / 3, radius=20, icon="avatar-default-symbolic", valign=Gtk.Align.START, halign=Gtk.Align.START)
        photo.set_size_request(220, 330)
        photo.show_image(d["photo"], d["name"])
        old = age(d["born"], d["died"])
        day = lambda t: ".".join(reversed(t.split("-")))
        life = f"{day(d['born'])} - {day(d['died'])}" if d["died"] and d["born"] else day(d["born"]) if d["born"] else ""
        facts = "   ·   ".join(x for x in (life, plural(old, "год", "года", "лет") if old else "", d["place"]) if x)
        works = [r for r in d["works"] if r["kind_"] != "talk"]
        words = box(label(d["name"], "mx-filmtitle", wrap=True, lines=2), label(facts, "mx-title", wrap=True, visible=bool(facts)), vertical=True, spacing=10, hexpand=True, valign=Gtk.Align.CENTER)
        words.append(label(" · ".join(x for x in (plural(sum(r["type"] == "movie" for r in works), "фильм", "фильма", "фильмов"), plural(sum(r["type"] == "show" for r in works), "сериал", "сериала", "сериалов")) if x[:2] != "0 "), "mx-note"))
        if d["bio"]:
            bio = label(" ".join(d["bio"].split()), "mx-filmtext", wrap=True, lines=5, cut=True, max_width_chars=95)
            words.append(bio)
            more = pill(_("Читать целиком"), lambda: (bio.set_lines(-1), bio.set_ellipsize(0), more.set_visible(False)))
            more.set_halign(Gtk.Align.START)
            more.set_visible(len(d["bio"]) > 480)
            words.append(more)
        rows = years(works)
        if len(rows) > 1:
            view = Gtk.ScrolledWindow(child=Career(rows), vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL, propagate_natural_height=True, margin_top=6)
            words.append(box(label(_("Работы по десятилетиям"), "mx-title"), view, vertical=True, spacing=4))
        self.body.append(box(photo, words, vertical=app.window.narrow, spacing=34, margin_top=16, margin_bottom=8))
        kinds = [("", _("Всё"))] + [(k, t) for k, t in (("movie", _("Фильмы")), ("show", _("Сериалы")), ("talk", _("Передачи"))) if any(r["kind_"] == k for r in d["works"])]
        orders = Chips([("old", _("От первого к последнему")), ("new", _("Сначала новые")), ("popular", _("Популярное")), ("rating", _("По оценке"))], self.order, lambda v: self._set("order", v))
        bar = Adw.WrapBox(child_spacing=18, line_spacing=8, margin_top=6, margin_bottom=10)
        if len(kinds) > 2:
            bar.append(Chips(kinds, self.kind, lambda v: self._set("kind", v)))
        bar.append(orders)
        self.grid = Adw.WrapBox(child_spacing=18, line_spacing=20)
        self.more = pill(_("Показать ещё"), self._more)
        self.more.set_halign(Gtk.Align.CENTER)
        self.more.set_margin_top(18)
        self.count = label("", "mx-note")
        self.body.append(section(_("Фильмография"), box(bar, self.count, self.grid, self.more, vertical=True, spacing=8)))
        self._fill()

    def _set(self, name, value):
        setattr(self, name, value)
        self.shown = STEP
        self._fill()

    def _more(self):
        self.shown += STEP
        self._fill()

    def rows(self):
        rows = [r for r in self.data["works"] if (r["kind_"] == self.kind if self.kind else r["kind_"] != "talk")]
        if self.order == "old":  # по дате выхода; без даты - ещё не вышедшие, они в конце
            rows.sort(key=lambda r: r["date"] or "9999")
        elif self.order == "new":
            rows.sort(key=lambda r: r["date"] or "0", reverse=True)
        elif self.order == "rating":  # оценка пары зрителей ни о чём не говорит
            rows.sort(key=lambda r: (r["votes"] >= 50, r["rating"] or 0), reverse=True)
        return rows

    def _fill(self):
        from .network import make_card
        clear(self.grid)
        rows = self.rows()
        self.count.set_label(plural(len(rows), "работа", "работы", "работ"))
        for r in rows[:self.shown]:
            card = make_card(self.app, r, self.app.settings["hall_cards"])
            card.note.set_label(" · ".join(x for x in (str(r["year"] or ""), r["part"]) if x))
            card.note.set_visible(True)
            card.note.set_tooltip_text(r["part"] or None)
            self.grid.append(card)
        self.more.set_visible(len(rows) > self.shown)
