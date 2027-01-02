"""Папки, настройки, перевод и мелкие функции без GTK."""
import glob
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or f"{HOME}/.config", "mediaris")
DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or f"{HOME}/.local/share", "mediaris")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or f"{HOME}/.cache", "mediaris")
SHARE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_AGENT = "Mediaris/1.02"

AUDIO = set("mp3 flac ogg oga opus m4a m4b aac wav wma ape wv aiff aif alac mka dsf dff mpc tta ac3 dts".split())
VIDEO = set("mkv mp4 avi mov webm m4v ts m2ts mts wmv flv mpg mpeg vob ogv 3gp divx rmvb asf mxf".split())
SUBS = set("srt ass ssa vtt sub sup idx".split())
LISTS = {"m3u", "m3u8"}

DEFAULTS = {
    "language": "", "scheme": "system", "scheme_sun": True, "scheme_day": "07:00", "scheme_night": "20:00", "nav_order": [], "nav_hidden": [], "met": 0,
    "sync_kind": "", "sync_url": "", "sync_user": "", "sync_token": "", "sync_state": {}, "rec_song": True, "voice_words": {}, "kids_on": False, "kids_minutes": 0, "kids_until": "", "kids_spent": {}, "kids_extra": {}, "pin": "", "fade": 0, "fade_album": True, "book_dirs": [], "book_speed": 1.0, "book_sort": "last", "book_back": True, "palette": "live", "ambient": True, "visual": "ring",
    "music_dirs": [], "video_dirs": [], "dirs_ready": False, "volume": 100.0, "volume_system": False, "muted": False,
    "repeat": "off", "shuffle": False, "eq_on": False, "eq_preset": "flat", "eq": [0.0] * 10,
    "eq_user": {}, "night": False, "voice": False, "level_tv": False, "gain": "track",
    "hwdec": True, "deinterlace": True, "sub_size": 42, "sub_lang": "", "audio_lang": "",
    "resume": True, "autonext": True, "background": True, "tv_hours": 12, "tv_buffer": 256,
    "tv_group": "", "lyrics_online": False, "record_dir": "", "sort_albums": "artist",
    "sort_videos": "added", "last_page": "home", "width": 1280, "height": 820, "maximized": False,
    "radio_country": "", "offload": False, "notify": True, "wide_color": True, "last_channel": 0,
    "tv_logos": True, "home_motion": True, "rec_before": 1, "rec_after": 3, "widget_place": "right", "widget_opacity": 92, "widget_bars": True,
    "widget_title": True, "ui_scale": 1.0, "player_scale": 1.0, "preview_tv": True, "preview_video": True, "preview_sound": False, "preview_delay": 600, "preview_single": [],
    "client_id": "", "net_quality": 0, "net_on": True, "net_search": True, "lampac_on": False, "lampac_quality": 0, "lampac_auto": True, "lampac_scout": True, "torrent_ok": False, "lampac_torrents": False, "lampac_first": "vkmovie", "hero_from": ["film", "vk", "rutube"], "lampac_hidden": ["aladin"], "later_tell": True, "subs_key": "", "subs_user": "", "skip_net": True, "couch": False, "couch_start": False, "phone": False, "phone_key": "", "phone_port": 8765, "hall_theme": "app", "hall_hero": "big", "hall_cards": 150, "hall_names": True, "hall_digits": True, "hall_round": 12, "hall_order": [], "hall_hidden": [], "hall_rows": [], "hall_tiles": ["*"], "speech_on": True,
    "catalog_key": "", "side_mode": "full", "side_last": "full", "side_color": "window", "side_clear": 65, "side_own": "#5b2a86", "open_music": "compact", "open_video": "compact",
    "saver_off": [], "saver_change": 60, "saver_auto": 0, "saver_title": "start", "saver_tones": "cover",
    "thrift": "auto", "osc": "float", "osc_spot": [0.5, 1], "mini_video": 0, "mini_audio": [],
    "audio_device": "auto", "audio_channels": "auto-safe", "pass_on": False, "pass_codecs": ["auto"], "airplay": False, "lampa_books": True, "side_lampa": False, "server_poster": True, "trailers": True, "trailer_sound": False, "client_player": "app", "film_player": "app", "voice_answer": "voice", "voice_id": 7, "voice_loud": 100, "voice_on": True, "pod_country": "", "pod_apple": True, "pod_fyyd": False, "pod_hours": 3, "pod_bell": True, "pod_auto": 0, "pod_erase": True, "pod_speed": 1.0, "pod_back": 15, "pod_ahead": 30, "pod_next": True, "pod_even": True, "pod_on": True, "voice_keep": False, "home_find": True, "brain": "off", "brain_url": "", "brain_model": "", "taste_like": [], "taste_ban": [], "taste_on": True, "advised": {}, "epg_days": [7, 8], "images_limit": 500, "lampa_window": True, "terms": 0, "client_zoom": 1.0, "client_width": 1280, "client_height": 800, "client_max": False, "scale_base": 0, "player_base": 1.0, "check_updates": True, "checked_at": 0, "home_order": [], "home_hidden": [], "archive_modes": {},
}


