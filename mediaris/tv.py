"""Раздел «ТВ»: каналы, программа, мозаика, кино из подписки, источники."""
import json
import os
import signal
import time

from gi.repository import Adw, Gio, GLib, Gtk

from . import consent, engine, iptv, recorder, scan, voice
from .archive import ArchivePage
from .art import Canvas, Cover, fade, rgba
from .base import AUDIO, _, cache_path, ext, hhmm, key, number, plural, span
from .dialogs import day_name
from .net import NetError
from .preview import Peek
from .ui import (Card, Chips, Grid, Page, box, clamp, clear, empty, icon_button, label, menu_popover, pill, scrolled,
                 section)
from .videoview import VideoView
from .visuals import Donut, Guide
from .zoom import Zoom


def channel_peek(app, r):
    """Живой канал под указателем: картинка, что идёт и что будет дальше."""
    now = app.window.now_map().get(r.epg)
    then = app.db.one("SELECT * FROM epg WHERE ch=? AND start>=? ORDER BY start LIMIT 1", r.epg, now.stop - 30) if now else None
    left = max(0, now.stop - time.time()) if now else 0
    return Peek(r.url, r.name, now.title if now else r.grp or "", " · ".join(x for x in (
        f"{_('ещё')} {span(left)}" if now else "", f"{hhmm(then.start)} {then.title}" if then else "") if x),
        (time.time() - now.start) / max(1, now.stop - now.start) if now else 0, r.logo or "", True, json.loads(r.headers) if r.headers else {}, r.source, True)


def vod_peek(r):
    if r.kind != "movie":
        return None
    return Peek(r.url, r.name, r.grp or "", "", r.position or 0, r.logo or "", False, json.loads(r.headers) if r.headers else {}, r.source)


