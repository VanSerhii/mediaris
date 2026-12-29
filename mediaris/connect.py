"""Окно подключения сервера: адрес, вход по паролю, по коду или через сайт Plex."""
from gi.repository import Adw, GLib, Gtk

from . import base, consent, servers
from .base import _
from .hub import ask
from .network import Badge, kind_name
from .servers import NetError
from .ui import box, label, pill, scrolled


class Connect(Adw.Dialog):
    HINTS = {"": "192.168.1.5", "jellyfin": "192.168.1.5", "emby": "192.168.1.5", "subsonic": "http://192.168.1.5:4533",
             "plex": "192.168.1.5", "share": "smb://192.168.1.5/films", "lampac": "192.168.1.5:9118"}

    def __init__(self, app, row=None):
        w = app.window
        super().__init__(title=_("Подключить сервер"), content_width=w.fitted(520, True), follows_content_size=False, content_height=w.fitted(560))
        self.app, self.hub, self.gone = app, app.hub, False
        self.row = dict(row or {"kind": "", "name": "", "url": "", "extra": {}})
        self.timer = 0
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vexpand=True, vhomogeneous=False)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.connect("closed", lambda *_a: self._stop())
        kind = self.row["kind"]
        if kind == "plex":
            self._plex()
            if self.row["url"]:  # пока вы читаете, пробуем войти по-домашнему, без учётной записи
                self._plex_local(True)
        elif kind == "dlna":
            self._save(self.row)
        elif kind == "share" and self.row["url"]:
            self._address()
        elif kind == "lampac" and self.row["url"]:
            self._lampac()
        elif self.row["url"]:
            self._login()
        elif kind:
            self._address()
        else:
            self._choice()

    def _stop(self):
        self.gone = True
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _show(self, *children, icon=None, title="", text=""):
        """Новый шаг въезжает справа."""
        page = box(vertical=True, spacing=16, margin_start=28, margin_end=28, margin_bottom=26, margin_top=4)
        if icon:
            icon.set_margin_bottom(2)
            page.append(icon)
        page.append(label(title, "mx-h1", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER))
        if text:
            page.append(label(text, "mx-soft", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER))
        for child in children:
            page.append(child)
        area = scrolled(page)
        self.stack.add_child(area)
        self.stack.set_visible_child(area)
        return page

    # ---- выбор вида ----------------------------------------------------------------
    def _choice(self):
        entry = self._entry()
        rows = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        for kind, text in (("plex", _("Через сайт Plex, без пароля в программе")), ("jellyfin", _("По коду или паролю")), ("emby", _("По имени и паролю")),
                           ("lampac", _("Дома по адресу или по ссылке владельца")), ("subsonic", _("Домашняя музыка")), ("share", "SMB, NFS, SFTP, FTP, WebDAV")):
            if kind == "lampac" and not base.lampa():
                continue
            line = Adw.ActionRow(title=kind_name(kind), subtitle=text, activatable=True)
            line.add_prefix(Badge(kind, 34))
            line.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            line.connect("activated", lambda _r, k=kind: (self.row.update(kind=k), self._plex() if k == "plex" else self._address()))
            rows.append(line)
        self._show(entry, label(_("или выберите сами"), "mx-note", xalign=.5), rows, title=_("Адрес сервера"),
                   text=_("Достаточно IP-адреса: какой это сервер и на каком он порту, программа выяснит сама"))
        self.entry.grab_focus()

    def _entry(self):
        self.entry = Gtk.Entry(placeholder_text=self.HINTS.get(self.row["kind"], ""), text=self.row["url"], css_classes=["mx-search"], hexpand=True,
                               input_purpose=Gtk.InputPurpose.URL)
        self.go = Gtk.Button(icon_name="go-next-symbolic", css_classes=["suggested-action", "circular", "mx-go"], valign=Gtk.Align.CENTER, tooltip_text=_("Дальше"))
        self.error = label("", "error", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER, visible=False)
        self.trust = Gtk.CheckButton(label=_("Доверять этому серверу (свой сертификат)"), visible=False, halign=Gtk.Align.CENTER)
        self.entry.connect("activate", lambda *_a: self._identify())
        self.go.connect("clicked", lambda *_a: self._identify())
        return box(box(self.entry, self.go, spacing=10), self.error, self.trust, vertical=True, spacing=10)

    def _address(self):
        kind = self.row["kind"]
        texts = {"share": _("Адрес папки: smb:// для Windows и NAS, nfs://, sftp://, ftp:// или dav://. Пароль спросит и сохранит сам GNOME."),
                 "lampac": _("Дома хватит IP-адреса. Для сервера в интернете вставьте ссылку целиком, вместе с ключом: такую же дают для Lampa, например "
                             "http://сервер:9118/online/js/КЛЮЧ"),
                 "plex": _("Адрес Plex в вашей сети. Входить на сайт для этого не нужно, если сервер разрешает доступ из дома.")}
        notes = [label(consent.short(), "mx-note", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER)] if kind == "lampac" else []
        self._show(self._entry(), *notes, icon=Badge(kind, 72), title=kind_name(kind),
                   text=texts.get(kind) or _("Достаточно IP-адреса: порт программа найдёт сама"))
        self.entry.grab_focus()

    def _say(self, text, ssl=False):
        self.error.set_label(text)
        self.error.set_visible(bool(text))
        if ssl:
            self.trust.set_visible(True)

    def _busy(self, on):
        self.go.set_sensitive(not on)
        if on:
            self.go.set_child(Adw.Spinner())
        else:
            self.go.set_icon_name("go-next-symbolic")

    def _identify(self):
        text = self.entry.get_text().strip()
        if not text:
            return
        self._say("")
        self._busy(True)
        loose = self.trust.get_active()

        def done(found):
            if self.gone:
                return
            self._busy(False)
            self.row = {"extra": {}, **found, "name": self.row.get("name") or found["name"]}
            if found["kind"] == "share":
                self._share()
            elif found["kind"] == "plex":
                self._plex_local()
            elif found["kind"] == "lampac":
                self._lampac()
            else:
                self._login()

        def fail(error):
            if not self.gone:
                self._busy(False)
                self._say(str(error), error.ssl)
        ask(self.app, lambda: servers.identify(text, self.hub.client, loose, self.row["kind"]), done, fail)

    # ---- вход ------------------------------------------------------------------------
    def _login(self):
        row, kind = self.row, self.row["kind"]
        user, password = Adw.EntryRow(title=_("Имя пользователя")), Adw.PasswordEntryRow(title=_("Пароль"))
        group = Adw.PreferencesGroup()
        group.add(user)
        group.add(password)
        self.error = label("", "error", wrap=True, xalign=.5, visible=False)
        button = pill(_("Войти"), lambda: enter(), "suggested-action")
        button.set_halign(Gtk.Align.CENTER)
        code = box(vertical=True, spacing=6, visible=False)

        def enter(*_a):
            name, secret = user.get_text().strip(), password.get_text()
            if not name:
                return user.grab_focus()
            button.set_sensitive(False)
            self.error.set_visible(False)

            def work():
                if kind == "subsonic":
                    server = servers.make({**row, "id": 0, "user": name, "token": servers.Subsonic.seal(secret)}, self.hub.client)
                    server.ping()
                else:
                    server = servers.make({**row, "id": 0}, self.hub.client)
                    server.login(name, secret)
                return server

            def fail(error):
                if not self.gone:
                    button.set_sensitive(True)
                    self._say(str(error))
            ask(self.app, work, self._good, fail)
        user.connect("entry-activated", lambda *_a: password.grab_focus())
        password.connect("entry-activated", enter)
        self._show(code, group, self.error, button, icon=Badge(kind, 72), title=row["name"] or kind_name(kind), text=row["url"].split("://")[-1])
        user.grab_focus()
        if kind != "jellyfin":
            return

        def quick(found):  # сервер разрешает вход по коду: показываем его сразу, пароль можно не вводить
            server, answer = found
            if self.gone or not answer:
                return
            digits = label(" ".join((answer[0][:3], answer[0][3:])), "mx-code", xalign=.5, selectable=True)
            for child in (label(_("Введите этот код в Jellyfin, где вы уже вошли: профиль, «Быстрое подключение»"), "mx-soft", wrap=True, xalign=.5,
                                justify=Gtk.Justification.CENTER), digits, label(_("или войдите по паролю"), "mx-note", xalign=.5, margin_top=8)):
                code.append(child)
            code.set_visible(True)

            def poll():
                ask(self.app, lambda: server.quick_done(answer[1]), lambda yes: (self._good(server) if yes else self._again(poll, 2))
                    if not self.gone else None, lambda _e: self._again(poll, 4))
            poll()

        def begin():
            server = servers.make({**row, "id": 0}, self.hub.client)
            return server, server.quick()
        ask(self.app, begin, quick, lambda _e: None)

    def _again(self, call, seconds):
        if not self.gone:
            def go():
                self.timer = 0
                call()
                return False
            self.timer = GLib.timeout_add_seconds(seconds, go)

    def _good(self, server):
        if self.gone:
            return
        self._save({"kind": server.kind, "name": server.name, "url": server.url, "user": server.user, "token": server.token, "extra": server.extra})

    def _save(self, *rows):
        self.gone = True
        for row in rows:
            self.hub.add(row)
        self.app.toast(f"{_('Подключено')}: {', '.join(r['name'] for r in rows)}")
        GLib.idle_add(lambda: self.close() and False)
        self.app.window.go("net")

    # ---- Lampac: ключ нужен не всегда ----------------------------------------------
    def _lampac(self):
        def work():
            server = servers.make({"id": 0, "token": "", **self.row}, self.hub.client)
            server.ping()
            return server

        def fail(error):
            if self.gone:
                return
            if error.code == 401:
                return self._key(str(error))
            self._show(pill(_("Повторить"), self._lampac), pill(_("Другой адрес"), self._address, "flat"), icon=Badge("lampac", 72),
                       title=_("Не получилось"), text=str(error))
        self._show(Adw.Spinner(width_request=36, height_request=36, halign=Gtk.Align.CENTER), icon=Badge("lampac", 72), title=self.row["name"] or "Lampac",
                   text=self.row["url"].split("://")[-1])
        ask(self.app, work, self._good, fail)

    def _key(self, text):
        entry = Adw.PasswordEntryRow(title=_("Ключ доступа, логин или почта"))
        entry.set_text(self.row.get("token") or "")
        group = Adw.PreferencesGroup()
        group.add(entry)

        def go(*_a):
            if entry.get_text().strip():
                self.row["token"] = entry.get_text().strip()
                self._lampac()
        entry.connect("entry-activated", go)
        button = pill(_("Войти"), go, "suggested-action")
        button.set_halign(Gtk.Align.CENTER)
        self._show(group, button, icon=Badge("lampac", 72), title=_("Сервер просит ключ"), text=f"{text}\n\n" + _("Ключ выдаёт владелец сервера."))
        entry.grab_focus()

    # ---- общая папка --------------------------------------------------------------------
    def _share(self):
        self._busy(True)

        def done(text):
            if self.gone:
                return
            self._busy(False)
            if text:
                return self._say(text)
            self._save(self.row)
        self.hub.mount(self.row["url"], done) if not self.row["url"].startswith("file:") else done("")

    # ---- Plex ------------------------------------------------------------------------------
    def _plex(self):
        state = label("", "mx-soft", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER)
        spin = Adw.Spinner(width_request=28, height_request=28, halign=Gtk.Align.CENTER, visible=False)
        button = pill(_("Войти через сайт Plex"), lambda: begin(), "suggested-action", icon="web-browser-symbolic")
        button.set_halign(Gtk.Align.CENTER)
        link = Gtk.Button(label=_("Подключить по адресу"), css_classes=["flat"], halign=Gtk.Align.CENTER)
        link.connect("clicked", lambda *_a: self._address())
        self._show(button, spin, state, link, icon=Badge("plex", 72), title="Plex",
                   text=_("Откроется сайт Plex. Разрешите там доступ, и серверы появятся здесь сами. Пароль программа не видит."))

        def fail(error):
            if not self.gone:
                spin.set_visible(False)
                button.set_sensitive(True)
                state.set_label(str(error))

        def begin():
            button.set_sensitive(False)
            spin.set_visible(True)
            state.set_label("")
            ask(self.app, lambda: servers.PlexLogin(self.hub.client), wait, fail)

        def wait(login):
            if self.gone:
                return
            Gtk.UriLauncher(uri=login.page).launch(self.app.window, None, None)
            state.set_label(_("Жду разрешения на сайте…"))

            def poll():
                def got(token):
                    if self.gone:
                        return
                    if not token:
                        return self._again(poll, 2)
                    state.set_label(_("Ищу ваши серверы…"))
                    ask(self.app, lambda: login.servers(token), have, fail)
                ask(self.app, login.token, got, lambda e: self._again(poll, 5) if not e.code else fail(e))
            poll()

        def have(rows):
            if self.gone:
                return
            if not rows:
                return fail(NetError(_("В этой учётной записи нет ни одного сервера")))
            self._save(*rows)

    def _plex_local(self, quiet=False):
        """Сервер в своей сети может пускать и без учётной записи."""
        def work():
            server = servers.make({**self.row, "id": 0}, self.hub.client)
            server.ping()
            return server
        ask(self.app, work, self._good, lambda _e: None if self.gone or quiet else self._plex())
