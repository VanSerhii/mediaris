"""Большой экран музыки и радио: обложка, живой спектр, волна, текст песни, очередь."""
from gi.repository import Adw, Gdk, GLib, GObject, Gtk

from . import lyrics
from .art import Ambient, Cover, dark, live_accent, mix, readable, rgba
from .bar import Rec, Speed, Transport, Volume
from .base import _, clock
from .net import NetError
from .ui import Chips, box, clear, icon_button, label, menu_popover, pill, scrolled
from .visuals import Visual, WaveSeek


class QueueList(Gtk.Box):
    """Очередь: щелчок играет, строку можно перетащить или убрать."""

    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = app
        self.head = label("", "mx-note", margin_start=10, margin_bottom=6)
        self.rows = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE)
        self.rows.connect("row-activated", lambda _b, r: app.player.play_at(r.place))
        self.append(self.head)
        self.append(scrolled(self.rows))
        for signal in ("queue", "media"):
            app.player.connect(signal, lambda *_a: self.get_mapped() and self.refresh())
        self.connect("map", lambda *_a: self.refresh())

    def refresh(self):
        p = self.app.player
        clear(self.rows)
        first = max(0, p.at - 3)
        spots = list(range(first, min(len(p.order), first + 250)))
        left = sum(p.queue[p.order[i]].duration or 0 for i in range(max(0, p.at), len(p.order)))
        self.head.set_label(f"{max(0, p.at) + 1} {_('из')} {len(p.order)}" + (f"  ·  {_('осталось')} {clock(left)}" if left else ""))
        for i in spots:
            m = p.queue[p.order[i]]
            cover = Cover(self.app.images, size=40, radius=7, contain=m.live,
                          icon={"track": "mx-music-symbolic", "episode": "mx-book-symbolic" if m.extra.get("book") else "mx-podcast-symbolic"}.get(m.kind, "mx-radio-symbolic"))
            cover.show_image(m.cover, m.extra.get("album") or m.title)
            row = Gtk.ListBoxRow(css_classes=["mx-qrow"])
            row.place = i
            row.set_child(box(cover, box(label(m.title, "mx-title", cut=True), label(m.subtitle, "mx-note", cut=True),
                                         vertical=True, hexpand=True, valign=Gtk.Align.CENTER),
                              label(clock(m.duration) if m.duration else "", "mx-time"),
                              None if i == p.at else icon_button("list-remove-symbolic", _("Убрать из очереди"),
                                                                 lambda i=i: p.remove(i), ["circular"]),
                              spacing=10, classes=["mx-track"] + (["on"] if i == p.at else [])))
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect("prepare", lambda _s, _x, _y, i=i: Gdk.ContentProvider.new_for_value(GObject.Value(int, i)))
            drag.connect("drag-begin", lambda s, _d, r=row: s.set_icon(Gtk.WidgetPaintable.new(r), 20, 20))
            row.add_controller(drag)
            drop = Gtk.DropTarget.new(int, Gdk.DragAction.MOVE)
            drop.connect("drop", lambda _t, value, _x, _y, i=i: (p.move(value, i), True)[1])
            row.add_controller(drop)
            self.rows.append(row)