class TV(Page):
    def __init__(self, app):
        self.mode, self.kind = "channels", "live"
        self.chips = Chips([("channels", _("Каналы")), ("guide", _("Программа")), ("archive", _("Архив")), ("mosaic", _("Мозаика")), ("records", _("Записи")),
                            ("movie", _("Фильмы")), ("series", _("Сериалы"))], "channels", self._mode)
        super().__init__(app, _("ТВ"), "tv", self.chips)
        w = app.window
        self.search = Gtk.SearchEntry(placeholder_text=_("Найти канал или передачу"), hexpand=True)
        self.search.connect("search-changed", lambda *_a: self.refresh())
        self.more = icon_button("view-more-symbolic", _("Списки каналов"), self._menu, ["circular"])
        self.header.pack_end(self.more)
        self.group = Gtk.DropDown(enable_search=True, tooltip_text=_("Группа каналов"))
        self.group.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.names = []
        self._filling = False
        self.group.connect("notify::selected", self._pick_group)
        self.wipe = pill(_("Очистить историю"), self.forget, icon="user-trash-symbolic")
        self.wipe.set_visible(False)
        self.tools = clamp(box(voice.beside(app, self.search, True), self.group, self.wipe, spacing=10), 760)
        self.tools.get_child().set_margin_bottom(6)
        self.grid = Grid(lambda: Card(app, 172, 1.75, "mx-tv-symbolic", True, w.channel_menu, peek=lambda r: channel_peek(app, r)), self._bind,
                         lambda _r, i: self._play(i), 10)
        self.vod = Grid(lambda: Card(app, 140, .68, "mx-film-symbolic", menu=self._vod_menu, peek=lambda r: vod_peek(r)),
                        lambda c, r, _i: c.put(r, r.logo, r.name, r.grp, r.position), lambda r, _i: self._film(r))
        self.guide = Guide(app)
        self.guide.connect("channel", lambda _g, row: w.play_channels(self.guide.rows, self.guide.rows.index(row)))
        self.guide.connect("programme", lambda _g, row, item: w.programme_dialog(row, item))
        days = self._days()
        self.day = Gtk.DropDown(model=Gtk.StringList.new([t for t, _s in days]), valign=Gtk.Align.CENTER)
        self.day.set_selected(7)
        self.day.connect("notify::selected", self._go_day)
        self.day_list = days
        jump = box(pill(_("Сейчас"), self._now, "suggested-action"), self.day,
                   Chips([("*", " "), ("7", _("Утро")), ("13", _("День")), ("19", _("Вечер"))], "*", self._go_hour), spacing=10,
                   margin_start=26, margin_end=26, margin_bottom=8)
        self.hours = jump.get_last_child()
        self.hours.buttons["*"].set_visible(False)
        self.guide.set_margin_start(26)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(scrolled(self.grid.view), "channels")
        self.stack.add_named(box(jump, self.guide, vertical=True), "guide")
        self.stack.add_named(scrolled(self.vod.view), "vod")
        self.mosaic = Mosaic(app)
        self.stack.add_named(self.mosaic, "mosaic")
        self.archive = ArchivePage(app)
        self.stack.add_named(self.archive, "archive")
        self.records = Records(app)
        self.stack.add_named(self.records, "records")
        self.stack.add_named(empty("mx-tv-symbolic", _("Подключите телевидение"),
                                   _("Подойдёт адрес или файл списка M3U либо логин Xtream от вашего оператора.") + " " + consent.short(),
                                   pill(_("Добавить список"), lambda: w.edit_source(), "suggested-action")), "empty")
        self.none = empty("mx-tv-symbolic", _("Ничего не нашлось"), _("Попробуйте другую группу или другое слово."))
        self.stack.add_named(self.none, "none")
        self.found = box(vertical=True, visible=False)
        self.put(box(self.tools, self.stack, vertical=True))
        self.connect("map", lambda *_a: self.refresh())

    # ---- выбор ---------------------------------------------------------------
    @staticmethod
    def _days():
        now, out = time.time(), []
        week = [_("Пн"), _("Вт"), _("Ср"), _("Чт"), _("Пт"), _("Сб"), _("Вс")]
        for i in range(-7, 7):
            t = time.localtime(now + i * 86400)
            text = {-1: _("Вчера"), 0: _("Сегодня"), 1: _("Завтра")}.get(i, f"{week[t.tm_wday]}, {t.tm_mday}.{t.tm_mon:02}")
            out.append((text, now + i * 86400))
        return out

    def _go_day(self, drop, _p):
        self.guide.go(self.day_list[drop.get_selected()][1])

    def _go_hour(self, hour):
        if hour == "*":
            return
        t = time.localtime(self.day_list[self.day.get_selected()][1])
        self.guide.go(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, int(hour), 0, 0, 0, 0, -1)))
        self.hours.choose("*")

    def _now(self):
        self.day.set_selected(7)
        self.guide.go(time.time())

    def _mode(self, mode):
        self.mode = mode
        self.kind = mode if mode in ("movie", "series") else "live"
        self.refresh()

    def _groups(self):
        db, s = self.app.db, self.app.settings
        rows = db.groups(self.kind)
        total = sum(r.n for r in rows)
        names = [("", f"{_('Все')} ({number(total)})")]
        if self.kind == "live":
            names += [("*fav", f"♥ {_('Любимые')} ({db.value('SELECT count(*) FROM channels WHERE fav>0 AND kind=?', 'live')})"),
                      ("*last", _("Недавние"))]
        names += [(r.name, f"{r.name or _('Без группы')} ({number(r.n)})") for r in rows if r.name]
        if names != self.names:
            self.names, self._filling = names, True
            self.group.set_model(Gtk.StringList.new([t for _k, t in names]))
            now = s["tv_group"] if self.kind == "live" else ""
            self.group.set_selected(next((i for i, (k, _t) in enumerate(names) if k == now), 0))
            self._filling = False

    def _pick_group(self, *_a):
        if not self._filling:
            if self.kind == "live":
                self.app.settings.put("tv_group", self._chosen())
            self.refresh()

    def _chosen(self):
        i = self.group.get_selected()
        return self.names[i][0] if i < len(self.names) else ""

    # ---- содержимое ----------------------------------------------------------
    def _bind(self, card, r, _i):
        now = self.app.window.now_map().get(r.epg)
        part = (time.time() - now.start) / max(1, now.stop - now.start) if now else 0
        mark = "♥" if r.fav else ""
        card.put(r, r.logo, r.name, now.title if now else r.grp, part, mark, str(r.num), r.name)
        (card.add_css_class if r.alive == 0 else card.remove_css_class)("mx-dead")
        card.set_tooltip_text(_("При проверке канал не ответил") if r.alive == 0 else None)

    def _play(self, index):
        self.app.window.play_channels(self.grid.rows(), index)

    def refresh(self):
        db = self.app.db
        some = db.value("SELECT 1 FROM sources LIMIT 1")
        self.tools.set_visible(bool(some) and self.mode not in ("mosaic", "records"))
        for kind in ("movie", "series"):
            self.chips.buttons[kind].set_visible(bool(db.value("SELECT 1 FROM channels WHERE kind=? LIMIT 1", kind)))
        if not some:
            return self.stack.set_visible_child_name("empty")
        if self.mode == "records":
            self.records.refresh()
            return self.stack.set_visible_child_name("records")
        if self.mode == "mosaic":
            self.mosaic.offer()
            return self.stack.set_visible_child_name("mosaic")
        self.wipe.set_visible(False)
        self._groups()
        text, group = self.search.get_text(), self._chosen()
        if self.kind != "live":
            rows = db.channels(self.kind, group, text, 5000)
            self.vod.fill(rows)
            return self.stack.set_visible_child_name("vod" if rows else "none")
        rows = db.channels("live", "" if text else group, text)
        if self.mode == "archive":
            rows = [r for r in rows if r.catchup] or ([] if text else db.channels("live", archive=True))
            if not rows and not text:
                self.none.set_title(_("Архива пока нет"))
                self.none.set_description(_("Ни у одного канала в вашем списке архив не указан. Откройте прошедшую передачу в «Программе» "
                                            "и нажмите «Проверить архив»."))
                return self.stack.set_visible_child_name("none")
            if rows:
                self.archive.fill(rows)
                return self.stack.set_visible_child_name("archive")
        if text and len(text) > 2:  # слово может быть и в названии передачи, которая идёт сейчас
            have = {r.id for r in rows}
            needle = text.casefold()
            hits = [ch for ch, p in self.app.window.now_map().items() if needle in p.title.casefold()]
            for ch in hits[:200]:
                rows += [r for r in db.all("SELECT * FROM channels WHERE epg=? AND kind='live'", ch) if r.id not in have]
        if not rows:
            wait = self.app.busy.get("tv")
            self.none.set_title(_("Загружаю каналы…") if wait else _("История пуста") if group == "*last" and not text else _("Ничего не нашлось"))
            self.none.set_description("" if wait else _("Здесь появятся каналы, которые вы смотрели.") if group == "*last" and not text else _("Попробуйте другую группу или другое слово."))
            return self.stack.set_visible_child_name("none")
        if self.mode == "guide":
            if [r.id for r in rows] != [r.id for r in self.guide.rows]:
                self.guide.set_rows(rows)
            self.guide.timers = {(t.channel, t.start) for t in db.all("SELECT * FROM timers WHERE state='wait'")}
            self.guide.forget()
            return self.stack.set_visible_child_name("guide")
        self.grid.fill(rows)
        self.wipe.set_visible(group == "*last" and not text)
        self.stack.set_visible_child_name("channels")

    def forget(self):
        self.app.window.pages["home"].forget("air", after=self.refresh)

    def show_records(self):
        self.app.window.go("tv", True)
        self.chips.choose("records")
        self.refresh()

    def _menu(self):
        w = self.app.window
        rows = self.app.db.all("SELECT * FROM sources")
        entries = [("mx-tv-symbolic", s.name, lambda s=s: w.edit_source(s)) for s in rows]
        entries += [None] if rows else []
        entries += [("list-add-symbolic", _("Добавить список"), lambda: w.edit_source())]
        if rows:
            entries += [("view-refresh-symbolic", _("Обновить каналы и программу"), lambda: self.app.refresh_tv()),
                        ("object-select-symbolic", _("Проверить каналы группы"), self._check),
                        ("media-record-symbolic", _("Записать по расписанию…"), w.plan_dialog)]
        if w.pages["home"].has_history("air"):
            entries += [None, ("user-trash-symbolic", _("Очистить историю просмотра…"), self.forget)]
        menu_popover(self.more, entries)

    def _check(self):
        rows = self.grid.rows()[:600]
        if rows:
            self.app.check_channels([r.id for r in rows])

    # ---- кино ----------------------------------------------------------------
    def _vod_menu(self, r):
        return [("mx-heart-symbolic", _("В любимые"), lambda: self.app.db.toggle_fav("channels", "id", r.id))]

    def _film(self, r):
        w = self.app.window
        if r.url.startswith("xtream-series:"):
            return w.push(series_page(self.app, r))
        w.play_movie(r)


