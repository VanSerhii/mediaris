"""Страница фильма: актёры с фотографиями, реакции, рецензии и отзывы зрителей.
Рецензии приходят из каталога TMDB, реакции и отзывы - от зрителей Lampa. И то и другое передаёт свой сервер Lampac, сама программа к этим сайтам не ходит."""
from gi.repository import Adw, Gdk, Gtk

from .art import Canvas, moving, rgba
from .base import _, number, plural
from .hub import ask
from .ui import Card, box, clear, label, pill, scrolled, section, shelf

VOTES = {"fire": ("Супер", "#ff6b3d"), "nice": ("Неплохо", "#f5b52e"), "think": ("Смотрибельно", "#38a3ff"), "bore": ("Скука", "#8b90a6"), "shit": ("Плохо", "#a4656f")}
STEP = 6


def people(app, cast, server=None):
    """Актёры. Щелчок открывает всю фильмографию - через каталог сервера Lampac."""
    from .client import chosen
    source = server if server and server.kind == "lampac" else chosen(app)
    cards = []
    for name, role, photo, *ident in cast:
        card = Card(app, 128, 2 / 3, "avatar-default-symbolic", play=False, fixed=True)
        card.put(None, photo, name, role)
        card.note.set_tooltip_text(role)
        if source:
            from .person import open_person
            press(card, lambda name=name, ident=ident: open_person(app, source, ident[0] if ident else 0, name))
            card.set_tooltip_text(_("Вся фильмография"))
        cards.append(card)
    return section(_("В ролях"), shelf(cards, 16))


def press(card, action):
    """Карточка, которую можно нажать мышью и с клавиатуры."""
    card.set_cursor(Gdk.Cursor.new_from_name("pointer"))
    card.set_focusable(True)
    card.set_accessible_role(Gtk.AccessibleRole.BUTTON)
    card.add_css_class("mx-press")
    click = Gtk.GestureClick()
    click.connect("released", lambda *_a: action())
    card.add_controller(click)
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Return, Gdk.KEY_space) and (action() or True))
    card.add_controller(keys)


class Bar(Canvas):
    """Доли реакций одной полосой."""
    __gtype_name__ = "MxVotes"

    def __init__(self, votes):
        super().__init__(200, 18, hexpand=True, can_target=False)
        self.votes, self.grown = votes, 0.0
        self.connect("map", self._grow)

    def _grow(self, _w):
        def flow(v):
            self.grown = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 800 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def draw(self, paint, w, h):
        total, x, room = sum(self.votes.values()), 0.0, w - 3 * (len(self.votes) - 1)
        for kind, (_name, color) in VOTES.items():
            if self.votes.get(kind):
                wide = max(6, room * self.votes[kind] / total) * self.grown
                paint.box(x, 0, wide, h, rgba(color), 5)
                x += wide + 3


def verdict(votes):
    total = sum(votes.values())
    good = votes.get("fire", 0) + votes.get("nice", 0)
    names = Adw.WrapBox(child_spacing=22, line_spacing=8)
    for kind, (name, color) in VOTES.items():
        if votes.get(kind):
            dot = label("●", valign=Gtk.Align.CENTER)
            dot.set_markup(f'<span foreground="{color}">●</span>')
            names.append(box(dot, label(_(name), "mx-title"), label(number(votes[kind]), "mx-note", "numeric"), spacing=8))
    share = box(label(f"{round(good * 100 / total)} %", "mx-votebig", "numeric"), label(_("понравилось"), "mx-note"), vertical=True, valign=Gtk.Align.CENTER)
    side = box(Bar(votes), names, vertical=True, spacing=14, hexpand=True, valign=Gtk.Align.CENTER)
    return section(_("Реакции зрителей"), box(share, side, spacing=28, classes=["mx-tile", "mx-voice"]), note=plural(total, "голос", "голоса", "голосов"))


def day(text):
    return ".".join(reversed(text.split("-"))) if text else ""


