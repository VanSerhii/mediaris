"""Общие части окна: кнопки, сетки карточек, строки песен, меню."""
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from .art import Cover
from .base import _, clock


def icon_button(icon, tip, action=None, classes=(), **kw):
    button = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat", *classes], valign=Gtk.Align.CENTER, **kw)
    button.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    if action:
        button.connect("clicked", lambda *_a: action())
    return button


def label(text="", *classes, **kw):
    kw.setdefault("xalign", 0)
    if kw.pop("cut", False):
        kw["ellipsize"] = Pango.EllipsizeMode.END
    if kw.pop("wrap", False):
        kw.update(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
    return Gtk.Label(label=text, css_classes=list(classes), **kw)


def box(*children, vertical=False, spacing=0, classes=(), **kw):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing,
                css_classes=list(classes), **kw)
    for child in children:
        if child is not None:
            b.append(child)
    return b


def clear(widget):
    while child := widget.get_first_child():
        widget.remove(child)


def scrolled(child, **kw):
    kw.setdefault("hscrollbar_policy", Gtk.PolicyType.NEVER)
    return Gtk.ScrolledWindow(child=child, vexpand=True, **kw)


def clamp(child, size=1400, margin=26):
    child.set_margin_start(margin)
    child.set_margin_end(margin)
    child.set_margin_bottom(28)
    return Adw.Clamp(child=child, maximum_size=size, tightening_threshold=size)


def empty(icon, title, text, *buttons):
    row = box(*buttons, spacing=10, halign=Gtk.Align.CENTER)
    row.set_visible(bool(buttons))
    return Adw.StatusPage(icon_name=icon, title=title, description=GLib.markup_escape_text(text), child=row,
                          vexpand=True, css_classes=["mx-empty"])


def pill(text, action, *classes, icon=None):
    button = Gtk.Button(css_classes=["pill", *classes], valign=Gtk.Align.CENTER)
    button.set_child(Adw.ButtonContent(label=text, icon_name=icon) if icon else Gtk.Label(label=text))
    button.connect("clicked", lambda *_a: action())
    return button


def menu_popover(widget, entries, x=None, y=None, top=None):
    """Всплывающее меню. entries: (значок, текст, действие) или None - черта."""
    popover = Gtk.Popover(has_arrow=x is None, css_classes=["menu", "mx-menu"])
    column = box(vertical=True)
    if top:
        column.append(top)
    for entry in entries:
        if entry is None:
            column.append(Gtk.Separator(margin_top=4, margin_bottom=4))
            continue
        icon, text, action = entry
        row = Gtk.Button(css_classes=["flat", "mx-menuitem"])
        row.set_child(box(Gtk.Image(icon_name=icon), label(text, hexpand=True), spacing=12))
        row.connect("clicked", lambda _b, a=action: (popover.popdown(), GLib.idle_add(lambda: a() and False)))
        column.append(row)
    popover.set_child(Gtk.ScrolledWindow(child=column, propagate_natural_height=True, propagate_natural_width=True,
                                         max_content_height=520, hscrollbar_policy=Gtk.PolicyType.NEVER))
    popover.set_parent(widget)
    if x is not None:
        spot = Gdk.Rectangle()
        spot.x, spot.y, spot.width, spot.height = int(x), int(y), 1, 1
        popover.set_pointing_to(spot)
        popover.set_halign(Gtk.Align.START)
    popover.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
    popover.popup()
    return popover


def context(widget, entries):
    """Правая кнопка, долгое нажатие и клавиша меню открывают entries()."""
    def show(x, y):
        rows = entries()
        if rows:
            menu_popover(widget, rows, x, y)
    right = Gtk.GestureClick(button=3)
    right.connect("pressed", lambda g, _n, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), show(x, y)))
    widget.add_controller(right)
    hold = Gtk.GestureLongPress(touch_only=True)
    hold.connect("pressed", lambda _g, x, y: show(x, y))
    widget.add_controller(hold)
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _c, code, _n, _s: code == Gdk.KEY_Menu and (show(20, 20) or True))
    widget.add_controller(keys)


class Item(GObject.Object):
    __gtype_name__ = "MxItem"

    def __init__(self, row):
        super().__init__()
        self.row = row


class Rows:
    """Общее для сетки и списка: модель, фабрика, переработка строк."""

    def __init__(self, make, bind):
        self.store = Gio.ListStore(item_type=Item)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, cell: cell.set_child(make()))
        factory.connect("bind", lambda _f, cell: bind(cell.get_child(), cell.get_item().row, cell.get_position()))
        self.factory = factory

    def fill(self, rows):
        self.store.splice(0, self.store.get_n_items(), [Item(r) for r in rows])

    def rows(self):
        return [self.store.get_item(i).row for i in range(self.store.get_n_items())]


