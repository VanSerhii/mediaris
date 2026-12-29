"""Кинозал Lampac: афиша с живыми трейлерами во всю ширину, первая десятка, жанры с кадрами, итоги недели.
Подложка - живые кадры из самого фильма через Lampac либо трейлер с VK Видео и Rutube: во всю ширину, слова поверх.
Если в настройках выбран YouTube, трейлеры идут на большом экране справа, вплотную к краям афиши: целиком и без надписей поверх, иначе его условия не разрешают."""
import json
import math
import time

from gi.repository import Adw, Gdk, GLib, Gsk, Gtk

from . import clips, trailer
from .art import Canvas, dark, fade, hue_of, moving, point, rect, rgba, rounded, stop, thrift
from .base import _, span
from .ui import box, icon_button, label, pill
from .zoom import Zoom

LOOK = .5     # столько видна картинка фильма до ролика
PATIENCE = 16  # столько ждём проигрыватель, потом берём другой источник
STAY = 12
FRAME = 3.4

class Screen(Gtk.Widget):
    """Проигрыватель. YouTube (whole) виден целиком, точно по размеру; VK Видео и Rutube - фон: заполняют афишу, лишнее уходит за край. tell(что): cued, play, end, fail, ad."""
    __gtype_name__ = "MxScreen"
    OVER = 1.04

    def __init__(self, app, tell, whole=False):
        super().__init__(hexpand=True, vexpand=True, opacity=0, can_target=False, overflow=Gtk.Overflow.HIDDEN)
        self.whole = whole
        self.app, self.tell, self.web, self.holder, self.part, self.source = app, tell, None, None, 0.0, None

    def do_measure(self, _orientation, _for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, w, h, _b):
        if self.holder:
            k = max(w / 16, h / 9) * self.OVER
            cw, ch = (w, h) if self.whole else (math.ceil(16 * k), math.ceil(9 * k))
            self.holder.measure(Gtk.Orientation.HORIZONTAL, -1)
            self.holder.measure(Gtk.Orientation.VERTICAL, cw)
            self.holder.allocate(cw, ch, -1, Gsk.Transform().translate(point((w - cw) / 2, (h - ch) / 2)))

    def do_snapshot(self, snap):
        if self.whole:
            snap.append_color(rgba("#000000"), rect(0, 0, self.get_width(), self.get_height()))
        if self.holder:
            self.snapshot_child(self.holder, snap)

    def do_dispose(self):
        self.close()

    def cue(self, source):
        """Подготовить ролик, не показывая и не запуская."""
        self.source, self.part = source, 0.0
        code = f"load({json.dumps(source[0])}, {json.dumps(clips.frame(*source))})"
        if self.web:
            return self._run(code)
        try:
            from .client import calm, engine as pages, quiet_bus
            WebKit = pages()
        except (ImportError, ValueError):
            WebKit = None
        if not WebKit:
            GLib.idle_add(lambda: self.tell("fail") and False)
            return
        content = WebKit.UserContentManager()
        content.register_script_message_handler("trailer", None)
        content.connect("script-message-received::trailer", lambda _c, v: self._heard(v.to_string()))
        freed = quiet_bus()
        self.web = web = WebKit.WebView(network_session=calm(), user_content_manager=content, hexpand=True, vexpand=True,
                                        settings=WebKit.Settings(media_playback_requires_user_gesture=False, enable_developer_extras=False),
                                        website_policies=WebKit.WebsitePolicies(autoplay=WebKit.AutoplayPolicy.ALLOW))
        web.set_background_color(rgba("#000000"))
        web.connect("decide-policy", trailer.Trailer._policy)
        web.connect("web-process-terminated", lambda *_a: self.web is web and (self.close(), self.tell("fail")))

        def loaded(_v, event):
            if event == WebKit.LoadEvent.COMMITTED:
                freed()
            elif event == WebKit.LoadEvent.FINISHED and self.web is web:
                self._run(f"load({json.dumps(self.source[0])}, {json.dumps(clips.frame(*self.source))})")
        web.connect("load-changed", loaded)
        self.holder = Zoom(web)
        self.holder.scale(1 / self.app.window.deck.factor)
        self.holder.set_parent(self)
        web.load_html(clips.page(), trailer.HOME)

    def _run(self, code):
        if self.web:
            self.web.evaluate_javascript(code, -1, None, None, None, None)

    def _heard(self, text):
        if self.web and text:
            if text[0] == "t":
                self.part = float(text[1:] or 0)
            else:
                self.tell(text)

    def go(self, loud):
        self._run(f"go({json.dumps(loud)})")

    def reveal(self):
        if self.whole:  # проигрывателем YouTube можно управлять мышью, как на самом сайте
            self.set_can_target(True)
        self.anim = Adw.TimedAnimation.new(self, self.get_opacity(), 1, 600 if moving() else 1, Adw.CallbackAnimationTarget.new(self.set_opacity))
        self.anim.play()

    def hold(self, on):
        self._run(f"hold({json.dumps(on)})")

    def sound(self, on):
        self._run(f"sound({json.dumps(on)})")

    def close(self):
        if getattr(self, "anim", None):
            self.anim.pause()
            self.anim = None
        self.set_opacity(0)
        web, self.web = self.web, None
        if web:
            from .client import retire
            self.holder.unparent()
            self.holder = None
            retire(web)