def full(app, r):
    """Отзыв целиком."""
    words = label(r["text"], "mx-filmtext", wrap=True, valign=Gtk.Align.START, margin_start=26, margin_end=26, margin_top=6, margin_bottom=26)
    view = Adw.ToolbarView(content=scrolled(words))
    view.add_top_bar(Adw.HeaderBar())
    high = min(620, 110 + (len(r["text"]) // 72 + 2 * r["text"].count("\n")) * 27)
    d = Adw.Dialog(title=r["who"], content_width=app.window.fitted(680, True), content_height=app.window.fitted(high), child=view)
    d.present(app.window)
    return d


def voice(app, r, lines):
    """Карточка рецензии или отзыва. Длинное открывается целиком."""
    note = day(r.get("day") or "")
    head = box(Adw.Avatar(size=36, text=r["who"], show_initials=True), box(label(r["who"], "mx-title", cut=True), label(note, "mx-note", cut=True, visible=bool(note)), vertical=True,
               hexpand=True, valign=Gtk.Align.CENTER), spacing=12)
    if r.get("rating"):
        head.append(label(f"★ {r['rating']:.0f}", "mx-tag", "mx-star", valign=Gtk.Align.CENTER))
    if r.get("likes"):
        head.append(label(f"♥ {number(r['likes'])}", "mx-note", "numeric", valign=Gtk.Align.CENTER))
    text = label(" ".join(r["text"].split()), "mx-voicetext", wrap=True, lines=lines, cut=True, max_width_chars=44, valign=Gtk.Align.START, vexpand=True)
    card = box(head, text, vertical=True, spacing=12, classes=["mx-tile", "mx-voice"])
    if len(r["text"]) > lines * 46:
        button = Gtk.Button(child=card, css_classes=["flat", "mx-voicekey"], tooltip_text=_("Читать целиком"))
        button.connect("clicked", lambda *_a: full(app, r))
        return button
    return card


class Voices(Gtk.Box):
    """Реакции, рецензии и отзывы. Появляются, когда пришли; если их нет - места не занимают."""

    def __init__(self, app, server):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.server = app, server
        self.token, self.film, self.page, self.rows = 0, None, 1, []

    def load(self, item):
        if self.film is not None or item["type"] not in ("movie", "show"):
            return
        from .client import chosen
        source = self.server if self.server.kind == "lampac" else chosen(self.app)
        if not source:
            return
        self.film = {}

        def work():
            film = source.same(item)
            return (film, source.votes(film), source.reviews(film), source.talk(film)) if film else None

        def done(result):
            if not result:
                return
            self.film, votes, reviews, (rows, self.total) = result
            if sum(votes.values()) > 2:
                self.append(verdict(votes))
            if reviews:
                cards = []
                for r in reviews:
                    card = voice(self.app, r, 7)
                    card.set_size_request(370, 290)
                    cards.append(card)
                self.append(section(_("Рецензии"), shelf(cards, 14), note=_("из каталога TMDB")))
            if rows:
                self.rows, self.source, self.shown = rows, source, STEP
                self.list = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=1, homogeneous=True, column_spacing=14, row_spacing=14,
                                        css_classes=["mx-flow"])
                self.more = pill(_("Показать ещё"), self._more)
                self.more.set_halign(Gtk.Align.CENTER)
                self.more.set_margin_top(14)
                self.append(section(_("Отзывы зрителей"), box(self.list, self.more, vertical=True), note=_("от зрителей Lampa")))
                self._fill()
        ask(self.app, work, done, lambda _e: None)

    def _fill(self):
        clear(self.list)
        for r in self.rows[:self.shown]:
            card = voice(self.app, r, 5)
            card.set_size_request(300, -1)
            self.list.append(card)
        self.more.set_visible(self.shown < max(len(self.rows), self.total))

    def _more(self):
        self.shown += STEP
        if self.shown <= len(self.rows) or len(self.rows) >= self.total:
            return self._fill()
        self.more.set_sensitive(False)

        def done(result):
            self.more.set_sensitive(True)
            self.page += 1
            known = {(r["who"], r["text"]) for r in self.rows}
            fresh = [r for r in result[0] if (r["who"], r["text"]) not in known]
            self.rows += fresh
            if not fresh:
                self.total = len(self.rows)
            self._fill()
        ask(self.app, lambda: self.source.talk(self.film, self.page + 1), done, lambda _e: self.more.set_sensitive(True))
