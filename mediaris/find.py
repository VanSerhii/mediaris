"""Поиск по всей программе: сначала то, что уже есть у вас, потом эфир, радио и каталог Lampac. Один и тот же список - в общем поиске и на странице Lampac."""
import re
import time

from gi.repository import GLib, Gtk

from . import radio
from .art import Cover
from .base import _, fold, hhmm
from .ui import box, clear, label

GROUPS = ("film", "music", "book", "podcast", "radio", "tv", "lampac")


def titles():
    return {"film": _("Фильмы и сериалы у вас"), "music": _("Музыка"), "book": _("Аудиокниги"), "podcast": _("Подкасты"), "radio": _("Радио"), "tv": _("ТВ"), "lampac": _("Через Lampac")}


def day_name(stamp):
    from .dialogs import day_name as name
    return name(stamp)


# ---- одно ли это кино ---------------------------------------------------------------------
def bare(text):
    return re.sub(r"[^\w]+", " ", fold(text or "")).strip()


def same(film, title, year=0, tmdb="", also=""):
    """Тот же фильм: по номеру в каталоге, иначе по названию и году."""
    if tmdb and film.get("tmdb"):
        return str(film["tmdb"]) == str(tmdb)
    names = {bare(film.get(k)) for k in ("title", "original")} - {""}
    if not names & ({bare(title), bare(also)} - {""}):
        return False
    a, b = base_year(film.get("year")), base_year(year)
    return not a or not b or abs(a - b) <= 1


def base_year(text):
    found = re.search(r"(?:19|20)\d\d", str(text or ""))
    return int(found[0]) if found else 0


def owned(app, title, year=0, tmdb="", also="", kind="movie", found=None):
    """Есть ли это уже у вас: на диске, в подписке ТВ, на домашних серверах. found(место, подпись, открыть) - по мере ответов."""
    db, w = app.db, app.window
    seen = set()

    def tell(place, note, go):
        if place not in seen:
            seen.add(place)
            found(place, note, go)
    first = f"%{bare(title).split(' ')[0]}%" if bare(title) else "%"
    if kind == "show":
        row = next((r for r in db.all("SELECT * FROM videos WHERE show<>'' AND search LIKE ? GROUP BY show", first) if bare(r.show) in (bare(title), bare(also))), None)
    else:
        row = next((r for r in db.all("SELECT * FROM videos WHERE (show IS NULL OR show='') AND search LIKE ?", first) if same({"title": r.title, "year": r.year}, title, year, "", also)), None)
    if row:
        tell(_("Этот компьютер"), f"{row.height}p" if row.height else "", lambda row=row: w.play_video(row))
    for r in db.all("SELECT * FROM channels WHERE kind=? AND search LIKE ? LIMIT 400", "series" if kind == "show" else "movie", first):
        if kind != "show" and same({"title": re.sub(r"\s*[\[(].*?[\])]\s*", " ", r.name), "year": r.name}, title, year, "", also):
            tell(_("ТВ"), r.grp or "", lambda r=r: w.play_movie(r))
            break

    def far(server, rows):
        if server.kind == "lampac":
            return
        for i in rows:
            if i["type"] == kind and same(i, title, year, tmdb, also):
                from .network import open_item
                return tell(server.title, i.quality or "", lambda: (w.go("net"), open_item(app, i)))
    for text in dict.fromkeys(x for x in (title, also) if x):  # дома фильм может быть подписан на языке оригинала
        app.hub.search(text, far)


