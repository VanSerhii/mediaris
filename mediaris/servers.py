"""Домашние серверы и общие папки: Plex, Jellyfin, Emby, Navidrome (Subsonic), DLNA, SMB/NFS/SFTP/FTP/WebDAV.

Каждый сервер отдаёт одно и то же: libraries(), home(), browse(), children(), details(), search(), stream(), report(), mark().
Всё здесь ходит в сеть, поэтому вызывается только из фоновых потоков."""
import calendar
import hashlib
import json
import os
import re
import secrets
import socket
import struct
import threading
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from . import base, net
from .base import AUDIO, VIDEO, _, ext, film_name
from .net import NetError

APP, VERSION = "Mediaris", "1.4"
KINDS = {  # вид: (название, цвета, буква, порт)
    "plex": ("Plex", ("#e5a00d", "#f7c948"), "P", 32400), "jellyfin": ("Jellyfin", ("#aa5cc3", "#00a4dc"), "J", 8096),
    "emby": ("Emby", ("#3aa13a", "#7bd66f"), "E", 8096), "subsonic": ("Navidrome · Subsonic", ("#0f7ad8", "#54c1ff"), "N", 4533),
    "dlna": ("DLNA", ("#ef5b3c", "#ffa24d"), "D", 0), "lampac": ("Lampac", ("#7b5cff", "#ff5c8a"), "L", 9118),
    "share": ("Общая папка", ("#4f6bed", "#8ea2ff"), "", 0)}
QUALITIES = [(0, "Как в файле"), (20, "20 Мбит/с"), (8, "8 Мбит/с"), (4, "4 Мбит/с"), (2, "2 Мбит/с")]
SORTS = ("added", "title", "year", "rating")
WHOLE = ("movie", "episode", "video")


