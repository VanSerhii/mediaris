"""Боковая панель: полная, компактная или скрытая, со своим цветом и прозрачностью."""
from gi.repository import Adw, Gdk, GLib, Gtk

from . import base, speech
from .art import dark, mix, rgba
from .base import _
from .themes import Themes
from .ui import box, clear, icon_button, label, menu_popover

NAV = [("home", "mx-home-symbolic", "Главная"), ("music", "mx-music-symbolic", "Музыка"), ("video", "mx-film-symbolic", "Видео"),
       ("tv", "mx-tv-symbolic", "ТВ"), ("radio", "mx-radio-symbolic", "Радио"), ("net", "mx-network-symbolic", "Сеть"),
       ("podcasts", "mx-podcast-symbolic", "Подкасты"), ("books", "mx-book-symbolic", "Аудиокниги")]
WIDE = {"full": 240, "compact": 64, "hidden": 0}
COLORS = {"window": "", "accent": "", "night": "#0f1424", "ocean": "#0b3a5b", "forest": "#12402f", "plum": "#43204f", "wine": "#54182a", "coffee": "#46301f",
          "graphite": "#2c2f36", "snow": "#f4f4f7"}


def modes():
    return [("full", _("Полная")), ("compact", _("Компактная, только значки")), ("hidden", _("Скрытая"))]


def color_names():
    return {"window": _("Как окно"), "accent": _("Цвет палитры"), "night": _("Ночь"), "ocean": _("Океан"), "forest": _("Лес"), "plum": _("Слива"),
            "wine": _("Вино"), "coffee": _("Кофе"), "graphite": _("Графит"), "snow": _("Снег"), "own": _("Свой цвет")}


def light(c):
    def line(v):
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    return .2126 * line(c.red) + .7152 * line(c.green) + .0722 * line(c.blue)


def style(settings, accent):
    """CSS панели. Буквы сами становятся светлыми или тёмными, чтобы их было видно на выбранном цвете."""
    name, alpha = settings["side_color"], 1 - settings["side_clear"] / 100
    under = rgba("#222226" if dark() else "#fafafb")
    if name == "window":
        color = under
    elif name == "accent":
        color = mix(accent, rgba("#000000"), .55) if dark() else mix(accent, rgba("#ffffff"), .72)
    else:
        color = rgba(settings["side_own"] if name == "own" else COLORS.get(name) or "#222226")
    seen = mix(under, color, alpha)
    ink = ""
    if name != "window":
        ink = " color: white;" if 1.05 / (light(seen) + .05) >= (light(seen) + .05) / .06 else " color: rgba(0, 0, 0, .87);"
    glass = rgba(color.to_string())
    glass.alpha = alpha
    solid = mix(under, color, max(alpha, .9))  # поверх содержимого прозрачность мешала бы читать
    return f".mx-side {{ background: {glass.to_string()};{ink} }} .mx-side.over {{ background: {solid.to_string()}; }}"


