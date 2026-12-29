"""Раздел «Подкасты»: что послушать сейчас, подписки, каталог, загрузки; страницы подкаста и выпуска."""
import datetime
import math
import os
import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import base, podcasts, voice
from .art import Canvas, Cover, fade, live_accent, mix, moving, rgba
from .base import _, clock, fold, plural, span
from .net import NetError
from .pods import SPEEDS, people, speed_text
from .kids import entry as kids_entry
from .talk import press
from .ui import Card, Chips, Page, box, clamp, clear, context, empty, icon_button, label, menu_popover, pill, scrolled, section, shelf, wide_chips

ICON = "mx-podcast-symbolic"
MORE = 40  # сколько выпусков показывать за раз


def when(stamp):
    """«сегодня», «вчера», «12 декабря», «3 мая 2021»."""
    if not stamp:
        return ""
    day, today = datetime.date.fromtimestamp(stamp), datetime.date.today()
    if day == today:
        return _("сегодня")
    if day == today - datetime.timedelta(days=1):
        return _("вчера")
    months = [_("января"), _("февраля"), _("марта"), _("апреля"), _("мая"), _("июня"), _("июля"), _("августа"), _("сентября"), _("октября"), _("ноября"), _("декабря")]
    text = f"{months[day.month - 1]} {day.day}" if base.language == "en" else f"{day.day}{ {'de': '. ', 'es': ' de ', 'pt': ' de '}.get(base.language, ' ')}{months[day.month - 1]}"
    return text if day.year == today.year else f"{text} {day.year}"


def years(first, last):
    """С какого по какой год выходит."""
    if not first:
        return ""
    a, b = time.localtime(first).tm_year, time.localtime(last or first).tm_year
    return str(a) if a == b else f"{a}–{b}"


def heading(stamp):
    days = (datetime.date.today() - datetime.date.fromtimestamp(stamp or 0)).days
    return _("Сегодня") if days <= 0 else _("Вчера") if days == 1 else _("На этой неделе") if days < 7 else _("Раньше")


def left_text(r, live=0):
    """«42 мин» или «осталось 12 мин»."""
    spot = live or r.position
    if r.done:
        return _("прослушан")
    if spot > 30 and r.duration:
        return f"{_('осталось')} {span(max(60, r.duration - spot))}"
    return span(r.duration) if r.duration else ""


