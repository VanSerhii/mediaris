"""Свой сервер Lampac: каталог, источники, озвучки. Адресов и источников в программе нет - только то, что отдаёт сервер владельца.

Подключается по домашнему адресу или по ссылке вида http://сервер:9118/online/js/КЛЮЧ. Всё здесь ходит в сеть: только из фона."""
import html
import json
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from . import base, net
from .base import _
from .net import NetError
from .servers import Server, number

PORT = 9118
LISTS = {  # раздел: (название, вид, фильтр каталога)
    "movies": ("Фильмы", "movie", {"without_genres": "16"}), "shows": ("Сериалы", "tv", {"without_genres": "16,10767,10763"}),
    "cartoons": ("Мультфильмы", "movie", {"with_genres": "16"}), "anime": ("Аниме", "tv", {"with_genres": "16", "with_original_language": "ja"})}
GENRES = {  # жанр: (название, номер у фильмов, номер у сериалов; 0 - такого раздела нет)
    "action": ("Боевики", 28, 10759), "comedy": ("Комедии", 35, 35), "scifi": ("Фантастика", 878, 10765), "thriller": ("Триллеры", 53, 0),
    "crime": ("Криминал", 80, 80), "drama": ("Драмы", 18, 18), "horror": ("Ужасы", 27, 0), "adventure": ("Приключения", 12, 0), "fantasy": ("Фэнтези", 14, 0),
    "detective": ("Детективы", 9648, 9648), "family": ("Семейные", 10751, 10751), "romance": ("Мелодрамы", 10749, 0), "war": ("Военные", 10752, 10768), "history": ("Исторические", 36, 0), "docs": ("Документальные", 99, 99)}
COUNTRIES = {  # страна: (название раздела, коды в каталоге, он же для сериалов)
    "RU": ("Русские фильмы", "RU", "Русские сериалы"), "UA": ("Украинские фильмы", "UA", "Украинские сериалы"), "SU": ("Советские фильмы", "SU", "Советские сериалы"), "PL": ("Польские фильмы", "PL", "Польские сериалы"), "US": ("Американские фильмы", "US", "Американские сериалы"),
    "GB": ("Британские фильмы", "GB", "Британские сериалы"), "FR": ("Французские фильмы", "FR", "Французские сериалы"), "DE": ("Немецкие фильмы", "DE", "Немецкие сериалы"), "IT": ("Итальянские фильмы", "IT", "Итальянские сериалы"), "ES": ("Испанские фильмы", "ES", "Испанские сериалы"),
    "TR": ("Турецкие фильмы", "TR", "Турецкие сериалы"), "KR": ("Корейские фильмы", "KR", "Корейские сериалы"), "IN": ("Индийские фильмы", "IN", "Индийские сериалы"), "KZ": ("Казахские фильмы", "KZ", "Казахские сериалы"), "GE": ("Грузинские фильмы", "GE", "Грузинские сериалы"),
    "NORTH": ("Скандинавские фильмы", "SE|DK|NO|FI|IS", "Скандинавские сериалы")}
STRANGE = re.compile(r"[\u0590-\u0dff\u0e00-\u0fff\u1000-\u109f\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")  # письмо, которого нет ни в одном языке программы
JOBS = {"Director": "Режиссёр", "Producer": "Продюсер", "Executive Producer": "Продюсер", "Writer": "Сценарий", "Screenplay": "Сценарий", "Story": "Сценарий", "Original Music Composer": "Композитор", "Creator": "Создатели"}
HEIGHTS = (2160, 1440, 1080, 720, 480, 360)


def split_link(text):
    """Ссылка на сервер -> (адрес, ключ). Понимает адрес, ссылку на плагин и ссылку с ключом."""
    text = text.strip()
    if "://" not in text:
        text = "http://" + text
    parts = urllib.parse.urlsplit(text)
    query = dict(urllib.parse.parse_qsl(parts.query))
    key = next((query[k] for k in ("token", "account_email", "uid", "box_mac") if query.get(k)), "")
    path = parts.path
    found = re.search(r"/(?:online|on|sisi|sync|tmdbproxy|dlna|ts|backup|timecode|bookmark|catalog)/(?:js|h)/([^/]+)/?$", path)
    if found:
        key, path = key or urllib.parse.unquote(found[1]), path[:found.start()]
    path = re.sub(r"/[\w.-]+\.(?:js|html?|json|lampa)$", "", path)
    netloc = parts.netloc
    if parts.scheme == "http" and ":" not in netloc.rsplit("]")[-1] and re.fullmatch(r"[\d.]+|localhost|[\w-]+(\.local|\.lan|\.home)?", netloc):
        netloc += f":{PORT}"  # домашний адрес без порта; у адреса в интернете порт обычный
    return f"{parts.scheme}://{netloc}{path.rstrip('/')}", key


