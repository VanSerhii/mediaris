"""Кинозал Lampac: темы, разделы главной страницы, жанры и страны, окно «Настроить»."""
from gi.repository import Adw, Gdk, GLib, Gtk

from . import clips, consent, torrents
from .art import Canvas, fade, point, rect, rgba, rounded, stop
from .base import _
from .ui import box, icon_button

THEMES = {  # тема: (название, три цвета, тёмный ли зал)
    "app": ("Как в программе", None, False),
    "night": ("Полночь", ((.36, .47, .98), (.12, .16, .42), (.22, .3, .7)), True),
    "velvet": ("Бархат", ((.88, .2, .32), (.42, .05, .16), (.72, .16, .3)), True),
    "gold": ("Золото", ((.92, .69, .27), (.4, .26, .08), (.7, .46, .16)), True),
    "neon": ("Неон", ((.68, .33, 1.0), (.0, .72, .95), (1.0, .24, .68)), False),
    "emerald": ("Изумруд", ((.13, .74, .52), (.05, .4, .42), (.32, .66, .28)), False),
    "ocean": ("Океан", ((.14, .62, .96), (.06, .28, .7), (.1, .74, .78)), False)}
SECTIONS = {"going": "Продолжить просмотр", "later": "Буду смотреть", "films": "Первая десятка фильмов", "libs": "Разделы", "shows": "Первая десятка сериалов", "fresh": "Свежие премьеры", "tiles": "Жанры и страны",
            "week": "Неделя в кино", "best": "Лучшие фильмы всех времён"}
FIRST = {"ru": ("RU", "SU", "US"), "uk": ("UA", "PL", "US"), "pl": ("PL", "US", "GB"), "de": ("DE", "US", "FR"), "es": ("ES", "US", "FR"), "fr": ("FR", "US", "IT"), "it": ("IT", "US", "FR"), "pt": ("US", "ES", "FR"), "tr": ("TR", "US", "KR")}
SIZES = [(130, "Мельче"), (150, "Обычные"), (185, "Крупнее"), (225, "Очень крупные")]


def dress(app, page, colors=None):
    """Надеть на страницу тему кинозала. colors - цвета самого фильма: их берёт тема «Как в программе»."""
    _n, own, deep = THEMES.get(app.settings["hall_theme"], THEMES["app"])
    app.window.tint(own or colors, bool(own), page)
    for name, on in (("mx-hall", True), ("mx-deep", deep)):
        (page.add_css_class if on else page.remove_css_class)(name)


def tiles(app, server):
    """Какие жанры и страны показывать: выбранные человеком, а пока он не выбирал - все жанры и несколько стран."""
    from . import base
    every, mine = server.genres(), app.settings["hall_tiles"]
    if mine == ["*"]:
        near = {f"country:{c}" for c in FIRST.get(base.language, ("US", "GB", "FR"))}
        return [g for g in every if g["id"].startswith("genre:") or g["id"] in near]
    return [g for g in every if g["id"] in mine]


def order(app):
    """Разделы по порядку: сохранённый, а новые встают на свои места в конце."""
    s = app.settings
    known = list(SECTIONS) + [f"row:{r}" for r in s["hall_rows"]]
    saved = [n for n in s["hall_order"] if n in known]
    if saved and "later" not in saved:  # появился позже остальных: ему место сразу после начатого
        saved.insert(saved.index("going") + 1 if "going" in saved else 0, "later")
    out = saved or [n for n in SECTIONS]
    return out + [n for n in known if n not in out]


def name_of(ident, server):
    if ident.startswith("row:"):
        kind = ident[4:]
        found = next((g for g in server.genres() if g["id"] == kind.replace(":tv", "")), None)
        if found and kind.startswith("country:") and kind.endswith(":tv"):
            from .lampac import COUNTRIES
            return _(COUNTRIES[kind[8:-3]][2])
        return (f"{found.title}: {_('сериалы')}" if kind.endswith(":tv") else found.title) if found else ident
    return _(SECTIONS[ident])


