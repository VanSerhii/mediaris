"""Разделы: главная, музыка, видео, радио."""
import os

import time

from gi.repository import Adw, GLib, Gtk

from . import radio, voice
from .art import Cover
from .base import _, clock, fold, plural, span
from .engine import track_media
from .net import NetError
from .preview import Peek
from .kids import entry as kids_entry
from .ui import (Card, Chips, Grid, List, Page, TrackRow, box, clamp, clear, empty, icon_button, label, menu_popover,
                 pill, scrolled, section, wide_chips)


def quality(row):
    w = row.width or 0
    name = "8K" if w > 5000 else "4K" if w > 3000 else "HD" if w > 1100 else ""
    return (name + " HDR").strip() if row.hdr else name


def video_note(row):
    if row.show:
        return f"{_('Сезон')} {row.season}, {_('серия')} {row.episode}"
    return " · ".join(x for x in (str(row.year or ""), span(row.duration) if row.duration else "") if x)


def video_part(row):
    return 1.0 if row.watched else (row.position or 0) / row.duration if row.duration else 0.0


def video_peek(r):
    """Своё видео под указателем; у стопки (сериал, папка) показывать нечего."""
    if not r.get("path") or r.get("n"):
        return None
    begun = (r.position or 0) > 30 and not r.watched
    note = f"{r.season}×{r.episode:02} · {r.title}" if r.show else video_note(r)
    return Peek(r.path, r.show or r.title, note, f"{_('Осталось')} {span(r.duration - r.position)}" if begun and r.duration else quality(r),
                video_part(r) if begun else 0, r.thumb or "", start=r.position if begun else 0)


# ---- музыка ----------------------------------------------------------------

class Tracks(Gtk.ListBox):
    """Короткий список песен внутри страницы."""

    def __init__(self, app, rows, cover=False, album=False, numbers=False, play=None, menu=None):
        super().__init__(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE)
        self.app, self.data = app, rows
        disc = None
        many = len({r["disc"] for r in rows if r["disc"]}) > 1 if numbers else False
        for i, r in enumerate(rows):
            if many and r["disc"] != disc:
                disc = r["disc"]
                self.append(Gtk.ListBoxRow(activatable=False, selectable=False, child=label(
                    f"{_('Диск')} {disc}", "mx-side-title")))
            row = TrackRow(app, cover, album, menu or (lambda row, i: app.window.track_menu(row, rows, i)))
            row.put(r, i, r["track"] or i + 1 if numbers else None)
            line = Gtk.ListBoxRow(child=row)
            line.place = i
            self.append(line)
        self.connect("row-activated", lambda _b, line: hasattr(line, "place") and (play or self._play)(line.place))
        self._hook = app.player.connect("media", lambda *_a: self.mark())
        self.connect("destroy", lambda *_a: app.player.disconnect(self._hook))

    def _play(self, place):
        self.app.window.play_tracks(self.data, place)

    def mark(self):
        line = self.get_first_child()
        while line:
            if isinstance(line.get_child(), TrackRow):
                line.get_child().mark()
            line = line.get_next_sibling()


def head(app, image, title, lines, buttons, round_=False, icon="mx-music-symbolic"):
    cover = Cover(app.images, size=220, radius=110 if round_ else 16, icon=icon, valign=Gtk.Align.CENTER)
    cover.show_image(image or "", title)
    words = box(vertical=True, spacing=6, valign=Gtk.Align.CENTER, hexpand=True)
    words.append(label(title, "mx-big", wrap=True, lines=3))
    for text in lines:
        if text:
            words.append(text if isinstance(text, Gtk.Widget) else label(text, "mx-note", wrap=True))
    words.append(box(*buttons, spacing=10, margin_top=12))
    return box(cover, words, spacing=28, margin_top=10, margin_bottom=20)