def probe(address, timeout=5):
    """Lampac ли это. Возвращает версию или None."""
    try:
        data = json.loads(net.fetch(address + "/api/capabilities", timeout=timeout, limit=1 << 20))
        if isinstance(data, dict) and data.get("lampac"):
            return data.get("version") or "?"
    except (NetError, ValueError) as error:
        if isinstance(error, NetError) and not error.code:
            raise
    try:  # прежние версии возможностей не сообщают, но плагин для Lampa отдают все
        text = net.fetch(address + "/online.js", timeout=timeout, limit=4 << 20).decode("utf-8", "replace")
        if "lite/events" in text or "lampac" in text.lower():
            return "?"
    except NetError as error:
        if not error.code:
            raise
    return None


class Node:
    """Ответ источника: сезоны, похожие названия или то, что можно включить, и озвучки к ним."""

    def __init__(self, kind="", rows=(), voices=(), note="", quality=""):
        self.kind, self.rows, self.voices, self.note, self.quality = kind, list(rows), list(voices), note, str(quality or "")


def parse_node(text):
    """Новые версии отвечают JSON, старые - разметкой с data-json."""
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        if data.get("rch"):
            return Node("rch", note=_("Этому источнику нужно приложение Lampa"))
        if data.get("accsdb"):
            return Node("denied", note=data.get("denymsg") or data.get("msg") or _("Сервер не принял ключ доступа"))
        return Node(data.get("type") or "", data.get("data") or [], data.get("voice") or [], quality=data.get("maxquality"))
    rows, voices = [], []
    for found in re.finditer(r"<div class=\"([^\"]*videos__(?:item|button)[^\"]*)\"([^>]*?)data-json='([^']*)'[^>]*>(.*?)(?=<div class=\"[^\"]*videos__(?:item|button) |$)", text, re.S):
        try:
            row = json.loads(html.unescape(found[3]))
        except ValueError:
            continue
        words = html.unescape(re.sub(r"<!--.*?-->|<[^>]+>", " ", found[4])).strip()
        for name, spot in re.findall(r"\b([se])=\"(\d+)\"", found[2]):
            row.setdefault(name, int(spot))
        if "videos__button" in found[1]:
            voices.append({**row, "name": words, "active": "active" in found[1].split()})
        else:
            rows.append({"name": words, **row})
    kind = "similar" if any(r.get("similar") for r in rows) else "season" if rows and all(r.get("method") == "link" for r in rows) else \
        "episode" if any(r.get("e") for r in rows) else "movie" if rows else ""
    if kind == "season":
        for r in rows:
            r.setdefault("id", number((re.search(r"\d+", r["name"]) or [0])[0]))
    return Node(kind, rows, voices)


def plain(text):
    """Отзывы приходят с разметкой, а нам нужен только текст."""
    text = html.unescape(re.sub(r"<br\s*/?>", "\n", str(text or "")))
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"\*\*|__|(?<!\w)[*_]|[*_](?!\w)|^#+ |\r", "", text, flags=re.M)).strip()


def pick(videos, language):
    rows = tubes(videos, language)
    return rows[0][0] if rows else ""


def tubes(videos, language):
    """Ролики YouTube из каталога, лучший первым: трейлеры и тизеры раньше остального, на языке программы раньше английских, официальные раньше прочих, новые раньше старых.
    Оттуда же их берёт и сама Lampa."""
    rank = {"Trailer": 0, "Teaser": 1, "Clip": 2, "Featurette": 3}
    good = [v for v in videos or [] if v.get("site") == "YouTube" and v.get("key") and v.get("type") in rank]
    good.sort(key=lambda v: v.get("published_at") or "", reverse=True)
    good.sort(key=lambda v: (rank[v["type"]] > 1, v.get("iso_639_1") != language, rank[v["type"]], not v.get("official")))
    return [(v["key"], v.get("name") or "", v.get("iso_639_1") or "") for v in good]


