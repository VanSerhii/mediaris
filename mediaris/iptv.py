"""Телевидение: списки M3U, Xtream Codes, программа XMLTV, архив передач."""
import gzip
import io
import json
import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from calendar import timegm

from . import net
from .base import VIDEO, _, ext, fold, key

_ATTR = re.compile(r'([\w-]+)=("([^"]*)"|([^\s",]+))')


def _head(line):
    """#EXTINF:-1 a="b, c" d="e",Имя, с запятой -> (атрибуты, имя)."""
    quoted, cut = False, -1
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == "," and not quoted:
            cut = i
            break
    if cut < 0:
        cut = line.rfind(",")
    head, name = (line[:cut], line[cut + 1:]) if cut >= 0 else (line, "")
    return {m[1].lower(): m[3] if m[3] is not None else m[4] for m in _ATTR.finditer(head)}, name.strip()


def parse_m3u(text):
    """Возвращает (общие сведения, каналы)."""
    info, items = {"epg": ""}, []
    default = {}
    attrs, name, group, headers = {}, "", "", {}
    for line in io.StringIO(text.lstrip("\ufeff")):
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            upper = line[:12].upper()
            if upper.startswith("#EXTM3U"):
                default = _head(line + ",")[0]
                info["epg"] = (default.get("x-tvg-url") or default.get("url-tvg") or "").split(",")[0].strip()
            elif upper.startswith("#EXTINF"):
                attrs, name = _head(line)
                headers = {}
            elif upper.startswith("#EXTGRP:"):
                group = line[8:].strip()
            elif upper.startswith("#EXTVLCOPT:"):
                option, _s, value = line[11:].partition("=")
                label = {"http-user-agent": "User-Agent", "http-referrer": "Referer", "http-origin": "Origin"}.get(
                    option.strip().lower())
                if label:
                    headers[label] = value.strip().strip('"')
            continue
        url, _s, extra = line.partition("|")
        for part in extra.split("&") if extra else ():
            label, _s, value = part.partition("=")
            if label.lower() in ("user-agent", "referer", "referrer", "origin"):
                headers[{"user-agent": "User-Agent", "origin": "Origin"}.get(label.lower(), "Referer")] = \
                    urllib.parse.unquote(value)
        title = name or attrs.get("tvg-name") or os.path.basename(url)
        catchup = (attrs.get("catchup") or attrs.get("catchup-type") or default.get("catchup") or "").lower()
        days = attrs.get("catchup-days") or attrs.get("tvg-rec") or attrs.get("timeshift") \
            or default.get("catchup-days") or ""
        days = int(days) if days.isdigit() else 0
        if days and not catchup:
            catchup = "auto"  # глубина есть, а способ не назван: узнаем при первом просмотре
        number = attrs.get("tvg-chno") or attrs.get("ch-number") or ""
        items.append({
            "name": title, "grp": attrs.get("group-title", "").split(";")[0].strip() or group, "url": url,
            "logo": attrs.get("tvg-logo") or attrs.get("logo") or "", "tvg": attrs.get("tvg-id") or "",
            "tvg_name": attrs.get("tvg-name") or "", "num": int(number) if number.isdigit() else 0,
            "catchup": catchup, "days": days if catchup else 0,
            "template": attrs.get("catchup-source") or default.get("catchup-source") or "",
            "headers": headers, "kind": "movie" if _is_film(url, attrs) else "live"})
        attrs, name, headers = {}, "", {}
    return info, items


def _is_film(url, attrs):
    path = urllib.parse.urlsplit(url).path
    return "/movie/" in path or "/series/" in path or attrs.get("tvg-type", "") in ("movie", "movies", "vod") \
        or ext(path) in VIDEO - {"ts", "m2ts"}


# ---- Xtream Codes ----------------------------------------------------------