def series_page(app, row):
    page = Page(app, row.name)
    page.put(Adw.Spinner(width_request=48, height_request=48, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER))
    source = app.db.one("SELECT * FROM sources WHERE id=?", row.source)

    def work():
        try:
            return iptv.Xtream(source.url, source.user, source["pass"], source.ua).seasons(row.url.split(":")[1])
        except NetError as error:
            return error

    def done(data):
        if isinstance(data, NetError):
            return page.put(empty("network-error-symbolic", _("Серии не загрузились"), str(data)))
        cover = Cover(app.images, size=280, ratio=.68, radius=14, icon="mx-film-symbolic", valign=Gtk.Align.START)
        cover.show_image(data["cover"] or row.logo, row.name)
        body = box(box(cover, box(label(row.name, "mx-big", wrap=True), label(data["plot"], wrap=True), vertical=True, spacing=12,
                                  valign=Gtk.Align.CENTER), spacing=26), vertical=True)
        whole = [(s, e) for s, rows in sorted(data["seasons"].items()) for e in rows]
        medias = [engine.Media("movie", e["url"], e["title"], f"{row.name} · {s}×{e['episode']:02}", row.logo, None)
                  for s, e in whole]
        at = 0
        for s, rows in sorted(data["seasons"].items()):
            listing = Gtk.ListBox(css_classes=["mx-tracks"], selection_mode=Gtk.SelectionMode.NONE)
            for e in rows:
                line = Gtk.ListBoxRow(child=box(label(str(e["episode"]), "mx-note", width_chars=3), label(e["title"], "mx-title", cut=True),
                                                spacing=12, classes=["mx-track"]))
                line.at = at
                at += 1
                listing.append(line)
            listing.connect("row-activated", lambda _l, line: app.window.start(medias, line.at))
            body.append(section(f"{_('Сезон')} {s}", listing))
        page.put(scrolled(clamp(body, 1000)))
    app.background(work, done)
    return page



