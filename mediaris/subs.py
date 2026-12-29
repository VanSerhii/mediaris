"""Субтитры из интернета: поиск и загрузка через открытую базу OpenSubtitles.com."""
import hashlib
import json
import os
import re
import struct
import urllib.parse

from gi.repository import Adw, Gio, GLib, Gtk

from . import VERSION, base, net
from .base import _, cache_path, plural, write_atomic
from .hub import ask
from .net import NetError
from .servers import number
from .ui import Chips, box, clear, label, pill, scrolled

HOST = "https://api.opensubtitles.com/api/v1"
SITE = "https://www.opensubtitles.com"
AGENT = f"Mediaris v{VERSION}"
APP_KEY = ""  # общий ключ программы, если автор его получит; ключ из настроек важнее
CODES = {"ru": "ru", "uk": "uk", "en": "en", "de": "de", "es": "es", "fr": "fr", "it": "it", "pl": "pl", "pt": "pt-pt,pt-br", "tr": "tr"}
THREE = {"rus": "ru", "ukr": "uk", "eng": "en", "pol": "pl", "deu": "de", "fra": "fr", "spa": "es", "ita": "it"}
session = {}  # вход действует, пока открыта программа: token, host


def secret_schema():
    import gi
    gi.require_version("Secret", "1")
    from gi.repository import Secret
    return Secret, Secret.Schema.new("io.github.VanSerhii.Mediaris", Secret.SchemaFlags.NONE, {"site": Secret.SchemaAttributeType.STRING})


def keep_password(text):
    """Пароль - только в хранилище паролей системы. Нет его - пароль живёт до закрытия программы."""
    session["password"] = text
    session.pop("token", None)
    try:
        Secret, schema = secret_schema()
        if text:
            Secret.password_store_sync(schema, {"site": "opensubtitles"}, Secret.COLLECTION_DEFAULT, "Mediaris: OpenSubtitles", text, None)
        else:
            Secret.password_clear_sync(schema, {"site": "opensubtitles"}, None)
        return True
    except (ImportError, ValueError, GLib.Error):
        return False


def password():
    if "password" not in session:
        try:
            Secret, schema = secret_schema()
            session["password"] = Secret.password_lookup_sync(schema, {"site": "opensubtitles"}, None) or ""
        except (ImportError, ValueError, GLib.Error):
            session["password"] = ""
    return session["password"]


def own_key(settings):
    return settings["subs_key"].strip() or APP_KEY


def call(settings, path, body=None, host=None, auth=False, **query):
    """Запрос к базе. Имена в адресе по алфавиту и строчными: иначе сервер отвечает переадресацией."""
    key = own_key(settings)
    if not key:
        raise NetError(_("Нужен ключ OpenSubtitles"))
    headers = {"Api-Key": key, "Accept": "application/json"}
    if auth and session.get("token"):
        headers["Authorization"] = "Bearer " + session["token"]
    if body is not None:
        headers["Content-Type"] = "application/json"
    url = (host or HOST) + path + ("?" + urllib.parse.urlencode(sorted((k, str(v).lower()) for k, v in query.items() if v not in ("", 0, None)), safe=",") if query else "")
    try:
        answer = json.loads(net.fetch(url, AGENT, 25, 8 << 20, headers, json.dumps(body).encode() if body is not None else None))
    except ValueError as error:
        raise NetError(_("Сервер прислал непонятный ответ")) from error
    except NetError as error:
        text = {401: _("OpenSubtitles не принял имя или пароль"), 403: _("OpenSubtitles не принял ключ"), 406: _("На сегодня загрузки кончились. С бесплатной учётной записью их больше"),
                429: _("Слишком много запросов подряд. Подождите немного")}.get(error.code)
        if not text:
            raise
        fresh = NetError(text)
        fresh.code = error.code
        raise fresh from error
    return answer if isinstance(answer, dict) else {}


def sign_in(settings):
    """Вход нужен только ради большего числа загрузок, без него всё тоже работает."""
    name = settings["subs_user"].strip()
    if session.get("token") or not name or not password():
        return
    answer = call(settings, "/login", {"username": name, "password": password()})
    session["token"] = answer.get("token") or ""
    host = str(answer.get("base_url") or "")
    session["host"] = f"https://{host}/api/v1" if re.fullmatch(r"[\w.-]+\.opensubtitles\.com", host) else HOST


def film_hash(path):
    """Отпечаток файла, по которому база узнаёт именно эту версию фильма."""
    try:
        size = os.path.getsize(path)
        if size < 131072:
            return ""
        total = size
        with open(path, "rb") as f:
            for spot in (0, size - 65536):
                f.seek(spot)
                total += sum(struct.unpack("<8192Q", f.read(65536)))
        return f"{total & 0xFFFFFFFFFFFFFFFF:016x}"
    except (OSError, struct.error):
        return ""