class Xtream:
    def __init__(self, url, user, password, agent=""):
        parts = urllib.parse.urlsplit(url if "://" in url else "http://" + url)
        self.root = f"{parts.scheme}://{parts.netloc}"
        self.user, self.password, self.agent = user, password, agent

    def api(self, **query):
        return net.fetch_json(f"{self.root}/player_api.php?" + urllib.parse.urlencode(
            {"username": self.user, "password": self.password, **query}), self.agent, 60)

    def path(self, kind, ident, suffix):
        q = lambda s: urllib.parse.quote(str(s), safe="")
        return f"{self.root}/{kind}/{q(self.user)}/{q(self.password)}/{ident}.{suffix}"

    @property
    def epg(self):
        return f"{self.root}/xmltv.php?" + urllib.parse.urlencode({"username": self.user, "password": self.password})

    def login(self):
        data = self.api()
        info = data.get("user_info") if isinstance(data, dict) else None
        if not info or str(info.get("auth", 1)) == "0":
            raise net.NetError(_("Сервер не принял логин или пароль"))
        return {"until": int(info.get("exp_date") or 0), "status": info.get("status") or "",
                "limit": int(info.get("max_connections") or 0)}

    def load(self):
        about, items = self.login(), []
        for kind, what, cats in (("live", "get_live_streams", "get_live_categories"),
                                 ("movie", "get_vod_streams", "get_vod_categories"),
                                 ("series", "get_series", "get_series_categories")):
            try:
                names = {str(c.get("category_id")): c.get("category_name") or "" for c in self.api(action=cats) or []}
                rows = self.api(action=what) or []
            except net.NetError:
                if kind == "live":
                    raise
                continue
            for row in rows if isinstance(rows, list) else rows.values():
                ident = row.get("series_id") if kind == "series" else row.get("stream_id")
                if ident is None:
                    continue
                suffix = "ts" if kind == "live" else row.get("container_extension") or "mp4"
                archive = kind == "live" and str(row.get("tv_archive") or 0) == "1"
                items.append({
                    "name": str(row.get("name") or ident), "grp": names.get(str(row.get("category_id")), ""),
                    "url": f"xtream-series:{ident}" if kind == "series" else self.path(kind, ident, suffix),
                    "logo": row.get("stream_icon") or row.get("cover") or "", "tvg": row.get("epg_channel_id") or "",
                    "tvg_name": "", "num": int(row.get("num") or 0), "catchup": "xc" if archive else "",
                    "days": int(row.get("tv_archive_duration") or 0) if archive else 0, "template": "",
                    "headers": {}, "kind": kind, "ident": f"{kind}{ident}"})
        return about, items

    def seasons(self, ident):
        data = self.api(action="get_series_info", series_id=ident)
        info = data.get("info") or {}
        info = info if isinstance(info, dict) else {}
        seasons, raw = {}, data.get("episodes") or {}
        groups = raw.items() if isinstance(raw, dict) else enumerate(raw, 1)
        for number, rows in groups:
            seasons[int(number)] = [{
                "title": e.get("title") or f"{_('Серия')} {e.get('episode_num')}", "episode": int(e.get("episode_num") or 0),
                "url": self.path("series", e.get("id"), e.get("container_extension") or "mp4")} for e in rows]
        return {"plot": info.get("plot") or "", "cover": info.get("cover") or "", "seasons": seasons}


# ---- обновление источника --------------------------------------------------

def load_source(source):
    if source.kind == "xtream":
        server = Xtream(source.url, source.user, source["pass"], source.ua)
        about, items = server.load()
        return about, items, source.epg_url or server.epg
    if "://" in source.url and not source.url.startswith("file://"):
        data = net.fetch(source.url, source.ua, 60)
    else:
        path = urllib.parse.unquote(source.url[7:]) if source.url.startswith("file://") else source.url
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as error:
            raise net.NetError(_("Файл списка не читается")) from error
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1251", "replace")
    if "#EXT" not in text[:4000].upper():
        raise net.NetError(_("По этому адресу не список M3U"))
    info, items = parse_m3u(text)
    return {}, items, source.epg_url or info["epg"]


