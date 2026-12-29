"""Трейлеры: поверхность, на которой идёт ролик, и большая афиша на странице сервера.
Ролик YouTube показывает только проигрыватель самого YouTube, целиком: без обрезки, со своими кнопками, и поверх него ничего нет. Так требуют его условия."""
import json
import time

from gi.repository import Adw, Gdk, GLib, Gsk, Gtk

from . import engine
from .art import Canvas, dark, fade, moving, point, rect, rgba, stop, thrift
from .base import USER_AGENT, _, span
from .ui import box, clear, icon_button, label, pill
from .videoview import VideoView
from .zoom import Zoom

SPOTS = (.14, .32, .5, .68)
WAIT = 15           # секунд ждём первый кадр
STAY = 12           # столько стоит картинка, если ролика нет
LOOK = .7           # столько видна картинка фильма, прежде чем пойдёт видео
FRAME = 3.4         # столько стоит один кадр, если фильма на сервере нет

TERMS = "https://www.youtube.com/t/terms"
HOME = "https://io.github.vanserhii.mediaris/"  # так YouTube просит представляться программам: адрес из имени программы
EMBED = """<!DOCTYPE html><html><head><meta name="referrer" content="strict-origin-when-cross-origin"><style>html,body{margin:0;height:100%;overflow:hidden;background:#000}
#p{position:absolute;inset:0;width:100%;height:100%;border:0}</style></head><body><div id="p"></div><script>
var P, loud = LOUD; function say(t) { window.webkit.messageHandlers.trailer.postMessage(t); }
function onYouTubeIframeAPIReady() { P = new YT.Player('p', {width: '100%', height: '100%', videoId: KEY, playerVars: {autoplay: 1, mute: loud ? 0 : 1, playsinline: 1, origin: location.origin},
  events: {onError: function () { say('fail'); }, onStateChange: function (e) { if (e.data == 1) say('play'); if (e.data == 0) say('end'); }}}); }
setInterval(function () { if (P && P.getDuration && P.getDuration()) say('t' + P.getCurrentTime() / P.getDuration()); }, 500);
var s = document.createElement('script'); s.src = 'https://www.youtube.com/iframe_api'; s.onerror = function () { say('fail'); }; document.head.appendChild(s);
</script></body></html>"""