def facts(app, media):
    """Что известно о фильме: номера каталогов лучше названия."""
    item = media.extra.get("net") or {}
    out = {"title": media.title or "", "year": number(item.get("year")), "season": number(item.get("season")) if item.get("type") == "episode" else 0,
           "episode": number(item.get("episode")) if item.get("type") == "episode" else 0, "tmdb": "", "parent": "", "imdb": "", "path": ""}
    if item:
        lampac = item.get("kind") == "lampac"
        if item.get("type") == "episode":
            out["title"] = item.get("show") or out["title"]
            if lampac and str(item.get("showid") or "")[1:].isdigit():
                out["parent"] = str(item["showid"])[1:]
        else:
            out["tmdb"] = str(item["id"])[1:] if lampac and str(item["id"])[1:].isdigit() else str(item.get("tmdb") or "")
            out["imdb"] = re.sub(r"\D", "", str(item.get("imdb") or "")).lstrip("0")
    elif os.path.isfile(media.uri):
        row = app.db.one("SELECT * FROM videos WHERE path=?", media.uri)
        name, year, show, season, episode = base.film_name(media.uri)
        out |= {"title": show or (row.title if row else name), "year": year, "season": season, "episode": episode, "path": media.uri}
    return out


def search(settings, know, codes):
    """[{id, name, lang, count, sure, deaf, machine}] - самые подходящие первыми."""
    query = {"languages": ",".join(sorted(codes.split(",")))}
    if know["episode"]:
        query |= {"season_number": know["season"], "episode_number": know["episode"]}
    if know["parent"]:
        query["parent_tmdb_id"] = know["parent"]
    elif know["tmdb"] and not know["episode"]:
        query["tmdb_id"] = know["tmdb"]
    elif know["imdb"] and not know["episode"]:
        query["imdb_id"] = know["imdb"]
    else:
        query["query"] = know["title"]
        if know["year"] and not know["episode"]:
            query["year"] = know["year"]
    if know["path"]:
        query["moviehash"] = film_hash(know["path"])
    out = []
    for r in call(settings, "/subtitles", **query).get("data") or []:
        a = r.get("attributes") or {}
        file = next((f for f in a.get("files") or [] if f.get("file_id")), None)
        if file:
            out.append({"id": int(file["file_id"]), "name": a.get("release") or file.get("file_name") or know["title"], "lang": a.get("language") or "", "count": number(a.get("download_count")),
                        "sure": bool(a.get("moviehash_match")), "deaf": bool(a.get("hearing_impaired")), "machine": bool(a.get("machine_translated") or a.get("ai_translated"))})
    out.sort(key=lambda r: (not r["sure"], r["machine"], r["deaf"], -r["count"]))
    return out


def download(settings, row):
    """(путь к файлу, сколько загрузок осталось сегодня или None). Уже скачанное второй раз не берём."""
    path = cache_path("subs", f"{row['id']}.srt")
    if os.path.exists(path):
        return path, None
    sign_in(settings)
    answer = call(settings, "/download", {"file_id": row["id"], "sub_format": "srt"}, session.get("host") if session.get("token") else None, True)
    link = str(answer.get("link") or "")
    if not re.match(r"https://([\w-]+\.)*opensubtitles\.(com|org)/", link):
        raise NetError(answer.get("message") or _("Сервер прислал непонятный ответ"))
    data = net.fetch(link, AGENT, 25, 8 << 20)
    if b"-->" not in data:
        raise NetError(_("Вместо субтитров пришло что-то другое"))
    write_atomic(path, data)
    return path, answer.get("remaining")


# ---- какие субтитры выбраны для фильма ----------------------------------------------
def _book():
    try:
        with open(cache_path("subs", "book.json")) as f:
            book = json.load(f)
            return book if isinstance(book, dict) else {}
    except (OSError, ValueError):
        return {}


def ref_of(media):
    return media.ref if isinstance(media.ref, str) and media.ref else hashlib.sha1(media.uri.encode("utf-8", "surrogateescape")).hexdigest()


def remember(media, path):
    book = _book()
    book.pop(ref_of(media), None)
    book[ref_of(media)] = os.path.basename(path)
    write_atomic(cache_path("subs", "book.json"), json.dumps(dict(list(book.items())[-600:])))


def known(media):
    name = _book().get(ref_of(media))
    path = cache_path("subs", os.path.basename(name)) if name else ""
    return path if path and os.path.exists(path) else ""


