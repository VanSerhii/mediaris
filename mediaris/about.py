"""«О программе»: версия, ваши две недели, обновления, помощь, сброс и лицензия."""
import datetime
import json
import os
import subprocess
import threading
import time
import urllib.error

from gi.repository import Adw, GLib, Gtk

from . import APP_ID, AUTHOR, AUTHOR_URL, NAME, REPO, VERSION, base, consent, updates
from .art import TINTS, fade, rgba
from .base import _, number, span
from .home import Lively, Sky, names
from .ui import box, clamp, label, pill, scrolled

DAY = 86400
KINDS = ("music", "video", "tv", "radio")
KEEP = {"terms", "music_dirs", "video_dirs", "book_dirs", "met", "dirs_ready", "client_id", "archive_modes", "scale_base", "player_base", "width", "height", "maximized", "last_page",
        "last_channel", "preview_single", "catalog_key", "checked_at", "volume", "eq_user"}


def in_background(work, done):
    """done(результат, ошибка) - в главном потоке."""
    def run():
        try:
            result, error = work(), None
        except (OSError, ValueError, LookupError, subprocess.SubprocessError) as problem:
            result, error = None, problem
        GLib.idle_add(lambda: done(result, error) and False, priority=GLib.PRIORITY_DEFAULT)
    threading.Thread(target=run, daemon=True).start()


def reason_of(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code}"
    if isinstance(error, urllib.error.URLError):
        return _("нет связи с GitHub")
    return _("файл повреждён") if str(error) == "checksum" else str(error) or type(error).__name__


class Fortnight(Lively):
    """Две недели столбиками: сколько часов в день звучала музыка, шло видео, эфир и радио."""
    __gtype_name__ = "MxFortnight"

    def __init__(self, db):
        super().__init__(300, 168, 200, 1100, hexpand=True)
        today = datetime.date.today()
        self.days = [today - datetime.timedelta(days=13 - i) for i in range(14)]
        spot = {d: i for i, d in enumerate(self.days)}
        self.data = [dict.fromkeys(KINDS, 0.0) for _d in self.days]
        for r in db.all("SELECT ts, kind, seconds FROM history WHERE ts>?", time.mktime(self.days[0].timetuple())):
            i = spot.get(datetime.date.fromtimestamp(r.ts))
            if i is not None and r.kind in KINDS:
                self.data[i][r.kind] += r.seconds
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._tip)

    def _tip(self, _w, x, _y, _k, tip):
        i = int(x / max(1, self.get_width()) * 14)
        if not 0 <= i < 14:
            return False
        parts = [f"{names()[k]} {span(v)}" for k, v in self.data[i].items() if v > 60]
        tip.set_text(f"{self.days[i].day}.{self.days[i].month:02}: " + (", ".join(parts) or _("тишина")))
        return True

    def draw(self, paint, w, h):
        peak = max(max(sum(d.values()) for d in self.data), 3600)
        step, floor = w / 14, h - 24
        for part in (.5, 1):
            y = floor - (floor - 14) * part
            paint.box(0, y, w, 1, fade(self.ink, .08))
            paint.text(span(peak * part), 0, y - 15, 10.5, fade(self.ink, .45), 500)
        for i, day in enumerate(self.data):
            y, x, wide = floor, i * step + step * .2, step * .6
            if not sum(day.values()):
                paint.box(x, floor - 3, wide, 3, fade(self.ink, .12), 1.5)
            shown = [k for k in KINDS if day[k] > 0]
            for k in shown:
                tall = max(3, (floor - 14) * day[k] / peak) * self.grow
                y -= tall
                paint.box(x, y, wide, tall - (1.5 if tall > 5 else 0), rgba(TINTS[k][0]), min(4, tall / 2))
            now = i == 13
            paint.text(str(self.days[i].day), x + wide / 2, h - 18, 11.5, self.accent if now else fade(self.ink, .55), 700 if now else 500, .5)


def card(title, *children, note=""):
    return box(label(title, "mx-h2"), label(note, "mx-soft", wrap=True) if note else None, *children, vertical=True, spacing=10, classes=["mx-panel"])


