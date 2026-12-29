"""Торренты выключены, пока человек сам их не включит. Перед включением - окно с живой схемой: кто кому что передаёт и за что он отвечает."""
import math
import time

from gi.repository import Adw, Gtk

from .art import Canvas, fade, rgba
from .base import _
from .ui import box, label, pill, scrolled

IN, OUT, SEEN = rgba("#3aa0ff"), rgba("#ff8a2b"), rgba("#ff4f6d")
BEAT = 4.2  # секунд на каждую из трёх мыслей
CROWD = ((.13, .20), (.05, .50), (.13, .80), (.27, .11), (.27, .89))


class Swarm(Canvas):
    """Схема раздачи: люди - сервер - вы. Голубое идёт к вам, оранжевое уходит от вас другим."""
    __gtype_name__ = "MxSwarm"

    def __init__(self, turned):
        super().__init__(280, 230, hexpand=True, focusable=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Схема: части фильма идут к вам от других людей и уходят от вас к другим")])
        self.turned, self.began, self.phase = turned, time.monotonic(), -1
        self.connect("map", lambda *_a: self.animate(Adw.get_enable_animations(self)))
        self.connect("unmap", lambda *_a: self.animate(False))

    def step(self):
        phase = int((time.monotonic() - self.began) / BEAT) % 3
        if phase != self.phase:
            self.phase = phase
            self.turned(phase)
        return True

    def node(self, p, x, y, r, color, icon, name="", hot=0.0):
        if hot:
            p.glow(x, y, r * (1.9 + .25 * math.sin(time.monotonic() * 5)), fade(color, .5 * hot))
        p.dot(x, y, r, fade(color, .18))
        p.frame(x - r, y - r, 2 * r, 2 * r, fade(color, .9), r, 2)
        p.icon(icon, x - r * .52, y - r * .52, r * 1.04, self.ink)
        if name:
            p.text(name, x, y + r + 7, 14, self.ink, 600, .5)

    def flow(self, p, a, b, bend, color, power, shift):
        """Частицы по дуге от a к b."""
        if power <= 0:
            return
        now, (x0, y0), (x1, y1) = time.monotonic() * .42 + shift, a, b
        long = math.hypot(x1 - x0, y1 - y0) or 1
        mx, my = (x0 + x1) / 2 - (y1 - y0) / long * bend, (y0 + y1) / 2 + (x1 - x0) / long * bend
        for i in range(26):
            k = i / 25
            p.dot((1 - k) ** 2 * x0 + 2 * k * (1 - k) * mx + k * k * x1, (1 - k) ** 2 * y0 + 2 * k * (1 - k) * my + k * k * y1, 1, fade(color, .3 * power))
        for i in range(3):
            k = (now + i / 3) % 1
            x, y = (1 - k) ** 2 * x0 + 2 * k * (1 - k) * mx + k * k * x1, (1 - k) ** 2 * y0 + 2 * k * (1 - k) * my + k * k * y1
            show = min(1, 6 * k, 6 * (1 - k)) * power
            p.box(x - 4.5, y - 4.5, 9, 9, fade(color, show), 2.5)

    def draw(self, p, w, h):
        still = not self._tick
        phase, tall = self.phase, h - 26
        crowd = [(w * x + 14, tall * y + 4) for x, y in CROWD]
        server, you = (w * .56, tall * .5), (w - 58, tall * .5)
        come, go = (1.0 if still or phase == 0 else .35), (1.0 if still or phase in (1, 2) else 0.0)
        for i, at in enumerate(crowd):
            self.flow(p, at, server, 16, IN, come, i * .21)
            self.flow(p, server, at, 16, OUT, go, i * .17)
        self.flow(p, server, you, 0, IN, 1.0 if still or phase == 0 else .5, .1)
        seen = phase == 2 and not still
        for x, y in crowd:
            self.node(p, x, y, 17, SEEN if seen else IN if phase == 0 else OUT, "view-reveal-symbolic" if seen else "avatar-default-symbolic")
        self.node(p, *server, 34, SEEN if seen else OUT if phase == 1 else IN, "network-server-symbolic", _("Ваш сервер"), 0 if still else 1)
        self.node(p, *you, 30, IN, "video-display-symbolic", _("Вы"), 1 if phase == 0 and not still else 0)
        if seen or still:
            tag = p.layout(_("IP-адрес"), 14, 700)
            tw, th = tag.get_pixel_size()
            x, y = server[0] - tw / 2 - 11, max(0, server[1] - 34 - th - 18)
            p.box(x, y, tw + 22, th + 8, SEEN, (th + 8) / 2)
            p.text(tag, server[0], y + 4, 14, rgba("#ffffff"), 700, .5)


def reasons():
    return [("folder-download-symbolic", IN, _("Фильм приходит частями от незнакомых людей"), _("Кто его выложил и разрешил ли это автор, Mediaris не знает и проверить не может.")),
            ("send-to-symbolic", OUT, _("Пока вы смотрите, части уходят от вас другим"), _("Во многих странах закон считает это распространением, и за чужой фильм без разрешения полагается штраф.")),
            ("view-reveal-symbolic", SEEN, _("Адрес видят все участники раздачи"), _("Это IP-адрес вашего сервера. Если сервер стоит дома, то это адрес вашей квартиры в интернете."))]


class Notice(Adw.Dialog):
    """Включить торренты можно только здесь: прочитать, отметить, нажать. Закрыли окно - остались выключены."""
    __gtype_name__ = "MxTorrents"

    def __init__(self, app, window, done):
        super().__init__(title=_("Торренты: за что вы отвечаете"), content_width=window.fitted(620, True) if hasattr(window, "fitted") else 620)
        self.app, self.done, self.yes = app, done, False
        self.cards = []
        body = box(vertical=True, spacing=14, margin_start=24, margin_end=24, margin_bottom=24, margin_top=4)
        for icon, color, title, text in reasons():
            badge = Gtk.Image(icon_name=icon, pixel_size=22, valign=Gtk.Align.CENTER, css_classes=["mx-torbadge", f"t{len(self.cards)}"])
            self.cards.append(box(badge, box(label(title, "mx-h2", wrap=True), label(text, "mx-step", wrap=True), vertical=True, spacing=3, hexpand=True), classes=["mx-torcard", f"t{len(self.cards)}"], spacing=16))
        self.scene = Swarm(self._turned)
        body.append(self.scene)
        for c in self.cards:
            body.append(c)
        body.append(label(_("Спокойно можно качать то, что автор сам разрешил раздавать: свободное кино, старые фильмы без авторских прав, свои записи."), "mx-note", wrap=True))
        self.agree = Gtk.CheckButton(label=_("Я понимаю это и беру ответственность за торренты на себя"))
        self.agree.get_last_child().set_wrap(True)
        body.append(box(self.agree, classes=["mx-tip"]))
        self.go = pill(_("Включить торренты"), self._accept, "suggested-action")
        self.go.set_sensitive(False)
        self.agree.connect("toggled", lambda b: self.go.set_sensitive(b.get_active()))
        row = Adw.WrapBox(child_spacing=10, line_spacing=8, align=.5, halign=Gtk.Align.CENTER)
        self.stay = pill(_("Оставить выключенными"), self.close)
        row.append(self.stay)
        row.append(self.go)
        body.append(row)
        view = Adw.ToolbarView(content=scrolled(body))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.set_content_height(window.fitted(790) if hasattr(window, "fitted") else 790)
        self.set_focus(self.scene)  # иначе в маленьком окне откроется сразу низ, мимо схемы
        self.connect("closed", lambda *_a: self.done(self.yes))

    def _turned(self, phase):
        for i, c in enumerate(self.cards):
            (c.add_css_class if i == phase else c.remove_css_class)("on")

    def _accept(self):
        self.yes = True
        self.app.settings.put("torrent_ok", True)
        self.app.settings.put("lampac_torrents", True)
        self.close()


def ask(app, window, done):
    Notice(app, window, done).present(window)


def row(app, window):
    """Выключатель для настроек. Выключается сразу, включается только через окно с объяснением."""
    s = app.settings
    line = Adw.SwitchRow(title=_("Показывать торренты"), subtitle=_("Сначала выключены. Перед включением программа покажет, за что вы отвечаете"), active=s["lampac_torrents"])

    def turned(r, _p):
        on = r.get_active()
        if on == s["lampac_torrents"]:
            return
        if not on:
            return s.put("lampac_torrents", False)
        r.set_active(False)
        ask(app, window(), lambda yes: r.set_active(bool(yes)))
    line.connect("notify::active", turned)
    return line