# ---- маленькие рисованные кнопки ------------------------------------------------------------------
class Dial(Canvas):
    """Круглая кнопка «играть»: кольцо показывает, сколько уже прослушано."""
    __gtype_name__ = "MxDial"

    def __init__(self, size=44):
        super().__init__(size, size, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.part, self.on, self.done, self.wait = 0.0, False, False, False

    def put(self, part, on, done, wait=False):
        self.part, self.on, self.done, self.wait = part, on, done, wait
        self.animate(bool(wait) and moving())
        self.queue_draw()

    def draw(self, paint, w, h):
        a, r = live_accent(self), min(w, h) / 2 - 2
        paint.dot(w / 2, h / 2, r, fade(a, .2 if not self.on else 1))
        if self.wait:
            t = time.monotonic() * .8 % 1
            paint.arc(w / 2, h / 2, r - 1.5, t, t + .3, rgba("#ffffff") if self.on else a, 3)
        elif self.part > .005:
            paint.arc(w / 2, h / 2, r - 1.5, 0, min(1, self.part), rgba("#ffffff") if self.on else a, 3)
        ink = rgba("#ffffff") if self.on else self.ink
        side = r * .86
        paint.icon("media-playback-pause-symbolic" if self.on else "object-select-symbolic" if self.done else "media-playback-start-symbolic", w / 2 - side / 2, h / 2 - side / 2, side, ink)


class Fetch(Canvas):
    """Загрузка: стрелка, потом кольцо, потом галочка."""
    __gtype_name__ = "MxFetch"

    def __init__(self, size=30):
        super().__init__(size, size, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.state, self.part = "", 0.0

    def put(self, state, part=0.0):
        self.state, self.part = state, part
        self.animate(state == "wait" and not part and moving())
        self.queue_draw()

    def draw(self, paint, w, h):
        x, y, a = w / 2, h / 2, live_accent(self)
        if self.state == "wait":
            t = time.monotonic() * .7 % 1 if not self.part else 0
            paint.arc(x, y, 10, 0, 1, fade(self.ink, .18), 3)
            paint.arc(x, y, 10, t, t + (self.part or .22), a, 3)
            paint.box(x - 3, y - 3, 6, 6, self.ink, 1.5)
        elif self.state == "have":
            paint.dot(x, y, 10, rgba("#1f9d61"))
            paint.path([(x - 4.4, y + .3), (x - 1.3, y + 3.4), (x + 4.6, y - 3.4)], rgba("#ffffff"), 2.2)
        else:
            c = fade(self.ink, .8)
            paint.path([(x, y - 8), (x, y + 3)], c, 2)
            paint.path([(x - 4.6, y - 1.6), (x, y + 3), (x + 4.6, y - 1.6)], c, 2)
            paint.path([(x - 7, y + 7.4), (x + 7, y + 7.4)], c, 2)


def round_button(canvas, tip, action):
    b = Gtk.Button(child=canvas, css_classes=["flat", "circular", "mx-orb"], valign=Gtk.Align.CENTER, tooltip_text=tip)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    b.connect("clicked", lambda *_a: action())
    return b


# ---- список выпусков --------------------------------------------------------------------------------
class EpisodeRow(Gtk.Box):
    def __init__(self, app, r, play, cover=True):
        super().__init__(spacing=14, css_classes=["mx-track", "mx-episode"])
        self.app, self.r, self.narrow = app, r, bool(app.window.narrow)
        self.cover = None
        if cover:
            self.cover = Cover(app.images, size=54 if self.narrow else 66, radius=10, icon=ICON, valign=Gtk.Align.CENTER)
            self.cover.shade = False
            self.cover.show_image(r.image or r.pod_image or "", r.pod_title)
            self.append(self.cover)
        self.top = label("", "mx-note", cut=True)
        self.title = label(r.title, "mx-title", "mx-eptitle", wrap=True, lines=2, ellipsize=3)
        text = podcasts.brief(r.descr)
        self.append(box(self.top, self.title, label(text[:240], "mx-note", cut=True, visible=bool(text) and not self.narrow), vertical=True, spacing=2, hexpand=True, valign=Gtk.Align.CENTER))
        self.fetch = Fetch()
        self.append(round_button(self.fetch, _("Скачать, чтобы слушать без интернета"), self._load))
        self.dial = Dial()
        self.append(round_button(self.dial, _("Слушать"), lambda: play(self.r)))
        context(self, lambda: episode_menu(app, self.r))
        self.look(first=True)

    def _load(self):
        pods, r = self.app.pods, self.r
        if r.id in pods.loads:
            pods.cancel(r.id)
        elif r.file:
            menu_popover(self.fetch, [("user-trash-symbolic", _("Удалить скачанный файл"), lambda: pods.erase(r))])
        else:
            pods.load(r)

    def look(self, first=False):
        """Перечитать выпуск из базы и обновить кнопки."""
        app = self.app
        if not first:
            fresh = app.pods.row(self.r.id)
            if not fresh:
                return self.set_visible(False)
            self.r = fresh
        r, p = self.r, app.player
        mine = app.pods.now == r.id and p.current is not None
        spot = p.time if mine and p.active else r.position
        load = app.pods.loads.get(r.id)
        mark = f"{r.season}×{r.number:02}" if r.season and r.number else f"№ {r.number}" if r.number else ""
        bits = [_("Трейлер") if r.kind == "trailer" else _("Бонус") if r.kind == "bonus" else "", when(r.date), r.pod_title if self.cover else mark, left_text(r, spot if mine else 0)]
        self.top.set_label(("●  " if r.fresh and not r.done else "") + "  ·  ".join(b for b in bits if b))
        (self.add_css_class if r.fresh and not r.done else self.remove_css_class)("mx-fresh")
        (self.add_css_class if r.done else self.remove_css_class)("mx-heard")
        (self.add_css_class if mine else self.remove_css_class)("on")
        self.dial.put(spot / r.duration if r.duration and not r.done else 0, mine and not p.paused, bool(r.done), mine and p.loading)
        self.fetch.put("wait" if load else "have" if r.file else "", load["part"] if load else 0)


class Episodes(Gtk.ListBox):
    """Список, который сам следит за проигрывателем и загрузками."""

    def __init__(self, app, cover=True, play=None):
        super().__init__(css_classes=["mx-tracks", "mx-episodes"], selection_mode=Gtk.SelectionMode.NONE)
        self.app, self.with_cover, self.lines, self.rows, self.play = app, cover, {}, [], play
        self.connect("map", lambda *_a: self.look not in app.pods.watchers and app.pods.watchers.append(self.look) or self.look(0))
        self.connect("unmap", lambda *_a: self.look in app.pods.watchers and app.pods.watchers.remove(self.look))
        self.connect("row-activated", lambda _b, r: hasattr(r, "line") and app.window.push(episode_page(app, r.line.r)))

    def _play(self, r):
        if self.play:
            return self.play(r)
        rows = [x for x in self.rows if not x.done or x.id == r.id]
        self.app.pods.play([self.app.pods.row(x.id) or x for x in rows], next(i for i, x in enumerate(rows) if x.id == r.id))

    def fill(self, rows, heads=False):
        clear(self)
        self.lines, self.rows = {}, []
        self.more(rows, heads)

    def more(self, rows, heads=False):
        last = None
        for r in rows:
            line = EpisodeRow(self.app, r, self._play, self.with_cover)
            row = Gtk.ListBoxRow(child=line)
            row.line = line
            if heads and heading(r.date) != last:
                last = heading(r.date)
                self.append(Gtk.ListBoxRow(child=label(last, "mx-daymark"), activatable=False, focusable=False))
            self.append(row)
            self.lines[r.id] = line
            self.rows.append(r)

    def look(self, ident):
        for i, line in list(self.lines.items()):
            if not ident or i == ident:
                line.look()


def episode_menu(app, r):
    pods = app.pods
    r = pods.row(r.id) or r
    return [("media-playback-start-symbolic", _("Слушать"), lambda: pods.play_from(r)), ("media-skip-forward-symbolic", _("Играть следующим"), lambda: pods.later(r, True)),
            ("list-add-symbolic", _("В конец очереди"), lambda: pods.later(r)), None,
            ("object-select-symbolic", _("Отметить непрослушанным") if r.done else _("Отметить прослушанным"), lambda: pods.done([r], not r.done)),
            ("user-trash-symbolic", _("Удалить скачанный файл"), lambda: pods.erase(r)) if r.file else ("folder-download-symbolic", _("Скачать"), lambda: pods.load(r)), None,
            (ICON, _("Открыть подкаст"), lambda: app.window.push(pod_page(app, r.pod))), ("edit-copy-symbolic", _("Скопировать ссылку"), lambda: app.copy(r.link or r.url))]


# ---- карточки -----------------------------------------------------------------------------------------
def pod_card(app, pod, width=156):
    """Подписка: обложка, название, сколько нового."""
    card = Card(app, width, 1, ICON, menu=lambda r: pod_menu(app, r), radius=16, play=False, fixed=True)
    n = app.db.value("SELECT count(*) FROM episodes WHERE pod=? AND fresh=1 AND done=0", pod.id)
    card.put(pod, pod.image, pod.title or pod.feed, pod.error or (pod.author if not pod.newest else f"{when(pod.newest)}"), badge=f"+{n}" if n else "")
    if n:
        card.cover.add_css_class("mx-new")
    press(card, lambda: app.window.push(pod_page(app, pod.id)))
    return card


def found_card(app, f, rank=0, width=156):
    card = Card(app, width, 1, ICON, radius=16, play=False, fixed=True)
    card.put(f, f["image"], f["title"], f["author"], corner=str(rank) if rank else "")
    press(card, lambda: app.window.push(pod_page(app, f)))
    return card


def pod_menu(app, pod):
    pods, db = app.pods, app.db
    pod = db.one("SELECT * FROM pods WHERE id=?", pod.id) or pod
    every = lambda: db.all("SELECT * FROM episodes WHERE pod=? AND done=0", pod.id)
    return [("object-select-symbolic", _("Отметить все прослушанными"), lambda: pods.done(every())), ("view-refresh-symbolic", _("Проверить сейчас"), lambda: pods.refresh(pod.id, lambda e: (e and app.toast(e), pods.tell()), True)),
            ("emblem-system-symbolic", _("Настройки подкаста"), lambda: tune(app, pod.id)), ("edit-copy-symbolic", _("Скопировать адрес ленты"), lambda: app.copy(pod.feed)), kids_entry(app, "pod", pod.id, pod.title, pod.image), None,
            ("list-remove-symbolic", _("Отписаться"), lambda: pods.subscribe(pod, False)) if pod.sub else ("list-add-symbolic", _("Подписаться"), lambda: pods.subscribe(pod))]


def cards_flow(cards):
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=12, min_children_per_line=2, homogeneous=True, column_spacing=16, row_spacing=20, margin_top=6)
    for c in cards:
        flow.append(Gtk.FlowBoxChild(child=c, focusable=False))
    return flow


class Topic(Canvas):
    """Тема каталога: цветная плитка со значком."""
    __gtype_name__ = "MxTopic"

    def __init__(self, title, icon, a, b, action):
        super().__init__(168, 82, hexpand=True, tooltip_text=title)
        self.title, self.icon, self.a, self.b, self.lift = title, icon, rgba(a), rgba(b), 0.0
        press(self, action)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_a: self._rise(1))
        motion.connect("leave", lambda *_a: self._rise(0))
        self.add_controller(motion)

    def _rise(self, goal):
        def flow(v):
            self.lift = v
            self.queue_draw()
        self.anim = Adw.TimedAnimation.new(self, self.lift, goal, 180 if moving() else 1, Adw.CallbackAnimationTarget.new(flow))
        self.anim.play()

    def draw(self, paint, w, h):
        from .art import rounded
        paint.shadow(0, 0, w, h, 18, fade(self.a, .2 + .25 * self.lift), 3, 10 + 8 * self.lift)
        paint.snap.push_rounded_clip(rounded(0, 0, w, h, 18))
        paint.gradient(0, 0, w, h, [(0, self.a), (1, mix(self.a, self.b, .75))])
        paint.glow(w * .9, h * .1, h * (.8 + .3 * self.lift), fade(self.b, .75))
        size = h * (.62 + .08 * self.lift)
        paint.icon(self.icon, w - size * .92, h - size * .84, size, rgba("#ffffff", .32))
        paint.text(paint.layout(self.title, 15.5, 700, w - 54, 2), 15, 13, 0, rgba("#ffffff"))
        paint.snap.pop()