SECTIONS = ("home", "music", "video", "tv", "radio", "podcasts", "books", "net", "lampa")
SWITCHES = {"podcasts": "pod_on", "net": "net_on", "lampa": "side_lampa"}  # у этих разделов свои выключатели


def sections(settings):
    """Разделы боковой панели в том порядке, который выбрал человек."""
    saved = [n for n in settings["nav_order"] if n in SECTIONS and n != "home"]
    order = saved + [n for n in SECTIONS[1:] if n not in saved]
    if saved:  # новый раздел встаёт рядом с теми, с кем стоял бы обычно
        order = saved[:]
        for i, name in enumerate(SECTIONS[1:]):
            if name not in order:
                before = next((x for x in reversed(SECTIONS[1:i + 1]) if x in order), None)
                order.insert(order.index(before) + 1 if before else 0, name)
    return ["home", *(n for n in order if n != "lampa" or lampa())]


def shows(settings, name):
    """Виден ли раздел."""
    return bool(settings[SWITCHES[name]]) if name in SWITCHES else name not in settings["nav_hidden"]


def show_section(settings, name, on):
    if name in SWITCHES:
        settings.put(SWITCHES[name], on)
        if name == "lampa" and on:
            settings.put("lampac_on", True)
    else:
        settings.put("nav_hidden", [n for n in settings["nav_hidden"] if n != name] + ([] if on else [name]))


def ext(path):
    return os.path.splitext(path.split("?")[0])[1][1:].lower()


def fold(*words):
    """Текст для поиска: без регистра и разницы ё/е. SQLite сам кириллицу не приводит."""
    return " ".join(str(w) for w in words if w).casefold().replace("ё", "е")


def key(text):
    return hashlib.sha1(str(text).encode("utf-8", "surrogateescape")).hexdigest()[:20]


def initials(name):
    words = [w for w in re.findall(r"\w+", name) if not re.fullmatch(r"(?i)u?hd|fhd|4k|sd|orig|tv|тв", w)] or re.findall(r"\w+", name)
    if len(words) == 1:
        return words[0][:2 if not words[0].isdigit() else 3].upper()
    return "".join(w if w.isdigit() and len(w) < 3 else w[0] for w in words[:2]).upper()


def cache_path(kind, name=""):
    folder = os.path.join(CACHE, kind)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return os.path.join(folder, name) if name else folder


def write_atomic(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())
        os.replace(temp, path)
    except BaseException:
        os.unlink(temp)
        raise


def sweep():
    """Раздела «Кинотеатры» больше нет: убираем его значки из меню приложений, картинки и сохранённые входы на сайты."""
    apps = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "applications")
    for path in glob.glob(os.path.join(glob.escape(apps), "io.github.VanSerhii.Mediaris.cinema-*.desktop")):
        try:
            os.remove(path)
        except OSError:
            pass
    for path in (os.path.join(DATA, "theater"), os.path.join(CACHE, "cinema")):
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)