class Records(Gtk.ScrolledWindow):
    """Записи: план на неделю, что пишется сейчас, готовые файлы и место на диске."""

    def __init__(self, app):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.app = app
        self.body = box(vertical=True, spacing=4)
        self.set_child(clamp(self.body, 1300))
        self.tick = 0
        self.connect("map", lambda *_a: self._live(True))
        self.connect("unmap", lambda *_a: self._live(False))

    def _live(self, on):
        if on and not self.tick:
            self.tick = GLib.timeout_add_seconds(2, self._beat)
        elif not on and self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0

    def _beat(self):
        db = self.app.db
        now = [(t.id, t.state) for t in db.all("SELECT id, state FROM timers")]
        if now != self.known:
            self.refresh()
        else:
            for call in self.moving:
                call()
        return True

    def refresh(self):
        app, db, w, now = self.app, self.app.db, self.app.window, time.time()
        rows = db.all("SELECT t.*, c.name cname, c.logo clogo FROM timers t LEFT JOIN channels c ON c.id=t.channel ORDER BY t.start")
        self.known, self.moving = [(t.id, t.state) for t in sorted(rows, key=lambda t: t.id)], []
        clear(self.body)
        plan = [t for t in rows if t.state == "wait"]
        busy = [t for t in rows if t.state == "work"]
        done = [t for t in reversed(rows) if t.kind == "record" and t.state in ("done", "fail", "miss")]
        head = box(box(label(_("Записи"), "mx-h1"), label(
            f"{plural(len([t for t in plan if t.kind == 'record']), 'запись', 'записи', 'записей')} {_('впереди')}", "mx-note"),
            vertical=True, hexpand=True), pill(_("Запланировать запись"), lambda: w.plan_dialog(), "suggested-action",
                                               icon="media-record-symbolic"), spacing=12, margin_top=6)
        self.body.append(head)
        week = PlanWeek([t for t in plan + busy if t.kind == "record"])
        self.body.append(box(box(week, classes=["mx-panel"], hexpand=True), self._disk(), spacing=16, margin_top=10))
        if busy:
            column = box(vertical=True, spacing=8)
            for t in busy:
                column.append(self._busy_row(t))
            self.body.append(section(_("Пишется сейчас"), column))
        if plan:
            listing = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE, margin_top=4)
            words = dict(recorder.REPEATS)
            for t in plan:
                line = Adw.ActionRow(title=GLib.markup_escape_text(t.title), subtitle=GLib.markup_escape_text(
                    f"{t.cname or ''} · {day_name(t.start)}, {hhmm(t.start)} – {hhmm(t.stop)}" + (
                        f" · {_(words[t.repeat]).lower()}" if t.repeat else "")))
                logo = Cover(app.images, size=34, ratio=1.5, radius=6, icon="mx-tv-symbolic", contain=True, valign=Gtk.Align.CENTER)
                logo.show_image(t.clogo or "", t.cname or "")
                line.add_prefix(logo)
                line.add_suffix(label(_("запись") if t.kind == "record" else _("напоминание"), "mx-tag", valign=Gtk.Align.CENTER))
                line.add_suffix(icon_button("user-trash-symbolic", _("Отменить"), lambda i=t.id: (app.drop_timer(i), self.refresh()),
                                            ["circular"]))
                listing.append(line)
            self.body.append(section(_("Запланировано"), listing))
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=5, min_children_per_line=1, homogeneous=True,
                           column_spacing=6, row_spacing=8)
        some = False
        for t in done:
            here = bool(t.file and os.path.exists(t.file))
            if t.state == "done" and not here:
                continue  # файл удалили в проводнике
            some = True
            card = Card(app, 200, 16 / 9, "mx-radio-symbolic" if t.file and ext(t.file) in AUDIO else "media-record-symbolic", menu=self._menu)
            words = {"fail": _("Не получилась"), "miss": _("Пропущена: компьютер был выключен")}.get(t.state)
            weigh = os.path.getsize(t.file) / 2**20 if here else 0
            size = "" if not here else f"{weigh / 1024:.1f} {_('ГБ')}" if weigh > 900 else f"{weigh:.0f} {_('МБ')}" if weigh >= 1 else ""
            sound = here and ext(t.file) in AUDIO
            card.put(t, "", t.title, words or f"{t.cname or (_('Радио') if sound else '')} · {day_name(t.start)}, {hhmm(t.start)}".strip(" ·"), corner=size)
            if here and not sound:
                target = cache_path("thumbs", key(t.file + str(t.stop)) + ".jpg")
                if os.path.exists(target):
                    card.cover.show_image(target, t.title, corner=size)
                else:
                    app.background(lambda f=t.file, g=target: scan.grab(f, 90, g) or scan.grab(f, 1, g), lambda g, c=card, n=t.title, z=size:
                                   g and c.cover.show_image(g, n, corner=z))
            elif not here:
                card.add_css_class("mx-dead")
            flow.append(card)
        flow.connect("child-activated", lambda _f, c: c.get_child().row.state == "done" and w.open_files(
            [Gio.File.new_for_path(c.get_child().row.file)]))
        if some:
            self.body.append(section(_("Готовые записи"), flow, (_("Открыть папку"), lambda: Gio.AppInfo.launch_default_for_uri(
                Gio.File.new_for_path(app.record_dir()).get_uri()))))
        elif not plan and not busy:
            self.body.append(empty("media-record-symbolic", _("Записей пока нет"), _(
                "Запланируйте запись по времени или щёлкните передачу в «Программе». Можно повторять каждый день или раз в неделю.")))

    def _busy_row(self, t):
        bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER, hexpand=True)
        facts = label("", "mx-note")

        def move():
            now = time.time()
            bar.set_fraction(max(0, min(1, (now - t.start) / max(1, t.stop - t.start))))
            path = self.app.db.value("SELECT file FROM timers WHERE id=?", t.id)
            size = os.path.getsize(path) / 2**20 if path and os.path.exists(path) else 0
            facts.set_label(f"{size:.0f} {_('МБ')} · {_('ещё')} {span(max(0, t.stop - now))}")
        self.moving.append(move)
        move()
        logo = Cover(self.app.images, size=44, ratio=1.5, radius=8, icon="mx-tv-symbolic", contain=True, valign=Gtk.Align.CENTER)
        logo.show_image(t.clogo or "", t.cname or "")
        dot = label("●", "mx-rec", "mx-pulse")
        return box(logo, box(box(dot, label(t.title, "mx-title", cut=True), spacing=6), bar, facts, vertical=True, spacing=5, hexpand=True),
                   pill(_("Остановить"), lambda: self._stop(t)), spacing=14, classes=["mx-panel"])

    def _stop(self, t):
        if recorder.alive(t.pid):
            os.kill(t.pid, signal.SIGTERM)  # запись сама допишет файл и отметится готовой
        self.app.toast(_("Останавливаю запись, файл сохранится"))

    def _menu(self, t):
        rows = []
        if t.file and os.path.exists(t.file):
            rows = [("media-playback-start-symbolic", _("Смотреть"), lambda: self.app.window.open_files([Gio.File.new_for_path(t.file)])),
                    ("folder-open-symbolic", _("Показать файл"), lambda: self.app.show_file(t.file))]

        def drop():
            try:
                if t.file and os.path.exists(t.file):
                    Gio.File.new_for_path(t.file).trash(None)
            except GLib.Error as error:
                return self.app.toast(error.message)
            self.app.drop_timer(t.id)
            self.refresh()
        return rows + [("user-trash-symbolic", _("В корзину") if rows else _("Убрать из списка"), drop)]

    def _disk(self):
        where = self.app.record_dir()
        while where != "/" and not os.path.exists(where):
            where = os.path.dirname(where)
        info = os.statvfs(where)
        free, whole = info.f_bavail * info.f_frsize, info.f_blocks * info.f_frsize
        ring = Donut()
        used = whole - free
        ring.set_parts([(used, "#5b8def"), (free, "#2bbf8a")], f"{free / 2**30:.0f} {_('ГБ')}", _("свободно"))
        hours = free / (8e6 / 8 * 3600)
        return box(ring, label(f"{_('Это примерно')} {int(hours)} {_('ч записи в HD')}", "mx-note", wrap=True, xalign=.5, max_width_chars=20,
                               justify=Gtk.Justification.CENTER), vertical=True, spacing=8, classes=["mx-panel"])


