"""Подкасты без окна: каталоги, чтение лент, подписки, главы, расшифровки, загрузка выпусков.
Лента - обычный RSS, который автор публикует сам. Файл выпуска берём с его же сервера, поэтому прослушивание засчитывается автору."""
import email.utils
import html
import json
import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from . import base, net
from .base import _, cache_path, fold, key

APPLE = "https://itunes.apple.com"   # оба адреса подменяют проверки
FYYD = "https://api.fyyd.de"
PLACE = os.path.join(base.DATA, "podcasts")
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
PODCAST = ("{https://podcastindex.org/namespace/1.0}", "{https://github.com/Podcastindex-org/podcast-namespace/blob/main/docs/1.0.md}")
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
SIMPLE = "{http://podlove.org/simple-chapters}"
# темы каталога Apple: номер, название, цвета, значок
TOPICS = [(1489, "Новости", "#e23b4e", "#ff7a59", "mx-guide-symbolic"), (1303, "Юмор", "#f08a00", "#ffc83d", "face-laugh-symbolic"), (1324, "Общество и культура", "#7c4dff", "#c06bff", "system-users-symbolic"),
          (1487, "История мира", "#9a5b2c", "#dba15a", "document-open-recent-symbolic"), (1488, "Преступления", "#39406b", "#7b5ea7", "system-search-symbolic"), (1533, "Наука", "#0b8f8c", "#48d1a5", "applications-science-symbolic"),
          (1318, "Технологии", "#2563eb", "#38bdf8", "computer-symbolic"), (1321, "Бизнес", "#1f6f54", "#6fbf73", "x-office-spreadsheet-symbolic"), (1304, "Образование", "#4457d6", "#8aa0ff", "accessories-dictionary-symbolic"),
          (1512, "Здоровье", "#d6336c", "#ff8fab", "mx-heart-symbolic"), (1545, "Спорт", "#2f9e44", "#a9e34b", "media-playlist-repeat-symbolic"), (1310, "Музыка", "#c2307f", "#ff8a5c", "mx-music-symbolic"),
          (1309, "Кино и ТВ", "#1d4ed8", "#7c5cff", "mx-film-symbolic"), (1301, "Искусство", "#b5179e", "#f7a072", "applications-graphics-symbolic"), (1305, "Детям", "#0ea5e9", "#fde047", "starred-symbolic"),
          (1483, "Рассказы", "#5b3a8c", "#e08dac", "mx-lyrics-symbolic"), (1502, "Хобби", "#0f766e", "#f59e0b", "input-gaming-symbolic")]
LANDS = {"ru": "RU", "uk": "UA", "en": "US", "de": "DE", "es": "ES", "fr": "FR", "it": "IT", "pl": "PL", "pt": "BR", "tr": "TR"}
COUNTRIES = ["AR", "AT", "AU", "BE", "BG", "BR", "BY", "CA", "CH", "CL", "CO", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GB", "GE", "GR", "HU", "IE", "IL", "IN", "IT", "KZ", "LT", "LV", "MD", "MX", "NL", "NO", "PL", "PT", "RO", "RU", "SE", "SK", "TR", "UA", "US"]


# ---- каталоги -------------------------------------------------------------------------------------
def country(settings):
    return settings["pod_country"] or LANDS.get(base.language, "US")


def _big(url):
    """Обложка Apple приходит маленькой; размер стоит прямо в адресе."""
    return re.sub(r"/\d+x\d+(bb)?(-\d+)?\.(jpg|png|webp)$", r"/600x600bb.\3", url or "")


def _found(r):
    return {"feed": r.get("feedUrl") or "", "title": r.get("collectionName") or "", "author": r.get("artistName") or "", "image": _big(r.get("artworkUrl600") or r.get("artworkUrl100")),
            "apple": str(r.get("collectionId") or ""), "topic": r.get("primaryGenreName") or "", "n": r.get("trackCount") or 0, "descr": ""}


def _kept(url, hours, load=net.fetch_json):
    """Ответ каталога держим на диске: Apple просит не спрашивать часто, да и список за день не меняется."""
    path = cache_path("tables", "pods-" + key(url) + ".json")
    try:
        fresh = os.stat(path).st_mtime > time.time() - hours * 3600
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if fresh:
            return old
    except (OSError, ValueError):
        old = None
    try:
        data = load(url, timeout=15)
    except net.NetError:
        if old is not None:  # связи нет - старый список лучше пустого места
            return old
        raise
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".new", path)
    return data