class Settings(dict):
    def __init__(self, path=None):
        super().__init__(json.loads(json.dumps(DEFAULTS)))
        self.path = path or os.path.join(CONFIG, "settings.json")
        self.watchers = []
        try:
            with open(self.path) as f:
                saved = json.load(f)
            for name, value in saved.items():
                if name in DEFAULTS and (type(value) is type(DEFAULTS[name])
                                         or isinstance(DEFAULTS[name], float) and isinstance(value, int)):
                    self[name] = value
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as error:
            print("settings:", error, file=sys.stderr)
        else:
            self._rebase()
            if "volume_system" not in saved and saved.get("volume_common", True):  # до 1.02 полоса двигала громкость Ubuntu: своя начинается со 100 %, на слух всё как было
                self["volume"], self["muted"] = max(100.0, self["volume"]), False
            if not self["torrent_ok"]:  # торренты работают только у тех, кто прочитал, за что отвечает
                self["lampac_torrents"] = False
        self["scale_base"] = 85
        if len(self["eq"]) != 10:
            self["eq"] = [0.0] * 10

    def _rebase(self):
        """Прежние 85 % теперь называются 100 %: у тех, кто менял размер, на экране ничего не сдвинется."""
        if self["scale_base"]:
            return
        if self["ui_scale"] != 1.0:
            self["ui_scale"] = round(self["ui_scale"] / .85, 2)
        if self["player_scale"] == .85:
            self["player_base"], self["player_scale"] = .85, 1.0

    def put(self, name, value):
        if self.get(name) == value:
            return
        self[name] = value
        self.save()
        for watcher in list(self.watchers):
            watcher(name, value)

    def save(self):
        try:
            write_atomic(self.path, json.dumps(self, ensure_ascii=False, indent=1))
        except OSError as error:
            print("settings:", error, file=sys.stderr)


# ---- язык ------------------------------------------------------------------

_table = {}
LANGUAGES = {"ru": "Русский", "uk": "Українська", "en": "English", "de": "Deutsch", "es": "Español", "fr": "Français", "it": "Italiano",
             "pl": "Polski", "pt": "Português", "tr": "Türkçe"}
CATALOGUE = {"ru": "ru-RU", "uk": "uk-UA", "de": "de-DE", "es": "es-ES", "fr": "fr-FR", "it": "it-IT", "pl": "pl-PL", "pt": "pt-BR", "tr": "tr-TR"}  # каталог фильмов
language = "ru"


def lampa():
    """Lampa и Lampac рассчитаны на русский и украинский: на других языках программы их нигде не видно, а подключённое ждёт в памяти."""
    return language in ("ru", "uk")


def plain(text):
    """Перечень серверов без Lampac там, где его нет."""
    return text if lampa() else text.replace("Lampac, ", "")


def set_language(code=""):
    global _table, language
    by_hand = code in LANGUAGES
    if code not in LANGUAGES:
        code = ""
        for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
            for part in os.environ.get(name, "").split(":"):
                part = part[:2].lower()
                if part in LANGUAGES:
                    code = part
                    break
                if part in ("be", "kk"):  # ближе русский, пока нет своего перевода
                    code = "ru"
                    break
            if code or os.environ.get(name):
                break
    language = code or "en"
    _table = {}
    if by_hand:  # надписи самой GTK - на том же языке
        os.environ["LANGUAGE"] = language
    if language != "ru":
        from .lang_en import TABLE
        _table = TABLE
    if language not in ("ru", "en"):  # чего нет в переводе, то по-английски
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lang", language + ".json")) as f:
            _table = {**TABLE, **json.load(f)}


def _(text):
    return _table.get(text, text)


def plural(n, one, few, many):
    """Русские формы числа; в переводе ключи - те же слова, обычно с двумя разными формами."""
    n10, n100 = abs(n) % 10, abs(n) % 100
    some = 2 <= n10 <= 4 and not 12 <= n100 <= 14
    if language in ("ru", "uk"):
        word = one if n10 == 1 and n100 != 11 else few if some else many
    elif language == "pl":
        word = one if n == 1 else few if some else many
    elif language == "tr":  # формы числа нет
        word = many
    else:
        word = one if n == 1 or n == 0 and language in ("fr", "pt") else many
    return f"{number(n)} {_(word)}"


def long_date(day, months, week):
    """«пятница, 25 декабря» по правилам языка; названия уже переведены."""
    week, month = week[day.weekday()], months[day.month - 1]
    if language == "tr":
        return f"{day.day} {month} {week}".replace("i", "İ").replace("ı", "I").upper()
    middle = {"de": ". ", "es": " de ", "pt": " de "}.get(language, " ")
    return f"{week}, {day.day}{middle}{month}".upper()


def number(n):
    return f"{n:,}".replace(",", "\u202f") if abs(n) >= 10000 else str(n)


def clock(seconds):
    seconds = max(0, int(seconds or 0))
    h, m, s = seconds // 3600, seconds // 60 % 60, seconds % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def span(seconds):
    minutes = int(round((seconds or 0) / 60))
    if (seconds or 0) < 60:
        return f"{int(seconds or 0)} " + _("с")
    if minutes < 60:
        return f"{minutes} " + _("мин")
    h, m = divmod(minutes, 60)
    return f"{h} " + _("ч") + (f" {m} " + _("мин") if m else "")