class PlanWeek(Canvas):
    """Семь ближайших дней по часам: где стоят записи."""
    __gtype_name__ = "MxPlanWeek"

    def __init__(self, rows):
        super().__init__(320, 196, hexpand=True)
        self.rows = [(t.start, t.stop, t.title, t.state == "work") for t in rows]

    def draw(self, paint, w, h):
        ink, now = self.ink, time.time()
        t = time.localtime(now)
        names = [_("Пн"), _("Вт"), _("Ср"), _("Чт"), _("Пт"), _("Сб"), _("Вс")]
        left, top, row = 78, 20, (h - 22) / 7
        scale = (w - left) / 24
        for hour in range(0, 25, 3):
            x = left + hour * scale
            paint.box(x, top, 1, h - top, fade(ink, .07))
            if hour < 24:
                paint.text(f"{hour:02}", x + 3, 0, 10.5, fade(ink, .5))
        for i in range(7):
            start = time.mktime((t.tm_year, t.tm_mon, t.tm_mday + i, 0, 0, 0, 0, 0, -1))
            day = time.localtime(start)
            y = top + i * row
            paint.text(_("Сегодня") if not i else f"{names[day.tm_wday]} {day.tm_mday}", 0, y + row / 2 - 9, 12, fade(ink, 1 if not i else .6),
                       700 if not i else 400)
            paint.box(left, y + 3, w - left, row - 6, fade(ink, .05), 6)
            for a, b, title, busy in self.rows:
                a, b = max(0, (a - start) / 3600), min(24, (b - start) / 3600)
                if b <= 0 or a >= 24 or b <= a:
                    continue
                x, width = left + a * scale, max(5, (b - a) * scale)
                paint.gradient(x, y + 3, width, row - 6, [(0, rgba("#ff5e3a")), (1, rgba("#ff4f81"))] if busy else
                               [(0, rgba("#12b886")), (1, rgba("#35c8ff"))], 5)
                if width > 46:
                    paint.text(title, x + 6, y + row / 2 - 8, 11, rgba("#ffffff"), 600, width=width - 10)
        x = left + (t.tm_hour + t.tm_min / 60) * scale
        paint.box(x, top, 2, row, rgba("#ff5454"))


