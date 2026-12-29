"""Окна: разделы панели, сохранить всё в файл, вернуть из файла."""

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import backup, base
from .base import _, hhmm, plural
from .side import NAV
from .ui import icon_button


def section_names():
    return {name: (_(text), icon) for name, icon, text in NAV} | {"lampa": ("Lampa", "mx-lampa-symbolic")}


class Sections(Adw.PreferencesDialog):
    """Какие разделы видны и в каком порядке. Лишнее убирается отовсюду: из панели и с главной."""
    __gtype_name__ = "MxSections"

    def __init__(self, app):
        super().__init__(title=_("Разделы"), content_width=app.window.fitted(560, True), content_height=app.window.fitted(720))
        self.app, self.rows = app, []
        self.group = Adw.PreferencesGroup(description=_("Выключенный раздел исчезнет из панели и с главной. Файлы, каналы и подписки останутся, вернуть его можно в любой момент"))
        again = Adw.ButtonRow(title=_("Обычный порядок"), start_icon_name="edit-undo-symbolic")
        again.connect("activated", lambda *_a: (app.settings.put("nav_order", []), self.fill()))
        last = Adw.PreferencesGroup()
        last.add(again)
        page = Adw.PreferencesPage()
        page.add(self.group)
        page.add(last)
        self.add(page)
        self.fill()

    def fill(self):
        s, names = self.app.settings, section_names()
        for row in self.rows:
            self.group.remove(row)
        self.rows, order = [], base.sections(s)[1:]
        for i, name in enumerate(order):
            title, icon = names[name]
            row = Adw.ActionRow(title=title)
            row.add_prefix(Gtk.Image(icon_name=icon))
            row.add_prefix(Gtk.Image(icon_name="list-drag-handle-symbolic", css_classes=["dim-label"]))
            up = icon_button("go-up-symbolic", _("Поднять выше"), lambda i=i: self.move(i, i - 1), ["circular"], sensitive=i > 0)
            down = icon_button("go-down-symbolic", _("Опустить ниже"), lambda i=i: self.move(i, i + 1), ["circular"], sensitive=i + 1 < len(order))
            show = Gtk.Switch(active=base.shows(s, name), valign=Gtk.Align.CENTER, margin_start=8, tooltip_text=_("Показывать"))
            show.connect("notify::active", lambda w, _p, n=name: base.show_section(s, n, w.get_active()))
            for part in (up, down, show):
                row.add_suffix(part)
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect("prepare", lambda _d, _x, _y, n=name: Gdk.ContentProvider.new_for_value(n))
            drag.connect("drag-begin", lambda d, _g, r=row: d.set_icon(Gtk.WidgetPaintable.new(r), 20, 20))
            row.add_controller(drag)
            target = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
            target.connect("drop", lambda _t, what, _x, _y, i=i: what in base.sections(s)[1:] and (self.move(base.sections(s)[1:].index(what), i) or True))
            row.add_controller(target)
            self.group.add(row)
            self.rows.append(row)

    def move(self, old, new):
        order = base.sections(self.app.settings)[1:]
        if old != new and 0 <= new < len(order):
            order.insert(new, order.pop(old))
            self.app.settings.put("nav_order", order)
            self.fill()


def counts_text(counts):
    """«2 сервера, 1 список ТВ, 14 подкастов»."""
    forms = {"servers": ("сервер", "сервера", "серверов"), "tv": ("список каналов", "списка каналов", "списков каналов"), "pods": ("подкаст", "подкаста", "подкастов"),
             "books": ("книга", "книги", "книг"), "lists": ("плейлист", "плейлиста", "плейлистов")}
    out = [plural(counts[k], *forms[k]) for k in forms if counts.get(k)]
    if counts.get("loved"):
        out.append(f"{_('любимого')}: {counts['loved']}")
    return ", ".join(out)


def _pick(window, save, title, name="", done=None):
    chooser = Gtk.FileDialog(title=title, initial_name=name or None)
    kind = Gtk.FileFilter(name=_("Перенос Mediaris"))
    kind.add_suffix("mediaris")
    store = Gio.ListStore(item_type=Gtk.FileFilter)
    store.append(kind)
    chooser.set_filters(store)

    def got(d, result):
        try:
            path = (d.save_finish if save else d.open_finish)(result).get_path()
        except GLib.Error:
            return
        if path:
            done(path)
    (chooser.save if save else chooser.open)(window, None, got)