class Side(Adw.Bin):
    __gtype_name__ = "MxSide"

    def __init__(self, app, window):
        super().__init__(css_classes=["mx-side"])
        self.app, self.window = app, window
        self.small = None
        self.nav, self.words = {}, []
        w, first = window, None
        nav = box(vertical=True, spacing=3, classes=["mx-nav"])
        self.find = Gtk.Button(css_classes=["flat"], child=Gtk.Image(icon_name="system-search-symbolic"), tooltip_text=_("Найти всё (Ctrl+K)"), visible=False)
        self.find.connect("clicked", lambda *_a: w.show_search())
        nav.append(self.find)
        self.ask = Gtk.Button(css_classes=["flat"], child=Gtk.Image(icon_name="audio-input-microphone-symbolic"), tooltip_text=_("Найти голосом (Ctrl+Shift+K)"), visible=False)
        self.ask.connect("clicked", lambda *_a: w.speak())
        nav.append(self.ask)
        app.watch_voice.append(self.hear)
        for i, (name, icon, text) in enumerate(NAV, 1):
            button = Gtk.ToggleButton(css_classes=["flat", name], group=first)
            word = label(_(text))
            button.set_child(box(Gtk.Image(icon_name=icon), word, spacing=14))
            button.hint = f"{_(text)} (Ctrl+{ {'podcasts': '9', 'books': 'Shift+B'}.get(name, i)})"  # Ctrl+7 уже у Lampa
            first = first or button
            button.connect("clicked", lambda _b, n=name: w.go(n, True))
            self.nav[name] = button
            self.words.append(word)
            nav.append(button)
        word = label("Lampa")
        self.lampa = Gtk.Button(css_classes=["flat", "lampa"], child=box(Gtk.Image(icon_name="mx-lampa-symbolic"), word, spacing=14), tooltip_text=_("Открыть окно Lampa (Ctrl+7)"))
        self.lampa.connect("clicked", lambda *_a: app.show_client())
        self.words.append(word)
        nav.append(self.lampa)
        self.column = nav
        self.arrange()
        app.settings.watchers.append(lambda n, _v: n in ("nav_order", "nav_hidden", *base.SWITCHES.values()) and self.arrange())
        self.lists = box(vertical=True, classes=["mx-nav"], spacing=2)
        self.title = box(label(_("Плейлисты"), "mx-side-title", hexpand=True),
                         self._plus())
        self.line = Gtk.Separator(margin_top=8, margin_bottom=8, margin_start=16, margin_end=16, visible=False)
        head = Adw.HeaderBar(css_classes=["flat"], show_title=False)
        self.name = label("Mediaris", "heading")
        self.logo = box(Gtk.Image(icon_name="io.github.VanSerhii.Mediaris", pixel_size=24), self.name, spacing=8, margin_start=8)
        head.pack_start(self.logo)
        self.search = icon_button("system-search-symbolic", _("Найти всё (Ctrl+K)"), w.show_search)
        head.pack_end(self.search)
        self.voice = icon_button("audio-input-microphone-symbolic", _("Найти голосом (Ctrl+Shift+K)"), w.speak, visible=speech.possible() and app.settings["voice_on"])
        head.pack_end(self.voice)
        self.job = label("", "mx-note", margin_start=22, margin_end=14, cut=True, visible=False)
        self.job_bar = Gtk.ProgressBar(margin_start=22, margin_end=22, margin_bottom=6, visible=False)
        self.job_box = box(self.job, vertical=True)
        self.files = icon_button("folder-open-symbolic", _("Открыть файлы (Ctrl+O)"), w.pick_files, ["circular"])
        self.link = icon_button("network-server-symbolic", _("Открыть ссылку (Ctrl+U)"), w.open_link, ["circular"])
        self.more = icon_button("open-menu-symbolic", _("Главное меню: тема, справка, о программе"), lambda: menu_popover(self.more, self._help(), top=Themes(app)), ["circular"])
        self.phone = icon_button("phone-symbolic", _("Пульт с телефона"), w.show_phone, ["circular"])
        self.foot = box(icon_button("emblem-system-symbolic", _("Настройки (Ctrl+,)"), w.show_settings, ["circular"]), self.files, self.link, self.phone, self.more,
                        spacing=6, margin_bottom=10, margin_top=6)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=box(nav, self.title, self.line, self.lists, vertical=True), hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
        view.add_top_bar(head)
        view.add_bottom_bar(box(self.job_box, self.job_bar, self.foot, vertical=True))
        self.set_child(view)
        click = Gtk.GestureClick(button=3)
        click.connect("pressed", lambda _g, _n, x, y: self._menu(x, y))
        self.add_controller(click)
        self.fill()
        Gtk.Settings.get_default().connect("notify::gtk-decoration-layout", self._buttons)
        self._buttons()

    def _plus(self):
        from .smart import Editor
        w = self.window
        plus = icon_button("list-add-symbolic", _("Новый плейлист"), lambda: menu_popover(plus, [
            ("mx-queue-symbolic", _("Обычный плейлист"), lambda: w.new_playlist()), ("mx-smart-symbolic", _("Умный: собирается сам по правилам"), lambda: Editor(self.app).present(w))]), ["circular"], margin_end=12, margin_top=6)
        return plus

    def arrange(self):
        """Порядок и видимость разделов - как выбрал человек."""
        s, last = self.app.settings, self.ask
        for name in base.sections(s):
            button = self.lampa if name == "lampa" else self.nav[name]
            self.column.reorder_child_after(button, last)
            button.set_visible(base.shows(s, name))
            last = button
        if not base.lampa():
            self.lampa.set_visible(False)

    def _help(self):
        w = self.window
        extra = [("folder-open-symbolic", _("Открыть файлы"), w.pick_files), ("network-server-symbolic", _("Открыть ссылку"), w.open_link), None] if self.small else []
        return extra + [("video-display-symbolic", _("Обычный вид (F10)") if w.couch.on else _("Режим «с дивана» (F10)"), w.couch.toggle), ("view-list-symbolic", _("Разделы и порядок"), w.show_sections), ("mx-kids-symbolic", _("Детский режим"), w.show_kids), None, ("mx-guide-symbolic", _("Знакомство с программой"), w.show_welcome), ("help-about-symbolic", _("Справка"), w.show_help), ("preferences-desktop-keyboard-shortcuts-symbolic", _("Горячие клавиши"), w.show_keys),
                        ("dialog-warning-symbolic", _("Сообщить о проблеме"), w.show_report), ("starred-symbolic", _("О программе"), w.show_about)]

    def _menu(self, x, y):
        now = self.app.settings["side_mode"]
        rows = [("object-select-symbolic" if m == now else "sidebar-show-symbolic", t, lambda m=m: self.app.settings.put("side_mode", m)) for m, t in modes()]
        menu_popover(self, [*rows, None, ("applications-graphics-symbolic", _("Цвет и прозрачность"), lambda: self.window.show_settings("sidebar-show-symbolic")),
                            ("view-list-symbolic", _("Разделы и порядок"), self.window.show_sections)], x, y)

    def fill(self):
        """Плейлисты."""
        clear(self.lists)
        for row in self.app.db.all("SELECT * FROM playlists ORDER BY name COLLATE NOCASE"):
            word = label(row.name, cut=True, visible=not self.small)
            button = Gtk.Button(css_classes=["flat"], child=box(Gtk.Image(icon_name="mx-queue-symbolic"), word, spacing=14, halign=Gtk.Align.CENTER if self.small else Gtk.Align.FILL))
            button.hint, button.word = row.name, word
            button.set_tooltip_text(row.name if self.small else None)
            button.connect("clicked", lambda _b, i=row.id: self.window.open_playlist(i))
            drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
            drop.connect("drop", lambda _t, files, _x, _y, i=row.id: (self.window.add_to_playlist(
                i, [f.get_path() for f in files.get_files() if f.get_path()]), True)[1])
            button.add_controller(drop)
            self.lists.append(button)
        for row in self.app.db.all("SELECT * FROM smart ORDER BY name COLLATE NOCASE"):
            word = label(row.name, cut=True, visible=not self.small)
            button = Gtk.Button(css_classes=["flat"], child=box(Gtk.Image(icon_name="mx-smart-symbolic"), word, spacing=14, halign=Gtk.Align.CENTER if self.small else Gtk.Align.FILL))
            button.hint, button.word = row.name, word
            button.set_tooltip_text(row.name if self.small else None)
            button.connect("clicked", lambda _b, i=row.id: self.window.open_smart(i))
            self.lists.append(button)
        self._line()

    def _buttons(self, *_a):
        """В темах вроде macOS кнопки окна стоят слева, как раз над панелью: уступаем им место, убирая свой значок и имя."""
        left = any(x in (Gtk.Settings.get_default().get_property("gtk-decoration-layout") or "").split(":")[0] for x in ("close", "minimize", "maximize"))
        self.logo.set_visible(not left)

    def wide(self, usual):
        """Сколько панель занимает на самом деле."""
        return max(usual, self.measure(Gtk.Orientation.HORIZONTAL, -1)[0])

    def _line(self):
        self.line.set_visible(bool(self.small) and self.lists.get_first_child() is not None)

    def hear(self):
        """Микрофон в панели, если голосовое управление включено."""
        on = speech.possible() and self.app.settings["voice_on"]
        self.ask.set_visible(on and self.small)
        self.voice.set_visible(on and not self.small)

    def compact(self, on):
        """Только значки: названия уходят в подсказки."""
        if on == self.small:
            return
        self.small = on
        (self.add_css_class if on else self.remove_css_class)("small")
        for w in (*self.words, self.name, self.search, self.title, self.files, self.link, self.job_box):
            w.set_visible(not on)
        self.find.set_visible(on)
        self.hear()
        self.logo.set_margin_start(4 if on else 8)
        for button in (*self.nav.values(), self.lampa):
            button.get_child().set_halign(Gtk.Align.CENTER if on else Gtk.Align.FILL)  # панель бывает шире значков: её раздвигают кнопки окна
        for button in self.nav.values():
            button.set_tooltip_text(button.hint if on else None)
        self._buttons()
        button = self.lists.get_first_child()
        while button:
            button.word.set_visible(not on)
            button.get_child().set_halign(Gtk.Align.CENTER if on else Gtk.Align.FILL)
            button.set_tooltip_text(button.hint if on else None)
            button = button.get_next_sibling()
        self.foot.set_orientation(Gtk.Orientation.VERTICAL if on else Gtk.Orientation.HORIZONTAL)
        self.foot.set_halign(Gtk.Align.CENTER if on else Gtk.Align.FILL)
        for edge in (self.foot.set_margin_start, self.foot.set_margin_end):
            edge(0 if on else 14)
        for edge in (self.job_bar.set_margin_start, self.job_bar.set_margin_end):
            edge(10 if on else 22)
        self._line()


class Edge:
    """Скрытая панель выезжает, если подвести указатель к левому краю, и уходит вместе с ним."""

    def __init__(self, window):
        self.window, self.wait, self.mine = window, 0, False

    def move(self, x):
        split = self.window.split
        if not split.get_collapsed() or self.window.stage_full or self.window.now_open or self.window.mini:
            return self._stop()
        if split.get_show_sidebar():
            self._stop()
            if self.mine and x > (split.get_sidebar().get_width() + 40) * self.window.deck.factor:
                self.mine = False
                split.set_show_sidebar(False)
        elif x > 5:
            self._stop()
        elif not self.wait:
            self.wait = GLib.timeout_add(180, self._show)

    def _stop(self):
        if self.wait:
            GLib.source_remove(self.wait)
            self.wait = 0

    def _show(self):
        self.wait, self.mine = 0, True
        self.window.split.set_show_sidebar(True)
        return False