def refresh(db, source, tell=lambda **k: None):
    try:
        about, items, epg = load_source(source)
        if not items:
            raise net.NetError(_("В списке нет ни одного канала"))
    except net.NetError as error:
        db.run("UPDATE sources SET error=? WHERE id=?", str(error), source.id)
        raise
    seen, rows = {}, []
    for number, item in enumerate(items, 1):
        # адреса меняются от обновления к обновлению; узнаём канал по имени, чтобы избранное не терялось
        ident = item.get("ident") or key(f"{item['kind']}|{fold(item['name'])}|{item['tvg']}")
        seen[ident] = seen.get(ident, 0) + 1
        if seen[ident] > 1:
            ident += f"#{seen[ident]}"
        rows.append((source.id, ident, item["kind"], item["num"] or number, item["name"], item["grp"], item["logo"],
                     item["url"], item["tvg"], item["catchup"], item["days"], item["template"],
                     json.dumps(item["headers"]) if item["headers"] else "", ext(item["url"]),
                     fold(item["name"], item["tvg_name"])))
    db.run("BEGIN IMMEDIATE")
    try:
        old = {r.ident for r in db.all("SELECT ident FROM channels WHERE source=?", source.id)}
        db.con.executemany("""INSERT INTO channels(source,ident,kind,num,name,grp,logo_list,url,tvg,catchup,days,template,
            headers,ext,search) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source,ident) DO UPDATE SET
            kind=excluded.kind,num=excluded.num,name=excluded.name,grp=excluded.grp,logo_list=excluded.logo_list,
            url=excluded.url,tvg=excluded.tvg,catchup=excluded.catchup,days=excluded.days,
            template=excluded.template,headers=excluded.headers,ext=excluded.ext,search=excluded.search,alive=-1""", rows)
        # архив, который программа нашла сама: список о нём молчит
        db.run("UPDATE channels SET catchup='auto', days=arc WHERE source=? AND arc>0 AND catchup=''", source.id)
        gone = old - {r[1] for r in rows}
        db.con.executemany("DELETE FROM channels WHERE source=? AND ident=?", [(source.id, i) for i in gone])
        db.run("UPDATE sources SET updated=?, error='', epg_url=?, info=? WHERE id=?", time.time(), epg,
               json.dumps(about), source.id)
        db.join_logos()
        db.run("COMMIT")
    except BaseException:
        db.run("ROLLBACK")
        raise
    tell(stage="list", total=len(rows))
    return len(rows)


# ---- программа передач -----------------------------------------------------

def stamp(text):
    """20261224180000 +0300 -> секунды."""
    text = (text or "").strip()
    digits = re.match(r"\d{8,14}", text)
    if not digits:
        return 0
    digits = digits[0].ljust(14, "0")
    try:
        moment = timegm(time.strptime(digits, "%Y%m%d%H%M%S"))
    except ValueError:
        return 0
    zone = re.search(r"([+-])(\d\d):?(\d\d)", text[8:])
    if zone:
        moment -= (1 if zone[1] == "+" else -1) * (int(zone[2]) * 3600 + int(zone[3]) * 60)
    return moment


def plain(name):
    """Имя канала для сопоставления: «Первый канал HD (+2)» -> «первый канал»."""
    name = re.sub(r"\(.*?\)|\[.*?\]", " ", fold(name))
    name = re.sub(r"\b(hd|fhd|uhd|4k|sd|hevc|h265|orig|50 ?fps|tv|тв)\b", " ", name)
    return re.sub(r"[\W_]+", "", name)