class Grid(Rows):
    def __init__(self, make, bind, activate, columns=12):
        super().__init__(make, bind)
        self.view = Gtk.GridView(model=Gtk.NoSelection(model=self.store), factory=self.factory, max_columns=columns,
                                 min_columns=2, single_click_activate=True, css_classes=["mx-grid"])
        self.view.connect("activate", lambda _v, i: activate(self.store.get_item(i).row, i))


class List(Rows):
    def __init__(self, make, bind, activate, single=False):
        super().__init__(make, bind)
        self.view = Gtk.ListView(model=Gtk.NoSelection(model=self.store), factory=self.factory,
                                 single_click_activate=single, css_classes=["mx-list"])
        self.view.connect("activate", lambda _v, i: activate(self.store.get_item(i).row, i))


class Card(Gtk.Box):
    """Обложка, название, подпись. При наведении приподнимается и показывает «играть»."""
    __gtype_name__ = "MxCard"

    def __init__(self, app, width=150, ratio=1.0, icon="mx-music-symbolic", contain=False, menu=None, center=False,
                 radius=12, play=True, fixed=False, peek=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7, css_classes=["mx-card"])
        self.set_size_request(width, -1)
        self.cover = Cover(app.images, int(width / ratio) if fixed else 0, ratio=ratio, icon=icon, contain=contain, radius=radius)
        align = .5 if center else 0
        self.title = label("", "mx-title", cut=True, xalign=align)
        self.note = label("", "mx-note", cut=True, xalign=align)
        if fixed:
            self.title.set_max_width_chars(1)
            self.note.set_max_width_chars(1)
        self.append(self.cover)
        self.append(box(self.title, self.note, vertical=True, spacing=1))
        self.row, self.app, self.peek = None, app, peek
        if play:
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", lambda *_a: self._hover(True))
            motion.connect("leave", lambda *_a: self._hover(False))
            self.add_controller(motion)
        if menu:
            context(self, lambda: self.row is not None and menu(self.row))

    def _hover(self, on):
        self.cover.hover = on
        self.cover.queue_draw()
        if self.peek and self.app.window:
            (self.app.window.preview.enter if on else self.app.window.preview.leave)(self)

    def put(self, row, image, title, note="", progress=0.0, badge="", corner="", name=None):
        self.row = row
        self.cover.hover = False
        self.cover.show_image(image or "", name if name is not None else title, progress, badge, corner)
        self.title.set_label(title or "")
        self.title.set_tooltip_text(title or "")
        self.note.set_label(note or "")
        self.note.set_visible(bool(note))


def shelf(cards, spacing=18):
    """Горизонтальная полка карточек с прокруткой."""
    row = box(*cards, spacing=spacing, margin_top=6, margin_bottom=12, margin_start=4, margin_end=4, halign=Gtk.Align.START)
    view = Gtk.ScrolledWindow(child=row, vscrollbar_policy=Gtk.PolicyType.NEVER, overflow=Gtk.Overflow.VISIBLE,
                              hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
    wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.HORIZONTAL)
    view.add_controller(wheel)

    def move(step):
        a = view.get_hadjustment()
        goal = max(0, min(a.get_upper() - a.get_page_size(), a.get_value() + step * a.get_page_size() * .8))
        move.anim = Adw.TimedAnimation.new(view, a.get_value(), goal, 350, Adw.PropertyAnimationTarget.new(a, "value"))
        move.anim.play()
    view.move = move
    return view


def section(title, content, action=None, note="", menu=None):
    head = box(label(title, "mx-h2"), label(note, "mx-note", valign=Gtk.Align.END, margin_bottom=2), spacing=10)
    tail = box(spacing=2, hexpand=True, halign=Gtk.Align.END)
    if action:
        button = Gtk.Button(label=action[0], css_classes=["flat", "mx-more"])
        button.connect("clicked", lambda *_a: action[1]())
        tail.append(button)
    if hasattr(content, "move"):
        arrows = [icon_button("go-previous-symbolic", _("Назад"), lambda: content.move(-1), ["circular"]),
                  icon_button("go-next-symbolic", _("Дальше"), lambda: content.move(1), ["circular"])]
        for b in arrows:
            tail.append(b)

        def refresh(a, *_x):
            for b in arrows:
                b.set_visible(a.get_upper() > a.get_page_size() + 4)
        content.get_hadjustment().connect("changed", refresh)
    if menu:
        more = icon_button("view-more-symbolic", f"{title}: {_('действия')}", None, ["circular", "mx-partmenu"])
        more.connect("clicked", lambda b: menu_popover(b, menu()))
        tail.append(more)
        context(head, menu)
    head.append(tail)
    return box(head, content, vertical=True, spacing=6, margin_top=18)