class Trailer(Gtk.Overlay):
    """Показывает ролик: ('yt', ключ), ('file', адрес) или ('scenes', адрес) - нарезка самого фильма, ('film', адрес, заголовки, источник) - то же через Lampac. tell(что): play, end, fail."""
    __gtype_name__ = "MxTrailer"
    FADE = 350

    def __init__(self, app, tell, fill=True):
        super().__init__(hexpand=True, vexpand=True, opacity=0, can_target=not fill)
        self.app, self.tell, self.fill = app, tell, fill
        self.stagebox = Gtk.Box(hexpand=True, vexpand=True)
        self.set_child(self.stagebox)
        self.mpv = self.view = self.web = self.source = None
        self.token, self.part, self.loud, self.live, self.ahead, self.scene, self.began = 0, 0.0, False, False, False, 0, 0
        self._timers = []
        self.connect("unmap", lambda *_a: self.stop())

    def show(self, source, loud=False, ahead=False):
        """ahead - открыть, дойти до первого кадра и ждать команды start()."""
        self.stop()
        self.source, self.loud, self.ahead = source, loud, ahead
        kind, value = source[:2]
        if kind == "find":
            return self._find(value, *source[2:])
        if kind in ("vk", "rutube"):
            return self._embed(value, kind)
        if kind == "yt":
            return self._embed(value)
        self._direct(kind, value, source[2] if kind == "film" else {})

    # ---- mpv ------------------------------------------------------------------------
    def _direct(self, kind, value, headers={}):
        token, s = self.token, self.app.settings
        try:
            self.mpv = m = engine.mpv.MPV(
                vo="libmpv", hwdec="auto-safe" if s["hwdec"] else "no", config=False, terminal=False, ytdl=False, network_timeout=12, osd_level=0, input_default_bindings=False,
                input_vo_keyboard=False, video_timing_offset=0, sid="no", demuxer_max_bytes="24MiB", demuxer_max_back_bytes="1MiB", cache_pause=False, hr_seek="no", demuxer_lavf_analyzeduration=.6, pause=self.ahead, idle="yes", keep_open="yes", volume_max=100,
                panscan=1.0 if self.fill else 0.0, audio_client_name="Mediaris",
                **({"ao": self.app.quiet_sound} if getattr(self.app, "quiet_sound", "") else {}))
        except Exception as error:  # старая libmpv или нет библиотеки
            print("trailer:", type(error).__name__)
            return self._failed(token)
        headers = dict(headers)
        m["user-agent"], m["referrer"] = headers.pop("User-Agent", "") or USER_AGENT, headers.pop("Referer", "")
        m["http-header-fields"] = [f"{k}: {v}" for k, v in headers.items()]
        m["volume"], m["mute"] = min(100, self.app.player.loudness), not self.loud
        if kind in ("scenes", "film"):
            m["start"] = f"{SPOTS[0] * 100:.0f}%"
            m["aid"] = "auto" if self.loud else "no"  # без звука дорожку не качаем
        m.observe_property("time-pos", lambda _n, v: v is not None and not self.live and GLib.idle_add(self._first, token, priority=GLib.PRIORITY_DEFAULT))
        m.observe_property("percent-pos", lambda _n, v: setattr(self, "part", (v or 0) / 100))
        m.observe_property("eof-reached", lambda _n, v: v and GLib.idle_add(self._over, token, priority=GLib.PRIORITY_DEFAULT))
        m.observe_property("idle-active", lambda _n, v: GLib.idle_add(self._idle, token, bool(v), priority=GLib.PRIORITY_DEFAULT))
        self._asked = False
        self.view = VideoView(m)
        self.view.set_can_target(False)
        self.holder = Zoom(self.view, hexpand=True, vexpand=True)
        self.holder.scale(1 / self.app.window.deck.factor)

        def ready(*_a):
            if token == self.token and self.view and not self.view.problem:
                GLib.idle_add(lambda: token == self.token and (m.command("loadfile", value, "replace"), setattr(self, "_asked", True)) and False, priority=GLib.PRIORITY_DEFAULT)
        self.view.connect_after("realize", ready)
        self.stagebox.append(self.holder)
        self._later(WAIT, self._late, token)

    def _idle(self, token, idle):
        if token == self.token and idle and self._asked and not self.live:  # адрес не открылся
            self._failed(token)
        return False

    def _first(self, token):
        if token == self.token and not self.live:
            self.live = True
            if self.ahead:
                self.tell("ready")
            else:
                self.start()
        return False

    def start(self):
        """Показать подготовленное. Если уже показывали и убрали - продолжить с того же места."""
        self.ahead = False
        self.mpv["pause"] = False
        self._appear(self.token, .05)
        if self.source[0] in ("scenes", "film"):
            self._later(9, self._jump, self.token, True)

    def rest(self):
        """Убрать с экрана, но держать наготове."""
        self._quiet()
        self.ahead = True
        if self.mpv:
            self.mpv["pause"] = True

    def _jump(self, token):
        if token != self.token or not self.mpv:
            return False
        self.scene += 1
        if self.scene >= len(SPOTS):
            self._over(token)
            return False
        self.mpv.command_async("seek", SPOTS[self.scene] * 100, "absolute-percent+keyframes")
        return True

    def _late(self, token):
        if token == self.token and not self.live:
            self._failed(token)
        return False

    def _failed(self, token):
        if token != self.token:
            return
        self.stop()
        self.tell("fail")

    # ---- сайты с трейлерами ----------------------------------------------------------
    def _find(self, server, order=None):
        """VK Видео, потом Rutube, а если там нет - YouTube. Не сработал один, пробуем следующий."""
        from . import clips
        token, item, tell = self.token, self.item, self.tell
        corner = clips.corner()
        self.add_overlay(corner)
        order = order or [k for k in self.app.settings["hero_from"] if k in clips.NAMES] or list(clips.NAMES)

        def done(found):
            self.search = None
            GLib.idle_add(lambda: corner.get_parent() and self.remove_overlay(corner) and False)
            if token != self.token:
                return
            if found:
                self.tried = getattr(self, "tried", ()) + (f"yt:{found[1]}" if found[0] == "yt" else found[0],)
                self.tell = lambda what: self.show(("find", server, order), self.loud) if what == "fail" else tell(what)
                return self.show(found, self.loud)
            self.tell = tell

            def last(clip):
                if token == self.token:
                    self.show(clip, self.loud) if clip else tell("fail")
            self.app.background(lambda: self._tube(server, item), last)
        self.search = clips.Find(self.app, item, corner, done, getattr(self, "tried", ()), order)

    @staticmethod
    def _tube(server, item):
        try:
            return server.trailer(item)
        except Exception as error:  # каталог не ответил
            print("trailer:", type(error).__name__)
            return None

    def _embed(self, key, site="yt"):
        token = self.token
        try:
            from .client import calm, engine as pages, quiet_bus
            WebKit = pages()
        except (ImportError, ValueError):
            WebKit = None
        if not WebKit:
            self.tell("fail")
            return
        content = WebKit.UserContentManager()
        content.register_script_message_handler("trailer", None)
        content.connect("script-message-received::trailer", lambda _c, v: self._heard(token, v.to_string()))
        options = WebKit.Settings(media_playback_requires_user_gesture=False, enable_developer_extras=False)
        self.freed = quiet_bus()
        self.web = WebKit.WebView(network_session=calm(), user_content_manager=content, settings=options, hexpand=True, vexpand=True, 
                                  website_policies=WebKit.WebsitePolicies(autoplay=WebKit.AutoplayPolicy.ALLOW if self.loud else WebKit.AutoplayPolicy.ALLOW_WITHOUT_SOUND))
        self.web.set_background_color(rgba("#000000"))
        self.web.connect("decide-policy", self._policy)
        self.web.connect("context-menu", lambda *_a: True)
        self.web.connect("web-process-terminated", lambda *_a: self._failed(token))
        self.holder = Zoom(self.web, hexpand=True, vexpand=True)
        self.holder.scale(1 / self.app.window.deck.factor)
        self.stagebox.append(self.holder)
        self.set_opacity(1)  # проигрыватель виден с самого начала: играть невидимым ему нельзя
        page = EMBED.replace("KEY", json.dumps(key)).replace("LOUD", json.dumps(self.loud))
        if site != "yt":
            from . import clips
            page = clips.page(True).replace("</body>", f"<script>load({json.dumps(site)}, {json.dumps(clips.frame(site, key, self.loud, True))})</script></body>")
        self.web.connect("load-changed", lambda _v, e, freed=self.freed: e == WebKit.LoadEvent.COMMITTED and freed())
        self.web.load_html(page, HOME)
        self._later(WAIT, self._late, token)

    @staticmethod
    def _policy(_view, decision, kind):
        """Ролик никуда не уводит."""
        from .client import engine as pages
        WebKit = pages()
        if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        return False

    def _heard(self, token, text):
        if token != self.token:
            return
        if text == "play" and not self.live:
            self.live = True
            self._appear(token, 0)
        elif text == "end":
            self._over(token)
        elif text == "fail":
            self._failed(token)
        elif text.startswith("t"):
            self.part = float(text[1:])

    # ---- общее ------------------------------------------------------------------------
    def _later(self, seconds, call, token, again=False):
        source = [0]

        def go():
            keep = call(token)
            if not (again and keep) and source[0] in self._timers:
                self._timers.remove(source[0])
            return bool(again and keep)
        source[0] = GLib.timeout_add(int(seconds * 1000), go)
        self._timers.append(source[0])

    def _appear(self, token, delay):
        def go(_t):
            if token == self.token:
                self.anim = Adw.TimedAnimation.new(self, self.get_opacity(), 1, self.FADE if moving() else 1, Adw.CallbackAnimationTarget.new(self.set_opacity))
                self.anim.play()
                self.tell("play")
            return False
        self._later(delay, go, token)

    def _over(self, token):
        if token == self.token and self.live:
            self.tell("end")
        return False

    def sound(self, on):
        self.loud = on
        if self.mpv:
            self.mpv["mute"] = not on
            if self.source[0] in ("scenes", "film"):
                self.mpv["aid"] = "auto" if on else "no"
        elif self.web:
            self.web.evaluate_javascript(f"P && (P.{'unMute' if on else 'mute'}(), P.playVideo())", -1, None, None, None, None)

    def pause(self, on):
        if self.mpv:
            self.mpv["pause"] = on
        elif self.web:
            self.web.evaluate_javascript(f"P && P.{'pauseVideo' if on else 'playVideo'} && P.{'pauseVideo' if on else 'playVideo'}()", -1, None, None, None, None)

    def _quiet(self):
        for t in self._timers:
            GLib.source_remove(t)
        self._timers.clear()
        if getattr(self, "anim", None):
            self.anim.pause()
            self.anim = None
        self.set_opacity(0)

    def stop(self):
        self.token += 1
        self._quiet()
        if getattr(self, "search", None):
            self.search.stop()
            self.search = None
        self.scene = 0
        self.live, self.part = False, 0.0
        if self.view:
            self.view.release()
        player, self.mpv, self.view = self.mpv, None, None
        if self.web:
            from .client import retire
            web, self.web = self.web, None
            clear(self.stagebox)
            retire(web)
        clear(self.stagebox)
        if player:
            self.app.background(player.terminate, lambda _r: None)


