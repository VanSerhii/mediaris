"""Рисование на GPU через Gtk.Snapshot и общие заготовки виджетов."""
import colorsys
import math

from gi.repository import Adw, Gdk, Gio, Graphene, Gsk, Gtk, Pango

from .base import initials

TINTS = {"home": ("#9b8cff", "#5ea8ff"), "music": ("#ff4f81", "#ff8f5a"), "video": ("#4d7dff", "#35c8ff"),
         "tv": ("#12b886", "#7bdc65"), "radio": ("#ff9f1c", "#ff5e3a"), "podcast": ("#a855f7", "#ec5fa8"), "book": ("#c98a2b", "#e8c35a")}
PALETTES = {"live": None, "system": "system", "aurora": ("#7c5cff", "#22d3b6", "#3a86ff"),
            "sunset": ("#ff5470", "#ffa94d", "#b5179e"), "ocean": ("#0077ff", "#00c2c7", "#3f37c9"),
            "forest": ("#2b9348", "#aacc00", "#007f5f"), "graphite": ("#8d99ae", "#6c757d", "#adb5bd")}


def rgba(text, alpha=None):
    color = Gdk.RGBA()
    if isinstance(text, str):
        color.parse(text)
    else:
        color.red, color.green, color.blue = text[:3]
        color.alpha = 1
    if alpha is not None:
        color.alpha = alpha
    return color


def fade(color, alpha):
    c = color.copy()
    c.alpha = color.alpha * alpha
    return c


def mix(a, b, t):
    c = Gdk.RGBA()
    c.red, c.green = a.red + (b.red - a.red) * t, a.green + (b.green - a.green) * t
    c.blue, c.alpha = a.blue + (b.blue - a.blue) * t, a.alpha + (b.alpha - a.alpha) * t
    return c


def rect(x, y, w, h):
    r = Graphene.Rect()
    r.init(x, y, w, h)
    return r


def point(x, y):
    p = Graphene.Point()
    p.init(x, y)
    return p


def rounded(x, y, w, h, radius):
    r = Gsk.RoundedRect()
    r.init_from_rect(rect(x, y, w, h), min(radius, w / 2, h / 2))
    return r


def stop(offset, color):
    s = Gsk.ColorStop()
    s.offset, s.color = offset, color
    return s


def hue_of(text):
    total = 0
    for ch in text or "?":
        total = (total * 31 + ord(ch)) & 0xffffff
    return (total % 360) / 360


def dark():
    return Adw.StyleManager.get_default().get_dark()


_thrift = {"mode": "auto", "soft": False, "watch": None}


def thrift(mode=None, soft=None):
    """Экономный режим: по настройке, а сам - при экономии заряда или когда рисует процессор, а не видеокарта."""
    if mode is not None:
        _thrift["mode"] = mode
    if soft is not None:
        _thrift["soft"] = soft
    if _thrift["mode"] != "auto":
        return _thrift["mode"] == "on"
    if _thrift["watch"] is None:
        _thrift["watch"] = Gio.PowerProfileMonitor.dup_default()
    return _thrift["soft"] or _thrift["watch"].get_power_saver_enabled()


def moving():
    settings = Gtk.Settings.get_default()
    return settings is None or settings.get_property("gtk-enable-animations")