class Living(trailer.Trailer):
    """Кадры из самого фильма: тот же проигрыватель, что на афише Jellyfin, а снаружи - как Screen."""
    __gtype_name__ = "MxLiving"
    FADE = 900  # картинка фильма плавно оживает
    whole = False

    def __init__(self, app, tell):
        super().__init__(app, lambda what: tell("cued" if what == "ready" else what))

    def cue(self, source):
        self.show(source, self.app.settings["trailer_sound"], ahead=True)

    def go(self, loud):
        self.sound(loud)
        self.start()

    def reveal(self):
        """Проявляется сам, когда пошёл."""

    def hold(self, on):
        self.pause(on)

    def close(self):
        self.stop()


class Veil(Canvas):
    """Тень под надписями. В узком окне - только снизу: слова там стоят под картинкой."""
    __gtype_name__ = "MxVeil"

    def __init__(self):
        super().__init__(10, 10, can_target=False)
        self.wide, self.edge = True, 0

    def draw(self, paint, w, h):
        black, snap = rgba("#07070b"), paint.snap
        if self.wide:
            snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w * .58, 0), [stop(0, fade(black, .7)), stop(.5, fade(black, .38)), stop(1, fade(black, 0))])
            snap.append_linear_gradient(rect(0, 0, w, h), point(0, h * .46), point(0, h), [stop(0, fade(black, 0)), stop(.62, fade(black, .5)), stop(1, fade(black, .88))])
            snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(0, h * .22), [stop(0, fade(black, .4)), stop(1, fade(black, 0))])
        else:
            y = self.edge
            snap.append_linear_gradient(rect(0, y * .45, w, y * .55 + 1), point(0, y * .45), point(0, y), [stop(0, fade(black, 0)), stop(1, black)])
            snap.append_color(black, rect(0, y, w, h - y))