def album_page(app, artist, album):
    rows = app.db.album(artist, album)
    page = Page(app, album)
    if not rows:
        page.put(empty("mx-album-symbolic", _("Альбом пропал"), _("Файлы удалены или перемещены.")))
        return page
    w = app.window
    first = rows[0]
    who = Gtk.Button(label=artist or _("Неизвестный исполнитель"), css_classes=["flat", "mx-more", "mx-flush"], halign=Gtk.Align.START)
    who.connect("clicked", lambda *_a: w.open_artist(artist))
    year = max(r.year or 0 for r in rows)
    facts = " · ".join(x for x in (str(year or ""), first.genre, plural(len(rows), "песня", "песни", "песен"),
                                   span(sum(r.duration or 0 for r in rows))) if x)
    tags = box(spacing=6, margin_top=2)
    for text in w.tech_tags(track_media(first)):
        tags.append(label(text, "mx-tag"))
    more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, w.album_menu(
        {"aa": artist, "album": album, "cover": first.cover})), ["circular"])
    body = box(head(app, max(r.cover or "" for r in rows), album, [who, facts, tags], [
        pill(_("Играть"), lambda: w.play_tracks(rows, 0), "suggested-action", icon="media-playback-start-symbolic"),
        pill(_("Вперемешку"), lambda: w.play_tracks(rows, 0, True), icon="media-playlist-shuffle-symbolic"), more]),
        Tracks(app, rows, numbers=True), vertical=True)
    page.put(scrolled(clamp(body, 1000)))
    app.images.palette(max(r.cover or "" for r in rows), lambda c: page.get_mapped() and w.tint(c))
    page.connect("map", lambda *_a: app.images.palette(max(r.cover or "" for r in rows), w.tint))
    page.connect("unmap", lambda *_a: w.tint(None))
    return page


def artist_page(app, name):
    w, db = app.window, app.db
    albums = db.albums("year", artist=name)
    top = db.all("SELECT * FROM tracks WHERE albumartist=? OR artist=? ORDER BY plays DESC, fav DESC, year DESC LIMIT 8",
                 name, name)
    whole = db.all("SELECT * FROM tracks WHERE albumartist=? OR artist=? ORDER BY year, album, disc, track", name, name)
    page = Page(app, name)
    cover = next((a.cover for a in albums if a.cover), "")
    body = box(head(app, cover, name, [f"{plural(len(albums), 'альбом', 'альбома', 'альбомов')} · "
                                       f"{plural(len(whole), 'песня', 'песни', 'песен')}"], [
        pill(_("Играть всё"), lambda: w.play_tracks(whole, 0), "suggested-action", icon="media-playback-start-symbolic"),
        pill(_("Вперемешку"), lambda: w.play_tracks(whole, 0, True), icon="media-playlist-shuffle-symbolic")], True,
        "mx-artist-symbolic"), vertical=True)
    if top:
        body.append(section(_("Популярное у вас") if any(t.plays for t in top) else _("Песни"), Tracks(app, top, True)))
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8, min_children_per_line=2,
                       homogeneous=True, column_spacing=6, row_spacing=6)
    for a in albums:
        card = Card(app, 150, menu=w.album_menu)
        card.put(a, a.cover, a.album, str(a.year or ""))
        flow.append(card)
    flow.connect("child-activated", lambda _f, c: w.open_album(c.get_child().row.aa, c.get_child().row.album))
    body.append(section(_("Альбомы"), flow))
    page.put(scrolled(clamp(body, 1100)))
    return page