# ---- окно поиска ------------------------------------------------------------------
def wanted(settings):
    """На каком языке искать сначала: язык субтитров из настроек, иначе язык программы."""
    return THREE.get(settings["sub_lang"]) or (base.language if base.language in CODES else "en")


class SubsDialog(Adw.Dialog):
    __gtype_name__ = "MxSubs"

    def __init__(self, app):
        w = app.window
        super().__init__(title=_("Субтитры из интернета"), content_width=w.fitted(640, True), content_height=w.fitted(620))
        self.app, self.s, self.media, self.turn = app, app.settings, app.player.current, 0
        self.body = box(vertical=True, spacing=14, margin_start=20, margin_end=20, margin_bottom=20, margin_top=4)
        view = Adw.ToolbarView(content=scrolled(self.body))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.know = facts(app, self.media)
        self.find() if own_key(self.s) else self.ask_key()

    def ask_key(self, problem=""):
        """Базе нужен ключ, его дают бесплатно. Один раз."""
        clear(self.body)
        words = label(_("Субтитры лежат в открытой базе OpenSubtitles.com. Она просит личный ключ: он бесплатный, получить его нужно один раз."), wrap=True)
        steps = label("1. " + _("Откройте сайт и создайте учётную запись.") + "\n2. " + _("В разделе API Consumers нажмите New Consumer и придумайте любое название.") + "\n3. " + _("Скопируйте ключ (API Key) и вставьте его сюда."), "mx-note", wrap=True)
        entry = Gtk.Entry(placeholder_text="API Key", hexpand=True, text=self.s["subs_key"], activates_default=False)

        def store(*_a):
            text = entry.get_text().strip()
            if text:
                self.s.put("subs_key", text)
                self.find()
        entry.connect("activate", store)
        site = pill(_("Открыть сайт"), lambda: Gio.AppInfo.launch_default_for_uri(SITE + "/consumers", None), icon="web-browser-symbolic")
        if problem:
            self.body.append(label(problem, "mx-title", "error", wrap=True))
        for part in (words, steps, entry, box(site, pill(_("Сохранить и искать"), store, "suggested-action"), spacing=10)):
            self.body.append(part)

    def find(self, code=""):
        code = code or wanted(self.s)
        clear(self.body)
        name = self.know["title"] + (f" · {self.know['season']}×{self.know['episode']:02}" if self.know["episode"] else f" · {self.know['year']}" if self.know["year"] else "")
        self.body.append(label(name, "mx-h2", wrap=True))
        chips = Chips([(c, base.LANGUAGES[c]) for c in sorted(CODES, key=lambda c: (c != wanted(self.s), c != "en"))], code, self.find)
        self.body.append(Gtk.ScrolledWindow(child=chips, vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL, propagate_natural_height=True))
        self.list = box(vertical=True, spacing=8)
        self.list.append(Adw.Spinner(width_request=36, height_request=36, margin_top=40, halign=Gtk.Align.CENTER))
        self.body.append(self.list)
        self.turn += 1
        turn = self.turn

        def show(rows):
            if turn != self.turn:
                return
            clear(self.list)
            if not rows:
                self.list.append(label(_("На этом языке субтитров нет. Попробуйте другой."), "mx-note", wrap=True, margin_top=20))
            for row in rows[:40]:
                self.list.append(self._row(row))

        def fail(error):
            if turn != self.turn:
                return
            if getattr(error, "code", 0) == 403:
                return self.ask_key(str(error))
            clear(self.list)
            self.list.append(label(str(error), "mx-note", wrap=True, margin_top=20))
        ask(self.app, lambda: search(self.s, self.know, CODES[code]), show, fail)

    def _row(self, row):
        marks = [t for t, on in ((_("Точно для этого файла"), row["sure"]), (_("С описанием звуков"), row["deaf"]), (_("Машинный перевод"), row["machine"])) if on]
        text = " · ".join([plural(row["count"], "загрузка", "загрузки", "загрузок")] + marks)
        key = Gtk.Button(css_classes=["mx-subrow"], child=box(label(row["name"], "mx-title", wrap=True, lines=2), label(text, "mx-note", wrap=True), vertical=True, spacing=3))
        key.connect("clicked", lambda *_a: self.take(row))
        return key

    def take(self, row):
        self.list.set_sensitive(False)

        def got(result):
            path, left = result
            p = self.app.player
            if p.current is self.media and p.add_subtitles(path, _("Из интернета")):
                remember(self.media, path)
                self.app.window.stage.say(_("Субтитры включены") + (f". {_('Загрузок осталось сегодня')}: {left}" if isinstance(left, int) else ""), 2.6)
            self.close()

        def fail(error):
            self.list.set_sensitive(True)
            self.app.toast(str(error))
        ask(self.app, lambda: download(self.s, row), got, fail)