class Paint:
    """Тонкая обёртка над Gtk.Snapshot."""

    def __init__(self, widget, snap):
        self.widget, self.snap = widget, snap

    def box(self, x, y, w, h, color, radius=0):
        if w <= 0 or h <= 0:
            return
        if radius:
            self.snap.push_rounded_clip(rounded(x, y, w, h, radius))
            self.snap.append_color(color, rect(x, y, w, h))
            self.snap.pop()
        else:
            self.snap.append_color(color, rect(x, y, w, h))

    def gradient(self, x, y, w, h, stops, radius=0, down=False):
        if w <= 0 or h <= 0:
            return
        if radius:
            self.snap.push_rounded_clip(rounded(x, y, w, h, radius))
        self.snap.append_linear_gradient(rect(x, y, w, h), point(x, y), point(x, y + h) if down else point(x + w, y),
                                         [stop(o, c) for o, c in stops])
        if radius:
            self.snap.pop()

    def frame(self, x, y, w, h, color, radius=0, width=1):
        self.snap.append_border(rounded(x, y, w, h, radius), [width] * 4, [color] * 4)

    def dot(self, x, y, r, color):
        self.box(x - r, y - r, 2 * r, 2 * r, color, r)

    def shadow(self, x, y, w, h, radius, color, dy=4, blur=16):
        self.snap.append_outset_shadow(rounded(x, y, w, h, radius), color, 0, dy, 0, blur)

    def glow(self, x, y, r, color, w=None, h=None):
        self.snap.append_radial_gradient(rect(x - r, y - r, 2 * r, 2 * r), point(x, y), r, r, 0, 1,
                                         [stop(0, color), stop(.5, fade(color, .38)), stop(1, fade(color, 0))])

    def layout(self, text, size, weight=400, width=0, lines=1):
        layout = self.widget.create_pango_layout(text)
        font = self.widget.get_pango_context().get_font_description().copy()
        font.set_absolute_size(size * Pango.SCALE)
        font.set_weight(weight)
        layout.set_font_description(font)
        if width:
            layout.set_width(int(width * Pango.SCALE))
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            layout.set_height(-lines)
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        return layout

    def text(self, text, x, y, size, color, weight=400, align=0.0, width=0, lines=1):
        layout = text if isinstance(text, Pango.Layout) else self.layout(text, size, weight, width, lines)
        w, h = layout.get_pixel_size()
        if color.alpha < 1 and color.red + color.green + color.blue < 1.2 and not dark():
            color = fade(color, min(1 / color.alpha, 1.32))  # полупрозрачный тёмный текст на светлом выглядит бледнее, чем светлый на тёмном
        self.snap.save()
        self.snap.translate(point(x - w * align, y))
        self.snap.append_layout(layout, color)
        self.snap.restore()
        return w, h

    def path(self, points, color, width=2, closed=False, fill=None):
        builder = Gsk.PathBuilder()
        builder.move_to(*points[0])
        for p in points[1:]:
            if len(p) == 6:
                builder.cubic_to(*p)
            else:
                builder.line_to(*p)
        if closed:
            builder.close()
        path = builder.to_path()
        if fill:
            self.snap.push_fill(path, Gsk.FillRule.WINDING)
            fill()
            self.snap.pop()
        if color:
            stroke = Gsk.Stroke.new(width)
            stroke.set_line_cap(Gsk.LineCap.ROUND)
            stroke.set_line_join(Gsk.LineJoin.ROUND)
            self.snap.append_stroke(path, stroke, color)

    def ring(self, x, y, r, width, parts):
        """Кольцо из дуг [(начало, конец, цвет)] в долях круга, 0 - вверху. Рисует видеокарта, без растровых контуров:
        новый контур на каждый кадр копил бы память."""
        out = r + width / 2
        area = rect(x - out, y - out, 2 * out, 2 * out)
        shape = rounded(x - out, y - out, 2 * out, 2 * out, out)
        parts = [p for p in parts if p[1] - p[0] > .0005]
        if len(parts) == 1 and parts[0][1] - parts[0][0] >= .9995:
            return self.snap.append_border(shape, [width] * 4, [parts[0][2]] * 4)
        if not parts:
            return
        stops, soft = [], .35 / (2 * math.pi * r)
        for a, b, color in sorted(parts, key=lambda p: p[0]):
            a, b, none = max(0, a), min(1, b), fade(color, 0)
            stops += [stop(max(0, a - soft), none), stop(min(1, a + soft), color), stop(max(a, b - soft), color),
                      stop(min(1, b + soft), none)]
        fixed, last = [], 0.0
        for s in stops:  # точки градиента обязаны идти по возрастанию
            last = max(last, s.offset)
            fixed.append(stop(last, s.color))
        self.snap.push_mask(Gsk.MaskMode.ALPHA)
        self.snap.append_border(shape, [width] * 4, [rgba("#ffffff")] * 4)
        self.snap.pop()
        self.snap.append_conic_gradient(area, point(x, y), 0, fixed)
        self.snap.pop()

    def arc(self, x, y, r, start, end, color, width):
        self.ring(x, y, r, width, [(start, end, color)])

    def icon(self, name, x, y, size, color):
        theme = Gtk.IconTheme.get_for_display(self.widget.get_display())
        paintable = theme.lookup_icon(name, None, int(size), self.widget.get_scale_factor(),
                                      Gtk.TextDirection.NONE, Gtk.IconLookupFlags.FORCE_SYMBOLIC)
        self.snap.save()
        self.snap.translate(point(x, y))
        paintable.snapshot_symbolic(self.snap, size, size, [color])
        self.snap.restore()