def list_page(app, title, load, note="", icon="mx-queue-symbolic", ident=None, tools=None):
    """Список песен как страница: плейлист, любимое, жанр."""
    w = app.window
    page = Page(app, title)

    def refresh():
        rows = [r for r in load() if r["path"]]
        if not rows:
            page.put(empty(icon, title, _("Здесь пока пусто. Добавляйте песни через меню у строки песни.")) if not tools else empty(icon, title, _("Под эти правила сейчас ничего не подходит."), pill(tools[0][1], tools[0][2], "suggested-action")))
            return

        def menu(row, i):
            entries = w.track_menu(row, rows, i)
            if ident is not None:
                def drop():
                    app.db.playlist_set(ident, [r["path"] for k, r in enumerate(rows) if k != i])
                    refresh()
                entries += [None, ("list-remove-symbolic", _("Убрать из плейлиста"), drop)]
            return entries
        cover = next((r["cover"] for r in rows if r["cover"]), "")
        buttons = [pill(_("Играть"), lambda: w.play_tracks(rows, 0), "suggested-action", icon="media-playback-start-symbolic"),
                   pill(_("Вперемешку"), lambda: w.play_tracks(rows, 0, True), icon="media-playlist-shuffle-symbolic")]
        if tools:
            other = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(other, tools), ["circular"])
            buttons.append(other)
        if ident is not None:
            more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, [
                ("document-edit-symbolic", _("Переименовать"), lambda: w.rename_playlist(ident)),
                kids_entry(app, "playlist", ident, title, cover), ("document-save-symbolic", _("Сохранить как M3U"), lambda: w.export_playlist(ident)),
                ("user-trash-symbolic", _("Удалить плейлист"), lambda: w.delete_playlist(ident))]), ["circular"])
            buttons.append(more)
        facts = f"{plural(len(rows), 'песня', 'песни', 'песен')} · {span(sum(r['duration'] or 0 for r in rows))}"
        page.put(scrolled(clamp(box(head(app, cover, title, [note, facts], buttons), Tracks(app, rows[:1500], True, True, menu=menu),
                                    vertical=True), 1100)))
    refresh()
    page.refresh = refresh
    return page


