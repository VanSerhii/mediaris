"""Предупреждение: своих каналов, плейлистов и источников в программе нет, за подключённое отвечает пользователь."""
from gi.repository import Adw, GLib, Gtk

from . import APP_ID, base
from .base import _
from .ui import box, label, pill, scrolled

VERSION = 1  # поменяется смысл текста - увеличить, и программа спросит снова


def short():
    """Одна строка для мест, где что-то подключают."""
    return _("Плейлистов и источников в программе нет. Вы находите их сами и сами отвечаете за то, что подключаете.")


def points():
    lampa = [("mx-film-symbolic", _("Серверов и источников для Lampa в программе нет"), _("Она открывает сервер, адрес которого указали вы. Что на нём есть, решает его владелец."))] if base.lampa() else []
    return [("mx-tv-symbolic", _("Плейлистов для ТВ в программе нет"), _("Mediaris - только проигрыватель. Список каналов даёт ваш оператор или вы находите его сами.")),
            *lampa,
            ("security-high-symbolic", _("Ответственность на вас"), _("Подключайте только то, что вам разрешено смотреть. За выбор источников и соблюдение законов вашей страны отвечаете вы, "
                                                                     "а не автор программы."))]


def rows():
    body = box(vertical=True, spacing=16)
    for icon, title, text in points():
        body.append(box(Gtk.Image(icon_name=icon, pixel_size=24, css_classes=["accent"], valign=Gtk.Align.START, margin_top=2),
                        box(label(title, "mx-h2", wrap=True), label(text, "mx-step", wrap=True), vertical=True, spacing=3, hexpand=True), spacing=16))
    return body


class Consent(Adw.Dialog):
    """Показывается один раз, до первого использования. Закрыть можно только ответом."""
    __gtype_name__ = "MxConsent"

    def __init__(self, app):
        super().__init__(title=_("Прежде чем начать"), content_width=560, can_close=False)
        self.app = app
        agree = Gtk.CheckButton(label=_("Понимаю и принимаю ответственность на себя"))
        agree.get_last_child().set_wrap(True)
        go, leave = pill(_("Продолжить"), self._yes, "suggested-action"), pill(_("Выйти"), self._no)
        go.set_sensitive(False)
        agree.connect("toggled", lambda b: go.set_sensitive(b.get_active()))
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, align=.5, halign=Gtk.Align.CENTER)
        buttons.append(leave)
        buttons.append(go)
        self.agree, self.go = agree, go
        self.set_child(scrolled(box(Gtk.Image(icon_name=APP_ID, pixel_size=72), label(_("Прежде чем начать"), "mx-big", xalign=.5, wrap=True), rows(),
                                    box(agree, classes=["mx-tip"]), buttons, vertical=True, spacing=20, margin_top=26, margin_bottom=26, margin_start=26, margin_end=26)))
        self.set_follows_content_size(False)
        self.set_content_height(610)

    def _yes(self):
        self.app.settings.put("terms", VERSION)
        self.app.settings.save()
        self.force_close()

    def _no(self):
        self.force_close()
        GLib.idle_add(self.app.leave)


def ask(app, window):
    """Спрашивает, если ещё не ответили. Окно одно, даже если открыты и основное, и Lampa."""
    if app.settings["terms"] >= VERSION or app.consent:
        return
    app.consent = Consent(app)
    app.consent.connect("closed", lambda *_a: setattr(app, "consent", None))
    app.consent.present(window)
