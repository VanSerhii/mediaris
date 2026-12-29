"""Подписи песен: название, исполнитель, альбом, год, жанр, обложка. Правятся в самих файлах, прежние можно вернуть."""
import io
import os
import shutil
import tempfile

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import scan
from .art import Cover
from .base import _, ext, plural
from .ui import box, label, pill

NAMES = ("title", "artist", "albumartist", "album", "genre", "year", "track", "disc")
EASY = {"year": "date", "track": "tracknumber", "disc": "discnumber"}
CAN = {"mp3", "flac", "ogg", "oga", "opus", "m4a", "m4b", "wv", "ape", "mpc"}  # у остальных форматов общих подписей нет


def _open(path, easy=True):
    import mutagen
    media = mutagen.File(path, easy=easy)
    if media is None:
        raise ValueError(_("Этот формат не хранит подписи"))
    if media.tags is None:
        media.add_tags()
    return media


def snapshot(path):
    """Все прежние подписи файла целиком, чтобы вернуть как было."""
    with open(path, "rb") as f:
        return f.read() if os.path.getsize(path) < 400 << 20 else None


def _picture(path, data):
    """Вложить обложку. data пусто - убрать."""
    kind = ext(path)
    media = _open(path, False)
    if data:
        from PIL import Image
        image = Image.open(io.BytesIO(data))
        if max(image.size) > 1400 or image.format not in ("JPEG", "PNG"):
            image = image.convert("RGB")
            image.thumbnail((1400, 1400))
            out = io.BytesIO()
            image.save(out, "JPEG", quality=92)
            data = out.getvalue()
        mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
        size = image.size
    if kind == "mp3":
        from mutagen.id3 import APIC
        media.tags.delall("APIC")
        if data:
            media.tags.add(APIC(encoding=3, mime=mime, type=3, desc="", data=data))
    elif kind in ("m4a", "m4b"):
        from mutagen.mp4 import MP4Cover
        media.tags.pop("covr", None)
        if data:
            media.tags["covr"] = [MP4Cover(data, MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG)]
    elif kind in ("flac", "ogg", "oga", "opus"):
        from mutagen.flac import Picture
        pic = Picture()
        if data:
            pic.type, pic.mime, pic.data, pic.width, pic.height, pic.depth = 3, mime, data, *size, 24
        if kind == "flac":
            media.clear_pictures()
            if data:
                media.add_picture(pic)
        else:
            import base64
            if "metadata_block_picture" in media:
                del media["metadata_block_picture"]
            if data:
                media["metadata_block_picture"] = [base64.b64encode(pic.write()).decode()]
    else:
        return False
    media.save()
    return True


def write(path, changes, cover=None):
    """Меняет подписи в копии и ставит её на место файла: сбой посередине ничего не испортит. cover: байты, b'' - убрать, None - не трогать."""
    if not os.access(path, os.W_OK) or not os.access(os.path.dirname(path), os.W_OK):
        raise OSError(_("Нет права менять этот файл"))
    info = os.stat(path)
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".mediaris-", suffix=os.path.splitext(path)[1])
    os.close(fd)
    try:
        shutil.copy2(path, temp)
        if changes:
            media = _open(temp)
            for name, value in changes.items():
                key, value = EASY.get(name, name), str(value).strip()
                old = scan._first(media.tags, key) if name in ("track", "disc") else ""
                if name in ("track", "disc") and "/" in old and value and value != "0":
                    value = f"{value}/{old.split('/')[1]}"  # «3 из 12»: сколько всего, оставляем
                if value and value != "0":
                    media[key] = value
                elif key in media:
                    del media[key]
            media.save()
        if cover is not None:
            _picture(temp, cover)
        with open(temp, "rb") as f:
            os.fsync(f.fileno())
        try:
            os.chown(temp, info.st_uid, info.st_gid)
        except OSError:
            pass
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def renew(db, paths):
    """Перечитать файлы в базу. Счётчики, сердечки и плейлисты остаются."""
    memo = {}
    for path in paths:
        row = scan.read_track(path, os.stat(path), memo)
        sets = ",".join(f"{n}=?" for n in row if n != "path")
        db.run(f"UPDATE tracks SET {sets} WHERE path=?", *[v for n, v in row.items() if n != "path"], path)