class Music(Page):
    def __init__(self, app):
        self.mode = "albums"
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.chips = Chips([("albums", _("Альбомы")), ("artists", _("Исполнители")), ("tracks", _("Песни")),
                            ("mixes", _("Подборки"))], "albums", self._mode)
        super().__init__(app, _("Музыка"), "music", self.chips)
        w = app.window
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти в музыке"), hexpand=True)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        orders = [("artist", _("По исполнителю")), ("title", _("По названию")), ("year", _("Сначала новые по году")),
                  ("added", _("Недавно добавленные")), ("plays", _("Чаще слушаете")), ("random", _("Случайно"))]
        self.sort = Gtk.DropDown(model=Gtk.StringList.new([t for _k, t in orders]), tooltip_text=_("Порядок"))
        self.sort.set_selected(next((i for i, (k, _t) in enumerate(orders) if k == app.settings["sort_albums"]), 0))
        self.sort.connect("notify::selected", lambda d, _p: (app.settings.put("sort_albums", orders[d.get_selected()][0]),
                                                            self.refresh()))
        shuffle = icon_button("media-playlist-shuffle-symbolic", _("Перемешать всю музыку"), self._all, ["circular"])
        tools = clamp(box(voice.beside(app, self.search, True), self.sort, shuffle, spacing=10), 760)
        tools.get_child().set_margin_bottom(6)
        self.albums = Grid(lambda: Card(app, 150, menu=w.album_menu), lambda c, r, _i: c.put(r, r.cover, r.album, r.aa),
                           lambda r, _i: w.open_album(r.aa, r.album))
        self.artists = Grid(lambda: Card(app, 140, 1, "mx-artist-symbolic", center=True, radius=400, play=False),
                            lambda c, r, _i: c.put(r, r.cover, r.name, plural(r.n, "песня", "песни", "песен")),
                            lambda r, _i: w.open_artist(r.name))
        self.tracks = List(lambda: TrackRow(app, True, True, lambda row, i: w.track_menu(row, self.tracks.rows(), i)),
                           lambda c, r, i: c.put(r, i), lambda _r, i: w.play_tracks(self.tracks.rows(), i))
        self.tracks.view.set_single_click_activate(True)
        self.mixes = box(vertical=True)
        self.stack.add_named(scrolled(self.albums.view), "albums")
        self.stack.add_named(scrolled(self.artists.view), "artists")
        self.stack.add_named(scrolled(self.tracks.view), "tracks")
        self.stack.add_named(scrolled(clamp(self.mixes, 1300)), "mixes")
        self.none = empty("mx-music-symbolic", _("Музыки пока нет"),
                          _("Укажите папку с музыкой. Программа прочитает теги и обложки, файлы останутся на месте."),
                          pill(_("Выбрать папку"), lambda: w.add_folder("music_dirs"), "suggested-action"))
        self.stack.add_named(self.none, "empty")
        self.tools = tools
        self.put(box(tools, self.stack, vertical=True))
        self.connect("map", lambda *_a: self.refresh())
        app.player.connect("media", lambda *_a: self.get_mapped() and self.mode == "tracks" and self._mark())

    def _mark(self):
        row = self.tracks.view.get_first_child()
        while row:
            if isinstance(row.get_first_child(), TrackRow):
                row.get_first_child().mark()
            row = row.get_next_sibling()

    def _mode(self, mode):
        self.mode = mode
        self.refresh()

    def _all(self):
        rows = self.app.db.find_tracks()
        self.app.window.play_tracks(rows, 0, True)

    def refresh(self):
        db, text = self.app.db, self.search.get_text()
        some = bool(db.value("SELECT 1 FROM tracks LIMIT 1"))
        self.tools.set_visible(some and self.mode != "mixes")
        self.sort.set_visible(self.mode == "albums" and not getattr(self, "narrow", False))
        if not some:
            return self.stack.set_visible_child_name("empty")
        if self.mode == "albums":
            self.albums.fill(db.albums(self.app.settings["sort_albums"], text))
        elif self.mode == "artists":
            self.artists.fill(db.artists(text))
        elif self.mode == "tracks":
            self.tracks.fill(db.find_tracks(text, "artist COLLATE NOCASE, year, album, disc, track"))
        else:
            self._mixes()
        self.stack.set_visible_child_name(self.mode)

    def _mixes(self):
        app, db, w = self.app, self.app.db, self.app.window
        clear(self.mixes)
        month = time.time() - 30 * 86400
        ready = [
            ("mx-heart-filled-symbolic", "music", _("Любимые"), _("Всё, что отмечено сердцем"), "fav>0", "fav DESC", 2000),
            ("starred-symbolic", "radio", _("Чаще всего"), _("Пятьдесят песен, к которым вы возвращаетесь"), "plays>0",
             "plays DESC, last DESC", 50),
            ("document-open-recent-symbolic", "tv", _("Давно не слушали"), _("Нравилось раньше, но месяц не звучало"),
             f"plays>1 AND last<{month}", "random()", 60),
            ("mx-visual-symbolic", "video", _("Ни разу не играло"), _("Открытия из вашей же коллекции"), "plays=0",
             "random()", 60),
            ("list-add-symbolic", "home", _("Новые поступления"), _("Последние сто добавленных песен"), "1", "added DESC", 100),
            ("audio-headphones-symbolic", "music", _("Без потерь"), _("Файлы FLAC и других форматов без сжатия с потерями"),
             "codec IN ('FLAC','WAV','ALAC','APE','WV','AIFF','AIF','DSF','DFF','TTA')", "random()", 200)]
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, homogeneous=True,
                           column_spacing=12, row_spacing=12)
        for icon, tint, title, note, where, order, limit in ready:
            count = min(limit, db.value(f"SELECT count(*) FROM tracks WHERE {where}"))
            if not count:
                continue
            tile = box(Gtk.Image(icon_name=icon, pixel_size=30, css_classes=[f"mx-ink-{tint}"], valign=Gtk.Align.CENTER),
                       box(label(title, "mx-title"), label(note, "mx-note", wrap=True), vertical=True, spacing=2, hexpand=True),
                       label(str(count), "mx-note", valign=Gtk.Align.START), spacing=14, classes=["mx-tile"])
            tile.set_size_request(260, 76)
            tile.open = lambda t=title, n=note, wh=where, o=order, li=limit, ic=icon: w.push(list_page(
                app, t, lambda: db.find_tracks("", o, li, wh), n, ic))
            flow.append(tile)
        flow.connect("child-activated", lambda _f, c: c.get_child().open())
        self.mixes.append(section(_("Собрано само"), flow))
        from . import smart
        own = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, homogeneous=True, column_spacing=12, row_spacing=12)
        for r in db.all("SELECT * FROM smart ORDER BY name COLLATE NOCASE"):
            plan = smart.read(r)
            tile = box(Gtk.Image(icon_name="mx-smart-symbolic", pixel_size=30, css_classes=["mx-ink-home"], valign=Gtk.Align.CENTER),
                       box(label(r.name, "mx-title"), label(smart.words(plan), "mx-note", wrap=True, lines=2, ellipsize=3), vertical=True, spacing=2, hexpand=True),
                       label(str(len(smart.songs(db, plan))), "mx-note", valign=Gtk.Align.START), spacing=14, classes=["mx-tile"])
            tile.set_size_request(260, 76)
            tile.open = lambda i=r.id: w.open_smart(i)
            own.append(tile)
        add = box(Gtk.Image(icon_name="list-add-symbolic", pixel_size=30, valign=Gtk.Align.CENTER), box(label(_("Свой умный плейлист"), "mx-title"), label(_("Правила задаёте вы, песни подбираются сами"), "mx-note", wrap=True), vertical=True, spacing=2, hexpand=True),
                  spacing=14, classes=["mx-tile"])
        add.set_size_request(260, 76)
        add.open = lambda: smart.Editor(app).present(w)
        own.append(add)
        own.connect("child-activated", lambda _f, c: c.get_child().open())
        self.mixes.append(section(_("По вашим правилам"), own))
        genres = db.genres()
        if genres:
            chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, min_children_per_line=2,
                                homogeneous=True, column_spacing=6, row_spacing=6)
            for g in genres[:36]:
                card = Card(app, 150)
                card.put(g, g.cover, g.name, plural(g.n, "песня", "песни", "песен"))
                chips.append(card)
            chips.connect("child-activated", lambda _f, c: w.push(list_page(app, c.get_child().row.name, lambda n=c.get_child().row.name:
                          db.all("SELECT * FROM tracks WHERE genre=? ORDER BY artist, album, track", n))))
            self.mixes.append(section(_("Жанры"), chips))