class Swatch(Canvas):
    """Маленький кинозал в цветах темы."""
    __gtype_name__ = "MxHallSwatch"

    def __init__(self, name):
        super().__init__(148, 92, can_target=False)
        self.theme = name

    def draw(self, paint, w, h):
        _n, colors, deep = THEMES[self.theme]
        a, b, c = (rgba(x) for x in colors or ((.61, .42, 1), (.2, .3, .5), (1, .36, .5)))
        snap, black, white = paint.snap, rgba("#08080d"), rgba("#ffffff")
        snap.push_rounded_clip(rounded(0, 0, w, h, 14))
        snap.append_color(rgba("#0b0b12" if deep else "#1b1b27"), rect(0, 0, w, h))
        paint.glow(w * .1, 0, w * .7, fade(a, .75))
        paint.glow(w, h * .2, w * .6, fade(c, .6))
        paint.glow(w * .6, h * 1.1, w * .6, fade(b, .9))
        snap.append_linear_gradient(rect(8, 8, w - 16, h * .46), point(8, 0), point(w - 8, 0), [stop(0, fade(black, .85)), stop(1, fade(a, .75))])
        paint.box(16, h * .24, 38, 6, white, 3)
        paint.box(16, h * .36, 24, 8, a, 4)
        for i in range(5):
            paint.box(8 + i * (w - 12) / 5, h * .62, (w - 12) / 5 - 5, h * .3, fade((a, b, c)[i % 3], .9), 4)
        snap.pop()
        paint.frame(0, 0, w, h, fade(self.ink, .2), 14)


