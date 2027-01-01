"""Окна поверх главного: поиск, звук, настройки, источники ТВ, передачи, плейлисты."""
import os
import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import advise, base, client, consent, outside, room, side, torrents, voice
from .analyze import PRESETS
from .art import Cover, PALETTES, rgba
from .base import AUDIO, LISTS, VIDEO, _, hhmm
from .ui import Chips, box, clear, icon_button, label, pill, scrolled, wide_chips
from .find import Results
from .lexicon import Words
from .pods import SPEEDS, speed_text
from .settings import SettingsDialog, size_text
from .visuals import EqCurve
from .servers import QUALITIES
from .zoom import SIZES

SLEEPS = [(0, "Не выключать"), (15, "15 мин"), (30, "30 мин"), (45, "45 мин"), (60, "1 ч"), (90, "1 ч 30 мин"), (120, "2 ч")]


def dialog(title, child, width=560, height=-1, buttons=()):
    view = Adw.ToolbarView(content=child)
    head = Adw.HeaderBar()
    for button in buttons:
        head.pack_end(button)
    view.add_top_bar(head)
    fitted = Gtk.Application.get_default().window.fitted
    d = Adw.Dialog(title=title, content_width=fitted(width, True), child=view)
    if height > 0:
        d.set_content_height(fitted(height))
    return d


def day_name(stamp):
    delta = (time.mktime(time.localtime(stamp)[:3] + (0,) * 6) - time.mktime(time.localtime()[:3] + (0,) * 6)) / 86400
    near = {-1: _("Вчера"), 0: _("Сегодня"), 1: _("Завтра")}
    return near.get(round(delta), time.strftime("%d.%m", time.localtime(stamp)))


