"""Раздел настроек «Код и лицензии»: чья это программа, из каких модулей она собрана и что с этим можно делать."""
import os
import subprocess
import threading

from gi.repository import Adw, GLib, Gtk

from . import AUTHOR, NAME, REPO, VERSION, base
from .base import _
from .ui import label, scrolled

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXTS = {"gpl": (os.path.join(HERE, "LICENSE"), "/usr/share/common-licenses/GPL-3"), "terms": (os.path.join(HERE, "ADDITIONAL-TERMS.txt"), "/usr/share/doc/mediaris/ADDITIONAL-TERMS.txt")}


def modules():
    """Пакет Ubuntu, название, что делает здесь, лицензия, сайт. Лицензии сверены с файлами copyright самих пакетов."""
    return [
        ("preferences-desktop-display-symbolic", _("Окна и язык программы"), _("На чём написана и чем нарисована"), [
            ("python3", "Python", _("Язык, на котором написана программа"), "PSF", "https://www.python.org"),
            ("libgtk-4-1", "GTK 4", _("Окна, кнопки, списки"), "LGPL-2.1+", "https://gtk.org"),
            ("libadwaita-1-0", "libadwaita", _("Оформление в стиле GNOME"), "LGPL-2.1+", "https://gnome.pages.gitlab.gnome.org/libadwaita/"),
            ("python3-gi", "PyGObject", _("Связывает Python и GTK"), "LGPL-2.1+", "https://pygobject.gnome.org")]),
        ("applications-multimedia-symbolic", _("Видео и звук"), _("Чем проигрывается и записывается"), [
            ("libmpv2", "mpv", _("Проигрывает фильмы, каналы, музыку и радио"), "GPL-2.0+", "https://mpv.io"),
            ("python3-mpv", "python-mpv", _("Связывает Python и mpv"), "GPL-2.0+ / LGPL-2.1+", "https://github.com/jaseg/python-mpv"),
            ("ffmpeg", "FFmpeg", _("Пишет передачи, готовит кадры и спектр"), "GPL-2.0+", "https://ffmpeg.org"),
            ("pipewire-bin", "PipeWire", _("Слушает звук для живых волн и микрофон"), "MIT", "https://pipewire.org")]),
        ("image-x-generic-symbolic", _("Подписи, картинки, числа"), _("Обложки, цвета, графики, QR-код"), [
            ("python3-mutagen", "Mutagen", _("Читает и правит подписи песен"), "GPL-2.0+", "https://mutagen.readthedocs.io"),
            ("python3-numpy", "NumPy", _("Считает спектр и кривую эквалайзера"), "BSD-3-Clause", "https://numpy.org"),
            ("python3-pil", "Pillow", _("Обрабатывает обложки"), "HPND", "https://python-pillow.org"),
            ("python3-qrcode", "python-qrcode", _("Рисует QR-код для телефона"), "BSD-3-Clause", "https://github.com/lincolnloop/python-qrcode")]),
        ("list-add-symbolic", _("Необязательные"), _("Без них программа работает, но чего-то в ней не будет"), [
            ("gir1.2-webkit-6.0", "WebKitGTK", _("Показывает трейлеры и окно Lampa") if base.lampa() else _("Показывает трейлеры"), "LGPL-2.1+ / BSD", "https://webkitgtk.org"),
            ("gir1.2-secret-1", "libsecret", _("Хранит пароли в связке ключей"), "LGPL-2.1+", "https://gitlab.gnome.org/GNOME/libsecret"),
            ("gir1.2-manette-0.2", "libmanette", _("Понимает геймпады"), "LGPL-2.1+", "https://gitlab.gnome.org/GNOME/libmanette"),
            ("espeak-ng-data", "eSpeak NG", _("Словарь русских ударений"), "GPL-3.0+", "https://github.com/espeak-ng/espeak-ng")])]


def extras():
    """Что скачивается только с согласия: название, что делает, лицензия, сайт."""
    return [("sherpa-onnx", _("Распознаёт и произносит речь прямо на компьютере"), "Apache-2.0", "https://github.com/k2-fsa/sherpa-onnx"),
            ("GigaAM", _("Понимает русскую речь"), "MIT", "https://github.com/salute-developers/GigaAM"),
            ("NVIDIA Parakeet TDT 0.6B v3", _("Понимает речь на других языках"), "CC BY 4.0", "https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3"),
            ("Supertonic 3, Supertone Inc.", _("Голос помощника"), "OpenRAIL-M", "https://huggingface.co/Supertone/supertonic-3")]


def places():
    """Чужие каталоги: что у них спрашивается."""
    return [("TMDB", _("Описания фильмов, фотографии и рецензии"), "https://www.themoviedb.org"),
            ("Radio Browser", _("Каталог радиостанций"), "https://www.radio-browser.info"),
            ("iptv-org", _("Логотипы каналов"), "https://github.com/iptv-org"),
            ("LRCLIB", _("Тексты песен"), "https://lrclib.net"),
            ("TheIntroDB", _("Где в сериале заставка и титры"), "https://theintrodb.org"),
            ("OpenSubtitles.com", _("Субтитры"), "https://www.opensubtitles.com"),
            ("Apple Podcasts", _("Поиск подкастов"), "https://podcasts.apple.com")]