class Cell(Gtk.Overlay):
    """Одно окошко мозаики со своим проигрывателем."""

    def __init__(self, app, mosaic, row):
        super().__init__(css_classes=["mx-cell"], hexpand=True, vexpand=True, overflow=Gtk.Overflow.HIDDEN)
        self.app, self.row = app, row
        media = engine.channel_media(row)
        self.mpv = engine.mpv.MPV(vo="libmpv", hwdec="auto-safe" if app.settings["hwdec"] else "no", mute=True, config=False,
                                  terminal=False, ytdl=False, network_timeout=15, video_timing_offset=0, osd_level=0, scale="bilinear", cscale="bilinear",
                                  demuxer_max_bytes="24MiB", demuxer_max_back_bytes="1MiB", vd_lavc_threads=2,
                                  volume=app.player.loudness, audio_client_name="Mediaris",
                                  user_agent=media.headers.get("User-Agent") or engine.USER_AGENT,
                                  referrer=media.headers.get("Referer", ""))
        self.view = VideoView(self.mpv)
        self.holder = Zoom(self.view)
        self.holder.scale(1 / app.window.deck.factor)  # видео остаётся чётким при любом масштабе
        self.set_child(self.holder)
        self.name = label(row.name, "mx-tag", halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=10, margin_start=10)
        self.name.add_css_class("mx-osdtag")
        self.add_overlay(self.name)
        close = icon_button("window-close-symbolic", _("Убрать"), lambda: mosaic.drop(self), ["circular", "osd"],
                            halign=Gtk.Align.END, margin_top=8, margin_end=8)
        close.set_valign(Gtk.Align.START)
        big = icon_button("view-fullscreen-symbolic", _("Открыть большим"), lambda: mosaic.enlarge(self), ["circular", "osd"],
                          halign=Gtk.Align.END, margin_top=8, margin_end=50)
        big.set_valign(Gtk.Align.START)
        self.add_overlay(big)
        self.add_overlay(close)
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, n, *_a: mosaic.enlarge(self) if n == 2 else mosaic.listen(self))
        self.view.add_controller(click)
        self.view.connect_after("realize", lambda *_a: self.mpv.play(row.url))

    def sound(self, on):
        self.mpv["mute"] = not on
        (self.add_css_class if on else self.remove_css_class)("on")

    def close(self):
        self.view.release()
        self.mpv.terminate()