class TrackRow(Gtk.Box):
    """Строка песни: номер или обложка, название, исполнитель, альбом, время."""
    __gtype_name__ = "MxTrackRow"

    def __init__(self, app, cover=True, album=True, menu=None):
        super().__init__(spacing=12, css_classes=["mx-track"])
        self.app, self.row, self.index = app, None, 0
        self.number = label("", "mx-note", "numeric", xalign=.5, width_chars=3)
        self.playing = Gtk.Image(icon_name="mx-visual-symbolic", css_classes=["accent"], visible=False, width_request=30)
        self.append(self.number)
        self.append(self.playing)
        self.cover = Cover(app.images, size=40, radius=7) if cover else None
        if cover:
            self.cover.set_valign(Gtk.Align.CENTER)
            self.append(self.cover)
        self.title = label("", "mx-title", cut=True)
        self.artist = label("", "mx-note", cut=True)
        names = box(self.title, self.artist, vertical=True, hexpand=True, valign=Gtk.Align.CENTER)
        self.append(names)
        self.album = label("", "mx-note", cut=True, width_chars=24) if album else None
        if album:
            names.set_size_request(120, -1)
            self.album.set_max_width_chars(24)
            self.append(self.album)
        self.heart = icon_button("mx-heart-symbolic", _("В любимые"), self._love, ["circular", "mx-heart"])
        self.append(self.heart)
        self.time = label("", "mx-note", "numeric", xalign=1, width_chars=6)
        self.append(self.time)
        if menu:
            self.menu = lambda: menu(self.row, self.index)
            self.append(icon_button("view-more-symbolic", _("Действия"),
                                    lambda: menu_popover(self.get_last_child(), self.menu()), ["circular"]))
            context(self, lambda: self.row is not None and self.menu())

    def put(self, row, index, number=None):
        self.row, self.index = row, index
        self.number.set_label(str(number if number is not None else index + 1))
        if self.cover:
            self.cover.show_image(row["cover"] or "", row["album"] or row["title"])
        self.title.set_label(row["title"] or "")
        self.artist.set_label(row["artist"] or _("Неизвестный исполнитель"))
        if self.album:
            self.album.set_label(row["album"] or "")
        self.time.set_label(clock(row["duration"]))
        self._heart(self.app.db.value("SELECT fav FROM tracks WHERE path=?", row["path"]))
        self.mark()

    def _heart(self, on):
        self.heart.set_icon_name("mx-heart-filled-symbolic" if on else "mx-heart-symbolic")
        (self.heart.add_css_class if on else self.heart.remove_css_class)("on")

    def _love(self):
        self._heart(self.app.love_track(self.row["path"]))

    def mark(self):
        current = self.app.player.current
        on = bool(current and self.row is not None and current.uri == self.row["path"])
        self.playing.set_visible(on)
        self.number.set_visible(not on)
        (self.add_css_class if on else self.remove_css_class)("on")


class Chips(Gtk.Box):
    """Ряд взаимоисключающих кнопок."""
    __gtype_name__ = "MxChips"

    def __init__(self, options, chosen, action):
        super().__init__(spacing=6, css_classes=["mx-chips"])
        self.buttons, first = {}, None
        for ident, text in options:
            button = Gtk.ToggleButton(label=text, css_classes=["mx-chip"], active=ident == chosen)
            if first:
                button.set_group(first)
            first = first or button
            button.connect("toggled", lambda b, i=ident: b.get_active() and action(i))
            self.buttons[ident] = button
            self.append(button)

    def choose(self, ident):
        if ident in self.buttons:
            self.buttons[ident].set_active(True)


def wide_chips(options, chosen, action):
    chips = Chips(options, chosen, action)
    view = Gtk.ScrolledWindow(child=chips, vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                              hscrollbar_policy=Gtk.PolicyType.EXTERNAL, hexpand=True)
    view.chips = chips
    return view


class Page(Adw.NavigationPage):
    """Раздел или вложенная страница с заголовком."""

    def __init__(self, app, title, tag=None, bar=None):
        super().__init__(title=title or " ")
        if tag:
            self.set_tag(tag)
        self.app = app
        self.header = Adw.HeaderBar(css_classes=["flat"], show_title=bool(bar), title_widget=bar)
        self.view = Adw.ToolbarView(top_bar_style=Adw.ToolbarStyle.FLAT)
        self.view.add_top_bar(self.header)
        self.set_child(self.view)

    def put(self, child):
        self.view.set_content(child)