class HallDialog(Adw.PreferencesDialog):
    """Всё, что можно настроить в разделе Lampac: вид, разделы страницы, жанры и страны, трейлеры и источники."""

    def __init__(self, app, tab=""):
        w = app.window
        super().__init__(title=_("Настройка Lampac"), content_width=w.fitted(720, True), content_height=w.fitted(760), search_enabled=False)
        self.app, self.s = app, app.settings
        from .client import chosen
        self.server = chosen(app)
        self.pages = {}
        for name, title, icon, build in (("look", _("Вид"), "applications-graphics-symbolic", self._look), ("parts", _("Разделы"), "view-list-symbolic", self._parts),
                                         ("tiles", _("Жанры"), "mx-film-symbolic", self._tiles), ("play", _("Видео"), "media-playback-start-symbolic", self._play)):
            page = self.pages[name] = Adw.PreferencesPage(title=title, icon_name=icon, name=name)
            build(page)
            self.add(page)
        if tab:
            self.set_visible_page_name(tab)
        self.connect("closed", lambda *_a: None)

    # ---- заготовки --------------------------------------------------------------------
    def put(self, name, value):
        self.s.put(name, value)  # страницы перерисует окно: оно узнаёт о каждой настройке

    def _switch(self, name, title, text=""):
        row = Adw.SwitchRow(title=title, subtitle=text, active=self.s[name])
        row.connect("notify::active", lambda r, _p: self.put(name, r.get_active()))
        return row

    def _combo(self, name, title, options, text=""):
        row = Adw.ComboRow(title=title, subtitle=text, model=Gtk.StringList.new([t for _v, t in options]))
        row.set_selected(next((i for i, (v, _t) in enumerate(options) if v == self.s[name]), 0))
        row.connect("notify::selected", lambda r, _p: self.put(name, options[r.get_selected()][0]))
        return row

    def _choice(self, name, options):
        """Выбор строками: длинные подписи видны целиком. Что после двоеточия - второй строкой."""
        rows, first = [], None
        for value, text in options:
            title, _colon, more = text.partition(":")
            more = more.strip()
            mark = Gtk.CheckButton(valign=Gtk.Align.CENTER, active=value == self.s[name], group=first)
            first = first or mark
            mark.connect("toggled", lambda m, v=value: m.get_active() and self.put(name, v))
            row = Adw.ActionRow(title=title.strip(), subtitle=more[:1].upper() + more[1:], activatable_widget=mark)
            row.add_prefix(mark)
            rows.append(row)
        return rows

    def _shy(self):
        """Aladin убран из выбора: у многих он не открывается. Кому нужен - вернёт."""
        row = Adw.SwitchRow(title=_("Показывать Aladin"), subtitle=_("Выключен: этот источник часто не открывается"), active="aladin" not in self.s["lampac_hidden"])
        row.connect("notify::active", lambda r, _p: self.put("lampac_hidden", [n for n in self.s["lampac_hidden"] if n != "aladin"] + ([] if r.get_active() else ["aladin"])))
        return row

    @staticmethod
    def _group(page, title, rows, text=""):
        g = Adw.PreferencesGroup(title=title, description=text)
        for r in rows:
            g.add(r)
        page.add(g)
        return g

    # ---- вид --------------------------------------------------------------------------
    def _look(self, page):
        wall, first = Adw.WrapBox(child_spacing=12, line_spacing=12), None
        for name, (title, _c, _d) in THEMES.items():
            b = Gtk.ToggleButton(child=box(Swatch(name), Gtk.Label(label=_(title), css_classes=["mx-title"]), vertical=True, spacing=6), css_classes=["flat", "mx-hallpick"], group=first, active=self.s["hall_theme"] == name)
            first = first or b
            b.connect("toggled", lambda w, name=name: w.get_active() and self.put("hall_theme", name))
            wall.append(b)
        self._group(page, _("Тема"), [wall])
        self._group(page, _("Афиша"), [self._combo("hall_hero", _("Размер"), [("big", _("Во весь экран")), ("medium", _("Поменьше")), ("off", _("Не показывать"))])])
        self._group(page, _("Карточки"), [self._combo("hall_cards", _("Размер"), [(v, _(t)) for v, t in SIZES]),
                                          self._combo("hall_round", _("Углы"), [(4, _("Прямые")), (12, _("Скруглённые")), (22, _("Круглые"))]),
                                          self._switch("hall_names", _("Подписи под карточками")), self._switch("hall_digits", _("Большие цифры в десятках"))])

    # ---- разделы ----------------------------------------------------------------------
    def _parts(self, page):
        self.rows, self.parts = [], Adw.PreferencesGroup(title=_("Что на странице"), description=_("Перетащите строку или нажимайте стрелки"))
        again = Gtk.Button(label=_("Вернуть как было"), css_classes=["flat"], valign=Gtk.Align.CENTER)
        again.connect("clicked", lambda *_a: ([self.s.put(n, []) for n in ("hall_order", "hall_hidden", "hall_rows")], redraw(self.app), self._fill_parts()))
        self.parts.set_header_suffix(again)
        page.add(self.parts)
        self._fill_parts()

    def _fill_parts(self):
        for r in self.rows:
            self.parts.remove(r)
        self.rows, names = [], order(self.app)
        for i, name in enumerate(names):
            if not self.server and name.startswith("row:"):
                continue
            row = Adw.ActionRow(title=name_of(name, self.server))
            row.add_prefix(Gtk.Image(icon_name="list-drag-handle-symbolic", css_classes=["dim-label"]))
            row.add_suffix(icon_button("go-up-symbolic", _("Поднять выше"), lambda i=i: self._move(i, i - 1), ["circular"], sensitive=i > 0))
            row.add_suffix(icon_button("go-down-symbolic", _("Опустить ниже"), lambda i=i: self._move(i, i + 1), ["circular"], sensitive=i + 1 < len(names)))
            if name.startswith("row:"):
                row.add_suffix(icon_button("user-trash-symbolic", _("Убрать полку"), lambda name=name: self._remove(name), ["circular"]))
            else:
                show = Gtk.Switch(active=name not in self.s["hall_hidden"], valign=Gtk.Align.CENTER, margin_start=8, tooltip_text=_("Показывать"))
                show.connect("notify::active", lambda w, _p, n=name: self.put("hall_hidden", [x for x in self.s["hall_hidden"] if x != n] + ([] if w.get_active() else [n])))
                row.add_suffix(show)
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect("prepare", lambda _d, _x, _y, n=name: Gdk.ContentProvider.new_for_value(n))
            row.add_controller(drag)
            target = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
            target.connect("drop", lambda _t, what, _x, _y, i=i: what in order(self.app) and (self._move(order(self.app).index(what), i) or True))
            row.add_controller(target)
            self.parts.add(row)
            self.rows.append(row)
        if self.server:
            more = Adw.ButtonRow(title=_("Добавить полку"), start_icon_name="list-add-symbolic")
            more.connect("activated", lambda *_a: self.push_subpage(self._shelves()))
            self.parts.add(more)
            self.rows.append(more)

    def _move(self, old, new):
        names = order(self.app)
        if old != new and 0 <= new < len(names):
            names.insert(new, names.pop(old))
            self.put("hall_order", names)
            GLib.idle_add(lambda: self._fill_parts() and False)

    def _remove(self, name):
        self.s.put("hall_order", [n for n in order(self.app) if n != name])
        self.put("hall_rows", [r for r in self.s["hall_rows"] if f"row:{r}" != name])
        GLib.idle_add(lambda: self._fill_parts() and False)

    def _shelves(self):
        """Какую полку добавить: любой жанр или страна, фильмы или сериалы."""
        from .lampac import GENRES
        page = Adw.PreferencesPage()
        for title, start in ((_("Страны"), "country:"), (_("Жанры"), "genre:")):
            rows = []
            for g in self.server.genres():
                if not g["id"].startswith(start):
                    continue
                for tail in ("", ":tv"):
                    ident = g["id"] + tail
                    if ident in self.s["hall_rows"] or tail and start == "genre:" and not GENRES[g["id"][6:]][2]:
                        continue
                    row = Adw.ActionRow(title=name_of("row:" + ident, self.server), activatable=True)
                    row.add_suffix(Gtk.Image(icon_name="list-add-symbolic"))
                    row.connect("activated", lambda _r, ident=ident: self._add(ident))
                    rows.append(row)
            self._group(page, title, rows)
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        return Adw.NavigationPage(child=view, title=_("Добавить полку"))

    def _add(self, ident):
        names = order(self.app)
        self.s.put("hall_rows", [*self.s["hall_rows"], ident])
        spot = 1 if names and names[0] == "going" else 0
        self.put("hall_order", names[:spot] + [f"row:{ident}"] + names[spot:])
        self.pop_subpage()
        self._fill_parts()
        self.app.toast(_("Полка добавлена, она вверху страницы"))

    # ---- жанры и страны -----------------------------------------------------------------
    def _tiles(self, page):
        if not self.server:
            return self._group(page, "", [Adw.ActionRow(title=_("Сервер не подключён"))])
        on = {g["id"] for g in tiles(self.app, self.server)}

        def flip(row, _p, ident):
            now = {g["id"] for g in tiles(self.app, self.server)}
            (now.add if row.get_active() else now.discard)(ident)
            self.put("hall_tiles", [g["id"] for g in self.server.genres() if g["id"] in now])
        for title, start, text in ((_("Страны"), "country:", _("Внутри каждой есть и фильмы, и сериалы")), (_("Жанры"), "genre:", "")):
            rows = []
            for g in self.server.genres():
                if g["id"].startswith(start):
                    row = Adw.SwitchRow(title=g.title, active=g["id"] in on)
                    row.connect("notify::active", flip, g["id"])
                    rows.append(row)
            self._group(page, title, rows, text)

    # ---- видео ----------------------------------------------------------------------------
    def _play(self, page):
        orders = [(["film", "vk", "rutube"], _("Кадры из фильма: на всю ширину, как Jellyfin. Нет фильма - пойдёт трейлер")), (["vk", "rutube"], _("VK Видео: на всю ширину, как Jellyfin")), (["rutube", "vk"], _("Rutube: на всю ширину, как Jellyfin")),
                  (["yt", "vk", "rutube"], _("YouTube, как в Lampa: слова рядом с видео")), ([], _("Без видео: только картинки"))]
        self._group(page, _("Видео на афише"), [self._switch("trailers", _("Включать видео")), self._switch("trailer_sound", _("Со звуком"))], _("Кадры берутся из самого фильма на вашем сервере Lampac, без звука. Трейлеры на VK Видео и Rutube программа ищет по названию и изредка может ошибиться."))
        self._group(page, _("Откуда брать"), self._choice("hero_from", orders))
        self._group(page, _("Источники фильмов"), [self._combo("lampac_first", _("Первым предлагать"), [("vkmovie", clips.NAMES["vk"]), ("rutubemovie", clips.NAMES["rutube"]), ("", _("Лучшее качество и озвучку"))], _("Если фильм там есть")),
                                                   self._shy(),
                                                   self._switch("lampac_scout", _("Сразу искать, где смотреть"), _("На странице фильма сервер сам проверит источники и раздачи"))])
        self._group(page, _("Торренты"), [torrents.row(self.app, lambda: self.app.window)], consent.short())


def redraw(app):
    """Показать новое оформление на всех открытых страницах Lampac."""
    from .watch import Scout
    Scout.known.clear()
    for page in list(watchers):
        page()


watchers = []