class Going(Gtk.Grid):
    """Верх раздела: выпуск, который ждёт, крупно и с живым фоном его обложки."""

    def __init__(self, app):
        super().__init__(css_classes=["mx-hero", "mx-podhero"], overflow=Gtk.Overflow.HIDDEN)
        self.app, self.r = app, None
        self.back = Backdrop()
        self.attach(self.back, 0, 0, 1, 1)
        small = bool(app.window.narrow)
        self.cover = Cover(app.images, size=112 if small else 176, radius=18, icon=ICON, valign=Gtk.Align.CENTER)
        self.word, self.title = label("", "mx-herodate"), label("", "mx-podbig", wrap=True, lines=3 if small else 2, ellipsize=3)
        self.pod = label("", "mx-herotext", cut=True)
        self.bar = Gtk.ProgressBar(css_classes=["mx-podbar"], margin_top=8)
        self.play = pill(_("Слушать"), self._play, "suggested-action", icon="media-playback-start-symbolic")
        self.note = label("", "mx-herotext", valign=Gtk.Align.CENTER, cut=True)
        self.info = pill(_("О выпуске"), lambda: app.window.push(episode_page(app, self.r)), "mx-podpill")
        self.info.set_visible(not small)
        words = box(self.word, self.title, self.pod, self.bar, *([self.note] if small else []), box(self.play, self.info, *([] if small else [self.note]), spacing=12, margin_top=8), vertical=True, spacing=5, hexpand=True, valign=Gtk.Align.CENTER)
        edge = 16 if small else 28
        self.attach(box(self.cover, words, spacing=edge, margin_start=edge, margin_end=edge, margin_top=edge - 4, margin_bottom=edge - 4), 0, 0, 1, 1)
        self.connect("map", lambda *_a: app.pods.watchers.append(self.look))
        self.connect("unmap", lambda *_a: self.look in app.pods.watchers and app.pods.watchers.remove(self.look))

    def _play(self):
        self.app.pods.play_from(self.r)

    def put(self, r, word):
        self.r = r
        self.word.set_label(word.upper())
        self.title.set_label(r.title)
        self.pod.set_label(r.pod_title)
        image = r.image or r.pod_image or ""
        self.cover.show_image(image, r.pod_title)
        if image:
            self.app.images.palette(image, self.back.set_colors)
        self.look(r.id, r)

    def look(self, ident, r=None):
        if not self.r or ident not in (0, self.r.id):
            return
        r = self.r = r or self.app.pods.row(self.r.id) or self.r
        p = self.app.player
        mine = self.app.pods.now == r.id and p.current is not None
        spot = p.time if mine and p.active else r.position
        self.bar.set_visible(bool(r.duration) and spot > 30)
        self.bar.set_fraction(min(1, spot / r.duration) if r.duration else 0)
        on = mine and not p.paused
        self.play.get_child().set_label(_("Пауза") if on else _("Продолжить") if spot > 30 else _("Слушать"))
        self.play.get_child().set_icon_name("media-playback-pause-symbolic" if on else "media-playback-start-symbolic")
        self.note.set_label(left_text(r, spot))


class Backdrop(Canvas):
    __gtype_name__ = "MxPodBackdrop"

    def __init__(self):
        super().__init__(200, 150, hexpand=True, vexpand=True)
        self.colors = [rgba("#5b2a86"), rgba("#c2307f"), rgba("#2a3a86")]

    def set_colors(self, colors):
        if colors:
            self.colors = [rgba(c) for c in colors][:3] or self.colors
            self.queue_draw()

    def draw(self, paint, w, h):
        dark = rgba("#0d0b14")
        a, b, c = (self.colors * 3)[:3]
        paint.gradient(0, 0, w, h, [(0, mix(a, dark, .45)), (1, mix(b, dark, .62))])
        paint.glow(w * .12, h * .2, h * 1.1, fade(mix(a, dark, .1), .75))
        paint.glow(w * .8, h * .9, h * 1.2, fade(mix(b, dark, .2), .6))
        paint.glow(w * .55, -h * .1, h * .8, fade(mix(c, dark, .2), .5))
        paint.box(0, 0, w, h, fade(dark, .28))
        for i in range(34):  # тихая волна голоса внизу
            tall = h * (.05 + .13 * abs(math.sin(i * 1.7) * math.cos(i * .6)))
            paint.box(w - (34 - i) * 9 - 12, h - tall - 8, 4, tall, rgba("#ffffff", .09 + .1 * i / 34), 2)


