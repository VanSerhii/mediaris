"""Главное окно: разделы, панель, перелёт видео в угол, клавиши, поиск."""
import math
import os
import time

import numpy as np
from gi.repository import Adw, Gdk, GLib, Gsk, Gtk

from . import analyze, base, engine, iptv, outside, recorder
from .art import Ambient, PALETTES, dark, point, readable, rgba, set_live_accent, under_white
from .bar import Bar
from .base import AUDIO, LISTS, SUBS, VIDEO, _, clock, ext, hhmm
from .dialogs import Dialogs, day_name
from .engine import channel_media, station_media, track_media, video_media
from .compact import Compact
from .home import Home
from .kids import entry as kids_entry
from .nowplaying import NowPlaying, QueueList
from .bookpage import Books
from .podpage import Podcasts
from .pages import Music, Radio, Video, album_page, artist_page, list_page
from .couch import BIGGER, Couch
from .side import NAV, WIDE, Edge, Side, style
from .stage import Stage
from .tv import TV
from .network import Net
from .preview import Preview
from .zoom import player, screen
from .ui import box, icon_button

DOCK = (336, 189)


LIGHT = """
.mx-note, .mx-time, .mx-soft, .mx-herotext { opacity: .9; } .mx-side-title, .mx-herodate { opacity: .78; } .mx-partmenu { opacity: .7; } .mx-heart { opacity: .55; }
.mx-tile, .mx-panel { background: rgba(255, 255, 255, .8); box-shadow: 0 0 0 1px rgba(0, 0, 0, .05), 0 1px 5px rgba(0, 0, 0, .07); } .mx-tile:hover { background: white; }
.mx-chip:not(.mx-tastelike), .mx-shell .pill:not(.mx-kidtab):not(.suggested-action):not(.mx-billplay):not(.mx-billmore):not(.mx-waygo):not(.mx-ownedgo):not(.mx-podpill), .mx-shell entry, .mx-shell dropdown > button { background-color: rgba(255, 255, 255, .82); box-shadow: 0 0 0 1px rgba(0, 0, 0, .08); }
.mx-chip:hover { background: white; } .mx-chip:checked { background: var(--accent-bg-color); box-shadow: none; }
.mx-bar { background: rgba(255, 255, 255, .9); }
"""


