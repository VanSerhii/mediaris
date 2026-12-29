"""Разговор с программой: окно помощника и большая строка поиска на главной. Что понимать - в mind.py, что делать - в helper.py."""
import math
import time

from gi.repository import Adw, GLib, Gtk

from . import helper, mind, speech, voice
from .art import Canvas, Cover, fade, live_accent, mix, moving, rgba
from .base import _
from .find import Results
from .ui import box, clear, icon_button, label, scrolled


class Orb(Canvas):
    """Живой кружок: слушает - дышит вместе с голосом, думает - вращается, говорит - переливается."""
    __gtype_name__ = "MxOrb"

    def __init__(self, size=132):
        super().__init__(size, size, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.state, self.level, self.soft = "", 0.0, 0.0
        self.connect("map", lambda *_a: self._go())

    def set_state(self, state, level=0.0):
        self.state, self.level = state, level
        self._go()
        self.queue_draw()

    def _go(self):
        self.animate(bool(self.state) and moving() and self.get_mapped())

    def draw(self, paint, w, h):
        self.soft += (self.level - self.soft) * .25
        t, x, y, r = time.monotonic(), w / 2, h / 2, min(w, h) * .29
        a = live_accent(self)
        b = mix(a, rgba("#ff5fa2"), .55)
        swell = r * (1 + (.35 * self.soft if self.state == "listen" else .05 * math.sin(t * 3) if self.state else 0))
        for i in range(3):
            turn = t * (2.4 if self.state == "think" else .9) + i * 2.1
            shift = r * (.34 if self.state else .2)
            paint.glow(x + math.cos(turn) * shift, y + math.sin(turn) * shift, swell * (1.62 - .1 * i), fade([a, b, mix(a, rgba("#3fd0ff"), .5)][i], .5 if self.state else .3))
        paint.dot(x, y, swell, mix(a, b, .5 + .5 * math.sin(t * 1.4) if self.state else .25))
        if self.state in ("listen", "speak"):
            for i in range(5):
                tall = r * (.3 + (self.soft if self.state == "listen" else .5 + .3 * math.sin(t * 5 + i)) * (1 - abs(i - 2) * .22) * (.8 + .3 * math.sin(t * 9 + i * 1.7)))
                paint.box(x + (i - 2) * r * .27 - r * .07, y - tall / 2, r * .14, tall, rgba("#ffffff"), r * .07)
        elif self.state == "think":
            for i in range(3):
                paint.dot(x + (i - 1) * r * .42, y + math.sin(t * 6 + i) * r * .1, r * .12, rgba("#ffffff"))
        else:
            paint.icon("audio-input-microphone-symbolic", x - r * .42, y - r * .42, r * .84, rgba("#ffffff"))


class Assistant(Adw.Dialog):
    """Вопрос справа, ответ слева, под ответом - то, что можно включить. Помнит, о чём шла речь."""
    __gtype_name__ = "MxAssistant"

    def __init__(self, app, text="", spoken=False, listen=False):
        w = app.window
        super().__init__(title=_("Помощник"), content_width=w.fitted(760, True), content_height=w.fitted(760))
        self.app, self.gone, self.talked, self.busy, self.spoken = app, False, False, None, spoken
        edge = 14 if w.narrow else 22
        self.orb = Orb()
        press = Gtk.Button(child=self.orb, css_classes=["flat", "circular", "mx-orb"], halign=Gtk.Align.CENTER, tooltip_text=_("Сказать"))
        press.connect("clicked", lambda *_a: self.listen())
        press.set_visible(speech.possible())
        self.title_ = label(_("Что включить или подобрать?"), "mx-assisthead", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER)
        self.talk = box(vertical=True, spacing=14, margin_start=edge, margin_end=edge, margin_top=4, margin_bottom=18)
        self.start_ = box(press, self.title_, vertical=True, spacing=6, valign=Gtk.Align.CENTER, vexpand=True)
        self.start_.append(self._hints(helper.hints() + [_("Кто снял Дюну?"), _("Выключи через полчаса")], Gtk.Align.CENTER))
        self.talk.append(self.start_)
        self.area = scrolled(self.talk)
        self.entry = Gtk.SearchEntry(placeholder_text=_("Скажите или напишите своими словами"), css_classes=["mx-search"], hexpand=True)
        self.entry.set_search_delay(60)
        line = voice.beside(app, self.entry)
        self.mic = self.entry.mic
        if self.mic:
            self.mic.heard = self._heard
        self.entry.connect("search-changed", self._said)
        self.entry.connect("activate", lambda *_a: self._send(self.entry.get_text()))
        self.entry.connect("stop-search", lambda *_a: self.close())
        bottom = box(line, margin_start=edge, margin_end=edge, margin_top=10, margin_bottom=16)
        view = Adw.ToolbarView(content=self.area)
        top = Adw.HeaderBar()
        self.quiet = icon_button("media-playback-stop-symbolic", _("Замолчать"), app.voice.stop, visible=False)
        gear = icon_button("emblem-system-symbolic", _("Голосовое управление"), lambda: (self.close(), w.show_settings("audio-input-microphone-symbolic")))
        top.pack_start(gear)
        top.pack_end(self.quiet)
        view.add_top_bar(top)
        view.add_bottom_bar(bottom)
        self.set_child(view)
        self.connect("closed", lambda *_a: self._gone())
        app.voice.watchers.append(self._voice)
        if text:
            GLib.idle_add(lambda: self._send(text, spoken) and False)
        elif listen:
            GLib.timeout_add(250, lambda: self.listen() and False)
        self.set_focus(self.entry)

    def _gone(self):
        self.gone = True
        self.app.helper.last = ""
        if self._voice in self.app.voice.watchers:
            self.app.voice.watchers.remove(self._voice)

    def _hints(self, words, align=Gtk.Align.START):
        row = Adw.WrapBox(child_spacing=8, line_spacing=8, halign=align, align=.5 if align == Gtk.Align.CENTER else 0)
        for text in words:
            b = Gtk.Button(label=text, css_classes=["mx-chip"])
            b.connect("clicked", lambda b: self._send(b.get_label()))
            row.append(b)
        return row

    # ---- слушать ------------------------------------------------------------------
    def listen(self):
        if self.mic and not self.gone and not self.mic.job:
            self.mic._press()

    def _heard(self, stage, level=0.0):
        self.orb.set_state(stage, level)
        self.title_.set_label({"listen": _("Слушаю…"), "think": _("Разбираю…")}.get(stage, _("Что включить или подобрать?")))

    def _said(self, *_a):
        if self.entry.spoken and self.entry.get_text():
            self.entry.spoken = False
            self._send(self.entry.raw or self.entry.get_text(), True)

    def _voice(self):
        self.quiet.set_visible(self.app.voice.talking)

    # ---- разговор -----------------------------------------------------------------
    def _send(self, text, spoken=False):
        text = " ".join(text.split()).strip(" .") if text else ""
        if not text or self.gone:
            return
        self.spoken = spoken
        self.app.voice.stop()
        self.entry.set_text("")
        if not self.talked:
            self.talked = True
            clear(self.talk)
        mine = label(text[:1].upper() + text[1:], "mx-said", wrap=True, xalign=0, halign=Gtk.Align.END, max_width_chars=46)
        self.talk.append(mine)
        self._wait(True)
        self._down()
        self.app.helper.ask(text, self._answer, spoken)

    def _wait(self, on):
        if self.busy:
            self.talk.remove(self.busy)
            self.busy = None
        if on:
            self.busy = Adw.Spinner(width_request=30, height_request=30, halign=Gtk.Align.START, margin_start=6)
            self.talk.append(self.busy)

    def _down(self):
        def go():
            v = self.area.get_vadjustment()
            v.set_value(v.get_upper())
            return False
        GLib.timeout_add(60, go)

    def _answer(self, r):
        app = self.app
        self._wait(False)
        if self.gone:
            return
        if app.helper.name not in ("pause", "close"):
            voice.go_on(app)  # фильм ждал, пока человек говорит
        if r.text:
            part = box(label(r.text, "mx-told", wrap=True, xalign=0, selectable=False), vertical=True, spacing=10, halign=Gtk.Align.FILL)
            if r.source:
                part.append(label(r.source, "mx-note", wrap=True, xalign=0))
            if r.rows and not r.close:
                part.append(self._rows(r.rows))
            if r.hints:
                part.append(self._hints(r.hints))
            self.talk.append(part)
            self._down()
        if r.act:
            r.act()
        spoke = bool(r.text) and app.voice.wanted(self.spoken) and app.voice.say(r.text, after=lambda: self._next(r))
        if r.close:
            return GLib.timeout_add(1500 if r.text else 350, lambda: self.gone or self.close() and False)
        if not spoke:
            self._next(r)

    def _next(self, r):
        """Беседа без нажатий: ответила - и снова слушает, пока разговор не окончен."""
        if self.spoken and not self.gone and not r.close and self.app.settings["voice_keep"] and speech.ready():
            GLib.timeout_add(250, lambda: self.listen() and False)

    def _rows(self, rows):
        listing = Gtk.ListBox(css_classes=["mx-tracks", "mx-options"], selection_mode=Gtk.SelectionMode.NONE)
        for n, (icon, image, title, note, action, ratio) in enumerate(rows, 1):
            cover = Cover(self.app.images, size=round(64 * min(1, ratio)) if ratio < 1 else 54, ratio=ratio, radius=8, icon=icon, contain=ratio >= 1)
            cover.shade = False
            cover.show_image(image or "", title)
            row = Gtk.ListBoxRow(child=box(label(str(n), "mx-count", width_chars=2, visible=len(rows) > 1), cover, box(label(title, "mx-title", cut=True), label(note, "mx-note", cut=True, visible=bool(note)), vertical=True, spacing=2, hexpand=True, valign=Gtk.Align.CENTER),
                                           Gtk.Image(icon_name="media-playback-start-symbolic", css_classes=["mx-note"]), spacing=14, classes=["mx-track"]))
            row.action = action
            listing.append(row)
        listing.connect("row-activated", lambda _l, row: (self.close(), GLib.idle_add(lambda: row.action() and False)))
        return listing


class HomeFind(Gtk.Box):
    """Поиск на главной: находки появляются прямо под строкой, Enter и голос - выполнить сказанное."""
    __gtype_name__ = "MxHomeFind"

    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["mx-homefind"])
        self.app = app
        self.entry = Gtk.SearchEntry(placeholder_text=_("Найти или включить: фильм, канал, радио, песня…"), css_classes=["mx-search", "mx-homesearch"], hexpand=True)
        self.entry.set_search_delay(220)
        self.found = Results(app, self.reset)
        self.command = Gtk.Button(css_classes=["flat", "mx-command"], visible=False, margin_start=12, margin_end=12)
        self.command.connect("clicked", lambda *_a: self.go(False))
        self.area = Gtk.Revealer(child=box(self.command, self.found, vertical=True, spacing=6, margin_top=10), transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=220)
        self.append(voice.beside(app, self.entry))
        self.append(self.area)
        self.entry.connect("search-changed", self._typed)
        self.entry.connect("activate", lambda *_a: self.go(False))
        self.entry.connect("stop-search", lambda *_a: self.reset())

    def reset(self):
        self.entry.set_text("")
        self.found.reset()
        self.area.set_reveal_child(False)

    def _typed(self, *_a):
        text = self.entry.get_text().strip()
        if self.entry.spoken and text:
            return self.go(True)
        if not text:
            self.found.reset()
            return self.area.set_reveal_child(False)
        act = mind.understand(text)
        known = act is not None
        self.command.set_visible(known)
        if known:
            self.command.set_child(box(Gtk.Image(icon_name="starred-symbolic"), label(f"{_('Выполнить')}: {text}", "mx-title", cut=True), label("Enter", "mx-note", hexpand=True, xalign=1), spacing=12))
        if not known:
            self.found.search(text)
        elif act.name in ("play", "find") and act.text:
            self.found.search(act.text, {"music": "music", "radio": "radio", "tv": "tv", "film": "film"}.get(act.kind, ""))
        else:  # просьба, а не название: искать нечего
            self.found.reset()
        self.area.set_reveal_child(True)

    def go(self, spoken):
        text = self.entry.raw if spoken else self.entry.get_text().strip()
        self.entry.spoken = False
        if text and not spoken and not self.app.helper.understands(text) and self.found.n:  # просто название: первая находка
            return self.found.run()
        self.reset()
        if text:
            self.app.window.show_assist(text, spoken)