# ---- раздел -----------------------------------------------------------------------------------------------
class Podcasts(Page):
    def __init__(self, app):
        super().__init__(app, _("Подкасты"), "podcasts")
        self.mode, self.token, self.stale = "mine", 0, True
        self.search = Gtk.SearchEntry(placeholder_text=_("Название, тема или адрес ленты"), hexpand=True)
        self.search.set_search_delay(450)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        self.search.connect("activate", lambda *_a: self.refresh())
        more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, self._menu()), ["circular"])
        self.again = icon_button("view-refresh-symbolic", _("Проверить новые выпуски"), lambda: app.pods.check(False, 0), ["circular"])
        tools = clamp(box(voice.beside(app, self.search, True), self.again, more, spacing=10), 760)
        tools.get_child().set_margin_bottom(4)
        self.tabs = wide_chips([("mine", _("Для вас")), ("subs", _("Подписки")), ("find", _("Каталог")), ("files", _("Загрузки"))], self.mode, self._mode)
        self.bar = clamp(self.tabs, 1240)
        self.tabs.set_margin_bottom(8)
        self.tabs.set_margin_top(6)
        self.body = box(vertical=True)
        self.scroll = scrolled(clamp(self.body, 1240))
        self.put(box(tools, self.bar, self.scroll, vertical=True))
        self.connect("map", lambda *_a: (app.pods.watchers.append(self._changed), self.refresh()))
        self.connect("unmap", lambda *_a: self._changed in app.pods.watchers and app.pods.watchers.remove(self._changed))

    def _changed(self, ident):
        self.again.set_sensitive(not self.app.pods.asking)
        if not ident and not self.search.get_text().strip():  # состав подписок изменился
            GLib.idle_add(lambda: self.get_mapped() and self.refresh(True) and False)

    def _mode(self, mode):
        self.mode = mode
        if self.search.get_text():
            self.search.set_text("")
        self.refresh()

    def show_mode(self, mode):
        self.tabs.chips.choose(mode)

    def _menu(self):
        w = self.app.window
        return [("document-open-symbolic", _("Перенести подписки из другой программы (OPML)"), w.bring_podcasts), ("document-save-symbolic", _("Сохранить подписки в файл"), w.take_podcasts), None,
                ("emblem-system-symbolic", _("Настройки подкастов"), lambda: w.show_settings(ICON))]

    def refresh(self, keep=False):
        text = self.search.get_text().strip()
        self.token += 1
        spot = self.scroll.get_vadjustment().get_value() if keep else 0
        clear(self.body)
        self.bar.set_visible(not text)
        if text:
            self._search(text)
        else:
            getattr(self, "_" + self.mode)()
        if spot:
            GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(spot) and False)
        else:
            self.scroll.get_vadjustment().set_value(0)

    # ---- для вас --------------------------------------------------------------------
    def _mine(self):
        app, db = self.app, self.app.db
        subs = db.all("SELECT * FROM pods WHERE sub=1 ORDER BY newest DESC")
        going, fresh = podcasts.going(db), podcasts.fresh(db, 40)
        if not subs and not going:
            return self._hello()
        if going or fresh:
            hero = Going(app)
            first = going[0] if going else fresh[0]
            hero.put(first, _("Продолжить") if going else _("Свежий выпуск"))
            self.body.append(hero)
        if going or fresh:
            row = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_top=18)
            row.append(label(_("Сколько у вас времени?"), "mx-title", valign=Gtk.Align.CENTER, margin_end=6))
            for minutes, text in ((15, f"15 {_('мин')}"), (30, f"30 {_('мин')}"), (60, span(3600)), (120, span(7200))):
                b = Gtk.Button(label=text, css_classes=["mx-chip"])
                b.connect("clicked", lambda _b, m=minutes: self._fit(m))
                row.append(b)
            self.body.append(row)
        if len(going) > 1:
            self.body.append(section(_("Недослушанное"), shelf([self._half(r) for r in going[1:]])))
        if subs:
            self.body.append(section(_("Подписки"), shelf([pod_card(app, p) for p in subs]), (_("Все"), lambda: self.show_mode("subs"))))
        if fresh:
            rows = Episodes(app)
            rows.fill([r for r in fresh if not (not going and r.id == fresh[0].id)][:30], True)
            self.body.append(section(_("Новые выпуски"), rows, (_("Прослушано всё"), lambda: app.pods.done(podcasts.fresh(db, 500)))))
        elif subs:
            self.body.append(label(_("Нового пока нет: вы всё прослушали."), "mx-note", margin_top=24, xalign=.5))

    def _half(self, r):
        app = self.app
        card = Card(app, 156, 1, ICON, menu=lambda x: episode_menu(app, x), radius=16, fixed=True)
        card.put(r, r.image or r.pod_image, r.title, left_text(r), progress=r.position / r.duration if r.duration else 0, name=r.pod_title)
        press(card, lambda: app.pods.play_from(r))
        return card

    def _fit(self, minutes):
        rows = podcasts.fitting(self.app.db, minutes)
        if not rows:
            return self.app.toast(_("Такого короткого среди новых выпусков нет"))
        self.app.window.push(fit_page(self.app, rows, minutes))

    def _hello(self):
        """Первый раз: коротко, зачем это, и сразу популярное."""
        hero = Gtk.Grid(css_classes=["mx-hero", "mx-podhero"], overflow=Gtk.Overflow.HIDDEN)
        hero.attach(Backdrop(), 0, 0, 1, 1)
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=12)
        buttons.append(pill(_("Открыть каталог"), lambda: self.show_mode("find"), "suggested-action", icon="system-search-symbolic"))
        buttons.append(pill(_("Перенести подписки"), self.app.window.bring_podcasts, "mx-podpill", icon="document-open-symbolic"))
        hero.attach(box(label(_("Подкасты"), "mx-podbig"), label(_("Подпишитесь, и новые выпуски появятся здесь сами. Программа запомнит, где вы остановились."), "mx-herotext", wrap=True), buttons, vertical=True, spacing=8,
                        margin_start=30, margin_end=30, margin_top=30, margin_bottom=30, valign=Gtk.Align.CENTER), 0, 0, 1, 1)
        self.body.append(hero)
        self._find()

    # ---- подписки ----------------------------------------------------------------------
    def _subs(self):
        rows = self.app.db.all("SELECT * FROM pods WHERE sub=1 ORDER BY title COLLATE NOCASE")
        if not rows:
            return self.body.append(empty(ICON, _("Подписок пока нет"), _("Найдите подкаст в каталоге или перенесите подписки из другой программы."), pill(_("Открыть каталог"), lambda: self.show_mode("find"), "suggested-action")))
        self.body.append(section(plural(len(rows), "подкаст", "подкаста", "подкастов"), cards_flow([pod_card(self.app, r) for r in rows])))

    # ---- каталог ------------------------------------------------------------------------
    def _land(self):
        s = self.app.settings
        from .pages import flag
        drop = Gtk.DropDown(model=Gtk.StringList.new([f"{flag(c)}  {c}" for c in podcasts.COUNTRIES]), valign=Gtk.Align.CENTER, tooltip_text=_("Страна каталога"))
        now = podcasts.country(s)
        drop.set_selected(podcasts.COUNTRIES.index(now) if now in podcasts.COUNTRIES else 0)
        drop.connect("notify::selected", lambda d, _p: (s.put("pod_country", podcasts.COUNTRIES[d.get_selected()]), self.refresh()))
        return drop

    def _find(self):
        app = self.app
        tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, min_children_per_line=2, homogeneous=True, column_spacing=12, row_spacing=12, margin_top=4)
        place = box(vertical=True)
        self.body.append(place)
        self.body.append(section(_("Темы"), tiles))
        for ident, title, a, b, icon in podcasts.TOPICS:
            tiles.append(Gtk.FlowBoxChild(child=Topic(_(title), icon, a, b, lambda i=ident, t=title: app.window.push(chart_page(app, i, _(t)))), focusable=False))
        drop = self._land()
        load_chart(app, place, 0, lambda rows: self._popular(rows, drop), lambda: self.refresh())

    def _popular(self, rows, drop):
        part = section(_("Популярное"), shelf([found_card(self.app, f, i + 1) for i, f in enumerate(rows[:24])]), (_("Все"), lambda: self.app.window.push(chart_page(self.app, 0, _("Популярное")))))
        head = part.get_first_child()
        head.insert_child_after(drop, head.get_first_child())
        return part

    # ---- загрузки --------------------------------------------------------------------------
    def _files(self):
        app, db = self.app, self.app.db
        going = [r for r in (app.pods.row(i) for i in app.pods.loads) if r]
        rows = db.all(podcasts.JOIN + "WHERE e.file!='' ORDER BY e.date DESC")
        if not going and not rows:
            return self.body.append(empty("folder-download-symbolic", _("Загрузок пока нет"), _("Стрелка у выпуска скачивает его, и он играет без интернета. Последние выпуски можно скачивать самим: «Настройки», раздел «Подкасты».")))
        if going:
            part = Episodes(app)
            part.fill(going)
            self.body.append(section(_("Скачивается"), part))
        if rows:
            from .settings import size_text
            part = Episodes(app)
            part.fill(rows)
            heard = [r for r in rows if r.done]
            self.body.append(section(_("Скачано"), part, (_("Удалить прослушанные"), lambda: [app.pods.erase(r) for r in heard] and app.pods.tell()) if heard else None, size_text(sum(r.size or 0 for r in rows))))

    # ---- поиск --------------------------------------------------------------------------------
    def _search(self, text):
        app, db, token = self.app, self.app.db, self.token
        link = podcasts.address(text)
        if link:
            self.search.set_text("")
            return app.window.push(pod_page(app, {"feed": link[1] if link[0] == "feed" else "", "apple": link[1] if link[0] == "apple" else "", "title": "", "author": "", "image": ""}))
        words = [f"%{x}%" for x in fold(text).split()]
        cond = " AND ".join(["{}.search LIKE ?"] * len(words))
        mine = db.all(f"SELECT * FROM pods WHERE sub=1 AND {cond.replace('{}', 'pods')} ORDER BY title LIMIT 12", *words)
        if mine:
            self.body.append(section(_("Ваши подписки"), shelf([pod_card(app, p) for p in mine])))
        wait = box(Adw.Spinner(width_request=36, height_request=36), halign=Gtk.Align.CENTER, margin_top=40)
        place = box(wait, vertical=True)
        self.body.append(place)
        rows = db.all(podcasts.JOIN + f"WHERE p.sub=1 AND {cond.replace('{}', 'e')} ORDER BY e.date DESC LIMIT 20", *words)
        if rows:
            part = Episodes(app)
            part.fill(rows)
            self.body.append(section(_("Выпуски в ваших подписках"), part))
        settings = app.settings

        def done(result):
            if token != self.token:
                return
            clear(place)
            found, wrong = result
            known = {podcasts.same(p.feed) for p in mine}
            found = [f for f in found if podcasts.same(f["feed"]) not in known]
            if found:
                listing = Gtk.ListBox(css_classes=["mx-tracks", "mx-episodes"], selection_mode=Gtk.SelectionMode.NONE)
                for f in found:
                    listing.append(found_row(app, f))
                listing.connect("row-activated", lambda _l, r: app.window.push(pod_page(app, r.found)))
                place.append(section(_("Подкасты"), listing))
            elif wrong:
                place.append(empty("network-error-symbolic", _("Каталог не ответил"), "\n".join(wrong), pill(_("Повторить"), self.refresh)))
            elif not mine and not rows:
                place.append(empty(ICON, _("Ничего не нашлось"), _("Попробуйте другое слово. Если у подкаста есть свой сайт, вставьте адрес его ленты RSS.")))
        app.background(lambda: podcasts.search(text, settings), done)