# ---- список находок --------------------------------------------------------------------------
class Results(Gtk.Box):
    """Находки по разделам. skip - чего не показывать, few - коротко, для подсказки над каталогом."""
    __gtype_name__ = "MxResults"

    def __init__(self, app, run, skip=(), few=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.run_, self.skip, self.few = app, run, set(skip), few
        self.text, self.token, self.wish, self.n, self.places, self.exact = "", 0, "", 0, {}, False
        self.told = label("", "mx-owned", wrap=True, visible=False, margin_start=20, margin_end=20, margin_bottom=6)
        self.listing = Gtk.ListBox(css_classes=["mx-tracks"], margin_start=12, margin_end=12, margin_bottom=12)
        self.listing.set_sort_func(lambda a, b: (a.order > b.order) - (a.order < b.order))
        self.listing.set_header_func(self._head)
        self.listing.connect("row-activated", lambda _l, row: self.run(row))
        self.append(self.told)
        self.append(self.listing)

    def _head(self, row, before):
        group = getattr(row, "group", "")
        row.set_header(label(titles()[group], "mx-findhead", margin_top=12, margin_start=10, margin_bottom=4) if group and group != getattr(before, "group", "") else None)

    def run(self, row=None):
        row = row or self.listing.get_selected_row()
        if row and hasattr(row, "action"):
            self.run_()
            GLib.idle_add(lambda: row.action() and False)

    def line(self, icon, image, title, note, kind, action, contain=False, ratio=1.0, group=""):
        cover = Cover(self.app.images, size=40, ratio=ratio, radius=7, icon=icon, contain=contain)
        cover.shade = False
        cover.show_image(image or "", title)
        row = Gtk.ListBoxRow(child=box(cover, box(label(title, "mx-title", cut=True), label(note, "mx-note", cut=True, visible=bool(note)), vertical=True, hexpand=True, valign=Gtk.Align.CENTER),
                                       label(kind, "mx-note"), spacing=12, classes=["mx-track"]))
        self.n += 1
        row.action, row.group, row.name = action, group, title
        row.order = (group != self.wish, GROUPS.index(group) if group else -1, self.n)
        chosen = self.listing.get_selected_row()
        top = not chosen or not hasattr(chosen, "action") or getattr(chosen, "auto", False)
        if self.none:
            self.listing.remove(self.none)
            self.none = None
        self.listing.append(row)
        if top and not self.few:  # выбранной остаётся самая верхняя, пока человек сам не пошёл стрелками
            first = self.listing.get_row_at_index(0)
            if chosen:
                chosen.auto = False
            first.auto = True
            self.listing.select_row(first)
        self.changed()

    none = None

    def changed(self):
        """Для подсказки над каталогом: видна, только когда есть что сказать."""
        if self.few:
            self.set_visible(self.n > 0)

    def empty(self):
        if not self.n and not self.none and not self.few:
            self.none = Gtk.ListBoxRow(selectable=False, activatable=False, child=label(_("Ничего не нашлось"), "mx-note", xalign=.5, margin_top=40))
            self.none.order = (True, 99, 0)
            self.listing.append(self.none)

    def reset(self):
        clear(self.listing)
        self.none, self.n, self.places = None, 0, {}
        self.token += 1
        self.exact = False
        self.told.set_visible(False)
        self.changed()

    def _own(self, group, place, title=""):
        """«Это уже есть у вас» - когда то же самое нашлось и в каталоге Lampac, или мы и так стоим на его странице."""
        self.places.setdefault(group, [])
        if place not in self.places[group]:
            self.places[group].append(place)
        self.exact = self.exact or group == "film" and bare(title) == bare(self.text)
        mine = self.places.get("film")
        if mine and ("lampac" in self.places or self.few and "lampac" in self.skip):
            self.told.set_label(f"{_('Уже есть у вас') if self.exact else _('Похожее есть у вас')}: {', '.join(mine[:3])}" + (f". {_('Lampac не нужен')}" if self.exact else ""))
            self.told.set_visible(True)

    def search(self, text, wish=""):
        app, db, w = self.app, self.app.db, self.app.window
        self.reset()
        self.text, self.wish = text, wish if wish in GROUPS else ""
        token, few = self.token, self.few
        here = _("Этот компьютер")
        many = lambda n: min(n, 2) if few else n
        for r in db.albums("artist", text)[:many(5)]:
            self.line("mx-album-symbolic", r.cover, r.album, r.aa, _("альбом"), lambda r=r: w.open_album(r.aa, r.album), group="music")
        for r in db.artists(text)[:many(3)]:
            if fold(text) in fold(r.name):
                self.line("mx-artist-symbolic", r.cover, r.name, "", _("исполнитель"), lambda r=r: w.open_artist(r.name), group="music")
        songs = db.find_tracks(text, "plays DESC, title", many(8))
        for i, r in enumerate(songs):
            self.line("mx-music-symbolic", r.cover, r.title, r.artist, _("песня"), lambda i=i: w.play_tracks(songs, i), group="music")
        words = [f"%{x}%" for x in fold(text).split()]
        cond = " AND ".join(["search LIKE ?"] * len(words)) or "1"
        for r in db.all(f"SELECT * FROM videos WHERE {cond} ORDER BY last DESC LIMIT {many(8)}", *words):
            self.line("mx-film-symbolic", r.thumb, f"{r.show} · {r.season}×{r.episode:02}" if r.show else r.title, r.title if r.show else str(r.year or ""), here,
                      lambda r=r: w.play_video(r), ratio=1.5, group="film")
            self._own("film", here, r.show or r.title)
        for r in db.all(f"SELECT * FROM pods WHERE sub=5 AND {cond} ORDER BY title LIMIT {many(4)}", *words):
            from .bookpage import book_page
            self.line("mx-book-symbolic", r.image, r.title, r.author, _("аудиокнига"), lambda r=r: (w.go("books"), w.push(book_page(app, r.id))), group="book")
        if app.settings["pod_on"]:
            from . import podcasts
            from .podpage import ICON, episode_page, pod_page, when
            for r in db.all(f"SELECT * FROM pods WHERE sub=1 AND {cond} ORDER BY title LIMIT {many(4)}", *words):
                self.line(ICON, r.image, r.title, r.author, _("подкаст"), lambda r=r: (w.go("podcasts"), w.push(pod_page(app, r.id))), group="podcast")
            for r in db.all(podcasts.JOIN + f"WHERE p.sub=1 AND {cond.replace('search', 'e.search')} ORDER BY e.date DESC LIMIT {many(4)}", *words):
                self.line(ICON, r.image or r.pod_image, r.title, f"{r.pod_title} · {when(r.date)}", _("выпуск"), lambda r=r: (w.go("podcasts"), w.push(episode_page(app, r))), group="podcast")
            if len(text) > 2 and not few:
                def catalogue():
                    w.go("podcasts", True)
                    w.pages["podcasts"].search.set_text(text)
                self.line(ICON, "", text, _("Искать среди всех подкастов"), "", catalogue, group="podcast")
        now = w.now_map()
        rows = db.channels("live", "", text, many(8))
        for r in rows:
            self.line("mx-tv-symbolic", r.logo, r.name, now[r.epg].title if r.epg in now else r.grp, _("канал"), lambda r=r: w.play_channels(rows, rows.index(r)), True, 1.5, "tv")
        for r in db.channels("movie", "", text, many(5)):
            self.line("mx-film-symbolic", r.logo, r.name, r.grp, _("ТВ"), lambda r=r: w.play_movie(r), group="film")
            self._own("film", _("ТВ"), r.name)
        self._stations(text, token)
        if len(text) > 2:
            db.con.create_function("fold", 1, fold, deterministic=True)
            shows = db.all("""SELECT e.*, c.id cid, c.name cname, c.logo clogo FROM epg e JOIN channels c ON c.epg=e.ch
                WHERE e.stop>? AND e.start<? AND fold(e.title) LIKE ? GROUP BY e.ch, e.start ORDER BY e.start LIMIT ?""",
                           time.time(), time.time() + 3 * 86400, f"%{fold(text)}%", many(10))
            for r in shows:
                self.line("mx-guide-symbolic", r.clogo, r.title, f"{r.cname} · {day_name(r.start)}, {hhmm(r.start)}", _("передача"), lambda r=r: w.programme_dialog(db.channel(r.cid), r), True, 1.5, "tv")
            app.hub.search(text, lambda server, items: self._far(token, server, items))
        self.empty()

    def _far(self, token, server, items):
        """Ответы домашних серверов приходят чуть позже."""
        from .network import item_icon, note_of, open_item
        if token != self.token or server.kind in self.skip:
            return
        for i in items[:3 if self.few else 10]:
            group = "lampac" if server.kind == "lampac" else "music" if i["type"] in ("track", "album", "artist") else "film"
            self.line(item_icon(i), i.cover, i.title, f"{i.show} · {note_of(i)}" if i["type"] == "episode" else note_of(i), server.title,
                      lambda i=i: (self.app.window.go("net"), open_item(self.app, i)), group=group)
            if group != "music":
                self._own(group, server.title, i.show if i["type"] == "episode" else i.title)

    def summary(self):
        """Коротко вслух: где нашлось."""
        first = self.listing.get_row_at_index(0)
        if not self.n or not hasattr(first, "action"):
            return _("Ничего не нашлось")
        film = self.places.get("film")
        if film and self.exact:
            return f"{_('Уже есть у вас')}: {film[0]}."
        names, row = [], first
        while row and len(names) < 2:
            if getattr(row, "name", "") and row.name not in names:
                names.append(row.name)
            row = self.listing.get_row_at_index(row.get_index() + 1)
        return f"{_('Нашлось')}: {', '.join(names)}."

    def _stations(self, text, token):
        """Свои станции сразу, из открытого каталога - когда ответит. «Джаз» и «рок» - это жанры, а не названия."""
        app, w, seen = self.app, self.app.window, set()

        def show(rows, note):
            for r in rows:
                if r["uuid"] not in seen:
                    seen.add(r["uuid"])
                    self.line("mx-radio-symbolic", r["icon"], r["name"], note(r), _("станция"), lambda r=r: w.play_station(r), True, group="radio")
        mine = [r for r in app.db.all("SELECT * FROM stations ORDER BY fav DESC, plays DESC") if all(x in fold(r.name) for x in fold(text).split())]
        show([dict(r) for r in mine[:2 if self.few else 4]], lambda r: _("Ваша станция") if r.get("fav") else _("Вы слушали"))
        if len(text) < 3 or self.few and not self.wish == "radio":
            return
        genre = next((tag for tag, name in radio.GENRES if bare(text) in (bare(name), bare(_(name)), tag)), "")

        def work():
            try:
                return radio.stations("" if genre else text, genre, "", 6)
            except Exception:  # без связи просто не будет чужих станций
                return []

        def later():
            if token == self.token:
                app.background(work, lambda rows: token == self.token and show(rows[:6], lambda r: ", ".join(x for x in (r["country"], (r["tags"] or "").split(",")[0]) if x)))
            return False
        GLib.timeout_add(350, later)  # каталог общий и бесплатный: не дёргаем его на каждую букву