class Scene(Canvas):
    """Кадр фильма: медленно приближается, новый проступает поверх старого."""
    __gtype_name__ = "MxScene"

    def __init__(self, app):
        super().__init__(200, 300, hexpand=True, vexpand=True, can_target=False)
        self.app, self.uri, self.now, self.old, self.mixed, self.began, self.last = app, "", None, None, 1.0, 0.0, 0
        self.still, self.sized = False, None
        self.connect("map", lambda *_a: self._run())
        self.connect("unmap", lambda *_a: self.animate(False))

    def _run(self):
        self.animate(self.get_mapped() and moving() and not thrift() and not self.still)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 200, 200, -1, -1
        high = int(max(320, min(640, for_size * .44)))
        return high, high, -1, -1

    def do_size_allocate(self, w, _h, _b):
        if self.sized:
            GLib.idle_add(self.sized, w)

    def rest(self, on):
        """Под роликом картинку не двигаем."""
        self.still = on
        self._run()

    def put(self, uri):
        if uri == self.uri:
            return
        self.uri = uri
        ready = self.app.images.get(uri + "#big", lambda t, u=uri: self._ready(u, t)) if uri else None
        if ready:
            self._ready(uri, ready)

    def _ready(self, uri, texture):
        if uri != self.uri or not texture:
            return
        self.old, self.now, self.began = self.now, texture, time.monotonic()

        def flow(v):
            self.mixed = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 700 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def _frame(self, _widget, _clock):
        now = GLib.get_monotonic_time()
        if now - self.last > 33000:
            self.last = now
            self.queue_draw()
        return True

    def draw(self, paint, w, h):
        paint.snap.append_color(rgba("#0b0b10"), rect(0, 0, w, h))
        grow = 1 + min(.09, (time.monotonic() - self.began) * .006) if self._tick else 1.03
        for texture, alpha in ((self.old if self.mixed < 1 else None, 1), (self.now, self.mixed)):
            if texture:
                tw, th = texture.get_width(), texture.get_height()
                k = max(w / tw, h / th) * grow
                paint.snap.push_opacity(alpha)
                paint.snap.append_scaled_texture(texture, Gsk.ScalingFilter.TRILINEAR, rect((w - tw * k) / 2, (h - th * k) * .3, tw * k, th * k))
                paint.snap.pop()