def apple(text, land, limit=30):
    data = _kept(f"{APPLE}/search?" + urllib.parse.urlencode({"media": "podcast", "term": text, "country": land, "limit": limit}), 24)
    return [_found(r) for r in data.get("results") or [] if r.get("feedUrl")]


def fyyd(text, limit=20):
    data = _kept(f"{FYYD}/0.2/search/podcast?" + urllib.parse.urlencode({"term": text, "count": limit}), 24)
    return [{"feed": r.get("xmlURL") or "", "title": r.get("title") or "", "author": r.get("author") or "", "image": r.get("imgURL") or r.get("layoutImageURL") or "", "apple": "", "topic": "",
             "n": r.get("episode_count") or 0, "descr": plain(r.get("description") or r.get("subtitle") or "")} for r in data.get("data") or [] if isinstance(r, dict) and r.get("xmlURL")]


def search(text, settings):
    """По включённым каталогам сразу. Возвращает (находки, что не ответило)."""
    rows, wrong, seen = [], [], set()
    for on, name, ask in (("pod_apple", "Apple Podcasts", lambda: apple(text, country(settings))), ("pod_fyyd", "fyyd", lambda: fyyd(text))):
        if not settings[on]:
            continue
        try:
            for r in ask():
                marks = {same(r["feed"]), (fold(r["title"]), fold(r["author"]))}
                if not marks & seen:
                    seen |= marks
                    rows.append(r)
        except (net.NetError, AttributeError, TypeError, KeyError) as error:
            wrong.append(f"{name}: {error}")
    return rows, wrong


def chart(land, topic=0, limit=50):
    """Что слушают в стране. Адреса лент в таблице нет, его узнаём при открытии."""
    data = _kept(f"{APPLE}/{land.lower()}/rss/toppodcasts/limit={limit}" + (f"/genre={topic}" if topic else "") + "/json", 12)
    rows = (data.get("feed") or {}).get("entry") or []
    word = lambda r, name: (r.get(name) or {}).get("label") or ""
    out = []
    for r in [rows] if isinstance(rows, dict) else rows:
        ident = ((r.get("id") or {}).get("attributes") or {}).get("im:id") or ""
        images = r.get("im:image") or []
        if ident:
            out.append({"feed": "", "title": word(r, "im:name"), "author": word(r, "im:artist"), "image": _big(images[-1].get("label")) if images else "", "apple": str(ident),
                        "topic": ((r.get("category") or {}).get("attributes") or {}).get("label") or "", "n": 0, "descr": plain(word(r, "summary"))})
    return out


def feed_of(ident, land):
    """Номер в каталоге Apple -> адрес ленты автора."""
    data = _kept(f"{APPLE}/lookup?" + urllib.parse.urlencode({"id": ident, "entity": "podcast", "country": land}), 24 * 7)
    found = next((r.get("feedUrl") for r in data.get("results") or [] if r.get("feedUrl")), "")
    if not found:
        raise net.NetError(_("Автор не дал открытую ленту: этот подкаст слушают только в его приложении"))
    return found


def address(text):
    """Вставили ссылку вместо названия: ('feed', адрес), ('apple', номер) или None."""
    text = text.strip()
    found = re.search(r"podcasts\.apple\.com/\S*?/?id(\d+)", text)
    if found:
        return "apple", found[1]
    text = re.sub(r"^(?:podcast|itpc|pcast|feed):(?://)?(?=https?:)", "", text)
    text = re.sub(r"^(?:podcast|itpc|pcast|feed)://", "https://", text)
    if re.match(r"https?://[^\s/]+\.[^\s]+$|https?://(?:localhost|127\.0\.0\.1|\[)[^\s]*$", text):
        return "feed", text
    return None


def same(url):
    """Один и тот же адрес в разных каталогах отличается только началом и косой чертой в конце."""
    return re.sub(r"^https?://(?:www\.)?", "", (url or "").lower()).rstrip("/")


# ---- лента -----------------------------------------------------------------------------------------
def seconds(text):
    """«1:02:03», «62:03», «3723», «37.5» -> секунды."""
    try:
        total = 0.0
        for part in str(text or "").strip().split(":"):
            total = total * 60 + float(part or 0)
        return total if 0 <= total < 360000 else 0
    except ValueError:
        return 0


