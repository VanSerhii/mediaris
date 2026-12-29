"""Предпросмотр: плитка под указателем оживает. Один проигрыватель на всю программу, подключается только на время показа."""
import json
import time

from gi.repository import Adw, GLib, Graphene, Gsk, Gtk

from . import engine
from .art import Cover, moving
from .base import USER_AGENT, _
from .ui import box, label
from .videoview import VideoView
from .zoom import Zoom

SPOTS = (.12, .3, .47, .63, .8)   # фильм показываем нарезкой: по несколько секунд из разных мест
SCENE = 6
FORGOT = 60  # секунд без движения мыши


class Peek:
    """Что показать: адрес, подписи и (для ТВ) чьё подключение займёт."""

    def __init__(self, uri="", title="", note="", more="", part=0.0, cover="", live=False, headers=None, source=0, contain=False, find=None,
                 start=0):
        self.uri, self.title, self.note, self.more, self.part = uri, title, note, more, part
        self.cover, self.live, self.headers, self.source, self.contain = cover, live, headers or {}, source, contain
        self.find, self.start = find, start   # find() - узнать адрес в фоне


class Preview(Gtk.Widget):
    """Слой над страницами. Щелчки пропускает: нажимают по-прежнему на саму плитку."""
    __gtype_name__ = "MxPreview"

    def __init__(self, app, window):
        super().__init__(can_target=False, hexpand=True, vexpand=True)
        self.app, self.window = app, window
        self.cover = Cover(app.images, radius=0, icon="mx-tv-symbolic")
        self.cover.shade = False
        self.video = Gtk.Box(opacity=0)
        self.spin = Adw.Spinner(halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=10, margin_end=10, width_request=20, height_request=20)
        self.mark = label("", "mx-tag", "mx-live", halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=10, margin_start=10)
        self.bar = Gtk.ProgressBar(css_classes=["mx-peekbar"], valign=Gtk.Align.END)
        screen = Gtk.Overlay(child=self.cover)
        for w in (self.video, self.spin, self.mark, self.bar):
            screen.add_overlay(w)
        self.title = label("", "mx-peektitle", cut=True)
        self.note = label("", "mx-peeknote", wrap=True, lines=2, cut=True)
        self.more = label("", "mx-note", wrap=True, lines=2, cut=True)
        for w in (self.title, self.note, self.more):
            w.set_max_width_chars(1)
        self.panel = box(screen, box(self.title, self.note, self.more, vertical=True, spacing=2, classes=["mx-peekwords"]), vertical=True,
                         classes=["mx-peek"])
        self.panel.set_overflow(Gtk.Overflow.HIDDEN)
        self.panel.set_parent(self)
        self.panel.set_visible(False)
        self.mpv = self.view = self.holder = None
        self.card = self.peek = None
        self.grow, self.anim = 0.0, None
        self.spot = self.want = None
        self._wait = self._scene = self._idle = self._tick = self._begin = 0
        self.token = 0
        self.began = 0.0
        self.scene = 0
        app.player.connect("state", lambda *_a: self._guard())
        self.connect("unmap", lambda *_a: self.close())

    # ---- вызывают плитки ------------------------------------------------------
    def enter(self, card):
        s = self.app.settings
        self._cancel()
        if self.card is not None and self.card is not card:
            self.close()
        self.want = card
        row, peek = card.row, card.peek
        if row is None or not peek or self.window.stage_full or self.window.now_open or self.window.mini:
            return

        def go():
            self._wait = 0
            if self.want is card and card.row is row and card.get_mapped() and self.window.get_visible_dialog() is None:
                about = peek(row)
                if about and s["preview_tv" if about.live else "preview_video"]:
                    self.open(card, about)
            return False
        self._wait = GLib.timeout_add(int(s["preview_delay"]), go)

    def leave(self, card):
        if self.want is card:
            self.want = None
        self._cancel()
        if self.card is card:
            self.close()

    def _cancel(self):
        if self._wait:
            GLib.source_remove(self._wait)
            self._wait = 0

    # ---- показ --------------------------------------------------------------------
    def open(self, card, peek):
        self.close(True)
        self.token += 1
        self.card, self.peek = card, peek
        self.spot = self._place(card)
        if not self.spot:
            self.card = None
            return
        if self._idle:
            GLib.source_remove(self._idle)
            self._idle = 0
        self.cover.contain, self.cover.icon = peek.contain, card.cover.icon
        self.cover.show_image(peek.cover or "", card.cover.name)
        self.title.set_label(peek.title)
        busy = peek.live and self.busy(peek)
        more = _("Подключение у оператора одно, и оно занято. Щёлкните, чтобы переключить") if busy else peek.more
        self.more.set_lines(2 if peek.uri or peek.find else 5)
        for w, text in ((self.note, peek.note), (self.more, more)):
            w.set_label(text or "")
            w.set_visible(bool(text))
        self.bar.set_visible(peek.part > 0)
        self.bar.set_fraction(min(1, peek.part))
        self.mark.set_visible(False)
        self.spin.set_visible(not busy and bool(peek.uri or peek.find))
        self.video.set_opacity(0)
        self.panel.set_visible(True)
        self._flow(1)
        card.cover.quiet = True
        card.cover.queue_draw()
        self._seen = time.monotonic()
        self._tick = GLib.timeout_add(100, self._follow)
        if busy:
            return
        token = self.token
        if peek.uri:  # проигрыватель заводим, когда окошко уже выросло: рост идёт ровно
            self._begin = GLib.timeout_add(170, self._start, token, peek.uri)
        elif peek.find:
            self.app.background(lambda: _quiet(peek.find), lambda uri: uri and self._start(token, uri))

    def _start(self, token, uri):
        self._begin = 0
        if token != self.token or not self.card:
            return False
        s, peek = self.app.settings, self.peek
        if not self.mpv:
            self.mpv = engine.mpv.MPV(
                vo="libmpv", hwdec="auto-safe" if s["hwdec"] else "no", config=False, terminal=False, ytdl=False, network_timeout=12, osd_level=0,
                input_default_bindings=False, input_vo_keyboard=False, video_timing_offset=0, scale="bilinear", cscale="bilinear", sid="no",
                demuxer_max_bytes="16MiB", demuxer_max_back_bytes="2MiB", cache_pause="no", vd_lavc_threads=2, idle="yes", keep_open="yes",
                audio_client_name="Mediaris", volume_max=100, **({"ao": self.app.quiet_sound} if getattr(self.app, "quiet_sound", "") else {}))
            self.mpv.observe_property("time-pos", self._time)
        head = dict(peek.headers)
        m = self.mpv
        try:
            m["user-agent"] = head.pop("User-Agent", "") or USER_AGENT
            m["referrer"] = head.pop("Referer", "")
            m["http-header-fields"] = [f"{k}: {v}" for k, v in head.items()]
            self.loud = s["preview_sound"] and self.app.player.paused
            m["aid"] = "auto" if self.loud else "no"
            m["volume"] = 0
            m["start"] = f"{peek.start:.0f}" if peek.start else "0" if peek.live else f"{SPOTS[0] * 100:.0f}%"
            m["pause"] = False
        except (AttributeError, RuntimeError, SystemError, ValueError, TypeError):
            pass
        self.view = VideoView(self.mpv)
        self.view.set_can_target(False)
        self.holder = Zoom(self.view, hexpand=True, vexpand=True)
        self.holder.scale(1 / self.window.deck.factor)
        self.uri, self.began, self.scene = uri, time.monotonic(), 0

        def ready(*_a):
            if self.view and self.view.problem:
                return self.spin.set_visible(False)
            GLib.idle_add(lambda: token == self.token and self.mpv and self.mpv.command("loadfile", uri, "replace") and False,
                          priority=GLib.PRIORITY_DEFAULT)  # иначе показ ждал бы, пока закончится анимация
        self.view.connect_after("realize", ready)
        self.video.append(self.holder)
        return False

    def _time(self, _name, value):  # поток libmpv
        if value is not None and not self.scene:
            self.scene = 1
            GLib.idle_add(self._first, self.token, priority=GLib.PRIORITY_DEFAULT)

    def _first(self, token):
        """Пошли кадры: проявляем картинку."""
        if token != self.token or not self.card or not self.view:
            return False
        self.spin.set_visible(False)
        peek = self.peek
        self.mark.set_label(_("ЭФИР"))
        self.mark.set_visible(peek.live)

        def show(v):
            self.video.set_opacity(v)
            if self.loud and self.mpv:
                self.mpv["volume"] = v * min(100, self.app.player.loudness)
        self.fade = Adw.TimedAnimation.new(self, 0, 1, 260, Adw.CallbackAnimationTarget.new(show))
        GLib.timeout_add(90, lambda: token == self.token and self.fade.play() and False)
        if not peek.live:
            self._scene = GLib.timeout_add_seconds(SCENE, self._jump, token)
        return False

    def _jump(self, token):
        if token != self.token or not self.mpv:
            self._scene = 0
            return False
        share = SPOTS[self.scene % len(SPOTS)]
        self.scene += 1
        try:
            self.mpv.command_async("seek", share * 100, "absolute-percent+keyframes")
        except (AttributeError, RuntimeError, SystemError, ValueError):
            pass
        return True

    def close(self, now=False):
        if self.card is None and not self.panel.get_visible():
            return
        self.token += 1
        for name in ("_scene", "_begin"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)
        if self._tick:
            GLib.source_remove(self._tick)
            self._tick = 0
        if self.card:
            self.card.cover.quiet = False
            self.card.cover.queue_draw()
        self.card = None
        if self.mpv:
            try:
                self.mpv.command("stop")
            except (SystemError, RuntimeError):
                pass
        if self.holder:
            self.view.release()
            self.video.remove(self.holder)
            self.view = self.holder = None
        if now or not moving():
            self._hide()
        else:
            self._flow(0, self._hide)
        if not self._idle:
            self._idle = GLib.timeout_add_seconds(40, self._rest)

    def _hide(self):
        if self.anim:
            self.anim.pause()
        self.grow = 0
        self.panel.set_visible(False)

    def _rest(self):
        """Давно не наводили: проигрыватель и его память освобождаются."""
        self._idle = 0
        if self.card is None:
            self.stop()
            self.app.tidy()
        return False

    def stop(self):
        if self.card:
            self.close(True)
        player, self.mpv = self.mpv, None
        if player:
            player.terminate()

    def _flow(self, goal, done=None):
        if self.anim:
            self.anim.pause()

        def move(v):
            self.grow = v
            self.queue_allocate()
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, self.grow, goal, 210 if goal else 130, Adw.CallbackAnimationTarget.new(move))
        self.anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        if done:
            mine = self.anim
            self.anim.connect("done", lambda *_a: self.anim is mine and self.card is None and done())
        self.anim.play()

    # ---- подключения оператора ---------------------------------------------------------
    def busy(self, peek):
        """Займёт ли показ подключение, которого у оператора уже нет."""
        limit = self._limit(peek.source)
        used = self.app.db.value("SELECT count(*) FROM timers t JOIN channels c ON c.id=t.channel WHERE t.state='work' AND c.source=?",
                                 peek.source) or 0
        used += self._same(peek.source)
        return bool(limit) and used >= limit

    def _limit(self, source):
        if str(source) in self.app.settings["preview_single"]:
            return 1
        text = self.app.db.value("SELECT info FROM sources WHERE id=?", source)
        try:
            return int(json.loads(text or "{}").get("limit") or 0)
        except (ValueError, AttributeError, TypeError):
            return 0

    def _same(self, source):
        """Идёт ли сейчас канал того же оператора."""
        p = self.app.player
        m = p.current
        if not m or m.kind not in ("channel", "archive", "movie") or not (p.active or p.loading):
            return 0
        return int(self.app.db.value("SELECT source FROM channels WHERE id=?", m.ref) == source)

    def _guard(self):
        """Из-за второго подключения запнулся основной канал: убираем показ и запоминаем это про оператора."""
        p = self.app.player
        if self.card and self.view and self.peek.source and p.loading and p._tries and time.monotonic() - self.began < 15 \
                and self._same(self.peek.source):
            single, source = self.app.settings["preview_single"], str(self.peek.source)
            self.close()
            if source not in single:
                self.app.settings.put("preview_single", [*single, source])
                self.app.toast(_("Оператор не даёт смотреть два канала сразу. Пока идёт эфир, предпросмотр покажет только программу"))

    # ---- место на экране ------------------------------------------------------------------
    def _place(self, card):
        good, r = card.cover.compute_bounds(self)
        return (r.get_x(), r.get_y(), r.get_width(), r.get_height()) if good and r.get_width() > 20 else None

    def _follow(self, *_a):
        """Страницу прокрутили, ушли в другое окно или забыли мышь на плитке - показ закрывается."""
        spot = self._place(self.card) if self.card and self.card.get_mapped() else None
        if not spot or abs(spot[0] - self.spot[0]) + abs(spot[1] - self.spot[1]) > 6 or self.window.stage_full \
                or self.window.get_visible_dialog() is not None or self.card.row is None \
                or time.monotonic() - max(self._seen, self.window.touched) > FORGOT:
            self._tick = 0
            self.close()
            return False
        return True

    def do_measure(self, _orientation, _size):
        return 0, 0, -1, -1

    def do_size_allocate(self, w, h, _b):
        if not self.panel.get_visible() or not self.spot:
            return
        x, y, cw, ch = self.spot
        width = int(max(320, min(460, cw * 1.55)))
        width = min(width, w - 24)
        self.cover.ratio = 16 / 9
        least = self.panel.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        width = max(width, least)
        height = self.panel.measure(Gtk.Orientation.VERTICAL, width)[1]
        px = max(12, min(w - width - 12, x + cw / 2 - width / 2))
        py = max(12, min(h - height - 12, y + ch / 2 - width * 9 / 32))
        k = cw / width + (1 - cw / width) * self.grow  # растёт из самой плитки
        cx, cy = x + (px - x) * self.grow, y + (py - y) * self.grow
        self.panel.allocate(width, height, -1, Gsk.Transform().translate(Graphene.Point().init(cx, cy)).scale(k, k))
        self.panel.set_opacity(min(1, self.grow * 2.5))

    def do_snapshot(self, snap):
        if self.panel.get_visible():
            self.snapshot_child(self.panel, snap)


def _quiet(call):
    try:
        return call()
    except Exception as error:
        print("preview:", type(error).__name__)
        return ""