def found_row(app, f):
    """Находка каталога: можно подписаться, не открывая."""
    cover = Cover(app.images, size=66, radius=10, icon=ICON)
    cover.shade = False
    cover.show_image(f["image"], f["title"])
    note = " · ".join(x for x in (f["author"], plural(f["n"], "выпуск", "выпуска", "выпусков") if f["n"] else "") if x)
    state = {"id": podcasts.known(app.db, f["feed"]) if f["feed"] else None}
    on = bool(state["id"] and app.db.value("SELECT sub FROM pods WHERE id=?", state["id"]))
    button = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["pill", "mx-follow"], label=_("Вы подписаны") if on else _("Подписаться"), sensitive=not on)

    def follow(b):
        b.set_sensitive(False)
        b.set_label(_("Вы подписаны"))
        ident = podcasts.add(app.db, f["feed"], f["image"], f["apple"], 1)
        if not app.db.value("SELECT title FROM pods WHERE id=?", ident):
            app.db.run("UPDATE pods SET author=? WHERE id=?", f["author"], ident)
        app.pods.refresh(ident, lambda error: error and app.toast(error))
        app.toast(f"{_('Вы подписаны')}: {f['title']}")
    button.connect("clicked", follow)
    row = Gtk.ListBoxRow(child=box(cover, box(label(f["title"], "mx-title", "mx-eptitle", cut=True), label(note, "mx-note", cut=True), vertical=True, spacing=3, hexpand=True, valign=Gtk.Align.CENTER), button, spacing=14, classes=["mx-track"]))
    row.found = f
    return row


def load_chart(app, place, topic, show, again):
    """Таблица популярного: крутилка, потом содержимое или понятная причина."""
    clear(place)
    place.append(box(Adw.Spinner(width_request=36, height_request=36), halign=Gtk.Align.CENTER, margin_top=50, margin_bottom=50))
    land = podcasts.country(app.settings)

    def work():
        try:
            return podcasts.chart(land, topic)
        except (NetError, AttributeError, TypeError, KeyError) as error:
            return error

    def done(rows):
        clear(place)
        if isinstance(rows, list) and rows:
            return place.append(show(rows))
        place.append(empty("network-error-symbolic", _("Каталог не ответил") if not isinstance(rows, list) else _("В этой стране таблицы нет"),
                           str(rows) if isinstance(rows, NetError) else _("Попробуйте выбрать другую страну. Поиск и адреса лент работают и без таблицы."), pill(_("Повторить"), again)))
    app.background(work, done)


def chart_page(app, topic, title):
    page = Page(app, title)
    place = box(vertical=True)
    page.put(scrolled(clamp(box(label(title, "mx-big"), label(f"{_('Что слушают в стране')} {podcasts.country(app.settings)}. {_('По данным Apple Podcasts')}", "mx-note"), place, vertical=True, spacing=4), 1240)))
    fill = lambda: load_chart(app, place, topic, lambda rows: cards_flow([found_card(app, f, i + 1) for i, f in enumerate(rows)]), fill)
    fill()
    return page


def fit_page(app, rows, minutes):
    """Подборка под свободное время."""
    page = Page(app, _("Подборка"))
    whole = sum(max(0, (r.duration or 0) - (r.position if r.position > 30 else 0)) for r in rows)
    part = Episodes(app)
    part.fill(rows)
    body = box(label(f"{_('Есть время')}: {span(minutes * 60)}", "mx-big"), label(f"{plural(len(rows), 'выпуск', 'выпуска', 'выпусков')}, {span(whole)}. {_('Начатое идёт первым')}", "mx-note"),
               box(pill(_("Слушать всё"), lambda: app.pods.play(rows), "suggested-action", icon="media-playback-start-symbolic"), margin_top=12, margin_bottom=14), part, vertical=True, spacing=4)
    page.put(scrolled(clamp(body, 1000)))
    return page


# ---- страница подкаста ---------------------------------------------------------------------------------------
def tinted(app, page, image):
    w = app.window
    app.images.palette(image, lambda c: page.get_mapped() and w.tint(c))
    page.connect("map", lambda *_a: app.images.palette(image, w.tint))
    page.connect("unmap", lambda *_a: w.tint(None))