class Deck(Gtk.Widget):
    """Держит разделы, экран музыки и экран видео. Видео плавно перелетает в угол и обратно."""
    __gtype_name__ = "MxDeck"

    def __init__(self, shell, now, stage, compact, settings, resized):
        super().__init__()
        self.settings, self.resized, self.factor, self.seen = settings, resized, 1.0, None
        self.shell, self.now, self.stage, self.compact = shell, now, stage, compact
        self.rise, self.size, self.bar = 0.0, 1.0, 84
        self.small = False
        self.anims = {}
        self.set_overflow(Gtk.Overflow.HIDDEN)
        for child in (shell, now, stage, compact):
            child.set_parent(self)
        compact.set_child_visible(False)
        now.set_child_visible(False)
        stage.set_child_visible(False)

    def do_measure(self, orientation, for_size):
        """Окно можно сделать любым: если тесно, содержимое уменьшится само."""
        wide = orientation == Gtk.Orientation.HORIZONTAL
        low = (360 if wide else 130) if self.small else (380 if wide else 300)
        return low, max(low, self.shell.measure(orientation, -1)[1]), -1, -1

    def do_size_allocate(self, w, h, _baseline):
        s = self.settings

        def put(child, x, y, cw, ch, factor):
            """Кладёт экран с масштабом; не помещается по ширине или высоте - масштаб меньше."""
            least = child.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
            factor = max(.5, min(factor, cw / max(1, least)))
            low = child.measure(Gtk.Orientation.VERTICAL, max(least, int(cw / factor)))[0]
            factor = max(.5, min(factor, ch / max(1, low)))
            iw, ih = max(least, math.floor(cw / factor + .01)), max(low, math.floor(ch / factor + .01))
            child.allocate(iw, ih, -1, Gsk.Transform().translate(point(x, y)).scale(factor, factor))
            return factor
        if self.small:
            self.factor = 1.0
        else:
            self.factor = put(self.shell, 0, 0, w, h, screen(w, h, s["ui_scale"] * (BIGGER if s["couch"] else 1)))
        f = self.factor
        if self.now.get_child_visible():
            put(self.now, 0, round(h * (1 - self.rise)), w, h, f)
        if self.stage.get_child_visible():  # видео всегда в полный размер, увеличиваются только надписи и кнопки
            t = self.size
            dw, dh = (min(round(v * f), v * w // 900 if w < 900 else 10000) for v in DOCK)
            x, y = w - dw - round(22 * f), h - round(self.bar * f) - dh - round(18 * f)
            self.stage.allocate(max(1, round(dw + (w - dw) * t)), max(1, round(dh + (h - dh) * t)), -1,
                                Gsk.Transform().translate(point(round(x * (1 - t)), round(y * (1 - t)))))
        if self.compact.get_child_visible():
            cw, ch = Compact.TALL if self.compact.tall else Compact.SIZE
            put(self.compact, 0, 0, w, h, max(.7, min(3, w / cw, h / ch)))
        if (w, h, f) != self.seen:
            self.seen = (w, h, f)
            GLib.idle_add(self.resized, w, h, f, priority=GLib.PRIORITY_HIGH_IDLE)

    def do_snapshot(self, snap):
        if self.compact.get_child_visible():
            return self.snapshot_child(self.compact, snap)
        if not (self.stage.get_child_visible() and self.size >= 1):  # под полным видео ничего не рисуем
            if not (self.now.get_child_visible() and self.rise >= 1):
                self.snapshot_child(self.shell, snap)
            if self.now.get_child_visible() and self.rise > .004:
                self.snapshot_child(self.now, snap)
        if self.stage.get_child_visible():
            self.snapshot_child(self.stage, snap)

    def animate(self, name, goal, done=None):
        old = self.anims.get(name)
        if old:
            old.pause()

        def flow(value):
            setattr(self, name, value)
            self.queue_allocate()
            self.queue_draw()
        anim = Adw.TimedAnimation.new(self, getattr(self, name), goal, 380, Adw.CallbackAnimationTarget.new(flow))
        anim.set_easing(Adw.Easing.EASE_IN_OUT_CUBIC if name == "size" else Adw.Easing.EASE_OUT_CUBIC)
        if done:
            anim.connect("done", lambda *_a: self.anims.get(name) is anim and done())
        self.anims[name] = anim
        anim.play()


class Window(Dialogs, Adw.ApplicationWindow):
    def __init__(self, app):
        s = app.settings
        Adw.ApplicationWindow.__init__(self, application=app, title="Mediaris", default_width=s["width"],
                                       default_height=s["height"], css_classes=["background", "mx"])
        self.app, self.colors, self.saver = app, None, None
        app.window = self
        self.set_size_request(380, 320)
        self.letters = 1.0
        if s["maximized"]:
            self.maximize()
        self.stage_full = self.now_open = self.mini = False
        self.programme = self.programme_next = None
        self._now, self._now_at, self._css = {}, 0, ""
        self._typed, self._type_timer = "", 0
        self._page_tint = None
        self._seek_goal = self._shape = None
        self.sleep_at = self.archive_of = 0
        self._last_channel = None
        self.quick = False  # окно открыто ради одного файла из проводника
        self._before, self._left = None, 0

        self.ambient = Ambient()
        self.pages, self.navs = {}, {}
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=160, hexpand=True,
                               vexpand=True, hhomogeneous=False, vhomogeneous=False)
        makers = {"home": Home, "music": Music, "video": Video, "tv": TV, "radio": Radio, "net": Net, "podcasts": Podcasts, "books": Books}
        for name, _icon, _t in NAV:
            view = Adw.NavigationView()
            self.pages[name] = makers[name](app)
            view.add(self.pages[name])
            self.navs[name] = view
            self.stack.add_named(view, name)
        self.side, self.edge = Side(app, self), Edge(self)
        self.nav, self.job, self.job_bar = self.side.nav, self.side.job, self.side.job_bar
        self.split = Adw.OverlaySplitView(sidebar=self.side, content=self.stack, min_sidebar_width=208,
                                          max_sidebar_width=236, sidebar_width_fraction=.18, vexpand=True)
        self.bar = Bar(app, self)
        shell = Gtk.Overlay(child=self.ambient, css_classes=["mx-shell"])
        body = box(self.split, self.bar, vertical=True)
        from .kids import Kids
        self.kids = Kids(app, self)
        self.room = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=260, hhomogeneous=False, vhomogeneous=False)
        self.room.add_named(body, "all")
        self.room.add_named(self.kids, "kids")
        app.player.connect("recorded", lambda _p, info: self.recorded(info))
        shell.add_overlay(self.room)
        shell.set_measure_overlay(self.room, True)
        self.preview = Preview(app, self)
        shell.add_overlay(self.preview)
        self.now = NowPlaying(app, self)
        self.stage = Stage(app, self)
        self.compact = Compact(app, self)
        self.deck = Deck(shell, self.now, self.stage, self.compact, s, self._resized)
        self.toasts = Adw.ToastOverlay(child=self.deck)
        self.set_content(self.toasts)

        self.narrow = None
        self.couch = Couch(app, self)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        GLib.timeout_add_seconds(5, self._watch_saver)
        self.touched = time.monotonic()
        moves = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        moves.connect("motion", self._moved)
        self.add_controller(moves)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", lambda _t, files, _x, _y: (self.open_files(files.get_files()), True)[1])
        self.add_controller(drop)
        self.connect("notify::fullscreened", lambda *_a: self.stage.full.set_icon_name(
            "view-restore-symbolic" if self.is_fullscreen() else "view-fullscreen-symbolic"))
        self.connect("close-request", self._closing)

        p = app.player
        p.connect("media", lambda *_a: self._media())
        p.connect("state", lambda *_a: self._state())
        p.connect("tracks", lambda *_a: self._tracks())
        p.connect("failed", self._failed)
        p.connect("ended", lambda *_a: self._over())
        style = Adw.StyleManager.get_default()
        style.connect("notify::dark", lambda *_a: self.paint())
        s.watchers.append(self._setting)
        self.paint()
        self._show_net()
        self.go(s["last_page"] if s["last_page"] in self.pages and base.shows(s, s["last_page"]) else "home")
        GLib.timeout_add_seconds(1, self._second)

    # ---- разделы ------------------------------------------------------------
    def _side(self):
        """Панель по настройке и ширине окна: рядом с содержимым, узкая или поверх него по требованию."""
        mode = self.app.settings["side_mode"]
        over = bool(self.narrow) or mode == "hidden"
        self.side.compact(mode == "compact" and not over)
        self.split.set_min_sidebar_width(WIDE["compact"] if self.side.small else 208)
        self.split.set_max_sidebar_width(WIDE["compact"] if self.side.small else 236)
        if over != self.split.get_collapsed():
            self.split.set_collapsed(over)
        if not over:
            self.split.set_show_sidebar(True)
        (self.side.add_css_class if over else self.side.remove_css_class)("over")
        for page in self.pages.values():
            if not getattr(page, "side_button", None):
                page.side_button = icon_button("sidebar-show-symbolic", _("Разделы (Ctrl+B)"), self._peek_side)
                page.header.pack_start(page.side_button)
            page.side_button.set_visible(over)
        return 0 if over else self.side.wide(WIDE["compact" if self.side.small else "full"])

    def _peek_side(self):
        self.split.set_show_sidebar(not self.split.get_show_sidebar())

    def toggle_side(self):
        """Ctrl+B: спрятать панель или вернуть прежнюю."""
        s = self.app.settings
        if self.narrow:
            return self._peek_side()
        if s["side_mode"] == "hidden":
            s.put("side_mode", s["side_last"])
        else:
            s["side_last"] = s["side_mode"]
            s.put("side_mode", "hidden")

    def _show_net(self):
        """Раздел, который сейчас открыт, могли убрать."""
        name = self.stack.get_visible_child_name()
        if name and not base.shows(self.app.settings, name):
            self.go("home")
        if self.pages["home"].get_mapped():
            self.pages["home"].keep()

    def connect_server(self, row=None):
        from .connect import Connect
        if row and row["kind"] == "dlna":  # вход не нужен
            self.app.hub.add(row)
            return self.app.toast(f"{_('Подключено')}: {row['name']}")
        Connect(self.app, row).present(self)

    def mount_share(self, server):
        def done(text):
            if text:
                return self.app.toast(f"{server.title}: {text}")
            self.app.hub.load(server)
        self.app.hub.mount(server.url, done)

    def fill_playlists(self):
        self.side.fill()

    def go(self, name, reset=False):
        self.nav[name].set_active(True)
        if self.stack.get_visible_child_name() == name and reset:
            self.navs[name].pop_to_tag(name)
        self.stack.set_visible_child_name(name)
        self.set_focus(None)
        self.app.settings["last_page"] = name
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.collapse()

    def push(self, page):
        name = self.stack.get_visible_child_name()
        self.navs[name].push(page)
        self.collapse()
        if self.couch.on:
            self.set_focus(None)
            self.couch.soon()

    def open_album(self, artist, album):
        self.go("music")
        self.push(album_page(self.app, artist, album))

    def open_artist(self, name):
        self.go("music")
        self.push(artist_page(self.app, name))

    def open_playlist(self, ident):
        row = self.app.db.one("SELECT * FROM playlists WHERE id=?", ident)
        if row:
            self.go("music")
            self.push(list_page(self.app, row.name, lambda: self.app.db.playlist(ident), _("Плейлист"), ident=ident))

    def open_smart(self, ident):
        from .smart import smart_page
        page = smart_page(self.app, ident)
        if page:
            self.go("music")
            self.push(page)

    def edit_tags(self, rows):
        from .tags import Tags
        rows = [r for r in rows if r["path"] and "://" not in r["path"]]
        if rows:
            Tags(self.app, rows).present(self)

    def _resized(self, w, h, factor):
        """Размер окна сменился: узкий вид, буквы в диалогах, кнопки поверх видео."""
        s = self.app.settings
        if not self.mini:
            narrow = w / screen(w, h, s["ui_scale"] * self.couch.factor) < 900
            if narrow != self.narrow:
                self.narrow = narrow
                self._side()
                self._narrow(narrow)
            self.now.fit(w / factor)
            self.pages["home"].fit(w / factor - self._side_width())
            if self.letters != factor:
                self.letters = factor
                self.app.css_size.load_from_string(  # диалоги растут целиком, меню - буквами и значками
                    f"floating-sheet > sheet {{ transform: scale({factor:.2f}); }}"
                    f"toast {{ transform: translateY(-{84 * factor:.0f}px) scale({factor:.2f}); transform-origin: 50% 100%; }}"
                    f"popover, tooltip {{ font-size: {factor * 100:.0f}%; }}"
                    f"popover image {{ -gtk-icon-size: {16 * factor:.0f}px; }}")
                self.pages["tv"].mosaic.sharpen(factor)
        else:
            self._keep_mini()
            if self.deck.compact.get_child_visible() and self.compact.shape(w, h):
                self.deck.queue_allocate()
        self.stage.zoom(w, h, player(w, h, s["player_base"] * s["player_scale"] * self.couch.factor))
        return False

    def resize_again(self):
        """Масштаб сменился без изменения размера окна."""
        self.deck.queue_allocate()

    def fitted(self, size, wide=False):
        """Диалог увеличится вместе с программой, поэтому сам он не больше того, что поместится."""
        room = (self.get_width() if wide else self.get_height()) / max(1, self.deck.factor) - 60
        return int(max(300, min(size, room)))

    def grown(self, size):
        """Размер отдельного окошка с учётом масштаба, но не больше самого окна."""
        return int(size * max(1, self.deck.factor))

    def zoom_by(self, step):
        """Ctrl + и Ctrl -: на видео меняет размер надписей проигрывателя, в остальном - всей программы."""
        s, name = self.app.settings, "player_scale" if self.stage_full else "ui_scale"
        value = 1.0 if not step else round(max(.6, min(2, s[name] + step)), 2)
        s.put(name, value)
        text = f"{_('Размер')} {value * 100:.0f} %"
        self.stage.say(text) if self.stage_full else self.app.toast(text)

    def _side_width(self):
        return 0 if self.split.get_collapsed() else self.side.wide(WIDE["compact" if self.side.small else "full"])

    def _moved(self, _c, x, y):
        self.touched = time.monotonic()
        if (x, y) != getattr(self, "_point", None):
            self._point = (x, y)
            self.couch.mouse()
        self.edge.move(x)

    def _narrow(self, on):
        self.bar.narrow = on
        self.bar.transport.narrow = on
        for w in (self.bar.volume, self.bar.now, self.bar.total, self.bar.eq, self.bar.queue):
            w.set_visible(not on)
        self.pages["music"].narrow = self.pages["video"].narrow = on
        self.pages["video"].sort.set_visible(not on)
        self.pages["music"].sort.set_visible(not on and self.pages["music"].mode == "albums")
        self.bar.left.set_size_request(120 if on else 230, -1)
        self.bar.media()
        self.bar.transport.refresh()

    # ---- фон и цвета -----------------------------------------------------------
    def untint(self, owner):
        """Страница ушла. Если новая уже надела свои цвета, их не трогаем: старая исчезает позже, чем появляется новая."""
        if getattr(self, "_tint_owner", None) in (None, owner):
            self._tint_owner = None
            self.tint(None)

    def tint(self, colors, strong=False, owner=None):
        """Цвета открытой страницы. strong - тема, выбранная для неё самой: она важнее общей палитры."""
        if owner:
            self._tint_owner = owner
        self._page_tint, self._page_strong = colors, strong
        self.paint()

    def paint(self):
        s = self.app.settings
        name = s["palette"]
        fixed = PALETTES.get(name)
        big = self.now_open or self.stage_full  # на большом экране цвет задаёт то, что играет
        colors = big and self.colors or self._page_tint or self.colors
        if name == "live" or not big and colors and getattr(self, "_page_strong", False):
            shown = colors or [(.61, .42, 1), (1, .36, .5), (.2, .68, .95)]
            accent = readable(shown[0], dark()) if colors else None
        elif name == "system":
            a = Adw.StyleManager.get_default().get_accent_color_rgba()
            shown, accent = [(a.red, a.green, a.blue)] * 3, None
        else:
            shown = [(c.red, c.green, c.blue) for c in map(rgba, fixed)]
            accent = readable(shown[0], dark())
        self.ambient.enabled = self.now.ambient.enabled = self.compact.ambient.enabled = s["ambient"]
        self.ambient.set_colors(shown)
        base = self.colors if name == "live" and self.colors else shown
        self.now.ambient.set_colors(base)
        self.compact.ambient.set_colors(base)
        self.compact.visual.colors = None
        self.compact.wave.queue_draw()
        css = ":root {"
        if accent:
            c = rgba(accent)
            set_live_accent(c)
            strong = under_white(readable(shown[0], False) if not dark() else tuple(v * .82 for v in accent))
            css += f"--accent-bg-color: {rgba(strong).to_string()}; --accent-color: {c.to_string()}; --accent-fg-color: white;"
        else:
            set_live_accent(None)
        css += "}"
        css += ".mx-deep { background: rgba(4, 4, 9, .6); }" if dark() else ""
        css += ("" if dark() else LIGHT) + style(s, rgba(accent) if accent else Adw.StyleManager.get_default().get_accent_color_rgba())
        if css != self._css:  # одинаковое оформление заново не раздаём: это пересчёт всего окна
            self._css = css
            self.app.css_live.load_from_string(css)
        self.now.colors()
        self.ambient.queue_draw()
        self.bar.wave.queue_draw()
        self.now.wave.queue_draw()

    def _setting(self, name, _value):
        if name in ("palette", "ambient", "scheme", "scheme_sun", "scheme_day", "scheme_night"):
            self.app.scheme()
            self.paint()
        elif name == "side_mode":
            self._side()
            self.pages["home"].fit(self.get_width() / self.deck.factor - self._side_width())
        elif name in ("side_color", "side_clear", "side_own"):
            self.paint()
        elif name in ("nav_hidden", "net_on", "pod_on"):
            self._show_net()
        elif name in ("lampac_on", "catalog_key"):
            if name == "lampac_on" and _value:  # включили сервер - появляется и его раздел
                self.app.settings.put("side_lampa", True)
            self.app.hub.reload()
            self.app.hub.refresh(name == "catalog_key")
        elif name.startswith("hall_") or name in ("lampac_torrents", "lampac_first", "hero_from"):
            from . import hall
            hall.redraw(self.app)
        elif name == "client_player" and self.app.client:
            self.app.client.inner(_value == "page")
        elif name in ("ui_scale", "player_scale"):
            self.deck.seen = None
            self.deck.queue_allocate()
        elif name == "offload":
            self.stage.holder.set_enabled(Gtk.GraphicsOffloadEnabled.ENABLED if _value else Gtk.GraphicsOffloadEnabled.DISABLED)

    # ---- что играет ----------------------------------------------------------
    def names(self):
        p = self.app.player
        m = p.current
        if not m:
            return "", ""
        if m.kind == "station" and p.stream_title:
            return p.stream_title, m.title
        if m.kind == "station":
            return m.title, _("Интернет-радио")
        if m.kind == "channel":
            return m.title, self.programme.title if self.programme else m.subtitle
        if m.kind == "track":
            return m.title, m.subtitle or _("Неизвестный исполнитель")
        return m.title or os.path.basename(m.uri), m.subtitle

    def now_map(self):
        """Что идёт на всех каналах; обновляется раз в полминуты."""
        if time.time() - self._now_at > 30:
            self._now, self._now_at = self.app.db.now_all(), time.time()
        return self._now

    def _programme(self):
        m = self.app.player.current
        old = self.programme
        self.programme = self.programme_next = None
        if m and m.kind == "channel" and m.extra.get("epg"):
            now = time.time() - self.behind()
            items = self.app.db.programme(m.extra["epg"], now - 60, now + 12 * 3600)
            for i, item in enumerate(items):
                if item.start <= now < item.stop:
                    self.programme = item
                    m.extra["programme"] = item.title
                    self.programme_next = items[i + 1] if i + 1 < len(items) else None
                    break
        if (old and old.start, old and old.ch) != (self.programme and self.programme.start, self.programme and self.programme.ch):
            self.bar.media()
            self.stage.media() if self.stage.get_mapped() and not self.stage.docked else self.stage.programme()
            self.app.mpris_changed()

    def behind(self):
        """На сколько секунд картинка отстаёт от прямого эфира."""
        p = self.app.player
        window = p.cache_range
        if not window or not p.active:
            return 0
        lag = window[1] - p.time
        return lag if lag > 9 else 0

    def live_state(self):
        lag = self.behind()
        return (f"−{clock(lag)}", True) if lag else (_("ЭФИР"), False)

    def seek_to(self, t):
        """Перемотка: файл, запас эфира в памяти или архив передач."""
        p = self.app.player
        m = p.current
        if not m:
            return
        if m.kind != "channel":
            return p.seek(t)
        now = time.time()
        window = p.live_window()
        if not self.programme:
            if window:
                p.seek(window[0] + t)
            return
        goal = self.programme.start + t
        if goal >= now - 3:
            return p.go_live()
        back = now - goal
        if window and window[1] - back >= window[0]:
            return p.seek(window[1] - back)
        row = self.app.db.channel(m.ref)
        if row and row.catchup and self.play_archive(row, self.programme, t):
            return
        have = window[1] - window[0] if window else 0
        self.app.toast(_("Назад можно отмотать только на") + f" {clock(have)}: " + _("столько эфира уже в памяти"))

    def skip(self, seconds):
        self.app.player.skip(seconds)
        p = self.app.player
        goal = min(max(0, p.time + seconds), p.duration or 1e9)
        self.stage.say(f"{clock(goal)}" + (f" / {clock(p.duration)}" if p.duration else ""), part=goal / p.duration if p.duration else None)

    def play_clock(self):
        """Точное время звука между обновлениями libmpv: нужно плавному спектру."""
        p = self.app.player
        if p.paused or not p.active:
            return p.time, False
        now = time.monotonic()
        mark = getattr(self, "_clock", None)
        if not mark or mark[0] != p.time:
            self._clock = mark = (p.time, now)
        return p.time + min(.3, (now - mark[1]) * p.speed), True

    def _media(self):
        p = self.app.player
        m = p.current
        self.programme = self.programme_next = None
        if not m:
            self.colors = None
            self.paint()
            self._hide_stage()
            if self.now_open:
                self.collapse()
            return
        if m.visual:
            if self.compact.get_child_visible():
                self.toggle_mini()
            self._show_stage()
            self.app.db.run("UPDATE channels SET last=?, plays=plays+1 WHERE id=?", time.time(), m.ref) \
                if m.kind in ("channel", "movie") and m.ref else None
        else:
            self._hide_stage()
        if m.kind == "channel":
            if self._last_channel != m.ref:
                self.app.settings["last_channel"] = self._last_channel or 0
                self._last_channel = m.ref
            self._programme()
            self.stage.media()
        for w in (self.bar, self.now, self.compact):
            w.wave.set_wave(None)
        self.compact.visual.set_source(None, m.kind in ("station", "episode"))
        self.now.visual.set_source(None, m.kind in ("station", "episode"))
        if m.kind == "track":
            self._wave(m)
        if m.kind in ("track", "station", "channel", "video", "archive", "episode"):
            self.app.images.get(m.cover, lambda _t: self._palette(m)) and self._palette(m)
            if not m.cover:
                self._got_colors(m, None)

    def _palette(self, m):
        self.app.images.palette(m.cover, lambda c: self._got_colors(m, c))

    def _got_colors(self, m, colors):
        if self.app.player.current is m:
            self.colors = colors
            self.paint()
            self.app.mpris_changed()

    def _wave(self, m):
        def show(path):
            if not path or self.app.player.current is not m:
                return
            try:
                with np.load(path) as data:
                    wave, bands = data["wave"], data["bands"]
            except (OSError, ValueError, KeyError):
                return
            for w in (self.bar, self.now, self.compact):
                w.wave.set_wave(wave)
            self.app.mpris_changed()
            self.now.visual.set_source(bands, False)
            self._ahead()
        if "://" in m.uri:  # песня с сервера: спектр слушаем на ходу, как у радио
            return self.now.visual.set_source(None, True) or self.compact.visual.set_source(None, True)
        path = analyze.cached(m.uri)
        if path and os.path.exists(path):
            return show(path)
        self.app.work(["analyze", m.uri, str(m.duration or 0)], lambda d: d.get("done") and show(d.get("path")))

    def _ahead(self):
        """Следующую песню разбираем заранее: её волна появится сразу."""
        p = self.app.player
        spot = p._neighbour(1)
        if spot is not None:
            m = p.queue[p.order[spot]]
            path = analyze.cached(m.uri) if m.kind == "track" else ""
            if path and not os.path.exists(path):
                self.app.work(["analyze", m.uri, str(m.duration or 0)], lambda _d: None)

    def _tracks(self):
        p = self.app.player
        if self.mini and self.stage_full and p.has_video and self._shape is not p.current:
            self._shape = p.current  # теперь известна форма кадра: окошко без чёрных полей
            w, h = p.video_size
            if h:
                self.set_default_size(*self._mini_size(True))
        if p.current and p.current.kind == "url":  # по ссылке могла оказаться и музыка
            if p.active and not p.has_video and self.deck.stage.get_child_visible():
                self._hide_stage()
                self.now.visual.set_source(None, True)

    def _state(self):
        self.app.keep_awake()

    def _failed(self, _p, text):
        m = self.app.player.current
        if not self.stage_full:
            self.app.toast(f"{m.title}: {text}" if m else text)
        if m and m.kind == "track":
            GLib.timeout_add(900, lambda: self.app.player.current is m and self.app.player.next(auto=True) and False)

    def _over(self):
        if self.stage_full and not self.mini:
            self.unfullscreen()
            self.collapse()
            self.close_media()

    def tech_tags(self, m):
        e, out = m.extra, []
        if m.kind == "track":
            if e.get("codec"):
                out.append(e["codec"])
            if (e.get("bits") or 0) > 0 and e.get("codec") in ("FLAC", "WAV", "ALAC", "APE", "WV", "AIFF", "AIF"):
                out.append(f"{e['bits']} {_('бит')} / {e['rate'] / 1000:g} {_('кГц')}")
            elif e.get("bitrate"):
                out.append(f"{round(e['bitrate'] / 1000)} {_('кбит/с')}")
            if e.get("year"):
                out.append(str(e["year"]))
            if e.get("genre"):
                out.append(e["genre"][:24])
        elif m.extra.get("book"):
            if not self.app.player.chapters:
                out.append(f"{_('Глава')} {e['number']}")
        elif m.kind == "episode":
            from .podpage import when
            out += [x for x in (when(e.get("date")), f"{e['season']}×{e['number']:02}" if e.get("season") and e.get("number") else f"№ {e['number']}" if e.get("number") else "", "" if "://" in m.uri else _("Скачан")) if x]
        elif m.kind == "station":
            out += [x for x in (e.get("codec"), f"{e['bitrate']} {_('кбит/с')}" if e.get("bitrate") else "", e.get("country")) if x]
        return out

    def file_facts(self, m):
        e, p = m.extra, self.app.player
        out = [(_("Название"), m.title), (_("Исполнитель"), m.subtitle), (_("Альбом"), e.get("album") or "")]
        if m.kind == "track":
            row = self.app.db.track(m.uri)
            out += [(_("Год"), str(e.get("year") or "")), (_("Жанр"), e.get("genre") or ""), (_("Длительность"), clock(m.duration)),
                    (_("Формат"), " · ".join(self.tech_tags(m)[:2]))]
            if row:
                out += [(_("Слушали раз"), str(row.plays)), (_("Размер"), f"{row.size / 1048576:.1f} {_('МБ')}")]
            out.append((_("Сервер"), m.extra["server"].name) if m.extra.get("server") else (_("Файл"), m.uri))
        else:
            out += [(_("Метки"), (e.get("tags") or "").replace(",", ", ")), (_("Адрес"), m.uri)]
            level = p.get("audio-bitrate")
            if level:
                out.append((_("Поток"), f"{level / 1000:.0f} {_('кбит/с')}"))
        return [(k, v) for k, v in out if v]

    # ---- любимое --------------------------------------------------------------
    def loved(self):
        m, db = self.app.player.current, self.app.db
        if not m:
            return None
        table = {"track": ("tracks", "path"), "channel": ("channels", "id"), "movie": ("channels", "id"),
                 "station": ("stations", "uuid")}.get(m.kind)
        if not table or m.ref is None:
            return None
        value = db.value(f"SELECT fav FROM {table[0]} WHERE {table[1]}=?", m.ref)
        return bool(value) if value is not None or m.kind == "station" else None

    def love(self):
        m = self.app.player.current
        if not m or self.loved() is None:
            return
        if m.kind == "track":
            self.app.love_track(m.ref)
        elif m.kind == "station":
            self.app.love_station(m.extra)
        else:
            self.app.db.toggle_fav("channels", "id", m.ref)
        on = self.loved()
        self.bar.love_state()
        self.now.state()
        self.stage.say(_("В любимых") if on else _("Убрано из любимых"))
        self.app.mpris_changed()

    # ---- запуск ----------------------------------------------------------------
    def play_tracks(self, rows, at=0, shuffle=None):
        medias = [track_media(r) for r in rows if r["path"]]
        if not medias:
            return
        if shuffle:
            return self.app.player.play(medias, 0, True)
        if self.app.settings["shuffle"] and shuffle is None:
            return self.app.player.play(medias, at)
        self.app.player.play(medias, at)

    def start(self, medias, at=0, own=False):
        """own - показать у себя, даже если выбран чужой плеер: так открывают файлы самой программой."""
        other = None if own or medias[at].kind not in ("video", "movie") else outside.wanted(self.app)
        if other:
            return outside.launch(self.app, other, medias, at)
        if len(medias) == 1 and medias[0].kind == "url" and engine.TUBE.search(medias[0].uri):
            from . import trailer
            from .servers import Item, youtube
            key = youtube(medias[0].uri)
            return trailer.watch(self.app, Item(), ("yt", key), "YouTube") if key else Gtk.UriLauncher(uri=medias[0].uri).launch(self, None, None)
        self.app.player.play(medias, at)
        self.expand()

    def play_video(self, row, rows=None):
        db = self.app.db
        if row["show"]:
            rows = db.all("SELECT * FROM videos WHERE show=? ORDER BY season, episode, title", row["show"])
        rows = rows or [row]
        medias = [video_media(r) for r in rows]
        at = next((i for i, r in enumerate(rows) if r["path"] == row["path"]), 0)
        fresh = db.video(row["path"])
        if self.app.settings["resume"] and fresh and not fresh.watched and fresh.position > 30:
            medias[at].start = max(0, fresh.position - 3)
            GLib.timeout_add(700, lambda: self.stage.say(f"{_('Продолжаю с')} {clock(fresh.position)}", 2.2) and False)
        self.app.settings["shuffle"] = False
        self.start(medias, at)

    def play_channels(self, rows, at):
        self.app.settings["shuffle"] = False
        if len(rows) == 1 and rows[0] and getattr(rows[0], "kind", "") == "live":  # включили один канал: стрелки всё равно листают соседние
            near = [r for r in self.app.db.channels() if r.fav] if getattr(rows[0], "fav", 0) else [r for r in self.app.db.channels() if r.grp == rows[0].grp and r.source == rows[0].source]
            spot = next((i for i, r in enumerate(near) if r.id == rows[0].id), None)
            if spot is not None:
                rows, at = near, spot
        self.start([channel_media(r) for r in rows], at)

    def play_movie(self, row):
        m = channel_media(row)
        known = self.app.db.one("SELECT * FROM resume WHERE path=?", m.uri)
        if known and self.app.settings["resume"]:
            m.start = max(0, known.position - 3)
        self.start([m])

    def play_station(self, row, rows=None):
        rows = rows if rows and row in rows else [row]
        self.app.settings["shuffle"] = False
        self.app.player.play([station_media(r) for r in rows], rows.index(row))
        self.app.station_played(row)

    def play_archive(self, channel, item, offset=0):
        """Запись прошедшей передачи. Способ, которым сервер отдаёт архив, узнаём при первом просмотре и запоминаем."""
        if not iptv.archive_url(channel, item.start, item.stop):
            return False
        guess = channel.catchup in ("auto", "shift") and not channel.template and ".m3u8" in channel.url
        if not guess or str(channel.source) in self.app.settings["archive_modes"]:
            self._run_archive(channel, item, offset)
            return True
        self.app.toast(_("Ищу запись в архиве…"))

        def done(found):
            if not found[0]:
                return self.app.toast(_("Сервер не отдал запись этой передачи. Попробуйте другую или другой канал"))
            self.app.settings.put("archive_modes", {**self.app.settings["archive_modes"], str(channel.source): found[0]})
            self._run_archive(channel, item, offset)
        self.app.background(lambda: iptv.find_archive(channel, item.start, item.stop), done)
        return True

    def _run_archive(self, channel, item, offset):
        from .archive import DAY, items
        now = time.time()
        rows = items(self.app.db, channel, item.start - DAY, min(now, item.start + DAY))
        if hasattr(item, "hour") or item.start not in {r.start for r in rows}:
            rows = [r for r in items(self.app.db, channel, item.start, min(now, item.start + DAY)) if r.start > item.start]
            rows.insert(0, item)
        self.app.settings["shuffle"] = False
        self.start([self._archive_media(channel, r, offset if r.start == item.start else 0) for r in rows],
                   next(i for i, r in enumerate(rows) if r.start == item.start))

    def _archive_media(self, channel, item, offset=0):
        mode = self.app.settings["archive_modes"].get(str(channel.source), "") if not channel.template else ""
        row = iptv.Like(channel, days=max(1, channel.days) + 2)  # досмотреть передачу на самом краю архива тоже можно
        step = 60 if channel.catchup == "xc" else 1  # Xtream считает минутами

        def make(second):
            second = max(0, int(second) // step * step)
            return iptv.archive_url(row, item.start + second, item.stop, mode), float(second)
        media = channel_media(channel)
        return engine.Media("archive", make(offset)[0], item.title, f"{channel.name} · {day_name(item.start)}, {hhmm(item.start)}",
                            channel.logo or "", channel.id, item.stop - item.start, media.headers, offset,
                            {"make": make, "limit": lambda: time.time() - item.start - 20, "item": item, "channel": channel})

    def watch_from_start(self):
        """Идущую передачу - с начала, из архива."""
        m = self.app.player.current
        row = self.app.db.channel(m.ref) if m and m.kind == "channel" else None
        if row and self.programme:
            self.play_archive(row, self.programme)

    def to_live(self):
        p = self.app.player
        if p.current and p.current.kind == "archive":
            row = self.app.db.channel(p.current.ref)
            return row and self.play_channels([row], 0)
        p.go_live()

    def archive_dialog(self, row):
        from .archive import Shows
        from .dialogs import dialog
        channel = self.app.db.channel(row["id"])
        d = None
        shows = Shows(self.app, lambda: d.close())
        shows.show_channel(channel)
        d = dialog(_("Архив передач"), shows, 640, 680)
        d.present(self)

    def seek_archive_here(self):
        """Кнопка «Архив» в проигрывателе: передачи канала, который сейчас на экране."""
        m = self.app.player.current
        if m and m.kind in ("channel", "archive"):
            self.archive_dialog({"id": m.ref})

    def find_archive(self, channel, item):
        """В списке каналов про архив ни слова: спрашиваем сам сервер."""
        app = self.app
        app.toast(_("Спрашиваю у сервера…"))

        def done(found):
            mode, days = found
            if not mode:
                return app.toast(_("Архива у этого канала нет: сервер отдаёт только прямой эфир"))
            app.settings.put("archive_modes", {**app.settings["archive_modes"], str(channel.source): mode})
            app.db.run("UPDATE channels SET catchup='auto', days=?, arc=? WHERE id=?", days, days, channel.id)
            self.refresh_page()
            self.play_archive(app.db.channel(channel.id), item)
        app.background(lambda: iptv.find_archive(channel, item.start, item.stop, "", app.settings["archive_modes"].get(str(channel.source), "")),
                       done)

    def switch_channel(self, step):
        p = self.app.player
        if p.current and p.current.kind == "channel":
            p.next() if step > 0 else self._prev_channel()
            self.stage.wake()

    def _prev_channel(self):
        p = self.app.player
        spot = p._neighbour(-1)
        if spot is not None:
            p.play_at(spot)

    def _digit(self, char):
        self._typed = (self._typed + char)[-5:]
        self.stage.digits.set_label(self._typed)
        self.stage.digits.set_visible(True)
        if self._type_timer:
            GLib.source_remove(self._type_timer)
        self._type_timer = GLib.timeout_add(1300, self._dial)

    def _dial(self):
        self._type_timer = 0
        value, self._typed = int(self._typed), ""
        self.stage.digits.set_visible(False)
        p, db = self.app.player, self.app.db
        spot = next((i for i, k in enumerate(p.order) if (db.value("SELECT num FROM channels WHERE id=?", p.queue[k].ref)
                     if len(p.order) < 500 else None) == value), None)
        if spot is not None:
            p.play_at(spot)
        else:
            rows = db.channels()
            at = next((i for i, r in enumerate(rows) if r.num == value), None)
            if at is None:
                self.stage.say(f"{_('Нет канала')} {value}")
            else:
                self.play_channels(rows, at)
        return False

    def open_files(self, files, outside=False):
        """outside: щёлкнули в проводнике - открываем плеером того вида, который выбран в настройках."""
        medias, folders = [], []
        db = self.app.db
        for f in files:
            path = f.get_path()
            uri = path or f.get_uri()
            kind = ext(uri)
            if path and os.path.isdir(path):
                from .scan import walk
                for p, _i in walk([path], AUDIO | VIDEO):
                    medias.append(self.file_media(p))
                folders.append(path)
            elif path and kind in SUBS and self.app.player.has_video:
                self.stage.say(_("Субтитры добавлены") if self.app.player.add_subtitles(path) else _("Субтитры не подошли"))
            elif path and kind in LISTS and self._is_tv(path):
                self.edit_source(url=path, name=os.path.splitext(os.path.basename(path))[0])
            elif path and kind in LISTS:
                medias += self._read_list(path)
            else:
                medias.append(self.file_media(uri))
        if len(medias) == 1 and medias[0].kind == "video":  # остальное видео из этой папки - следом
            row = db.video(medias[0].uri)
            if row and row.show:
                return self.play_video(row) if not outside else self._outside(lambda: self.play_video(row), "video")
        if medias:
            first = medias[0]
            if first.kind == "video" and self.app.settings["resume"]:
                known = db.video(first.uri) or db.one("SELECT * FROM resume WHERE path=?", first.uri)
                if known and known.position > 30 and not known.get("watched", 0):
                    first.start = known.position - 3
            self.app.settings["shuffle"] = False
            if outside:
                return self._outside(lambda: self.start(medias, own=True), "music" if first.kind == "track" else "video")
            self.start(medias, own=True)

    def _outside(self, play, kind):
        """Файл из проводника: компактно, в обычном окне или на весь экран."""
        how, fresh = self.app.settings["open_" + kind], not self.get_visible()
        before, quick = self._before if self.mini else None, self.quick
        if self.mini:
            self.toggle_mini()
        if self.is_fullscreen() and how != "full":
            self.unfullscreen()
        play()
        if how == "compact":
            self.toggle_mini()
            if before:
                self._before = before
            self.quick = quick or fresh
        elif how == "full":
            self.fullscreen()

    @staticmethod
    def _is_tv(path):
        try:
            with open(path, "rb") as f:
                head = f.read(200000).decode("utf-8", "replace")
        except OSError:
            return False
        _info, items = iptv.parse_m3u(head)
        return any("://" in i["url"] for i in items)

    def _read_list(self, path):
        with open(path, "rb") as f:
            _info, items = iptv.parse_m3u(f.read().decode("utf-8", "replace"))
        folder = os.path.dirname(path)
        return [self.file_media(os.path.join(folder, i["url"])) for i in items if os.path.exists(os.path.join(folder, i["url"]))]

    def file_media(self, uri):
        db = self.app.db
        if "://" in uri:
            return engine.Media("url", uri, uri.split("/")[-1].split("?")[0] or uri)
        if ext(uri) in AUDIO:
            row = db.track(uri)
            if not row:
                from .scan import read_track
                try:
                    row = read_track(uri, os.stat(uri), {})
                    row = type("R", (dict,), {"__getattr__": dict.__getitem__})(row)
                except OSError:
                    return engine.Media("track", uri, os.path.basename(uri))
            return track_media(row)
        row = db.video(uri)
        if row:
            return video_media(row)
        from .base import film_name
        title, year, show, season, episode = film_name(uri)
        return engine.Media("video", uri, title, f"{show} · {season}×{episode:02}" if show else str(year or ""), ref=uri)

    # ---- экраны --------------------------------------------------------------
    def _show_stage(self):
        d = self.deck
        if not d.stage.get_child_visible():
            d.stage.set_child_visible(True)
            d.size = 1.0 if self.stage_full else 0.0
            self.stage.set_mode(not self.stage_full, self.mini)
            d.queue_allocate()

    def _hide_stage(self):
        d = self.deck
        if d.stage.get_child_visible():
            if self.mini:
                self.toggle_mini()
            if self.is_fullscreen():
                self.unfullscreen()
            self.stage_full = False
            d.stage.set_child_visible(False)
            d.size = 0.0
            d.queue_allocate()

    def expand(self):
        m = self.app.player.current
        if self.compact.get_child_visible():
            self.toggle_mini()
        if not m:
            return
        if self.deck.stage.get_child_visible() or m.visual and self.app.player.has_video:
            self.stage_full = True
            self._show_stage()
            self.stage.set_mode(False, self.mini)
            self.deck.animate("size", 1.0)
            self.set_focus(None)
        elif not self.now_open:
            self.now_open = True
            self.paint()
            self.now.set_child_visible(True)
            self.now.fit(self.get_width() / self.deck.factor)
            self.deck.animate("rise", 1.0)
            self.set_focus(None)

    def collapse(self):
        m = self.app.player.current
        if self.kids.on and self.stage_full and m and m.visual:  # углового окошка у детей нет: вышли - значит, закончили
            self.close_media()
            m = None
        if self.stage_full and not self.mini and m and m.extra.get("client"):
            return self.close_media()  # кино открыто из окна Lampac: возвращаемся туда
        if self.mini:
            self.toggle_mini()
        if self.stage_full:
            if self.is_fullscreen():
                self.unfullscreen()
            self.stage_full = False
            self.stage.set_mode(True)
            self.stage.set_cursor(None)
            self.deck.animate("size", 0.0)
            page = self.navs[self.stack.get_visible_child_name()].get_visible_page()
            if hasattr(page, "refresh"):
                GLib.timeout_add(420, lambda: page.get_mapped() and page.refresh() and False)
        if self.now_open:
            self.now_open = False
            self.paint()
            self.deck.animate("rise", 0.0, lambda: self.now_open or self.now.set_child_visible(False))

    def close_media(self):
        self.app.save_position()
        self.app.player.stop()

    def close_or_stop(self):
        if self.quick:  # окно появилось ради файла: закрываем его целиком, а не показываем медиатеку
            self.quick = False
            self.close_media()
            return self.close()
        if self.mini:
            self.toggle_mini()
        self.close_media()

    def bare(self, on):
        """Мозаика во весь экран: без панели, шапки и полосы внизу."""
        page = self.pages["tv"]
        page.view.set_reveal_top_bars(not on)
        self.bar.set_visible(not on and self.app.player.current is not None)
        self.fullscreen() if on else self.unfullscreen()
        if on:
            self.split.set_collapsed(True)
            self.split.set_show_sidebar(False)
        else:
            self._side()

    def beside(self):
        """Второй канал рядом с тем, что идёт."""
        m = self.app.player.current
        row = self.app.db.channel(m.ref) if m and m.kind == "channel" else None
        if not row:
            return

        def chosen(other):
            if other["id"] == row.id:
                return self.app.toast(_("Этот канал уже идёт"))
            wide, tv = self.is_fullscreen(), self.pages["tv"]
            self.close_media()
            self.go("tv", True)
            tv.mosaic.wanted = [row, other]
            tv.chips.choose("mosaic")
            tv.refresh()
            GLib.timeout_add(300, lambda: tv.mosaic.cells and (tv.mosaic.listen(tv.mosaic.cells[0]), wide and tv.mosaic.spread(True)) and False)
        self.pick_channel(chosen)

    def toggle_fullscreen(self):
        if self.mini:
            self.toggle_mini()
        if not self.stage_full and not self.now_open:
            self.expand()
        self.unfullscreen() if self.is_fullscreen() else self.fullscreen()

    def _mini_size(self, video):
        """Размер маленького плеера: какой оставили в прошлый раз, отдельно для видео и музыки, но не больше экрана."""
        s, screen_w, screen_h = self.app.settings, 1920, 1080
        monitors = self.get_display().get_monitors()
        if monitors.get_n_items():
            area = max((monitors.get_item(i).get_geometry() for i in range(monitors.get_n_items())), key=lambda g: g.width)
            screen_w, screen_h = area.width, area.height
        if video:
            w, h = self.app.player.video_size
            ratio = min(2.4, max(1, w / h)) if h else 16 / 9
            wide = min(s["mini_video"] or self.grown(480), screen_w * .95, screen_h * .9 * ratio)
            return round(wide), round(wide / ratio)
        wide, high = s["mini_audio"] or map(self.grown, Compact.SIZE)
        return round(min(wide, screen_w * .95)), round(min(high, screen_h * .9))

    def _keep_mini(self):
        """Маленький плеер растянули - запоминаем. Первую секунду размер меняем мы сами, её не считаем."""
        s, w, h = self.app.settings, self.get_width(), self.get_height()
        if time.monotonic() - getattr(self, "_mini_at", 0) < 1.2 or w < 200 or self.is_fullscreen() or self.is_maximized():
            return
        if self.stage_full:
            if abs(w - (s["mini_video"] or self.grown(480))) > 3:
                s["mini_video"] = w
        elif [w, h] != s["mini_audio"]:
            s["mini_audio"] = [w, h]

    def toggle_saver(self):
        """Скринсейвер: живые картины под музыку."""
        from . import saver
        if self.app.player.current and not self.app.player.has_video:
            saver.launch(self)

    def _watch_saver(self):
        if not self.app.settings["saver_auto"]:
            return True
        from . import saver
        return saver.watch(self)

    def toggle_mini(self):
        """Маленькое окно поверх работы. Поверх других окон его держит виджет GNOME."""
        d, m = self.deck, self.app.player.current
        if not self.mini:
            if not m:
                return
            video = d.stage.get_child_visible()
            s = self.app.settings
            self._before = (self.get_width(), self.get_height(), self.is_maximized(), self.stage_full) if self.get_visible() and self.get_width() else \
                (s["width"], s["height"], s["maximized"], self.stage_full)
            self.mini = d.small = True
            d.queue_resize()
            self.unfullscreen()
            self.unmaximize()
            if video:
                self.stage_full = True
                self.stage.set_mode(False, True)
                d.anims.clear()
                d.size = 1.0
                size = self._mini_size(True)
            else:
                d.compact.set_child_visible(True)
                size = self._mini_size(False)
            self._mini_at = time.monotonic()
            self.set_size_request(320 if not video else 360, 150)
            self.set_default_size(*size)
            # развёрнутое окно сначала возвращается к прежнему размеру, и только потом его можно уменьшить
            GLib.timeout_add(180, lambda: self.mini and self.set_default_size(*size) and False)
        else:
            self.mini = d.small = False
            self._left = time.monotonic()
            d.queue_resize()
            w, h, big, full = self._before
            self.set_size_request(380, 320)
            self.set_default_size(w, h)
            if big:
                self.maximize()
            if d.compact.get_child_visible():
                d.compact.set_child_visible(False)
            else:
                self.stage_full = full
                self.stage.set_mode(not full)
                d.size = 1.0 if full else 0.0
            if self.quick:  # из маленького плеера перешли в программу
                self.quick = False
                GLib.idle_add(lambda: self.get_visible() and self.app.greet() and False)
        self.deck.queue_allocate()
        self.app.window_state()

    def grab(self):
        self.set_focus(None)

    # ---- действия --------------------------------------------------------------
    def record(self):
        """Записать то, что идёт сейчас: канал или радио. Второе нажатие останавливает."""
        p, m = self.app.player, self.app.player.current
        if not m or not m.live:
            return
        if p.recording:
            p.record("")
            return
        self.app.player.go_live() if m.kind == "channel" and p.live_window() and p.time < p.live_window()[1] - 60 else None
        if p.record(self.app.record_dir(m.kind == "station")):
            text = _("Записываю песню с начала и до конца") if p.rec_song else _("Записываю. Последние секунды тоже сохранятся")
            self.stage.say("● " + text, 2.6) if self.stage_full else self.app.toast(text)
        else:
            self.app.toast(_("Этот поток записать не получилось"))

    def recorded(self, info):
        """Файл дописан: приводим в порядок и показываем."""
        app, m = self.app, info["media"]
        station = m is not None and m.kind == "station" or info["path"].endswith(".mka")

        def done(path):
            if not path:
                return app.toast(_("Запись не получилась"))
            channel = m.ref if m is not None and m.kind == "channel" and isinstance(m.ref, int) else 0
            app.db.insert("timers", kind="record", channel=channel, title=info["title"], start=int(info["from"]), stop=int(info["from"] + info["seconds"]), state="done", file=path)
            app.toast(f"{_('Записано')}: {info['title']}, {clock(info['seconds'])}", _("Показать"), lambda: self.show_recorded(path))
        app.background(lambda: recorder.finish(info["path"], info["title"], m.title if m is not None else "", station), done)

    def show_recorded(self, path):
        self.go("tv", True) if self.nav["tv"].get_visible() else None
        self.pages["tv"].show_records() if self.nav["tv"].get_visible() else self.app.show_file(path)

    def screenshot(self):
        path = self.app.player.screenshot(self.app.pictures_dir())
        self.stage.say(_("Кадр сохранён в «Изображения»") if path else _("Снимок не получился"), 1.8)

    def cycle_subs(self):
        p = self.app.player
        subs = p.tracks("sub")
        if not subs:
            return self.stage.say(_("Субтитров нет"))
        idents = [0] + [t["id"] for t in subs]
        now = next((t["id"] for t in subs if t.get("selected")), 0)
        goal = idents[(idents.index(now) + 1) % len(idents)]
        p.set_track("sub", goal)
        from .stage import track_name
        text = next((track_name(t, i) for i, t in enumerate(subs, 1) if t["id"] == goal), _("выключены"))
        self.stage.say(f"{_('Субтитры')}: {text}")

    def show_queue(self, button):
        popover = Gtk.Popover(child=QueueList(self.app))
        popover.get_child().set_size_request(self.grown(400), self.grown(460))
        popover.set_parent(button)
        popover.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        popover.popup()

    def media_menu(self):
        m = self.app.player.current
        if not m:
            return []
        if m.kind == "track":
            row = self.app.db.track(m.uri)
            if row:
                return self.track_menu(row, None, 0)
        if m.extra.get("episode"):
            row = self.app.pods.row(m.extra["episode"])
            if row and row.kind == "book":
                from .bookpage import book_page
                p = self.app.player
                return [("user-bookmarks-symbolic", _("Закладка на этом месте (B)"), self.app.pods.mark), ("mx-book-symbolic", _("Открыть книгу"), lambda: (self.go("books"), self.push(book_page(self.app, row.pod)))),
                        ("object-select-symbolic" if p.halt else "media-playback-stop-symbolic", _("Остановиться в конце главы"), lambda: setattr(p, "halt", not p.halt))]
            if row:
                from .podpage import episode_menu, episode_page
                p = self.app.player
                return [("user-bookmarks-symbolic", _("Закладка на этом месте (B)"), self.app.pods.mark), ("mx-lyrics-symbolic", _("О выпуске"), lambda: (self.go("podcasts"), self.push(episode_page(self.app, row)))),
                        ("object-select-symbolic" if p.halt else "media-playback-stop-symbolic", _("Остановиться после этого выпуска"), lambda: setattr(p, "halt", not p.halt)), None, *episode_menu(self.app, row)[4:]]
        if m.kind == "station":
            return [("edit-copy-symbolic", _("Скопировать название песни"), lambda: self.app.copy(self.names()[0])),
                    ("edit-copy-symbolic", _("Скопировать адрес"), lambda: self.app.copy(m.uri))]
        return []

    def track_menu(self, row, rows, i):
        app, p = self.app, self.app.player
        media = lambda: [track_media(row)]
        lists = app.db.all("SELECT * FROM playlists ORDER BY name COLLATE NOCASE LIMIT 8")
        entries = []
        if rows is not None:
            entries += [("media-playback-start-symbolic", _("Играть отсюда"), lambda: self.play_tracks(rows, i)),
                        ("media-skip-forward-symbolic", _("Играть следующей"), lambda: p.enqueue(media(), True)),
                        ("list-add-symbolic", _("В конец очереди"), lambda: p.enqueue(media()))]
        entries += [None, ("mx-queue-symbolic", _("В новый плейлист…"), lambda: self.new_playlist([row["path"]]))]
        entries += [("mx-queue-symbolic", f"{_('В плейлист')} «{r.name}»", lambda r=r: self.add_to_playlist(r.id, [row["path"]]))
                    for r in lists]
        entries.append(None)
        if row["album"]:
            entries.append(("mx-album-symbolic", _("Открыть альбом"), lambda: self.open_album(row["albumartist"], row["album"])))
        if row["albumartist"]:
            entries.append(("mx-artist-symbolic", _("Открыть исполнителя"), lambda: self.open_artist(row["albumartist"])))
        entries.append(("document-edit-symbolic", _("Исправить подписи…"), lambda: self.edit_tags([row])))
        entries.append(("folder-open-symbolic", _("Показать файл"), lambda: app.show_file(row["path"])))
        return entries

    def album_menu(self, row):
        rows = lambda: self.app.db.album(row["aa"], row["album"])
        medias = lambda: [track_media(r) for r in rows()]
        return [("media-playback-start-symbolic", _("Играть"), lambda: self.play_tracks(rows(), 0)),
                ("media-playlist-shuffle-symbolic", _("Вперемешку"), lambda: self.play_tracks(rows(), 0, True)),
                ("media-skip-forward-symbolic", _("Играть следующим"), lambda: self.app.player.enqueue(medias(), True)),
                ("list-add-symbolic", _("В конец очереди"), lambda: self.app.player.enqueue(medias())), None,
                ("mx-queue-symbolic", _("В новый плейлист…"), lambda: self.new_playlist([r.path for r in rows()], row["album"])),
                ("mx-artist-symbolic", _("Открыть исполнителя"), lambda: self.open_artist(row["aa"])),
                ("document-edit-symbolic", _("Исправить подписи альбома…"), lambda: self.edit_tags(rows())), kids_entry(self.app, "album", f"{row['aa']}\n{row['album']}", row["album"], row["cover"])]

    def video_menu(self, row):
        app, db = self.app, self.app.db

        def mark(on):
            db.run("UPDATE videos SET watched=?, position=0, last=? WHERE path=?", on, time.time(), row["path"])
            self.refresh_page()

        def anew():
            db.run("UPDATE videos SET position=0 WHERE path=?", row["path"])
            self.play_video(row)
        entries = [("media-playback-start-symbolic", _("Смотреть"), lambda: self.play_video(row))]
        if row["position"] and row["position"] > 30:
            entries.append(("media-skip-backward-symbolic", _("Смотреть сначала"), anew))
        entries.append(kids_entry(app, "show", row["show"], row["show"], row["thumb"]) if row["show"] else kids_entry(app, "video", row["path"], row["title"], row["thumb"]))
        entries += [("object-select-symbolic", _("Отметить просмотренным"), lambda: mark(1)) if not row["watched"] else
                    ("edit-undo-symbolic", _("Отметить непросмотренным"), lambda: mark(0)),
                    ("video-display-symbolic", _("Открыть в другом плеере…"), lambda: outside.ask(app, lambda: self.play_video(row))),
                    ("list-add-symbolic", _("В конец очереди"), lambda: app.player.enqueue([video_media(row)])),
                    ("folder-open-symbolic", _("Показать файл"), lambda: app.show_file(row["path"]))]
        return entries

    def channel_menu(self, row):
        app = self.app
        on = app.db.value("SELECT fav FROM channels WHERE id=?", row["id"])

        def love():
            app.db.toggle_fav("channels", "id", row["id"])
            self.refresh_page()

        def mosaic():
            self.go("tv")
            self.pages["tv"].mosaic.wanted.append(row)
            self.pages["tv"].chips.choose("mosaic")
            self.pages["tv"].refresh()
        archive = [("mx-archive-symbolic", _("Архив передач"), lambda: self.archive_dialog(row))] if row["catchup"] else []
        old = app.db.value("SELECT last FROM channels WHERE id=?", row["id"])
        recent = [("edit-clear-all-symbolic", _("Убрать из недавних"), lambda: (self.pages["home"].drop(_("Канал убран из недавних"), "channels", "last", "id=?", row["id"]),
                                                                              self.refresh_page()))] if old else []
        return [("mx-heart-symbolic", _("Убрать из любимых") if on else _("В любимые"), love), kids_entry(app, "channel", row["id"], row["name"], row["logo"]), *archive, *recent,
                ("mx-guide-symbolic", _("Программа канала"), lambda: self.channel_dialog(row)),
                ("mx-mosaic-symbolic", _("Показать в мозаике"), mosaic),
                ("media-record-symbolic", _("Записать по расписанию…"), lambda: self.plan_dialog(app.db.channel(row["id"]))),
                ("camera-photo-symbolic", _("Свой логотип…"), lambda: self.pick_logo(row)),
                ("edit-copy-symbolic", _("Скопировать адрес"), lambda: app.copy(row["url"]))]

    def refresh_page(self):
        page = self.navs[self.stack.get_visible_child_name()].get_visible_page()
        if hasattr(page, "refresh") and page.get_mapped():
            page.refresh()

    # ---- раз в секунду ---------------------------------------------------------
    def _second(self):
        p = self.app.player
        self._beat = getattr(self, "_beat", 0) + 1
        self.kids.tick()
        if p.current and p.current.live:
            p.live_window()
            if self._beat % 5 == 0:
                self._programme()
        if self._beat % 60 == 0 and self.stack.get_visible_child_name() == "tv" and not self.stage_full:
            page = self.pages["tv"]
            if page.get_mapped() and page.mode == "guide":
                page.guide.queue_draw()
        if self.sleep_at:
            left = self.sleep_at - time.time()
            if left <= 0:
                self.sleep_at = 0
                p.pause()
                p.mpv["volume"] = p.loudness
                self.app.toast(_("Таймер сна: пауза"))
            elif left < 20:  # последние секунды затихаем плавно
                p.mpv["volume"] = p.loudness * left / 20
        return True

    # ---- клавиши ---------------------------------------------------------------
    def _key(self, _c, code, _hard, state):
        self.touched = time.monotonic()
        focus = self.get_focus()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        code = Gdk.keyval_to_lower(code)
        p = self.app.player
        if self.kids.on:
            return self._kid_key(code, ctrl, alt, focus)
        if code == Gdk.KEY_F10 and not alt and not ctrl:
            self.couch.toggle()
            return True
        if self.couch.on and not ctrl and not alt and self.couch.key(code):
            return True
        if ctrl and not alt:
            action = {Gdk.KEY_k: self.show_search, Gdk.KEY_f: self.show_search, Gdk.KEY_o: self.pick_files, Gdk.KEY_u: self.open_link,
                      Gdk.KEY_b: self.toggle_side, Gdk.KEY_comma: self.show_settings, Gdk.KEY_e: self.show_sound, Gdk.KEY_q: self.app.leave,
                      Gdk.KEY_w: self.close, Gdk.KEY_l: self.love, Gdk.KEY_Right: lambda: p.next(), Gdk.KEY_Left: p.previous,
                      Gdk.KEY_question: self.show_keys, Gdk.KEY_slash: self.show_keys}.get(code)
            zoom = {Gdk.KEY_plus: .05, Gdk.KEY_equal: .05, Gdk.KEY_KP_Add: .05, Gdk.KEY_minus: -.05, Gdk.KEY_KP_Subtract: -.05,
                    Gdk.KEY_0: 0, Gdk.KEY_KP_0: 0}.get(code)
            if zoom is not None:
                self.zoom_by(zoom)
                return True
            if action is None and Gdk.KEY_1 <= code <= Gdk.KEY_6:
                name = NAV[code - Gdk.KEY_1][0]
                action = lambda: self.go(name) if self.nav[name].get_visible() else None
            if code == Gdk.KEY_9 and self.nav["podcasts"].get_visible():
                action = lambda: self.go("podcasts")
            if code == Gdk.KEY_b and shift:
                action = lambda: self.go("books") if self.nav["books"].get_visible() else None
            if code == Gdk.KEY_7 and base.lampa():
                action = self.app.show_client
            if code == Gdk.KEY_k and state & Gdk.ModifierType.SHIFT_MASK:
                action = self.speak
            if action and self.get_visible_dialog() is None:
                action()
                return True
            return False
        if self.get_visible_dialog() is not None or isinstance(focus, (Gtk.Text, Gtk.TextView)) or alt:
            if code == Gdk.KEY_Escape and isinstance(focus, Gtk.Text) and self.get_visible_dialog() is None:
                self.set_focus(None)
                return True
            return False
        if code == Gdk.KEY_F1:
            self.show_help({"home": "home", "music": "music", "video": "video", "tv": "tv", "radio": "radio", "net": "net", "podcasts": "podcasts", "books": "books"}[self.stack.get_visible_child_name()])
            return True
        mosaic = self.pages["tv"].mosaic
        if mosaic.cells and mosaic.get_mapped() and not self.stage_full and not self.now_open and (code == Gdk.KEY_f or code == Gdk.KEY_Escape and mosaic.bare):
            mosaic.spread(not mosaic.bare)
            return True
        if code == Gdk.KEY_Escape:
            if self.stage_full and self.stage.side.get_reveal_child():
                self.stage.close_side()
            elif self.is_fullscreen() and not (p.current and p.current.extra.get("client")):
                self.unfullscreen()
            elif self.stage_full or self.now_open:
                self.collapse()
            else:
                return False
            return True
        media = {Gdk.KEY_AudioPlay: p.toggle, Gdk.KEY_AudioPause: p.pause, Gdk.KEY_AudioNext: lambda: p.next(),
                 Gdk.KEY_AudioPrev: p.previous, Gdk.KEY_AudioStop: p.pause}.get(code)
        if media:
            media()
            return True
        if not p.current:
            return False
        big = self.stage_full or self.now_open
        inside = isinstance(focus, (Gtk.Button, Gtk.Scale, Gtk.ListBoxRow, Gtk.Switch, Gtk.DropDown)) \
            or focus is not None and not big
        live = p.current.kind == "channel"
        keys = {Gdk.KEY_m: lambda: p.set_mute(not self.app.settings["muted"]), Gdk.KEY_f: self.toggle_fullscreen,
                Gdk.KEY_i: self.toggle_mini, Gdk.KEY_h: self.love, Gdk.KEY_e: self.show_sound, Gdk.KEY_v: self.toggle_saver}
        if not isinstance(focus, (Gtk.Button, Gtk.Switch)) or big:
            keys[Gdk.KEY_space] = lambda: (p.toggle(), self.stage.wake())
            keys[Gdk.KEY_k] = p.toggle
        if big and not inside:
            keys |= {Gdk.KEY_Left: lambda: self.skip(-60 if shift else -10), Gdk.KEY_Right: lambda: self.skip(60 if shift else 10),
                     Gdk.KEY_Up: lambda: self.switch_channel(-1) if live else self._louder(5),
                     Gdk.KEY_Down: lambda: self.switch_channel(1) if live else self._louder(-5),
                     Gdk.KEY_Page_Up: lambda: self.switch_channel(-1), Gdk.KEY_Page_Down: lambda: self.switch_channel(1)}
        if p.current.kind == "station":
            keys[Gdk.KEY_r] = self.record
        if p.current.extra.get("episode"):
            back, ahead = self.app.settings["pod_back"], self.app.settings["pod_ahead"]
            keys[Gdk.KEY_b] = self.app.pods.mark
            keys[Gdk.KEY_bracketleft], keys[Gdk.KEY_bracketright] = lambda: self.app.pods.speed(p.speed - .1), lambda: self.app.pods.speed(p.speed + .1)
            if big and not inside:
                keys |= {Gdk.KEY_Left: lambda: self.skip(-60 if shift else -back), Gdk.KEY_Right: lambda: self.skip(60 if shift else ahead)}
        if self.stage_full:
            keys |= {Gdk.KEY_c: self.cycle_subs, Gdk.KEY_s: self.screenshot, Gdk.KEY_r: self.record,
                     Gdk.KEY_l: lambda: self.stage.open_side("list"), Gdk.KEY_p: lambda: self.stage.open_side("video"),
                     Gdk.KEY_bracketleft: lambda: self._speed(-.1), Gdk.KEY_bracketright: lambda: self._speed(.1),
                     Gdk.KEY_period: lambda: p.mpv.command("frame-step"), Gdk.KEY_comma: lambda: p.mpv.command("frame-back-step"),
                     Gdk.KEY_a: lambda: (p.loop_mark(), self.stage.say(_("Повтор отрезка")))}
            if live:
                keys[Gdk.KEY_BackSpace] = self._zap_back
        for key, step in ((Gdk.KEY_plus, 5), (Gdk.KEY_equal, 5), (Gdk.KEY_minus, -5), (Gdk.KEY_KP_Add, 5), (Gdk.KEY_KP_Subtract, -5)):
            keys[key] = lambda step=step: self._louder(step)
        if live and self.stage_full:
            char = chr(Gdk.keyval_to_unicode(code) or 0)
            if char.isdigit():
                self._digit(char)
                return True
        if code in keys:
            keys[code]()
            return True
        return False

    def _kid_key(self, code, ctrl, alt, focus):
        """В детском режиме работают только простые клавиши."""
        p = self.app.player
        if self.get_visible_dialog() is not None or alt or ctrl:
            return bool(ctrl or alt) and code not in (Gdk.KEY_F4,)
        if code == Gdk.KEY_Escape:
            if self.stage_full or self.now_open:
                self.close_media()
                self.collapse()
            elif self.kids.inside:
                self.kids.open(None)
            return True
        if code == Gdk.KEY_f:
            self.unfullscreen() if self.is_fullscreen() else self.fullscreen()
            return True
        if not p.current:
            return False
        live = p.current.kind == "channel"
        keys = {Gdk.KEY_plus: lambda: self._louder(5), Gdk.KEY_equal: lambda: self._louder(5), Gdk.KEY_minus: lambda: self._louder(-5), Gdk.KEY_AudioPlay: p.toggle, Gdk.KEY_AudioPause: p.pause}
        if self.stage_full:
            keys |= {Gdk.KEY_space: p.toggle, Gdk.KEY_Left: lambda: self.skip(-10), Gdk.KEY_Right: lambda: self.skip(10), Gdk.KEY_Up: lambda: self.switch_channel(-1) if live else self._louder(5),
                     Gdk.KEY_Down: lambda: self.switch_channel(1) if live else self._louder(-5)}
        if code in keys:
            keys[code]()
            return True
        return False

    def _louder(self, step):
        p = self.app.player
        p.set_volume(self.app.settings["volume"] + step)
        self.say_volume()

    def say_volume(self):
        value = self.app.settings["volume"]
        if self.app.player.untouched:
            return self.stage.say(_("Громкость меняйте на ресивере: звук идёт на него без изменений"), 2)
        self.stage.say(f"{_('Громкость')} {value:.0f} %", part=value / 150)

    def output_brief(self):
        return self.app.output.brief(self)

    def _speed(self, step):
        p = self.app.player
        if p.current.live:
            return
        p.set_speed(round(p.speed + step, 2))
        self.stage.say(f"{_('Скорость')} {round(p.speed + step, 2):g}×")

    def _zap_back(self):
        """Вернуться на предыдущий канал, как кнопка «back» на пульте."""
        row = self.app.db.channel(self.app.settings["last_channel"])
        if not row:
            return
        p = self.app.player
        spot = next((i for i, k in enumerate(p.order) if p.queue[k].ref == row.id), None)
        if spot is not None:
            p.play_at(spot)
        else:
            self.play_channels([row], 0)

    def _closing(self, *_a):
        # сразу после маленького плеера окно ещё не успело вырасти, его ширине верить нельзя
        s, was = self.app.settings, self._before if self.mini or time.monotonic() - self._left < 1.5 else None
        self.quick = False
        if self.mini:
            self.toggle_mini()
        if was:  # маленький плеер не должен менять размер большого окна
            s["width"], s["height"], s["maximized"] = was[:3]
        else:
            s["maximized"] = self.is_maximized()
            if not self.is_maximized() and not self.is_fullscreen():
                s["width"], s["height"] = self.get_width(), self.get_height()
        s.save()
        self.app.save_position()
        p = self.app.player
        if s["background"] and p.current and p.current.kind in ("track", "station", "episode") and not p.paused:
            self.set_visible(False)  # музыка продолжает играть; окно вернётся по щелчку на значке
            self.app.tell_background()
            return True
        if self.app.client:  # отдельное окно Lampac остаётся
            self.set_visible(False)
            self.app.client.main_hidden = True
            p.stop()
            return True
        self.app.leave()
        return True