class Shade(Canvas):
    """Тень под надписями: слева и снизу."""
    __gtype_name__ = "MxShade"

    def __init__(self):
        super().__init__(10, 10, hexpand=True, vexpand=True, can_target=False)

    def draw(self, paint, w, h):
        black, snap = rgba("#08080c"), paint.snap
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(w * .62, 0), [stop(0, fade(black, .82)), stop(.55, fade(black, .38)), stop(1, fade(black, 0))])
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, h * .5), point(0, h), [stop(0, fade(black, 0)), stop(1, fade(black, .72))])
        snap.append_linear_gradient(rect(0, 0, w, h), point(0, 0), point(0, h * .3), [stop(0, fade(black, .45)), stop(1, fade(black, 0))])
        paint.frame(0, 0, w, h, fade(rgba("#ffffff"), .1), 26)


class Dots(Canvas):
    """Сколько фильмов в афише и какая часть ролика прошла. Щелчок переводит к нужному."""
    __gtype_name__ = "MxDots"

    def __init__(self, move):
        super().__init__(10, 18, valign=Gtk.Align.CENTER)
        self.n, self.at, self.part = 0, 0, 0.0
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, x, _y: self.n and move(self._which(x)))
        self.add_controller(click)

    def tune(self, n, at, part):
        if n != self.n:
            self.n = n
            self.min_w = n * 14 + 32
            self.queue_resize()
        self.at, self.part = at, part
        self.queue_draw()

    def _which(self, x):
        for i in range(self.n):
            x -= 46 if i == self.at else 14
            if x < 0:
                return i
        return self.n - 1

    def draw(self, paint, w, h):
        x, white = 0, rgba("#ffffff")
        for i in range(self.n):
            wide = 38 if i == self.at else 6
            paint.box(x, h / 2 - 3, wide, 6, fade(white, .34), 3)
            if i == self.at:
                paint.box(x, h / 2 - 3, max(6, wide * min(1, self.part)), 6, white, 3)
            x += wide + 8