class Canvas(Gtk.Widget):
    """Виджет, который рисует себя сам."""
    __gtype_name__ = "MxCanvas"

    def __init__(self, width=0, height=0, **kw):
        super().__init__(**kw)
        self.min_w, self.min_h = width, height
        self._tick = 0

    def do_measure(self, orientation, for_size):
        size = self.min_w if orientation == Gtk.Orientation.HORIZONTAL else self.min_h
        return size, size, -1, -1

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        if w > 0 and h > 0:
            self.draw(Paint(self, snap), w, h)

    def draw(self, paint, w, h):
        pass

    @property
    def ink(self):
        return self.get_color()

    @property
    def accent(self):
        return live_accent(self)

    def animate(self, on):
        """Кадры идут, только пока виджет на экране и это нужно."""
        if on and not self._tick:
            self._tick = self.add_tick_callback(self._frame)
        elif not on and self._tick:
            self.remove_tick_callback(self._tick)
            self._tick = 0

    def _frame(self, _widget, _clock):
        if self.step() is False:
            self._tick = 0
            return False
        self.queue_draw()
        return True

    def step(self):
        return True


_accent = {"color": None}


def live_accent(_widget=None):
    return _accent["color"] or Adw.StyleManager.get_default().get_accent_color_rgba()


def set_live_accent(color):
    _accent["color"] = color


def hall_radius(app, usual=12):
    return app.settings["hall_round"] if app else usual


def readable(color, is_dark):
    """Цвет обложки -> акцент, который видно на фоне и под белым текстом."""
    h, l, s = colorsys.rgb_to_hls(*color)
    s = min(.85, max(.35, s)) if s > .12 else s
    return colorsys.hls_to_rgb(h, .68 if is_dark else .42, s)


def under_white(color):
    """Тот же цвет, но такой глубины, чтобы белые буквы на нём читались."""
    r, g, b = color
    line = lambda v: v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    while .2126 * line(r) + .7152 * line(g) + .0722 * line(b) > .19:  # белое на таком - контраст не меньше 4,4
        r, g, b = r * .95, g * .95, b * .95
    return r, g, b


class Ambient(Canvas):
    """Живой фон: мягкие пятна цвета обложки. Перетекает при смене песни, в покое не тратит кадры."""
    __gtype_name__ = "MxAmbient"

    def __init__(self):
        super().__init__()
        self.set_can_target(False)
        base = [rgba(c) for c in ("#7c5cff", "#ff4f81", "#22b8cf")]
        self.now, self.old, self.goal, self.t = base, base, base, 1.0
        self.strength = 1.0
        self.enabled = True
        self._anim = None

    def set_colors(self, colors):
        goal = [rgba(c) for c in colors]
        if [c.to_string() for c in goal] == [c.to_string() for c in self.goal]:
            return
        self.old, self.goal = list(self.now), goal
        if self._anim:
            self._anim.pause()
        target = Adw.CallbackAnimationTarget.new(self._flow)
        self._anim = Adw.TimedAnimation.new(self, 0, 1, 900, target)
        self._anim.set_easing(Adw.Easing.EASE_IN_OUT_CUBIC)
        self._anim.play()

    def _flow(self, t):
        self.now = [mix(a, b, t) for a, b in zip(self.old, self.goal)]
        self.queue_draw()

    def draw(self, paint, w, h):
        if not self.enabled:
            return
        k = (.34 if dark() else .17) * self.strength
        big = max(w, h)
        a, b, c = self.now
        paint.snap.push_clip(rect(0, 0, w, h))
        paint.glow(w * .06, h * .02, big * .62, fade(a, k))
        paint.glow(w * .98, h * .16, big * .55, fade(b, k * .8))
        paint.glow(w * .58, h * 1.08, big * .6, fade(c, k * .9))
        paint.snap.pop()


def plate(name, tone=None):
    """Подложка под логотип: светлая или тёмная - та, на которой этот логотип видно. Оттенок у каждого имени свой, но едва заметный."""
    hue = hue_of(name)
    white, black = tone or (1, 0)  # без логотипа на подложке белые буквы
    light = white < .12 or white < black * .6 if not dark() else black > .35 and white < black * .6
    if light:
        return rgba(colorsys.hls_to_rgb(hue, .985, .5)), rgba(colorsys.hls_to_rgb((hue + .06) % 1, .925, .4))
    return rgba(colorsys.hls_to_rgb(hue, .235, .27)), rgba(colorsys.hls_to_rgb((hue + .06) % 1, .145, .3))


def surface(ink, k=.06):
    """Карточка: в тёмной теме чуть светлее фона, в светлой - почти белая, чтобы текст на ней читался."""
    return fade(ink, k) if dark() else rgba("#ffffff", min(.94, .66 + k * 2))