# ---- видео -----------------------------------------------------------------

def show_page(app, name):
    rows = app.db.all("SELECT * FROM videos WHERE show=? ORDER BY season, episode, title", name)
    w = app.window
    page = Page(app, name)

    def refresh(*_a):
        rows = app.db.all("SELECT * FROM videos WHERE show=? ORDER BY season, episode, title", name)
        after = next((r for r in rows if not r.watched), rows[0] if rows else None)
        if not after:
            return page.put(empty("mx-film-symbolic", name, _("Файлы удалены или перемещены.")))
        seen = sum(1 for r in rows if r.watched)
        body = box(head(app, after.thumb, name, [
            f"{plural(len({r.season for r in rows}), 'сезон', 'сезона', 'сезонов')} · "
            f"{plural(len(rows), 'серия', 'серии', 'серий')} · {_('просмотрено')} {seen}"], [
            pill(f"{_('Смотреть')} {after.season}×{after.episode:02}", lambda: w.play_video(after, rows), "suggested-action",
                 icon="media-playback-start-symbolic")], icon="mx-film-symbolic"), vertical=True)
        for season in sorted({r.season for r in rows}):
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=5, min_children_per_line=1,
                               homogeneous=True, column_spacing=6, row_spacing=8)
            for r in (r for r in rows if r.season == season):
                card = Card(app, 200, 16 / 9, "mx-film-symbolic", menu=w.video_menu, peek=video_peek)
                card.put(r, r.thumb, f"{r.episode}. {r.title}", span(r.duration) if r.duration else "", video_part(r), quality(r))
                flow.append(card)
            flow.connect("child-activated", lambda _f, c: w.play_video(c.get_child().row, rows))
            body.append(section(f"{_('Сезон')} {season}", flow))
        page.put(scrolled(clamp(body, 1300)))
    page.connect("map", refresh)
    return page