def moment(text):
    """«2026-12-24T19:03:11.1234567Z» -> секунды."""
    try:
        return calendar.timegm(time.strptime((text or "")[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0


class Item(dict):
    """Фильм, серия, альбом, папка... Чего сервер не сказал, то пусто."""

    def __getattr__(self, name):
        return self.get(name)

    @property
    def ref(self):
        return f"net:{self.get('server')}:{self.get('id')}"

    @property
    def playable(self):
        return self.get("type") in WHOLE


def number(value, kind=int):
    try:
        return kind(value or 0)
    except (TypeError, ValueError):
        return kind(0)


def youtube(url):
    """Ключ ролика из ссылки YouTube."""
    found = re.search(r"(?:[?&]v=|youtu\.be/|/embed/|/shorts/|/live/)([\w-]{11})", url or "")
    return found[1] if found else ""


def sharp(width, height, hdr=False):
    name = "8K" if width > 5000 else "4K" if width > 3000 else "HD" if width > 1100 else ""
    return f"{name} HDR".strip() if hdr else name


class Server:
    kind = ""
    reports = False   # сервер сам помнит место остановки
    sorts = SORTS
    searches = True

    def __init__(self, row, client=""):
        row = dict(row)
        self.id, self.name, self.url = row.get("id"), row.get("name") or "", (row.get("url") or "").rstrip("/")
        self.user, self.token = row.get("user") or "", row.get("token") or ""
        extra = row.get("extra") or {}
        self.extra = json.loads(extra) if isinstance(extra, str) else dict(extra)
        self.client = client or "mediaris"
        self.state, self.ms = "", 0       # "on", "off"
        self.problem, self.twin = "", False  # twin: подключён ещё один сервер такого же вида
        if self.extra.get("loose"):
            net.trusted.add(urllib.parse.urlsplit(self.url).netloc)

    def item(self, **fields):
        return Item(server=self.id, kind=self.kind, **fields)

    def check(self):
        """Отвечает ли сервер и за сколько миллисекунд."""
        start = time.monotonic()
        try:
            self.ping()
            self.state, self.problem = "on", ""
        except NetError as error:
            self.state, self.problem = "off", str(error)
        self.ms = max(1, round((time.monotonic() - start) * 1000))
        return self.state == "on"

    def ping(self):
        raise NotImplementedError

    def home(self):
        return []

    def details(self, item):
        return item

    def search(self, _text):
        return []

    @property
    def title(self):
        """Как называть сервер на экране. Имя вроде My_Nas никому не нужно: пока вы не назвали сервер сами, пишем просто Jellyfin или Plex."""
        if self.kind in ("share", "dlna") or self.extra.get("named"):
            return self.name
        name = _(KINDS[self.kind][0])
        return f"{name} · {self.extra.get('login') or urllib.parse.urlsplit(self.url).hostname or self.name}" if self.twin else name

    def find(self, text):
        return self.search(text)

    def collection(self, _film):
        """Все части фильма. Знает только каталог Lampac."""
        return []

    def genres(self):
        return []

    def moving(self, item):
        """Видео для афиши: трейлер, который лежит на самом сервере, иначе сцены из фильма."""
        found = self.trailer(Item({**item, "tube": ""}))
        return found if found and found[0] != "yt" else None

    def trailer(self, item):
        """Трейлер: ("yt", ключ YouTube), ("file", адрес) или ("scenes", адрес) - короткие сцены из самого фильма."""
        if item["type"] == "show":
            item = next(iter(self.children(item)), None)
        return ("scenes", self.stream(item)) if item else None

    def extras(self, _item):
        """Внешние субтитры и отметки заставок: (подписи, отметки)."""
        return [], []

    def report(self, item, state, position, duration):
        pass

    def mark(self, item, seen):
        pass

    def stream(self, item, quality=0, start=0):
        return item.get("url") or ""


# ---- Plex --------------------------------------------------------------------

def plex_headers(client, token=""):
    head = {"Accept": "application/json", "X-Plex-Client-Identifier": client, "X-Plex-Product": APP, "X-Plex-Version": VERSION,
            "X-Plex-Platform": "Linux", "X-Plex-Device": "Linux", "X-Plex-Device-Name": socket.gethostname()}
    return {**head, "X-Plex-Token": token} if token else head


class PlexLogin:
    """Вход через сайт Plex: программа не видит пароля, а только ждёт разрешения."""
    BASE = "https://plex.tv/api/v2"

    def __init__(self, client):
        self.client = client
        body = urllib.parse.urlencode({"strong": "true"}).encode()
        data = json.loads(net.fetch(self.BASE + "/pins", headers=plex_headers(client), data=body, timeout=15))
        self.id, self.code = data["id"], data["code"]

    @property
    def page(self):
        return "https://app.plex.tv/auth#?" + urllib.parse.urlencode(
            {"clientID": self.client, "code": self.code, "context[device][product]": APP, "context[device][platform]": "Linux"})

    def token(self):
        data = json.loads(net.fetch(f"{self.BASE}/pins/{self.id}", headers=plex_headers(self.client), timeout=15))
        return data.get("authToken") or ""

    def servers(self, token):
        """Все серверы учётной записи: свои и те, которыми с вами поделились."""
        data = json.loads(net.fetch(self.BASE + "/resources?includeHttps=1&includeRelay=1", timeout=20,
                                    headers=plex_headers(self.client, token)))
        out = []
        for r in data:
            if "server" in (r.get("provides") or "").split(","):
                links = [(c["uri"], bool(c.get("local")), bool(c.get("relay"))) for c in r.get("connections") or []]
                links += [(f"http://{c['address']}:{c['port']}", True, False) for c in r.get("connections") or []
                          if c.get("local") and not r.get("httpsRequired")]
                out.append({"kind": "plex", "name": r.get("name") or "Plex", "token": r.get("accessToken") or token, "url": "",
                            "extra": {"machine": r.get("clientIdentifier") or "", "links": links, "owned": bool(r.get("owned"))}})
        return out


class Plex(Server):
    kind, reports = "plex", True
    ORDER = {"added": "addedAt:desc", "title": "titleSort:asc", "year": "year:desc", "rating": "audienceRating:desc"}

    def get(self, path, timeout=20, **query):
        text = f"?{urllib.parse.urlencode(query)}" if query else ""
        data = net.fetch(self.url + path + text, headers=plex_headers(self.client, self.token), timeout=timeout)
        try:
            return (json.loads(data) if data.strip() else {}).get("MediaContainer") or {}
        except ValueError as error:
            raise NetError(_("Сервер прислал непонятный ответ")) from error

    def choose(self):
        """Из адресов сервера берёт лучший: сначала домашняя сеть, потом интернет, ретранслятор Plex - последним."""
        links = self.extra.get("links") or []

        def ask(link):
            try:
                net.fetch(link[0] + "/identity", headers=plex_headers(self.client), timeout=4, limit=1 << 16)
                return link
            except NetError:
                return None
        with ThreadPoolExecutor(12) as pool:
            good = [link for link in pool.map(ask, links) if link]
        if good:
            self.url = min(good, key=lambda k: (k[2], not k[1], not k[0].startswith("https")))[0].rstrip("/")
        return bool(good)

    def ping(self):
        try:
            if not self.url:
                raise NetError("")
            self.get("/library/sections", 6)
        except NetError as error:
            if error.code or not self.choose():  # дома и в гостях адрес у сервера разный
                raise error if str(error) else NetError(_("Сервер не отвечает ни по одному адресу"))
            self.get("/library/sections", 10)

    def image(self, path, w, h, kind=""):
        if not path:
            return ""
        return f"{self.url}/photo/:/transcode?" + urllib.parse.urlencode(
            {"width": w, "height": h, "minSize": 1, "upscale": 0, "url": path, "X-Plex-Token": self.token, **({"format": kind} if kind else {})})

    def parse(self, m):
        kind = {"clip": "video"}.get(m.get("type"), m.get("type") or "folder")
        media = (m.get("Media") or [{}])[0]
        part = (media.get("Part") or [{}])[0]
        streams = part.get("Stream") or []
        hdr = any(s.get("colorTrc") in ("smpte2084", "arib-std-b67") for s in streams)
        width = number(media.get("width")) or {"4k": 3840, "1080": 1920, "720": 1280}.get(str(media.get("videoResolution")), 0)
        plays, whole, seen = number(m.get("viewCount")), number(m.get("leafCount")), number(m.get("viewedLeafCount"))
        clip = next((p.get("key") for e in (m.get("Extras") or {}).get("Metadata") or [] if e.get("subtype") == "trailer" or e.get("extraType") == 1
                     for v in e.get("Media") or [] for p in v.get("Part") or [] if str(p.get("key")).startswith("/library/")), "")
        poster = m.get("thumb") if kind != "episode" else m.get("grandparentThumb") or m.get("thumb")
        return self.item(
            id=str(m.get("ratingKey") or ""), type=kind, title=m.get("title") or "", year=number(m.get("year")),
            duration=number(m.get("duration")) / 1000, position=number(m.get("viewOffset")) / 1000,
            watched=bool(whole and seen >= whole) if kind in ("show", "season") else plays > 0 and not m.get("viewOffset"),
            n=whole or number(m.get("childCount")), seen=seen, summary=m.get("summary") or "",
            rating=number(m.get("audienceRating") or m.get("rating"), float), age=m.get("contentRating") or "",
            genres=[g["tag"] for g in m.get("Genre") or []], makers=[g["tag"] for g in m.get("Director") or [] if g.get("tag")][:3], cast=[(r.get("tag") or "", r.get("role") or "", self.image(r.get("thumb"), 240, 360)) for r in m.get("Role") or []][:20],
            tmdb=next((g["id"][7:] for g in m.get("Guid") or [] if str(g.get("id")).startswith("tmdb://")), ""), clip=clip,
            logo=self.image(next((i.get("url") for i in m.get("Image") or [] if i.get("type") == "clearLogo"), ""), 640, 260, "png"),
            show=m.get("grandparentTitle") or (m.get("parentTitle") if kind == "season" else "") or "",
            showid=str(m.get("grandparentRatingKey") or (m.get("parentRatingKey") if kind == "season" else "") or ""),
            season=number(m.get("parentIndex") if kind == "episode" else m.get("index")),
            episode=number(m.get("index")) if kind == "episode" else 0, track=number(m.get("index")) if kind == "track" else 0,
            artist=m.get("grandparentTitle") if kind == "track" else m.get("parentTitle") if kind == "album" else "",
            album=m.get("parentTitle") if kind == "track" else "", quality=sharp(width, 0, hdr),
            codec=(media.get("videoCodec") or media.get("audioCodec") or "").upper(), size=number(part.get("size")),
            added=number(m.get("addedAt")), part=part.get("key") or "",
            cover=self.image(poster or m.get("parentThumb"), 400, 600 if kind in ("movie", "show", "season", "episode") else 400),
            wide=self.image(m.get("thumb") if kind in ("episode", "video") else m.get("art") or m.get("thumb"), 640, 360),
            back=self.image(m.get("art") or m.get("grandparentArt"), 1280, 720))

    def page(self, path, start=0, size=100, **query):
        query |= {"X-Plex-Container-Start": start, "X-Plex-Container-Size": size}
        data = self.get(path, **query)
        rows = [self.parse(m) for m in data.get("Metadata") or []]
        return rows, number(data.get("totalSize")) or number(data.get("size")) or len(rows)

    def libraries(self):
        kinds = {"movie": ("movies", 1), "show": ("shows", 2), "artist": ("music", 9)}
        out = [self.item(id=str(d["key"]), type="library", title=d.get("title") or "", content=kinds[d["type"]][0], plex=kinds[d["type"]][1])
               for d in self.get("/library/sections").get("Directory") or [] if d.get("type") in kinds]

        def count(lib):
            rows, lib["n"] = self.page(f"/library/sections/{lib['id']}/all", 0, 4, type=lib["plex"], sort="addedAt:desc")
            lib["covers"] = [r["cover"] for r in rows if r["cover"]]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(count, out))
        return out

    def home(self):
        rows, _n = self.page("/library/onDeck", 0, 20)
        out = [("going", "", rows)]
        for lib in self.libraries()[:6]:
            out.append(("new", lib["title"], self.page(f"/library/sections/{lib['id']}/all", 0, 16, type=lib["plex"], sort="addedAt:desc")[0]))
        return out

    def browse(self, item, start=0, size=100, sort="added", text="", fresh=False):
        if item["type"] != "library":
            return self.page(f"/library/metadata/{item['id']}/children", start, size)
        query = {"type": item["plex"], "sort": self.ORDER[sort]}
        if text:
            query["title"] = text
        if fresh:
            query["unwatchedLeaves" if item["plex"] == 2 else "unwatched"] = 1
        return self.page(f"/library/sections/{item['id']}/all", start, size, **query)

    def children(self, item):
        """Все серии сериала или песни альбома разом: из них складывается очередь."""
        path = "allLeaves" if item["type"] in ("show", "season", "artist") else "children"
        return self.page(f"/library/metadata/{item['id']}/{path}", 0, 2000)[0]

    def details(self, item):
        rows = self.page(f"/library/metadata/{item['id']}", 0, 1, includeExtras=1, includeGuids=1)[0]
        return rows[0] if rows else item

    def watched(self, limit=60):
        out = []
        for lib in self.libraries():
            if lib.get("plex") in (1, 2):
                got = self.get(f"/library/sections/{lib['id']}/all", type=lib["plex"], sort="lastViewedAt:desc", **{"X-Plex-Container-Start": 0, "X-Plex-Container-Size": limit})
                for m in got.get("Metadata") or []:
                    if m.get("lastViewedAt"):
                        out.append((self.parse(m), number(m["lastViewedAt"])))
        return out

    def trailer(self, item):
        return ("file", f"{self.url}{item['clip']}?" + urllib.parse.urlencode({"X-Plex-Token": self.token})) if item.get("clip") else super().trailer(item)

    def search(self, text):
        out = []
        for hub in self.get("/hubs/search", 8, query=text, limit=6).get("Hub") or []:
            if hub.get("type") in ("movie", "show", "episode", "album"):
                out += [self.parse(m) for m in hub.get("Metadata") or []]
        return out

    def stream(self, item, quality=0, start=0):
        part = item.get("part")
        if not part:
            part = self.details(item).get("part")
        if not quality or item["type"] == "track":
            return f"{self.url}{part}?" + urllib.parse.urlencode({"X-Plex-Token": self.token, "X-Plex-Client-Identifier": self.client})
        return f"{self.url}/video/:/transcode/universal/start.m3u8?" + urllib.parse.urlencode({
            "path": f"/library/metadata/{item['id']}", "mediaIndex": 0, "partIndex": 0, "protocol": "hls", "fastSeek": 1, "directPlay": 0,
            "directStream": 1, "videoQuality": 100, "maxVideoBitrate": quality * 1000,
            "videoResolution": "1920x1080" if quality >= 8 else "1280x720", "subtitles": "none", "session": secrets.token_hex(8),
            "X-Plex-Token": self.token, "X-Plex-Client-Identifier": self.client, "X-Plex-Product": APP, "X-Plex-Platform": "Chrome"})

    def extras(self, item):
        data = self.get(f"/library/metadata/{item['id']}", includeMarkers=1)
        m = (data.get("Metadata") or [{}])[0]
        streams = ((m.get("Media") or [{}])[0].get("Part") or [{}])[0].get("Stream") or []
        subs = [(f"{self.url}{s['key']}?X-Plex-Token={urllib.parse.quote(self.token)}", s.get("languageCode") or "", s.get("displayTitle") or "")
                for s in streams if s.get("streamType") == 3 and s.get("key")]
        marks = [(number(k.get("startTimeOffset")) / 1000, number(k.get("endTimeOffset")) / 1000, k["type"]) for k in m.get("Marker") or []
                 if k.get("type") in ("intro", "credits")]
        return subs, marks

    def report(self, item, state, position, duration):
        self.get("/:/timeline", 8, ratingKey=item["id"], key=f"/library/metadata/{item['id']}", identifier="com.plexapp.plugins.library",
                 state={"start": "playing"}.get(state, state), time=int(position * 1000), duration=int(duration * 1000))

    def mark(self, item, seen):
        self.get("/:/scrobble" if seen else "/:/unscrobble", key=item["id"], identifier="com.plexapp.plugins.library")


# ---- Jellyfin и Emby ------------------------------------------------------------

class Jellyfin(Server):
    kind, reports = "jellyfin", True
    TICK = 10_000_000
    FIELDS = "Overview,Genres,MediaSources,People,DateCreated,ChildCount,RecursiveItemCount,ProviderIds,RemoteTrailers"
    ORDER = {"added": ("DateCreated", "Descending"), "title": ("SortName", "Ascending"), "year": ("ProductionYear,SortName", "Descending"),
             "rating": ("CommunityRating", "Descending")}

    @property
    def modern(self):
        """Начиная с 10.9 у Jellyfin новые адреса, старые в новых версиях исчезают."""
        found = re.match(r"(\d+)\.(\d+)", self.extra.get("version") or "")
        return self.kind == "jellyfin" and (not found or (int(found[1]), int(found[2])) >= (10, 9))

    def headers(self):
        text = f'MediaBrowser Client="{APP}", Device="{socket.gethostname()}", DeviceId="{self.client}", Version="{VERSION}"'
        if self.token:
            text += f', Token="{self.token}"'
        return {"Accept": "application/json", "Authorization" if self.kind == "jellyfin" else "X-Emby-Authorization": text,
                **({"X-Emby-Token": self.token} if self.token and self.kind == "emby" else {})}

    def call(self, path, body=None, method=None, timeout=20, **query):
        text = f"?{urllib.parse.urlencode(query)}" if query else ""
        head, data = self.headers(), None
        if body is not None:
            data, head["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif method == "POST":
            data = b""
        answer = net.fetch(self.url + path + text, headers=head, data=data, method=method, timeout=timeout)
        try:
            return json.loads(answer) if answer.strip() else {}
        except ValueError as error:
            raise NetError(_("Сервер прислал непонятный ответ")) from error

    def mine(self, new, old, **query):
        """Запрос от имени пользователя по новому или старому адресу."""
        return self.call(new, userId=self.user, **query) if self.modern else self.call(f"/Users/{self.user}{old}", **query)

    # вход
    def login(self, name, password):
        return self._enter(self.call("/Users/AuthenticateByName", {"Username": name, "Pw": password}))

    def _enter(self, data):
        self.token, self.user = data["AccessToken"], data["User"]["Id"]
        self.extra["login"] = data["User"].get("Name") or ""
        return True

    def quick(self):
        """Быстрое подключение: код вводят там, где вход уже выполнен. Возвращает (код, секрет) или None."""
        try:
            if self.kind == "jellyfin" and self.call("/QuickConnect/Enabled") is True:
                data = self.call("/QuickConnect/Initiate", method="POST")
                return data["Code"], data["Secret"]
        except (NetError, KeyError):
            pass
        return None

    def quick_done(self, secret):
        if not self.call("/QuickConnect/Connect", secret=secret).get("Authenticated"):
            return False
        return self._enter(self.call("/Users/AuthenticateWithQuickConnect", {"Secret": secret}))

    def ping(self):
        about = self.call("/System/Info/Public", timeout=8)
        self.extra["version"] = about.get("Version") or ""
        if self.token:
            self.mine("/UserViews", "/Views", timeout=8)

    # содержимое
    def image(self, ident, tag, kind="Primary", width=400):
        return f"{self.url}/Items/{ident}/Images/{kind}?maxWidth={width}&quality=88&tag={tag}" if ident and tag else ""

    def parse(self, m):
        kind = {"Movie": "movie", "Series": "show", "Season": "season", "Episode": "episode", "MusicAlbum": "album", "MusicArtist": "artist",
                "Audio": "track", "Video": "video", "MusicVideo": "video", "Playlist": "folder", "BoxSet": "folder", "Folder": "folder",
                "CollectionFolder": "folder"}.get(m.get("Type"), "video" if m.get("MediaType") == "Video" else "folder")
        data, tags = m.get("UserData") or {}, m.get("ImageTags") or {}
        source = (m.get("MediaSources") or [{}])[0]
        video = next((s for s in source.get("MediaStreams") or [] if s.get("Type") == "Video"), {})
        ident, whole = m.get("Id"), number(m.get("RecursiveItemCount")) or number(m.get("ChildCount"))
        own, backs, up = tags.get("Primary"), m.get("BackdropImageTags") or [], m.get("ParentBackdropImageTags") or []
        back = self.image(ident, backs[0], "Backdrop/0", 1280) if backs else self.image(m.get("ParentBackdropItemId"), up[0], "Backdrop/0", 1280) \
            if up else ""
        poster = self.image(m.get("SeriesId"), m.get("SeriesPrimaryImageTag")) if kind == "episode" else ""
        if kind == "track":
            poster = self.image(m.get("AlbumId"), m.get("AlbumPrimaryImageTag"))
        wide = self.image(ident, own, width=640) if kind in ("episode", "video") else self.image(ident, tags.get("Thumb"), "Thumb", 640)
        return self.item(
            id=ident, type=kind, title=m.get("Name") or "", year=number(m.get("ProductionYear")),
            duration=number(m.get("RunTimeTicks")) / self.TICK, position=number(data.get("PlaybackPositionTicks")) / self.TICK,
            watched=bool(data.get("Played")), n=whole, seen=max(0, whole - number(data.get("UnplayedItemCount"))) if "UnplayedItemCount" in data
            else whole if data.get("Played") else 0, summary=m.get("Overview") or "", rating=number(m.get("CommunityRating"), float),
            age=m.get("OfficialRating") or "", genres=m.get("Genres") or [],
            makers=[p.get("Name") for p in m.get("People") or [] if p.get("Type") == "Director" and p.get("Name")][:3],
            cast=[(p.get("Name") or "", p.get("Role") or "", self.image(p.get("Id"), p.get("PrimaryImageTag"), width=300)) for p in m.get("People") or [] if p.get("Type") == "Actor"][:20],
            tmdb=str((m.get("ProviderIds") or {}).get("Tmdb") or ""), clips=number(m.get("LocalTrailerCount")), logo=self.image(ident, tags.get("Logo"), "Logo", 640),
            tube=next((k for k in (youtube(t.get("Url")) for t in m.get("RemoteTrailers") or []) if k), ""),
            show=m.get("SeriesName") or "", showid=m.get("SeriesId") or "",
            season=number(m.get("ParentIndexNumber") if kind == "episode" else m.get("IndexNumber")),
            episode=number(m.get("IndexNumber")) if kind == "episode" else 0, track=number(m.get("IndexNumber")) if kind == "track" else 0,
            artist=m.get("AlbumArtist") or ", ".join(m.get("Artists") or []), album=m.get("Album") or "",
            quality=sharp(number(video.get("Width")), 0, video.get("VideoRange") == "HDR"), codec=(video.get("Codec") or "").upper(),
            size=number(source.get("Size")), media=source.get("Id") or ident, cover=poster or self.image(ident, own),
            wide=wide or back or self.image(ident, own, width=640), back=back)

    def items(self, start=0, size=100, **query):
        data = self.mine("/Items", "/Items", StartIndex=start, Limit=size, Fields=self.FIELDS, EnableTotalRecordCount="true", **query)
        rows = [self.parse(m) for m in data.get("Items") or []]
        return rows, number(data.get("TotalRecordCount")) or len(rows)

    TYPES = {"movies": "Movie", "shows": "Series", "music": "MusicAlbum"}

    def libraries(self):
        names = {"movies": "movies", "tvshows": "shows", "music": "music"}
        out = [self.item(id=v["Id"], type="library", title=v.get("Name") or "", content=names.get(v.get("CollectionType"), "folders"))
               for v in self.mine("/UserViews", "/Views").get("Items") or []
               if v.get("CollectionType") not in ("livetv", "books", "photos", "playlists", "folders")]

        def count(lib):
            rows, lib["n"] = self.browse(lib, 0, 4)
            lib["covers"] = [r["cover"] for r in rows if r["cover"]]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(count, out))
        return out

    def home(self):
        data = self.mine("/UserItems/Resume", "/Items/Resume", Limit=16, MediaTypes="Video", Fields=self.FIELDS)
        rows = [self.parse(m) for m in data.get("Items") or []]
        have = {r["showid"] for r in rows if r["showid"]}
        after = self.call("/Shows/NextUp", userId=self.user, Limit=12, Fields=self.FIELDS)
        rows += [i for i in map(self.parse, after.get("Items") or []) if i["showid"] not in have]
        out = [("going", "", rows)]
        for lib in self.libraries()[:6]:
            if lib["content"] != "folders":
                out.append(("new", lib["title"], self.browse(lib, 0, 16)[0]))
        return out

    def browse(self, item, start=0, size=100, sort="added", text="", fresh=False):
        query = {"ParentId": item["id"]}
        if item["type"] == "library" and item["content"] != "folders":
            query |= {"Recursive": "true", "IncludeItemTypes": self.TYPES[item["content"]]}
            query["SortBy"], query["SortOrder"] = self.ORDER[sort]
        else:
            query |= {"SortBy": "IsFolder,SortName", "SortOrder": "Ascending"}
        if text:
            query |= {"SearchTerm": text, "Recursive": "true"}
        if fresh:
            query["Filters"] = "IsUnplayed"
        return self.items(start, size, **query)

    def children(self, item):
        if item["type"] in ("show", "season"):
            if item["type"] == "season":
                return self.items(0, 500, ParentId=item["id"], SortBy="IndexNumber")[0]
            data = self.call(f"/Shows/{item['id']}/Episodes", userId=self.user, Fields=self.FIELDS)
            return [self.parse(m) for m in data.get("Items") or []]
        return self.items(0, 1000, ParentId=item["id"], Recursive="true", IncludeItemTypes="Audio",
                          SortBy="ParentIndexNumber,IndexNumber,SortName")[0]

    def details(self, item):
        return self.parse(self.mine(f"/Items/{item['id']}", f"/Items/{item['id']}"))

    def watched(self, limit=80):
        """Что досмотрено на этом сервере с любого устройства, и сериалы, которые сейчас смотрят: [(фильм, когда)]."""
        data = self.mine("/Items", "/Items", Limit=limit, Recursive="true", IncludeItemTypes="Movie,Episode", Filters="IsPlayed", SortBy="DatePlayed", SortOrder="Descending", Fields="Genres,ProviderIds")
        out, shows = [], {}
        for m in data.get("Items") or []:
            when = moment((m.get("UserData") or {}).get("LastPlayedDate"))
            if m.get("Type") == "Episode":
                shows.setdefault(m.get("SeriesId"), when)
            else:
                out.append((self.parse(m), when))
        shows.pop(None, None)
        if shows:
            out += [(i, shows.get(i["id"])) for i in self.items(0, 60, Ids=",".join(list(shows)[:60]))[0]]
        return out

    def trailer(self, item):
        if item.get("clips"):
            rows = self.mine(f"/Items/{item['id']}/LocalTrailers", f"/Items/{item['id']}/LocalTrailers")
            rows = rows if isinstance(rows, list) else rows.get("Items") or []
            if rows:
                return "file", self.stream(self.parse(rows[0]))
        return ("yt", item["tube"]) if item.get("tube") else super().trailer(item)

    def search(self, text):
        return self.items(0, 16, SearchTerm=text, Recursive="true", IncludeItemTypes="Movie,Series,Episode,MusicAlbum")[0]

    def _key(self):
        return {"ApiKey" if self.kind == "jellyfin" else "api_key": self.token}

    def stream(self, item, quality=0, start=0):
        if item["type"] == "track":
            return f"{self.url}/Audio/{item['id']}/stream?" + urllib.parse.urlencode({"static": "true", **self._key()})
        base = {"MediaSourceId": item.get("media") or item["id"], "DeviceId": self.client, **self._key()}
        if not quality:
            return f"{self.url}/Videos/{item['id']}/stream?" + urllib.parse.urlencode({"static": "true", **base})
        return f"{self.url}/Videos/{item['id']}/master.m3u8?" + urllib.parse.urlencode({
            **base, "VideoCodec": "h264", "AudioCodec": "aac,mp3", "VideoBitrate": quality * 1_000_000 - 192_000, "AudioBitrate": 192_000,
            "MaxWidth": 1920 if quality >= 8 else 1280, "PlaySessionId": secrets.token_hex(8), "TranscodingMaxAudioChannels": 2,
            "SegmentContainer": "ts", "BreakOnNonKeyFrames": "true"})

    def extras(self, item):
        m = self.mine(f"/Items/{item['id']}", f"/Items/{item['id']}")
        source = (m.get("MediaSources") or [{}])[0]
        subs = []
        for s in source.get("MediaStreams") or []:
            if s.get("Type") == "Subtitle" and s.get("IsExternal"):
                form = (s.get("Codec") or "srt").replace("subrip", "srt")
                subs.append((f"{self.url}/Videos/{item['id']}/{source.get('Id') or item['id']}/Subtitles/{s['Index']}/0/Stream.{form}?"
                             + urllib.parse.urlencode(self._key()), s.get("Language") or "", s.get("DisplayTitle") or ""))
        marks = []
        if self.modern:
            try:
                names = {"Intro": "intro", "Outro": "credits"}
                marks = [(number(s["StartTicks"]) / self.TICK, number(s["EndTicks"]) / self.TICK, names[s["Type"]]) for s in
                         self.call(f"/MediaSegments/{item['id']}").get("Items") or [] if s.get("Type") in names]
            except NetError:
                pass
        return subs, marks

    def report(self, item, state, position, duration):
        path = {"start": "/Sessions/Playing", "stopped": "/Sessions/Playing/Stopped"}.get(state, "/Sessions/Playing/Progress")
        self.call(path, {"ItemId": item["id"], "MediaSourceId": item.get("media") or item["id"], "PositionTicks": int(position * self.TICK),
                         "IsPaused": state == "paused", "CanSeek": True, "PlayMethod": "DirectStream"}, timeout=8)

    def mark(self, item, seen):
        path = f"/UserPlayedItems/{item['id']}?userId={self.user}" if self.modern else f"/Users/{self.user}/PlayedItems/{item['id']}"
        self.call(path, method="POST" if seen else "DELETE")


class Emby(Jellyfin):
    kind = "emby"


# ---- Navidrome и другие серверы Subsonic -------------------------------------------

class Subsonic(Server):
    kind = "subsonic"
    LISTS = {"added": "newest", "title": "alphabeticalByName", "year": "byYear", "rating": "highest"}

    @staticmethod
    def seal(password):
        """Пароль не хранится: только соль и отпечаток, как требует протокол."""
        salt = secrets.token_hex(8)
        return f"{salt}:{hashlib.md5((password + salt).encode()).hexdigest()}"

    def address(self, call, **query):
        salt, _x, token = self.token.partition(":")
        return f"{self.url}/rest/{call}.view?" + urllib.parse.urlencode(
            {"u": self.user, "t": token, "s": salt, "v": "1.16.1", "c": APP, "f": "json", **query}, doseq=True)

    def get(self, call, **query):
        data = net.fetch_json(self.address(call, **query), timeout=20)
        data = data.get("subsonic-response") if isinstance(data, dict) else None
        if not data:
            raise NetError(_("Сервер прислал непонятный ответ"))
        if data.get("status") != "ok":
            error = data.get("error") or {}
            problem = NetError(_("Сервер не принял логин или пароль") if error.get("code") in (40, 41, 50) else error.get("message") or "?")
            problem.code = 401 if error.get("code") in (40, 41) else 0
            raise problem
        return data

    def ping(self):
        self.get("ping")

    def cover(self, ident):
        return self.address("getCoverArt", id=ident, size=400) if ident else ""

    def album(self, a):
        return self.item(id=a["id"], type="album", title=a.get("name") or a.get("album") or "", artist=a.get("artist") or "",
                         year=number(a.get("year")), n=number(a.get("songCount")), duration=number(a.get("duration")),
                         cover=self.cover(a.get("coverArt")), genres=[a["genre"]] if a.get("genre") else [])

    def song(self, s):
        return self.item(id=s["id"], type="track", title=s.get("title") or "", artist=s.get("artist") or "", album=s.get("album") or "",
                         track=number(s.get("track")), duration=number(s.get("duration")), year=number(s.get("year")),
                         codec=(s.get("suffix") or "").upper(), bitrate=number(s.get("bitRate")) * 1000, size=number(s.get("size")),
                         cover=self.cover(s.get("coverArt")))

    def _albums(self, kind, start=0, size=100):
        more = {"fromYear": 3000, "toYear": 0} if kind == "byYear" else {}
        return [self.album(a) for a in self.get("getAlbumList2", type=kind, size=min(500, size), offset=start, **more).get("albumList2", {}).get("album") or []]

    def libraries(self):
        lib = self.item(id="albums", type="library", title=_("Альбомы"), content="music", n=0)
        lib["covers"] = [a["cover"] for a in self._albums("newest", 0, 4) if a["cover"]]
        out = [lib]
        lists = self.get("getPlaylists").get("playlists", {}).get("playlist") or []
        if lists:
            out.append(self.item(id="lists", type="library", title=_("Плейлисты"), content="music", n=len(lists),
                                 covers=[self.cover(p.get("coverArt")) for p in lists[:4] if p.get("coverArt")]))
        return out

    def home(self):
        return [("heard", "", self._albums("recent", 0, 16)), ("new", _("Альбомы"), self._albums("newest", 0, 16)),
                ("often", "", self._albums("frequent", 0, 16))]

    def browse(self, item, start=0, size=100, sort="added", text="", fresh=False):
        if item["id"] == "lists":
            rows = [self.item(id=p["id"], type="album", songs="list", title=p.get("name") or "", n=number(p.get("songCount")),
                              duration=number(p.get("duration")), cover=self.cover(p.get("coverArt")))
                    for p in self.get("getPlaylists").get("playlists", {}).get("playlist") or [] if text.casefold() in (p.get("name") or "").casefold()]
            return rows[start:start + size], len(rows)
        if text:
            found = self.get("search3", query=text, albumCount=size, albumOffset=start, songCount=0, artistCount=0).get("searchResult3", {})
            rows = [self.album(a) for a in found.get("album") or []]
        else:
            rows = self._albums(self.LISTS[sort], start, size)
        return rows, start + len(rows) + (1 if len(rows) >= size else 0)  # общего числа протокол не сообщает

    def children(self, item):
        if item.get("songs") == "list":
            return [self.song(s) for s in self.get("getPlaylist", id=item["id"]).get("playlist", {}).get("entry") or []]
        return [self.song(s) for s in self.get("getAlbum", id=item["id"]).get("album", {}).get("song") or []]

    def search(self, text):
        found = self.get("search3", query=text, albumCount=6, songCount=6, artistCount=0).get("searchResult3", {})
        return [self.album(a) for a in found.get("album") or []] + [self.song(s) for s in found.get("song") or []]

    def stream(self, item, quality=0, start=0):
        return self.address("stream", id=item["id"], **({"maxBitRate": 192} if quality and quality <= 2 else {}))

    def report(self, item, state, position, duration):
        if state in ("start", "whole"):
            self.get("scrobble", id=item["id"], submission="true" if state == "whole" else "false")


# ---- DLNA ------------------------------------------------------------------------

def bare(tag):
    return tag.rsplit("}", 1)[-1]


class Dlna(Server):
    kind = "dlna"
    sorts, searches = ("title",), False
    SERVICE = "urn:schemas-upnp-org:service:ContentDirectory:1"

    @classmethod
    def about(cls, location):
        """Описание устройства: имя, модель, адрес каталога."""
        tree = ET.fromstring(net.fetch(location, timeout=5, limit=1 << 20))
        base, found = location, {}
        for node in tree.iter():
            name, text = bare(node.tag), (node.text or "").strip()
            if name == "URLBase" and text:
                base = text
            elif name in ("friendlyName", "modelName", "UDN", "manufacturer") and name not in found:
                found[name] = text
            elif name == "service":
                facts = {bare(c.tag): (c.text or "").strip() for c in node}
                if "ContentDirectory" in facts.get("serviceType", ""):
                    found["service"], found["control"] = facts["serviceType"], facts.get("controlURL", "")
        if not found.get("control"):
            raise NetError(_("Это устройство не раздаёт медиатеку"))
        found["control"] = urllib.parse.urljoin(base, found["control"])
        return found

    def soap(self, ident, start, size, flag="BrowseDirectChildren"):
        control = self.extra.get("control")
        body = (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                f's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:Browse xmlns:u="{self.extra.get("service") or self.SERVICE}">'
                f'<ObjectID>{_xml(ident)}</ObjectID><BrowseFlag>{flag}</BrowseFlag><Filter>*</Filter><StartingIndex>{start}</StartingIndex>'
                f'<RequestedCount>{size}</RequestedCount><SortCriteria></SortCriteria></u:Browse></s:Body></s:Envelope>')
        answer = net.fetch(control, timeout=20, data=body.encode(), method="POST", headers={
            "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{self.extra.get("service") or self.SERVICE}#Browse"'})
        try:
            facts = {bare(n.tag): n.text or "" for n in ET.fromstring(answer).iter()}
            return ET.fromstring(facts["Result"]), number(facts.get("TotalMatches"))
        except (ET.ParseError, KeyError) as error:
            raise NetError(_("Сервер прислал непонятный ответ")) from error

    def ping(self):
        try:
            self.soap("0", 0, 1)
        except NetError:
            fresh = self.about(self.url)  # после перезапуска у многих серверов меняется порт или адрес каталога
            self.extra |= fresh
            self.soap("0", 0, 1)

    def parse(self, node):
        facts, res = {}, []
        for child in node:
            name = bare(child.tag)
            if name == "res":
                res.append(child)
            elif name in ("albumArtURI", "artist", "album", "title", "class", "originalTrackNumber", "date", "description", "longDescription"):
                facts.setdefault(name, (child.text or "").strip())
            elif name in ("CaptionInfoEx", "CaptionInfo"):
                facts["subs"] = (child.text or "").strip()
        title, what = facts.get("title") or "?", facts.get("class") or ""
        if bare(node.tag) == "container":
            return self.item(id=node.get("id"), type="folder", title=title, n=number(node.get("childCount")), cover=facts.get("albumArtURI") or "")
        best = next((r for r in res if (r.get("protocolInfo") or "").startswith("http-get") and "DLNA.ORG_CI=1" not in (r.get("protocolInfo") or "")
                     and "image/" not in (r.get("protocolInfo") or "")), None)
        if best is None or not (best.text or "").strip():
            return None
        info, address = best.get("protocolInfo") or "", best.text.strip()
        kind = "track" if "audio" in what or ":audio/" in info else "video" if "video" in what or ":video/" in info else ""
        if not kind:
            return None
        length = [number(x, float) for x in (best.get("duration") or "0").split(":")]
        seconds = sum(v * 60 ** i for i, v in enumerate(reversed(length)))
        width = number((best.get("resolution") or "0x0").split("x")[0])
        cover = facts.get("albumArtURI") or (f"frame|{address}" if kind == "video" else "")
        return self.item(id=node.get("id"), type=kind, title=title, artist=facts.get("artist") or "", album=facts.get("album") or "",
                         track=number(facts.get("originalTrackNumber")), year=number((facts.get("date") or "")[:4]), duration=seconds,
                         quality=sharp(width, 0), url=address, cover=cover, wide=cover, size=number(best.get("size")),
                         summary=facts.get("longDescription") or facts.get("description") or "", subs=facts.get("subs") or "")

    def libraries(self):
        rows, _n = self.browse(self.item(id="0", type="folder"), 0, 60)
        return [Item(r, type="library", content="folders") for r in rows if r["type"] == "folder"] or [
            self.item(id="0", type="library", content="folders", title=self.name)]

    def browse(self, item, start=0, size=100, sort="title", text="", fresh=False):
        tree, total = self.soap(item["id"], start, size)
        rows = [r for r in map(self.parse, tree) if r]
        return rows, total or start + len(rows)

    def children(self, item):
        return self.browse(item, 0, 1000)[0]

    def extras(self, item):
        return ([(item["subs"], "", "")] if item.get("subs") else []), []


def _xml(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---- общие папки -------------------------------------------------------------------

class Share(Server):
    """SMB, NFS, SFTP, FTP, WebDAV: подключает GNOME, пароль лежит в его связке ключей."""
    kind = "share"
    sorts, searches = ("title", "added"), False

    def file(self, ident=""):
        from gi.repository import Gio
        return Gio.File.new_for_uri(ident or self.url)

    def ping(self):
        from gi.repository import GLib
        try:
            self.file().query_info("standard::type", 0, None)
        except GLib.Error as error:
            problem = NetError(_("Папка не подключена") if "not mounted" in error.message.lower() else error.message)
            problem.code = 1  # нужно подключить
            raise problem from error

    def _rows(self, ident):
        from gi.repository import Gio, GLib
        folder, out = self.file(ident), []
        try:
            for info in folder.enumerate_children("standard::name,standard::display-name,standard::type,standard::size,time::modified,"
                                                  "standard::is-hidden,standard::target-uri", 0, None):
                name, child = info.get_display_name(), folder.get_child(info.get_name())
                if name.startswith(".") or info.get_attribute_boolean("standard::is-hidden"):
                    continue
                stamp = info.get_attribute_uint64("time::modified")
                uri = info.get_attribute_string("standard::target-uri") or child.get_uri()
                if info.get_file_type() in (Gio.FileType.DIRECTORY, Gio.FileType.MOUNTABLE, Gio.FileType.SHORTCUT):
                    out.append(self.item(id=uri, type="folder", title=name, added=stamp))
                    continue
                kind = "video" if ext(name) in VIDEO else "track" if ext(name) in AUDIO else ""
                if not kind:
                    continue
                # обычный путь даёт сам GNOME: по нему плеер найдёт и субтитры рядом с фильмом
                path = child.get_path() or uri
                row = self.item(id=uri, type=kind, title=os.path.splitext(name)[0], url=path, size=info.get_size(), added=stamp)
                if kind == "video":
                    row["title"], row["year"], row["show"], row["season"], row["episode"] = film_name(name)
                    row["cover"] = row["wide"] = f"frame|{path}"
                out.append(row)
        except GLib.Error as error:
            raise NetError(error.message) from error
        return out

    def libraries(self):
        rows = self._rows("")
        out = [Item(r, type="library", content="folders") for r in rows if r["type"] == "folder"]
        if any(r["type"] != "folder" for r in rows) or not out:
            out.insert(0, self.item(id=self.url, type="library", content="folders", title=_("Вся папка")))
        return out

    def browse(self, item, start=0, size=100, sort="title", text="", fresh=False):
        rows = self._rows(item["id"])
        order = (lambda r: natural(r["title"])) if sort == "title" else (lambda r: -r["added"])
        rows.sort(key=lambda r: (r["type"] != "folder", order(r)))
        if text:
            rows = [r for r in rows if text.casefold() in r["title"].casefold()]
        return rows[start:start + size], len(rows)

    def children(self, item):
        return self.browse(item, 0, 5000)[0]


def natural(text):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text.casefold())]


from . import lampac  # noqa: E402 - ему нужны Server и Item отсюда
MAKERS = {c.kind: c for c in (Plex, Jellyfin, Emby, Subsonic, Dlna, lampac.Lampac, Share)}


def make(row, client=""):
    return MAKERS[row["kind"]](row, client)


# ---- какой сервер по этому адресу ------------------------------------------------------

def identify(address, client="", loose=False, kind=""):
    """Пользователь пишет хоть «192.168.1.5»: порты и вид сервера программа выясняет сама."""
    text = address.strip().rstrip("/")
    if text.startswith(("\\\\", "//")):
        text = "smb://" + text.replace("\\", "/").strip("/")
    scheme = text.split("://")[0].lower() if "://" in text else ""
    if scheme in ("smb", "nfs", "sftp", "ftp", "ftps", "dav", "davs", "file", "afp"):
        name = urllib.parse.unquote(text.split("://", 1)[1].rstrip("/").split("/")[-1].split("@")[-1])
        return {"kind": "share", "name": name or text, "url": text}
    link, code = lampac.split_link(text)
    if base.lampa() and (kind == "lampac" or code or re.search(r"/(?:online|lampainit|on)\.js$", text)):  # ссылка от владельца сервера, возможно с ключом
        if loose:
            net.trusted.add(urllib.parse.urlsplit(link).netloc)
        links = [link] + ([link.rsplit(":", 1)[0]] if link.endswith(":9118") and ":9118" not in text else [])
        if scheme == "" and "." in link and not re.search(r"//[\d.]+(:\d+)?$", link):
            links.append(link.replace("http://", "https://", 1).removesuffix(":9118"))
        last = None
        for one in links:
            try:
                version = lampac.probe(one, 8)
            except NetError as error:
                last = last or error
                continue
            if version is not None:
                host = urllib.parse.urlsplit(one).hostname
                return {"kind": "lampac", "name": f"Lampac · {host}" if not re.fullmatch(r"[\d.]+|localhost", host) else "Lampac", "url": one, "token": code,
                        "extra": {"version": version[:10], **({"loose": True} if loose else {})}}
        if last and last.ssl:
            problem = NetError(_("Сертификат сервера не подтверждён"))
            problem.ssl = True
            raise problem
        raise last or NetError(_("По этому адресу отвечает не Lampac"))
    bases = [text] if scheme else []
    host = text.split("://")[-1].split("/")[0]
    if not scheme and ":" in host:
        bases = [f"http://{text}", f"https://{text}"]
    elif not scheme:
        bases = [f"http://{text}:{port}" for port in (8096, 32400, 4533, 9118)] + [f"https://{text}:8920", f"https://{text}", f"http://{text}"]
    problems = []

    def ask(base):
        if loose:
            net.trusted.add(urllib.parse.urlsplit(base).netloc)
        try:
            data = net.fetch_json(base + "/System/Info/Public", timeout=6)
            if isinstance(data, dict) and data.get("Id"):
                kind = "jellyfin" if "jellyfin" in (data.get("ProductName") or "").lower() else "emby"
                return {"kind": kind, "name": data.get("ServerName") or KINDS[kind][0], "url": base, "extra": {"version": data.get("Version") or ""}}
        except NetError as error:
            problems.append(error)
            if not error.code and str(error) != _("Сервер прислал непонятный ответ"):
                return None
        try:
            data = json.loads(net.fetch(base + "/identity", headers=plex_headers(client), timeout=6, limit=1 << 16)).get("MediaContainer", {})
            if data.get("machineIdentifier"):
                return {"kind": "plex", "name": "Plex", "url": base, "extra": {"machine": data["machineIdentifier"], "links": [(base, True, False)]}}
        except (NetError, ValueError, AttributeError):
            pass
        try:
            version = lampac.probe(base, 5)
            if version is not None:
                return {"kind": "lampac", "name": "Lampac", "url": base, "token": "", "extra": {"version": version[:10]}}
        except NetError:
            pass
        try:
            data = net.fetch_json(f"{base}/rest/ping.view?u=x&t=x&s=x&v=1.16.1&c={APP}&f=json", timeout=6)
            if "subsonic-response" in data:
                kind = (data["subsonic-response"].get("type") or "Subsonic").capitalize()
                return {"kind": "subsonic", "name": kind, "url": base}
        except (NetError, TypeError):
            pass
        return None
    with ThreadPoolExecutor(8) as pool:
        for found in pool.map(ask, bases):
            if found:
                if loose:
                    found.setdefault("extra", {})["loose"] = True
                return found
    if any(p.ssl for p in problems):
        error = NetError(_("Сертификат сервера не подтверждён"))
        error.ssl = True
        raise error
    raise NetError(_("По этому адресу нет знакомого сервера. Проверьте адрес и порт") if any(p.code for p in problems) or not problems
                   else str(problems[0]))


# ---- поиск в домашней сети ----------------------------------------------------------------

def _shout(message, target, seconds, answer):
    """Широковещательный вопрос в местную сеть; answer(данные, адрес) на каждый ответ."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        end = time.monotonic() + seconds
        for spot in target:
            try:
                s.sendto(message, spot)
            except OSError:
                pass
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                data, host = s.recvfrom(65535)
            except OSError:
                break
            try:
                answer(data, host[0])
            except Exception:  # чужое устройство может ответить чем угодно
                continue
    finally:
        s.close()


SHOUT = {"gdm": [("239.0.0.250", 32414), ("255.255.255.255", 32414)], "jelly": [("255.255.255.255", 7359)],
         "ssdp": [("239.255.255.250", 1900)], "mdns": [("224.0.0.251", 5353)]}
LAMPAC_HOSTS = None  # кого спрашивать про Lampac; None - всю домашнюю сеть
MDNS = {"_smb._tcp.local": "smb", "_nfs._tcp.local": "nfs", "_sftp-ssh._tcp.local": "sftp", "_webdav._tcp.local": "dav", "_webdavs._tcp.local": "davs"}


def _dns_name(data, spot):
    parts, after, hops = [], None, 0
    while data[spot]:
        n = data[spot]
        if n & 0xC0 == 0xC0:
            after = after or spot + 2
            spot = (n & 0x3F) << 8 | data[spot + 1]
            hops += 1
            if hops > 20:
                raise ValueError("loop")
            continue
        parts.append(data[spot + 1:spot + 1 + n].decode("utf-8", "replace"))
        spot += n + 1
    return ".".join(parts), after or spot + 1


def parse_mdns(data):
    """Ответ mDNS -> [(вид, имя, узел, порт)]."""
    questions, answers = struct.unpack(">2x2xHH", data[:8])
    more = sum(struct.unpack(">HH", data[8:12]))
    spot, names, places = 12, [], {}
    for _i in range(questions):
        spot = _dns_name(data, spot)[1] + 4
    for _i in range(answers + more):
        name, spot = _dns_name(data, spot)
        kind, _c, _t, size = struct.unpack(">HHIH", data[spot:spot + 10])
        spot += 10
        if kind == 12 and name in MDNS:
            names.append((MDNS[name], _dns_name(data, spot)[0]))
        elif kind == 33:
            places[name] = (_dns_name(data, spot + 6)[0], struct.unpack(">H", data[spot + 4:spot + 6])[0])
        spot += size
    return [(kind, full.split("._")[0], *places.get(full, ("", 0))) for kind, full in names]


def discover(found, seconds=3.5):
    """Ищет всё сразу. found(dict) вызывается из потоков; возвращается, когда время вышло."""
    seen, lock = set(), threading.Lock()

    def tell(mark, **about):
        with lock:
            if mark in seen:
                return
            seen.add(mark)
        found({"mark": mark, "extra": {}, **about})

    def gdm(data, host):
        facts = dict(re.findall(r"(?m)^([\w-]+): *(.+?)\r?$", data.decode("utf-8", "replace")))
        if "server" in facts.get("Content-Type", "") or facts.get("Port"):
            url = f"http://{host}:{facts.get('Port') or 32400}"
            tell(facts.get("Resource-Identifier") or url, kind="plex", name=facts.get("Name") or "Plex", url=url,
                 extra={"machine": facts.get("Resource-Identifier") or "", "links": [(url, True, False)]})

    def jelly(kind):
        def answer(data, _host):
            facts = json.loads(data)
            tell(facts["Id"], kind=kind, name=facts.get("Name") or KINDS[kind][0], url=facts["Address"].rstrip("/"))
        return answer

    def ssdp(data, _host):
        where = re.search(r"(?im)^location: *(\S+)", data.decode("utf-8", "replace"))
        if where and where[1] not in seen:
            seen.add(where[1])
            pool.submit(dlna, where[1])

    def dlna(location):
        try:
            about = Dlna.about(location)
        except (NetError, ET.ParseError):
            return
        tell(about.get("UDN") or location, kind="dlna", name=about.get("friendlyName") or "DLNA", url=location,
             extra={k: about.get(k) or "" for k in ("control", "service", "modelName", "UDN")})

    def mdns(data, host):
        for kind, name, _node, port in parse_mdns(data):
            usual = {"smb": 445, "nfs": 2049, "sftp": 22, "dav": 80, "davs": 443}[kind]
            tell(f"{kind}:{name}", kind="share", name=name, url=f"{kind}://{host}{f':{port}' if port not in (0, usual) else ''}/",
                 extra={"proto": kind})

    def near():
        lampac.neighbours(lambda url, host: tell(url, kind="lampac", name=f"Lampac · {host}" if host != "127.0.0.1" else "Lampac", url=url), LAMPAC_HOSTS)

    def windows():
        """Компьютеры, которые видит сам GNOME (в том числе Windows)."""
        try:
            from gi.repository import Gio
            for info in Gio.File.new_for_uri("network:///").enumerate_children("standard::display-name,standard::target-uri", 0, None):
                uri = info.get_attribute_string("standard::target-uri") or ""
                if uri.startswith(("smb://", "nfs://", "sftp://", "dav")) and "smb://x-gnome" not in uri:
                    tell(f"{uri.split(':')[0]}:{info.get_display_name()}", kind="share", name=info.get_display_name(), url=uri,
                         extra={"proto": uri.split(":")[0]})
        except Exception:
            pass
    question = struct.pack(">HHHHHH", 0, 0, len(MDNS), 0, 0, 0) + b"".join(
        b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", 12, 0x8001) for name in MDNS)
    msearch = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
               "ST: urn:schemas-upnp-org:device:MediaServer:1\r\n\r\n").encode()
    pool = ThreadPoolExecutor(12)
    jobs = [pool.submit(_shout, *job) for job in (
        (b"M-SEARCH * HTTP/1.0\r\n\r\n", SHOUT["gdm"], seconds, gdm), (b"Who is JellyfinServer?", SHOUT["jelly"], seconds, jelly("jellyfin")),
        (b"who is EmbyServer?", SHOUT["jelly"], seconds, jelly("emby")), (msearch, SHOUT["ssdp"], seconds, ssdp),
        (question, SHOUT["mdns"], seconds, mdns))]
    jobs.append(pool.submit(windows))
    jobs.append(pool.submit(near))
    end = time.monotonic() + seconds + 2
    for job in jobs:
        try:
            job.result(max(.1, end - time.monotonic()))
        except Exception:
            continue
    pool.shutdown(wait=False)


def new_client():
    return uuid.uuid4().hex