def pod_page(app, what):
    """what - номер подкаста в базе или находка каталога."""
    page = Page(app, "")
    if isinstance(what, int):
        Show(app, page, what)
        return page
    wait = lambda: page.put(box(Adw.Spinner(width_request=48, height_request=48), halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True))
    land = podcasts.country(app.settings)

    def go():
        wait()

        def work():
            try:
                return what["feed"] or podcasts.feed_of(what["apple"], land), ""
            except NetError as error:
                return "", str(error)

        def found(result):
            feed, error = result
            if error:
                return page.put(empty("network-error-symbolic", _("Подкаст не открылся"), error, pill(_("Повторить"), go)))
            ident = podcasts.add(app.db, feed, what.get("image") or "", what.get("apple") or "")
            if app.db.value("SELECT title FROM pods WHERE id=?", ident):
                return Show(app, page, ident)

            def read(error):
                if error:
                    app.db.run("DELETE FROM pods WHERE id=? AND sub=0 AND title=''", ident)
                    return page.put(empty("network-error-symbolic", _("Подкаст не открылся"), error, pill(_("Повторить"), go)))
                Show(app, page, ident)
            app.pods.refresh(ident, read)
        app.background(work, found)
    go()
    return page


class Show:
    """Подкаст: обложка, описание, выпуски с поиском и отбором."""

    def __init__(self, app, page, ident):
        self.app, self.page, self.ident, self.filter, self.shown = app, page, ident, "all", MORE
        page.keep = self
        pod = self.pod = app.db.one("SELECT * FROM pods WHERE id=?", ident)
        if not pod:
            return page.put(empty(ICON, _("Подкаст пропал"), ""))
        page.set_title(pod.title or " ")
        w = app.window
        small = bool(w.narrow)
        self.old = bool(pod.serial)  # сериал слушают с первой серии
        cover = Cover(app.images, size=116 if small else 216, radius=18, icon=ICON, valign=Gtk.Align.START)
        cover.show_image(pod.image, pod.title)
        n, first = app.db.value("SELECT count(*) FROM episodes WHERE pod=?", ident), app.db.value("SELECT min(date) FROM episodes WHERE pod=? AND date>0", ident)
        facts = " · ".join(x for x in (plural(n, "выпуск", "выпуска", "выпусков"), years(first, pod.newest), f"{_('последний')} {when(pod.newest)}" if pod.newest else "") if x)
        self.follow = pill("", self._follow)
        self.start = pill("", self._start, "suggested-action", icon="media-playback-start-symbolic")
        more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, pod_menu(app, pod)), ["circular"])
        gear = icon_button("emblem-system-symbolic", _("Настройки подкаста"), lambda: tune(app, ident), ["circular"])
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=12)
        for b in (self.start, self.follow, gear, more):
            buttons.append(b)
        if pod.fund:
            buttons.append(pill(pod.fundword or _("Поддержать автора"), lambda: Gtk.UriLauncher(uri=pod.fund).launch(w, None, None), icon="mx-heart-symbolic"))
        names = box(label(pod.title, "mx-big" if not small else "mx-podbig", wrap=True, lines=3), label(pod.author, "mx-title", cut=True, visible=bool(pod.author)), label(facts, "mx-note", wrap=True), vertical=True, spacing=5, hexpand=True, valign=Gtk.Align.CENTER)
        tags = Adw.WrapBox(child_spacing=6, line_spacing=6, margin_top=4)
        for c in (pod.cats or "").split(", "):
            if c:
                tags.append(label(podcasts.topic_name(c), "mx-tag"))
        if not small:
            names.append(tags)
            names.append(buttons)
        body = box(box(cover, names, spacing=18 if small else 30, margin_top=6), vertical=True)
        if small:
            body.append(buttons)
        text = podcasts.notes(pod.descr, False)
        if text:
            body.append(long_text(app, text, 4, 18))
        if pod.error:
            body.append(label(f"{_('Лента не обновилась')}: {pod.error}", "mx-note", wrap=True, margin_top=10))
        self.find = Gtk.SearchEntry(placeholder_text=_("Найти выпуск"), hexpand=True, max_width_chars=22)
        self.find.set_search_delay(220)
        self.find.connect("search-changed", lambda *_a: self.fill(MORE))
        self.turn = icon_button("view-sort-descending-symbolic", "", self._turn, ["circular"])
        chips = Chips([("all", _("Все")), ("open", _("Не прослушанные")), ("have", _("Скачанные"))], "all", self._filter)
        tools = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=22, margin_bottom=8)
        for x in (chips, self.find, self.turn):
            tools.append(x)
        body.append(tools)
        self.list = Episodes(app, False, lambda r: app.pods.play_from(r))
        body.append(self.list)
        self.next = pill(_("Показать ещё"), lambda: self.fill(self.shown + MORE))
        self.next.set_halign(Gtk.Align.CENTER)
        self.next.set_margin_top(14)
        body.append(self.next)
        self.none = label(_("Здесь пусто"), "mx-note", xalign=.5, margin_top=30)
        body.append(self.none)
        self._roll(body)
        self._sort_look()
        self.state()
        self.fill(MORE)
        page.put(scrolled(clamp(body, 1060)))
        tinted(app, page, pod.image)
        page.connect("map", lambda *_a: self._hear not in app.pods.watchers and app.pods.watchers.append(self._hear))
        page.connect("unmap", lambda *_a: self._hear in app.pods.watchers and app.pods.watchers.remove(self._hear))
        if page.get_mapped():
            app.pods.watchers.append(self._hear)
        if pod.checked < time.time() - 1800:  # показываем сразу то, что есть, а свежее подъедет
            app.pods.refresh(ident, lambda e: not e and self.fill(self.shown))

    def _roll(self, body):
        """Что советует сам автор."""
        import json
        try:
            rows = [r for r in json.loads(self.pod.roll or "[]") if r.get("title")]
        except ValueError:
            rows = []
        if rows:
            line = Adw.WrapBox(child_spacing=8, line_spacing=8)
            for r in rows:
                b = Gtk.Button(label=r["title"], css_classes=["mx-chip"])
                b.connect("clicked", lambda _b, r=r: self.app.window.push(pod_page(self.app, {"feed": r["feed"], "apple": "", "image": "", "title": r["title"]})))
                line.append(b)
            body.append(section(_("Автор советует"), line))

    def _hear(self, ident):
        if not ident:
            self.state()

    def _next(self):
        """С чего начать: недослушанное, у сериала - первая серия, у остальных - свежая."""
        db, i = self.app.db, self.ident
        return db.one("SELECT * FROM episodes WHERE pod=? AND position>30 AND done=0 ORDER BY last DESC LIMIT 1", i) \
            or db.one(f"SELECT * FROM episodes WHERE pod=? AND done=0 AND kind!='trailer' ORDER BY date {'ASC' if self.pod.serial else 'DESC'}, id LIMIT 1", i) or db.one("SELECT * FROM episodes WHERE pod=? ORDER BY date DESC LIMIT 1", i)

    def state(self):
        pod = self.pod = self.app.db.one("SELECT * FROM pods WHERE id=?", self.ident) or self.pod
        self.follow.set_child(Adw.ButtonContent(label=_("Вы подписаны") if pod.sub else _("Подписаться"), icon_name="object-select-symbolic" if pod.sub else "list-add-symbolic"))
        r = self._next()
        self.start.set_visible(r is not None)
        if r:
            self.start.set_child(Adw.ButtonContent(label=_("Продолжить") if r.position > 30 else _("Слушать с начала") if pod.serial else _("Слушать свежий"), icon_name="media-playback-start-symbolic"))

    def _follow(self):
        self.app.pods.subscribe(self.pod, not self.pod.sub)

    def _start(self):
        r = self._next()
        if r:
            self.app.pods.play_from(self.app.pods.row(r.id))

    def _filter(self, name):
        self.filter = name
        self.fill(MORE)

    def _turn(self):
        self.old = not self.old
        self._sort_look()
        self.fill(MORE)

    def _sort_look(self):
        self.turn.set_icon_name("view-sort-ascending-symbolic" if self.old else "view-sort-descending-symbolic")
        self.turn.set_tooltip_text(_("Сначала старые") if self.old else _("Сначала новые"))

    def fill(self, limit):
        words = [f"%{x}%" for x in fold(self.find.get_text()).split()]
        cond = "".join(" AND e.search LIKE ?" for _w in words) + {"open": " AND e.done=0", "have": " AND e.file!=''"}.get(self.filter, "")
        way = "ASC" if self.old else "DESC"
        rows = self.app.db.all(podcasts.JOIN + f"WHERE e.pod=? {cond} ORDER BY e.date {way}, e.season {way}, e.number {way}, e.id {'ASC' if self.old else 'DESC'} LIMIT ?", self.ident, *words, limit + 1)
        self.shown = limit
        if limit > MORE and [r.id for r in self.list.rows] == [r.id for r in rows[:len(self.list.rows)]]:
            self.list.more(rows[len(self.list.rows):limit])
        else:
            self.list.fill(rows[:limit])
        self.next.set_visible(len(rows) > limit)
        self.none.set_visible(not rows)