def moment(text):
    """Дата выпуска. Ленты пишут её по-разному, непонятную считаем неизвестной."""
    text = (text or "").strip()
    try:
        return email.utils.parsedate_to_datetime(text).timestamp()
    except (ValueError, TypeError, IndexError, OverflowError):
        pass
    try:
        import datetime
        return datetime.datetime.fromisoformat(text).timestamp()
    except (ValueError, OverflowError):
        return 0


def _tree(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        pass
    # самые частые ошибки лент: голый «&», запрещённые знаки, именованные знаки из HTML
    found = re.search(rb'encoding=["\']([\w-]+)', data[:200])
    try:
        text = data.decode(found[1].decode() if found else "utf-8", "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    text = re.sub(r"^.*?(?=<(?:rss|feed)\b)", "", text, count=1, flags=re.S)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)
    text = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)(\w+;)?", lambda m: html.escape(html.unescape("&" + m[1])) if m[1] and html.unescape("&" + m[1]) != "&" + m[1] else "&amp;" + (m[1] or ""), text)
    try:
        return ET.fromstring(text)
    except (ET.ParseError, ValueError) as error:
        raise net.NetError(_("По этому адресу нет ленты подкаста")) from error


def _word(node, *names):
    for name in names:
        found = node.find(name)
        if found is not None and (found.text or "").strip():
            return found.text.strip()
    return ""


def _open(node, name):
    """Метки открытого стандарта Podcasting 2.0."""
    for space in PODCAST:
        rows = node.findall(space + name)
        if rows:
            return rows
    return []


def _link(url, home):
    url = (url or "").strip()
    full = urllib.parse.urljoin(home, url) if url else ""
    return full if full.startswith(("http://", "https://")) else ""


def parse(data, home=""):
    """RSS -> (подкаст, [выпуски]). Всё непонятное пропускаем: ленты пишут тысячи разных программ."""
    root = _tree(data)
    top = root.find("channel") if root.tag == "rss" else root if root.tag == "channel" else None
    if top is None:
        raise net.NetError(_("По этому адресу нет ленты подкаста"))
    art = top.find(ITUNES + "image")
    image = _link(art.get("href") if art is not None else _word(top, "image/url"), home)
    fund = next((f for f in _open(top, "funding") if _link(f.get("url"), home)), None)
    cats = []
    for c in top.iter(ITUNES + "category"):
        if c.get("text") and c.get("text") not in cats:
            cats.append(c.get("text"))
    roll = [{"feed": _link(r.get("feedUrl"), home), "title": r.get("title") or ""} for p in _open(top, "podroll") for r in _open(p, "remoteItem") if _link(r.get("feedUrl"), home)]
    pod = {"title": plain(_word(top, "title")) or urllib.parse.urlsplit(home).netloc, "author": re.sub(r"^\S+@\S+\s*\((.+)\)$", r"\1", plain(_word(top, ITUNES + "author", "managingEditor"))), "descr": _word(top, "description", ITUNES + "summary"),
           "image": image, "link": _link(_word(top, "link"), home), "lang": _word(top, "language")[:5].lower(), "cats": ", ".join(cats[:4]), "moved": _link(_word(top, ITUNES + "new-feed-url"), home),
           "fund": _link(fund.get("url"), home) if fund is not None else "", "fundword": plain(fund.text or "")[:80] if fund is not None else "", "roll": json.dumps(roll[:12], ensure_ascii=False) if roll else "",
           "serial": int(_word(top, ITUNES + "type").lower() == "serial")}
    rows, seen = [], set()
    for item in top.iter("item"):
        sound = next((e for e in item.findall("enclosure") if _link(e.get("url"), home) and not (e.get("type") or "").startswith(("image", "text", "application/pdf"))), None)
        if sound is None:
            continue
        url = _link(sound.get("url"), home)
        guid = _word(item, "guid") or url
        if guid in seen:
            continue
        seen.add(guid)
        art = item.find(ITUNES + "image")
        marks = [{"time": seconds(c.get("start")), "title": (c.get("title") or "").strip()} for c in item.iter(SIMPLE + "chapter")]
        words = sorted(_open(item, "transcript"), key=lambda t: next((i for i, k in enumerate(("vtt", "srt", "subrip", "json")) if k in (t.get("type") or "")), 9))
        words = [t for t in words if any(k in (t.get("type") or "") for k in ("vtt", "srt", "subrip", "json"))]
        maps = _open(item, "chapters")
        people = [{"name": plain(p.text or ""), "role": (p.get("role") or "host").lower(), "image": _link(p.get("img"), home), "link": _link(p.get("href"), home)} for p in _open(item, "person") if (p.text or "").strip()]
        size = sound.get("length") or ""
        number = _word(item, ITUNES + "episode")
        season = _word(item, ITUNES + "season")
        rows.append({"guid": guid[:500], "title": plain(_word(item, "title", ITUNES + "title")) or _("Без названия"), "descr": max(_word(item, CONTENT), _word(item, "description", ITUNES + "summary"), key=len),
                     "url": url, "mime": sound.get("type") or "", "size": int(size) if size.isdigit() else 0, "duration": seconds(_word(item, ITUNES + "duration")), "date": moment(_word(item, "pubDate", "{http://purl.org/dc/elements/1.1/}date")),
                     "image": _link(art.get("href"), home) if art is not None else "", "season": int(season) if season.isdigit() else 0, "number": int(number) if number.isdigit() else 0,
                     "kind": _word(item, ITUNES + "episodeType").lower(), "link": _link(_word(item, "link"), home), "marks": json.dumps(marks, ensure_ascii=False) if marks else "",
                     "map": _link(maps[0].get("url"), home) if maps else "", "words": _link(words[0].get("url"), home) if words else "", "people": json.dumps(people[:20], ensure_ascii=False) if people else ""})
    return pod, rows


def refresh(db, ident, force=False):
    """Перечитать одну ленту. Сервер отвечает «не менялось», если так и есть. Возвращает, сколько выпусков добавилось."""
    row = db.one("SELECT * FROM pods WHERE id=?", ident)
    headers = {} if force else {k: v for k, v in (("If-None-Match", row.etag), ("If-Modified-Since", row.modified)) if v}
    now = time.time()
    try:
        with net.open_url(row.feed, timeout=25, headers=headers) as answer:
            tags = answer.headers.get("ETag") or "", answer.headers.get("Last-Modified") or ""
            data = answer.read(80 << 20)
            home = answer.geturl()
        if data[:2] == b"\x1f\x8b":
            import gzip
            data = gzip.decompress(data)
        pod, rows = parse(data, home)
    except net.NetError as error:
        if error.code == 304:
            db.run("UPDATE pods SET checked=?, error='' WHERE id=?", now, ident)
            return 0
        db.run("UPDATE pods SET checked=?, error=? WHERE id=?", now, str(error), ident)
        raise
    except (OSError, EOFError) as error:
        db.run("UPDATE pods SET checked=?, error=? WHERE id=?", now, net.explain(error), ident)
        raise net.NetError(net.explain(error)) from error
    first = not row.title
    old = {r.guid for r in db.all("SELECT guid FROM episodes WHERE pod=?", ident)}
    urls = {r.url for r in db.all("SELECT url FROM episodes WHERE pod=?", ident)}
    fresh = 0
    db.con.execute("BEGIN IMMEDIATE")
    try:
        names = ("title", "descr", "url", "mime", "size", "duration", "date", "image", "season", "number", "kind", "link", "marks", "map", "words", "people")
        for r in rows:
            r["date"] = min(r["date"], now)  # часы автора спешат или выпуск запланирован
            values = [r[n] for n in names]
            find = fold(r["title"])
            if r["guid"] in old:
                keep = "duration=CASE WHEN ?>0 THEN ? ELSE duration END"
                db.con.execute(f"UPDATE episodes SET {', '.join(n + '=?' for n in names if n != 'duration')}, {keep}, search=? WHERE pod=? AND guid=?",
                               (*[r[n] for n in names if n != "duration"], r["duration"], r["duration"], find, ident, r["guid"]))
                continue
            if not first and r["url"] in urls:  # автор сменил метки у старых выпусков: новыми они от этого не стали
                db.con.execute("UPDATE episodes SET guid=? WHERE pod=? AND url=?", (r["guid"], ident, r["url"]))
                continue
            new = not first and (not r["date"] or r["date"] > now - 30 * 86400)
            fresh += new
            db.con.execute(f"INSERT INTO episodes(pod, guid, {', '.join(names)}, search, fresh, seen) VALUES(?,?,{','.join('?' * len(names))},?,?,?)", (ident, r["guid"], *values, find, int(new), now))
        gone = old - {r["guid"] for r in rows}
        if rows and gone:  # выпуск убрали из ленты: забываем, если человек его не трогал
            db.con.executemany("DELETE FROM episodes WHERE pod=? AND guid=? AND position=0 AND done=0 AND file='' AND later=0 AND last=0", [(ident, g) for g in gone])
        db.con.execute("""UPDATE pods SET title=?, author=?, descr=?, image=?, link=?, lang=?, cats=?, fund=?, fundword=?, roll=?, serial=?, etag=?, modified=?, checked=?, error='', search=?,
            newest=coalesce((SELECT max(date) FROM episodes WHERE pod=?), 0) WHERE id=?""",
                       (pod["title"], pod["author"], pod["descr"], pod["image"] or row.image, pod["link"], pod["lang"], pod["cats"], pod["fund"], pod["fundword"], pod["roll"], pod["serial"], *tags, now,
                        fold(pod["title"], pod["author"]), ident, ident))
        if pod["moved"] and same(pod["moved"]) != same(row.feed) and not db.value("SELECT 1 FROM pods WHERE feed=?", pod["moved"]):
            db.con.execute("UPDATE pods SET feed=?, etag='', modified='' WHERE id=?", (pod["moved"], ident))
        db.con.execute("COMMIT")
    except BaseException:
        db.con.execute("ROLLBACK")
        raise
    return fresh


def known(db, feed):
    """Номер подкаста с таким адресом или None."""
    exact = db.value("SELECT id FROM pods WHERE feed=?", feed)
    if exact:
        return exact
    goal = same(feed)
    return next((r.id for r in db.all("SELECT id, feed FROM pods") if same(r.feed) == goal), None)


def add(db, feed, image="", apple_="", sub=0):
    ident = known(db, feed)
    if ident:
        if sub:
            subscribe(db, ident)
        return ident
    db.run("INSERT INTO pods(feed, image, apple, sub, added) VALUES(?,?,?,?,?)", feed, image, apple_, sub, time.time())
    return db.value("SELECT id FROM pods WHERE feed=?", feed)


def subscribe(db, ident, on=True):
    db.run("UPDATE pods SET sub=?, added=? WHERE id=?", int(on), time.time(), ident)
    if not on:
        db.run("UPDATE episodes SET fresh=0 WHERE pod=?", ident)


def update(db, tell, idents=(), hours=0):
    """Все подписки сразу, по восемь лент. База пишется одним процессом, поэтому очередью."""
    from concurrent.futures import ThreadPoolExecutor
    from .db import DB
    rows = [i for i in idents] or [r.id for r in db.all("SELECT id FROM pods WHERE sub=1 AND checked<? ORDER BY checked", time.time() - hours * 3600)]
    path, total, done = db.path, 0, 0

    def one(ident):
        mine = DB(path)
        try:
            return ident, refresh(mine, ident), ""
        except net.NetError as error:
            return ident, 0, str(error)
        except Exception as error:  # одна странная лента не должна остановить остальные
            print("pods:", type(error).__name__, error, flush=True)
            return ident, 0, type(error).__name__
        finally:
            mine.con.close()
    with ThreadPoolExecutor(min(8, len(rows) or 1)) as pool:
        for ident, n, error in pool.map(one, rows):
            total, done = total + n, done + 1
            tell(pod=ident, fresh=n, error=error, part=done / len(rows))
    return total


def tidy(db, days=30):
    """Подкасты, на которые заглянули и ушли, базу не занимают."""
    for r in db.all("""SELECT id FROM pods p WHERE sub=0 AND added<? AND NOT EXISTS(SELECT 1 FROM episodes e WHERE e.pod=p.id AND (e.file!='' OR e.later>0 OR e.last>?))
        AND NOT EXISTS(SELECT 1 FROM marks m JOIN episodes e ON e.id=m.episode WHERE e.pod=p.id)""", time.time() - days * 86400, time.time() - days * 86400):
        db.run("DELETE FROM episodes WHERE pod=?", r.id)
        db.run("DELETE FROM pods WHERE id=?", r.id)


# ---- загрузка выпусков ------------------------------------------------------------------------------------
def file_name(row, pod):
    clean = lambda t, n: re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", t or "").strip(" .")[:n].strip()
    path = urllib.parse.urlsplit(row.url).path
    end = os.path.splitext(path)[1].lower()
    end = end if end[1:] in base.AUDIO | base.VIDEO else {"audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/ogg": ".ogg", "audio/opus": ".opus", "video/mp4": ".mp4"}.get(row.mime, ".mp3")
    day = time.strftime("%Y-%m-%d ", time.localtime(row.date)) if row.date else ""
    return os.path.join(PLACE, clean(pod, 60) or "podcast", f"{day}{clean(row.title, 90)} {row.id}{end}")


def download(db, ident, tell):
    """Скачать выпуск; оборванная загрузка продолжается с того же места."""
    row = db.one("SELECT e.*, p.title AS pod_title FROM episodes e JOIN pods p ON p.id=e.pod WHERE e.id=?", ident)
    if not row:
        raise net.NetError(_("Выпуска больше нет в ленте"))
    path = file_name(row, row.pod_title)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part, have = path + ".part", 0
    if os.path.exists(part):
        have = os.path.getsize(part)
    try:
        answer = net.open_url(row.url, timeout=30, headers={"Accept-Encoding": "identity", **({"Range": f"bytes={have}-"} if have else {})})
    except net.NetError as error:
        if not have or error.code != 416:
            raise
        os.unlink(part)
        have, answer = 0, net.open_url(row.url, timeout=30, headers={"Accept-Encoding": "identity"})
    with answer:
        if (answer.headers.get("Content-Type") or "").startswith("text/html"):
            raise net.NetError(_("Вместо звука сервер прислал страницу"))
        have = have if answer.status == 206 else 0
        whole, last = have + int(answer.headers.get("Content-Length") or 0), 0
        with open(part, "ab" if have else "wb") as f:
            while True:
                try:
                    block = answer.read(1 << 18)
                except OSError as error:
                    raise net.NetError(net.explain(error)) from error
                if not block:
                    break
                f.write(block)
                have += len(block)
                if time.monotonic() - last > .3:
                    last = time.monotonic()
                    tell(episode=ident, part=have / whole if whole > have else 0, bytes=have)
    if whole and have < whole:
        raise net.NetError(_("Связь прервалась, загрузка продолжится с этого места"))
    os.replace(part, path)
    db.run("UPDATE episodes SET file=?, size=? WHERE id=?", path, have, ident)
    return path


def erase(db, row):
    """Убрать скачанный файл, сам выпуск остаётся."""
    if row.file and os.path.abspath(row.file).startswith(PLACE + os.sep):
        try:
            os.unlink(row.file)
            os.rmdir(os.path.dirname(row.file))
        except OSError:
            pass
    db.run("UPDATE episodes SET file='' WHERE id=?", row.id)


# ---- описание, главы, слова ---------------------------------------------------------------------------------
STAMP = re.compile(r"(?<![\d:.])(?:(\d{1,2}):)?([0-5]?\d):([0-5]\d)(?![\d:])")


class _Notes(HTMLParser):
    """HTML автора -> разметка GTK: абзацы, списки, жирное, ссылки. Остальное выбрасываем."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.open, self.hush = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hush += 1
        elif tag in ("p", "div", "h1", "h2", "h3", "h4", "ul", "ol", "blockquote", "tr"):
            self.out.append("\n\n")
        elif tag == "br":
            self.out.append("\n")
        elif tag == "li":
            self.out.append("\n•  ")
        if tag in ("b", "strong", "h1", "h2", "h3", "h4", "i", "em"):
            mark = "i" if tag in ("i", "em") else "b"
            self.out.append(f"<{mark}>")
            self.open.append((tag, mark))
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            if href.startswith(("http://", "https://", "mailto:")) and not any(t == "a" for t, _m in self.open):
                self.out.append(f'<a href="{html.escape(href, True)}">')
                self.open.append(("a", "a"))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hush = max(0, self.hush - 1)
        spot = next((i for i in range(len(self.open) - 1, -1, -1) if self.open[i][0] == tag), None)
        if spot is not None:
            again = self.open[spot + 1:]
            for _t, mark in reversed(self.open[spot:]):
                self.out.append(f"</{mark}>")
            del self.open[spot:]
            for t, mark in again:
                if mark != "a":
                    self.out.append(f"<{mark}>")
                    self.open.append((t, mark))
        if tag in ("p", "div", "h1", "h2", "h3", "h4", "ul", "ol"):
            self.out.append("\n\n")

    def handle_data(self, data):
        if not self.hush:
            self.out.append(html.escape(re.sub(r"\s+", " ", data), False))


def notes(text, stamps=True):
    """Описание выпуска для Gtk.Label. Время вроде 12:34 становится ссылкой, по которой перематывают."""
    if not re.search(r"<\s*(?:p|br|a|div|ul|li|b|strong|em|i|h\d)\b", text or "", re.I):
        text = html.escape(html.unescape(text or ""), False).replace("\n", "<br>")
    reader = _Notes()
    reader.feed(text)
    reader.close()
    for _t, mark in reversed(reader.open):
        reader.out.append(f"</{mark}>")
    out = "".join(reader.out)
    # голые адреса и метки времени трогаем только вне ссылок
    parts = re.split(r"(<a .*?</a>|<[^>]+>)", out, flags=re.S)
    for i, part in enumerate(parts):
        if part.startswith("<"):
            continue
        part = re.sub(r"https?://[^\s<>\"]+[^\s<>\".,;:!?)»]", lambda m: f'<a href="{m[0]}">{m[0]}</a>', part)
        if stamps:
            bits = re.split(r"(<a .*?</a>)", part, flags=re.S)
            part = "".join(b if b.startswith("<a") else STAMP.sub(lambda m: f'<a href="time:{seconds(m[0]):.0f}">{m[0]}</a>', b) for b in bits)
        parts[i] = part
    out = re.sub(r"[ \t]*\n[ \t]*", "\n", "".join(parts))
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def plain(text):
    """Одной строкой, без разметки."""
    if "<" in (text or "") or "&" in (text or ""):
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", " ", html.unescape(text), flags=re.S | re.I)))
    return " ".join((text or "").split())


def brief(text, size=240):
    """Первые слова описания для списка: без времени глав и ссылок."""
    text = plain((text or "")[:1500])
    found = STAMP.search(text)
    if found and found.start() > 20:
        text = text[:found.start()]
    return re.sub(r"https?://\S+", "", text).strip(" -–—(|")[:size]


def topic_name(word):
    """Темы в лентах записаны по-английски, как в каталоге Apple."""
    return _(ENGLISH[word]) if word in ENGLISH else word


ENGLISH = {"News": "Новости", "Comedy": "Юмор", "Society & Culture": "Общество и культура", "History": "История мира", "True Crime": "Преступления", "Science": "Наука", "Technology": "Технологии", "Business": "Бизнес", "Education": "Образование",
           "Health & Fitness": "Здоровье", "Sports": "Спорт", "Music": "Музыка", "TV & Film": "Кино и ТВ", "Arts": "Искусство", "Kids & Family": "Детям", "Fiction": "Рассказы", "Leisure": "Хобби"}


def chapters_from_notes(text, duration=0):
    """Авторы чаще пишут главы прямо в описании: «12:34 О погоде». Собираем их, если похоже на список."""
    lines = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<(?:br|/p|/li|/div|/h\d|/tr)\b[^>]*>", "\n", text or "", flags=re.I))).splitlines()
    rows = []
    for line in lines:
        line = " ".join(line.split())
        found = STAMP.search(line)
        if not found or found.start() > 4 and len(line) - found.end() > 3:  # время в середине фразы - это не глава
            continue
        title = (line[:found.start()] + " " + line[found.end():])
        title = STAMP.sub("", title)
        title = re.sub(r"^[\s\-–—:.,|)(\]\[•*]+|[\s\-–—:|(\[]+$", "", title)
        if title:
            rows.append({"time": seconds(found[0]), "title": title[:160]})
    ordered = all(a["time"] < b["time"] for a, b in zip(rows, rows[1:]))
    if len(rows) < 3 or not ordered or duration and rows[-1]["time"] > duration + 5:
        return []
    return rows


def chapters(row):
    """Главы: отдельный файл, метки в ленте или список в описании. [{time, title, image, link}]"""
    if row["map"]:
        try:
            out = []
            for c in _kept(row["map"], 24).get("chapters") or []:
                if c.get("toc") is not False and c.get("title"):
                    start = c.get("startTime")
                    out.append({"time": seconds(start) if isinstance(start, str) else float(start or 0), "title": str(c["title"]).strip()[:160], "image": c.get("img") or "", "link": c.get("url") or ""})
            if out:
                return sorted(out, key=lambda c: c["time"])
        except (net.NetError, ValueError, TypeError, AttributeError) as error:
            print("chapters:", type(error).__name__, error)
    if row["marks"]:
        try:
            return sorted((c for c in json.loads(row["marks"]) if c["title"]), key=lambda c: c["time"])
        except (ValueError, KeyError, TypeError):
            pass
    return chapters_from_notes(row["descr"], row["duration"] or 0)


def transcript(url):
    """Расшифровка от автора: SRT, WebVTT или JSON -> [(секунда, фраза)]."""
    path = cache_path("lyrics", "pod-" + key(url))
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = net.fetch(url, timeout=20, limit=20 << 20).decode("utf-8-sig", "replace")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return read_words(text)


def read_words(text):
    rows = []
    if text.lstrip().startswith("{"):
        try:
            for s in json.loads(text).get("segments") or []:
                rows.append((float(s.get("startTime") or 0), " ".join(str(s.get("body") or "").split()), s.get("speaker") or ""))
        except (ValueError, TypeError, AttributeError):
            return []
    else:
        for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
            found = re.search(r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->.*\n([\s\S]*)", block)
            if found:
                who = re.search(r"<v(?:\.[\w.]+)?\s+([^>]+)>", found[2])
                rows.append((seconds(found[1].replace(",", ".")), plain(found[2]), who[1] if who else ""))
    # по одному-два слова читать нельзя: склеиваем в предложения
    out = []
    for start, body, who in rows:
        if not body:
            continue
        if out and out[-1][2] == who and len(out[-1][1]) < 90 and start - out[-1][0] < 12 and not re.search(r"[.!?…]$", out[-1][1]):
            out[-1][1] += " " + body
        else:
            out.append([start, body, who])
    names = {w for _s, _b, w in out if w}
    last = ""
    done = []
    for start, body, who in out:
        done.append((start, f"{who}: {body}" if len(names) > 1 and who and who != last else body))
        last = who
    return done


# ---- перенос подписок ----------------------------------------------------------------------------------------
def opml_read(data):
    """Адреса лент из файла другой программы."""
    root = _tree_opml(data)
    out, seen = [], set()
    for o in root.iter("outline"):
        url = (o.get("xmlUrl") or o.get("xmlurl") or "").strip()
        if url.startswith(("http://", "https://")) and same(url) not in seen:
            seen.add(same(url))
            out.append((url, o.get("title") or o.get("text") or ""))
    return out


def _tree_opml(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        try:
            return ET.fromstring(re.sub(rb"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", b"&amp;", data))
        except ET.ParseError as error:
            raise net.NetError(_("Это не файл подписок OPML")) from error


def opml_write(db):
    root = ET.Element("opml", version="2.0")
    ET.SubElement(ET.SubElement(root, "head"), "title").text = "Mediaris"
    body = ET.SubElement(root, "body")
    for r in db.all("SELECT * FROM pods WHERE sub=1 ORDER BY title COLLATE NOCASE"):
        ET.SubElement(body, "outline", type="rss", text=r.title or r.feed, title=r.title or r.feed, xmlUrl=r.feed, htmlUrl=r.link or "")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


# ---- для главной и помощника ------------------------------------------------------------------------------------
JOIN = "SELECT e.*, p.title AS pod_title, p.image AS pod_image, p.speed AS pod_speed, p.head AS pod_head, p.tail AS pod_tail, p.sub AS pod_sub FROM episodes e JOIN pods p ON p.id=e.pod "


def going(db, limit=12):
    return db.all(JOIN + "WHERE e.position>30 AND e.done=0 AND p.sub<5 ORDER BY e.last DESC LIMIT ?", limit)


def fresh(db, limit=60, most=0):
    """Новое в подписках: ещё не начатое и не прослушанное. most - не длиннее стольких секунд."""
    return db.all(JOIN + "WHERE p.sub=1 AND e.done=0 AND e.position<=30 AND e.date>? AND e.kind!='trailer'" + (" AND e.duration BETWEEN 60 AND ?" if most else "") + " ORDER BY e.date DESC LIMIT ?",
                  time.time() - 45 * 86400, *([most] if most else []), limit)


def fitting(db, minutes):
    """«Есть полчаса»: набор выпусков, который поместится в это время. Сначала начатое, потом новое, по одному от подкаста."""
    room, out, used = minutes * 60, [], set()
    for r in [*going(db, 20), *fresh(db, 200)]:
        left = (r.duration or 0) - (r.position if r.position > 30 else 0)
        if 60 < left <= room * 1.06 and r.pod not in used:
            out.append(r)
            used.add(r.pod)
            room -= left
        if room < 240:
            break
    return out