def load_epg(db, source, tell=lambda **k: None, past=7, ahead=8):
    url = source.epg_url
    if not url:
        return 0
    if "://" in url and not url.startswith("file://"):
        data = net.fetch(url, source.ua, 120, 500 << 20)
        stream = io.BytesIO(data)
    else:
        stream = open(url.removeprefix("file://"), "rb")
        if stream.read(2) == b"\x1f\x8b":
            stream = gzip.open(stream.name)
        else:
            stream.seek(0)
    wanted, by_name = {}, {}
    for row in db.all("SELECT id, name, tvg FROM channels WHERE source=? AND kind='live'", source.id):
        if row.tvg:
            wanted.setdefault(row.tvg.casefold(), []).append(row.id)
        by_name.setdefault(plain(row.name), []).append(row.id)
    now = time.time()
    first, last = now - past * 86400, now + ahead * 86400
    linked, icons, rows, total = {}, {}, [], 0
    db.run("BEGIN IMMEDIATE")
    try:
        db.run("DELETE FROM epg WHERE source=?", source.id)
        insert = "INSERT INTO epg VALUES(?,?,?,?,?,?,?)"
        parents = []
        for event, node in ET.iterparse(stream, ("start", "end")):
            if event == "start":
                if not parents:
                    parents.append(node)
                continue
            tag = node.tag
            if tag == "channel":
                ident = node.get("id") or ""
                hits = list(wanted.get(ident.casefold(), []))
                for label in node.findall("display-name"):
                    hits += by_name.get(plain(label.text or ""), [])
                if hits:
                    linked[ident] = hits
                    icon = node.find("icon")
                    if icon is not None and (icon.get("src") or "").startswith("http"):
                        icons[ident] = icon.get("src").strip()
                parents[0].clear()
            elif tag == "programme":
                ident = node.get("channel") or ""
                if ident in linked or ident.casefold() in wanted:
                    linked.setdefault(ident, wanted.get(ident.casefold(), []))
                    begin, end = stamp(node.get("start")), stamp(node.get("stop"))
                    if begin and (end or begin) > first and begin < last:
                        text = lambda name: (node.findtext(name) or "").strip()
                        rows.append((source.id, f"{source.id}:{ident}", begin, end or begin + 3600, text("title"),
                                     text("desc")[:1500], text("category")))
                parents[0].clear()
                if len(rows) >= 5000:
                    total += len(rows)
                    db.con.executemany(insert, rows)
                    rows.clear()
                    tell(stage="epg", done=total)
        db.con.executemany(insert, rows)
        total += len(rows)
        db.run("UPDATE channels SET epg='' WHERE source=?", source.id)
        exact = [(f"{source.id}:{i}", c) for i, hits in linked.items() for c in hits]
        # точное совпадение по коду важнее совпадения по имени
        exact.sort(key=lambda pair: pair[1] in wanted.get(pair[0].split(":", 1)[1].casefold(), []))
        db.con.executemany("UPDATE channels SET epg=? WHERE id=?", exact)
        db.con.executemany("UPDATE channels SET logo_epg=? WHERE id=?",
                           [(icons[e.split(":", 1)[1]], c) for e, c in exact if e.split(":", 1)[1] in icons])
        db.join_logos()
        db.run("UPDATE sources SET epg_updated=? WHERE id=?", now, source.id)
        db.run("COMMIT")
    except ET.ParseError as error:
        db.run("ROLLBACK")
        raise net.NetError(_("Программа передач повреждена")) from error
    except BaseException:
        db.run("ROLLBACK")
        raise
    finally:
        stream.close()
    return total


# ---- архив -----------------------------------------------------------------