class Reel(Canvas):
    """Плёнка с фильмами афиши: какой сейчас, сколько ролика прошло, что дальше."""
    __gtype_name__ = "MxReel"

    def __init__(self, app, rows, move):
        super().__init__(100, 84, focusable=True)
        self.app, self.rows, self.move, self.at, self.part, self.over, self.pictures = app, rows, move, 0, 0.0, -1, {}
        for i, r in enumerate(rows):
            ready = app.images.get(r.wide or r.back or r.cover or "", lambda t, i=i: self._ready(i, t))
            if ready:
                self.pictures[i] = ready
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        self.set_accessible_role(Gtk.AccessibleRole.LIST)
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Фильмы афиши")])
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, x, _y: self._which(x) >= 0 and move(self._which(x)))
        self.add_controller(click)
        mouse = Gtk.EventControllerMotion()
        mouse.connect("motion", lambda _c, x, _y: self._aim(self._which(x)))
        mouse.connect("leave", lambda *_a: self._aim(-1))
        self.add_controller(mouse)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Left, Gdk.KEY_Right) and (move(self.at + (1 if code == Gdk.KEY_Right else -1)) or True))
        self.add_controller(keys)

    def _ready(self, i, texture):
        self.pictures[i] = texture
        self.queue_draw()

    def _aim(self, i):
        if i != self.over:
            self.over = i
            self.set_tooltip_text(self.rows[i].title if i >= 0 else None)
            self.queue_draw()

    def _cells(self):
        """Помещаются не все: окно плёнки едет за текущим фильмом."""
        w, n = self.get_width(), len(self.rows)
        fit = max(1, min(n, int((w + 12) // 132)))
        first = max(0, min(n - fit, self.at - fit // 2))
        wide = min(168, (w + 12) / fit - 12)
        return [(first + i, i * (wide + 12), wide) for i in range(fit)]

    def _which(self, x):
        return next((i for i, left, wide in self._cells() if left <= x <= left + wide), -1)

    def tune(self, at, part):
        self.at, self.part = at, part
        self.queue_draw()

    def draw(self, paint, w, h):
        snap, white, black = paint.snap, rgba("#ffffff"), rgba("#07070b")
        for i, x, wide in self._cells():
            tall, on = h - 8, i == self.at
            texture = self.pictures.get(i)
            snap.push_rounded_clip(rounded(x, 2, wide, tall, 12))
            snap.append_color(rgba("#1b1b26"), rect(x, 2, wide, tall))
            if texture:
                k = max(wide / texture.get_width(), tall / texture.get_height())
                snap.append_scaled_texture(texture, Gsk.ScalingFilter.TRILINEAR, rect(x + (wide - texture.get_width() * k) / 2, 2 + (tall - texture.get_height() * k) / 2, texture.get_width() * k, texture.get_height() * k))
            snap.append_color(fade(black, 0 if on else .22 if i == self.over else .5), rect(x, 2, wide, tall))
            snap.append_linear_gradient(rect(x, 2, wide, tall), point(x, 2 + tall * .4), point(x, 2 + tall), [stop(0, fade(black, 0)), stop(1, fade(black, .86))])
            paint.text(self.rows[i].title or "", x + 10, 2 + tall - 27, 13, white, 700 if on else 600, width=wide - 20)
            if on:
                snap.append_color(fade(white, .3), rect(x, 2 + tall - 5, wide, 5))
                snap.append_color(white, rect(x, 2 + tall - 5, wide * min(1, max(0, self.part)), 5))
            snap.pop()
            if on:
                paint.frame(x - 2, 0, wide + 4, tall + 4, white, 14, 2)


class Premiere(Gtk.Widget):
    """Афиша-кинозал. Кадр фильма, а за ним и трейлер занимают всю афишу, слова и кнопки лежат поверх, внизу плёнка с новинками."""
    __gtype_name__ = "MxPremiere"
    _free = trailer.Billboard._free
    _go = trailer.Billboard._go
    SIZES = {"big": (.42, 760), "medium": (.33, 560)}
    WORDS = 440  # столько по ширине нужно словам рядом с экраном

    def __init__(self, app, server, rows, action=None):
        super().__init__(hexpand=True, css_classes=["mx-premiere"], margin_top=4, overflow=Gtk.Overflow.HIDDEN)
        self.app, self.server, self.rows, self.at = app, server, rows[:8], 0
        self.full, self.asked, self.found, self.finds, self.failed, self.token = {}, set(), {}, {}, {}, 0
        self.began, self.held, self.state, self.shot, self.clock, self.over, self.screens, self.broken = 0.0, False, "", 0, 0, False, {}, 0
        self.order = list(app.settings["hero_from"])
        self.stills = trailer.Scene(app)
        self.show_ = Gtk.Overlay(child=self.stills)
        self.hall = Gtk.Overlay(child=Gtk.Box(can_target=False), can_target=True)  # экран YouTube: поверх тени, чтобы его ничто не закрывало
        self.veil = Veil()
        self.hidden = clips.corner()
        self.sign = box()
        self.rank = label("", "mx-prank", cut=True)
        self.logo = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, halign=Gtk.Align.START, can_shrink=True, visible=False)
        self.title = label("", "mx-ptitle", wrap=True, lines=2, cut=True)
        self.facts, self.about = label("", "mx-billfacts", wrap=True, lines=2), label("", "mx-billabout", wrap=True, lines=3, cut=True)
        self.play = pill(_("Смотреть"), lambda: self._go(True), "mx-billplay", icon="media-playback-start-symbolic")
        self.more = pill(_("Подробнее"), lambda: self._go(False), "mx-billmore")
        self.speaker = icon_button("audio-volume-muted-symbolic", _("Звук трейлера"), self._sound, ["circular", "mx-billkey"], visible=False)
        self.origin = Gtk.Button(css_classes=["mx-billorigin"], tooltip_text=_("Открыть ролик на сайте"), visible=False, valign=Gtk.Align.CENTER)
        self.origin.connect("clicked", lambda *_a: self._site())
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=10)
        for b in (self.play, self.more, self.origin):
            buttons.append(b)
        self.buttons, self.ear = buttons, box(halign=Gtk.Align.END, valign=Gtk.Align.START)
        self.arrows = box(*(icon_button(icon, tip, lambda step=step: self.show(self.at + step), ["circular", "mx-billkey"]) for icon, tip, step in
                            (("go-previous-symbolic", _("Назад"), -1), ("go-next-symbolic", _("Дальше"), 1))), spacing=10, halign=Gtk.Align.END, valign=Gtk.Align.END, visible=len(self.rows) > 1)
        self.top = Adw.WrapBox(child_spacing=8, line_spacing=8, halign=Gtk.Align.FILL)
        self.top.append(self.sign)
        for w in action or ():
            self.top.append(w)
        self.words = box(self.rank, self.logo, self.title, self.facts, self.about, buttons, vertical=True, spacing=8, valign=Gtk.Align.END, classes=["mx-pwords"])
        self.reel = Reel(app, self.rows, self.show)
        self.parts = (self.hidden, self.show_, self.veil, self.hall, self.words, self.top, self.ear, self.arrows, self.reel)
        self._place()
        for child in self.parts:
            child.set_parent(self)
        mouse = Gtk.EventControllerMotion()
        mouse.connect("enter", lambda *_a: setattr(self, "over", True))
        mouse.connect("leave", lambda *_a: setattr(self, "over", False))
        self.add_controller(mouse)
        press = Gtk.GestureClick()
        press.connect("released", lambda _g, n, _x, _y: n == 1 and self._go(False))
        self.show_.add_controller(press)
        self.stills.set_can_target(True)
        self.show_.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        swipe = Gtk.GestureSwipe()
        swipe.connect("swipe", lambda _g, x, y: abs(x) > 300 and abs(x) > abs(y) * 2 and self.show(self.at + (1 if x < 0 else -1)))
        self.add_controller(swipe)
        self.connect("map", lambda *_a: self._wake())
        self.connect("unmap", lambda *_a: self._sleep())

    @property
    def screen(self):
        return self.screens.get(self.at)

    @property
    def beside(self):
        """Слова рядом с экраном, а не поверх: так нужно только YouTube."""
        return "yt" in self.order

    def _place(self):
        """Кнопка звука: поверх видео в углу, а рядом с экраном YouTube - среди остальных кнопок."""
        home, now = self.buttons if self.beside else self.ear, self.speaker.get_parent()
        if now is not home:
            if now:
                now.remove(self.speaker)
            home.append(self.speaker)
        self.arrows.set_visible(not self.beside and len(self.rows) > 1)

    # ---- размеры ------------------------------------------------------------------------
    def _plan(self, w):
        """(широко ли, высота картинки, высота слов, вся высота)."""
        if w >= 900:
            part, high = self.SIZES.get(self.app.settings["hall_hero"], self.SIZES["big"])
            shot = int(max(300, min(high, w * part, (w - self.WORDS) * 9 / 16 if self.beside else high)))
            return True, shot, 0, shot + 84 + 34
        shot = int(w * 9 / 16)
        words = self.words.measure(Gtk.Orientation.VERTICAL, max(1, int(w - 36)))[1]
        top = self.top.measure(Gtk.Orientation.VERTICAL, max(1, int(w - 24)))[1] + 22
        return False, shot, words, top + shot + words + 84 + 34

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 300, 1200, -1, -1
        high = self._plan(for_size if for_size > 0 else 1200)[3]
        return high, high, -1, -1

    def do_size_allocate(self, w, h, _b):
        wide, shot, tall, _h = self._plan(w)
        screen = int(shot * 16 / 9) if wide else w
        head = 0 if wide else self.top.measure(Gtk.Orientation.VERTICAL, int(w - 24))[1] + 22
        self.veil.wide, self.veil.edge = wide, head + shot

        def put(child, x, y, cw, ch):
            child.measure(Gtk.Orientation.HORIZONTAL, -1)
            child.measure(Gtk.Orientation.VERTICAL, int(cw))
            child.allocate(int(cw), int(ch), -1, Gsk.Transform().translate(point(int(x), int(y))))
        low, high = self.hidden.measure(Gtk.Orientation.HORIZONTAL, -1)[1], self.hidden.measure(Gtk.Orientation.VERTICAL, -1)[1]
        self.hidden.allocate(max(1, low), max(1, high), -1, None)
        put(self.show_, 0, head, w, h if wide else shot)
        put(self.hall, w - screen, head, screen, shot)
        put(self.veil, 0, 0, w, h)
        side = (w - screen - 26 - 24 if self.beside else max(self.WORDS, min(680, w * .5))) if wide else w - 24
        top = self.top.measure(Gtk.Orientation.VERTICAL, int(side))[1]
        put(self.top, 26 if wide else 12, 22 if wide else 12, side, top)
        if wide:
            put(self.words, 32, 22 + top + 8, side - 6, shot - 22 - (22 + top + 8))
        else:
            put(self.words, 18, head + shot + 6, w - 36, tall)
        put(self.ear, w - 26 - 48 if wide else w - 14 - 48, 22 if wide else head + 10, 48, 48)
        aw = self.arrows.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        put(self.arrows, w - 30 - aw if wide else w - 14 - aw, shot - 48 - 22 if wide else head + shot - 48 - 10, aw, 48)
        put(self.reel, 30 if wide else 14, h - 84 - 16, w - (60 if wide else 28), 84)

    def do_snapshot(self, snap):
        for child in self.parts:
            self.snapshot_child(child, snap)

    def do_dispose(self):
        for child in getattr(self, "parts", ()):
            if child.get_parent() is self:
                child.unparent()

    # ---- ход -------------------------------------------------------------------------------
    def _moving(self):
        return self.app.settings["trailers"] and bool(self.app.settings["hero_from"]) and not thrift() and self.broken < 10

    def _wake(self):
        if not self.clock and self.rows:
            self.broken = 0
            self.clock = GLib.timeout_add(100, self._tick)
            self.show(self.at)

    def _sleep(self):
        if self.clock:
            GLib.source_remove(self.clock)
            self.clock = 0
        for find in self.finds.values():
            find.stop()
        self.finds.clear()
        for i in list(self.screens):
            self._drop(i)
        self.state = ""

    def _drop(self, i):
        screen = self.screens.pop(i, None)
        if screen:
            screen.close()
            (self.hall if screen.whole else self.show_).remove_overlay(screen)

    def _seek(self, i):
        """Узнать, где взять трейлер: по одному поиску за раз, сначала для текущего фильма."""
        if i in self.found or i in self.finds or i not in self.full or not self._moving() or self.finds and i != self.at:
            return
        for k in [k for k in self.finds if k != i]:
            self.finds.pop(k).stop()

        def done(source):
            self.finds.pop(i, None)
            self.found[i] = source
        find = clips.Find(self.app, self.full[i], self.hidden, done, self.failed.get(i, ()), server=self.server)
        if i not in self.found:
            self.finds[i] = find

    def _ready(self, i):
        """Экран с роликом наготове."""
        source = self.found.get(i)
        if source and i not in self.screens and self._moving():
            tell = lambda what, i=i: self._heard(i, what)
            screen = Living(self.app, tell) if source[0] == "film" else Screen(self.app, tell, source[0] == "yt")
            screen.cued, screen.asked, screen.born = False, False, time.monotonic()
            self.screens[i] = screen
            (self.hall if screen.whole else self.show_).add_overlay(screen)
            screen.cue(source)

    def _tick(self):
        free, now = self._free(), time.monotonic()
        if self.order != self.app.settings["hero_from"]:  # в настройках выбрали другой источник: начинаем с него сразу
            self.order = list(self.app.settings["hero_from"])
            self._place()
            self.queue_resize()
            for i in list(self.screens):
                self._drop(i)
            self.found.clear()
            self.failed.clear()
            self.show(self.at)
        since, full, after = now - self.began, self.full.get(self.at), (self.at + 1) % len(self.rows)
        for i in [i for i in self.screens if i not in (self.at, after)]:
            self._drop(i)
        screen = self.screen
        if self.state == "play":
            if free == self.held:
                self.held = not free
                screen.hold(self.held)
        else:
            if not free:
                self.began += .1  # афиша не листается, пока на неё не смотрят
            else:
                self._seek(self.at)
                self._ready(self.at)
            if screen and free:
                if screen.cued and not screen.asked and since > LOOK:
                    screen.asked, screen.born = True, now
                    if screen.whole:  # сначала экран, потом запуск: играть невидимым YouTube не разрешает
                        screen.reveal()
                        self.add_css_class("mx-square")
                    screen.go(self.app.settings["trailer_sound"])
                elif now - screen.born > PATIENCE:
                    self._heard(self.at, "fail")
            shots = (full or {}).get("stills") or []
            if self.app.settings["trailers"] and not thrift() and len(shots) > 1 and since > LOOK + 2 and int(since / FRAME) + 1 > self.shot:
                self.shot = int(since / FRAME) + 1
                self.stills.put(shots[self.shot % len(shots)])
            waiting = self._moving() and (self.at in self.finds or self.found.get(self.at)) and since < STAY * 2
            if since > STAY and not waiting and free and not self.over and len(self.rows) > 1:
                self.show(self.at + 1)
        if (self.state == "play" or since > 3 and not self.finds) and len(self.rows) > 1:
            self._ask(after)
            self._seek(after)
            if self.state == "play" and trailer.roomy():
                self._ready(after)
        self.reel.tune(self.at, screen.part if self.state == "play" and screen else min(1, since / STAY))
        return bool(self.clock)

    def _heard(self, i, what):
        screen = self.screens.get(i)
        if not screen:
            return
        if what == "cued":
            screen.cued = True
        elif what == "play" and i == self.at and screen.asked and self.state != "play":
            self.state, self.held, self.broken = "play", False, 0
            self.stills.rest(True)
            if not screen.whole:
                screen.reveal()
            self.speaker.set_visible(True)
            self.origin.set_label(clips.NAMES.get(screen.source[0], ""))
            self.origin.set_visible(screen.source[0] in clips.NAMES)
            self._ear()
        elif what == "end" and i == self.at and self.state == "play":
            if len(self.rows) > 1:
                self.show(self.at + 1)
        elif what in ("fail", "ad"):  # не показывается вне сайта, началась реклама, нет связи: берём следующий источник, а пока кадры
            self.failed.setdefault(i, set()).add(self.found_key(screen.source))
            self.found.pop(i, None)
            self.broken += 1
            GLib.idle_add(lambda: self.screens.get(i) is screen and self._drop(i) and False, priority=GLib.PRIORITY_DEFAULT)
            if i == self.at:
                self._still()

    @staticmethod
    def found_key(source):
        return f"yt:{source[1]}" if source[0] == "yt" else f"film:{source[3]}" if source[0] == "film" else source[0]

    def _still(self):
        self.state, self.shot = "wait", 0
        self.remove_css_class("mx-square")
        self.stills.rest(False)
        self.speaker.set_visible(False)
        self.origin.set_visible(False)

    def _site(self):
        if self.screen and self.screen.source and self.screen.source[0] in clips.NAMES:
            Gtk.UriLauncher(uri=clips.address(*self.screen.source)).launch(self.app.window, None, None)

    def _sound(self):
        s = self.app.settings
        s.put("trailer_sound", not s["trailer_sound"])
        if self.screen:
            self.screen.sound(s["trailer_sound"])
        self._ear()

    def _ear(self):
        self.speaker.set_icon_name("audio-volume-high-symbolic" if self.app.settings["trailer_sound"] else "audio-volume-muted-symbolic")

    def show(self, at):
        if self.screen and at % len(self.rows) != self.at:
            self._drop(self.at)
        self.token += 1
        self.at, self.began, self.held = at % len(self.rows), time.monotonic(), False
        self._still()
        self._fill(self.full.get(self.at) or self.rows[self.at])
        self._ask(self.at)
        if moving():
            self.enter = Adw.TimedAnimation.new(self.words, 0, 1, 420, Adw.CallbackAnimationTarget.new(self.words.set_opacity))
            self.enter.play()

    def _ask(self, i):
        if i in self.asked:
            return
        self.asked.add(i)
        item = self.rows[i]

        def work():
            try:
                return self.server.details(item)
            except Exception as error:  # афиша обойдётся тем, что есть
                print("premiere:", type(error).__name__)
                return type(item)(item)

        def done(full):
            self.full[i] = full
            if i == self.at:
                self._fill(full)
        self.app.background(work, done)

    def _fill(self, item):
        name = item.title or ""
        self.stills.put(item.back or item.wide or item.cover or "")
        self.title.set_label(name)
        self.rank.set_label((_("№ {n} среди сериалов недели") if item["type"] == "show" else _("№ {n} среди фильмов недели")).format(n=self.at // 2 + 1) if getattr(self, "ranked", True) else "")
        self.logo.set_visible(False)
        self.title.set_visible(True)
        logo = item.get("logo")
        if logo:
            token = self.token

            def ready(texture):
                tone = self.app.images.tones.get(logo)
                if token == self.token and texture and not (tone and tone[1] > .6):  # чёрный логотип на тёмном не видно
                    k = texture.get_width() / max(1, texture.get_height())
                    room = max(160, min(400 if self.beside else 600, (self.words.get_width() or 420) - 20))
                    wide = min(room, (120 if self.beside else 170) * k)
                    self.logo.set_paintable(texture)
                    self.logo.set_size_request(int(wide), int(wide / k))
                    self.logo.set_alternative_text(name)
                    self.logo.set_visible(True)
                    self.title.set_visible(False)
            now = self.app.images.get(logo, ready)
            if now:
                ready(now)
        texts = [f"★ {item.rating:.1f}" if item.rating else "", str(item.year or ""), ", ".join((item.genres or [])[:2]), span(item.duration) if item.duration else "", item.age or ""]
        self.facts.set_label("   ·   ".join(t for t in texts if t))
        self.about.set_label(item.summary or "")
        self.about.set_visible(bool(item.summary))


# ---- полки ----------------------------------------------------------------------------------
class Place(Canvas):
    """Большая цифра места. Карточка фильма чуть заходит на неё."""
    __gtype_name__ = "MxPlace"

    def __init__(self, n, k=1.0):
        super().__init__(int((74 if n < 10 else 128) * k), int(200 * k), can_target=False)
        self.n, self.k = n, k

    def draw(self, paint, w, h):
        layout = paint.layout(str(self.n), 210 * self.k, 900)
        tw, th = layout.get_pixel_size()
        builder = Gsk.PathBuilder()
        builder.add_layout(layout)
        path, snap = builder.to_path(), paint.snap
        ink = rgba("#ffffff") if dark() else rgba("#14141c")
        snap.save()
        snap.translate(point(max(-6, w - tw + 26 * self.k), 225 * self.k - th * .86))
        snap.push_fill(path, Gsk.FillRule.WINDING)
        snap.append_linear_gradient(rect(0, 0, tw, th), point(0, th * .2), point(0, th * .85), [stop(0, fade(self.accent, .62)), stop(1, fade(self.accent, .12))])
        snap.pop()
        stroke = Gsk.Stroke.new(3)
        stroke.set_line_join(Gsk.LineJoin.ROUND)
        snap.append_stroke(path, stroke, fade(ink, .72))
        snap.restore()


def top_ten(app, rows, make_card, wide=150):
    out = []
    for n, item in enumerate(rows[:10], 1):
        card = box(Place(n, wide / 150), make_card(app, item, wide))
        out.append(card)
    return out


class Frame(Canvas):
    """Плитка раздела или жанра с кадром из фильма. При наведении кадр приближается."""
    __gtype_name__ = "MxFrame"

    def __init__(self, app, title, uri, action, icon="", high=104, tint=None):
        super().__init__(150, high, hexpand=True, focusable=True, css_classes=["mx-frame"])
        self.title, self.icon, self.texture, self.hover = title, icon, None, 0.0
        self.tint = rgba(tint) if tint else rgba(tuple(hue(hue_of(title))))
        if uri:
            self.texture = app.images.get(uri, self._ready)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        self.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        self.update_property([Gtk.AccessibleProperty.LABEL], [title])
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: action())
        self.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Return, Gdk.KEY_space) and (action() or True))
        self.add_controller(keys)
        mouse = Gtk.EventControllerMotion()
        mouse.connect("enter", lambda *_a: self._glow(1))
        mouse.connect("leave", lambda *_a: self._glow(0))
        self.add_controller(mouse)

    def _ready(self, texture):
        self.texture = texture
        self.queue_draw()

    def _glow(self, goal):
        def flow(v):
            self.hover = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, self.hover, goal, 260 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def draw(self, paint, w, h):
        snap, black, white = paint.snap, rgba("#07070b"), rgba("#ffffff")
        paint.shadow(0, 0, w, h, 18, fade(self.tint, .1 + .4 * self.hover), 4, 10 + 12 * self.hover)
        snap.push_rounded_clip(rounded(0, 0, w, h, 18))
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w, h), [stop(0, self.tint), stop(1, fade(self.tint, .55))])
        if self.texture:
            tw, th = self.texture.get_width(), self.texture.get_height()
            k = max(w / tw, h / th) * (1.02 + .08 * self.hover)
            snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR, rect((w - tw * k) / 2, (h - th * k) * .35, tw * k, th * k))
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, h), point(w * .75, 0), [stop(0, fade(black, .88)), stop(.55, fade(black, .5)), stop(1, fade(self.tint, .28))])
        if self.icon:
            paint.icon(self.icon, 18, 18, 24, white)
        paint.text(self.title, 18, h - (44 if self.icon else 38), 20 if self.icon else 17, white, 700, width=w - 32)
        snap.pop()
        paint.frame(0, 0, w, h, fade(white, .12 + .5 * self.hover), 18, 1 + self.hover)