class Tags(Adw.PreferencesDialog):
    """Одна песня или сразу много: пустое поле с подсказкой «разное» не меняется."""
    __gtype_name__ = "MxTags"

    def __init__(self, app, rows):
        super().__init__(title=_("Подписи"), content_width=app.window.fitted(560, True), content_height=app.window.fitted(720))
        self.app, self.rows, self.image, self.wait = app, [app.db.track(r["path"]) or r for r in rows], None, False
        many = len(rows) > 1
        page = Adw.PreferencesPage()
        face = Adw.PreferencesGroup()
        covers = {r["cover"] for r in self.rows}
        self.cover = Cover(app.images, 150, radius=14, halign=Gtk.Align.CENTER)
        self.cover.show_image(self.rows[0]["cover"] if len(covers) == 1 else "", self.rows[0]["album"] or self.rows[0]["title"])
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", lambda _t, files, _x, _y: self._load(files.get_files()[0].get_path()) or True)
        self.cover.add_controller(drop)
        note = label(f"{plural(len(rows), 'песня', 'песни', 'песен')}" if many else os.path.basename(self.rows[0]["path"]), "mx-note", xalign=.5, cut=True)
        buttons = box(pill(_("Другая обложка…"), self._pick, icon="folder-open-symbolic"), pill(_("Убрать"), lambda: self._set(b"")), spacing=8, halign=Gtk.Align.CENTER)
        face.add(box(self.cover, note, buttons, vertical=True, spacing=10))
        words = Adw.PreferencesGroup(description=_("Поля со словом «разное» останутся у каждой песни своими, если их не трогать") if many else "")
        self.fields, self.old = {}, {}
        for name, title in (("title", _("Название")), ("artist", _("Исполнитель")), ("albumartist", _("Исполнитель альбома")), ("album", _("Альбом")), ("genre", _("Жанр")), ("year", _("Год")),
                            ("track", _("Номер песни")), ("disc", _("Диск"))):
            if many and name in ("title", "track"):
                continue
            values = {str(r[name] or "") if r[name] != 0 else "" for r in self.rows}
            one = values.pop() if len(values) == 1 else None
            row = Adw.EntryRow(title=title + ("" if one is not None else f" ({_('разное')})"), text=one or "")
            if name in ("year", "track", "disc"):
                row.set_input_purpose(Gtk.InputPurpose.DIGITS)
            self.fields[name], self.old[name] = row, one or ""
            words.add(row)
        go = Adw.PreferencesGroup(description=_("Меняются сами файлы. Прежние подписи можно вернуть сразу после сохранения"))
        self.go = Adw.ButtonRow(title=_("Сохранить"))
        self.go.add_css_class("suggested-action")  # свои классы строки не затираем
        self.go.connect("activated", lambda *_a: self.save())
        go.add(self.go)
        for g in (face, words, go):
            page.add(g)
        self.add(page)

    def _pick(self):
        chooser, kind = Gtk.FileDialog(title=_("Обложка")), Gtk.FileFilter(name=_("Картинки"))
        for suffix in ("jpg", "jpeg", "png", "webp"):
            kind.add_suffix(suffix)
        store = Gio.ListStore(item_type=Gtk.FileFilter)
        store.append(kind)
        chooser.set_filters(store)

        def done(d, result):
            try:
                self._load(d.open_finish(result).get_path())
            except GLib.Error:
                pass
        chooser.open(self.app.window, None, done)

    def _load(self, path):
        try:
            if os.path.getsize(path) > 30 << 20:
                raise ValueError
            with open(path, "rb") as f:
                data = f.read()
            from PIL import Image
            Image.open(io.BytesIO(data)).verify()
        except Exception:
            return self.add_toast(Adw.Toast(title=_("Это не картинка")))
        self._set(data, path)

    def _set(self, data, path=""):
        self.image = data
        self.cover.show_image(path, self.rows[0]["album"] or self.rows[0]["title"])

    def save(self):
        changes = {n: r.get_text().strip() for n, r in self.fields.items() if r.get_text().strip() != self.old[n]}
        for name in ("year", "track", "disc"):
            if changes.get(name) and not changes[name].isdigit():
                return self.add_toast(Adw.Toast(title=f"{self.fields[name].get_title()}: {_('нужно число')}"))
        if not changes and self.image is None:
            return self.close()
        app, paths, image = self.app, [r["path"] for r in self.rows], self.image
        self.go.set_sensitive(False)
        total = sum(os.path.getsize(p) for p in paths if os.path.exists(p))

        def work():
            before, wrong = {}, []
            for path in paths:
                try:
                    if ext(path) not in CAN:
                        raise ValueError(_("Этот формат не хранит подписи"))
                    old = snapshot(path) if total < 200 << 20 else None
                    write(path, changes, image)
                    before[path] = old
                except Exception as error:
                    wrong.append(f"{os.path.basename(path)}: {getattr(error, 'strerror', None) or error}")
            return before, wrong

        def done(result):
            before, wrong = result
            if before:
                renew(app.db, before)
                app.window.refresh_page()
            if not before:
                self.go.set_sensitive(True)
                return self.add_toast(Adw.Toast(title=GLib.markup_escape_text(wrong[0]), timeout=8))
            self.close()
            text = f"{_('Подписи сохранены')}: {len(before)}" + (f". {_('Не вышло')}: {len(wrong)}" if wrong else "")
            full = all(v is not None for v in before.values())
            app.toast(text, _("Вернуть") if full else "", (lambda: bring_back(app, before)) if full else None)
        app.background(work, done)


def bring_back(app, before):
    def work():
        for path, data in before.items():
            info = os.stat(path)
            fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".mediaris-")
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(temp, info.st_mode & 0o777)
            os.replace(temp, path)

    def done(_n):
        renew(app.db, before)
        app.window.refresh_page()
        app.toast(_("Прежние подписи на месте"))
    app.background(work, done)
