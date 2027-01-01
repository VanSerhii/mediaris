"""Скринсейвер: живые картины во весь экран под музыку. Рисует их light, здесь окно, управление и настройки."""
import colorsys
import ctypes
import os
import random
import time

import numpy as np
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import light
from .analyze import BANDS, FPS
from .art import Canvas, Cover, moving, rect, rgba, rounded, thrift
from .base import _
from .ui import box, icon_button, label
from .videoview import _address
from .visuals import Tap

LEVELS = (1080, 900, 720, 540, 405, 300, 216, 160)  # высота, в которой считается сцена


def names():
    return {"fluid": _("Живые краски"), "glass": _("Стекло"), "field": _("Поле точек"), "silk": _("Шёлк"), "orb": _("Жидкий металл"), "galaxy": _("Галактика"), "tunnel": _("Тоннель"),
            "kaleido": _("Калейдоскоп"), "lava": _("Лава")}


def chosen(settings):
    """Сцены, которые человек оставил. Убрал все - показываем все."""
    return [n for n in light.SCENES if n not in settings["saver_off"]] or list(light.SCENES)


def tones(colors, scene, own=False):
    """Три цвета сцены: с обложки или свои. Бледный или повторный цвет обложки заменяем соседом по кругу:
    рядом с рыжим - розовый и фиолетовый, рядом с синим - бирюза. Болотных оттенков так не бывает."""
    found = [colorsys.rgb_to_hsv(*tuple(rgba(c))[:3]) for c in (colors or [])[:3]]
    found = [c for c in found if c[1] > .3 and c[2] > .2]
    if own or not found:
        return [light.linear(tuple(rgba(c))[:3]) for c in light.TONES[scene]]
    hues = []
    for h, _s, _v in found:
        if all(min(abs(h - x), 1 - abs(h - x)) > .07 for x in hues) and not (hues and .12 < h < .40):
            hues.append(h)
    side = .11 if .15 < hues[0] < .50 else -.11
    while len(hues) < 3:
        h = (hues[-1] + side) % 1
        while any(min(abs(h - x), 1 - abs(h - x)) < .07 for x in hues):
            h = (h + side / 2) % 1
        hues.append(h)
    _h, strong, bright = found[0]
    return [light.linear(colorsys.hsv_to_rgb(h, max(.68, strong), bright)) for h in hues]


