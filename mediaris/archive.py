"""Архив передач: каналы, у которых он есть, дни и список того, что уже прошло. Щелчок - и запись играет."""
import time
from types import SimpleNamespace

from gi.repository import GLib, Gtk

from .art import Cover
from .base import _, hhmm, plural, span
from .dialogs import day_name
from .ui import Chips, List, box, context, label, pill, scrolled

DAY = 86400


def midnight(back=0):
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday - back, 0, 0, 0, 0, 0, -1))


def items(db, channel, start, stop):
    """Передачи архива за отрезок. Если программы у канала нет - просто часы."""
    now = time.time()
    first = max(start, now - max(1, channel.days) * DAY + 120)
    rows = [r for r in db.programme(channel.epg, start, stop) if first <= r.start < min(stop, now - 30)]
    if rows:
        return rows
    hour, out = int(start), []
    while hour < min(stop, now - 30):
        if hour >= first:
            out.append(SimpleNamespace(start=hour, stop=hour + 3600, title=f"{hhmm(hour)} – {hhmm(hour + 3600)}", descr="", cat="",
                                       ch="", hour=True))
        hour += 3600
    return out


def depth(channel):
    return plural(max(1, channel.days), "день", "дня", "дней")


class ShowRow(Gtk.Box):
    """Передача: время, название, о чём, сколько длится."""
    __gtype_name__ = "MxShowRow"

    def __init__(self, app, menu):
        super().__init__(spacing=14, css_classes=["mx-track"])
        self.app, self.item = app, None
        self.time = label("", "mx-showtime", width_chars=5)
        self.title, self.text = label("", "mx-title", cut=True), label("", "mx-note", cut=True)
        self.live = label(_("сейчас"), "mx-tag", "mx-live", valign=Gtk.Align.CENTER, visible=False)
        self.length = label("", "mx-time", valign=Gtk.Align.CENTER)
        self.append(self.time)
        self.append(box(self.title, self.text, vertical=True, hexpand=True, valign=Gtk.Align.CENTER))
        self.append(self.live)
        self.append(self.length)
        self.append(Gtk.Image(icon_name="media-playback-start-symbolic", css_classes=["mx-showplay"]))
        context(self, lambda: self.item is not None and menu(self.item))

    def put(self, item, _index=0):
        now, self.item = time.time(), item
        self.time.set_label(hhmm(item.start))
        self.title.set_label(item.title or _("Без названия"))
        text = (item.descr or item.cat or "").replace("\n", " ")
        self.text.set_label(text)
        self.text.set_visible(bool(text))
        self.live.set_visible(item.stop > now)
        self.length.set_label(span(item.stop - item.start))
        p = self.app.player.current
        on = bool(p and p.kind == "archive" and (p.extra["channel"].id, p.extra["item"].start) == (self.app.window.archive_of, item.start))
        (self.add_css_class if on else self.remove_css_class)("on")


class Shows(Gtk.Box):
    """Дни и передачи одного канала."""
    __gtype_name__ = "MxShows"

    def __init__(self, app, done=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.done, self.channel, self.back = app, done, None, 0
        self.logo = Cover(app.images, size=46, ratio=1.5, radius=8, icon="mx-tv-symbolic", contain=True)
        self.logo.shade = False
        self.name, self.note = label("", "mx-h2", cut=True), label("", "mx-note", cut=True)
        self.live = pill(_("Смотреть эфир"), self._live, icon="mx-tv-symbolic")
        self.append(box(self.logo, box(self.name, self.note, vertical=True, hexpand=True, valign=Gtk.Align.CENTER), self.live, spacing=14,
                        margin_start=16, margin_end=16, margin_bottom=10, margin_top=4))
        self.days = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL,
                                       propagate_natural_height=True, margin_start=16, margin_end=16, margin_bottom=8)
        self.append(self.days)
        self.list = List(lambda: ShowRow(app, self._menu), lambda w, r, i: w.put(r, i), lambda r, _i: self._play(r), single=True)
        self.append(scrolled(self.list.view))

    def show_channel(self, channel):
        self.channel, self.back = channel, 0
        self.logo.show_image(channel.logo or "", channel.name)
        self.name.set_label(channel.name)
        self.note.set_label(f"{_('Архив')}: {depth(channel)}")
        days = [(str(i), day_name(midnight(i) + 43200)) for i in range(max(1, channel.days) + 1)]
        self.days.set_child(Chips(days, "0", self._day))
        self.fill()

    def _day(self, back):
        self.back = int(back)
        self.fill()

    def fill(self):
        if not self.channel:
            return
        start = midnight(self.back)
        self.app.window.archive_of = self.channel.id
        rows = items(self.app.db, self.channel, start, midnight(self.back - 1))
        self.list.fill(rows)
        if rows and not self.back:  # сегодня - к самому свежему
            GLib.timeout_add(60, lambda: self.list.view.scroll_to(self.list.store.get_n_items() - 1, Gtk.ListScrollFlags.NONE, None)
                             and False)

    def _play(self, item):
        if self.done:
            self.done()
        self.app.window.play_archive(self.channel, item)

    def _live(self):
        if self.done:
            self.done()
        self.app.window.play_channels([self.channel], 0)

    def _menu(self, item):
        w = self.app.window
        rows = [("media-playback-start-symbolic", _("Смотреть запись"), lambda: self._play(item))]
        if not hasattr(item, "hour"):
            rows.append(("dialog-information-symbolic", _("О передаче"), lambda: w.programme_dialog(self.channel, item)))
        return rows


class ArchivePage(Gtk.Box):
    """Слева каналы с архивом, справа дни и передачи."""
    __gtype_name__ = "MxArchivePage"

    def __init__(self, app):
        super().__init__(spacing=16, margin_start=26, margin_end=26, margin_bottom=20, margin_top=4)
        from .stage import ChannelRow
        self.app = app
        self.count = label("", "mx-side-title")
        self.list = List(lambda: ChannelRow(app), self._bind, lambda r, _i: self.choose(r), single=True)
        self.left = box(self.count, scrolled(self.list.view), vertical=True, classes=["mx-panel", "mx-flush"])
        self.left.set_size_request(290, -1)
        self.left.set_overflow(Gtk.Overflow.HIDDEN)
        self.shows = Shows(app)
        right = box(self.shows, vertical=True, hexpand=True, classes=["mx-panel", "mx-flush"])
        right.set_overflow(Gtk.Overflow.HIDDEN)
        self.append(self.left)
        self.append(right)

    def _bind(self, widget, row, index):
        widget.put(row, index)
        on = self.shows.channel is not None and row.id == self.shows.channel.id
        (widget.add_css_class if on else widget.remove_css_class)("on")

    def fill(self, rows):
        self.count.set_label(f"{plural(len(rows), 'канал', 'канала', 'каналов')} {_('с архивом')}".upper())
        now = self.shows.channel
        if not now or now.id not in {r.id for r in rows}:
            self.shows.show_channel(rows[0])
        else:
            self.shows.fill()
        self.list.fill(rows)

    def choose(self, row):
        self.shows.show_channel(row)
        rows, area = self.list.rows(), self.list.view.get_parent().get_vadjustment()
        spot = area.get_value()
        self.list.fill(rows)  # перекрасить выбранный
        GLib.idle_add(lambda: area.set_value(spot) and False)