def hue(value):
    import colorsys
    return colorsys.hls_to_rgb(value, .38, .5)


class Pulse(Canvas):
    """Неделя в кино: каких жанров больше среди самых популярных и какая у них средняя оценка. Считается по тому, что на странице."""
    __gtype_name__ = "MxPulse"

    def __init__(self, shares, score, count):
        super().__init__(280, 190, hexpand=True, css_classes=["mx-genres"])
        self.shares, self.score, self.count, self.grown = shares, score, count, 0.0
        self.update_property([Gtk.AccessibleProperty.LABEL], [", ".join(f"{n} {k}" for n, k in shares)])
        self.connect("map", lambda *_a: self.grown < 1 and self._grow())  # один раз: вернулись на страницу - график уже стоит

    def _grow(self):
        def flow(v):
            self.grown = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 1100 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def draw(self, paint, w, h):
        ink, accent = self.ink, self.accent
        paint.box(0, 0, w, h, fade(ink, .05), 22)
        paint.frame(0, 0, w, h, fade(ink, .08), 22)
        r, left = 56, 24
        if w > 560:
            x = left + r + 8
            paint.arc(x, h / 2 - 8, r, 0, 1, fade(ink, .1), 11)
            paint.arc(x, h / 2 - 8, r, 0, self.score / 10 * self.grown, accent, 11)
            paint.text(f"{self.score * self.grown:.1f}", x, h / 2 - 32, 32, ink, 800, .5)
            paint.text(_("средняя оценка"), x, h - 34, 13, fade(ink, .75), 500, .5)
            left += 2 * r + 60
        most = max((k for _n, k in self.shares), default=1)
        step = (h - 32) / max(1, len(self.shares))
        name = min(170, (w - left) * .34)
        for i, (title, k) in enumerate(self.shares):
            y, late = 16 + i * step, max(0, min(1, self.grown * 1.5 - i * .1))
            paint.text(title, left, y + step / 2 - 11, 15, ink, 700, width=name)
            room = w - left - name - 70
            paint.box(left + name + 8, y + step / 2 - 6, room, 12, fade(ink, .07), 6)
            color = rgba(tuple(hue((.72 + i * .11) % 1)))
            paint.gradient(left + name + 8, y + step / 2 - 6, max(12, room * k / most * late), 12, [(0, accent), (1, color)], 6)
            paint.text(str(round(k * late)), w - 26, y + step / 2 - 11, 15, ink, 700, 1)