def long_text(app, markup, lines, top=12, link=None):
    """Описание: сначала несколько строк, остальное по просьбе."""
    text = Gtk.Label(use_markup=True, wrap=True, wrap_mode=2, xalign=0, css_classes=["mx-podtext"], lines=lines or -1, ellipsize=3 if lines else 0, selectable=not lines)
    text.set_markup(markup)
    if link:
        text.connect("activate-link", lambda _l, uri: link(uri))
    holder = box(text, vertical=True, spacing=2, margin_top=top)
    if lines and (len(markup) > 90 * lines or markup.count("\n") >= lines):
        more = Gtk.Button(label=_("Читать полностью"), css_classes=["flat", "mx-more", "mx-flush"], halign=Gtk.Align.START)

        def turn(_b):
            whole = text.get_lines() == -1
            text.set_lines(lines if whole else -1)
            text.set_ellipsize(3 if whole else 0)
            more.set_label(_("Читать полностью") if whole else _("Свернуть"))
        more.connect("clicked", turn)
        holder.append(more)
    return holder


def tune(app, ident):
    """Своё для одного подкаста."""
    db = app.db
    pod = db.one("SELECT * FROM pods WHERE id=?", ident)
    put = lambda name, value: db.run(f"UPDATE pods SET {name}=? WHERE id=?", value, ident)
    group = Adw.PreferencesGroup()

    def combo(name, title, options, text=""):
        row = Adw.ComboRow(title=title, subtitle=text, model=Gtk.StringList.new([t for _v, t in options]))
        row.set_selected(next((i for i, (v, _t) in enumerate(options) if v == pod[name]), 0))
        row.connect("notify::selected", lambda r, _p: put(name, options[r.get_selected()][0]))
        group.add(row)
    combo("speed", _("Скорость"), [(0, f"{_('Обычная')}: {speed_text(app.settings['pod_speed'])}")] + [(v, speed_text(v)) for v in SPEEDS])
    for name, title, text in (("head", _("Пропускать в начале"), _("Заставка или одна и та же реклама")), ("tail", _("Пропускать в конце"), "")):
        row = Adw.SpinRow.new_with_range(0, 600, 5)
        row.set_title(f"{title}, {_('с')}")
        row.set_subtitle(text)
        row.set_value(pod[name])
        row.connect("notify::value", lambda r, _p, name=name: put(name, int(r.get_value())))
        group.add(row)
    combo("auto", _("Скачивать самой"), [(0, _("Как в настройках")), (-1, _("Никогда")), *((n, f"{_('Последние')} {n}") for n in (1, 3, 5, 10))], _("Для подписок"))
    bell = Adw.SwitchRow(title=_("Сообщать о новых выпусках"), active=bool(pod.bell))
    bell.connect("notify::active", lambda r, _p: put("bell", int(r.get_active())))
    group.add(bell)
    d = Adw.Dialog(title=pod.title or _("Подкаст"), content_width=app.window.fitted(520, True))
    view = Adw.ToolbarView(content=box(group, margin_start=20, margin_end=20, margin_top=10, margin_bottom=24, vertical=True))
    view.add_top_bar(Adw.HeaderBar())
    d.set_child(view)
    d.present(app.window)


# ---- страница выпуска --------------------------------------------------------------------------------------------
def episode_page(app, r):
    page = Page(app, r.title)
    Episode(app, page, r.id)
    return page


