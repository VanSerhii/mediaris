"""Окно подключения синхронизации подкастов."""
import time

from gi.repository import Adw, GLib, Gtk

from . import sync
from .base import _
from .net import NetError


class Connect(Adw.PreferencesDialog):
    __gtype_name__ = "MxSyncConnect"

    def __init__(self, app):
        super().__init__(title=_("Подкасты вместе с телефоном"), content_width=app.window.fitted(560, True), content_height=app.window.fitted(620))
        self.app, self.open = app, True
        self.connect("closed", lambda *_a: setattr(self, "open", False))
        page = Adw.PreferencesPage()
        what = Adw.PreferencesGroup(description=_("На телефоне в AntennaPod выберите тот же сервер: «Настройки», «Синхронизация»."))
        self.kinds = ["nextcloud", "gpodder"]
        self.kind = Adw.ComboRow(title=_("Сервер"), model=Gtk.StringList.new([_("Nextcloud с приложением gPodder Sync"), _("gpodder.net или свой сервер gpodder")]))
        self.kind.connect("notify::selected", lambda *_a: self.look())
        self.url = Adw.EntryRow(title=_("Адрес"))
        self.url.connect("changed", lambda *_a: self.look())
        what.add(self.kind)
        what.add(self.url)
        self.easy = Adw.PreferencesGroup()
        self.web = Adw.ButtonRow(title=_("Войти через браузер"))
        self.web.add_css_class("suggested-action")  # свои классы строки не затираем
        self.web.connect("activated", lambda *_a: self.browser())
        self.easy.add(self.web)
        self.hand = Adw.PreferencesGroup(title=_("Или имя и пароль"))
        self.user, self.word = Adw.EntryRow(title=_("Имя")), Adw.PasswordEntryRow(title=_("Пароль"))
        self.go = Adw.ButtonRow(title=_("Подключить"))
        self.go.connect("activated", lambda *_a: self.try_(self.url.get_text(), self.user.get_text().strip(), self.word.get_text()))
        for row in (self.user, self.word, self.go):
            row.connect("changed", lambda *_a: self.look()) if row is not self.go else None
            self.hand.add(row)
        self.state = Adw.PreferencesGroup()
        for g in (what, self.easy, self.hand, self.state):
            page.add(g)
        self.add(page)
        self.look()

    def look(self, note=None):
        cloud, url = self.kind.get_selected() == 0, sync.tidy_url(self.url.get_text())
        if not cloud and not self.url.get_text():
            self.url.set_text("https://gpodder.net")
            return
        if cloud and self.url.get_text() == "https://gpodder.net":
            self.url.set_text("")
            return
        self.easy.set_visible(cloud)
        self.hand.set_title(_("Или имя и пароль приложения") if cloud else _("Имя и пароль"))
        self.web.set_sensitive(bool(url))
        self.go.set_sensitive(bool(url and self.user.get_text().strip() and self.word.get_text()))
        self.state.set_description(note if note is not None else _("Адрес начинается с http://: пароль пойдёт по интернету без шифрования") if url and sync.open_way(url) else "")

    def browser(self):
        """Nextcloud сам спросит пароль у себя на странице, программа его не видит."""
        url = self.url.get_text()
        self.web.set_sensitive(False)

        def work():
            try:
                return sync.begin(url), ""
            except NetError as error:
                return None, str(error)

        def began(result):
            found, wrong = result
            if not found:
                return self.look(wrong)
            page, where, token = found
            Gtk.UriLauncher(uri=page).launch(self.app.window, None, None)
            self.look(_("Подтвердите вход в браузере. Это окно не закрывайте"))
            self.web.set_sensitive(False)
            self._wait(where, token, time.monotonic() + 1100)
        self.app.background(work, began)

    def _wait(self, where, token, until):
        def work():
            try:
                return sync.poll(where, token), ""
            except NetError as error:
                return None, str(error)

        def got(result):
            found, wrong = result
            if not self.open:
                return
            if found:
                return self.try_(*found)
            if wrong or time.monotonic() > until:
                return self.look(wrong or _("Время на вход вышло, попробуйте ещё раз"))
            GLib.timeout_add_seconds(2, lambda: self._wait(where, token, until) or False)
        self.app.background(work, got)

    def try_(self, url, user, word):
        kind = self.kinds[self.kind.get_selected()]
        self.go.set_sensitive(False)
        self.look(_("Проверяю…"))

        def work():
            try:
                sync.Server(kind, url, user, word).hello()
                return ""
            except NetError as error:
                return _("Адрес не найден. Проверьте адрес и приложение gPodder Sync на сервере") if error.code == 404 else str(error)

        def done(wrong):
            if wrong:
                return self.look(wrong)
            s, app = self.app.settings, self.app
            for name, value in (("sync_url", sync.tidy_url(url)), ("sync_user", user), ("sync_token", word), ("sync_state", {}), ("sync_kind", kind)):
                s[name] = value
            s.save()
            self.close()
            app.toast(_("Подключено, обмениваюсь…"))
            app.pods.sync(lambda e: app.toast(f"{_('Не получилось')}: {e}" if e else _("Подкасты теперь вместе с телефоном")))
        self.app.background(work, done)