class LightView(Gtk.GLArea):
    """Полотно: берёт звук, ведёт время и сам подбирает чёткость под видеокарту."""
    __gtype_name__ = "MxLightView"

    def __init__(self, window, scene, failed):
        super().__init__(hexpand=True, vexpand=True, auto_render=False, has_depth_buffer=False)
        self.set_allowed_apis(Gdk.GLAPI.GL | Gdk.GLAPI.GLES)
        self.set_required_version(3, 0)
        self.window, self.scene, self.failed = window, scene, failed
        self.light, self.ear, self.tap = None, light.Ear(), Tap()
        self.fbo, self.last, self.show = None, 0.0, 0.0
        self.step, self.best, self.took, self.since = LEVELS.index(720), 0, [], 0.0
        self.colors, self.frames = None, 0
        self.connect("realize", self._realize)
        self.connect("unrealize", self._gone)
        self.connect("render", self._render)
        self.connect("map", lambda *_a: self.add_tick_callback(self._tick))
        self.connect("unmap", lambda *_a: self.tap.stop())

    def _realize(self, _a):
        self.make_current()
        try:
            if self.get_error():
                raise light.Broken(self.get_error().message)
            self.light = light.Light(lambda n: _address(None, n), self.get_context().get_use_es())
            self.fbo = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))(_address(None, b"glGetIntegerv"))
        except light.Broken as error:
            return self._broken(error)
        if any(w in self.light.renderer.lower() for w in ("llvmpipe", "softpipe", "swrast", "software")):
            self.step = self.best = LEVELS.index(216)  # рисует процессор: сразу берём посильное

    def _broken(self, error):
        print("saver:", error)
        self.light = None
        GLib.idle_add(lambda: self.failed() and False)

    def _gone(self, _a):
        self.tap.stop()
        if self.light:
            self.make_current()
            self.light.free()
            self.light = None

    # ---- звук ----------------------------------------------------------------------------
    def _sound(self):
        w = self.window
        now, playing = w.play_clock()
        bands = w.now.visual.bands
        ready = bands is not None and len(bands)
        if playing and not ready and not self.tap.alive:
            self.tap.start()  # радио, песни с сервера и ещё не разобранные файлы слушаем на ходу
        elif (ready or not playing) and self.tap.alive:
            self.tap.stop()
        if not playing:
            return np.zeros(BANDS, np.float32)
        if not ready:
            return self.tap.level
        spot = now * FPS
        i = int(spot)
        if not 0 <= i < len(bands):
            return np.zeros(BANDS, np.float32)
        after = bands[min(i + 1, len(bands) - 1)].astype(np.float32)
        return (bands[i] + (after - bands[i]) * (spot - i)) / 255

    # ---- кадр ----------------------------------------------------------------------------
    def _tick(self, _w, clock):
        if not self.get_mapped() or not self.light:
            return False
        now = clock.get_frame_time() / 1e6
        gap = now - self.last
        if gap < (.030 if thrift() else .0145):  # на экранах 120-240 Гц хватает 60 кадров
            return True
        self.last = now
        self.dt = min(gap, .1) if gap < 5 else .016
        self.ear.hear(self._sound(), self.dt)
        if not moving():
            self.ear.beat *= .4  # в системе выключено движение: без вспышек
        self._adapt(gap, now)
        self.show = min(1.0, self.show + self.dt / .9)
        self.queue_render()
        return True

    def _adapt(self, gap, now):
        """Не успеваем - считаем мельче, есть запас - чётче. Уровень, который не потянули, второй раз не пробуем."""
        if gap > 1:
            self.took = []
            return
        self.took.append(gap)
        if len(self.took) < 45 and sum(self.took) < 1.5:
            return
        usual, self.took = float(np.median(self.took)), []
        slow = .050 if thrift() else .0235
        if usual > slow and self.step < len(LEVELS) - 1:
            self.best = self.step + 1
            self.step += 2 if usual > slow * 1.9 and self.step < len(LEVELS) - 2 else 1
            self.since = now
        elif usual < slow * .78 and self.step > self.best and now - self.since > 5:
            self.step -= 1
            self.since = now

    def _render(self, _a, _gl):
        if not self.light:
            return False
        target = ctypes.c_int()
        self.fbo(0x8CA6, ctypes.byref(target))
        scale = self.get_scale_factor()
        w, h = self.get_width() * scale, self.get_height() * scale
        if w < 2 or h < 2:
            return True
        tall = min(h, LEVELS[self.step])
        goal = tones(self.window.colors, self.scene, self.window.app.settings["saver_tones"] == "own")
        k = min(1, self.dt * 1.5)
        self.colors = [tuple(a + (b - a) * k for a, b in zip(x, y)) for x, y in zip(self.colors, goal)] if self.colors else goal
        try:
            self.light.resize(max(2, round(w * tall / h)), tall)
            self.light.change(self.scene)
            self.light.draw(target.value, w, h, self.ear, self.dt, self.colors, self.show)
            self.frames += 1
        except light.Broken as error:
            self._broken(error)
        return True