class Mosaic(Gtk.Box):
    """До четырёх каналов сразу. Звук у того, по которому щёлкнули."""

    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, margin_start=26, margin_end=26, margin_bottom=16)
        self.app, self.cells, self.wanted = app, [], []
        self.grid = Gtk.Grid(row_homogeneous=True, column_homogeneous=True, row_spacing=12, column_spacing=12, vexpand=True)
        self.append(self.grid)
        self.bare = False
        self.wide = icon_button("view-fullscreen-symbolic", _("Во весь экран (F)"), lambda: self.spread(not self.bare), ["circular"])
        self.more = pill(_("Ещё канал"), lambda: app.window.pick_channel(self.add), icon="list-add-symbolic")
        self.foot = box(label(_("Звук у канала с рамкой. Щёлкните по другому, чтобы переключить"), "mx-note", hexpand=True, wrap=True), self.more, self.wide, spacing=10, margin_top=10, visible=False)
        self.append(self.foot)
        self.connect("unmap", lambda *_a: self.stop())

    def sharpen(self, factor):
        for cell in self.cells:
            cell.holder.scale(1 / factor)

    def offer(self):
        if not self.cells and self.wanted:
            wanted, self.wanted = self.wanted, []
            for row in wanted:
                self.add(row)
        self._lay()

    def add(self, row):
        if len(self.cells) >= 4:
            self.app.toast(_("В мозаике четыре места. Уберите один канал"))
            return
        if any(c.row.id == row.id for c in self.cells):
            return
        self.app.player.pause()
        cell = Cell(self.app, self, row)
        self.cells.append(cell)
        self._lay()
        self.listen(cell)

    def _lay(self):
        """Один или два канала занимают весь экран пополам, три и четыре - четвертями."""
        child = self.grid.get_first_child()
        while child:  # окошки с видео не трогаем: иначе эфир начнётся заново
            after = child.get_next_sibling()
            if not isinstance(child, Cell):
                self.grid.remove(child)
            child = after
        n = len(self.cells)
        spots = list(self.cells) + ([self._plus()] if n in (0, 1, 3) and not (self.bare and n) else [])
        wide = 1 if self.app.window.narrow and len(spots) < 3 else 2  # в узком окне два канала один над другим
        for i, child in enumerate(spots):
            if child.get_parent() is self.grid:
                place = self.grid.get_layout_manager().get_layout_child(child)
                place.set_column(i % wide)
                place.set_row(i // wide)
            else:
                self.grid.attach(child, i % wide, i // wide, 1, 1)
        self.foot.set_visible(bool(n))
        self.more.set_visible(n == 2)

    def _plus(self):
        child = box(Gtk.Image(icon_name="list-add-symbolic", pixel_size=36), label(_("Добавить канал"), "mx-title", xalign=.5),
                    label(_("Каждый канал - отдельное подключение: оператор может ограничивать их число."), "mx-note",
                          wrap=True, xalign=.5, justify=Gtk.Justification.CENTER, max_width_chars=34), vertical=True,
                    spacing=8, classes=["mx-tile"], valign=Gtk.Align.FILL, hexpand=True, vexpand=True)
        child.get_first_child().set_vexpand(True)
        child.get_first_child().set_valign(Gtk.Align.END)
        child.get_last_child().set_vexpand(True)
        child.get_last_child().set_valign(Gtk.Align.START)
        child.set_cursor_from_name("pointer")
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: self.app.window.pick_channel(self.add))
        child.add_controller(click)
        return child

    def spread(self, on):
        """Только каналы, во весь экран. Esc возвращает обычный вид."""
        self.bare = on
        edge = 0 if on else 26
        self.set_margin_start(edge)
        self.set_margin_end(edge)
        self.set_margin_bottom(0 if on else 16)
        for gap in (self.grid.set_row_spacing, self.grid.set_column_spacing):
            gap(4 if on else 12)
        self.wide.set_icon_name("view-restore-symbolic" if on else "view-fullscreen-symbolic")
        self.wide.set_tooltip_text(_("Обычный вид (Esc)") if on else _("Во весь экран (F)"))
        self.app.window.bare(on)
        self._lay()
        self.foot.set_visible(not on and bool(self.cells))

    def listen(self, cell):
        for c in self.cells:
            c.sound(c is cell)

    def drop(self, cell):
        self.cells.remove(cell)
        self.grid.remove(cell)
        cell.close()
        self._lay()
        if self.cells:
            self.listen(self.cells[-1])

    def enlarge(self, cell):
        rows = [c.row for c in self.cells]
        self.app.window.play_channels(rows, rows.index(cell.row))

    def stop(self):
        if self.bare:
            self.spread(False)
        self.wanted = [c.row for c in self.cells]
        cells, self.cells = self.cells, []
        clear(self.grid)
        for c in cells:
            c.close()