class Cover(Canvas):
    """Обложка с тенью, скруглением и заглушкой, которая у каждого названия своя."""
    __gtype_name__ = "MxCover"

    def __init__(self, images, size=0, ratio=1.0, radius=12, icon="mx-music-symbolic", contain=False, **kw):
        super().__init__(**kw)
        self.images, self.size, self.ratio, self.radius, self.icon = images, size, ratio, radius, icon
        self.contain = contain
        self.uri, self.name, self.texture = "", "", None
        self.progress, self.badge, self.corner = 0.0, "", ""
        self.shade = True
        self.hover = self.quiet = False
        self.set_overflow(Gtk.Overflow.VISIBLE)
        self.set_accessible_role(Gtk.AccessibleRole.IMG)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.CONSTANT_SIZE if self.size else Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if self.size:
            value = self.size if orientation == Gtk.Orientation.VERTICAL else self.size * self.ratio
            return int(value), int(value), -1, -1
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 40, 160, -1, -1
        value = int((for_size if for_size > 0 else 160) / self.ratio)
        return (value if for_size > 0 else 26), value, -1, -1

    def show_image(self, uri, name="", progress=0.0, badge="", corner=""):
        self.name, self.progress, self.badge, self.corner = name, progress, badge, corner
        if uri != self.uri:
            self.uri, self.texture = uri or "", None
            if uri:
                self.texture = self.images.get(uri, lambda t, u=uri: self._ready(u, t))
        self.queue_draw()

    def _ready(self, uri, texture):
        if uri == self.uri:
            self.texture = texture
            self.queue_draw()

    def draw(self, paint, w, h):
        r = self.radius
        if self.shade and w > 60:
            paint.shadow(0, 0, w, h, r, rgba("#000000", .28 if dark() else .18), max(2, w * .02), max(8, w * .07))
        paint.snap.push_rounded_clip(rounded(0, 0, w, h, r))
        if self.texture and not self.contain:
            tw, th = self.texture.get_width(), self.texture.get_height()
            k = max(w / tw, h / th)
            paint.snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR,
                                             rect((w - tw * k) / 2, (h - th * k) / 2, tw * k, th * k))
        else:
            hue = hue_of(self.name)
            if self.contain:
                top, low = plate(self.name, self.images.tones.get(self.uri))
            else:
                top = rgba(colorsys.hls_to_rgb(hue, .55, .55))
                low = rgba(colorsys.hls_to_rgb((hue + .12) % 1, .34, .6))
            paint.gradient(0, 0, w, h, [(0, top), (1, low)], down=True)
            if self.texture:
                tw, th = self.texture.get_width(), self.texture.get_height()
                pad = h * .17
                k = min((w - 2 * pad) / tw, (h - 2 * pad) / th)
                paint.snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR,
                                                 rect((w - tw * k) / 2, (h - th * k) / 2, tw * k, th * k))
            elif self.contain and self.name:
                letters = initials(self.name)
                paint.text(letters, w / 2, h / 2 - h * .23, h * .34, rgba("#ffffff", .8), 700, .5)
            else:
                side = min(w, h) * .38
                paint.icon(self.icon, (w - side) / 2, (h - side) / 2, side, rgba("#ffffff", .75))
        if self.hover and not self.quiet:
            paint.box(0, 0, w, h, rgba("#000000", .28))
            side = min(56, w * .36, h * .5)
            paint.dot(w / 2, h / 2, side / 2, rgba("#ffffff", .95))
            paint.icon("media-playback-start-symbolic", w / 2 - side * .24, h / 2 - side * .25, side * .5, rgba("#101014"))
        if self.badge:
            layout = paint.layout(self.badge, 11, 700)
            bw = layout.get_pixel_size()[0] + 12
            paint.box(w - bw - 8, 8, bw, 20, rgba("#000000", .62), 6)
            paint.text(layout, w - bw - 2, 10, 11, rgba("#ffffff"))
        if self.corner:
            layout = paint.layout(self.corner, 11, 600)
            bw = layout.get_pixel_size()[0] + 12
            paint.box(w - bw - 8, h - 28 - (4 if self.progress else 0), bw, 20, rgba("#000000", .62), 6)
            paint.text(layout, w - bw - 2, h - 26 - (4 if self.progress else 0), 11, rgba("#ffffff"))
        if self.progress:
            paint.box(0, h - 5, w, 5, rgba("#000000", .5))
            paint.box(0, h - 5, w * min(1, self.progress), 5, self.accent)
        paint.snap.pop()
        paint.frame(0, 0, w, h, rgba("#ffffff", .09) if dark() else rgba("#000000", .07), r)