class Saver(Gtk.Window):
    """Само окно. Мышь показывает панель, щелчок или Esc закрывает; включился сам - закроется от любого движения."""

    def __init__(self, window, scenes=None, alone=False):
        super().__init__(title=_("Скринсейвер"), transient_for=window, destroy_with_parent=True, decorated=False, css_classes=["mx-saver"])
        self.window, self.app, self.alone = window, window.app, alone
        s = self.app.settings
        self.scenes = scenes or chosen(s)
        self.at, self.born = random.randrange(len(self.scenes)), time.monotonic()
        self.shown = self.born
        self.turned, self.seen, self.quiet, self.spot, self.timers = self.born, 0.0, 0.0, None, []
        self.view = LightView(window, self.scenes[self.at], self._failed)
        self.cover = Cover(self.app.images, size=92, radius=14)
        self.title, self.artist = label("", "mx-saver-title", cut=True), label("", "mx-saver-note", cut=True)
        self.card = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE, transition_duration=900, halign=Gtk.Align.START, valign=Gtk.Align.END, can_target=False,
                                 child=box(self.cover, box(self.title, self.artist, vertical=True, spacing=2, valign=Gtk.Align.CENTER), spacing=20, margin_start=48, margin_bottom=44, margin_end=48))
        self.name = label("", "mx-saver-name", xalign=.5, width_chars=16)
        p = self.app.player
        self.play = icon_button("media-playback-pause-symbolic", _("Играть или пауза"), p.toggle, ["circular"])
        back, ahead = icon_button("go-previous-symbolic", _("Предыдущая картина (←)"), lambda: self.turn(-1), ["circular"]), icon_button("go-next-symbolic", _("Следующая картина (→)"), lambda: self.turn(1), ["circular"])
        back.set_visible(len(self.scenes) > 1)
        ahead.set_visible(len(self.scenes) > 1)
        strip = box(back, self.name, ahead, icon_button("media-skip-backward-symbolic", _("Предыдущая песня"), p.previous, ["circular"]), self.play,
                    icon_button("media-skip-forward-symbolic", _("Следующая песня"), lambda: p.next(), ["circular"]),
                    icon_button("window-close-symbolic", _("Закрыть (Esc)"), self.close, ["circular"]), spacing=6, classes=["mx-saver-strip"])
        self.strip = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE, transition_duration=250, child=strip, halign=Gtk.Align.CENTER, valign=Gtk.Align.START, margin_top=34)
        body = Gtk.Overlay(child=self.view)
        body.add_overlay(self.card)
        body.add_overlay(self.strip)
        self.set_child(body)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        mouse = Gtk.EventControllerMotion()
        mouse.connect("motion", self._moved)
        self.add_controller(mouse)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: self.close())
        self.view.add_controller(click)
        self.hooks = [p.connect("media", lambda *_a: self._song()), p.connect("streamtitle", lambda *_a: self._song(False)), p.connect("state", lambda *_a: self._state())]
        self.cookie = self.app.inhibit(self, Gtk.ApplicationInhibitFlags.IDLE, _("Идёт скринсейвер"))
        self.timers.append(GLib.timeout_add(500, self._second))
        self.connect("close-request", self._closed)
        self.set_cursor(Gdk.Cursor.new_from_name("none"))
        self._song(False)
        self._state()
        self._named()

    def start(self):
        surface = self.window.get_surface()
        monitor = self.get_display().get_monitor_at_surface(surface) if surface else None
        if monitor:
            area = monitor.get_geometry()
            self.set_default_size(area.width, area.height)
        self.fullscreen_on_monitor(monitor) if monitor else self.fullscreen()
        self.present()

    def _failed(self):
        self.close()
        self.window.app.toast(_("Видеокарта не смогла показать скринсейвер"))

    def _closed(self, *_a):
        for hook in self.hooks:
            self.app.player.disconnect(hook)
        for t in self.timers:
            GLib.source_remove(t)
        self.hooks, self.timers = [], []
        if self.cookie:
            self.app.uninhibit(self.cookie)
            self.cookie = 0
        self.window.saver = None
        self.window.touched = time.monotonic()
        return False

    # ---- картины ---------------------------------------------------------------------------
    def turn(self, step=1):
        if len(self.scenes) < 2:
            return
        self.at = (self.at + step) % len(self.scenes)
        self.view.scene, self.turned = self.scenes[self.at], time.monotonic()
        self._named()

    def _named(self):
        self.name.set_label(names()[self.scenes[self.at]])

    def _song(self, changed=True):
        m = self.app.player.current
        if not m:
            return
        title, note = self.window.names()
        self.title.set_label(title)
        self.artist.set_label(note)
        self.artist.set_visible(bool(note))
        self.cover.icon = "mx-radio-symbolic" if m.kind == "station" else "mx-music-symbolic"
        self.cover.contain = m.kind == "station"
        self.cover.show_image(m.cover, m.extra.get("album") or m.title)
        self.shown = time.monotonic()
        if changed and self.app.settings["saver_change"] < 0:
            self.turn()

    def _state(self):
        self.play.set_icon_name("media-playback-start-symbolic" if self.app.player.paused else "media-playback-pause-symbolic")

    def _second(self):
        now, s, p = time.monotonic(), self.app.settings, self.app.player
        mode = s["saver_title"]
        self.card.set_reveal_child(bool(p.current) and (mode == "always" or mode == "start" and now - self.shown < 8 or self.strip.get_reveal_child()))
        if now - self.seen > 3 and self.strip.get_reveal_child():
            self.strip.set_reveal_child(False)
            self.set_cursor(Gdk.Cursor.new_from_name("none"))
        if s["saver_change"] > 0 and now - self.turned > s["saver_change"]:
            self.turn()
        # музыка кончилась: через пару минут уходим, чтобы экран мог погаснуть
        if p.active and not p.paused:
            self.quiet = now
        elif not self.quiet:
            self.quiet = now
        elif now - self.quiet > 120:
            self.close()
        return True

    # ---- мышь и клавиши ----------------------------------------------------------------------
    def _moved(self, _c, x, y):
        if self.spot is None or time.monotonic() - self.born < .9:
            self.spot = x, y
            return
        if abs(x - self.spot[0]) + abs(y - self.spot[1]) < 14:
            return
        self.spot = x, y
        if self.alone:
            return self.close()
        self.seen = time.monotonic()
        if not self.strip.get_reveal_child():
            self.strip.set_reveal_child(True)
            self.set_cursor(None)

    def _key(self, _c, code, _hard, state):
        p, code = self.app.player, Gdk.keyval_to_lower(code)
        media = {Gdk.KEY_AudioPlay: p.toggle, Gdk.KEY_AudioPause: p.pause, Gdk.KEY_AudioNext: lambda: p.next(), Gdk.KEY_AudioPrev: p.previous, Gdk.KEY_AudioStop: p.pause}
        if code in media:
            media[code]()
            return True
        if code in (Gdk.KEY_AudioRaiseVolume, Gdk.KEY_AudioLowerVolume, Gdk.KEY_AudioMute):
            return False
        if self.alone:
            self.close()
            return True
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        act = {Gdk.KEY_Left: p.previous if ctrl else lambda: self.turn(-1), Gdk.KEY_Right: (lambda: p.next()) if ctrl else lambda: self.turn(1), Gdk.KEY_space: p.toggle,
               Gdk.KEY_Up: lambda: self.window._louder(5), Gdk.KEY_Down: lambda: self.window._louder(-5), Gdk.KEY_Control_L: lambda: None, Gdk.KEY_Control_R: lambda: None}.get(code, self.close)
        act()
        return True