def logo_of(app, item, name, height=110):
    """Логотип фильма вместо названия буквами. Пока он не пришёл или не виден на фоне - остаётся название."""
    picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, halign=Gtk.Align.START, can_shrink=True, visible=False, alternative_text=item.title or "")

    def ready(texture):
        tone = app.images.tones.get(item.logo)
        if texture and not (tone and tone[1 if dark() else 0] > .6):
            wide = min(420, height * texture.get_width() / max(1, texture.get_height()), app.window.get_width() / app.window.deck.factor - 90)
            picture.set_paintable(texture)
            picture.set_size_request(int(wide), int(min(height, wide * texture.get_height() / max(1, texture.get_width()))))
            picture.set_visible(True)
            name.set_visible(False)
    now = app.images.get(item.logo, ready)
    if now:
        ready(now)
    return picture


def roomy():
    """Хватает ли памяти держать наготове фильм и спереди, и сзади."""
    try:
        with open("/proc/meminfo") as f:
            return next(int(r.split()[1]) for r in f if r.startswith("MemAvailable")) > 5_000_000
    except (OSError, StopIteration, ValueError):
        return False


class Billboard(Gtk.Overlay):
    """Афиша сервера: новинки по очереди, видео во всю ширину. Это трейлер с самого сервера или сцены из фильма, YouTube здесь нет.
    Соседние фильмы открываются заранее и стоят на первом кадре, поэтому после листания видео идёт сразу."""
    __gtype_name__ = "MxBillboard"

    def __init__(self, app, server, rows, action=None):
        super().__init__(overflow=Gtk.Overflow.HIDDEN, css_classes=["mx-billboard"], margin_top=6, margin_bottom=6)
        self.app, self.server, self.rows, self.at = app, server, rows[:8], 0
        self.full, self.asked, self.token, self.began, self.over, self.held, self.state = {}, set(), 0, 0.0, False, False, ""
        self.films, self.broken, self.shot = {}, set(), 0
        self.scene, self.layers = Scene(app), Gtk.Overlay(can_target=False)
        self.set_child(self.scene)
        self.add_overlay(self.layers)
        self.add_overlay(Shade())
        self.logo = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, halign=Gtk.Align.START, can_shrink=True, height_request=92, visible=False)
        self.title = label("", "mx-billtitle", wrap=True, lines=2, cut=True)
        self.facts, self.about = label("", "mx-billfacts", cut=True), label("", "mx-billabout", wrap=True, lines=3, cut=True, max_width_chars=62)
        self.play = pill(_("Смотреть"), lambda: self._go(True), "mx-billplay", icon="media-playback-start-symbolic")
        self.more = pill(_("Подробнее"), lambda: self._go(False), "mx-billmore")
        self.clip = pill(_("Трейлер"), self._clip, "mx-billmore")
        words = box(self.logo, self.title, self.facts, self.about, box(self.play, self.more, self.clip, spacing=10, margin_top=8), vertical=True, spacing=8, valign=Gtk.Align.END, halign=Gtk.Align.START,
                    margin_start=34, margin_bottom=30, margin_end=34, classes=["mx-billwords"])
        self.add_overlay(words)
        self.sign = box(halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=20, margin_start=24)
        self.add_overlay(self.sign)
        self.speaker = icon_button("audio-volume-muted-symbolic", _("Звук трейлера"), self._sound, ["circular", "mx-billkey"], visible=False)
        self.add_overlay(box(self.speaker, action, spacing=10, halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=20, margin_end=24))
        self.dots = Dots(self.show)
        self.steer = box(self.dots, icon_button("go-previous-symbolic", _("Назад"), lambda: self.show(self.at - 1), ["mx-billkey"]),
                         icon_button("go-next-symbolic", _("Дальше"), lambda: self.show(self.at + 1), ["mx-billkey"]), spacing=8, halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=24, margin_bottom=30)
        self.add_overlay(self.steer)
        mouse = Gtk.EventControllerMotion()
        mouse.connect("enter", lambda *_a: setattr(self, "over", True))
        mouse.connect("leave", lambda *_a: setattr(self, "over", False))
        self.add_controller(mouse)
        self.connect("map", lambda *_a: self._wake())
        self.connect("unmap", lambda *_a: self._sleep())
        press = Gtk.GestureClick()  # щелчок по самой картинке открывает фильм; кнопки поверх забирают свои щелчки себе
        press.connect("released", lambda g, n, x, y: n == 1 and not self._button(x, y) and self._go(False))
        self.add_controller(press)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        swipe = Gtk.GestureSwipe()
        swipe.connect("swipe", lambda _g, x, y: abs(x) > 300 and abs(x) > abs(y) * 2 and self.show(self.at + (1 if x < 0 else -1)))
        self.add_controller(swipe)
        self.clock, self.scene.sized = 0, self._fit

    @property
    def film(self):
        return self.films.get(self.at)

    def _button(self, x, y):
        w = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w and w is not self:
            if isinstance(w, (Gtk.Button, Dots)):
                return True
            w = w.get_parent()
        return False

    def _fit(self, w):
        self.about.set_visible(w > 620 and bool(self.about.get_label()))
        self.steer.set_visible(w > 720)
        self.clip.set_visible(w > 720 and bool((self.full.get(self.at) or {}).get("tube")))
        if self.logo.get_visible():
            self.logo.set_size_request(min(self.logo.get_size_request()[0], int(w - 70)), 92)
        return False

    # ---- фильмы наготове ----------------------------------------------------------------
    def _near(self):
        n = len(self.rows)
        return list(dict.fromkeys([self.at, (self.at + 1) % n] + ([(self.at - 1) % n] if roomy() else [])))

    def _moving(self):
        return self.app.settings["trailers"] and not thrift()

    def _keep(self):
        """Лишние фильмы закрыть, соседние открыть. Соседей - только когда текущий уже пошёл: ему нужна вся скорость сети."""
        near = self._near()
        for i in [i for i in self.films if i not in near or not self._moving()]:
            self._drop(i)
        ready = self.state in ("play", "still")
        for i in near if ready else near[:1]:
            self._ask(i)
            source = (self.full.get(i) or {}).get("clip_from")
            if source and i not in self.films and i not in self.broken and self._moving():
                film = self.films[i] = Trailer(self.app, lambda what, i=i: self._heard(i, what))
                self.layers.add_overlay(film)
                film.show(tuple(source), self.app.settings["trailer_sound"], ahead=True)
                if ready:
                    break  # по одному

    def _drop(self, i):
        film = self.films.pop(i)
        film.stop()
        self.layers.remove_overlay(film)

    # ---- когда играть -----------------------------------------------------------------
    def _wake(self):
        if not self.clock and self.rows:
            self.clock = GLib.timeout_add(100, self._tick)
            self.show(self.at)

    def _sleep(self):
        if self.clock:
            GLib.source_remove(self.clock)
            self.clock = 0
        for i in list(self.films):
            self._drop(i)
        self.state = ""

    def _free(self):
        w, p = self.app.window, self.app.player
        if w.is_suspended() or w.stage_full or w.now_open or w.mini or w.get_visible_dialog() or (p.active and not p.paused):
            return False
        good, r = self.compute_bounds(w)
        return bool(good and r.get_y() + r.get_height() * .45 > 0 and r.get_y() + r.get_height() * .55 < w.get_height())

    def _tick(self):
        free, now, film = self._free(), time.monotonic(), self.film
        since = now - self.began
        if self.state == "play":
            if free == self.held:
                self.held = not free
                film.pause(self.held)
        elif free and self.state == "wait" and since > LOOK:
            full = self.full.get(self.at)
            if film and film.live:
                self._start()
            elif full is not None and (not full.get("clip_from") or self.at in self.broken or not self._moving()):
                self.state, self.shot = "still", 0
        if self.state == "still":
            if not free:
                self.began += .1  # афиша не листается, пока на неё не смотрят
            shots = (self.full.get(self.at) or {}).get("stills") or []
            if self._moving() and len(shots) > 1 and int((since - LOOK) / FRAME) + 1 > self.shot:  # фильма на сервере нет: сменяем кадры из него
                self.shot = int((since - LOOK) / FRAME) + 1
                self.scene.put(shots[self.shot % len(shots)])
            if since > STAY and free and not self.over and len(self.rows) > 1:
                self.show(self.at + 1)
        self._keep()
        self.dots.tune(len(self.rows), self.at, film.part if self.state == "play" and film.source[0] == "file" else min(1, (film.scene + .5) / len(SPOTS)) if self.state == "play"
                       else min(1, since / STAY) if self.state == "still" else 0)
        return bool(self.clock)

    def _start(self):
        self.state, self.held = "play", False
        self.film.start()
        self.scene.rest(True)
        self.speaker.set_visible(True)
        self._ear()

    def _heard(self, i, what):
        if what == "end" and i == self.at:
            if len(self.rows) > 1:
                self.show(self.at + 1)
        elif what == "fail":
            self.broken.add(i)
            GLib.idle_add(lambda: i in self.films and self._drop(i) and False)
            if i == self.at:
                self.state, self.began, self.shot = "still", time.monotonic(), 0
                self.scene.rest(False)
                self.speaker.set_visible(False)

    def _sound(self):
        s = self.app.settings
        s.put("trailer_sound", not s["trailer_sound"])
        for film in self.films.values():
            film.sound(s["trailer_sound"])
        self._ear()

    def _ear(self):
        self.speaker.set_icon_name("audio-volume-high-symbolic" if self.app.settings["trailer_sound"] else "audio-volume-muted-symbolic")

    # ---- что показать --------------------------------------------------------------------
    def show(self, at):
        if self.film:
            self.film.rest()
        self.scene.rest(False)
        self.token += 1
        self.at, self.state, self.began, self.held = at % len(self.rows), "wait", time.monotonic(), False
        self.speaker.set_visible(False)
        self._fill(self.full.get(self.at) or self.rows[self.at])
        self._keep()

    def _ask(self, i):
        if i in self.asked:
            return
        self.asked.add(i)
        item = self.rows[i]

        def work():
            try:
                full = self.server.details(item)
                full["clip_from"] = self.server.moving(full)
                return full
            except Exception as error:  # сеть, неожиданный ответ: афиша обойдётся тем, что есть
                print("billboard:", type(error).__name__)
                return {**item, "clip_from": None}

        def done(full):
            self.full[i] = full if hasattr(full, "ref") else type(item)(full)
            if i == self.at:
                self._fill(self.full[i])
        self.app.background(work, done)

    def _fill(self, item):
        name = item.title or ""
        self.scene.put(item.back or item.wide or item.cover or "")
        self.title.set_label(name)
        self.clip.set_visible(self.get_width() > 720 and bool(item.get("tube")))
        logo = item.get("logo")
        self.logo.set_visible(False)
        self.title.set_visible(True)
        if logo:
            token = self.token

            def ready(texture):
                tone = self.app.images.tones.get(logo)
                if token == self.token and texture and not (tone and tone[1] > .6):  # чёрный логотип на тёмном не видно
                    self.logo.set_paintable(texture)
                    self.logo.set_size_request(int(min(380, max(120, (self.get_width() or 500) - 70), 92 * texture.get_width() / max(1, texture.get_height()))), 92)
                    self.logo.set_alternative_text(name)
                    self.logo.set_visible(True)
                    self.title.set_visible(False)
            now = self.app.images.get(logo, ready)
            if now:
                ready(now)
        texts = [str(item.year or ""), ", ".join((item.genres or [])[:2]), span(item.duration) if item.duration else "", f"★ {item.rating:.1f}" if item.rating else "", item.age or ""]
        self.facts.set_label("   ·   ".join(t for t in texts if t))
        self.about.set_label(item.summary or "")
        self.about.set_visible(bool(item.summary) and self.get_width() > 620)

    def _go(self, play):
        from .network import open_item, start
        item = self.full.get(self.at) or self.rows[self.at]
        if play and item["type"] == "movie":
            start(self.app, item)
        else:
            open_item(self.app, item)

    def _clip(self):
        item = self.full.get(self.at) or self.rows[self.at]
        watch(self.app, item, ("yt", item["tube"]))


