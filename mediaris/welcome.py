"""Знакомство: несколько страниц при первом запуске. Всё, что тут выбирают, сразу видно в программе за окном."""
from gi.repository import Adw, Gdk, GLib, Gtk

from . import base, speech
from .base import _, plural
from .carry import bring, section_names
from .scene import Scene, Steps
from .themes import Themes
from .ui import box, clear, label, pill, scrolled


class Welcome(Adw.Dialog):
    __gtype_name__ = "MxWelcome"

    def __init__(self, app):
        window = app.window
        super().__init__(title=_("Знакомство"), content_width=window.fitted(1040, True), content_height=window.fitted(720), css_classes=["mx-welcome"])
        self.app, self.pages, self.at, self.wide = app, [], 0, None
        self.set_follows_content_size(False)
        self.scene = Scene(app)
        self.deck = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=420, hexpand=True, vexpand=True)
        self.back = pill(_("Назад"), lambda: self.turn(-1), "flat")
        self.next = pill(_("Дальше"), lambda: self.turn(1), "suggested-action")
        makers = (self._hello, self._sections, self._files, self._online, self._look, self._done)
        self.dots = Steps(self.scene, len(makers), lambda i: self.turn(i - self.at))
        foot = Gtk.CenterBox(start_widget=self.back, center_widget=self.dots, end_widget=self.next, margin_start=24, margin_end=24, margin_top=6, margin_bottom=20)
        view = Adw.ToolbarView(content=self.deck, extend_content_to_top_edge=False)
        view.add_top_bar(Adw.HeaderBar(show_title=False, css_classes=["flat"]))
        view.add_bottom_bar(foot)
        stage = Gtk.Overlay(child=self.scene)
        stage.add_overlay(view)
        self.set_child(stage)
        for make in makers:
            inner = Adw.Clamp(child=make(), maximum_size=520, margin_start=22, margin_end=22, margin_bottom=8)
            page = scrolled(inner, hexpand=True)
            page.clamp = inner
            self.pages.append(page)
            self.deck.add_child(page)
        self.scene.sized = self._fit
        self.fits = 0
        self.connect("map", lambda *_a: self._watch(True))
        self.connect("unmap", lambda *_a: self._watch(False))
        swipe = Gtk.GestureSwipe(touch_only=True, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        swipe.connect("swipe", lambda _g, vx, vy: abs(vx) > 350 and abs(vx) > abs(vy) * 1.6 and (vx < 0 and self.at < len(self.pages) - 1 or vx > 0) and self.turn(1 if vx < 0 else -1))
        self.add_controller(swipe)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.connect("closed", lambda *_a: app.settings.put("met", 1))
        app.settings.watchers.append(self._changed)
        self.connect("closed", lambda *_a: self._changed in app.settings.watchers and app.settings.watchers.remove(self._changed))
        self._turned(0)
        self._fit(self.get_content_width(), self.get_content_height())

    def _watch(self, on):
        """Пока окно открыто, раз в секунду сверяем числа: медиатека могла пополниться."""
        if self.fits:
            GLib.source_remove(self.fits)
            self.fits = 0
        if on:
            self.fits = GLib.timeout_add(1000, lambda: (self.scene.count(), True)[-1])

    def _fit(self, w=0, h=0):
        """Картина слева, а в узком окне сверху; страница встаёт на оставшееся место."""
        w, h = w or self.scene.get_width(), h or self.scene.get_height()
        if w < 2 or (w, h) == self.wide:
            return
        self.wide = w, h
        self._turned(self.at)
        self.dots.set_visible(w >= 520)
        for i, page in enumerate(self.pages):
            x, y, r = self.scene.spot(i, w, h)
            if i == 0:
                page.set_margin_top(int(y + r * 1.06 - 46))
                page.set_margin_start(0)
            else:
                page.set_margin_start(int(w * .47) if w >= 760 else 0)
                page.set_margin_top(0 if w >= 760 else 218)
            page.clamp.set_valign(Gtk.Align.CENTER if i and w >= 760 else Gtk.Align.START)

    def _key(self, _c, value, _code, _state):
        step = {Gdk.KEY_Page_Down: 1, Gdk.KEY_Page_Up: -1}.get(value)
        if step and 0 <= self.at + step < len(self.pages):
            self.turn(step)
            return True
        return False

    def _turned(self, i):
        self.at = i
        self.back.set_opacity(1 if i else 0)
        self.back.set_sensitive(i > 0)
        self.next.set_label((_("Начать пользоваться") if self.wide and self.wide[0] >= 520 else _("Готово")) if i == len(self.pages) - 1 else _("Начать") if not i else _("Дальше"))

    def turn(self, step):
        goal = self.at + step
        if goal >= len(self.pages):
            return self.close()
        if goal >= 0 and step:
            if goal == len(self.pages) - 1:
                self._sum()
            self.deck.set_visible_child(self.pages[goal])
            self.scene.go(goal)
            self._turned(goal)

    def _changed(self, name, _value):
        self.scene.changed()
        if name in ("nav_hidden", *base.SWITCHES.values()):
            self._folders()
            self._links()
        elif name.endswith("_dirs"):
            self._folders()

    @staticmethod
    def _head(title, text):
        out = box(vertical=True, spacing=8, margin_top=6, margin_bottom=18)
        out.append(label(title, "mx-huge", wrap=True))
        out.append(label(text, "mx-lead", wrap=True, margin_bottom=12))
        return out

    def _hello(self):
        body = box(vertical=True, spacing=10)
        body.append(label(_("Здравствуйте! Это Mediaris"), "mx-huge", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER))
        body.append(label(_("Музыка, фильмы, телевидение, радио, подкасты и книги в одной программе. Настроим её под вас, это минута."), "mx-lead", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER))
        have = pill(_("У меня есть файл с настройками"), lambda: (self.close(), bring(self.app)), "mx-frost", icon="document-open-symbolic")
        have.set_halign(Gtk.Align.CENTER)
        have.set_margin_top(8)
        body.append(have)
        return body

    def _sections(self):
        """Плитки разделов: лишнее выключают одним нажатием."""
        body = self._head(_("Что вам нужно?"), _("Нажмите на лишнее, и оно исчезнет из программы. Вернуть можно в любой момент."))
        s, names = self.app.settings, section_names()
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=2, max_children_per_line=3, homogeneous=True, column_spacing=10, row_spacing=10)
        for name in self.scene.all:
            title, icon = names[name]
            face = box(Gtk.Image(icon_name=icon, pixel_size=28, css_classes=["mx-pick-" + name]), label(title, "mx-title", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER), vertical=True, spacing=8, margin_top=14, margin_bottom=14, valign=Gtk.Align.CENTER)
            tile = Gtk.ToggleButton(active=base.shows(s, name), css_classes=["mx-picktile"])
            tile.set_child(face)
            tile.connect("toggled", lambda b, n=name: base.show_section(s, n, b.get_active()))
            flow.append(Gtk.FlowBoxChild(child=tile, focusable=False))
        body.append(flow)
        return body

    def _files(self):
        body = self._head(_("Где лежат ваши файлы"), _("Программа следит за этими папками и сама подхватывает новое."))
        self.dirs = Adw.PreferencesGroup()
        self.dir_rows = []
        body.append(self.dirs)
        self._folders()
        return body

    def _folders(self):
        s, w = self.app.settings, self.app.window
        for row in self.dir_rows:
            self.dirs.remove(row)
        self.dir_rows = []
        for name, key, title, icon in (("music", "music_dirs", _("Музыка"), "mx-music-symbolic"), ("video", "video_dirs", _("Видео"), "mx-film-symbolic"), ("books", "book_dirs", _("Аудиокниги"), "mx-book-symbolic")):
            if not base.shows(s, name):
                continue
            row = Adw.ActionRow(title=title, subtitle="\n".join(p.replace(base.HOME, "~").replace("&", "&amp;").replace("<", "&lt;") for p in s[key]) or _("Папка не выбрана"))
            row.add_prefix(Gtk.Image(icon_name=icon))
            add = Gtk.Button(label=_("Добавить") if s[key] else _("Выбрать"), valign=Gtk.Align.CENTER)
            add.connect("clicked", lambda _b, k=key: w.add_folder(k))
            row.add_suffix(add)
            self.dirs.add(row)
            self.dir_rows.append(row)
        if not self.dir_rows:
            row = Adw.ActionRow(title=_("Разделы с файлами выключены"), css_classes=["dim-label"])
            self.dirs.add(row)
            self.dir_rows.append(row)

    def _online(self):
        body = self._head(_("ТВ и домашние серверы"), _("Если они у вас есть. Можно пропустить и подключить потом."))
        self.links = box(vertical=True, spacing=14)
        body.append(self.links)
        self._links()
        return body

    def _links(self):
        s, w = self.app.settings, self.app.window
        clear(self.links)
        group = Adw.PreferencesGroup()
        rows = []
        if base.shows(s, "tv"):
            rows.append((_("Список каналов"), _("Ссылка или файл M3U от вашего оператора, либо вход Xtream"), "mx-tv-symbolic", w.edit_source))
        if base.shows(s, "net"):
            rows.append((_("Домашний сервер"), "Plex, Jellyfin, Emby" + (", Lampac" if base.lampa() else ""), "mx-network-symbolic", w.connect_server))
        for title, text, icon, action in rows:
            row = Adw.ActionRow(title=title, subtitle=text, activatable=True)
            row.add_prefix(Gtk.Image(icon_name=icon))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", lambda _r, a=action: a())
            group.add(row)
        if not rows:
            group.add(Adw.ActionRow(title=_("Разделы ТВ и сети выключены"), css_classes=["dim-label"]))
        self.links.append(group)
        from .consent import short
        self.links.append(label(short(), "mx-note", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER))

    def _look(self):
        s, app = self.app.settings, self.app
        body = self._head(_("Как вам удобно"), _("Тему потом можно сменить в главном меню внизу боковой панели."))
        themes = Themes(app, 64)
        themes.set_halign(Gtk.Align.CENTER)
        body.append(themes)
        group = Adw.PreferencesGroup(margin_top=20)
        for name, title, text in (*([("voice_on", _("Голосовое управление"), _("Микрофон у строк поиска: «включи джаз», «продолжи книгу»"))] if speech.possible() else []),
                                  ("background", _("Играть, когда окно закрыто"), _("Музыка и радио продолжаются, управление в панели GNOME")),
                                  ("check_updates", _("Проверять обновления раз в день"), _("Программа спрашивает только GitHub"))):
            row = Adw.SwitchRow(title=title, subtitle=text, active=s[name])
            row.connect("notify::active", lambda r, _p, n=name: (s.put(n, r.get_active()), n == "voice_on" and [call() for call in app.watch_voice]))
            group.add(row)
        body.append(group)
        return body

    def _done(self):
        body = self._head(_("Готово"), _("Три вещи, которые пригодятся:"))
        for icon, key, text in (("system-search-symbolic", "Ctrl+K", _("Поиск сразу по всему: файлам, каналам, радио, серверам")), ("mx-home-symbolic", "F10", _("Режим «с дивана»: крупно, на весь экран, со стрелками или пультом")),
                                ("help-about-symbolic", "F1", _("Справка по разделу, который открыт"))):
            words = box(label(key, "mx-title"), label(text, "mx-step", wrap=True), vertical=True, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
            body.append(box(Gtk.Image(icon_name=icon, pixel_size=24, css_classes=["accent"]), words, spacing=16, classes=("mx-frostcard",), margin_bottom=10))
        self.total = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_top=8)
        body.append(self.total)
        self._sum()
        return body

    def _sum(self):
        """Что получилось: только то, что есть на самом деле."""
        while self.total.get_first_child():
            self.total.remove(self.total.get_first_child())
        s, values = self.app.settings, self.scene.values
        out = [plural(sum(base.shows(s, n) for n in self.scene.all), "раздел", "раздела", "разделов")]
        for name, *forms in (("music", "песня", "песни", "песен"), ("video", "видео", "видео", "видео"), ("books", "книга", "книги", "книг"), ("tv", "канал", "канала", "каналов"), ("net", "сервер", "сервера", "серверов")):
            if values[name][1] and base.shows(s, name):
                out.append(plural(values[name][1], *forms))
        for words in out:
            self.total.append(label(words, "mx-frostchip"))