def launch(window, scenes=None, alone=False):
    """Открыть скринсейвер. Повторный вызов закрывает."""
    if window.saver:
        return window.saver.close()
    window.saver = Saver(window, scenes, alone)
    window.saver.start()


def watch(window):
    """Раз в несколько секунд: играет музыка, окно впереди, никто ничего не трогает - включаемся сами."""
    app = window.app
    wait, p = app.settings["saver_auto"] * 60, app.player
    if not wait or window.saver or time.monotonic() - window.touched < wait or not window.is_active() or window.mini or window.couch.on or window.kids.on or window.get_visible_dialog() is not None:
        return True
    if not p.current or p.paused or not p.active or p.has_video or p.current.kind not in ("track", "station", "url"):
        return True

    def answer(bus, result):
        try:
            idle = bus.call_finish(result).unpack()[0] / 1000
        except GLib.Error:
            idle = wait  # не GNOME: верим тому, что видело само окно
        if idle >= wait and not window.saver and window.is_active():
            launch(window, alone=True)
    bus = app.get_dbus_connection()
    if not bus:
        launch(window, alone=True)
    else:
        bus.call("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core", "org.gnome.Mutter.IdleMonitor", "GetIdletime", None, GLib.VariantType("(t)"),
                 Gio.DBusCallFlags.NONE, 2000, None, answer)
    return True


def picture(name):
    return Gdk.Texture.new_from_filename(os.path.join(light.HERE, name + ".jpg"))


class Shot(Canvas):
    """Снимок сцены: заполняет своё место целиком."""
    __gtype_name__ = "MxShot"

    def __init__(self, texture):
        super().__init__(140, 84, hexpand=True)
        self.texture = texture

    def draw(self, paint, w, h):
        tall = max(h, w * 9 / 16)
        paint.snap.push_rounded_clip(rounded(0, 0, w, h, 12))
        paint.snap.append_texture(self.texture, rect((w - tall * 16 / 9) / 2, (h - tall) / 2, tall * 16 / 9, tall))
        paint.snap.pop()


def cards(window, settings):
    """Сцены для настроек: щелчок оставляет или убирает, кнопка на картинке показывает."""
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=2, max_children_per_line=3, homogeneous=True, column_spacing=10, row_spacing=10)
    for name, title in names().items():
        image = Shot(picture(name))
        over = Gtk.Overlay(child=image)
        show = icon_button("media-playback-start-symbolic", f"{_('Показать')}: {title}", lambda n=name: launch(window, [n]), ["circular", "mx-saver-try"])
        show.remove_css_class("flat")
        show.set_halign(Gtk.Align.CENTER)
        show.set_valign(Gtk.Align.CENTER)
        over.add_overlay(show)
        check = Gtk.CheckButton(label=title, active=name not in settings["saver_off"], css_classes=["mx-saver-check"])

        def toggled(c, n=name):
            off = [x for x in settings["saver_off"] if x != n]
            settings.put("saver_off", off if c.get_active() else [*off, n])
        check.connect("toggled", toggled)
        tap = Gtk.GestureClick()
        tap.connect("released", lambda _g, _n, _x, _y, c=check: c.set_active(not c.get_active()))
        image.add_controller(tap)
        child = Gtk.FlowBoxChild(child=box(over, check, vertical=True, spacing=6), focusable=False)
        flow.append(child)
    return flow