class LyricsView(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.lines, self.labels, self.at, self.path = app, [], [], -1, None
        self.column = box(vertical=True, margin_top=60, margin_bottom=200, margin_start=6, margin_end=14)
        self.scroll = scrolled(self.column)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
        self.none = Adw.StatusPage(icon_name="mx-lyrics-symbolic", title=_("Текста нет"), css_classes=["compact", "mx-empty"],
                                   description=_("Положите рядом с песней файл .lrc или найдите текст на lrclib.net. "
                                                 "Туда уйдут название, исполнитель и длительность."), vexpand=True)
        self.button = pill(_("Найти в интернете"), self.find)
        self.button.set_halign(Gtk.Align.CENTER)
        self.none.set_child(self.button)
        self.append(self.scroll)
        self.append(self.none)
        app.player.connect("position", lambda _p, t: self.follow(t))
        self.connect("map", lambda *_a: self.load())

    def load(self, force=False):
        m = self.app.player.current
        path = m.uri if m and (m.kind == "track" or m.extra.get("words")) else None
        if path == self.path and not force or not self.get_mapped() and not force:
            return
        self.path = path
        if not path:
            self.button.set_visible(False)
            return self.put([])
        talk = m.kind == "episode"
        self.button.set_visible(not talk)
        (self.column.add_css_class if talk else self.column.remove_css_class)("mx-words")
        if talk:  # расшифровка от автора идёт следом за голосом
            self.put([])

            def words():
                from . import podcasts
                try:
                    return podcasts.transcript(m.extra["words"])
                except NetError as error:
                    print("transcript:", error)
                    return []
            return self.app.background(words, lambda rows: self.path == path and self.put(rows))
        lines = lyrics.local(path)
        self.put(lines)
        if not lines and self.app.settings["lyrics_online"]:
            self.find(quiet=True)

    def find(self, quiet=False):
        m = self.app.player.current
        if not m or m.kind != "track":
            return
        self.button.set_sensitive(False)

        def work():
            try:
                return lyrics.online(m.uri, m.title, m.subtitle, m.extra.get("album"), m.duration), ""
            except NetError as error:
                return [], str(error)

        def done(result):
            self.button.set_sensitive(True)
            lines, problem = result
            if self.path == m.uri:
                self.put(lines)
            if not lines and not quiet:
                self.app.toast(problem or _("Текст этой песни не нашёлся"))
        self.app.background(work, done)

    def put(self, lines):
        self.lines, self.at = lines, -1
        clear(self.column)
        timed = bool(lines) and lines[0][0] is not None
        self.labels = []
        for second, text in lines:
            line = label(text or ("♪" if timed else " "), "mx-lyric", *([] if timed else ["plain"]), wrap=True)
            if timed:
                line.set_cursor_from_name("pointer")
                click = Gtk.GestureClick()
                click.connect("released", lambda _g, _n, _x, _y, s=second: self.app.player.seek(s))
                line.add_controller(click)
            self.labels.append(line)
            self.column.append(line)
        self.scroll.set_visible(bool(lines))
        self.none.set_visible(not lines)
        self.scroll.get_vadjustment().set_value(0)

    def follow(self, t):
        if not self.lines or self.lines[0][0] is None or not self.get_mapped():
            return
        at = -1
        for i, (second, _w) in enumerate(self.lines):
            if second <= t + .15:
                at = i
            else:
                break
        if at == self.at:
            return
        for i, line in enumerate(self.labels):
            (line.add_css_class if i == at else line.remove_css_class)("on")
            (line.add_css_class if abs(i - at) == 1 else line.remove_css_class)("near")
        self.at = at
        if at >= 0:
            a = self.scroll.get_vadjustment()
            ok, spot = self.labels[at].compute_bounds(self.column)
            if ok:
                goal = spot.get_y() + 60 + spot.get_height() / 2 - a.get_page_size() * .4
                self.anim = Adw.TimedAnimation.new(self, a.get_value(), max(0, goal), 450,
                                                   Adw.PropertyAnimationTarget.new(a, "value"))
                self.anim.play()


class NowPlaying(Gtk.Overlay):
    def __init__(self, app, window):
        super().__init__(css_classes=["mx-now", "background"])
        self.app, self.window = app, window
        p = app.player
        self.ambient = Ambient()
        self.ambient.strength = 1.7
        self.set_child(self.ambient)
        styles = Chips([("ring", _("Кольцо")), ("bars", _("Столбики")), ("aurora", _("Сияние"))],
                       app.settings["visual"], self._style)
        down = icon_button("go-down-symbolic", _("Свернуть (Esc)"), window.collapse, ["circular"])
        self.header = Adw.HeaderBar(css_classes=["flat"], title_widget=styles)
        self.header.pack_start(down)
        self.menu = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(self.menu, window.media_menu()),
                                ["circular"])
        self.header.pack_end(self.menu)
        self.saver = Gtk.Button(child=Adw.ButtonContent(icon_name="mx-saver-symbolic", label=_("Скринсейвер")), css_classes=["mx-saver-button"], tooltip_text=_("Живые картины под музыку во весь экран (V)"))
        self.saver.connect("clicked", lambda *_a: window.toggle_saver())
        self.header.pack_end(icon_button("mx-pip-symbolic", _("Компактный вид (I)"), window.toggle_mini, ["circular"]))
        self.header.pack_end(self.saver)

        self.visual = Visual(app.settings["visual"])
        self.visual.clock = window.play_clock
        self.cover = Cover(app.images, size=300, radius=150, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                           can_target=False)
        self.art = Gtk.Overlay(child=self.visual, vexpand=True, hexpand=True)
        self.art.add_overlay(self.cover)
        self.title = label("", "mx-big", cut=True, xalign=.5)
        self.artist = label("", "mx-h1", cut=True, xalign=.5)
        self.artist.remove_css_class("mx-h1")
        self.artist.add_css_class("title-3")
        self.tags = box(spacing=6, halign=Gtk.Align.CENTER, margin_top=4)
        self.record = Rec(app, window, "song", ("station",))
        self.record.set_halign(Gtk.Align.CENTER)
        self.record.set_margin_top(10)
        self.wave = WaveSeek(74, 3.4)
        self.wave.connect("seek", lambda _w, t: window.seek_to(t))
        self.now, self.total = label("0:00", "mx-time"), label("0:00", "mx-time", hexpand=True, xalign=1)
        self.transport = Transport(app, big=True)
        self.speed = Speed(app)
        self.mark = icon_button("user-bookmarks-symbolic", _("Закладка на этом месте (B)"), app.pods.mark, ["circular", "step"])
        self.chapter = label("", "mx-note", cut=True, xalign=.5, visible=False)
        self.heart = icon_button("mx-heart-symbolic", _("В любимые"), window.love, ["circular", "step", "mx-heart"])
        self.eq = icon_button("mx-eq-symbolic", _("Звук и эквалайзер"), window.show_sound, ["circular", "step"])
        self.loop = Gtk.Button(label="A–B", css_classes=["flat", "circular", "step"],
                               tooltip_text=_("Повтор отрезка: начало, конец, снять"))
        self.loop.connect("clicked", lambda *_a: p.loop_mark())
        volume = self.volume = Volume(app, 110)
        low = Gtk.CenterBox(start_widget=box(self.heart, self.speed, self.mark, self.eq, self.loop, spacing=4), center_widget=self.transport,
                            end_widget=volume)
        self.lower = box(self.title, self.artist, self.chapter, self.tags, self.record, self.wave, box(self.now, self.total), low, vertical=True,
                         spacing=4)
        left = box(self.art, self.lower, vertical=True, spacing=10, hexpand=True, margin_start=34, margin_end=34,
                   margin_bottom=22)
        self.stack = Adw.ViewStack(vexpand=True)
        self.lyrics = LyricsView(app)
        self.queue = QueueList(app)
        self.about = box(vertical=True, spacing=8, margin_top=20)
        self.chapters = box(vertical=True, margin_top=10)
        self.notes = box(vertical=True, margin_top=10, margin_end=8)
        self.stack.add_titled_with_icon(scrolled(self.chapters), "chapters", _("Главы"), "view-list-symbolic")
        self.stack.add_titled_with_icon(scrolled(self.notes), "notes", _("О выпуске"), "help-about-symbolic")
        self.stack.add_titled_with_icon(self.lyrics, "lyrics", _("Текст"), "mx-lyrics-symbolic")
        self.stack.add_titled_with_icon(self.queue, "queue", _("Очередь"), "mx-queue-symbolic")
        self.stack.add_titled_with_icon(scrolled(self.about), "about", _("О файле"), "help-about-symbolic")
        switch = Adw.InlineViewSwitcher(stack=self.stack, display_mode=Adw.InlineViewSwitcherDisplayMode.LABELS,
                                        css_classes=["round"], halign=Gtk.Align.CENTER)
        self.right = box(switch, self.stack, vertical=True, spacing=12, margin_end=30, margin_bottom=22)
        self.right.set_size_request(380, -1)
        body = box(left, self.right)
        view = Adw.ToolbarView(content=body, top_bar_style=Adw.ToolbarStyle.FLAT)
        view.add_top_bar(self.header)
        self.add_overlay(view)
        self.set_measure_overlay(view, True)  # не помещается - дека уменьшит масштаб
        self.style = app.settings["visual"]
        self._shape()
        p.connect("media", lambda *_a: self.media())
        p.connect("streamtitle", lambda *_a: self.media())
        p.connect("state", lambda *_a: self.state())
        p.connect("position", lambda _p, t: self.position(t))
        p.connect("tracks", lambda *_a: p.current and p.current.kind == "episode" and self.get_mapped() and self._talk(p.current))
        self.connect("map", lambda *_a: self.media())

    def _style(self, name):
        self.app.settings.put("visual", name)
        self.style = self.visual.style = name
        self._shape()
        self.visual.animate(True)

    def _shape(self):
        height = self.art.get_height() or 420
        width = self.art.get_width() or 600
        if self.style == "ring":
            size = int(max(110, min(320, min(height, width) * .6)))
            self.cover.set_valign(Gtk.Align.CENTER)
            self.cover.radius = size / 2
        else:
            size = int(max(100, min(300, height * .54)))
            self.cover.set_valign(Gtk.Align.START)
            self.cover.radius = 20
        self.visual.hole = size / 2
        self.visual.top = 0 if self.style == "ring" else size + 14
        if self.cover.size != size:
            self.cover.size = size
            self.cover.queue_resize()

    def fit(self, width):
        """Узкое окно: текст и очередь прячутся, остаётся главное."""
        self.right.set_visible(width > 900)
        self.volume.set_visible(width > 720)
        self.saver.get_child().set_label(_("Скринсейвер") if width > 900 else "")
        GLib.idle_add(lambda: self._shape() and False)

    def media(self):
        m = self.app.player.current
        if not m or not self.get_mapped():
            return
        title, note = self.window.names()
        self.title.set_label(title)
        self.artist.set_label(note)
        self.cover.icon = {"station": "mx-radio-symbolic", "episode": "mx-book-symbolic" if m.extra.get("book") else "mx-podcast-symbolic"}.get(m.kind, "mx-music-symbolic")
        self.cover.contain = m.kind == "station"
        self.cover.show_image(m.cover, m.extra.get("album") or m.title)
        clear(self.tags)
        for text in self.window.tech_tags(m):
            self.tags.append(label(text, "mx-tag"))
        self.lyrics.load()
        self._talk(m)
        clear(self.about)
        for name, value in self.window.file_facts(m):
            self.about.append(box(label(name, "mx-note", width_chars=15), label(value, wrap=True, hexpand=True, selectable=True),
                                  spacing=10))
        self.colors()
        self.state()
        self._shape()

    def _talk(self, m):
        """У выпуска вместо сведений о файле - главы, описание и расшифровка."""
        talk = m.kind == "episode"
        words = m.kind == "track" or bool(m.extra.get("words"))
        for name, on in (("chapters", talk and bool(self.app.player.chapters)), ("notes", talk), ("lyrics", words), ("about", not talk)):
            self.stack.get_page(self.stack.get_child_by_name(name)).set_visible(on)
        self.stack.get_page(self.stack.get_child_by_name("notes")).set_title(_("О книге") if m.extra.get("book") else _("О выпуске"))
        self.stack.get_page(self.lyrics).set_title(_("Слова") if talk else _("Текст"))
        if not self.stack.get_page(self.stack.get_visible_child()).get_visible():
            self.stack.set_visible_child_name("chapters" if talk and self.app.player.chapters else "notes" if talk else "queue")
        self.mark.set_visible(talk)
        if talk and getattr(self, "noted", None) != m.extra["episode"]:
            self.noted = m.extra["episode"]
            clear(self.notes)
            row = self.app.pods.row(self.noted)
            if row and row.kind == "book":
                from . import books, podcasts
                from .bookpage import book_page
                from .podpage import long_text
                b, w = books.one(self.app.db, row.pod), self.window
                self.notes.append(label(b.title, "mx-h2", wrap=True))
                self.notes.append(label(" · ".join(x for x in (b.author, f"{_('Читает')} {b.voice}" if b.voice else "", str(b.year or "")) if x), "mx-note", wrap=True))
                if b.descr:
                    self.notes.append(long_text(self.app, podcasts.notes(b.descr, False), 0, 10))
                self.notes.append(pill(_("Открыть книгу"), lambda: (w.go("books"), w.push(book_page(self.app, b.id)))))
                self.notes.get_last_child().set_margin_top(12)
                self.notes.get_last_child().set_halign(1)
            elif row:
                from . import podcasts
                from .podpage import long_text
                go = lambda uri: uri.startswith("time:") and (self.app.player.seek(float(uri[5:])) or True)
                self.notes.append(long_text(self.app, podcasts.notes(row.descr) or _("Автор ничего не написал."), 0, 0, go))
        self._stops()

    def _stops(self):
        """Главы пришли: список справа, насечки на полосе."""
        m, rows = self.app.player.current, self.app.player.chapters
        if not m or m.kind != "episode":
            rows = []
        for w in (self.wave, self.window.bar.wave):
            w.stops = [c.get("time", 0) for c in rows]
        clear(self.chapters)
        self.rows, self.at = None, -1
        if rows:
            from .podpage import chapter_list
            self.rows = chapter_list(rows, self.app.player.seek, self.app.player.duration)
            self.chapters.append(self.rows)
        self.stack.get_page(self.stack.get_child_by_name("chapters")).set_visible(bool(rows))
        self.chapter.set_visible(bool(rows))

    def colors(self):
        a = live_accent()
        self.visual.colors = (a, mix(a, rgba("#ffffff"), .4)) if not self.window.colors else \
            tuple(rgba(readable(c, dark())) for c in self.window.colors[:2])

    def state(self):
        p = self.app.player
        if not p.current or not self.get_mapped():
            return
        on = self.window.loved()
        self.heart.set_visible(on is not None)
        self.heart.set_icon_name("mx-heart-filled-symbolic" if on else "mx-heart-symbolic")
        (self.heart.add_css_class if on else self.heart.remove_css_class)("on")
        s = self.app.settings
        (self.eq.add_css_class if s["eq_on"] or s["night"] or s["voice"] else self.eq.remove_css_class)("mx-on")
        self.loop.set_visible(not p.current.live)
        (self.loop.add_css_class if p.loop_a is not None else self.loop.remove_css_class)("mx-on")
        self.loop.set_label("A–B" if p.loop_b is None else "A↻B")
        self.wave.set_visible(not p.current.live)
        self.total.set_visible(not p.current.live)
        if not p.paused:
            self.visual.animate(True)
        self.position(p.time)

    def position(self, t):
        if self.get_mapped():
            p = self.app.player
            self.now.set_label(clock(t) if not p.current or not p.current.live else self.window.live_state()[0])
            self.total.set_label(clock(p.duration))
            self.wave.set_position(t, p.duration)
            if getattr(self, "rows", None):
                at = max((i for i, c in enumerate(p.chapters) if c.get("time", 0) <= t + .3), default=-1)
                if at != self.at and at >= 0:
                    old = self.rows.get_row_at_index(self.at) if self.at >= 0 else None
                    old and old.get_child().remove_css_class("on")
                    self.at = at
                    self.rows.get_row_at_index(at).get_child().add_css_class("on")
                    self.chapter.set_label(p.chapters[at].get("title") or "")