class Dialogs:
    """Примесь к главному окну."""

    # ---- поиск по всему -------------------------------------------------------
    def show_search(self, speak=False):
        """Одно окно на всю программу. speak - сразу слушать."""
        app = self.app
        entry = Gtk.SearchEntry(placeholder_text=_("Песня, альбом, фильм, канал, передача…"), css_classes=["mx-search"], hexpand=True)
        entry.set_search_delay(90)
        d = Adw.Dialog(title=_("Поиск"), content_width=self.fitted(680, True), content_height=self.fitted(640))
        found = Results(app, d.close)
        area, listing = scrolled(found), found.listing
        d.set_child(box(box(voice.beside(app, entry), margin_start=16, margin_end=16, margin_top=16, margin_bottom=8), area, vertical=True))

        def fill(*_a):
            text = entry.get_text().strip()
            if text:
                spoken, raw, entry.spoken = entry.spoken, entry.raw if entry.spoken else text, False
                known = app.helper.understands(raw)
                if spoken and known:  # просьба, а не название - сразу к делу
                    d.close()
                    return self.show_assist(raw, True)
                found.search(text, entry.wish)
                entry.wish = ""
                if known:
                    found.line("starred-symbolic", "", f"{_('Выполнить')}: {raw}", "", "", lambda: self.show_assist(raw))
                if spoken:
                    token = found.token
                    GLib.timeout_add(2600, lambda: token == found.token and app.voice.wanted(True) and app.voice.say(found.summary()) and False)
                return
            found.reset()
            for icon, title, action in (
                    ("audio-input-microphone-symbolic", _("Помощник"), self.show_assist),
                    ("starred-symbolic", _("Что посмотреть вечером?"), self.show_advice),
                    ("media-playlist-shuffle-symbolic", _("Перемешать всю музыку"), lambda: self.play_tracks(app.db.find_tracks(), 0, True)),
                    ("mx-music-symbolic", _("Случайная песня и похожие на неё"), self._surprise),
                    ("folder-open-symbolic", _("Открыть файлы"), self.pick_files),
                    ("network-server-symbolic", _("Открыть ссылку"), self.open_link),
                    ("mx-eq-symbolic", _("Звук и эквалайзер"), self.show_sound),
                    ("emblem-system-symbolic", _("Настройки"), self.show_settings)):
                found.line(icon, "", title, "", "", action)
        entry.connect("search-changed", fill)
        entry.connect("activate", lambda *_a: found.run())
        entry.connect("stop-search", lambda *_a: d.close())
        d.connect("closed", lambda *_a: (found.reset(), app.voice.stop()))
        keys = Gtk.EventControllerKey()

        def key(_c, code, _n, _s):
            if code in (Gdk.KEY_Down, Gdk.KEY_Up):
                row = listing.get_selected_row()
                after = listing.get_row_at_index((row.get_index() if row else -1) + (1 if code == Gdk.KEY_Down else -1))
                if after and hasattr(after, "action"):
                    if row:
                        row.auto = False
                    listing.select_row(after)
                    ok, spot = after.compute_bounds(found)
                    a = area.get_vadjustment()
                    a.clamp_page(spot.get_y() - 30, spot.get_y() + spot.get_height())
                return True
            return False
        keys.connect("key-pressed", key)
        entry.add_controller(keys)
        fill()
        d.present(self)
        entry.grab_focus()
        if speak and entry.mic:
            entry.mic.emit("clicked")

    def show_advice(self, text="", spoken=False):
        """Совет, что посмотреть. text - просьба своими словами."""
        advise.Advice(self.app, text, spoken).present(self)

    def speak(self):
        """Голосом откуда угодно: открыть общий поиск и сразу слушать."""
        if self.get_visible_dialog() is None:
            self.show_assist(listen=True)

    def show_assist(self, text="", spoken=False, listen=False):
        """Помощник: выполняет просьбы и отвечает на вопросы."""
        from .assist import Assistant
        Assistant(self.app, text, spoken, listen).present(self)

    def _surprise(self):
        from .pages import surprise
        surprise(self.app)

    # ---- звук -------------------------------------------------------------------
    def show_sound(self):
        app, s, p = self.app, self.app.settings, self.app.player
        curve = EqCurve(s["eq"])
        curve.active = s["eq_on"]
        user = s["eq_user"]
        power = Gtk.Switch(active=s["eq_on"], valign=Gtk.Align.CENTER, tooltip_text=_("Включить эквалайзер"))
        chips = [None]
        body = box(vertical=True, spacing=14, margin_start=20, margin_end=20, margin_bottom=20, margin_top=6)
        place = box(vertical=True)

        def choose(name):
            gains = user[name[1:]] if name.startswith("+") else PRESETS[name][1]
            s.put("eq_preset", name)
            curve.set_gains(gains)
            p.set_eq(gains)
            if not s["eq_on"]:
                power.set_active(True)
            s.save()

        def options():
            clear(place)
            rows = [(k, _(v[0])) for k, v in PRESETS.items()] + [("+" + n, n) for n in user]
            chips[0] = wide_chips(rows, s["eq_preset"], lambda n: n != s["eq_preset"] and choose(n))
            place.append(chips[0])

        def changed(_c):
            s["eq_preset"] = ""
            for b in chips[0].chips.buttons.values():
                b.set_active(False)
            p.set_eq(curve.gains)
            if not s["eq_on"]:
                power.set_active(True)

        def switch(w, _p):
            curve.active = w.get_active()
            curve.queue_draw()
            s.put("eq_on", w.get_active())

        def keep():
            ask = Adw.AlertDialog(heading=_("Сохранить свою настройку"), body="")
            name = Gtk.Entry(placeholder_text=_("Название"), activates_default=True)
            ask.set_extra_child(name)
            ask.add_response("no", _("Отмена"))
            ask.add_response("yes", _("Сохранить"))
            ask.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
            ask.set_default_response("yes")

            def done(_d, answer):
                text = name.get_text().strip()[:40]
                if answer == "yes" and text:
                    user[text] = list(curve.gains)
                    s["eq_preset"] = "+" + text
                    s.save()
                    options()
            ask.connect("response", done)
            ask.present(self)
        curve.connect("changed", changed)
        power.connect("notify::active", switch)
        options()
        body.append(box(label(_("Эквалайзер"), "mx-h2", hexpand=True),
                        icon_button("document-save-symbolic", _("Сохранить свою настройку"), keep, ["circular"]), power, spacing=8))
        body.append(place)
        body.append(box(curve, classes=["mx-panel"]))
        tiles = box(spacing=10, homogeneous=True)
        for name, icon, title, text in (
            ("voice", "mx-voice-symbolic", _("Чёткий голос"), _("Речь выходит вперёд, гул отступает")),
            ("night", "mx-moon-symbolic", _("Ночной режим"), _("Шёпот слышно, взрывы не будят")),
            ("level_tv", "mx-level-symbolic", _("Ровная громкость"), _("Каналы и радио звучат одинаково громко"))):
            tile = Gtk.ToggleButton(active=s[name], css_classes=["flat", "mx-tile"], child=box(
                Gtk.Image(icon_name=icon, pixel_size=22, halign=Gtk.Align.START), label(title, "mx-title"),
                label(text, "mx-note", wrap=True, max_width_chars=22), vertical=True, spacing=4))
            (tile.add_css_class if s[name] else tile.remove_css_class)("on")
            tile.connect("toggled", lambda b, n=name: (s.put(n, b.get_active()),
                                                       (b.add_css_class if b.get_active() else b.remove_css_class)("on")))
            tiles.append(tile)
        body.append(tiles)
        modes = ["track", "album", "off"]
        gain = Gtk.DropDown(model=Gtk.StringList.new([_("По песне"), _("По альбому"), _("Выключено")]), valign=Gtk.Align.CENTER)
        gain.set_selected(modes.index(s["gain"]) if s["gain"] in modes else 0)
        gain.connect("notify::selected", lambda d, _p: s.put("gain", modes[d.get_selected()]))
        body.append(box(box(label(_("Выравнивание громкости песен"), "mx-title"),
                            label(_("По меткам ReplayGain, если они есть в файлах"), "mx-note", wrap=True), vertical=True, hexpand=True),
                        gain, spacing=12))
        spans = [0, 2, 4, 6, 8, 12]
        melt = Gtk.DropDown(model=Gtk.StringList.new([f"{n} {_('с')}" if n else _("Выключено") for n in spans]), valign=Gtk.Align.CENTER)
        melt.set_selected(spans.index(s["fade"]) if s["fade"] in spans else 0)
        whole = Gtk.CheckButton(label=_("Песни одного альбома подряд не смешивать"), active=s["fade_album"], visible=bool(s["fade"]))
        whole.connect("toggled", lambda b: s.put("fade_album", b.get_active()))
        melt.connect("notify::selected", lambda d, _p: (s.put("fade", spans[d.get_selected()]), whole.set_visible(bool(s["fade"]))))
        body.append(box(box(label(_("Плавный переход между песнями"), "mx-title"),
                            label(_("Одна песня затихает, другая уже звучит. Не работает, когда звук идёт на ресивер без изменений"), "mx-note", wrap=True), whole, vertical=True, hexpand=True),
                        melt, spacing=12))
        body.append(box(label(_("Выключить через"), "mx-title", hexpand=True), self.sleep_button(), spacing=12))
        auralis = GLib.find_program_in_path("auralis")
        if auralis:
            body.append(box(label(_("Объёмный звук и коррекция наушников - в Auralis"), "mx-note", hexpand=True, wrap=True),
                            pill(_("Открыть Auralis"), lambda: Gio.Subprocess.new([auralis], 0)), spacing=12))
        dialog(_("Звук"), scrolled(body), 700, 720).present(self)

    def sleep_button(self):
        drop = Gtk.DropDown(model=Gtk.StringList.new([_(t) for _m, t in SLEEPS]), valign=Gtk.Align.CENTER)
        if self.sleep_at:
            left = (self.sleep_at - time.time()) / 60
            drop.set_selected(next((i for i, (m, _t) in enumerate(SLEEPS) if m >= left), len(SLEEPS) - 1))

        def change(d, _p):
            minutes = SLEEPS[d.get_selected()][0]
            self.sleep_at = time.time() + minutes * 60 if minutes else 0
            self.app.player.mpv["volume"] = self.app.player.loudness
        drop.connect("notify::selected", change)
        return drop

    def bring_podcasts(self):
        from .podpage import pick
        pick(self, False)

    def take_podcasts(self):
        from .podpage import pick
        pick(self, True)

    # ---- файлы и ссылки -----------------------------------------------------------
    def pick_files(self):
        chooser = Gtk.FileDialog(title=_("Открыть файлы"))
        both = Gtk.FileFilter(name=_("Музыка, видео и списки"))
        for suffix in sorted(AUDIO | VIDEO | LISTS):
            both.add_suffix(suffix)
        everything = Gtk.FileFilter(name=_("Все файлы"))
        everything.add_pattern("*")
        store = Gio.ListStore(item_type=Gtk.FileFilter)
        store.append(both)
        store.append(everything)
        chooser.set_filters(store)

        def done(d, result):
            try:
                files = d.open_multiple_finish(result)
            except GLib.Error:
                return
            self.open_files([files.get_item(i) for i in range(files.get_n_items())])
        chooser.open_multiple(self, None, done)

    def pick_subs(self):
        chooser = Gtk.FileDialog(title=_("Файл субтитров"))
        kinds = Gtk.FileFilter(name=_("Субтитры"))
        for suffix in base.SUBS:
            kinds.add_suffix(suffix)
        store = Gio.ListStore(item_type=Gtk.FileFilter)
        store.append(kinds)
        chooser.set_filters(store)

        def done(d, result):
            try:
                self.open_files([d.open_finish(result)])
            except GLib.Error:
                pass
        chooser.open(self, None, done)

    def add_folder(self, name):
        chooser = Gtk.FileDialog(title={"music_dirs": _("Папка с музыкой"), "book_dirs": _("Папка с аудиокнигами")}.get(name, _("Папка с видео")))

        def done(d, result):
            try:
                path = d.select_folder_finish(result).get_path()
            except GLib.Error:
                return
            if path and path not in self.app.settings[name]:
                self.app.settings.put(name, self.app.settings[name] + [path])
                self.app.scan()
        chooser.select_folder(self, None, done)

    def open_link(self):
        entry = Gtk.Entry(placeholder_text="https://…", activates_default=True, input_purpose=Gtk.InputPurpose.URL)
        note = _("Поток, файл или радиостанция.") + " " + _("Ссылка на YouTube откроется в проигрывателе YouTube.")
        ask = Adw.AlertDialog(heading=_("Открыть ссылку"), body=note, extra_child=entry)
        ask.add_response("no", _("Отмена"))
        ask.add_response("yes", _("Открыть"))
        ask.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        ask.set_default_response("yes")

        def paste(board, result):
            try:
                text = (board.read_text_finish(result) or "").strip()
            except GLib.Error:
                return
            if text.startswith(("http://", "https://", "rtsp://", "rtmp://", "udp://")) and "\n" not in text and not entry.get_text():
                entry.set_text(text)
                entry.select_region(0, -1)
        self.get_clipboard().read_text_async(None, paste)

        def done(_d, answer):
            text = entry.get_text().strip()
            if answer == "yes" and "://" in text:
                self.start([self.file_media(text)])
            elif answer == "yes" and text:
                self.app.toast(_("Это не похоже на адрес"))
        ask.connect("response", done)
        ask.present(self)
        entry.grab_focus()

    # ---- плейлисты ------------------------------------------------------------------
    def _ask_name(self, title, text, action):
        entry = Gtk.Entry(text=text, placeholder_text=_("Название"), activates_default=True)
        ask = Adw.AlertDialog(heading=title, extra_child=entry)
        ask.add_response("no", _("Отмена"))
        ask.add_response("yes", _("Сохранить"))
        ask.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        ask.set_default_response("yes")
        ask.connect("response", lambda _d, a: a == "yes" and entry.get_text().strip() and action(entry.get_text().strip()[:80]))
        ask.present(self)
        entry.grab_focus()

    def new_playlist(self, paths=(), name=""):
        def make(text):
            ident = self.app.db.insert("playlists", name=text, created=time.time())
            self.app.db.playlist_set(ident, paths)
            self.fill_playlists()
            self.open_playlist(ident)
        self._ask_name(_("Новый плейлист"), name, make)

    def add_to_playlist(self, ident, paths):
        good = [p for p in paths if base.ext(p) in AUDIO]
        if good:
            self.app.db.playlist_add(ident, good)
            self.app.toast(_("Добавлено в плейлист"))
            self.refresh_page()

    def rename_playlist(self, ident):
        old = self.app.db.value("SELECT name FROM playlists WHERE id=?", ident)

        def rename(text):
            self.app.db.run("UPDATE playlists SET name=? WHERE id=?", text, ident)
            self.fill_playlists()
            self.navs["music"].get_visible_page().set_title(text)
        self._ask_name(_("Переименовать плейлист"), old, rename)

    def delete_playlist(self, ident):
        name = self.app.db.value("SELECT name FROM playlists WHERE id=?", ident)
        rows = self.app.db.all("SELECT path FROM playlist_items WHERE playlist=? ORDER BY pos", ident)
        self.app.db.run("DELETE FROM playlists WHERE id=?", ident)
        self.app.db.run("DELETE FROM playlist_items WHERE playlist=?", ident)
        self.fill_playlists()
        self.navs["music"].pop()

        def back():
            new = self.app.db.insert("playlists", name=name, created=time.time())
            self.app.db.playlist_set(new, [r.path for r in rows])
            self.fill_playlists()
        self.app.toast(f"{_('Удалён плейлист')} «{name}»", _("Вернуть"), back)

    def export_playlist(self, ident):
        name = self.app.db.value("SELECT name FROM playlists WHERE id=?", ident)
        chooser = Gtk.FileDialog(title=_("Сохранить плейлист"), initial_name=f"{name}.m3u8")

        def done(d, result):
            try:
                path = d.save_finish(result).get_path()
                lines = ["#EXTM3U"]
                for r in self.app.db.playlist(ident):
                    lines += [f"#EXTINF:{int(r.duration or 0)},{r.artist} - {r.title}", r.ppath] if r.path else [r.ppath]
                with open(path, "w") as f:
                    f.write("\n".join(lines) + "\n")
                self.app.toast(_("Плейлист сохранён"))
            except GLib.Error:
                pass
            except OSError as error:
                self.app.toast(f"{_('Не получилось сохранить')}: {error.strerror}")
        chooser.save(self, None, done)

    def add_station(self):
        name = Adw.EntryRow(title=_("Название"))
        url = Adw.EntryRow(title=_("Адрес потока"))
        group = Adw.PreferencesGroup(description=_("Станции нет в каталоге? Добавьте её поток вручную."))
        group.add(name)
        group.add(url)
        ask = Adw.AlertDialog(heading=_("Своя станция"), extra_child=group)
        ask.add_response("no", _("Отмена"))
        ask.add_response("yes", _("Добавить"))
        ask.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)

        def done(_d, answer):
            address = url.get_text().strip()
            if answer != "yes" or "://" not in address:
                return
            row = {"uuid": base.key(address), "name": name.get_text().strip() or address, "url": address, "icon": "", "tags": "",
                   "country": "", "codec": "", "bitrate": 0, "votes": 0}
            self.app.remember_station(row)
            self.app.db.run("UPDATE stations SET fav=? WHERE uuid=?", int(time.time()), row["uuid"])
            self.pages["radio"].chips.choose("*fav")
            self.pages["radio"].refresh()
        ask.connect("response", done)
        ask.present(self)

    # ---- телевидение ------------------------------------------------------------------
    def edit_source(self, source=None, url="", name=""):
        kind = source.kind if source else "m3u"
        rows = {"name": Adw.EntryRow(title=_("Название, как вам удобно")), "url": Adw.EntryRow(title=_("Адрес или файл списка M3U")),
                "user": Adw.EntryRow(title=_("Логин")), "pass": Adw.PasswordEntryRow(title=_("Пароль")),
                "epg_url": Adw.EntryRow(title=_("Адрес программы XMLTV, если её нет в списке")),
                "ua": Adw.EntryRow(title=_("User-Agent, если его требует оператор"))}
        for field, row in rows.items():
            row.set_text((source[field] if source else {"url": url, "name": name}.get(field, "")) or "")
        pick = icon_button("folder-open-symbolic", _("Выбрать файл"), None)
        rows["url"].add_suffix(pick)

        def picked(d, result):
            try:
                rows["url"].set_text(d.open_finish(result).get_path())
            except GLib.Error:
                pass
        pick.connect("clicked", lambda *_a: Gtk.FileDialog(title=_("Файл M3U")).open(self, None, picked))
        main, extra = Adw.PreferencesGroup(), Adw.PreferencesGroup()
        for field in ("name", "url", "user", "pass"):
            main.add(rows[field])
        more = Adw.ExpanderRow(title=_("Дополнительно"))
        more.add_row(rows["epg_url"])
        more.add_row(rows["ua"])
        extra.add(more)
        state = {"kind": kind}

        def choose(value):
            state["kind"] = value
            rows["user"].set_visible(value == "xtream")
            rows["pass"].set_visible(value == "xtream")
            pick.set_visible(value == "m3u")
            rows["url"].set_title(_("Адрес сервера") if value == "xtream" else _("Адрес или файл списка M3U"))
        chips = Chips([("m3u", _("Список M3U")), ("xtream", _("Логин Xtream"))], kind, choose)
        chips.set_halign(Gtk.Align.CENTER)
        choose(kind)
        info = label("", "mx-note", wrap=True)
        if source:
            count = self.app.db.value("SELECT count(*) FROM channels WHERE source=?", source.id)
            text = f"{_('Каналов и фильмов')}: {base.number(count)}. "
            if source.updated:
                text += f"{_('Обновлён')} {day_name(source.updated).lower()} {_('в')} {hhmm(source.updated)}. "
            text += _("Программа передач подключена.") if source.epg_updated else _("Программы передач нет.")
            info.set_label(f"{source.error}. {text}" if source.error else text)
        else:
            info.set_label(consent.short() + " " + _("Адрес и пароль хранятся только на этом компьютере."))
        save = Gtk.Button(label=_("Сохранить") if source else _("Подключить"), css_classes=["pill", "suggested-action"],
                          halign=Gtk.Align.CENTER)
        buttons = box(save, spacing=10, halign=Gtk.Align.CENTER)
        body = box(chips, main, extra, info, buttons, vertical=True, spacing=16, margin_start=18, margin_end=18, margin_bottom=20,
                   margin_top=6)
        d = dialog(_("Список каналов"), scrolled(body, propagate_natural_height=True), 520)

        def store(_b):
            data = {f: r.get_text().strip() for f, r in rows.items()}
            data["pass"] = rows["pass"].get_text()
            address = data["url"]
            if not address:
                rows["url"].add_css_class("error")
                return
            if state["kind"] == "m3u" and "get.php" in address and "username=" in address and "password=" in address:
                from urllib.parse import parse_qs, urlsplit  # ссылка Xtream: через логин доступны архив, фильмы и программа
                query = parse_qs(urlsplit(address).query)
                parts = urlsplit(address)
                data.update(url=f"{parts.scheme}://{parts.netloc}", user=query["username"][0])
                data["pass"] = query["password"][0]
                state["kind"] = "xtream"
            elif state["kind"] == "m3u" and "://" not in address and not os.path.exists(os.path.expanduser(address)):
                address = data["url"] = "http://" + address
            data["name"] = data["name"] or os.path.splitext(os.path.basename(address.split("?")[0]))[0] or _("Мой список")
            data["kind"] = state["kind"]
            if source:
                self.app.db.run("UPDATE sources SET " + ",".join(f"{k}=?" for k in data) + " WHERE id=?", *data.values(), source.id)
                ident = source.id
            else:
                ident = self.app.db.insert("sources", **data)
            d.close()
            self.go("tv")
            self.app.refresh_tv(ident)
        save.connect("clicked", store)
        if source:
            def drop():
                for table, field in (("channels", "source"), ("epg", "source"), ("sources", "id")):
                    self.app.db.run(f"DELETE FROM {table} WHERE {field}=?", source.id)
                d.close()
                self._now_at = 0
                self.refresh_page()
            buttons.append(pill(_("Удалить список"), drop, "destructive-action"))
        d.present(self)

    def programme_dialog(self, channel, item):
        now, app = time.time(), self.app
        live, past = item.start <= now < item.stop, item.stop <= now
        body = box(vertical=True, spacing=12, margin_start=22, margin_end=22, margin_bottom=22, margin_top=4)
        logo = Cover(app.images, size=44, ratio=1.5, radius=8, icon="mx-tv-symbolic", contain=True)
        logo.show_image(channel.logo, channel.name)
        body.append(box(logo, box(label(channel.name, "mx-title"), label(
            f"{day_name(item.start)}, {hhmm(item.start)} – {hhmm(item.stop)} · {base.span(item.stop - item.start)}", "mx-note"),
            vertical=True, valign=Gtk.Align.CENTER), spacing=12))
        body.append(label(item.title, "mx-big", wrap=True))
        if item.cat:
            body.append(label(item.cat, "mx-tag", halign=Gtk.Align.START))
        if item.descr:
            body.append(label(item.descr, wrap=True))
        row = box(spacing=10, margin_top=6)
        d = dialog(_("Передача"), scrolled(body, propagate_natural_height=True, max_content_height=560), 560)
        go = lambda call: lambda: (d.close(), call())
        if live:
            row.append(pill(_("Смотреть"), go(lambda: self.play_channels([channel], 0)), "suggested-action",
                            icon="media-playback-start-symbolic"))
        if past or live:
            from .iptv import archive_url
            if archive_url(channel, item.start, item.stop):
                row.append(pill(_("Смотреть с начала") if live else _("Смотреть запись"), go(lambda: self.play_archive(channel, item)),
                                *([] if live else ["suggested-action"]), icon="mx-archive-symbolic"))
                row.append(pill(_("Весь архив канала"), go(lambda: self.archive_dialog({"id": channel.id}))))
            elif past:
                body.append(label(_("В списке каналов архив для этого канала не указан, но сервер может его отдавать.")
                                  if not channel.catchup else _("Эта передача старше, чем хранится архив канала."), "mx-note", wrap=True))
                if not channel.catchup and ".m3u8" in channel.url:
                    row.append(pill(_("Проверить архив"), go(lambda: self.find_archive(channel, item)), "suggested-action",
                                    icon="mx-archive-symbolic"))
        if not past:
            old = {t.kind: t.id for t in app.db.all("SELECT * FROM timers WHERE channel=? AND start=? AND state='wait'",
                                                    channel.id, item.start)}

            def plan(kind):
                if kind in old:
                    app.drop_timer(old[kind])
                    app.toast(_("Отменено"))
                else:
                    if kind == "record":
                        app.plan_record(channel.id, item.title, item.start, item.stop)
                    else:
                        app.db.insert("timers", kind=kind, channel=channel.id, title=item.title, start=item.start, stop=item.stop)
                        app.toast(_("Напомню к началу"))
                self.refresh_page()
            if not live:
                row.append(pill(_("Не напоминать") if "remind" in old else _("Напомнить"), go(lambda: plan("remind")),
                                icon="alarm-symbolic"))
            row.append(pill(_("Не записывать") if "record" in old else _("Записать"), go(lambda: plan("record")),
                            icon="media-record-symbolic"))
        flow = Adw.WrapBox(child_spacing=10, line_spacing=10)
        while child := row.get_first_child():
            row.remove(child)
            flow.append(child)
        body.append(flow)
        d.present(self)

    def channel_dialog(self, row):
        now = time.time()
        items = self.app.db.programme(row["epg"], now - max(1, row["days"] or 0) * 86400 if row["catchup"] else now, now + 3 * 86400)
        listing = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE, margin_start=12, margin_end=12,
                              margin_bottom=16)
        d = dialog(row["name"], scrolled(listing), 560, 640)
        day, spot = None, None
        channel = self.app.db.channel(row["id"])
        for p in items:
            if day_name(p.start) != day:
                day = day_name(p.start)
                listing.append(Gtk.ListBoxRow(activatable=False, child=label(day, "mx-side-title")))
            live = p.start <= now < p.stop
            line = Gtk.ListBoxRow(child=box(label(hhmm(p.start), "mx-time", width_chars=6), label(p.title, "mx-title", cut=True, hexpand=True),
                                            label(_("сейчас"), "mx-tag", "mx-live") if live else None,
                                            spacing=10, classes=["mx-track"] + (["on"] if live else [])))
            line.item = p
            if live:
                spot = line
            listing.append(line)
        if not items:
            listing.append(Gtk.ListBoxRow(activatable=False, child=label(_("Программы для этого канала нет"), "mx-note", xalign=.5,
                                                                        margin_top=40)))
        listing.connect("row-activated", lambda _l, line: (d.close(), self.programme_dialog(channel, line.item)))
        d.present(self)
        if spot:
            GLib.timeout_add(300, lambda: spot.grab_focus() and False)

    def pick_channel(self, action):
        from .stage import ChannelRow
        from .ui import List
        entry = Gtk.SearchEntry(placeholder_text=_("Найти канал"), margin_start=16, margin_end=16, margin_bottom=8)
        rows = List(lambda: ChannelRow(self.app), lambda w, r, i: w.put(r, i), lambda r, _i: (d.close(), action(r)), single=True)
        fill = lambda *_a: rows.fill(self.app.db.channels("live", "", entry.get_text(), 2000))
        entry.connect("search-changed", fill)
        fill()
        d = dialog(_("Выберите канал"), box(entry, scrolled(rows.view), vertical=True), 460, 620)
        d.present(self)
        entry.grab_focus()

    def plan_dialog(self, channel=None):
        """Запись по расписанию: канал, день, время, повтор. Если есть программа, передачу можно просто выбрать."""
        from .recorder import REPEATS
        app, db = self.app, self.app.db
        state = {"channel": channel}
        now = time.localtime(time.time() + 300)
        what = Adw.EntryRow(title=_("Название записи"))
        pick = Adw.ActionRow(title=_("Канал"), activatable=True)
        logo = Cover(app.images, size=30, ratio=1.5, radius=6, icon="mx-tv-symbolic", contain=True, valign=Gtk.Align.CENTER)
        logo.shade = False
        pick.add_prefix(logo)
        pick.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        days = [time.time() + i * 86400 for i in range(21)]
        week = [_("Пн"), _("Вт"), _("Ср"), _("Чт"), _("Пт"), _("Сб"), _("Вс")]
        day = Adw.ComboRow(title=_("День записи"), model=Gtk.StringList.new([
            day_name(t) if i < 2 else f"{week[time.localtime(t).tm_wday]}, {time.strftime('%d.%m', time.localtime(t))}"
            for i, t in enumerate(days)]))

        def spin(value, top, step):
            s = Gtk.SpinButton.new_with_range(0, top, step)
            s.set_value(value)
            s.set_wrap(True)
            s.set_numeric(True)
            s.set_orientation(Gtk.Orientation.VERTICAL)
            s.set_width_chars(2)
            s.connect("output", lambda w: (w.set_text(f"{int(w.get_value()):02}"), True)[1])
            return s
        begin = (spin(now.tm_hour, 23, 1), spin(now.tm_min // 5 * 5, 59, 5))
        finish = (spin((now.tm_hour + 1) % 24, 23, 1), spin(now.tm_min // 5 * 5, 59, 5))
        clocks = box(spacing=18, halign=Gtk.Align.CENTER, classes=["mx-panel"])
        for text, pair in ((_("Начало записи"), begin), (_("Конец записи"), finish)):
            clocks.append(box(label(text, "mx-note", xalign=.5), box(pair[0], label(":", "mx-h1"), pair[1], spacing=6),
                              vertical=True, spacing=6))
        length = label("", "mx-big", xalign=.5, valign=Gtk.Align.CENTER, width_chars=7)
        clocks.append(box(label(_("Длина"), "mx-note", xalign=.5), length, vertical=True, spacing=6))
        repeat = Adw.ComboRow(title=_("Повтор"), model=Gtk.StringList.new([_(t) for _k, t in REPEATS]))
        group = Adw.PreferencesGroup()
        for row in (pick, what, day, repeat):
            group.add(row)
        shows = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE)
        near = box(label(_("Или выберите из программы"), "heading"), shows, vertical=True, spacing=6, visible=False)
        note = label("", "mx-note", wrap=True, xalign=.5)
        save = Gtk.Button(label=_("Запланировать запись"), css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)

        def times():
            d = time.localtime(days[day.get_selected()])
            at = lambda pair: time.mktime((d.tm_year, d.tm_mon, d.tm_mday, int(pair[0].get_value()), int(pair[1].get_value()), 0, 0, 0, -1))
            start, stop = at(begin), at(finish)
            return start, stop + 86400 * (stop <= start)  # запись через полночь

        def refresh(*_a):
            start, stop = times()
            length.set_label(base.span(stop - start))
            c = state["channel"]
            clash = db.value("SELECT count(*) FROM timers WHERE kind='record' AND state IN ('wait','work') AND start<? AND stop>?", stop, start)
            old = stop < time.time()
            save.set_sensitive(bool(c) and not old)
            note.set_label(_("Это время уже прошло.") if old else _("В это время уже есть другая запись. Хватит ли двух подключений, "
                           "зависит от оператора.") if clash else _("Запись начнётся сама, даже если окно программы закрыто. "
                                                                    "Компьютер должен быть включён."))

        def fill(row):
            state["channel"] = row
            pick.set_title(GLib.markup_escape_text(row.name))
            logo.show_image(row.logo, row.name)
            if not what.get_text():
                what.set_text(row.name)
            clear(shows)
            items = db.programme(row.epg, time.time(), time.time() + 2 * 86400)[:40]
            near.set_visible(bool(items))
            for p in items:
                line = Gtk.ListBoxRow(child=box(label(f"{day_name(p.start)}, {hhmm(p.start)}", "mx-time", width_chars=14),
                                                label(p.title, "mx-title", cut=True, hexpand=True),
                                                label(base.span(p.stop - p.start), "mx-note"), spacing=10, classes=["mx-track"]))
                line.item = p
                shows.append(line)
            refresh()

        def choose(_l, line):
            p = line.item
            what.set_text(p.title)
            first = time.mktime(time.localtime(days[0])[:3] + (0,) * 5 + (-1,))
            day.set_selected(max(0, int((p.start - first) // 86400)))
            for pair, stamp in ((begin, p.start), (finish, p.stop)):
                t = time.localtime(stamp)
                pair[0].set_value(t.tm_hour)
                pair[1].set_value(t.tm_min)
            refresh()
        shows.connect("row-activated", choose)
        pick.connect("activated", lambda *_a: self.pick_channel(fill))
        day.connect("notify::selected", refresh)
        for w in (*begin, *finish):
            w.connect("value-changed", refresh)

        def store(*_a):
            start, stop = times()
            c = state["channel"]
            d.close()
            app.plan_record(c.id, what.get_text().strip() or c.name, start, stop, REPEATS[repeat.get_selected()][0])
            self.pages["tv"].show_records()
        save.connect("clicked", store)
        body = box(clocks, group, note, save, near, vertical=True, spacing=16, margin_start=18, margin_end=18, margin_bottom=20, margin_top=4)
        d = dialog(_("Запись по расписанию"), scrolled(body), 560, 720)
        if channel:
            fill(channel)
        else:
            pick.set_title(_("Выберите канал"))
            refresh()
        d.present(self)

    def pick_logo(self, row):
        """Свой логотип: файл с диска. Он важнее найденных."""
        def done(d, result):
            try:
                path = d.open_finish(result).get_path()
            except GLib.Error:
                return
            import shutil
            target = os.path.join(base.DATA, "logos", base.key(path) + os.path.splitext(path)[1].lower())
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(path, target)
            self.app.db.run("UPDATE channels SET logo_own=? WHERE id=?", target, row["id"])
            self.app.db.join_logos()
            self.refresh_page()
        kinds = Gtk.FileFilter(name=_("Картинки"))
        kinds.add_mime_type("image/*")
        store = Gio.ListStore(item_type=Gtk.FileFilter)
        store.append(kinds)
        Gtk.FileDialog(title=_("Логотип канала"), filters=store).open(self, None, done)

    # ---- настройки ------------------------------------------------------------------
    def show_settings(self, goal=""):
        app, s = self.app, self.app.settings
        d = SettingsDialog(self)

        def switch(name, title, text=""):
            row = Adw.SwitchRow(title=title, subtitle=text, active=s[name])
            row.connect("notify::active", lambda r, _p: s.put(name, r.get_active()))
            return row

        def combo(name, title, options, text="", after=None):
            row = Adw.ComboRow(title=title, subtitle=text, model=Gtk.StringList.new([t for _v, t in options]))
            row.set_selected(next((i for i, (v, _t) in enumerate(options) if v == s[name]), 0))

            def change(r, _p):
                s.put(name, options[r.get_selected()][0])
                if after:
                    after()
            row.connect("notify::selected", change)
            return row

        def page(key, *groups):
            made = []
            for name, text, rows in groups:
                g = Adw.PreferencesGroup(title=name, description=text)
                for row in rows:
                    g.add(row)
                made.append(g)
            d.add(key, *made)

        swatches = Adw.WrapBox(child_spacing=4, line_spacing=4, valign=Gtk.Align.CENTER, margin_top=6, margin_bottom=6, align=1)
        names = {"live": _("Живая"), "system": _("Как в системе"), "aurora": _("Аврора"), "sunset": _("Закат"), "ocean": _("Океан"),
                 "forest": _("Лес"), "graphite": _("Графит")}
        first = None
        shown = Adw.ActionRow(title=_("Палитра"), subtitle=names[s["palette"]])
        for name in PALETTES:
            b = Gtk.ToggleButton(css_classes=["mx-swatch", f"mx-pal-{name}"], tooltip_text=names[name], group=first,
                                 active=name == s["palette"], valign=Gtk.Align.CENTER)
            first = first or b
            b.connect("toggled", lambda w, n=name: w.get_active() and (s.put("palette", n), shown.set_subtitle(names[n])))
            swatches.append(b)
        shown.add_suffix(swatches)

        def folders(name, title):
            group = Adw.PreferencesGroup(title=title)
            rows = []

            def fill():
                for r in rows:
                    group.remove(r)
                rows.clear()
                for path in s[name]:
                    r = Adw.ActionRow(title=GLib.markup_escape_text(path.replace(base.HOME, "~")))
                    if not os.path.isdir(path):
                        r.set_subtitle(_("Папка сейчас недоступна, её содержимое программа помнит"))
                    r.add_suffix(icon_button("user-trash-symbolic", _("Убрать из медиатеки. Файлы останутся"), lambda p=path: drop(p)))
                    group.add(r)
                    rows.append(r)
                more = Adw.ButtonRow(title=_("Добавить папку"), start_icon_name="list-add-symbolic")
                more.connect("activated", lambda *_a: (d.close(), self.add_folder(name)))
                group.add(more)
                rows.append(more)

            def drop(path):
                s.put(name, [p for p in s[name] if p != path])
                fill()
                app.scan()
            fill()
            return group

        sizes = [(v, _(t)) for v, t in SIZES]
        size = lambda name, title, text: combo(name, title, sizes if s[name] in dict(sizes) else [*sizes, (s[name], f"{s[name] * 100:.0f} %")], text)
        tune = Adw.ActionRow(title=_("Разделы главной и история"), subtitle=_("Порядок, что показывать, очистка"), activatable=True)
        tune.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        tune.connect("activated", lambda *_a: (d.close(), self.pages["home"].tune()))

        def language():
            app.toast(_("Язык сменится после перезапуска программы"))
        paints = Adw.WrapBox(child_spacing=2, line_spacing=2, valign=Gtk.Align.CENTER, margin_top=6, margin_bottom=6, align=1)
        titles, first = side.color_names(), None
        hue = Adw.ActionRow(title=_("Цвет"), subtitle=titles[s["side_color"]])
        for name in titles:
            b = Gtk.ToggleButton(css_classes=["mx-swatch", f"mx-side-{name}"], tooltip_text=titles[name], group=first, active=name == s["side_color"],
                                 valign=Gtk.Align.CENTER)
            first = first or b
            b.connect("toggled", lambda w, n=name: w.get_active() and (s.put("side_color", n), hue.set_subtitle(titles[n]), own.set_visible(n == "own")))
            paints.append(b)
        hue.add_suffix(paints)
        own = Adw.ActionRow(title=_("Свой цвет"), visible=s["side_color"] == "own")
        choice = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False, title=_("Цвет боковой панели")), rgba=rgba(s["side_own"]), valign=Gtk.Align.CENTER)
        choice.connect("notify::rgba", lambda c, _p: s.put("side_own", "#%02x%02x%02x" % tuple(round(v * 255) for v in (c.get_rgba().red, c.get_rgba().green, c.get_rgba().blue))))
        own.add_suffix(choice)
        clear_row = Adw.ActionRow(title=_("Прозрачность"), subtitle=f"{s['side_clear']} %")
        slide = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        slide.set_value(s["side_clear"])
        slide.set_size_request(130 if self.narrow else 200, -1)
        slide.connect("value-changed", lambda r: (s.put("side_clear", int(r.get_value())), clear_row.set_subtitle(f"{int(r.get_value())} %")))
        clear_row.add_suffix(slide)
        shortcut = Adw.SwitchRow(title=_("Значок Lampa в меню приложений"), subtitle=_("Открывает сразу окно Lampa, без основного"), active=client.icon())
        shortcut.connect("notify::active", lambda r, _p: client.icon(r.get_active()))
        page("applications-graphics-symbolic",
             (_("Оформление"), "", [
                 *self._theme_rows(switch), shown,
                 size("ui_scale", _("Размер программы"), _("Подстраивается под окно сам. Ctrl + и Ctrl −")),
                 size("player_scale", _("Размер надписей на видео и ТВ"), _("Ctrl + и Ctrl − во время просмотра")),
                 switch("ambient", _("Живой фон"), _("Мягкие пятна цвета обложки за содержимым окна")),
                 switch("home_motion", _("Движение на главной"), _("Замирает само, когда вы не у компьютера")), switch("home_find", _("Строка поиска на главной")), tune]),
             (_("Язык"), _("Lampa и Lampac есть только на русском и украинском: на других языках программа их прячет, а ваш сервер и закладки остаются в памяти") if base.lampa() else "", [combo("language", _("Язык программы"), [("", _("Как в системе"))] + list(base.LANGUAGES.items()),
                                    after=language)]))
        page("sidebar-show-symbolic",
             (_("Боковая панель"), _("Изменения видно сразу. Ctrl+B прячет и возвращает панель"), [
                 combo("side_mode", _("Вид панели"), side.modes(), _("Скрытая выезжает, если подвести мышь к левому краю")), hue, own, clear_row,
                                        self._go_row(d, _("Разделы и порядок"), _("Что показывать в панели и в каком порядке"), self.show_sections)]))
        page("view-reveal-symbolic",
             (_("Афиша сервера"), _("Большие новинки вверху страницы Plex, Jellyfin, Emby и Lampac") if base.lampa() else _("Большие новинки вверху страницы Plex, Jellyfin и Emby"), [
                 switch("server_poster", _("Показывать афишу")),
                 switch("trailers", _("Включать видео"), _("Само, без звука: трейлер или сцены из фильма прямо с вашего сервера.") + (" " + _("Для Lampac - кадры из фильма или трейлер") if base.lampa() else "")),
                 switch("trailer_sound", _("Со звуком"), _("То же, что кнопка динамика на афише"))]),
             (_("Предпросмотр по наведению"), _("Задержите указатель на плитке, и она оживёт. Звук выключен, пока вы его не разрешите"), [
                 switch("preview_tv", _("Каналы"), _("Занимает одно подключение у оператора. Если оно одно, эфир не прервётся")),
                 switch("preview_video", _("Фильмы и серии"), _("Несколько коротких сцен, а начатое - с места остановки")),
                 switch("preview_sound", _("Со звуком"), _("Только когда больше ничего не играет")),
                 combo("preview_delay", _("Задержка"), [(300, _("Почти сразу")), (600, _("Чуть подождать")), (1200, _("Через секунду"))])]))
        lampa = ("Lampa", _("Окно Lampa работает с вашим сервером Lampac. Он подключается ниже"), [
                 switch("lampa_window", _("Открывать в отдельном окне"), _("Щелчок по серверу Lampac откроет страницу Lampa. Выключено - каталог внутри программы")),
                 switch("lampa_books", _("Закладки Lampa на главной"), _("Избранное, закладки и «позже» появятся в разделе «Фильмы из Lampa»")),
                 shortcut, self._player_row(True)])
        more = Adw.PreferencesGroup()
        again = Adw.ButtonRow(title=_("Проверить папки сейчас"), start_icon_name="view-refresh-symbolic")
        again.connect("activated", lambda *_a: (d.close(), app.scan()))
        more.add(again)
        more.add(switch("lyrics_online", _("Искать тексты песен самому"),
                        _("На lrclib.net уходят название, исполнитель и длительность. Без этого поиск идёт только по кнопке")))
        tales = Adw.PreferencesGroup(title=_("Аудиокниги"), description=_("Файлы M4B попадают в книги, даже если лежат среди музыки"))
        tales.add(combo("book_speed", _("Скорость новых книг"), [(v, speed_text(v)) for v in SPEEDS], _("У каждой книги можно выбрать свою")))
        tales.add(switch("book_back", _("После перерыва отматывать назад"), _("От 10 секунд до 40: чем дольше вы не слушали, тем дальше")))
        d.add("folder-symbolic", folders("music_dirs", _("Папки с музыкой")), folders("video_dirs", _("Папки с видео")), folders("book_dirs", _("Папки с аудиокнигами")), tales, more)
        size = Adw.SpinRow.new_with_range(20, 90, 2)
        size.set_title(_("Размер субтитров"))
        size.set_value(s["sub_size"])
        size.connect("notify::value", lambda r, _p: s.put("sub_size", int(r.get_value())))
        langs = [("", _("Как решит файл")), ("rus", "Русский"), ("ukr", "Українська"), ("eng", "English"), ("pol", "Polski"),
                 ("deu", "Deutsch"), ("fra", "Français"), ("spa", "Español"), ("ita", "Italiano")]
        page("mx-film-symbolic",
             (_("Плеер"), _("Для фильмов и серий из ваших папок, с серверов и по сети. ТВ, радио и музыка остаются в Mediaris. Только свой плеер пропускает заставки и ищет субтитры"), [self._player_row()]),
             (_("Просмотр"), "", [switch("resume", _("Продолжать с того же места")), switch("autonext", _("Сразу включать следующую серию")),
                                  combo("audio_lang", _("Язык звука"), langs), combo("sub_lang", _("Язык субтитров"), langs), size,
                                  switch("skip_net", _("Искать, где заставка и титры"), _("Для «Пропустить заставку», когда сервер этого не знает. Открытой базе TheIntroDB уходит только номер фильма или серии и длительность"))]),
             (_("Субтитры из интернета"), _("База OpenSubtitles.com. Кнопка поиска - в плеере, в панели субтитров"), self._subs_rows()),
             (_("Картинка"), "", [
                 combo("osc", _("Панель плеера"), [("float", _("Плавает")), ("bottom", _("Внизу"))], _("Плавающую можно перетащить мышью")),
                 switch("hwdec", _("Аппаратное декодирование"), _("Меньше нагрузка и нагрев. Выключите, если картинка с ошибками")),
                 switch("deinterlace", _("Убирать чересстрочность"), _("Гребёнка на движении в телеканалах")),
                 switch("offload", _("Прямой вывод через Wayland"),
                        _("Видео минует видеокарту GTK. Экономит заряд, но на части систем картинка может мигать"))]))
        d.add("audio-speakers-symbolic", *app.output.page(combo))
        from . import saver
        pictures = Adw.PreferencesGroup(title=_("Картины"), description=_("Отмеченные сменяют друг друга. Кнопка на картинке показывает её сразу") + ".\n"
                                         + _("Калейдоскоп и тоннель вспыхивают на ударах. Если вам нельзя смотреть на мигание, снимите с них отметку."))
        pictures.add(saver.cards(self, s))
        begin = Adw.ButtonRow(title=_("Показать скринсейвер"), start_icon_name="media-playback-start-symbolic")
        begin.connect("activated", lambda *_a: saver.launch(self))
        page("mx-saver-symbolic", ("", _("Живые картины во весь экран. Каждая движется от самой музыки: басы, удары и высокие звуки видны отдельно"), [
            begin,
            combo("saver_auto", _("Включать самому"), [(0, _("Нет")), (1, _("Через минуту")), (2, _("Через 2 минуты")), (3, _("Через 3 минуты")), (4, _("Через 4 минуты"))],
                  _("Когда играет музыка или радио, окно Mediaris впереди, а мышь и клавиши никто не трогает")),
            combo("saver_change", _("Менять картину"), [(30, _("Каждые 30 секунд")), (60, _("Каждую минуту")), (180, _("Каждые 3 минуты")), (-1, _("С новой песней")), (0, _("Не менять"))]),
            combo("saver_tones", _("Цвета"), [("cover", _("С обложки песни")), ("own", _("Свои у каждой картины"))]),
            combo("saver_title", _("Название песни"), [("start", _("В начале песни")), ("always", _("Всегда")), ("never", _("Не показывать"))])]))
        d.pages["mx-saver-symbolic"].add(pictures)
        hours = [(6, _("Каждые 6 часов")), (12, _("Каждые 12 часов")), (24, _("Раз в сутки")), (0, _("Только вручную"))]
        buffers = [(64, _("64 МБ")), (256, _("256 МБ")), (512, _("512 МБ")), (1024, _("1 ГБ"))]
        where = Adw.ActionRow(title=_("Папка записей"), subtitle=GLib.markup_escape_text(app.record_dir().replace(base.HOME, "~")))

        def pick(_b):
            def done(c, result):
                try:
                    s.put("record_dir", c.select_folder_finish(result).get_path())
                    where.set_subtitle(GLib.markup_escape_text(app.record_dir().replace(base.HOME, "~")))
                except GLib.Error:
                    pass
            Gtk.FileDialog(title=_("Папка записей")).select_folder(self, None, done)
        button = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"], tooltip_text=_("Выбрать"))
        button.connect("clicked", pick)
        where.add_suffix(button)
        before = [(m, f"{m} " + _("мин") if m else _("Нет")) for m in (0, 1, 2, 5, 10)]
        page("mx-tv-symbolic",
             (_("Телевидение"), "", [combo("tv_hours", _("Обновлять каналы и программу"), hours),
                                     combo("tv_buffer", _("Память для перемотки эфира"), buffers,
                                           _("256 МБ - это 5-10 минут канала в HD")),
                                     switch("tv_logos", _("Искать недостающие логотипы"),
                                            _("Из открытого каталога iptv-org. Названия ваших каналов никуда не уходят")),
                                     switch("level_tv", _("Одинаковая громкость каналов"))]),
             (_("Запись"), "", [combo("rec_before", _("Начинать раньше на"), before), combo("rec_after", _("Заканчивать позже на"), before,
                                      _("Передачи часто идут не по часам")),
                                switch("rec_song", _("У радио записывать песню целиком"), _("С начала, если оно ещё в памяти, и до конца. Выключено - пока сами не остановите")), where]))
        self._net_page(page, d, switch, combo, lampa)
        self._couch_page(page, d, switch)
        solid = Adw.ActionRow(title=_("Непрозрачность меню"), subtitle=f"{s['widget_opacity']} %")
        level = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 20, 100, 2)
        level.set_value(s["widget_opacity"])
        level.set_size_request(130 if self.narrow else 220, -1)
        level.set_valign(Gtk.Align.CENTER)
        level.update_property([Gtk.AccessibleProperty.LABEL], [_("Непрозрачность меню")])
        level.connect("value-changed", lambda w: (s.put("widget_opacity", int(w.get_value())),
                                                  solid.set_subtitle(f"{int(w.get_value())} %")))
        solid.add_suffix(level)
        self._voice_page(page, d, switch, combo)
        self._pod_page(page, d, switch, combo)
        page("emblem-system-symbolic",
             (_("Работа"), "", [
                 switch("check_updates", _("Проверять обновления раз в день"), _("Программа спрашивает только GitHub. Установка - по вашей кнопке в «О программе»")),
                 switch("background", _("Играть, когда окно закрыто"), _("Музыка и радио продолжаются, управление в панели GNOME")),
                 switch("notify", _("Уведомления о передачах и записях")),
                 switch("later_tell", _("Сообщать о новых сериях"), _("Для сериалов из списка «Буду смотреть», пока программа открыта")),
                 combo("thrift", _("Экономный режим"), [("auto", _("Авто")), ("on", _("Всегда")), ("off", _("Никогда"))],
                       _("Меньше движения и кадров, дольше живёт батарея"))]),
             (_("Файлы из проводника"), _("Что откроется, если щёлкнуть по файлу"), [
                 combo("open_music", _("Музыка"), [("compact", _("Компактный плеер")), ("window", _("Обычное окно")), ("full", _("На весь экран"))]),
                 combo("open_video", _("Видео"), [("compact", _("Компактный плеер")), ("window", _("Обычное окно")), ("full", _("На весь экран"))]),
                 app.default_row()]),
             (_("Дети"), "", [self._go_row(d, _("Детский режим"), _("Простой экран только с разрешённым, время в день, выход по PIN-коду"), self.show_kids)]),
             (_("Перенос"), _("Всё своё одним файлом: на другой компьютер или на случай переустановки системы"), [
                 self._go_row(d, _("Сохранить всё в файл"), _("Настройки, серверы, ТВ, подписки, книги, любимое, история, закладки"), self.save_all),
                 self._go_row(d, _("Вернуть из файла"), _("Сохранённый раньше файл .mediaris"), self.bring_all), *self._undo_rows(d)]),
             *self._room_groups(d, combo))
        from . import legal
        d.add("application-certificate-symbolic", *legal.page(self))
        page("mx-pip-symbolic",
             (_("Виджет в верхней панели"), _("Изменения видно сразу"), [
                 app.widget_row(d), combo("widget_place", _("Место в панели"), [
                     ("left", _("Слева")), ("center", _("По середине")), ("right", _("Справа"))]), solid,
                 switch("widget_title", _("Показывать название")), switch("widget_bars", _("Живой спектр в панели"))]))
        d.ready(goal)
        d.present(self)

    def _go_row(self, d, title, text, action):
        row = Adw.ActionRow(title=title, subtitle=text, activatable=True)
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.connect("activated", lambda *_a: (d.close(), action()))
        return row

    def _theme_rows(self, switch):
        """Кружки темы и, если выбрано «днём и вечером», время."""
        from . import day
        from .themes import Themes
        s = self.app.settings
        head = Adw.PreferencesRow(title=_("Тема"), activatable=False, child=box(label(_("Тема")), Themes(self.app, 52), vertical=True, spacing=8, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12))
        sun = switch("scheme_sun", _("По восходу и закату"), _("Считается на компьютере по вашему часовому поясу, в интернет ничего не уходит") if day.place() else _("Часовой пояс не найден: смена по часам"))
        sun.set_sensitive(day.place() is not None)
        times = []
        for name, title in (("scheme_day", _("Светлая с")), ("scheme_night", _("Тёмная с"))):
            row = Adw.ActionRow(title=title)
            at = day.minutes(s[name], 420)
            hour, minute = Gtk.SpinButton.new_with_range(0, 23, 1), Gtk.SpinButton.new_with_range(0, 55, 5)
            hour.set_value(at // 60)
            minute.set_value(at % 60)

            def keep(*_a, name=name, hour=hour, minute=minute):
                s.put(name, f"{hour.get_value_as_int():02}:{minute.get_value_as_int():02}")
            for spin, word in ((hour, _("Часы")), (minute, _("Минуты"))):
                spin.set_wrap(True)
                spin.set_orientation(Gtk.Orientation.HORIZONTAL)
                spin.set_valign(Gtk.Align.CENTER)
                spin.set_width_chars(2)
                spin.connect("output", lambda w: w.set_text(f"{w.get_value_as_int():02}") or True)
                spin.update_property([Gtk.AccessibleProperty.LABEL], [f"{title}: {word}"])
                spin.connect("value-changed", keep)
                row.add_suffix(spin)
            times.append(row)

        def look(*_a):
            on = s["scheme"] == "clock"
            sun.set_visible(on)
            for row in times:
                row.set_visible(on and not (s["scheme_sun"] and day.place()))
        watch = lambda name, _v: name.startswith("scheme") and look()
        head.connect("map", lambda *_a: s.watchers.append(watch))
        head.connect("unmap", lambda *_a: watch in s.watchers and s.watchers.remove(watch))
        look()
        return [head, sun, *times]

    def show_kids(self):
        """Настройки детского режима. Если PIN уже есть, сначала спросим его."""
        from .kids import Setup, ask
        go = lambda: Setup(self.app).present(self)
        ask(self.app, go) if self.app.settings["pin"] else go()

    def show_sections(self):
        from .carry import Sections
        Sections(self.app).present(self)

    def save_all(self):
        from .carry import SaveAll
        SaveAll(self.app).present(self)

    def bring_all(self, path=""):
        from .carry import bring
        bring(self.app, path)

    def show_welcome(self):
        from .welcome import Welcome
        Welcome(self.app).present(self)

    def _undo_rows(self, d):
        from . import backup
        from .carry import undo
        stamp = backup.can_undo()
        return [self._go_row(d, _("Отменить перенос"), f"{_('Вернуть всё, как было до')} {day_name(stamp)}, {hhmm(stamp)}", lambda: undo(self.app))] if stamp else []

    def show_phone(self):
        from .phone import PhoneDialog
        PhoneDialog(self.app).present(self)

    def _couch_page(self, page, d, switch):
        """Диван: крупный вид, геймпад и пульт с телефона."""
        s, app = self.app.settings, self.app
        now = Adw.SwitchRow(title=_("Включить сейчас"), subtitle=_("Клавиша F10. Крупно и на весь экран, всё управляется стрелками, Enter и «Назад»"), active=self.couch.on)
        now.connect("notify::active", lambda r, _p: self.couch.toggle(r.get_active()))
        phone = Adw.ActionRow(title=_("Показать код для телефона"), subtitle=_("Наведите камеру, и телефон станет пультом"), activatable=True)
        phone.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        phone.connect("activated", lambda *_a: (d.close(), self.show_phone()))
        on = Adw.SwitchRow(title=_("Пульт с телефона"), subtitle=_("Работает только в вашей сети и только с ключом из кода. Выключен - порт закрыт"), active=s["phone"])
        on.connect("notify::active", lambda r, _p: (s.put("phone", r.get_active()), app.phone.start() if r.get_active() else app.phone.stop()))
        pads = Adw.ActionRow(title=_("Геймпад"), subtitle=", ".join(p.get_name() for p in self.couch.pads) or _("Не подключён. Подключите по USB или Bluetooth, настраивать ничего не нужно"))
        page("input-gaming-symbolic", (_("Режим «с дивана»"), "", [now, switch("couch_start", _("Начинать с него"), _("Удобно, если компьютер стоит у телевизора"))]),
             (_("Чем управлять"), "", [on, phone, pads]))

    def _net_page(self, page, d, switch, combo, lampa):
        """Настройки сети: раздел целиком, поиск, качество и Lampac."""
        from .network import state_text
        app, s, hub = self.app, self.app.settings, self.app.hub
        row = app.db.one("SELECT * FROM servers WHERE kind='lampac' ORDER BY added DESC LIMIT 1")
        server = hub.get(row.id) if row else None
        about = Adw.ActionRow(title=row.name if row else _("Сервер не подключён"), activatable=not row, subtitle=GLib.markup_escape_text(
            (f"{row.url.split('://')[-1]} · {state_text(server).partition(' · ')[2] if server else _('выключен')}") if row
            else _("По адресу в домашней сети или по ссылке владельца сервера")))

        def link(*_a):
            d.close()
            self.connect_server({"kind": "lampac", "name": "", "url": "", "extra": {}})
        if row:
            def forget(*_a):
                d.close()
                hub.remove(server) if server else (app.db.run("DELETE FROM servers WHERE id=?", row.id), hub.reload())
                app.toast(_("Сервер отключён"))
            about.add_suffix(icon_button("user-trash-symbolic", _("Отключить сервер"), forget, ["circular"]))
        change = Gtk.Button(label=_("Изменить") if row else _("Подключить"), valign=Gtk.Align.CENTER, css_classes=[] if row else ["suggested-action"])
        change.connect("clicked", link)
        about.add_suffix(change)
        about.connect("activated", link)
        key = Adw.PasswordEntryRow(title=_("Свой ключ каталога TMDB, не обязательно"), show_apply_button=True, text=s["catalog_key"])
        key.connect("apply", lambda r: s.put("catalog_key", r.get_text().strip()))
        picks = Adw.ActionRow(title=_("Запомненные источники"), subtitle=str(app.db.value("SELECT count(*) FROM picks")))
        wipe = Gtk.Button(label=_("Забыть"), valign=Gtk.Align.CENTER)
        wipe.connect("clicked", lambda *_a: (app.db.run("DELETE FROM picks"), picks.set_subtitle("0")))
        picks.add_suffix(wipe)
        heights = [(0, _("Лучшее из возможного"))] + [(h, {2160: "4K"}.get(h, f"{h}p")) for h in (2160, 1080, 720, 480)]
        alone = Adw.ActionRow(title=_("Открыть окно Lampa"), subtitle=_("Как в браузере, но в своём окне. Кино показывает плеер Mediaris"), activatable=True)
        alone.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        alone.connect("activated", lambda *_a: (d.close(), app.show_client()))
        page("mx-network-symbolic",
             (_("Раздел «Сеть»"), "", [
                 switch("net_on", _("Показывать раздел"), _("Подключённые серверы останутся в памяти программы")),
                 switch("net_search", _("Искать серверы рядом самому"), _("Когда вы открываете раздел. Кнопка «Найти» работает всегда")),
                 combo("net_quality", _("Качество по сети"), [(v, _(t)) for v, t in QUALITIES],
                       _("Сервер сожмёт видео: для слабой сети"))]))
        from . import hall
        tune_ = Adw.ActionRow(title=_("Вид, разделы и трейлеры"), subtitle=_("Темы, полки, жанры и страны, откуда брать видео"), activatable=True)
        tune_.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        tune_.connect("activated", lambda *_a: (d.close(), hall.HallDialog(app).present(self)))
        if not base.lampa():
            return
        page("mx-lampa-symbolic", lampa,
             (_("Сервер Lampac"), consent.short(), [
                 switch("lampac_on", _("Включить Lampac")), about, alone, tune_, torrents.row(app, lambda: self),
                 combo("lampac_quality", _("Качество"), heights, _("Выше этого программа брать не будет")),
                 switch("lampac_scout", _("Сразу искать, где смотреть"), _("На странице фильма сервер сам проверит источники и раздачи")),
                 switch("lampac_auto", _("Сразу включать прежний источник"), _("Выбранные источник и озвучка запоминаются для каждого фильма")), picks, key]))

    def _player_row(self, page=False):
        """Чем показывать фильмы: свой плеер, любой из установленных, а для окна Lampa ещё и плеер самой страницы. Выбор один на всю программу."""
        s = self.app.settings
        rows = outside.options()
        if page:
            rows.insert(1, ("page", _("Плеер страницы")))
        now = "page" if page and s["client_player"] == "page" else s["film_player"]
        text = _("Один выбор на все фильмы")
        row = Adw.ComboRow(title=_("Чем показывать кино"), subtitle=text if len(rows) > 1 + page else _("Установите VLC, mpv или другой плеер из «Приложений», и он появится в этом списке"),
                           model=Gtk.StringList.new([t for _k, t in rows]))
        row.set_selected(next((i for i, (k, _t) in enumerate(rows) if k == now), 0))

        def change(r, _p):
            ident = rows[r.get_selected()][0]
            if ident != "page":
                s.put("film_player", ident)
            if page:
                s.put("client_player", "page" if ident == "page" else "app")
        row.connect("notify::selected", change)
        return row

    def _room_groups(self, d, combo):
        """Место на диске: сколько занимает каждая часть и кнопка у каждой."""
        app = self.app
        lines, names = {}, room.names()
        for key, (_short, title, text) in names.items():
            if key == "lampa" and not base.lampa():
                continue
            row = Adw.ActionRow(title=title, subtitle=text)
            row.size = label("…", "mx-note", "numeric")
            row.add_suffix(row.size)
            if key != "keep":
                row.wipe = Gtk.Button(label=_("Очистить"), valign=Gtk.Align.CENTER, sensitive=False)
                row.wipe.connect("clicked", lambda _b, key=key: ask([key]))
                row.add_suffix(row.wipe)
            lines[key] = row
        whole = Adw.ButtonRow(title=_("Очистить всё это"), start_icon_name="user-trash-symbolic", css_classes=["destructive-action"], sensitive=False)
        sizes = {}

        def fill(found):
            sizes.clear()
            sizes.update(found)
            for key, row in lines.items():
                n = found.get(key, 0)
                row.size.set_label(size_text(n))
                if key != "keep":
                    row.wipe.set_label(_("Очистить"))
                    row.wipe.set_sensitive(n > 100000)
            whole.set_sensitive(any(n > 100000 for k, n in found.items() if k != "keep"))
            d.boards["emblem-system-symbolic"].measure_up(found)
        measure = lambda: app.background(lambda: room.measure(app.db.path), fill)

        def ask(keys):
            total = sum(sizes.get(k, 0) for k in keys)
            many = len(keys) > 1
            q = Adw.AlertDialog(heading=f"{_('Освободить')} {size_text(total)}?", body="\n".join(f"{names[k][1]}: {names[k][2][0].lower() + names[k][2][1:]}." for k in keys)
                                + "\n\n" + _("Медиатека, каналы, серверы, любимое и история останутся."))
            q.add_response("no", _("Отмена"))
            q.add_response("yes", _("Очистить"))
            q.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
            q.set_close_response("no")

            def answer(_d, r):
                if r != "yes":
                    return
                for k in keys:
                    lines[k].wipe.set_sensitive(False)
                    lines[k].wipe.set_label(_("Очищаю…"))
                whole.set_sensitive(False)
                room.wipe(app, keys, lambda: (measure(), app.toast(f"{_('Освобождено')}: {size_text(total)}")))
            q.connect("response", answer)
            q.present(d)
            return many
        whole.connect("activated", lambda *_a: ask([k for k in lines if k != "keep" and sizes.get(k, 0) > 100000]))
        days = combo("epg_days", _("Хранить программу передач"), [([7, 8], _("Неделя")), ([3, 3], _("Три дня")), ([1, 1], _("Один день"))])
        limit = combo("images_limit", _("Картинок не больше"), [(200, _("200 МБ")), (500, _("500 МБ")), (1000, _("1 ГБ")), (0, _("Без ограничения"))])
        measure()
        return [(_("Место на диске"), _("Очистить можно всё, что программа сумеет получить снова"), [*lines.values(), whole]), (_("Чтобы не разрасталось"), f"{_('Программа передач')}: "[:0] + _("Программа передач: столько же дней назад и вперёд, прошедшие нужны для архива каналов.") + " " + _("Картинки: лишние убираются при запуске, сначала давно не показанные."), [days, limit]),
                (_("Советы, что посмотреть"), "", [self._taste_row(d)])]

    # ---- голосовое управление ----------------------------------------------------------
    def _voice_page(self, page, d, switch, combo):
        """Всё о голосе в одном месте: слушать, отвечать, примеры, большая модель."""
        from . import say, speech
        app, s, key = self.app, self.app.settings, "audio-input-microphone-symbolic"
        redraw = lambda: key in d.boards and d.boards[key].queue_draw()
        on = switch("voice_on", _("Голосовое управление"), _("Микрофон у строк поиска, в боковой панели и по Ctrl+Shift+K"))
        on.connect("notify::active", lambda *_a: ([call() for call in app.watch_voice], redraw()))
        keep = switch("voice_keep", _("Беседа без нажатий"), _("После ответа снова слушает, пока вы не скажете «хватит» или не замолчите"))
        page(key, ("", "", [on, *self._ears_rows(d, redraw)] if speech.possible() else [Adw.ActionRow(title=_("Распознавание речи"), subtitle=_("На этом языке или компьютере пока не работает. Просьбы можно писать словами"))]),
             (_("Ответы вслух"), _("Если звука нет, нажмите «Послушать»: программа скажет, что мешает"), [*self._answer_rows(d, combo, redraw), keep] if say.possible() else [Adw.ActionRow(title=_("Не на чем проиграть звук"), subtitle=_("Установите пакет pipewire-bin или pulseaudio-utils"))]),
             (_("Что можно сказать"), _("Говорите своими словами. Нажмите на пример, чтобы попробовать"), self._sample_rows(d)),
             (_("Большая языковая модель (бета)"), _("Не обязательно. Помогает с вопросами, которых помощник не понял сам: например, найти фильм по описанию. Работает через Ollama или llama.cpp на вашем компьютере или в домашней сети, никуда больше вопросы не уходят. Модель может ошибаться."), self._brain_rows()))

    def _ears_rows(self, d, redraw):
        from . import speech
        app = self.app
        ears = Adw.ActionRow(title=_("Распознавание речи"))
        bar = Gtk.LevelBar(min_value=0, max_value=1, value=0, width_request=110, valign=Gtk.Align.CENTER, visible=False)
        button = Gtk.Button(valign=Gtk.Align.CENTER)

        def state(note=""):
            have = speech.ready()
            ears.set_subtitle(note or (_("Скачано, работает без интернета") if have else _("Не скачано")))
            button.set_label(_("Проверить микрофон") if have else _("Скачать"))
            redraw()

        def heard(m):
            if m.get("stage"):
                ears.set_subtitle(_("Говорите…") if m["stage"] == "listen" else _("Разбираю…"))
            if "level" in m:
                bar.set_value(m["level"])
            if m.get("done"):
                bar.set_visible(False)
                button.set_sensitive(True)
                state(f"{_('Микрофон не сработал')}: {m['error'][:110]}" if m.get("error") else f"{_('Слышу вас')}: «{m['raw']}»" if m.get("raw") else _("Ничего не расслышал. Проверьте, тот ли микрофон выбран в настройках звука Ubuntu"))

        def press(*_a):
            if not speech.ready():
                return voice.get_ears(app, d, lambda fine: state(), lambda part: ears.set_subtitle(f"{_('Скачиваю')}: {part * 100:.0f} %"))
            app.voice.stop()
            bar.set_visible(True)
            button.set_sensitive(False)
            app.work(["speech"], heard, lambda: button.set_sensitive(True))
        button.connect("clicked", press)
        ears.add_suffix(bar)
        ears.add_suffix(button)
        state()
        return [ears]

    def _answer_rows(self, d, combo, redraw):
        """Чем и когда отвечать вслух."""
        from . import say
        app, s = self.app, self.app.settings
        hello = lambda: app.voice.say(_("Здравствуйте! Подскажу, что посмотреть вечером."))
        how = combo("voice_answer", _("Отвечать вслух"), [("voice", _("На вопрос голосом")), ("always", _("Всегда")), ("off", _("Никогда"))], after=redraw)
        mine = lambda: say.ready()

        def chosen():
            app.voice.stop()
            state()
            hello() if mine() else voice.get_voice(app, d, lambda: (state(), hello()))
        who = combo("voice_id", _("Голос помощника"), say.voices(), after=chosen)
        loud = Adw.ActionRow(title=_("Громкость ответов"), subtitle=_("Пока звучит ответ, фильм и музыка становятся тише"))
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 20, 200, 10)
        scale.set_value(s["voice_loud"])
        scale.set_size_request(190, -1)
        scale.set_draw_value(True)
        scale.set_format_value_func(lambda _s, v: f"{v:.0f} %")
        scale.connect("value-changed", lambda r: s.put("voice_loud", int(r.get_value())))
        loud.add_suffix(scale)
        get = Adw.ActionRow(title=_("Голос для ответов"))
        button = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["suggested-action"])

        def state():
            have = mine()
            get.set_subtitle(f"{_('Скачан, работает без интернета. Голос искусственный')}: Supertonic 3" if have else _("Не скачан"))
            button.set_label(_("Замолчать") if app.voice.talking else _("Послушать") if have else _("Скачать"))
            redraw()

        def press(*_a):
            if app.voice.talking:
                return app.voice.stop()
            hello() if mine() else voice.get_voice(app, d, lambda: (state(), hello()))
        button.connect("clicked", press)
        app.voice.watchers.append(state)
        d.connect("closed", lambda *_a: state in app.voice.watchers and app.voice.watchers.remove(state))
        get.add_suffix(button)
        state()
        return [get, how, who, loud, *([self._go_row(d, _("Произношение"), _("Если слово звучит неправильно, покажите, как надо"), lambda: Words(self.app).present(self))] if base.language == "ru" else [])]

    def _sample_rows(self, d):
        rows = []
        for icon, title, words in (("media-playback-start-symbolic", _("Включить"), (_("Включи фильм Терминатор"), _("Включи Русское радио"), _("Включи канал Дискавери"), _("Продолжи фильм"))),
                                   ("starred-symbolic", _("Посоветовать"), (_("Посоветуй комедию девяностых"), _("Что-то похожее на Интерстеллар"), _("Что посмотреть без ужасов"), _("Другое"), _("Второй"))),
                                   ("dialog-information-symbolic", _("Спросить"), (_("Кто снял Дюну?"), _("О чём этот фильм?"), _("Что идёт на Первом канале?"), _("Когда будет футбол?"), _("Что за песня?"))),
                                   ("audio-volume-high-symbolic", _("Управлять"), (_("Громче"), _("Перемотай на пять минут"), _("Другая озвучка"), _("Включи субтитры"), _("Выключи через полчаса"), _("Запиши"))) ):
            line = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_top=4, margin_bottom=12, margin_start=14, margin_end=14)
            for text in words:
                b = Gtk.Button(label=text, css_classes=["mx-chip"])
                b.connect("clicked", lambda b: (d.close(), self.show_assist(b.get_label())))
                line.append(b)
            head = box(Gtk.Image(icon_name=icon), label(title, "mx-title"), spacing=10, margin_start=14, margin_top=12)
            rows.append(Adw.PreferencesRow(child=box(head, line, vertical=True, spacing=6), activatable=False, title=title))
        return rows

    def _brain_rows(self):
        from . import brain
        app, s = self.app, self.app.settings
        on = Adw.SwitchRow(title=_("Спрашивать модель"), subtitle=_("Выключено"), active=s["brain"] == "on")
        place = Adw.EntryRow(title=_("Адрес, если модель на другом компьютере"), text=s["brain_url"], show_apply_button=True)
        names = Adw.ComboRow(title=_("Модель"), visible=False)
        busy = {"fill": False}

        def look():
            on.set_subtitle(_("Ищу модель…"))
            app.background(lambda: brain.look(place.get_text().strip()), found)

        def found(r):
            url, rows = r
            s.put("brain_url", url)
            names.set_visible(bool(rows))
            if not rows:
                return on.set_subtitle(_("Модель не отвечает. Поставьте Ollama: sudo snap install ollama, затем: ollama pull qwen3:4b"))
            busy["fill"] = True
            names.set_model(Gtk.StringList.new(rows))
            at = rows.index(s["brain_model"]) if s["brain_model"] in rows else 0
            names.set_selected(at)
            busy["fill"] = False
            s.put("brain_model", rows[at])
            on.set_subtitle(f"{_('Подключена')}: {url.split('//')[-1]}")
        names.connect("notify::selected", lambda r, _p: busy["fill"] or r.get_selected_item() and s.put("brain_model", r.get_selected_item().get_string()))
        on.connect("notify::active", lambda r, _p: (s.put("brain", "on" if r.get_active() else "off"), look() if r.get_active() else on.set_subtitle(_("Выключено"))))
        place.connect("apply", lambda *_a: s["brain"] == "on" and look())
        if s["brain"] == "on":
            look()
        return [on, names, place]

    def _pod_page(self, page, d, switch, combo):
        """Подкасты: каталоги, проверка нового, загрузки, прослушивание."""
        from .pods import SPEEDS, speed_text
        app, s = self.app, self.app.settings
        seconds = lambda *n: [(x, f"{x} {_('с')}") for x in n]
        rows = []
        for icon, title, action in (("document-open-symbolic", _("Перенести подписки из другой программы (OPML)"), self.bring_podcasts), ("document-save-symbolic", _("Сохранить подписки в файл"), self.take_podcasts)):
            r = Adw.ButtonRow(title=title, start_icon_name=icon)
            r.connect("activated", lambda _r, a=action: (d.close(), a()))
            rows.append(r)
        page("mx-podcast-symbolic",
             ("", "", [switch("pod_on", _("Раздел «Подкасты»"), _("Показывать в боковой панели и проверять подписки"))]),
             (_("Новые выпуски"), "", [
                 combo("pod_hours", _("Проверять подписки"), [(1, _("Каждый час")), (3, _("Каждые 3 часа")), (12, _("Два раза в день")), (24, _("Раз в день")), (0, _("Только по кнопке"))]),
                 switch("pod_bell", _("Сообщать о новых выпусках")),
                 combo("pod_auto", _("Скачивать самой"), [(0, _("Никогда")), *((n, f"{_('Последние')} {n}") for n in (1, 3, 5))], _("У каждого подкаста можно выбрать своё"), app.pods.auto),
                 switch("pod_erase", _("Удалять файл, когда выпуск прослушан"), _("Сам выпуск и история остаются"))]),
             (_("Прослушивание"), "", [
                 combo("pod_speed", _("Скорость"), [(v, speed_text(v)) for v in SPEEDS], _("Для всех подкастов. Кнопка скорости в плеере запоминает своё для каждого")),
                 combo("pod_back", _("Кнопка назад"), seconds(5, 10, 15, 30)), combo("pod_ahead", _("Кнопка вперёд"), seconds(10, 15, 30, 45, 60)),
                 switch("pod_even", _("Выравнивать голоса"), _("Тихий гость и громкий ведущий звучат одинаково")), switch("pod_next", _("Сразу включать следующий выпуск"))]),
             (_("Вместе с телефоном"), _("Подписки и место, где вы остановились, будут одни и те же здесь и в AntennaPod, Kasts и других программах с gPodder. Нужен свой Nextcloud или сервер gpodder"), self._sync_rows(d)),
             (_("Где искать"), _("Сюда уходят только слова поиска. Подписки и история остаются на этом компьютере"), [switch("pod_apple", "Apple Podcasts", _("Самый большой каталог, из него же темы и популярное")), switch("pod_fyyd", "fyyd", _("Открытый каталог, силён в немецких подкастах"))]),
             (_("Подписки"), "", rows))

    def _sync_rows(self, d):
        """Обмен с телефоном: подключить, обменяться сейчас, отключить."""
        from .syncpage import Connect
        app, s = self.app, self.app.settings
        if not s["sync_kind"]:
            return [self._go_row(d, _("Подключить"), "Nextcloud, gpodder.net, oPodSync", lambda: Connect(app).present(self))]
        row = Adw.ActionRow(title=GLib.markup_escape_text(f"{s['sync_user']} · {s['sync_url'].split('://')[-1]}"))

        def look(text=""):
            when = s["sync_state"].get("when")
            row.set_subtitle(GLib.markup_escape_text(text or (f"{_('Не получилось')}: {app.pods.trouble}" if app.pods.trouble else f"{_('Обмен был')}: {day_name(when)}, {hhmm(when)}" if when else _("Обмена ещё не было"))))
        now = Gtk.Button(label=_("Обменяться"), valign=Gtk.Align.CENTER)

        def go(*_a):
            now.set_sensitive(False)
            look(_("Обмениваюсь…"))
            app.pods.sync(lambda _e: (now.set_sensitive(True), look()))
        now.connect("clicked", go)

        def off():
            for name in ("sync_kind", "sync_url", "sync_user", "sync_token"):
                s[name] = ""
            s["sync_state"] = {}
            s.save()
            app.pods.trouble = ""
            d.close()
            app.toast(_("Отключено. Подписки и места остались здесь"))
        row.add_suffix(now)
        row.add_suffix(icon_button("user-trash-symbolic", _("Отключить"), off, ["circular"]))
        look()
        return [row]

    def _taste_row(self, d):
        row = Adw.ActionRow(title=_("Мои вкусы"), subtitle=_("Любимые жанры и чего не предлагать"), activatable=True)
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.connect("activated", lambda *_a: advise.TasteDialog(self.app).present(d))
        return row

    def _subs_rows(self):
        from . import subs
        s = self.app.settings
        key = Adw.PasswordEntryRow(title=_("Ключ OpenSubtitles"), show_apply_button=True, text=s["subs_key"])
        key.connect("apply", lambda r: s.put("subs_key", r.get_text().strip()))
        name = Adw.EntryRow(title=_("Имя на сайте, не обязательно"), show_apply_button=True, text=s["subs_user"])
        name.connect("apply", lambda r: (s.put("subs_user", r.get_text().strip()), subs.session.pop("token", None)))
        secret = Adw.PasswordEntryRow(title=_("Пароль, не обязательно"), show_apply_button=True)

        def keep(r):
            kept = subs.keep_password(r.get_text())
            r.set_text("")
            self.app.toast(_("Пароль сохранён в хранилище паролей системы") if kept else _("Хранилище паролей недоступно: пароль действует до закрытия программы"))
        secret.connect("apply", keep)
        where = Adw.ActionRow(title=_("Получить бесплатный ключ"), subtitle=_("С именем и паролем загрузок в сутки больше"), activatable=True)
        where.add_suffix(Gtk.Image(icon_name="web-browser-symbolic"))
        where.connect("activated", lambda *_a: Gio.AppInfo.launch_default_for_uri(subs.SITE + "/consumers", None))
        return [key, name, secret, where]

    # ---- справка, отчёт, о программе --------------------------------------------------
    def show_help(self, topic="start"):
        from .help import HelpDialog
        HelpDialog(self, topic).present(self)

    def show_report(self):
        from .help import ReportDialog
        ReportDialog(self).present(self)

    def show_about(self):
        from .about import About
        About(self).present(self)

    def show_keys(self):
        from .help import keys_dialog
        keys_dialog(self).present(self)