class Video(Page):
    def __init__(self, app):
        self.mode = "all"
        chips = Chips([("all", _("Всё")), ("films", _("Фильмы и ролики")), ("shows", _("Сериалы")),
                       ("folders", _("Папки"))], "all", self._mode)
        super().__init__(app, _("Видео"), "video", chips)
        w = app.window
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти в видео"), hexpand=True)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        orders = [("added", _("Недавно добавленные")), ("title", _("По названию")), ("year", _("Сначала новые по году")),
                  ("duration", _("По длительности")), ("size", _("По размеру"))]
        self.sort = Gtk.DropDown(model=Gtk.StringList.new([t for _k, t in orders]), tooltip_text=_("Порядок"))
        self.sort.set_selected(next((i for i, (k, _t) in enumerate(orders) if k == app.settings["sort_videos"]), 0))
        self.sort.connect("notify::selected", lambda d, _p: (app.settings.put("sort_videos", orders[d.get_selected()][0]),
                                                            self.refresh()))
        opener = icon_button("document-open-symbolic", _("Открыть файл"), w.pick_files, ["circular"])
        self.wipe = icon_button("user-trash-symbolic", _("Очистить историю просмотра…"), lambda: w.pages["home"].forget("going", after=self.refresh), ["circular"])
        self.tools = clamp(box(voice.beside(app, self.search, True), self.sort, opener, self.wipe, spacing=10), 760)
        self.tools.get_child().set_margin_bottom(6)
        self.grid = Grid(lambda: Card(app, 210, 16 / 9, "mx-film-symbolic", menu=self._menu, peek=video_peek), self._bind, self._open, 8)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(scrolled(self.grid.view), "grid")
        self.stack.add_named(empty("mx-film-symbolic", _("Видео пока нет"),
                                   _("Укажите папку с фильмами или откройте один файл."),
                                   pill(_("Выбрать папку"), lambda: w.add_folder("video_dirs"), "suggested-action"),
                                   pill(_("Открыть файл"), w.pick_files)), "empty")
        self.put(box(self.tools, self.stack, vertical=True))
        self.connect("map", lambda *_a: self.refresh())

    def _mode(self, mode):
        self.mode = mode
        self.refresh()

    def _menu(self, row):
        return self.app.window.video_menu(row) if row.get("path") and not row.get("n") else []

    def _bind(self, card, r, _i):
        if r.get("n"):
            title = r.show if self.mode != "folders" else os.path.basename(r.folder) or r.folder
            card.put(r, r.thumb, title, plural(r.n, "серия", "серии", "серий") if self.mode != "folders"
                     else plural(r.n, "видео", "видео", "видео"), r.seen / r.n if r.seen else 0)
        else:
            card.put(r, r.thumb, r.title, video_note(r), video_part(r), quality(r), clock(r.duration) if r.duration else "")

    def _open(self, r, _i):
        w = self.app.window
        if not r.get("n"):
            return w.play_video(r)
        if self.mode == "folders":
            page = Page(self.app, os.path.basename(r.folder) or r.folder)
            grid = Grid(lambda: Card(self.app, 210, 16 / 9, "mx-film-symbolic", menu=w.video_menu, peek=video_peek),
                        lambda c, v, _i: c.put(v, v.thumb, v.title, video_note(v), video_part(v), quality(v), clock(v.duration)),
                        lambda v, _i: w.play_video(v, grid.rows()), 8)
            load = lambda *_a: grid.fill([v for v in self.app.db.all("SELECT * FROM videos ORDER BY path")
                                          if os.path.dirname(v.path) == r.folder])
            page.connect("map", load)
            page.put(scrolled(grid.view))
            return w.push(page)
        w.push(show_page(self.app, r.show))

    def refresh(self):
        db = self.app.db
        some = bool(db.value("SELECT 1 FROM videos LIMIT 1"))
        self.tools.set_visible(some)
        self.wipe.set_visible(self.app.window.pages["home"].has_history("going"))
        if not some:
            return self.stack.set_visible_child_name("empty")
        order = {"added": "added DESC", "title": "title COLLATE NOCASE", "year": "year DESC, title",
                 "duration": "duration DESC", "size": "size DESC"}[self.app.settings["sort_videos"]]
        words = fold(self.search.get_text()).split()
        cond = " AND ".join(["search LIKE ?"] * len(words)) or "1"
        args = [f"%{w}%" for w in words]
        columns = "*, 0 n, 0 seen, '' folder"
        shows = f"""SELECT show, count(*) n, sum(watched) seen, max(thumb) thumb, max(added) added, show title, max(year) year,
            sum(duration) duration, sum(size) size, '' folder, '' path FROM videos WHERE show!='' AND {cond}
            GROUP BY show ORDER BY {order}"""
        if self.mode == "films":
            rows = db.all(f"SELECT {columns} FROM videos WHERE show='' AND {cond} ORDER BY {order}", *args)
        elif self.mode == "shows":
            rows = db.all(shows, *args)
        elif self.mode == "folders":
            db.con.create_function("dirname", 1, os.path.dirname)
            rows = db.all(f"""SELECT dirname(path) folder, count(*) n, sum(watched) seen, max(thumb) thumb, '' show, '' path
                FROM videos WHERE {cond} GROUP BY folder ORDER BY folder""", *args)
        else:
            films = db.all(f"SELECT {columns} FROM videos WHERE show='' AND {cond} ORDER BY {order}", *args)
            series = db.all(shows, *args)
            where = {"added": ("added", True), "title": ("title", False), "year": ("year", True), "duration": ("duration", True),
                     "size": ("size", True)}[self.app.settings["sort_videos"]]
            rows = sorted([*films, *series], key=lambda r: fold(r[where[0]]) if where[0] == "title" else r[where[0]] or 0,
                          reverse=where[1])
        self.grid.fill(rows)
        self.stack.set_visible_child_name("grid")