class Episode:
    def __init__(self, app, page, ident):
        self.app, self.page, self.ident = app, page, ident
        page.keep = self
        r = self.r = app.pods.row(ident)
        if not r:
            return page.put(empty(ICON, _("Выпуск пропал"), _("Автор убрал его из ленты.")))
        w = app.window
        app.pods.warm(r)
        small = bool(w.narrow)
        image = r.image or r.pod_image or ""
        cover = Cover(app.images, size=116 if small else 200, radius=18, icon=ICON, valign=Gtk.Align.START)
        cover.show_image(image, r.pod_title)
        show = Gtk.Button(label=r.pod_title, css_classes=["flat", "mx-more", "mx-flush"], halign=Gtk.Align.START)
        show.connect("clicked", lambda *_a: w.push(pod_page(app, r.pod)))
        self.facts = label("", "mx-note", wrap=True)
        self.play = pill("", lambda: app.pods.play_from(app.pods.row(ident)), "suggested-action", icon="media-playback-start-symbolic")
        self.fetch = pill("", self._load)
        more = icon_button("view-more-symbolic", _("Действия"), lambda: menu_popover(more, episode_menu(app, r)), ["circular"])
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=12)
        for b in (self.play, self.fetch, more):
            buttons.append(b)
        names = box(show, label(r.title, "mx-podbig", wrap=True), self.facts, vertical=True, spacing=5, hexpand=True, valign=Gtk.Align.CENTER)
        if not small:
            names.append(buttons)
        body = box(box(cover, names, spacing=18 if small else 28, margin_top=6), vertical=True)
        if small:
            body.append(buttons)
        faces = people(r)
        if faces:
            row = Adw.WrapBox(child_spacing=20, line_spacing=12, margin_top=22)
            for p in faces:
                face = Adw.Avatar(size=44, text=p["name"], show_initials=True)
                if p.get("image"):
                    ready = lambda t, f=face: t and f.set_custom_image(t)
                    now = app.images.get(p["image"], ready)
                    now and ready(now)
                role = {"host": _("ведущий"), "guest": _("гость")}.get(p["role"], p["role"])
                row.append(box(face, box(label(p["name"], "mx-title"), label(role, "mx-note"), vertical=True, valign=Gtk.Align.CENTER), spacing=10))
            body.append(row)
        self.marks = box(vertical=True)
        body.append(self.marks)
        self.chapters = box(vertical=True)
        body.append(self.chapters)
        markup = podcasts.notes(r.descr)
        if markup:
            body.append(section(_("О выпуске"), long_text(app, markup, 0, 2, self._link)))
        page.put(scrolled(clamp(body, 900)))
        tinted(app, page, image)
        light = dict(r)
        from .pods import _safe
        app.background(lambda: _safe(lambda: podcasts.chapters(light)), self._chapters)
        page.connect("map", lambda *_a: (app.pods.watchers.append(self.look), self.look(0)))
        page.connect("unmap", lambda *_a: self.look in app.pods.watchers and app.pods.watchers.remove(self.look))
        self.look(0)

    def _load(self):
        pods, r = self.app.pods, self.app.pods.row(self.ident)
        pods.cancel(r.id) if r.id in pods.loads else pods.erase(r) if r.file else pods.load(r)

    def _link(self, uri):
        if uri.startswith("time:"):
            self.jump(float(uri[5:]))
            return True
        return False

    def jump(self, second):
        app = self.app
        if app.pods.now == self.ident and app.player.active:
            app.player.seek(second)
            return app.player.resume() if app.player.paused else None
        media = app.pods.media(app.pods.row(self.ident))
        media.start = max(5.1, second)
        app.player.play([media])

    def _chapters(self, rows):
        if rows:
            self.chapters.append(section(plural(len(rows), "глава", "главы", "глав"), chapter_list(rows, self.jump, self.r.duration or 0)))

    def look(self, ident):
        if ident not in (0, self.ident):
            return
        app = self.app
        r = app.pods.row(self.ident)
        if not r:
            return
        p, load = app.player, app.pods.loads.get(r.id)
        mine = app.pods.now == r.id and p.current is not None
        on = mine and not p.paused
        spot = p.time if mine and p.active else r.position
        self.play.set_child(Adw.ButtonContent(label=_("Пауза") if on else _("Продолжить") if spot > 30 else _("Слушать"), icon_name="media-playback-pause-symbolic" if on else "media-playback-start-symbolic"))
        from .settings import size_text
        size = f" · {size_text(r.size)}" if r.size > 1e6 else ""
        self.fetch.set_child(Adw.ButtonContent(label=f"{load['part'] * 100:.0f} % · {_('Отменить')}" if load else _("Удалить файл") if r.file else _("Скачать") + size, icon_name="process-stop-symbolic" if load else "user-trash-symbolic" if r.file else "folder-download-symbolic"))
        mark = f"{_('сезон')} {r.season}, " if r.season else ""
        self.facts.set_label("  ·  ".join(x for x in (when(r.date), f"{mark}{_('выпуск')} {r.number}" if r.number else "", span(r.duration) if r.duration else "", left_text(r, spot) if spot > 30 or r.done else "") if x))
        clear(self.marks)
        rows = app.pods.marks(r.id)
        if rows:
            line = Adw.WrapBox(child_spacing=8, line_spacing=8)
            for m in rows:
                b = Gtk.Button(css_classes=["mx-chip"], child=box(Gtk.Image(icon_name="user-bookmarks-symbolic"), label(clock(m.time)), spacing=6), tooltip_text=_("Правая кнопка удаляет закладку"))
                b.connect("clicked", lambda _b, t=m.time: self.jump(t))
                context(b, lambda m=m: [("user-trash-symbolic", _("Удалить закладку"), lambda: (app.db.run("DELETE FROM marks WHERE id=?", m.id), self.look(0)))])
                line.append(b)
            self.marks.append(section(_("Закладки"), line))


def chapter_list(rows, jump, duration=0):
    listing = Gtk.ListBox(css_classes=["mx-tracks", "mx-chapters"], selection_mode=Gtk.SelectionMode.NONE)
    for i, c in enumerate(rows):
        after = rows[i + 1]["time"] if i + 1 < len(rows) else duration
        row = Gtk.ListBoxRow(child=box(label(clock(c["time"]), "mx-time", width_chars=7, xalign=1), label(c.get("title") or f"{_('Глава')} {i + 1}", "mx-title", wrap=True, hexpand=True),
                                       label(span(after - c["time"]) if after > c["time"] else "", "mx-note"), spacing=14, classes=["mx-track"]))
        row.time = c["time"]
        listing.append(row)
    listing.connect("row-activated", lambda _l, r: jump(r.time))
    return listing


# ---- полка на главной программы -------------------------------------------------------------------------------------
def home_shelf(app):
    """Начатое, потом новое в подписках."""
    db = app.db
    if not app.settings["pod_on"]:
        return None
    going = podcasts.going(db, 8)
    rows = [*going, *[r for r in podcasts.fresh(db, 14) if r.id not in {g.id for g in going}]][:14]
    cards = []
    for r in rows:
        card = Card(app, 156, 1, ICON, menu=lambda x: episode_menu(app, x), radius=16, fixed=True)
        card.put(r, r.image or r.pod_image, r.title, f"{r.pod_title} · {left_text(r)}", progress=r.position / r.duration if r.duration else 0, badge=_("новое") if r.fresh else "", name=r.pod_title)
        press(card, lambda r=r: app.pods.play_from(r))
        cards.append(card)
    return shelf(cards) if cards else None


def pick(window, save):
    """Файл OPML: выбрать или сохранить."""
    chooser = Gtk.FileDialog(title=_("Подписки на подкасты"), initial_name="mediaris-podcasts.opml" if save else None)
    only = Gtk.FileFilter(name="OPML")
    for x in ("opml", "xml"):
        only.add_suffix(x)
    store = Gio.ListStore(item_type=Gtk.FileFilter)
    store.append(only)
    chooser.set_filters(store)

    def done(d, result):
        try:
            file = d.save_finish(result) if save else d.open_finish(result)
        except GLib.Error:
            return
        path = file.get_path()
        if path:
            window.app.pods.take(path if os.path.splitext(path)[1] else path + ".opml") if save else window.app.pods.bring(path)
    (chooser.save if save else chooser.open)(window, None, done)


__all__ = ["Podcasts", "pod_page", "episode_page", "home_shelf", "pick", "chapter_list", "Gdk"]