def watch(app, item, source, title=""):
    """Трейлер в большом окошке, со звуком."""
    w = app.window
    if app.player.active and not app.player.paused:
        app.player.pause()
    wide = w.fitted(1100, True)
    wait = Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, width_request=44, height_request=44)
    fault = label(_("Трейлер не открылся"), "mx-h2", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, visible=False)
    layers = Gtk.Overlay(child=Gtk.Box(css_classes=["mx-trailerback"], width_request=min(wide, 320), height_request=int(wide * 9 / 16)))

    def tell(what):
        wait.set_visible(False)
        fault.set_visible(what == "fail")
        if what == "end":
            d.close()
    show = Trailer(app, tell, fill=False)
    show.item = item
    layers.add_overlay(show)
    layers.add_overlay(wait)
    layers.add_overlay(fault)
    paused = [False]

    def flip(*_a):
        paused[0] = not paused[0]
        show.pause(paused[0])
    click = Gtk.GestureClick()
    click.connect("released", lambda *_a: show.mpv and flip())
    layers.add_controller(click)
    view = Adw.ToolbarView(content=layers)
    view.add_top_bar(Adw.HeaderBar())
    d = Adw.Dialog(title=title or f"{item.title or ''} - {_('Трейлер').lower()}", content_width=wide, child=view, css_classes=["mx-trailerbox"])
    keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    keys.connect("key-pressed", lambda _c, code, _n, _s: code == 32 and (flip() or True))
    d.add_controller(keys)
    d.connect("closed", lambda *_a: show.stop())
    d.present(w)
    show.show(tuple(source), True)
    return d