# ---- радио -----------------------------------------------------------------

class Radio(Page):
    def __init__(self, app):
        super().__init__(app, _("Радио"), "radio")
        self.tag, self.token, self.rows = "*fav" if app.db.value("SELECT 1 FROM stations WHERE fav>0") else "", 0, []
        w = app.window
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти станцию по названию"), hexpand=True)
        self.search.set_search_delay(500)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        self.lands = [("", _("Все страны"))]
        self.land = Gtk.DropDown(model=Gtk.StringList.new([_("Все страны")]), enable_search=True)
        self.land.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.land.connect("notify::selected", self._land)
        add = icon_button("list-add-symbolic", _("Добавить станцию по адресу"), w.add_station, ["circular"])
        self.wipe = icon_button("user-trash-symbolic", _("Очистить историю станций…"), lambda: w.pages["home"].forget("radio", after=self.refresh), ["circular"])
        self.connect("map", lambda *_a: self.wipe.set_visible(w.pages["home"].has_history("radio")))
        tools = clamp(box(voice.beside(app, self.search, True), self.land, add, self.wipe, spacing=10), 760)
        tools.get_child().set_margin_bottom(4)
        chips = wide_chips([("*fav", "♥ " + _("Мои")), ("", _("Популярные"))] + [(t, _(n)) for t, n in radio.GENRES], self.tag,
                           self._pick)
        self.chips = chips.chips
        chips.set_margin_start(26)
        chips.set_margin_end(26)
        chips.set_margin_bottom(4)
        self.grid = Grid(lambda: Card(app, 150, 1, "mx-radio-symbolic", True, self._menu),
                         lambda c, r, _i: c.put(r, r["icon"], r["name"], self._note(r)),
                         lambda r, _i: w.play_station(r, self.rows))
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(scrolled(self.grid.view), "grid")
        self.stack.add_named(Adw.Spinner(width_request=48, height_request=48, halign=Gtk.Align.CENTER,
                                         valign=Gtk.Align.CENTER), "wait")
        self.note = empty("mx-radio-symbolic", "", "", pill(_("Повторить"), self.refresh))
        self.stack.add_named(self.note, "note")
        self.put(box(tools, chips, self.stack, vertical=True))
        self.loaded = False
        self.connect("map", lambda *_a: self._first())

    @staticmethod
    def _note(r):
        return " · ".join(x for x in (r["country"], f"{r['codec']} {r['bitrate'] or ''}".strip()) if x)

    def _first(self):
        if self.tag == "*fav" or not self.loaded:
            self.refresh()
        if len(self.lands) == 1:
            def done(rows):
                if isinstance(rows, list):
                    self.lands = [("", _("Все страны"))] + [(c, f"{flag(c)} {c}  ({n})") for c, n in rows]
                    chosen = self.app.settings["radio_country"]
                    self.land.set_model(Gtk.StringList.new([t for _c, t in self.lands]))
                    spot = next((i for i, (c, _t) in enumerate(self.lands) if c == chosen), 0)
                    self.land.set_selected(spot)
            self.app.background(lambda: _quiet(radio.countries), done)

    def _land(self, drop, _p):
        i = drop.get_selected()
        if 0 <= i < len(self.lands) and len(self.lands) > 1 and self.lands[i][0] != self.app.settings["radio_country"]:
            self.app.settings.put("radio_country", self.lands[i][0])
            if self.tag == "*fav":
                self.chips.choose("")
            else:
                self.refresh()

    def _pick(self, tag):
        self.tag = tag
        self.refresh()

    def _menu(self, r):
        on = self.app.db.value("SELECT fav FROM stations WHERE uuid=?", r["uuid"])
        entries = [("mx-heart-symbolic", _("Убрать из моих") if on else _("В мои станции"),
                    lambda: (self.app.love_station(r), self.tag == "*fav" and self.refresh())),
                   ("edit-copy-symbolic", _("Скопировать адрес"), lambda: self.app.copy(r["url"]))]
        return entries

    def refresh(self):
        text, tag = self.search.get_text().strip(), self.tag
        if tag == "*fav" and not text:
            rows = self.app.db.all("SELECT * FROM stations WHERE fav>0 ORDER BY fav")
            if rows:
                return self._show(rows)
            return self._say(_("Своих станций пока нет"), _("Отметьте станцию сердцем, и она появится здесь."), False)
        self.token += 1
        token = self.token
        self.stack.set_visible_child_name("wait")

        def work():
            try:
                return radio.stations(text, "" if text or tag == "*fav" else tag, self.app.settings["radio_country"])
            except NetError as error:
                return error

        def done(rows):
            if token != self.token:
                return
            if isinstance(rows, NetError):
                return self._say(_("Каталог станций недоступен"), str(rows), True)
            self.loaded = True
            if not rows:
                return self._say(_("Ничего не нашлось"), _("Попробуйте другое название или другую страну."), False)
            self._show(rows)
        self.app.background(work, done)

    def _show(self, rows):
        self.rows = rows
        self.grid.fill(rows)
        self.stack.set_visible_child_name("grid")

    def _say(self, title, text, again):
        self.note.set_title(title)
        self.note.set_description(GLib.markup_escape_text(text))
        self.note.get_child().set_visible(again)
        self.stack.set_visible_child_name("note")


def _quiet(call):
    try:
        return call()
    except NetError as error:
        return error


def flag(code):
    return "".join(chr(0x1f1e6 + ord(c) - 65) for c in code.upper()) if len(code) == 2 and code.isalpha() else ""


def surprise(app):
    """Случайная песня из медиатеки и всё похожее следом: тот же жанр или исполнитель."""
    seed = app.db.one("SELECT * FROM tracks ORDER BY random() LIMIT 1")
    if seed:
        rows = app.db.all("SELECT * FROM tracks WHERE path!=? AND (genre=? AND genre!='' OR artist=?) ORDER BY random() LIMIT 60",
                          seed.path, seed.genre, seed.artist)
        app.window.play_tracks([seed, *rows], 0)