def hhmm(stamp):
    return time.strftime("%H:%M", time.localtime(stamp))


# ---- названия видеофайлов --------------------------------------------------

_JUNK = re.compile(
    r"\b(2160p|1440p|1080[pi]|720p|576p|480p|4k|uhd|hdr10?\+?|dv|web[- ]?dl(rip)?|web[- ]?rip|webrip|web|bd[- ]?rip|"
    r"bdremux|remux|blu[- ]?ray|brrip|dvd[- ]?rip|dvd|hd[- ]?rip|hdtv(rip)?|sat[- ]?rip|tv[- ]?rip|x26[45]|h ?26[45]|"
    r"hevc|avc|av1|xvid|divx|aac|ac3|e-?ac3|dts|ddp?5 ?1|10 ?bit|multi|dub|proper|repack|extended|unrated|"
    r"rus|eng|ukr|lostfilm|amzn|nf|ita|fra|ger)\b", re.I)
_EPISODE = re.compile(r"\bs(\d{1,2})[ ._-]*e(\d{1,3})\b|\b(\d{1,2})x(\d{2,3})\b|"
                      r"\bсезон[ ._-]*(\d{1,2}).{0,4}сери[яи][ ._-]*(\d{1,3})", re.I)


def film_name(path):
    """Имя файла -> (название, год, сериал, сезон, серия)."""
    stem = os.path.splitext(os.path.basename(path))[0]
    text = re.sub(r"[._]+", " ", stem)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    year = season = episode = 0
    found = _EPISODE.search(text)
    if found:
        a = [g for g in found.groups() if g]
        season, episode = int(a[0]), int(a[1])
        show = text[:found.start()].strip(" -–([")
        rest = text[found.end():]
        cut = _JUNK.search(rest)
        rest = (rest[:cut.start()] if cut else rest).strip(" -–()[]")
        if not show:
            show = os.path.basename(os.path.dirname(path))
            if re.match(r"(?i)(season|сезон|s\d)", show):
                show = os.path.basename(os.path.dirname(os.path.dirname(path)))
        show = re.sub(r"\s*\(?(19|20)\d\d\)?$", "", re.sub(r"[._]+", " ", show)).strip()
        return rest or f"{_('Серия')} {episode}", 0, show, season, episode
    years = [m for m in re.finditer(r"\b(19[2-9]\d|20[0-4]\d)\b", text) if m.start() > 0]
    cut = len(text)
    if years:
        year, cut = int(years[-1][0]), years[-1].start()
    junk = _JUNK.search(text)
    if junk and junk.start() > 0:
        cut = min(cut, junk.start())
    title = re.sub(r"\s+", " ", text[:cut]).strip(" -–([") or stem
    return title, year, "", 0, 0


def hide_secrets(text):
    """Убирает из адресов и путей всё личное: для отчёта о проблеме и журнала."""
    text = re.sub(r"(?i)(\w+://)[^\s'\"<>]+", lambda m: m[1] + "…", str(text))
    text = re.sub(r"(?i)\b(username|password|user|pass|token|key|mac)=[^&\s]+", r"\1=…", text)
    return text.replace(HOME, "~")


_crash = {"file": None}  # файл должен оставаться открытым


def watch_crash():
    """Если программа упадёт, рядом останется место падения: оно попадёт в отчёт о проблеме."""
    import faulthandler
    path, last = cache_path("crash", "now.txt"), cache_path("crash", "last.txt")
    try:
        if os.path.exists(path) and os.path.getsize(path):
            os.replace(path, last)
        _crash["file"] = open(path, "w")
        faulthandler.enable(_crash["file"])
    except (OSError, ValueError):
        pass


def last_crash():
    """Место последнего падения, если оно было за последнюю неделю."""
    path = cache_path("crash", "last.txt")
    try:
        if time.time() - os.path.getmtime(path) > 7 * 86400:
            return []
        with open(path, errors="replace") as f:
            rows = [r.rstrip().replace(HOME, "~") for r in f if r.strip() and not r.startswith("Extension modules")]
        return [time.strftime("%d.%m.%Y %H:%M", time.localtime(os.path.getmtime(path)))] + rows[:46]
    except OSError:
        return []