class SaveAll(Adw.PreferencesDialog):
    """Что положить в файл и закрывать ли его паролем."""
    __gtype_name__ = "MxSaveAll"

    def __init__(self, app):
        super().__init__(title=_("Сохранить всё в файл"), content_width=app.window.fitted(540, True), content_height=app.window.fitted(640))
        self.app = app
        page = Adw.PreferencesPage()
        what = Adw.PreferencesGroup(description=_("В файл войдут настройки, разделы, подписки и места в подкастах и книгах, плейлисты, любимое, история и закладки. "
                                                  "Сами фильмы, песни и записи не копируются."))
        self.keys = Adw.SwitchRow(title=_("Серверы и списки каналов"), subtitle=_("Вместе с адресами, паролями и ключами: на новом месте всё заработает сразу"), active=True)
        what.add(self.keys)
        lock = Adw.PreferencesGroup(title=_("Пароль"), description=_("С паролем файл шифруется, и без него его не откроет никто. Забытый пароль восстановить нельзя"))
        self.one, self.two = Adw.PasswordEntryRow(title=_("Пароль, не обязательно")), Adw.PasswordEntryRow(title=_("Ещё раз"))
        self.two.set_visible(False)
        self.warn = Adw.ActionRow(title=_("Без пароля файл прочитает любой, кто его получит"), css_classes=["mx-warnrow"])
        self.warn.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
        for row in (self.one, self.two, self.warn):
            lock.add(row)
        go = Adw.PreferencesGroup()
        self.go = Adw.ButtonRow(title=_("Сохранить…"), start_icon_name="document-save-symbolic")
        self.go.add_css_class("suggested-action")  # свои классы строки не затираем
        self.go.connect("activated", lambda *_a: self.save())
        go.add(self.go)
        for g in (what, lock, go):
            page.add(g)
        self.add(page)
        for row, signal in ((self.one, "changed"), (self.two, "changed"), (self.keys, "notify::active")):
            row.connect(signal, lambda *_a: self.look())
        self.look()

    def look(self):
        word = self.one.get_text()
        self.two.set_visible(bool(word))
        self.warn.set_visible(not word and self.keys.get_active())
        same = word == self.two.get_text()
        (self.two.remove_css_class if same or not self.two.get_text() else self.two.add_css_class)("error")
        self.go.set_sensitive(not word or same)

    def save(self):
        _pick(self.app.window, True, _("Сохранить всё в файл"), backup.usual_name(), self.write)

    def write(self, path):
        app, keys, word = self.app, self.keys.get_active(), self.one.get_text()
        path = path if path.endswith(".mediaris") else path + ".mediaris"
        app.save_position()
        settings = dict(app.settings)
        self.go.set_sensitive(False)

        def work():
            try:
                return backup.save(path, app.db.path, settings, keys, word), ""
            except (OSError, backup.Trouble) as error:
                return None, str(error)

        def done(result):
            counts, wrong = result
            self.go.set_sensitive(True)
            if wrong:
                return self.add_toast(Adw.Toast(title=GLib.markup_escape_text(wrong)))
            self.close()
            app.toast(f"{_('Сохранено')}: {counts_text(counts) or _('настройки')}", _("Показать"), lambda: app.show_file(path))
        app.background(work, done)


def bring(app, path="", password="", wrong=""):
    """Выбрать файл, показать, что в нём, и после согласия перезапуститься уже с ним."""
    w = app.window
    if not path:
        return _pick(w, False, _("Вернуть из файла"), done=lambda p: bring(app, p))
    if backup.locked(path) and not password:
        return _ask(app, path, wrong)
    try:
        about, _data = backup.look(path, password)
    except backup.Trouble as error:
        return _ask(app, path, str(error)) if backup.locked(path) else _say(w, _("Не получилось"), str(error))
    if app.db.value("SELECT 1 FROM timers WHERE state='work' LIMIT 1"):
        return _say(w, _("Сейчас идёт запись"), _("Дождитесь её конца: при переносе программа перезапустится."))
    from .dialogs import day_name
    text = f"{day_name(about['made'])}, {hhmm(about['made'])} · {about.get('host') or ''} · Mediaris {about['version']}\n\n{counts_text(about['counts']) or _('настройки')}."
    text += "" if about.get("keys", True) else "\n\n" + _("Серверы и списки каналов в этот файл не сохраняли, их нужно будет подключить заново.")
    text += "\n\n" + _("Всё это встанет вместо того, что есть сейчас, и программа перезапустится. Нынешнее состояние сохранится, его можно вернуть в настройках.")
    d = Adw.AlertDialog(heading=_("Вернуть из файла?"), body=text)
    d.add_response("no", _("Отмена"))
    d.add_response("yes", _("Вернуть"))
    d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
    d.set_close_response("no")

    def answer(_d, what):
        if what != "yes":
            return

        def work():
            try:
                backup.prepare(path, password)
                return ""
            except (OSError, ValueError, backup.Trouble) as error:
                return str(error)
        app.background(work, lambda e: _say(w, _("Не получилось"), e) if e else app.open_again())
    d.connect("response", answer)
    d.present(w)


def _say(window, title, text):
    d = Adw.AlertDialog(heading=title, body=text)
    d.add_response("ok", _("Понятно"))
    d.present(window)


def _ask(app, path, wrong=""):
    entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True, placeholder_text=_("Пароль"))
    d = Adw.AlertDialog(heading=_("Файл закрыт паролем"), body=wrong or _("Введите пароль, с которым его сохраняли."), extra_child=entry)
    d.add_response("no", _("Отмена"))
    d.add_response("yes", _("Открыть"))
    d.set_default_response("yes")
    d.set_close_response("no")
    d.connect("response", lambda _d, what: what == "yes" and entry.get_text() and GLib.idle_add(lambda word=entry.get_text(): bring(app, path, word) and False))
    d.present(app.window)
    entry.grab_focus()


def undo(app):
    if app.db.value("SELECT 1 FROM timers WHERE state='work' LIMIT 1"):
        return _say(app.window, _("Сейчас идёт запись"), _("Дождитесь её конца: при переносе программа перезапустится."))
    try:
        backup.undo()
    except OSError as error:
        return _say(app.window, _("Не получилось"), str(error))
    app.open_again()