class Gauge(Canvas):
    """Оценка кольцом."""
    __gtype_name__ = "MxGauge"

    def __init__(self, score):
        super().__init__(62, 62, valign=Gtk.Align.CENTER, tooltip_text=_("Оценка зрителей TMDB"))
        self.score, self.grown = score, 0.0
        self.connect("map", lambda *_a: self._grow())

    _grow = Pulse._grow

    def draw(self, paint, w, h):
        color = rgba("#2fbf71" if self.score >= 7 else "#f0a020" if self.score >= 5 else "#e5484d")
        paint.box(0, 0, w, h, rgba("#0b0b12", .78), w / 2)
        paint.arc(w / 2, h / 2, w / 2 - 6, 0, 1, rgba("#ffffff", .16), 5)
        paint.arc(w / 2, h / 2, w / 2 - 6, 0, self.score / 10 * self.grown, color, 5)
        paint.text(f"{self.score:.1f}", w / 2, h / 2 - 12, 18, rgba("#ffffff"), 800, .5)


class Route(Canvas):
    """Путь фильма к экрану: откуда он идёт, через что и куда. Точки бегут, пока путь работает."""
    __gtype_name__ = "MxRoute"

    def __init__(self, torrent, stops_, peers=0, live=True):
        super().__init__(240, 104, hexpand=True, can_target=False)
        self.torrent, self.stops_, self.peers, self.live, self.last = torrent, stops_, peers, live, 0
        self.color = rgba("#22a06b" if torrent else "#5b7cfa")
        self.connect("map", lambda *_a: self.animate(self.live and moving() and not thrift()))
        self.connect("unmap", lambda *_a: self.animate(False))

    def _frame(self, _widget, _clock):
        now = GLib.get_monotonic_time()
        if now - self.last > 40000:  # двадцати пяти кадров точкам хватает
            self.last = now
            self.queue_draw()
        return True

    def draw(self, paint, w, h):
        ink, y, r = self.ink, 36, 25
        xs = [w * .15, w * .5, w * .85]
        color = self.color if self.live else fade(ink, .4)
        t = time.monotonic() * .38
        for n in (0, 1):
            x1, x2 = xs[n] + r + 8, xs[n + 1] - r - 8
            paint.box(x1, y - 1.5, x2 - x1, 3, fade(color, .3), 1.5)
            if self.live:
                for k in range(3):
                    part = (t + k / 3 + n * .15) % 1
                    paint.dot(x1 + (x2 - x1) * part, y, 4.5, fade(color, math.sin(part * math.pi) ** .5))
        if self.torrent and self.live:  # те, кто раздаёт: чем их больше, тем быстрее
            many = max(3, min(14, round(self.peers ** .6))) if self.peers else 5
            for k in range(many):
                a = 2 * math.pi * k / many + t * .5
                px, py = xs[0] + math.cos(a) * (r + 7), y + math.sin(a) * (r + 7)
                paint.dot(px, py, 3, fade(color, .85))
        for i, (x, (icon, words)) in enumerate(zip(xs, self.stops_)):
            size = 17 if self.torrent and i == 0 else r
            paint.dot(x, y, size, fade(color, .2))
            paint.icon(icon, x - (9 if size < r else 13), y - (9 if size < r else 13), 18 if size < r else 26, color if self.live else fade(ink, .5))
            paint.text(words, x, 74, 14, fade(ink, .92), 700, .5, width=w * .33 if i != 1 else w * .36)