def _fill(template, start, stop):
    now = int(time.time())
    length = int(stop - start)
    words = {"start": start, "utc": start, "end": stop, "utcend": stop, "now": now, "lutc": now, "timestamp": now,
             "duration": length, "offset": now - start}
    begin = time.gmtime(start)

    def swap(match):
        name = match[1]
        if name in words:
            return str(int(words[name]))
        base, _s, arg = name.partition(":")
        if base in words and arg:
            if arg.isdigit() and int(arg):  # {duration:60} - в минутах
                return str(int(words[base]) // int(arg))
            moment = time.gmtime(words[base])
            return "".join({"Y": "%Y", "m": "%m", "d": "%d", "H": "%H", "M": "%M", "S": "%S"}.get(c) and
                           time.strftime("%" + c, moment) or c for c in arg)
        return time.strftime("%" + name, begin) if name in ("Y", "m", "d", "H", "M", "S") else match[0]
    return re.sub(r"\$?\{([\w]+(?::[^}]*)?)\}", swap, template)


MODES = ("shift", "flussonic", "archive", "video", "abs")


def archive_url(channel, start, stop, mode=""):
    """Адрес записи прошедшей передачи или пустая строка. mode - способ, найденный find_archive."""
    kind, url = channel.catchup, channel.url
    if mode and kind in ("", "auto", "shift"):
        kind = mode
    start, stop = int(start), int(stop)
    if not kind or start < time.time() - max(1, channel.days) * 86400:
        return ""
    now = int(time.time())
    length = stop - start
    if kind in ("default",) and channel.template:
        return _fill(channel.template, start, stop)
    if kind == "append" or (kind not in ("xc", "flussonic", "fs", "shift") and channel.template):
        extra = _fill(channel.template or "?utc=${start}&lutc=${timestamp}", start, stop)
        return extra if "://" in extra else url + (extra.replace("?", "&", 1) if "?" in url else extra)
    if kind == "xc":
        found = re.match(r"(https?://[^/]+)/(?:live/)?([^/]+)/([^/]+)/(\d+)(?:\.\w+)?$", url)
        if not found:
            return ""
        root, user, password, ident = found.groups()
        moment = time.strftime("%Y-%m-%d:%H-%M", time.localtime(start))
        return f"{root}/timeshift/{user}/{password}/{max(1, length // 60)}/{moment}/{ident}.ts"
    if kind in ("archive", "video", "abs"):
        base, _s, query = url.partition("?")
        found = re.match(r"(.*/)[^/]*\.m3u8$", base)
        name = f"timeshift_abs-{start}" if kind == "abs" else f"{kind}-{start}-{length}"
        return f"{found[1]}{name}.m3u8{'?' + query if query else ''}" if found else ""
    if kind in ("flussonic", "fs", "flussonic-ts", "flussonic-hls"):
        base, _s, query = url.partition("?")
        query = "?" + query if query else ""
        found = re.match(r"(.*/)([^/]*)\.(m3u8|ts)$", base)
        if found:
            name = found[2] if found[2] not in ("index", "mpegts", "video") else "index"
            if found[3] == "ts":
                return f"{found[1]}timeshift_abs-{start}.ts{query}"
            return f"{found[1]}{name}-{start}-{length}.m3u8{query}"
        return ""
    return url + ("&" if "?" in url else "?") + f"utc={start}&lutc={now}"


def _segments(url, agent, headers, deep=0):
    """Имена кусков и время начала из списка HLS; для потока без списка - None."""
    with net.open_url(url, agent, 10, headers) as answer:
        try:
            head = answer.read(7)
            if head != b"#EXTM3U":
                if head[:1] == b"\x47":
                    return None
                raise net.NetError(_("Сервер прислал непонятный ответ"))
            text = answer.read(4 << 20).decode("utf-8", "replace")
        except OSError as error:
            raise net.NetError(net.explain(error)) from error
        base = answer.geturl()
    lines = [line.strip() for line in text.splitlines()]
    names = [line for line in lines if line and not line.startswith("#")]
    if "#EXT-X-STREAM-INF" in text and names and deep < 2:
        return _segments(urllib.parse.urljoin(base, names[0]), agent, headers, deep + 1)
    number = next((line.split(":", 1)[1] for line in lines if line.startswith("#EXT-X-MEDIA-SEQUENCE:")), "")
    return [n.split("?")[0] for n in names], number


def works(channel, start, stop, mode, agent="", live=None):
    """Отдаёт ли сервер запись этим способом. Ответ прямым эфиром записью не считается."""
    url = archive_url(channel, start, stop, mode)
    if not url:
        return False
    headers = json.loads(channel.headers) if channel.headers else {}
    try:
        got = _segments(url, agent, headers)
    except net.NetError:
        return False
    if got is None:
        return mode not in ("shift", "auto") or bool(channel.days)  # сплошной поток: верим списку каналов
    if not got[0]:
        return False
    if live is None:
        try:
            live = _segments(channel.url, agent, headers)
        except net.NetError:
            live = ([], "")
    # список архива может тянуться до «сейчас», поэтому важно, с какого куска он начинается
    return not live or got[0][0] not in live[0] and not (got[1] and got[1] == live[1] and got[1] not in ("0", "1"))


def find_archive(channel, start, stop, agent="", first=""):
    """Подбирает способ, которым сервер отдаёт архив: (способ, глубина в днях) или ("", 0). Работает в фоне."""
    row = Like(channel, days=max(channel.days or 0, 8))
    for mode in dict.fromkeys(([first] if first else []) + list(MODES)):
        if works(row, start, stop, mode, agent):
            if channel.days:
                return mode, channel.days
            for days in (7, 5, 3, 2):
                moment = int(time.time()) - days * 86400 + 3600
                if works(row, moment, moment + 1800, mode, agent):
                    return mode, days
            return mode, 1
    return "", 0


class Like:
    """Строка канала с подменёнными полями."""

    def __init__(self, row, **new):
        self.__dict__.update({k: row[k] for k in row.keys()} | new)