def meanings():
    return [("GPL", _("Можно пользоваться, менять и раздавать. Кто раздаёт изменённую программу, обязан отдать и её код под той же лицензией.")),
            ("LGPL", _("То же самое, но только для самого модуля: программа вокруг него может быть любой.")),
            ("MIT, BSD, Apache, HPND, PSF", _("Можно почти всё. Нужно лишь сохранить имя автора и текст лицензии.")),
            ("CC BY", _("Можно использовать, если указать автора.")),
            ("OpenRAIL-M", _("Можно использовать, но не во вред людям: например, нельзя выдавать голос за живого человека."))]


def versions(names):
    """Какие версии стоят: спрашиваем саму систему."""
    try:
        text = subprocess.run(["dpkg-query", "-W", "-f", "${Package}\t${db:Status-Status}\t${Version}\n", *names], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=8).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = {}
    for line in text.splitlines():
        name, state, version = line.split("\t")
        if state == "installed":
            out[name] = version.split(":")[-1].split("+")[0].split("-")[0].split("~")[0]
    return out


def read(key):
    for path in TEXTS[key]:
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            continue
    return ""


class Paper(Adw.Dialog):
    """Полный текст лицензии: он всегда на английском, перевод силы не имеет."""
    __gtype_name__ = "MxPaper"

    def __init__(self, window, title, text):
        super().__init__(title=title, content_width=window.fitted(760, True), content_height=window.fitted(760))
        view = Adw.ToolbarView(content=scrolled(label(text, "mx-paper", wrap=True, selectable=True, xalign=0, margin_start=24, margin_end=24, margin_top=8, margin_bottom=24)))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)


def chip(text):
    return label(text, "mx-licence", valign=Gtk.Align.CENTER)


def page(window):
    """Группы для страницы настроек."""
    def link(title, text, address, tag=""):
        row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=GLib.markup_escape_text(text), activatable=True, tooltip_text=address)
        if tag:
            row.add_suffix(chip(tag))
        row.add_suffix(Gtk.Image(icon_name="adw-external-link-symbolic"))
        row.connect("activated", lambda *_a: Gtk.UriLauncher(uri=address).launch(window, None, None))
        return row

    def paper(title, text, key):
        row = Adw.ActionRow(title=title, subtitle=text, activatable=True)
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.connect("activated", lambda *_a: Paper(window, title, read(key)).present(window))
        return row

    def group(title, text, rows):
        g = Adw.PreferencesGroup(title=title, description=text or None)
        for r in rows:
            g.add(r)
        return g
    own = [paper(_("Лицензия GPL-3.0"), _("Программа свободная и бесплатная. Её можно изучать, менять и передавать другим. Изменённую версию раздают вместе с кодом и под той же лицензией"), "gpl"),
           paper(_("Условия автора"), _("При передаче нужно сохранить имя автора и ссылку на проект. Переделанную версию нельзя выдавать за оригинал"), "terms"),
           link(_("Исходный код"), _("Весь код открыт, скрытых частей нет"), REPO)]
    here = Adw.ActionRow(title=_("Код на этом компьютере"), subtitle=HERE, activatable=True, tooltip_text=_("Обычные текстовые файлы: их можно открыть и прочитать"))
    here.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
    here.connect("activated", lambda *_a: Gtk.FileLauncher.new(base_file(HERE)).launch(window, None, None))
    own.append(here)
    rows, waiting = [], {}
    for icon, title, text, parts in modules():
        fold = Adw.ExpanderRow(title=title, subtitle=text)
        fold.add_prefix(Gtk.Image(icon_name=icon))
        fold.add_suffix(label(str(len(parts)), "mx-tag", valign=Gtk.Align.CENTER))
        for package, name, what, licence, address in parts:
            row = link(name, what, address, licence)
            waiting[package] = (row, name)
            fold.add_row(row)
        rows.append(fold)

    def fill(have):
        for package, (row, name) in waiting.items():
            if have is not None:
                row.set_title(GLib.markup_escape_text(f"{name}  {have[package]}" if package in have else f"{name}  ({_('не установлен')})"))
        return False
    threading.Thread(target=lambda: GLib.idle_add(fill, versions(list(waiting))), daemon=True).start()
    return [group(f"{NAME} {VERSION}", f"© 2026 {AUTHOR}", own),
            group(_("Модули"), _("Готовые свободные программы, из которых собран Mediaris. Их пишут другие люди, ставятся они из хранилища Ubuntu. Справа - лицензия, щелчок открывает сайт."), rows),
            group(_("Скачивается только с вашего согласия"), _("Голос и распознавание речи. Без них программа работает как обычно."), [link(*x[:2], x[3], x[2]) for x in extras()]),
            group(_("Чужие сайты и каталоги"), _("Программа спрашивает их, когда вы пользуетесь этой функцией. Проект с ними не связан, действуют их правила."), [link(*x) for x in places()]),
            group(_("Что значат лицензии"), "", [Adw.ActionRow(title=n, subtitle=t, subtitle_lines=0) for n, t in meanings()])]


def base_file(path):
    from gi.repository import Gio
    return Gio.File.new_for_path(path)