def best_quality(links, limit):
    """{«1080p»: адрес} -> лучшее качество не выше заданного."""
    known = sorted(((number((re.search(r"\d+", q) or [0])[0]) * (540 if q.upper().startswith("4K") else 1), q, u) for q, u in links.items() if u),
                   reverse=True)
    good = [k for k in known if not limit or k[0] <= limit] or known[-1:]
    return (good[0][2], good[0][1]) if good else ("", "")


class Lampac(Server):
    kind = "lampac"
    sorts = ("popular", "added", "rating")
    ORDER = {"popular": "popularity.desc", "added": "primary_release_date.desc", "rating": "vote_average.desc"}

    # ---- запросы -------------------------------------------------------------------
    def sign(self, url):
        """Добавляет ключ доступа к адресам своего сервера, и только к ним."""
        if not url.startswith(self.url + "/"):
            return url
        mail = "@" in self.token
        words = {"account_email": self.token} if mail else {"token": self.token} if self.token else {}
        words["uid"] = self.token or self.client[:12]
        fresh = {k: v for k, v in words.items() if f"{k}=" not in url}
        return url + (("&" if "?" in url else "?") + urllib.parse.urlencode(fresh) if fresh else "")

    def get(self, path, timeout=20, **query):
        url = path if "://" in path else self.url + path
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        return net.fetch(self.sign(url), timeout=timeout, limit=24 << 20).decode("utf-8", "replace")

    def ping(self):
        version = probe(self.url, 8)
        if version is None:
            raise NetError(_("По этому адресу отвечает не Lampac"))
        self.extra["version"] = "" if version == "?" else version[:10]
        try:  # лёгкий вопрос, источники он не тревожит
            answer = json.loads(self.get("/externalids", 12, id=0))
        except ValueError:
            answer = {}
        except NetError as error:
            if error.code in (401, 403):
                raise
            answer = {}
        if isinstance(answer, dict) and answer.get("accsdb"):
            words = re.sub(r"<[^>]+>", " ", answer.get("denymsg") or answer.get("msg") or "").strip()
            problem = NetError(f"{_('Сервер не принял этот ключ')}. {words}" if self.token else _("Этот сервер пускает только своих"))
            problem.code = 401
            raise problem

    # ---- каталог ----------------------------------------------------------------------
    def key(self):
        """Ключ каталога: свой из настроек либо тот, с которым работает Lampa на этом же сервере."""
        own = self.extra.get("catalog_own") or self.extra.get("catalog")
        if own:
            return own
        for path in ("/app.min.js", "/lampa-main/app.min.js", "/dorama.js"):
            try:
                found = re.search(r"api_key=([0-9a-f]{32})|key\s*=\s*['\"]([0-9a-f]{32})['\"]", self.get(path, 30))
            except NetError:
                continue
            if found:
                self.extra["catalog"] = found[1] or found[2]
                return self.extra["catalog"]
        raise NetError(_("Сервер не отдаёт каталог фильмов. Добавьте свой ключ TMDB в «Настройках», раздел «Lampa»"))

    def tmdb(self, path, **query):
        query = {"api_key": self.key(), "language": base.CATALOGUE.get(base.language, "en-US"), "include_adult": "false", **query}
        try:
            data = json.loads(self.get("/tmdb/api/3/" + path, 25, **query))
        except ValueError as error:
            raise NetError(_("Сервер прислал непонятный ответ")) from error
        if isinstance(data, dict) and data.get("success") is False:
            if data.get("status_code") == 7:
                self.extra.pop("catalog", None)
            raise NetError(f"{_('Каталог не ответил')}: {data.get('status_message') or '?'}")
        return data

    def picture(self, path, size):
        return self.sign(f"{self.url}/tmdb/img/t/p/{size}{path}") if path else ""

    def parse(self, m, kind=""):
        kind = m.get("media_type") or kind or ("tv" if m.get("first_air_date") or m.get("name") else "movie")
        show = kind == "tv"
        words = m.get("title") or m.get("name") or ""
        ids = m.get("external_ids") or {}
        cast = [(c.get("name") or "", c.get("character") or "", self.picture(c.get("profile_path"), "w185"), number(c.get("id"))) for c in (m.get("credits") or {}).get("cast") or []][:20]
        stills = [self.picture(i["file_path"], "w1280") for i in (m.get("images") or {}).get("backdrops") or [] if i.get("file_path") and not i.get("iso_639_1")][:6]
        logos = sorted((i for i in (m.get("images") or {}).get("logos") or [] if i.get("file_path")), key=lambda i: (i.get("iso_639_1") != base.language, i.get("iso_639_1") != "en"))
        return self.item(
            id=f"{'t' if show else 'm'}{m['id']}", type="show" if show else "movie", title=words, original=m.get("original_title") or m.get("original_name") or words,
            language=m.get("original_language") or "", year=number((m.get("release_date") or m.get("first_air_date") or "")[:4]),
            duration=number(m.get("runtime")) * 60, rating=number(m.get("vote_average"), float), summary=m.get("overview") or "",
            genres=[g["name"] for g in m.get("genres") or []], imdb=m.get("imdb_id") or ids.get("imdb_id") or "", cast=cast,
            n=number(m.get("number_of_episodes")), gids=[number(g) for g in m.get("genre_ids") or []], cover=self.picture(m.get("poster_path"), "w342"), wide=self.picture(m.get("backdrop_path"), "w780"),
            back=self.picture(m.get("backdrop_path"), "w1280"), tmdb=str(m["id"]), stills=stills, logo=self.picture(logos[0]["file_path"].replace(".svg", ".png"), "w500") if logos else "",
            tube=pick((m.get("videos") or {}).get("results"), base.language), tubes=tubes((m.get("videos") or {}).get("results"), base.language)[:12], votes=number(m.get("vote_count")), popular=number(m.get("popularity"), float), date=m.get("release_date") or m.get("first_air_date") or "",
            tagline=m.get("tagline") or "", crew=self._crew(m), money=(number(m.get("budget")), number(m.get("revenue"))),
            countries=[c.get("iso_3166_1") for c in m.get("production_countries") or []] or list(m.get("origin_country") or []),
            studios=[c.get("name") for c in m.get("production_companies") or m.get("networks") or [] if c.get("name")][:4],
            series=(m.get("belongs_to_collection") or {}).get("id") or 0,
            similar=[self.parse(x, kind) for x in ((m.get("recommendations") or {}).get("results") or []) if x.get("poster_path")][:18])

    @staticmethod
    def _crew(m):
        """[(роль, [(имя, номер)])] - кто снимал и писал."""
        jobs = {"Director": "Режиссёр", "Screenplay": "Сценарий", "Writer": "Сценарий", "Original Music Composer": "Композитор", "Director of Photography": "Оператор"}
        out = {}
        for c in m.get("created_by") or []:
            out.setdefault("Создатели", {})[c.get("name") or ""] = number(c.get("id"))
        for c in (m.get("credits") or {}).get("crew") or []:
            if c.get("job") in jobs:
                out.setdefault(jobs[c["job"]], {})[c.get("name") or ""] = number(c.get("id"))
        return [(role, list(names.items())[:3]) for role, names in sorted(out.items(), key=lambda x: ["Создатели", "Режиссёр", "Сценарий", "Композитор", "Оператор"].index(x[0]))]

    def collection(self, film):
        """Все части, по порядку выхода."""
        parts = self.tmdb(f"collection/{film['series']}").get("parts") or [] if film.get("series") else []
        rows = [self.parse(m, "movie") for m in parts if m.get("poster_path")]
        return sorted(rows, key=lambda r: r["date"] or "9999") if len(rows) > 1 else []

    def land(self, code):
        """Название страны на языке программы."""
        known = self.__dict__.setdefault("lands", {})
        return known.get(base.language, {}).get(code) or known.get("en", {}).get(code) or ""

    def _lands(self):
        known = self.__dict__.setdefault("lands", {})
        if base.language not in known:
            try:
                rows = self.tmdb("configuration/countries")
                known[base.language] = {r["iso_3166_1"]: r.get("native_name") or r.get("english_name") or "" for r in rows}
                known["en"] = {r["iso_3166_1"]: r.get("english_name") or "" for r in rows}
            except (NetError, TypeError, KeyError, AttributeError):
                known[base.language] = {}

    def person(self, ident, name=""):
        """Артист: кто он и всё, где участвовал. Без номера ищем по имени."""
        if not ident:
            found = [p for p in self.tmdb("search/person", query=name).get("results") or [] if base.fold(p.get("name")) == base.fold(name)] or self.tmdb("search/person", query=name).get("results") or []
            if not found:
                raise NetError(_("Об этом человеке каталог ничего не знает"))
            ident = found[0]["id"]
        p = self.tmdb(f"person/{ident}", append_to_response="combined_credits")
        works, credits_ = {}, p.get("combined_credits") or {}
        for m, role in [(m, m.get("character") or "") for m in credits_.get("cast") or []] + [(m, m.get("job") or "") for m in credits_.get("crew") or []]:
            key = (m.get("media_type"), m.get("id"))
            if key in works or m.get("adult"):
                continue
            row = self.parse(m, m.get("media_type") or "")
            talk = bool({10763, 10767} & set(row["gids"])) or bool(re.match(r"(self|himself|herself)\b", role, re.I))
            row["part"], row["kind_"] = ("" if talk else _(JOBS[role]) if role in JOBS else role), "talk" if talk else row["type"]
            works[key] = row
        odd = [r for r in works.values() if STRANGE.search(r["title"])]
        for r in odd:
            r["title"] = r["original"] if not STRANGE.search(r["original"]) else r["title"]
        return {"id": ident, "name": p.get("name") or name, "photo": self.picture(p.get("profile_path"), "h632"), "born": p.get("birthday") or "", "died": p.get("deathday") or "", "place": p.get("place_of_birth") or "",
                "bio": p.get("biography") or "", "works": sorted(works.values(), key=lambda r: -(r["popular"] or 0))}

    def pages(self, path, start, size, kind="", **query):
        """Каталог листает по двадцать; отдаёт столько страниц, сколько просят."""
        first = start // 20 + 1
        with ThreadPoolExecutor(4) as pool:
            parts = list(pool.map(lambda p: self.tmdb(path, page=p, **query), range(first, first + max(1, min(4, size // 20)))))
        for page, part in enumerate(parts, first):
            self._readable(part.get("results") or [], lambda page=page: self.tmdb(path, page=page, **{**query, "language": "en-US"}).get("results") or [])
        rows = [self.parse(m, kind) for part in parts for m in part.get("results") or [] if m.get("media_type") != "person"]
        return rows, min(number(parts[0].get("total_results")), 10000)

    @staticmethod
    def _readable(rows, english):
        """Нет перевода - каталог отдаёт название письмом страны, которое почти никто не прочтёт. Берём тогда английское."""
        odd = [m for m in rows if STRANGE.search(m.get("title") or m.get("name") or "")]
        if not odd:
            return
        try:
            known = {m.get("id"): m for m in english()}
        except NetError:
            return
        for m in odd:
            other = known.get(m.get("id")) or {}
            for name in ("title", "name"):
                if m.get(name) and other.get(name) and not STRANGE.search(other[name]):
                    m[name] = other[name]
            m["overview"] = m.get("overview") or other.get("overview") or ""

    def seek(self, kind, keys=(), no=(), since=0, until=0, land=""):
        """Подбор по условиям: жанры, чего не надо, годы, страна."""
        show = kind == "show"
        numbers = lambda names: [str(n) for k in names for n in [16 if k == "cartoon" else GENRES.get(k, (0, 0, 0))[2 if show else 1]] if n]
        date = "first_air_date" if show else "primary_release_date"
        query = {"sort_by": "popularity.desc", "vote_count.gte": 40, "with_genres": ",".join(numbers(keys)), "without_genres": ",".join(numbers(no)), "with_origin_country": COUNTRIES[land][1] if land else ""}
        if since:
            query[date + ".gte"] = f"{since}-01-01"
        if until:
            query[date + ".lte"] = f"{until}-12-31"
        path = "tv" if show else "movie"
        return [r for r in self.pages("discover/" + path, 0, 60, path, **{k: v for k, v in query.items() if v})[0] if r["cover"]]

    def genres(self):
        """Все плитки, какие бывают: жанры и страны. Какие показать, выбирает человек."""
        return [self.item(id=f"genre:{k}", type="library", title=_(v[0]), content="movies", n=0) for k, v in GENRES.items()] + \
               [self.item(id=f"country:{k}", type="library", title=_(v[0]), content="movies", n=0) for k, v in COUNTRIES.items()]

    def libraries(self):
        out = [self.item(id=name, type="library", title=_(title), content="shows" if kind == "tv" else "movies", n=0) for name, (title, kind, _q) in LISTS.items()]

        def fill(lib):
            rows = self.browse(lib, 0, 20, "popular")[0]
            lib["covers"], lib["wides"] = [r["cover"] for r in rows[:4] if r["cover"]], [r["wide"] for r in rows[:9] if r["wide"]]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(fill, out))
        return out

    def home(self):
        week = lambda kind: [r for r in self.pages(f"trending/{kind}/week", 0, 20, kind)[0] if r["cover"]][:16]
        today = time.strftime("%Y-%m-%d")

        def more(path, kind, **query):
            try:
                return [r for r in self.pages(path, 0, 20, kind, **query)[0] if r["cover"]][:16]
            except NetError:  # без лишней полки страница не хуже
                return []
        with ThreadPoolExecutor(4) as pool:
            films, shows = pool.submit(week, "movie"), pool.submit(week, "tv")
            fresh = pool.submit(more, "discover/movie", "movie", **{"sort_by": "primary_release_date.desc", "primary_release_date.lte": today, "vote_count.gte": 60})
            best = pool.submit(more, "discover/movie", "movie", **{"sort_by": "vote_average.desc", "vote_count.gte": 5000})
            return [("new", _("Фильмы недели"), films.result()), ("new", _("Сериалы недели"), shows.result()), ("more", _("Свежие премьеры"), fresh.result()),
                    ("more", _("Лучшие фильмы всех времён"), best.result())]

    def browse(self, item, start=0, size=80, sort="popular", text="", fresh=False):
        if item["id"].startswith("genre:"):
            _t, film, tv = GENRES[item["id"][6:]]
            kind = "tv" if item.get("shows") and tv else "movie"
            words = {"with_genres": str(tv if kind == "tv" else film)}
        elif item["id"].startswith("country:"):
            kind, words = "tv" if item.get("shows") else "movie", {"with_origin_country": COUNTRIES[item["id"][8:]][1]}
        else:
            _t, kind, words = LISTS[item["id"]]
        if text:
            return self.pages(f"search/{kind}", start, size, kind, query=text)
        query = {"sort_by": self.ORDER[sort], **words}
        today = time.strftime("%Y-%m-%d")
        if sort == "added":
            name = "first_air_date" if kind == "tv" else "primary_release_date"
            query |= {"sort_by": f"{name}.desc", f"{name}.lte": today, "vote_count.gte": 10}
        elif sort == "rating":
            query["vote_count.gte"] = 300
        return self.pages(f"discover/{kind}", start, size, kind, **query)

    def find(self, text):
        """Поиск со страницы сервера: больше находок, чем в общем поиске. Без картинки - обычно мусор каталога, он в конце."""
        rows, words = self.pages("search/multi", 0, 40, query=text)[0], text.split()
        while not rows and len(words) > 1:  # одно слово написано или расслышано неверно - ищем по началу
            words.pop()
            rows = self.pages("search/multi", 0, 40, query=" ".join(words))[0]
        return sorted(rows, key=lambda r: not r["cover"])

    def search(self, text):
        return self.pages("search/multi", 0, 20, query=text)[0][:10]

    def details(self, item):
        kind = "tv" if item["id"][0] == "t" else "movie"
        data = self.tmdb(f"{kind}/{item['id'][1:]}", append_to_response="credits,external_ids,videos,images,recommendations",
                         include_image_language=f"{base.language},en,null", include_video_language=f"{base.language},en")
        self._readable([data], lambda: [self.tmdb(f"{kind}/{item['id'][1:]}", language="en-US")])
        self._lands()
        return self.parse(data, kind)

    def moving(self, _item):
        return None  # самого фильма на сервере нет

    def trailer(self, item):
        """Ролик на языке программы, а если его нет - английский. Фильма на сервере нет, поэтому показать сцены из него нельзя."""
        key = item.get("tube")
        if not key:
            kind = "tv" if item["id"][0] == "t" else "movie"
            key = pick(self.tmdb(f"{kind}/{item['id'][1:]}/videos", language="en-US").get("results"), base.language)
        return ("yt", key) if key else None

    # ---- что говорят зрители -----------------------------------------------------------------
    @staticmethod
    def mark_of(item):
        return ("tv" if item["type"] == "show" else "movie") + "_" + str(item.get("tmdb") or item["id"][1:])

    def cub(self, path):
        """Отзывы и реакции зрителей Lampa: сервер сам передаёт запрос."""
        try:
            data = json.loads(self.get("/cub/red/api/" + path, 12))
        except (ValueError, NetError):
            return {}
        return data if isinstance(data, dict) else {}

    def votes(self, item):
        """{реакция: сколько}"""
        rows = self.cub(f"reactions/get/{self.mark_of(item)}").get("result") or []
        return {r.get("type"): number(r.get("counter")) for r in rows if isinstance(r, dict) and number(r.get("counter")) > 0}

    def talk(self, item, page=1):
        """Отзывы зрителей: ([{who, text, likes}], всего)."""
        data = self.cub(f"discuss/get/{self.mark_of(item)}/{page}/{base.language}")
        rows = []
        for r in data.get("result") or data.get("results") or []:
            text = plain(r.get("comment") or r.get("text"))
            if text:
                rows.append({"who": (r.get("email") or _("Зритель")).split("@")[0], "text": text, "likes": max(0, number(r.get("liked") or r.get("like_count")))})
        return rows, max(len(rows), number(data.get("total")))

    def reviews(self, item):
        """Рецензии с TMDB, только на языке программы."""
        kind, out = self.mark_of(item).replace("_", "/"), {}
        for words in (base.CATALOGUE.get(base.language, "en-US"),):
            try:
                rows = self.tmdb(f"{kind}/reviews", language=words).get("results") or []
            except NetError:
                continue
            for r in rows:
                who = r.get("author_details") or {}
                out.setdefault(r.get("id"), {"who": who.get("name") or r.get("author") or "?", "text": plain(r.get("content")), "rating": number(who.get("rating"), float),
                                             "day": (r.get("created_at") or "")[:10], "url": r.get("url") or ""})
        return [r for r in out.values() if r["text"]]

    def same(self, item):
        """Тот же фильм в каталоге TMDB: по номеру, который знает сервер, иначе по названию и году."""
        if item.get("server") == self.id or item.get("tmdb"):
            return item
        kind = "tv" if item["type"] == "show" else "movie"
        rows = self.pages(f"search/{kind}", 0, 20, kind, query=item.get("title") or "")[0]
        name = lambda t: re.sub(r"\W+", "", (t or "").casefold())
        good = [r for r in rows if name(item.get("title")) in (name(r["title"]), name(r["original"])) and (not item.get("year") or abs((r["year"] or 0) - item["year"]) <= 1)]
        return good[0] if good else None

    def children(self, item):
        """Все серии сериала с названиями и кадрами."""
        ident = item["id"][1:]
        about = self.tmdb(f"tv/{ident}")
        seasons = [s["season_number"] for s in about.get("seasons") or [] if s.get("season_number") and s.get("episode_count")]
        out, today = [], time.strftime("%Y-%m-%d")
        for i in range(0, len(seasons), 18):
            some = seasons[i:i + 18]
            data = self.tmdb(f"tv/{ident}", append_to_response=",".join(f"season/{s}" for s in some))
            for s in some:
                for e in (data.get(f"season/{s}") or {}).get("episodes") or []:
                    if not e.get("air_date") or e["air_date"] > today:
                        continue  # ещё не вышла
                    out.append(self.item(
                        id=f"{item['id']}-{s}-{e['episode_number']}", type="episode", title=e.get("name") or f"{_('Серия')} {e['episode_number']}",
                        show=about.get("name") or item.get("title"), showid=item["id"], season=s, episode=e["episode_number"], summary=e.get("overview") or "",
                        duration=number(e.get("runtime")) * 60, cover=self.picture(about.get("poster_path"), "w342"),
                        wide=self.picture(e.get("still_path") or about.get("backdrop_path"), "w780")))
        return out

    # ---- источники ------------------------------------------------------------------------
    def question(self, film):
        """Чем описать фильм источнику: так же, как это делает Lampa."""
        ident = film["id"][1:]
        return {"id": ident, "tmdb_id": ident, "imdb_id": film.get("imdb") or "", "kinopoisk_id": film.get("kinopoisk") or "", "title": film.get("title") or "",
                "original_title": film.get("original") or film.get("title") or "", "serial": int(film["type"] == "show"),
                "original_language": film.get("language") or "", "year": film.get("year") or 0, "source": "tmdb", "clarification": 0, "similar": "false", "rchtype": ""}

    def link(self, film):
        """Номер в Кинопоиске: части источников без него фильм не найти."""
        if film.get("imdb") and not film.get("kinopoisk"):
            try:
                data = json.loads(self.get("/externalids", 8, id=film["id"][1:], imdb_id=film["imdb"], serial=int(film["type"] == "show")))
                film["kinopoisk"] = str(data.get("kinopoisk_id") or "")
            except (NetError, ValueError, AttributeError):
                pass
        return film

    def sources(self, film, tell, stop):
        """Источники для фильма. tell(список, проверено, всего) - по мере ответов; stop() - пора закончить."""
        ask = self.question(film)
        ask.pop("rchtype")
        data = json.loads(self.get("/lite/events", 30, **ask, life="true"))
        if isinstance(data, dict) and data.get("accsdb"):
            raise NetError(re.sub(r"<[^>]+>", " ", data.get("denymsg") or data.get("msg") or _("Сервер не принял ключ доступа")).strip())
        if isinstance(data, list):  # проверка на сервере выключена: список сразу
            self.all_sources = data
            rows = [r for r in data if r.get("show", True) and not r.get("rch")]
            return tell(rows, len(rows), len(rows))
        memkey, seen, end = data.get("memkey") or "", 0, time.monotonic() + 40
        while time.monotonic() < end and not stop():
            part = json.loads(self.get("/lifeevents", 12, memkey=memkey, seen=seen))
            rows = part.get("online") or []
            self.all_sources = rows + [{"name": str(n)} for n in part.get("pending") or []]
            good = [r for r in rows if r.get("show") and not r.get("rch")]
            total = number(part.get("tasks"))
            tell(good, total if part.get("ready") else min(len(rows), total), total)
            if part.get("ready"):
                return
            seen = len(rows)
            time.sleep(.5)  # чаще сервер спрашивать не разрешает

    def open(self, url, film=None, wait=40):
        """Что внутри источника, сезона или озвучки."""
        more = {} if "rjson=" in url else {"rjson": "true"}
        if film:
            more |= {k: v for k, v in self.question(film).items() if f"{k}=" not in url}
        return parse_node(self.get(url, wait, **more))

    def resolve(self, row, limit=0, wait=40):
        """Строка источника -> (адрес, качество, заголовки, субтитры, отметки)."""
        facts = dict(row)
        if row.get("method") == "call":
            try:
                answer = json.loads(self.get(row["url"], wait))
            except NetError as error:
                if error.code < 500:
                    raise
                raise NetError(_("Источник на сервере сейчас не отвечает. Повторите через полминуты или выберите другой")) from error
            except ValueError as error:
                raise NetError(_("Источник не дал ссылку")) from error
            if answer.get("rch"):
                raise NetError(_("Этому источнику нужно приложение Lampa"))
            if answer.get("accsdb"):
                raise NetError(answer.get("denymsg") or answer.get("msg") or _("Сервер не принял ключ доступа"))
            facts |= {k: v for k, v in answer.items() if v}
        links = facts.get("quality") if isinstance(facts.get("quality"), dict) else {}
        address, name = best_quality(links, limit)
        address = (address or facts.get("url") or "").split(" or ")[0]
        if "://" not in address:
            raise NetError(_("Источник не дал ссылку"))
        subs = facts.get("subtitles") or []
        if facts.get("subtitles_call"):
            try:
                subs = json.loads(self.get(facts["subtitles_call"], 12)) or subs
            except (NetError, ValueError):
                pass
        marks = []
        for kind, spots in (facts.get("segments") or {}).items():
            marks += [(number(s.get("start"), float), number(s.get("end"), float), "ad" if kind.startswith("ad") else "intro") for s in spots or []]
        return self.sign(address), name, dict(facts.get("headers") or {}), [(self.sign(s["url"]), "", s.get("label") or "") for s in subs if s.get("url")], marks


def row_name(row, film):
    """Как подписать строку: озвучка или качество, без повторения названия."""
    words = row.get("translate") or row.get("name") or row.get("voice_name") or row.get("details") or row.get("title") or ""
    words = re.sub(r"<[^>]+>", " ", str(words)).strip()
    return film.get("title") or words if words in ("По умолчанию", "") else words


def row_quality(row):
    links = row.get("quality") if isinstance(row.get("quality"), dict) else {}
    text = row.get("maxquality") or best_quality(links, 0)[1] or ""
    return {"2160p": "4K", "2160": "4K"}.get(str(text), str(text))


def neighbours(tell, hosts=None):
    """Lampac сам о себе в сети не объявляет: спрашиваем порт 9118 у компьютеров своей домашней сети."""
    import ipaddress
    import socket
    if hosts is None:
        hosts = ["127.0.0.1"]
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))  # ничего не отправляет, лишь узнаёт свой адрес
                mine = ipaddress.ip_address(s.getsockname()[0])
            if mine.is_private and not mine.is_loopback:
                hosts += [str(h) for h in ipaddress.ip_network(f"{mine}/24", False).hosts()]
        except OSError:
            pass

    def knock(host):
        try:
            with socket.create_connection((host, PORT), .5):
                pass
            address = f"http://{host}:{PORT}"
            if probe(address, 4) is not None:
                tell(address, host)
        except (OSError, NetError):
            pass
    with ThreadPoolExecutor(64) as pool:
        list(pool.map(knock, hosts))
