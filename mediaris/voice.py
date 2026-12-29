"""Микрофон у строк поиска. Само распознавание - в speech.py, в отдельном процессе."""
import re

from gi.repository import Adw, Gtk

from . import say, speech
from .base import _
from .ui import box


def beside(app, entry, small=False):
    """Строка поиска вместе с микрофоном. Где голос не работает, остаётся одна строка."""
    entry.wish, entry.raw, entry.spoken, entry.mic = "", "", False, None
    if not speech.possible():
        return entry
    entry.mic = Mic(app, entry, small)
    entry.set_hexpand(True)
    if small:
        return box(entry, entry.mic, spacing=6, hexpand=True)
    return box(entry, entry.mic, spacing=10, hexpand=True)


def go_on(app):
    """Продолжить то, что остановили, пока человек говорил."""
    held, app.held = getattr(app, "held", None), None
    if held is not None and app.player.current is held and app.player.paused:
        app.player.resume()


def get_voice(app, parent, after=None):
    """Скачать голос для ответов, спросив разрешения."""
    size = say.weight()
    d = Adw.AlertDialog(heading=_("Ответ голосом"), body=_("Речь создаётся на вашем компьютере и никуда не отправляется. Один раз нужно скачать {n} МБ. Голос можно удалить в «Настройках».").format(n=size))
    d.add_response("no", _("Отмена"))
    d.add_response("yes", _("Скачать"))
    d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
    d.set_close_response("no")

    def got(m):
        if m.get("part"):
            app.progress(_("Скачиваю голос"), m["part"])
        if m.get("done"):
            app.progress()
            app.toast(m.get("error") or _("Голос готов"))
            if not m.get("error") and after:
                after()

    def answer(_d, r):
        if r == "yes":
            app.progress(_("Скачиваю голос"), 0)
            app.toast(_("Скачиваю голос") + "…")
            app.work(["say-get"], got, app.progress)
    d.connect("response", answer)
    d.present(parent)


def get_ears(app, parent, after, tell=None):
    """Скачать распознавание речи, спросив разрешения. after(получилось), tell(доля)."""
    if app.busy.get("speech"):
        return app.toast(_("Голосовой поиск уже скачивается"))
    d = Adw.AlertDialog(heading=_("Голосовой поиск"), body=_("Речь распознаётся на вашем компьютере и никуда не отправляется. Один раз нужно скачать движок и языковую модель: {n} МБ. Их можно удалить в «Настройках».").format(n=speech.weight()))
    d.add_response("no", _("Отмена"))
    d.add_response("yes", _("Скачать"))
    d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
    d.set_close_response("no")
    state = {}

    def got(m):
        if m.get("part") and tell:
            tell(m["part"])
        if m.get("done"):
            state["done"] = True
            app.busy.pop("speech", None)
            if m.get("error"):
                app.toast(m["error"])
            after(not m.get("error"))

    def end():
        if not state.get("done"):
            app.busy.pop("speech", None)
            after(False)

    def answer(_d, r):
        if r == "yes":
            app.busy["speech"] = True
            if tell:
                tell(0)
            app.work(["speech-get"], got, end)
    d.connect("response", answer)
    d.present(parent)


class Mic(Gtk.Button):
    """Микрофон у строки поиска: сказали название, и оно уже в строке."""
    __gtype_name__ = "MxMic"
    heard = None  # кому ещё показывать, как идёт разговор

    def __init__(self, app, entry, small=False):
        self.size = 16 if small else 20
        self.icon = Gtk.Image(icon_name="audio-input-microphone-symbolic", pixel_size=self.size)
        super().__init__(child=self.icon, css_classes=["circular", "mx-mic"] + (["mx-micsmall"] if small else []), tooltip_text=_("Найти голосом"), valign=Gtk.Align.CENTER, visible=False)
        self.app, self.entry, self.job, self.usual = app, entry, None, entry.get_placeholder_text()
        entry.connect("notify::visible", lambda *_a: self.look())
        app.watch_voice.append(self.look)
        self.look()
        self.connect("clicked", lambda *_a: self._press())
        self.connect("unmap", lambda *_a: self.stop())

    def look(self):
        self.set_visible(self.entry.get_visible() and self.app.settings["voice_on"])

    def _press(self):
        if self.job:
            return self.stop()
        if speech.ready():
            return self.listen()
        if self.app.busy.get("speech"):  # уже качается с другого микрофона
            return self.app.toast(_("Голосовой поиск уже скачивается"))
        self.app.busy.pop("speech", None)

        def tell(part):
            self.entry.set_placeholder_text(f"{_('Скачиваю голосовой поиск')}: {part * 100:.0f} %")
        get_ears(self.app, self, lambda fine: (self.entry.set_placeholder_text(self.usual), fine and self.app.toast(_("Готово. Нажмите на микрофон и скажите название"))), tell)

    def _screen(self):
        """Афиша с роликом на той же странице, если она есть."""
        page = self.get_parent()
        while page and not hasattr(page, "poster"):
            page = page.get_parent()
        return page and page.poster and getattr(page.poster, "screen", None)

    def listen(self):
        p = self.app.player
        self.app.voice.stop()  # сам себя программа слушать не должна
        if p.active and not p.paused:
            self.app.held = p.current
            p.pause()
        screen = self._screen()
        if screen:  # трейлер со звуком сам себя надиктует
            screen.sound(False)
        self.entry.set_text("")
        self.add_css_class("mx-listen")

        def got(m):
            if self.job is None:  # уже прервали
                return
            if self.heard and not m.get("done"):
                self.heard(m.get("stage") or "listen", m.get("level", 0.0))
            if m.get("stage") == "listen":
                self.entry.set_placeholder_text(_("Говорите…"))
            elif m.get("stage") == "think":
                self.entry.set_placeholder_text(_("Разбираю…"))
            elif "level" in m:
                self.icon.set_pixel_size(self.size + round(m["level"] * 10))
            if m.get("done"):
                self._end()
                if m.get("error"):
                    self.app.toast(f"{_('Микрофон не сработал')}: {re.sub(r'(/[^ /]+){2,}', '…', m['error'])[:110]}")
                elif m.get("text"):
                    self.entry.wish, self.entry.raw, self.entry.spoken = m.get("wish") or "", m.get("raw") or m["text"], True
                    self.entry.set_text(m["text"])
                    self.entry.grab_focus()
                    self.entry.set_position(-1)
                    if not self.heard:
                        go_on(self.app)
                else:
                    go_on(self.app)
                    self.app.toast(_("Ничего не расслышал. Проверьте микрофон и скажите ещё раз"))
        self.job = self.app.work(["speech"], got, lambda *_a: self.job and self._end())

    def _end(self):
        self.job = None
        if self.heard:
            self.heard("")
        screen = self._screen()
        if screen and self.app.settings["trailer_sound"]:
            screen.sound(True)
        self.icon.set_pixel_size(self.size)
        self.remove_css_class("mx-listen")
        self.remove_css_class("mx-busy")
        self.entry.set_placeholder_text(self.usual)

    def stop(self):
        """Второе нажатие или уход со страницы: слушать прекращаем, скачивание продолжаем."""
        job = self.job
        if job and self.has_css_class("mx-listen"):
            self._end()
            go_on(self.app)
            if hasattr(job, "force_exit"):
                job.force_exit()