def line(icon, title, note, action):
    """Строка-ссылка со значком."""
    row = Gtk.Button(css_classes=["flat", "mx-linerow"], child=box(
        Gtk.Image(icon_name=icon, pixel_size=20, css_classes=["accent"]), box(label(title, "mx-title"), label(note, "mx-note", wrap=True), vertical=True, spacing=1, hexpand=True),
        Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"]), spacing=14))
    row.connect("clicked", lambda *_a: action())
    return row


class Updater(Gtk.Box):
    """Проверка, загрузка и установка. Каждый шаг - по щелчку."""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.window, self.app = window, window.app
        self.release = self.app.release
        self.icon = Gtk.Image(icon_name="object-select-symbolic", pixel_size=26, css_classes=["mx-upicon"], valign=Gtk.Align.CENTER)
        self.title, self.text = label("", "mx-title", wrap=True), label("", "mx-note", wrap=True)
        self.button = Gtk.Button(css_classes=["pill"], valign=Gtk.Align.CENTER)
        self.button.connect("clicked", lambda *_a: self.action())
        self.append(box(self.icon, box(self.title, self.text, vertical=True, spacing=2, hexpand=True, valign=Gtk.Align.CENTER), self.button, spacing=16))
        self.bar = Gtk.ProgressBar(visible=False)
        self.append(self.bar)
        self.news = label("", wrap=True, selectable=True, visible=False)
        self.append(self.news)
        daily = Gtk.Switch(active=self.app.settings["check_updates"], valign=Gtk.Align.CENTER)
        daily.connect("notify::active", lambda w, _p: self.app.settings.put("check_updates", w.get_active()))
        self.append(Gtk.Separator())
        self.append(box(box(label(_("Проверять раз в день"), "mx-title"), label(_("Программа спрашивает только GitHub и ничего о вас не сообщает"), "mx-note", wrap=True),
                            vertical=True, spacing=1, hexpand=True), daily, spacing=16))
        self._offer() if self.release else self._show("object-select-symbolic", f"{_('У вас версия')} {VERSION}", self._last(), _("Проверить"), self.check)

    def _last(self):
        at = self.app.settings["checked_at"]
        return f"{_('Проверено')} {time.strftime('%d.%m.%Y, %H:%M', time.localtime(at))}" if at else _("Ещё не проверяли")

    def _show(self, icon, title, text, button, action, busy=False, main=False):
        self.icon.set_from_icon_name(icon)
        self.title.set_label(title)
        self.text.set_label(text)
        self.button.set_label(button)
        self.button.set_sensitive(not busy)
        (self.button.add_css_class if main else self.button.remove_css_class)("suggested-action")
        self.action = action

    def check(self):
        self._show("emblem-synchronizing-symbolic", _("Спрашиваю GitHub…"), "", _("Проверить"), self.check, True)

        def done(release, error):
            if not error or isinstance(error, LookupError):
                self.app.settings.put("checked_at", int(time.time()))
            if isinstance(error, LookupError):
                self._show("object-select-symbolic", f"{_('У вас версия')} {VERSION}", _("На GitHub пока нет ни одного выпуска"), _("Проверить"), self.check)
            elif error:
                self._show("network-error-symbolic", _("Не получилось проверить"), reason_of(error), _("Повторить"), self.check)
            elif release is None:
                self._show("object-select-symbolic", _("У вас самая новая версия"), self._last(), _("Проверить"), self.check)
            else:
                self.release = self.app.release = release
                self._offer()
        in_background(updates.check, done)

    def _offer(self):
        r = self.release
        ready = r.url and os.path.exists(updates.HELPER)
        self.news.set_label(r.notes)
        self.news.set_visible(bool(r.notes))
        size = f"{r.size / 1048576:.1f} {_('МБ')}" if r.size else ""
        self._show("software-update-available-symbolic", f"{_('Доступна версия')} {r.version}", " · ".join(x for x in (f"{_('у вас')} {VERSION}", size) if x),
                   _("Установить") if ready else _("Открыть страницу"), self.install if ready else lambda: go(self.window, r.page), main=True)

    def install(self):
        r = self.release
        self.bar.set_visible(True)
        self._show("folder-download-symbolic", _("Скачиваю…"), f"Mediaris {r.version}", _("Установить"), self.install, True)
        progress = lambda part: GLib.idle_add(lambda: self.bar.set_fraction(min(1, part)) and False)

        def work():
            path = updates.download(r, base.cache_path("update"), progress)
            GLib.idle_add(lambda: self._show("system-run-symbolic", _("Устанавливаю…"), _("Контрольная сумма сошлась. Система спросит пароль"), _("Установить"),
                                             self.install, True) and False)
            try:
                return subprocess.run(["pkexec", updates.HELPER, path, r.sha256], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=900)
            finally:
                os.unlink(path)

        def done(result, error):
            self.bar.set_visible(False)
            if not error and result.returncode == 0:
                self.release = self.app.release = None
                self.news.set_visible(False)
                return self._show("object-select-symbolic", _("Готово"), _("Откройте программу заново. Виджет в панели обновится после выхода из системы и нового входа"),
                                  _("Открыть заново"), self.app.open_again, main=True)
            if not error and result.returncode in (126, 127):  # пароль не ввели
                return self._offer()
            lines = [] if error else result.stdout.strip().splitlines()
            self._show("dialog-warning-symbolic", _("Не установлено"), reason_of(error) if error else lines[-1] if lines else str(result.returncode), _("Повторить"),
                       self.install)
        in_background(work, done)


def go(window, address):
    Gtk.UriLauncher(uri=address).launch(window, None, None)


class About(Adw.Dialog):
    def __init__(self, window, goal=""):
        super().__init__(title=_("О программе"), content_width=window.fitted(760, True), content_height=window.fitted(780))
        self.window, self.app = window, window.app
        body = box(vertical=True, spacing=16, margin_top=2)
        self.chart = Fortnight(self.app.db)
        self.updater = Updater(window)
        updating = card(_("Обновления"), self.updater)
        for part in (self._banner(), updating if goal == "update" else None, self._life(), updating if goal != "update" else None, self._help(), self._works(), self._reset(),
                     self._legal()):
            if part:
                body.append(part)
        view = Adw.ToolbarView(content=scrolled(clamp(body, 900, 22)))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.connect("map", lambda *_a: self.chart.appear())

    def _banner(self):
        grid = Gtk.Grid(css_classes=["mx-hero"], overflow=Gtk.Overflow.HIDDEN)
        sky = Sky(self.app)
        sky.min_h = 190
        sky.set_vexpand(True)
        grid.clock = sky
        grid.attach(sky, 0, 0, 1, 1)
        narrow = self.window.get_width() < 640
        buttons = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=10)
        buttons.append(pill("GitHub", lambda: go(self.window, REPO), "suggested-action", icon="web-browser-symbolic"))
        buttons.append(pill(_("Что нового"), self._news, icon="starred-symbolic"))
        words = box(box(label(NAME, "mx-hello"), label(VERSION, "mx-version", valign=Gtk.Align.CENTER), spacing=14),
                    label(_("Музыка, видео, телевидение, радио и домашние серверы в одной программе"), "mx-herotext", wrap=True),
                    label(f"{_('Автор')}: {AUTHOR}", "mx-herotext"),
                    buttons, vertical=True, spacing=6, hexpand=True, valign=Gtk.Align.CENTER)
        grid.attach(box(Gtk.Image(icon_name=APP_ID, pixel_size=64 if narrow else 112, valign=Gtk.Align.CENTER), words, spacing=14 if narrow else 26, margin_start=16 if narrow else 28, margin_end=24, margin_top=22, margin_bottom=22),
                    0, 0, 1, 1)
        return grid

    def _life(self):
        db = self.app.db
        whole, first = db.value("SELECT sum(seconds) FROM history") or 0, db.value("SELECT min(ts) FROM history")
        part = card(_("Ваши две недели"), note=_("Считается только на этом компьютере и никуда не отправляется"))
        if not whole:
            part.append(label(_("Включите что-нибудь, и здесь появятся столбики по дням."), wrap=True))
            return part
        part.append(self.chart)
        legend = Adw.WrapBox(child_spacing=18, line_spacing=6)
        for kind in KINDS:
            total = sum(d[kind] for d in self.chart.data)
            legend.append(box(Gtk.Image(icon_name="media-record-symbolic", pixel_size=11, css_classes=[f"mx-ink-{kind}"]), label(f"{names()[kind]} {span(total)}", "mx-note"), spacing=6))
        part.append(legend)
        facts = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2, max_children_per_line=4, column_spacing=10, row_spacing=10, margin_top=6)
        count = lambda sql: db.value(sql) or 0
        channels = count("SELECT count(*) FROM channels WHERE kind='live'")
        for value, words in ((span(whole), _("всего с программой")), (number(count("SELECT count(*) FROM tracks")), _("песен")),
                             (number(count("SELECT count(*) FROM videos")), _("видео")), (number(channels), _("каналов"))):
            facts.append(Gtk.FlowBoxChild(focusable=False, child=box(label(value, "mx-fact", xalign=.5), label(words, "mx-note", xalign=.5), vertical=True, spacing=0,
                                                                     classes=["mx-tile"])))
        part.append(facts)
        part.append(label(f"{_('Счёт идёт с')} {time.strftime('%d.%m.%Y', time.localtime(first))}", "mx-note"))
        return part

    def _help(self):
        w = self.window

        def later(call):
            self.close()
            GLib.timeout_add(220, lambda: call() and False)
        return card(_("Помощь и связь"), box(
            line("help-about-symbolic", _("Справка"), _("Каждый раздел с картинками, ответы на вопросы"), lambda: later(w.show_help)),
            line("preferences-desktop-keyboard-shortcuts-symbolic", _("Горячие клавиши"), _("Всё управление с клавиатуры"), lambda: later(w.show_keys)),
            line("dialog-warning-symbolic", _("Сообщить о проблеме"), _("Вы видите весь отчёт и отправляете его сами"), lambda: later(w.show_report)),
            line("web-browser-symbolic", _("Другие программы автора"), AUTHOR_URL.split("://")[1], lambda: go(w, AUTHOR_URL)), vertical=True, spacing=2))

    def _works(self):
        row = Adw.WrapBox(child_spacing=8, line_spacing=8)
        for name, address in (("GTK 4", "https://gtk.org"), ("libadwaita", "https://gnome.pages.gitlab.gnome.org/libadwaita/"), ("mpv", "https://mpv.io"),
                              ("FFmpeg", "https://ffmpeg.org"), ("Mutagen", "https://mutagen.readthedocs.io"), ("NumPy", "https://numpy.org"), ("Pillow", "https://python-pillow.org"),
                              ("Radio Browser", "https://www.radio-browser.info"), ("iptv-org", "https://github.com/iptv-org"), ("LRCLIB", "https://lrclib.net"), ("TMDB", "https://www.themoviedb.org")):
            b = Gtk.Button(label=name, css_classes=["mx-chip"])
            b.connect("clicked", lambda _b, a=address: go(self.window, a))
            row.append(b)
        return card(_("На чём работает"), row, note=_("Свободные программы и открытые каталоги. Щелчок откроет страницу проекта"))

    def _reset(self):
        b = Gtk.Button(label=_("Сбросить…"), css_classes=["pill", "destructive-action"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_a: self._ask())
        return card(_("Сброс"), box(label(_("Вид, звук, предпросмотр и остальные настройки станут как сразу после установки. Медиатека, каналы, серверы, любимое и история останутся."),
                                          wrap=True, hexpand=True), b, spacing=16))

    def _legal(self):
        words = label("", "mx-note", wrap=True, selectable=True)
        words.set_markup(f"© 2026 {AUTHOR}. <a href=\"https://www.gnu.org/licenses/gpl-3.0.html\">GPL-3.0</a>.\n\n" + GLib.markup_escape_text(base.plain(_(
            "Свободная программа без каких-либо гарантий. Каналов, фильмов и источников в ней нет: она показывает то, что подключили вы сами. Проект не связан с Plex, "
            "Jellyfin, Emby, Lampac, Navidrome, Canonical и GNOME; названия принадлежат их владельцам."))) + "\n\n" + GLib.markup_escape_text(_(
            "Описания фильмов, фотографии и рецензии - из каталога TMDB. "
            "Трейлеры показывает проигрыватель YouTube, и на них действуют условия YouTube. Проект не связан с TMDB, YouTube и Google.")) + " " + GLib.markup_escape_text(_("Трейлеры с VK Видео и Rutube показывают проигрыватели этих сайтов, действуют их условия. Проект с ними не связан."))
            + " " + GLib.markup_escape_text(_("Метки заставок и титров - из открытой базы TheIntroDB, субтитры - из OpenSubtitles.com. Проект с ними не связан."))
            + "\n\nThis product uses the TMDB API but is not endorsed or certified by TMDB.\nSpeech recognition: sherpa-onnx (Apache-2.0), GigaAM (MIT), NVIDIA Parakeet TDT 0.6B v3 (CC BY 4.0). Speech synthesis: Supertonic 3 by Supertone Inc. (BigScience OpenRAIL-M); Russian word stress from the eSpeak NG dictionary (GPL-3.0, a separate package).\n\n"
            + f"<a href=\"https://www.youtube.com/t/terms\">{_('Условия YouTube')}</a> · <a href=\"https://policies.google.com/privacy\">{_('Конфиденциальность Google')}</a>")
        return box(card(_("Ответственность"), consent.rows()), card(_("Лицензия"), words), vertical=True, spacing=18)

    def _ask(self):
        d = Adw.AlertDialog(heading=_("Сбросить настройки?"), body=_("Медиатека, каналы, серверы, любимое и история останутся."))
        d.add_response("no", _("Отмена"))
        d.add_response("yes", _("Сбросить"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_d, what):
            if what == "yes":
                reset(self.app)
                self.app.toast(_("Настройки сброшены"))
        d.connect("response", answer)
        d.present(self)

    def _news(self):
        show_news(self.window)


def reset(app):
    for name, value in json.loads(json.dumps(base.DEFAULTS)).items():
        if name not in KEEP:
            app.settings.put(name, value)


def changes():
    """CHANGELOG.md -> [(версия, [изменения])]."""
    for path in (os.path.join(base.SHARE, "CHANGELOG.md"), "/usr/share/mediaris/CHANGELOG.md"):
        try:
            with open(path) as f:
                text = f.read()
            break
        except OSError:
            text = ""
    out = []
    for row in text.splitlines():
        if row.startswith("## "):
            out.append((row[3:].strip(), []))
        elif row.startswith("- ") and out:
            out[-1][1].append(row[2:])
    return out


def show_news(window):
    column = box(vertical=True, spacing=16)
    for version, rows in changes():
        part = box(box(label(version, "mx-h2"), label(_("у вас сейчас"), "mx-tag", valign=Gtk.Align.CENTER, visible=version == VERSION), spacing=10), vertical=True, spacing=8,
                   classes=["mx-panel"])
        for text in rows:
            part.append(box(Gtk.Image(icon_name="media-record-symbolic", pixel_size=9, css_classes=["accent"], valign=Gtk.Align.START, margin_top=6), label(text, wrap=True, hexpand=True),
                            spacing=10))
        column.append(part)
    view = Adw.ToolbarView(content=scrolled(clamp(column, 700, 22)))
    view.add_top_bar(Adw.HeaderBar())
    Adw.Dialog(title=_("Что нового"), content_width=window.fitted(620, True), content_height=window.fitted(640), child=view).present(window)


def check_daily(app):
    """Тихая проверка раз в день, если её не выключили."""
    s = app.settings
    if not s["check_updates"] or time.time() - s["checked_at"] < DAY:
        return

    def done(release, error):
        if error and not isinstance(error, LookupError):
            return  # в следующий раз
        s.put("checked_at", int(time.time()))
        if release:
            app.release = release
            app.toast(f"{_('Вышла новая версия')} {release.version}", _("Посмотреть"), lambda: About(app.window, "update").present(app.window))
    in_background(updates.check, done)
