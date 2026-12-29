"""Домашние серверы понарошку: Plex, Jellyfin 12, Emby, Navidrome, DLNA и ответы на поиск в сети.
python3 net_server.py ПАПКА ПОРТ. Порты подряд: plex, jellyfin, emby, subsonic, dlna, plex.tv; поиск - ПОРТ+10..13 (UDP)."""
import hashlib, http.server, json, os, re, socket, struct, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
top, port = sys.argv[1], int(sys.argv[2])
P = {n: port + i for i, n in enumerate(("plex", "jellyfin", "emby", "subsonic", "dlna", "tv", "lampac"))}
FILES = sorted(os.path.join(d, x) for d, _s, fs in os.walk(top + "/Видео") for x in fs if x.endswith((".mkv", ".mp4")))
SONGS = sorted(os.path.join(d, x) for d, _s, fs in os.walk(top) for x in fs if x.endswith((".mp3", ".flac")))
FILMS = [("Дальний берег", 2024, "Смотритель маяка находит в шторм лодку без людей и дневник, в котором описан завтрашний день.", 8.1, 7260), ("Зимний экспресс", 2021, "Ночной поезд идёт через горы, и к утру пассажиров становится на одного больше.", 7.4, 5880), ("Северный перевал", 2019, "Трое друзей идут маршрутом, которого нет на картах.", 7.9, 6900), ("Стеклянный сад", 2025, "Ботаник выращивает растение, которое помнит людей.", 8.6, 8040), ("Огни залива", 2017, "Капитан старого парома в последний раз выходит в рейс.", 6.9, 6120), ("Полдень", 2022, "Город, где тени пропадают ровно в двенадцать.", 7.2, 5460), ("Обратный отсчёт", 2023, "Инженер обсерватории слышит сигнал, который должен прозвучать через неделю.", 8.0, 7020), ("Тихая вода", 2020, "История одного озера и трёх поколений.", 7.7, 6420)]
SHOWS = [("Станция «Полюс»", 2023, "Экипаж полярной станции остаётся зимовать, и связь пропадает.", 8.4), ("Мастерская", 2020, "Каждая вещь, которую приносят в починку, хранит чью-то тайну.", 7.8)]
LOG, STATE = [], {}
LONG = next((i for i, f in enumerate(FILES) if "Тихие" in f), 3)
def film(i): return FILES[i % len(FILES)]
def picture(name, w, h):
    from PIL import Image, ImageDraw
    import colorsys, io
    q = hashlib.md5(name.encode()).digest(); hue = q[0] / 255; im = Image.new("RGB", (w, h)); d = ImageDraw.Draw(im)
    c = lambda a, l: tuple(int(v * 255) for v in colorsys.hls_to_rgb((hue + a) % 1, l, .55))
    for y in range(h):
        k = y / h; A, B = c(0, .5), c(.12, .16); d.line([(0, y), (w, y)], tuple(int(A[j] * (1 - k) + B[j] * k) for j in range(3)))
    r = min(w, h) * (.16 + q[1] / 1600); x, y = w * (.25 + q[2] / 510), h * (.2 + q[3] / 1000); d.ellipse([x - r, y - r, x + r, y + r], c(.1, .82))
    import math
    for n in range(4): d.polygon([(0, h)] + [(X, h * (.5 + .12 * n) + h * .06 * math.sin(X / w * (5 + n * 2) + q[4 + n])) for X in range(0, w + 9, 8)] + [(w, h)], c(.02 * n, .34 - .075 * n))
    b = io.BytesIO(); im.save(b, "JPEG", quality=88); return b.getvalue()
def person(name, w, h):
    from PIL import Image, ImageDraw
    import colorsys, io
    q = hashlib.md5(name.encode()).digest(); c = lambda a, l, s=.45: tuple(int(v * 255) for v in colorsys.hls_to_rgb((q[0] / 255 + a) % 1, l, s)); w2, h2 = w * 2, h * 2
    im = Image.new("RGB", (w2, h2), c(0, .72)); d = ImageDraw.Draw(im); x, y, r = w2 / 2, h2 * .4, w2 * .2; skin, hair = [(240, 205, 180), (214, 168, 132), (150, 104, 78)][q[1] % 3], [(48, 34, 30), (120, 74, 40), (200, 160, 96)][q[2] % 3]
    d.ellipse([x - r * 1.35, y - r * 1.6, x + r * 1.35, y + r * (1.9 if q[3] % 2 else .7)], hair); d.ellipse([x - r * 2.2, y + r * 1.75, x + r * 2.2, y + r * 6], c(.5, .34)); d.rectangle([x - r * .4, y + r * .8, x + r * .4, y + r * 2], skin); d.ellipse([x - r, y - r * 1.15, x + r, y + r * 1.3], skin)
    b = io.BytesIO(); im.resize((w, h)).save(b, "JPEG", quality=90); return b.getvalue()
def wordmark(name):
    from PIL import Image, ImageDraw, ImageFont
    import io
    try: f = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf", 92)
    except OSError: f = ImageFont.load_default(92)
    a, b2, c2, d2 = f.getbbox(name.upper()); im = Image.new("RGBA", (c2 + 20, d2 + 20)); ImageDraw.Draw(im).text((8, 4), name.upper(), (255, 236, 200, 255), f); b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()
CAST = [("Анна Вереск", "Мария"), ("Илья Сомов", "Смотритель"), ("Тимур Кан", "Капитан"), ("Лена Гай", "Вера"), ("Марк Юрьев", "Радист"), ("Ида Норд", "Пилот"), ("Пётр Лось", "Сосед"), ("Нина Ясень", "Доктор Орлова")]
class Base(BaseHTTPRequestHandler):
    def parse_request(self):  # LAG=0.2 - сервер далеко, как бывает на самом деле
        import os, time
        time.sleep(float(os.environ.get("LAG") or 0)); return super().parse_request()
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def out(self, body, kind="application/json", code=200):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def no(self, code=404): self.out({"error": code}, code=code)
    def file(self, path):
        size = os.path.getsize(path); a, b = 0, size - 1; m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        if m: a = int(m[1]); b = int(m[2] or b)
        self.send_response(206 if m else 200); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(b - a + 1))
        if m: self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(a); left = b - a + 1
            try:
                while left > 0 and (x := f.read(min(65536, left))): self.wfile.write(x); left -= len(x)
            except OSError: pass
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); self.q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
        n = int(self.headers.get("Content-Length") or 0); self.body = self.rfile.read(n) if n else b""
        if u.path == "/_log": return self.out(LOG)
        try: self.go(u.path)
        except BrokenPipeError: pass
    do_POST = do_DELETE = do_GET
def eps(s): return [(s, a, b) for a in (1, 2) for b in range(1, 5)]
class Plex(Base):
    def film(self, i, full=False):
        t, y, text, r, d = FILMS[i]; k = f"f{i}"
        m = {"ratingKey": k, "type": "movie", "title": t, "year": y, "summary": text, "audienceRating": r, "duration": d * 1000, "thumb": f"/art/{t}/p", "art": f"/art/{t}/b", "contentRating": "12+", "addedAt": 1766000000 + i, "Genre": [{"tag": "Драма"}, {"tag": "Приключения"}], "Media": [{"videoResolution": "4k" if i % 3 == 0 else "1080", "videoCodec": "hevc", "Part": [{"key": f"/library/parts/{i}/file.mkv", "size": 8 << 30, "Stream": []}]}]}
        m |= STATE.get(k, {"viewOffset": 1900000} if i == 1 else {})
        if full: m["Role"] = [{"tag": n, "role": r} for n, r in CAST]
        if full:
            for x in m["Role"][:-1]: x["thumb"] = f"/person/{x['tag']}"
            m["Image"] = [{"type": "clearLogo", "url": f"/logo/{t}"}]
            if i % 3 == 0: m["Extras"] = {"Metadata": [{"subtype": "trailer", "Media": [{"Part": [{"key": "/library/parts/4/1/trailer.mkv"}]}]}]}
        return m
    def ep(self, s, a, b):
        t, y, text, r = SHOWS[s]; k = f"e{s}-{a}-{b}"
        return {"ratingKey": k, "type": "episode", "title": f"Серия {b}", "index": b, "parentIndex": a, "grandparentTitle": t, "grandparentRatingKey": f"s{s}", "duration": 2700000, "summary": "Ночью в эфире появляется чужой голос.", "thumb": f"/art/{t}{a}{b}/w", "grandparentThumb": f"/art/{t}/p", "grandparentArt": f"/art/{t}/b", "Media": [{"videoResolution": "1080", "Part": [{"key": f"/library/parts/{b}/file.mkv"}]}], **({"viewCount": 1} if a == 1 and b < 3 else {}), **STATE.get(k, {})}
    def show(self, s):
        t, y, text, r = SHOWS[s]; return {"ratingKey": f"s{s}", "type": "show", "title": t, "year": y, "summary": text, "audienceRating": r, "thumb": f"/art/{t}/p", "art": f"/art/{t}/b", "leafCount": 8, "viewedLeafCount": 2, "childCount": 2, "Genre": [{"tag": "Триллер"}]}
    def box(self, rows, **more):
        a = int(self.q.get("X-Plex-Container-Start", 0)); n = int(self.q.get("X-Plex-Container-Size", 100)); self.out({"MediaContainer": {"size": len(rows[a:a + n]), "totalSize": len(rows), "Metadata": rows[a:a + n], **more}})
    def go(self, p):
        if p == "/identity": return self.out({"MediaContainer": {"machineIdentifier": "plexbox"}})
        if (self.headers.get("X-Plex-Token") or self.q.get("X-Plex-Token")) != "serverkey": return self.no(401)
        if p == "/library/sections": return self.out({"MediaContainer": {"Directory": [{"key": "1", "type": "movie", "title": "Фильмы"}, {"key": "2", "type": "show", "title": "Сериалы"}, {"key": "9", "type": "photo", "title": "Фото"}]}})
        if p == "/library/sections/1/all":
            rows = [self.film(i) for i in range(len(FILMS))]
            if self.q.get("title"): rows = [r for r in rows if self.q["title"].lower() in r["title"].lower()]
            if self.q.get("sort", "").startswith("year"): rows.sort(key=lambda r: -r["year"])
            return self.box(rows)
        if p == "/library/sections/2/all": return self.box([self.show(s) for s in range(2)])
        if p == "/library/onDeck": return self.box([self.film(1), self.ep(0, 1, 3)])
        if p.startswith("/photo/"):
            u = self.q["url"].split("/")
            if u[1] == "logo": return self.out(wordmark(u[2]), "image/png")
            if u[1] == "person": return self.out(person(u[2], int(self.q["width"]), int(self.q["height"])), "image/jpeg")
            return self.out(picture(u[2], int(self.q["width"]), int(self.q["height"])), "image/jpeg")
        if p.startswith("/library/parts/"): return self.file(film(int(p.split("/")[3])))
        if p.startswith("/library/streams/"): return self.out("1\n00:00:00,500 --> 00:00:20,000\nВнешние субтитры\n".encode(), "text/plain")
        if m := re.fullmatch(r"/library/metadata/(\w)([\d-]+)(/\w+)?", p):
            if m[3] == "/allLeaves": return self.box([self.ep(*x) for x in eps(int(m[2]))])
            if m[1] == "f": x = self.film(int(m[2]), True); x["Marker"] = [{"type": "intro", "startTimeOffset": 2000, "endTimeOffset": 9000}]; x["Media"][0]["Part"][0]["Stream"] = [{"streamType": 3, "key": "/library/streams/7", "languageCode": "rus", "displayTitle": "Русский"}]
            elif m[1] == "s": x = self.show(int(m[2]))
            else: x = self.ep(*map(int, m[2].split("-")))
            return self.box([x])
        if p == "/hubs/search": q = self.q["query"].lower(); return self.out({"MediaContainer": {"Hub": [{"type": "movie", "Metadata": [self.film(i) for i in range(len(FILMS)) if q in FILMS[i][0].lower()]}]}})
        if p == "/:/timeline": LOG.append(["plex", self.q["state"], self.q["ratingKey"], int(self.q["time"])]); STATE[self.q["ratingKey"]] = {"viewOffset": int(self.q["time"])}; return self.out({})
        if p in ("/:/scrobble", "/:/unscrobble"): LOG.append(["plex", p[3:], self.q["key"]]); STATE[self.q["key"]] = {"viewCount": 1} if "/s" in p else {}; return self.out(b"")
        if p.startswith("/video/:/transcode"): LOG.append(["plex", "transcode", self.q["maxVideoBitrate"]]); return self.file(film(0))
        self.no()
class Jelly(Base):
    kind = "jellyfin"; T = 10_000_000; quick = [False]
    def movie(self, i):
        t, y, text, r, d = FILMS[(i + 3) % len(FILMS)]; k = f"f{i}"
        return {"Id": k, "Type": "Movie", "Name": t, "ProductionYear": y, "Overview": text, "CommunityRating": r, "OfficialRating": "16+", "RunTimeTicks": d * self.T, "Genres": ["Фантастика"], "ImageTags": {"Primary": t}, "BackdropImageTags": [t], "MediaSources": [{"Id": k, "Size": 5 << 30, "MediaStreams": [{"Type": "Video", "Width": 3840, "Codec": "hevc", "VideoRange": "HDR"}, {"Type": "Subtitle", "IsExternal": True, "Index": 3, "Codec": "subrip", "Language": "rus"}]}], "UserData": {"PlaybackPositionTicks": (2400 if i == 0 else 0) * self.T, "Played": False} | STATE.get("j" + k, {}), "ProviderIds": {"Tmdb": str(100 + (i + 3) % len(FILMS))}, "LocalTrailerCount": int(i == 1), "People": [{"Type": "Actor", "Name": n, "Role": r, "Id": f"p{j}", "PrimaryImageTag": "person:" + n} for j, (n, r) in enumerate(CAST)]}
    def series(self): t, y, text, r = SHOWS[1]; return {"Id": "s1", "Type": "Series", "Name": t, "ProductionYear": y, "Overview": text, "CommunityRating": r, "ImageTags": {"Primary": t}, "BackdropImageTags": [t], "RecursiveItemCount": 8, "UserData": {"UnplayedItemCount": 6}}
    def ep(self, a, b): t = SHOWS[1][0]; return {"Id": f"e{a}-{b}", "Type": "Episode", "Name": f"Находка {b}", "SeriesName": t, "SeriesId": "s1", "SeriesPrimaryImageTag": t, "ParentIndexNumber": a, "IndexNumber": b, "RunTimeTicks": 1500 * self.T, "ImageTags": {"Primary": f"{t}{a}{b}"}, "UserData": {"Played": a == 1 and b < 3}}
    def go(self, p):
        if p == "/System/Info/Public": return self.out({"Id": self.kind, "ServerName": "Гостиная" if self.kind == "jellyfin" else "Дача", "Version": "12.0.1" if self.kind == "jellyfin" else "4.8.10", "ProductName": "Jellyfin Server" if self.kind == "jellyfin" else "Emby Server"})
        if "/Images/" in p and self.q["tag"].startswith("person:"): return self.out(person(self.q["tag"][7:], int(self.q["maxWidth"]), int(int(self.q["maxWidth"]) * 1.5)), "image/jpeg")
        if "/Images/" in p: return self.out(picture(self.q["tag"], int(self.q["maxWidth"]), int(int(self.q["maxWidth"]) * (1.5 if "Primary" in p and int(self.q["maxWidth"]) < 500 else .5625))), "image/jpeg")
        head = self.headers.get("Authorization" if self.kind == "jellyfin" else "X-Emby-Authorization") or ""
        if p == "/QuickConnect/Enabled": return self.out(True)
        if p == "/QuickConnect/Initiate": return self.out({"Code": "482913", "Secret": "sec"})
        if p == "/QuickConnect/Connect": self.quick[0] = not self.quick[0]; return self.out({"Authenticated": not self.quick[0]})
        good = {"AccessToken": "jkey", "User": {"Id": "u1", "Name": "Сергей"}}
        if p == "/Users/AuthenticateWithQuickConnect": return self.out(good)
        if p == "/Users/AuthenticateByName":
            b = json.loads(self.body); return self.out(good) if "DeviceId=" in head and (b["Username"], b["Pw"]) == ("sergey", "secret") else self.no(401)
        if self.kind == "jellyfin": ok = 'Token="jkey"' in head or self.q.get("ApiKey") == "jkey"  # старый вход в версии 12 выключен
        else: ok = self.headers.get("X-Emby-Token") == "jkey" or self.q.get("api_key") == "jkey"
        if not ok: return self.no(401)
        if self.kind == "emby": p = p.replace("/Users/u1/Items/Resume", "/UserItems/Resume").replace("/Users/u1/Views", "/UserViews").replace("/Users/u1/Items", "/Items").replace("/Users/u1/PlayedItems", "/UserPlayedItems")
        elif p.startswith("/Users/u1"): return self.no(404)
        rows = None
        if p == "/UserViews": rows = [{"Id": "m", "Type": "CollectionFolder", "Name": "Кино", "CollectionType": "movies"}, {"Id": "t", "Type": "CollectionFolder", "Name": "Сериалы", "CollectionType": "tvshows"}, {"Id": "live", "Name": "TV", "CollectionType": "livetv"}]
        elif p == "/UserItems/Resume": rows = [self.movie(0)]
        elif p == "/Shows/NextUp": rows = [self.ep(1, 3)]
        elif p == "/Shows/s1/Episodes": rows = [self.ep(a, b) for a in (1, 2) for b in range(1, 5)]
        elif p == "/Items":
            if self.q.get("SearchTerm") and "ParentId" not in self.q: rows = [self.movie(i) for i in range(6) if self.q["SearchTerm"].lower() in self.movie(i)["Name"].lower()]
            else: rows = [self.movie(i) for i in range(6)] if self.q.get("ParentId") == "m" else [self.series()]
        if rows is not None: a = int(self.q.get("StartIndex", 0)); return self.out({"Items": rows[a:a + int(self.q.get("Limit", 100))], "TotalRecordCount": len(rows)})
        if p.endswith("/LocalTrailers"): return self.out([self.movie(2)])
        if m := re.fullmatch(r"/Items/(.+)", p): return self.out(self.movie(int(m[1][1:])) if m[1][0] == "f" else self.series() if m[1][0] == "s" else self.ep(*map(int, m[1][1:].split("-"))))
        if p.startswith("/MediaSegments/"): return self.out({"Items": [{"Type": "Intro", "StartTicks": 3 * self.T, "EndTicks": 8 * self.T}]})
        if "/Subtitles/" in p: return self.out("1\n00:00:00,500 --> 00:00:20,000\nСубтитры Jellyfin\n".encode(), "text/plain")
        if m := re.match(r"/Videos/\w([\d-]+)/(stream|master)", p):
            if m[2] == "master": LOG.append([self.kind, "transcode", self.q["VideoBitrate"]])
            return self.file(film(int(m[1].split("-")[-1]) + 2))
        if p.startswith("/Sessions/Playing"): b = json.loads(self.body); LOG.append([self.kind, p.split("/")[-1], b["ItemId"], b["PositionTicks"] / self.T]); return self.out(b"", code=204)
        if p.startswith("/UserPlayedItems/"): LOG.append([self.kind, self.command, p.split("/")[-1]]); STATE["j" + p.split("/")[-1]] = {"Played": self.command == "POST", "PlaybackPositionTicks": 0}; return self.out({})
        self.no()
class Emb(Jelly): kind = "emby"
ALB = [("Ночной маршрут", "Полярный круг", 2024), ("Берега", "Лина Морось", 2022), ("Электричество", "Сад камней", 2025), ("Письма домой", "Старый причал", 2018), ("Высота", "Полярный круг", 2020)]
class Sonic(Base):
    def go(self, p):
        good = self.q.get("u") == "sergey" and self.q.get("t") == hashlib.md5(("secret" + self.q.get("s", "")).encode()).hexdigest()
        say = lambda **k: self.out({"subsonic-response": {"status": "ok", "version": "1.16.1", "type": "navidrome", **k}})
        if not good: return self.out({"subsonic-response": {"status": "failed", "type": "navidrome", "error": {"code": 40, "message": "Wrong username or password"}}})
        c = p.split("/")[-1].split(".")[0]; alb = lambda i: {"id": f"a{i}", "name": ALB[i][0], "artist": ALB[i][1], "year": ALB[i][2], "songCount": 4, "duration": 900, "coverArt": f"a{i}"}
        song = lambda i, n: {"id": f"t{i}-{n}", "title": f"{('Рассвет', 'Дорога', 'Окна', 'Последний свет')[n]}", "artist": ALB[i][1], "album": ALB[i][0], "track": n + 1, "duration": 215, "suffix": "flac", "bitRate": 912, "coverArt": f"a{i}"}
        if c == "ping": return say()
        if c == "getAlbumList2": a = int(self.q["offset"]); return say(albumList2={"album": [alb(i) for i in range(5)][a:a + int(self.q["size"])]})
        if c == "getPlaylists": return say(playlists={"playlist": [{"id": "p1", "name": "В дорогу", "songCount": 3, "duration": 700, "coverArt": "a2"}]})
        if c == "getPlaylist": return say(playlist={"entry": [song(i, 1) for i in range(3)]})
        if c == "getAlbum": i = int(self.q["id"][1:]); return say(album={**alb(i), "song": [song(i, n) for n in range(4)]})
        if c == "getCoverArt": return self.out(picture(ALB[int(self.q["id"][1:])][0], 400, 400), "image/jpeg")
        if c == "search3": q = self.q["query"].lower(); return say(searchResult3={"album": [alb(i) for i in range(5) if q in ALB[i][0].lower()], "song": []})
        if c == "stream": return self.file(SONGS[int(self.q["id"].split("-")[-1]) % len(SONGS)])
        if c == "scrobble": LOG.append(["subsonic", self.q["submission"], self.q["id"]]); return say()
        self.no()
class Dl(Base):
    def go(self, p):
        e = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
        if p == "/desc.xml": return self.out(f'<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><friendlyName>Роутер: медиатека</friendlyName><modelName>MiniDLNA</modelName><UDN>uuid:dl1</UDN><serviceList><service><serviceType>urn:schemas-upnp-org:service:ContentDirectory:1</serviceType><controlURL>/ctl</controlURL></service></serviceList></device></root>'.encode(), "text/xml")
        if p.startswith("/v/"): return self.file(film(int(p[3:].split(".")[0])))
        if p == "/ctl":
            i = re.search(r"<ObjectID>(.*?)</", self.body.decode())[1]; a = int(re.search(r"<StartingIndex>(\d+)", self.body.decode())[1])
            box = lambda k, t, n: f'<container id="{k}" childCount="{n}"><dc:title>{t}</dc:title><upnp:class>object.container.storageFolder</upnp:class></container>'
            vid = lambda k: f'<item id="v{k}"><dc:title>{FILMS[k][0]} &amp; Ко</dc:title><upnp:class>object.item.videoItem</upnp:class><res protocolInfo="http-get:*:video/x-matroska:*" duration="0:01:10.000" resolution="1920x1080" size="900">http://127.0.0.1:{P["dlna"]}/v/{k}.mkv</res></item>'
            rows = {"0": [box("64", "Видео", 4), box("1", "Музыка", 0)], "64": [box("65", "Отпуск", 2)] + [vid(k) for k in range(3)], "65": [vid(4), vid(5)]}.get(i, [])
            didl = '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">' + "".join(rows[a:]) + "</DIDL-Lite>"
            return self.out(f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:BrowseResponse xmlns:u="urn:schemas-upnp-org:service:ContentDirectory:1"><Result>{e(didl)}</Result><NumberReturned>{len(rows)}</NumberReturned><TotalMatches>{len(rows)}</TotalMatches></u:BrowseResponse></s:Body></s:Envelope>'.encode(), "text/xml")
        self.no()
class Tv(Base):
    asked = [0]
    def go(self, p):
        if p == "/pins": return self.out({"id": 7, "code": "abc"})
        if p == "/pins/7": self.asked[0] += 1; return self.out({"id": 7, "authToken": "account" if self.asked[0] > 1 else None})
        if p == "/resources": return self.out([{"name": "Домашний Plex", "provides": "server", "owned": True, "clientIdentifier": "plexbox", "accessToken": "serverkey", "connections": [{"uri": "http://127.0.0.1:1", "local": True, "relay": False, "address": "127.0.0.1", "port": 1}, {"uri": f"http://127.0.0.1:{P['plex']}", "local": True, "relay": False, "address": "127.0.0.1", "port": P["plex"]}]}, {"name": "Телефон", "provides": "player"}]) if self.headers.get("X-Plex-Token") == "account" else self.no(401)
        self.no()
CARDS = [(100 + i, *f[:4]) for i, f in enumerate(FILMS)]
class Lampac(Base):
    """Ответы сняты с настоящего Lampac NextGen 1.93; ключ доступа homekey, каталог - выдуманные фильмы."""
    runs = {}
    def card(self, i, tv=False):
        if tv: t, y, text, r = SHOWS[i % 2]; return {"id": 500 + i % 2, "name": t, "original_name": f"Series {i}", "original_language": "ru", "first_air_date": f"{y}-03-01", "overview": text, "vote_average": r, "vote_count": 900, "genre_ids": [18, 9648, 80][:2 + i % 2], "poster_path": f"/{t}.p.jpg", "backdrop_path": f"/{t}.b.jpg"}
        n, t, y, text, r = CARDS[i % len(CARDS)]; return {"id": n + (i // len(CARDS)) * 1000, "title": t if i < len(CARDS) else f"{t} {i // len(CARDS) + 1}", "original_title": f"Film {n}", "original_language": "en", "release_date": f"{y}-05-02", "overview": text, "vote_average": r, "vote_count": 900, "genre_ids": [[18, 53], [28, 12], [878, 18], [9648, 53], [35, 10751], [10752, 36, 18], [80, 53], [27, 14]][i % 8], "poster_path": f"/{t}.p.jpg", "backdrop_path": f"/{t}.b.jpg"}
    def go(self, p):
        host = f"http://127.0.0.1:{P['lampac']}"
        if p == "/rt/api/search/video/":  # Rutube: поиск, как его отдаёт сайт
            q = self.q["query"]; LOG.append(["rutube", q]); n = q.rsplit(" ", 2)[0]
            return self.out({"results": [{"id": "0" * 31 + "1", "title": f"{n} обзор фильма, трейлер 2024", "duration": 200}, {"id": "0" * 31 + "2", "title": f"{n} — Официальный трейлер ({q.split()[-2]})", "duration": 140}, {"id": "0" * 31 + "3", "title": f"{n} трейлер", "duration": 5000}]})
        if p == "/vksearch":  # страница поиска VK Видео
            q = self.q["q"]; LOG.append(["vk", q]); n = q.rsplit(" ", 2)[0]; none = "Полдень" in q or "экспресс" in q
            return self.out(("<html><head><meta charset=utf-8></head><body><h1>Поиск</h1>" + "".join(f'<div class="card"><a href="/video-77_{i}"><img alt=""></a><div><span>{d}</span><a href="/video-77_{i}">{t}</a></div></div>' for i, (t, d) in enumerate(() if none else ((f"{n} 2 трейлер на русском", "2:10"), (f"{n} — русский трейлер ({q.split()[-2]})", "2:35"), (f"{n} полный фильм", "1:58:00"), ("Клип", "3:00")))) + "</body></html>").encode(), "text/html")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/ytapi.js": LOG.append(["yt", "api"]); return self.out(("""window.YT={Player:function(id,o){var me=this,t=0,on=false,m=true,E=o.events,k=o.videoId,el=document.getElementById(id);var c=document.createElement('canvas');el.appendChild(c);c.style.cssText='width:100%;height:100%';
function draw(){c.width=el.clientWidth;c.height=el.clientHeight;var x=c.getContext('2d'),w=c.width,h=c.height,g=x.createLinearGradient(w*(t%12)/12,0,w,h);g.addColorStop(0,'#1e3a8a');g.addColorStop(.6,'#9d174d');g.addColorStop(1,'#b45309');x.fillStyle=g;x.fillRect(0,0,w,h);x.strokeStyle='#0f0';x.lineWidth=2;x.strokeRect(1,1,w-2,h-2);x.fillStyle='#fff';x.font='600 '+h/14+'px sans-serif';x.fillText('YouTube '+k+(on?' идёт':' стоит')+(m?', тихо':', звук'),w*.08,h*.52)}
this.mute=function(){m=true;draw()};this.unMute=function(){m=false;draw()};this.playVideo=function(){if(k=='rutrailer03'||k=='bad'){E.onError({data:101});return}on=true;setTimeout(function(){E.onStateChange({data:1})},250)};this.pauseVideo=function(){on=false;E.onStateChange({data:2})};this.getDuration=function(){return 12};this.getCurrentTime=function(){return t};
setInterval(function(){if(on)t+=.25;draw()},250);setTimeout(function(){E.onReady({})},300)}};setTimeout(function(){window.onYouTubeIframeAPIReady()},60);""").encode(), "application/javascript")
        if p == "/vkapi.js": return self.out(b"""var VK={VideoPlayer:function(f){var h={},me={on:function(e,c){(h[e]=h[e]||[]).push(c)}};['play','pause','mute','unmute'].forEach(function(m){me[m]=function(){f.contentWindow.postMessage('vk:'+m,'*')}});
window.addEventListener('message',function(e){if(e.source!=f.contentWindow)return;var d=JSON.parse(e.data);(h[d.e]||[]).forEach(function(c){c(d.s||{})})});setTimeout(function(){(h.inited||[]).forEach(function(c){c({})})},150);return me}};""", "application/javascript")
        if p == "/vkplayer" or p.startswith("/rt/play/embed/"):
            vk = p == "/vkplayer"; name = "VK " + self.q.get("id", "") if vk else "Rutube"; LOG.append(["player", name, self.path.split("?")[1]])
            js = """var on=false,m=true,t=0,c=document.querySelector('canvas'),x=c.getContext('2d');function r(o){parent.postMessage(JSON.stringify(o),'*')}
function draw(){c.width=innerWidth;c.height=innerHeight;var g=x.createLinearGradient(t*60%innerWidth,0,innerWidth,innerHeight);g.addColorStop(0,'#0f766e');g.addColorStop(.5,'#b45309');g.addColorStop(1,'#312e81');x.fillStyle=g;x.fillRect(0,0,c.width,c.height);x.fillStyle='rgba(255,255,255,.8)';x.font='600 '+innerHeight/16+'px sans-serif';x.fillText('NAME '+(on?'идёт':'стоит')+(m?', тихо':', звук'),innerWidth*.55,innerHeight*.45);x.fillStyle='#e11';x.fillRect(0,innerHeight-14,innerWidth*t/12,14)}
function play(){if(!on){on=true;ISVK?r({e:'started',s:{}}):r({type:'player:changeState',data:{state:'playing'}})}draw()}
window.addEventListener('message',function(e){var d=e.data,k=ISVK?d.replace('vk:',''):JSON.parse(d).type.replace('player:','');if(k=='play')play();if(k=='pause')on=false;if(k=='mute')m=true;if(/unmute/i.test(k))m=false;draw()});
setInterval(function(){if(on){t+=.25;ISVK?r({e:'timeupdate',s:{time:t,duration:12}}):r({type:'player:currentTime',data:{time:t,duration:12}});if(t>=12){on=false;ISVK?r({e:'ended'}):r({type:'player:playComplete',data:{}})}}draw()},250);
if(!ISVK)setTimeout(function(){r({type:'player:ready',data:{}})},200);if(/autoplay=(1|true)/.test(location.search)){m=!/muted=1|mute=true/.test(location.search);setTimeout(play,300)}draw();"""
            return self.out(("<html><head><meta charset=utf-8></head><body style='margin:0;overflow:hidden;background:#000'><canvas></canvas><script>" + js.replace("NAME", name).replace("ISVK", str(vk).lower()) + "</script></body></html>").encode(), "text/html")
        if p == "/api/capabilities": return self.out({"lampac": True, "version": "987d6c786b02465631f840e7f641f47b", "assignedUid": "95093eb3d2f04276", "features": {"online": 1}})
        if p == "/online.js": return self.out(b"// lite/events", "application/javascript")
        if p == "/app.min.js": return self.out(b"var key='00112233445566778899aabbccddeeff';", "application/javascript")
        if p.startswith("/tmdb/img/"): n = urllib.parse.unquote(p.rsplit("/", 1)[1])
        if p.startswith("/tmdb/img/") and ".l.png" in n: return self.out(wordmark(n.split(".")[0]), "image/png")
        if p.startswith("/tmdb/img/") and ".f.jpg" in n: return self.out(person(n.split(".")[0], 185, 278), "image/jpeg")
        if p.startswith("/tmdb/img/"): w = int(re.search(r"/w(\d+)/", p)[1]); return self.out(picture(n.split(".")[0], w, int(w * (1.5 if ".p." in n else .5625))), "image/jpeg")
        if p.startswith("/media/"): return self.file(film(int(p.split("/")[2])))
        if "homekey" not in (self.q.get("token"), self.q.get("uid")): return self.out({"accsdb": True, "msg": "Добавьте ключ в init.conf", "denymsg": None, "user": None})
        if p.startswith("/cub/red/api/reactions/get/"): return self.out({"secuses": True, "result": [{"type": "fire", "counter": 1840}, {"type": "nice", "counter": 960}, {"type": "think", "counter": 410}, {"type": "bore", "counter": 220}, {"type": "shit", "counter": 135}]})
        if m := re.fullmatch(r"/cub/red/api/discuss/get/(movie|tv)_(\d+)/(\d+)/(\w+)", p):
            LOG.append(["lampac", "discuss", m[2], m[3]]); T3 = ("Пересматриваю второй раз, и детали с дневником складываются совсем иначе.", "Начало затянуто, зато потом не оторваться.", "Звук шикарный, на хорошей акустике мурашки. Картинка тоже на уровне, особенно ночные сцены у воды, где почти ничего не видно, но всё понятно. Советую смотреть без перерыва и не читать описание, там раскрывают лишнее.", "Детям рано, взрослым самое то", "Ждал большего от финала &#128578;")
            return self.out({"secuses": True, "total": 14, "result": [{"id": k, "email": f"{w}@mail.example", "comment": T3[(k + int(m[3])) % 5], "liked": 40 - k * 3} for k, w in enumerate(("sergey_k", "Marta", "volna77", "Дед Мороз", "kinobaza", "olha", "tramontana", "Лев", "max", "ira")) if k + (int(m[3]) - 1) * 10 < 14]})
        if p == "/externalids": return self.out({"imdb_id": self.q.get("imdb_id", ""), "kinopoisk_id": "258687" if self.q.get("imdb_id") else "0"})
        if p.startswith("/tmdb/api/3/"):
            c = p[12:]; page = int(self.q.get("page", 1))
            if self.q.get("api_key") != "00112233445566778899aabbccddeeff": return self.out({"status_code": 7, "status_message": "Invalid API key", "success": False}, code=401)
            many = lambda rows, total: self.out({"page": page, "results": rows, "total_results": total, "total_pages": total // 20 + 1})
            if c.startswith("discover/tv") and self.q.get("with_genres") == "9648":  # каталог без перевода: название письмом страны, по-английски - обычное
                return many([{**self.card(0, True), "id": 777, "name": "Signal" if self.q["language"] == "en-US" else "\uc2dc\uadf8\ub110", "overview": "A radio from the past." if self.q["language"] == "en-US" else ""}], 1)
            if c == "configuration/countries": return self.out([{"iso_3166_1": a, "english_name": b, "native_name": d} for a, b, d in (("UA", "Ukraine", "Украина"), ("NO", "Norway", "Норвегия"), ("RU", "Russia", "Россия"))])
            if c.startswith("collection/"): return self.out({"id": 1, "parts": [{**self.card(i), "release_date": f"{2030 - i}-01-01"} for i in range(3)]})
            if c == "search/person": return self.out({"results": [{"id": 71, "name": self.q["query"]}]})
            if c.startswith("person/"):
                w = [{**self.card(i), "media_type": "movie", "character": f"Роль {i}", "release_date": f"{1994 + i * 2 % 33}-02-02", "popularity": 90 - i, "vote_count": 900 if i % 3 else 3} for i in range(14)]; w += [{**self.card(1, True), "media_type": "tv", "character": "Радист", "popularity": 50}, {"id": 900, "media_type": "tv", "name": "Вечерний разговор", "genre_ids": [10767], "character": "Self", "first_air_date": "2015-01-01", "popularity": 99}]
                return self.out({"id": int(c[7:]), "name": "Анна Вереск", "birthday": "1979-12-27", "deathday": None, "place_of_birth": "Одесса, Украина", "profile_path": "/Анна Вереск.f.jpg", "biography": "Актриса театра и кино. " * 40, "combined_credits": {"cast": w, "crew": [{**self.card(20), "media_type": "movie", "job": "Director", "popularity": 5}, {**self.card(0), "media_type": "movie", "job": "Producer"}]}})
            if c.startswith("discover/") and self.q.get("with_origin_country"): LOG.append(["country", self.q["with_origin_country"], c]); tv = "/tv" in c; return many([{**self.card(i + 3, tv), "id": (500 if tv else 100) + (i + 3) % (2 if tv else 8) + (0 if tv else (i + 3) // 8 * 1000), "origin_country": [self.q["with_origin_country"]]} for i in range(20)] if page == 1 else [], 20)
            if c.startswith(("trending/", "discover/")): tv = "/tv" in c; return many([self.card(i, tv) for i in range((page - 1) * 20, page * 20)] if not tv else [self.card(i, True) for i in range(2)] if page == 1 else [], 2 if tv else 640)
            if c.startswith("search/"): q = self.q["query"].lower(); rows = [{**self.card(i), "media_type": "movie"} for i in range(8) if q in CARDS[i][1].lower()] + [{**self.card(i, True), "media_type": "tv"} for i in range(2) if q in SHOWS[i][0].lower()]; return many(rows if page == 1 else [], len(rows))
            if c.endswith("/watch/providers"): P2 = lambda *n: [{"provider_id": i, "provider_name": x, "logo_path": "/x.jpg"} for i, x in enumerate(n)]; return self.out({"id": 1, "results": {"UA": {"link": "https://www.themoviedb.org/movie/1/watch?locale=UA", "flatrate": P2("Netflix", "Netflix Standard with Ads", "MEGOGO"), "rent": P2("Apple TV Store", "Незнакомый"), "ads": P2("SWEET.TV")}, "DE": {"flatrate": P2("Amazon Prime Video", "HBO Max", "RTL Plus Max Amazon Channel")}}})
            if c.endswith("/reviews"):
                ru = [{"id": "r1", "author": "kinoman", "author_details": {"name": "Олег Маяков", "rating": 9.0}, "created_at": "2025-03-04T10:00:00Z", "url": "https://www.themoviedb.org/review/r1", "content": "**Редкий случай**, когда тишина работает лучше спецэффектов. Маяк здесь - полноправный герой, а шторм снят так, что хочется закрыть окно.\r\n\r\nФинал оставляет вопросы, но они правильные. Отдельное спасибо композитору: одна нота держит напряжение почти десять минут, и ни разу не кажется, что её слишком много. Смотреть лучше поздно вечером и с хорошим звуком."}]
                en = ru + [{"id": f"e{k}", "author": a, "author_details": {"name": "", "rating": r}, "created_at": "2024-11-20T10:00:00Z", "url": "", "content": t} for k, (a, r, t) in enumerate((("CinemaSerf", 7.0, "A slow burner with a <em>terrific</em> central performance. The middle act drifts a little, but the last twenty minutes more than make up for it."), ("r96sk", 8.0, "Really enjoyed this one. The photography is gorgeous and the pacing is just right."), ("Manuel", None, "Good, not great.")))]
                return self.out({"page": 1, "results": ru if self.q["language"] == "ru-RU" else en, "total_results": 4})
            c_title = self.card(int(c.split("/")[1]) % 1000 - 100)["title"] if c.startswith("movie/") else SHOWS[int(c.split("/")[1]) % 2][0]
            if c.startswith("movie/"): return self.out({**self.card(int(c[6:]) % 1000 - 100), "runtime": 121, "imdb_id": "tt0816692", "tagline": "Маяк видит больше, чем показывает", "budget": 42000000, "revenue": 187500000, "belongs_to_collection": {"id": 9} if c[6:] == "100" else None, "production_countries": [{"iso_3166_1": "UA"}, {"iso_3166_1": "NO"}], "production_companies": [{"name": "Берег Фильм"}, {"name": "North Light"}], "recommendations": {"results": [self.card(i) for i in range(1, 9)]}, "genres": [{"id": 1, "name": "драма"}], "credits": {"crew": [{"id": 71, "name": "Олена Хвиля", "job": "Director"}, {"id": 72, "name": "Марк Юрьев", "job": "Screenplay"}, {"id": 73, "name": "Ида Норд", "job": "Original Music Composer"}], "cast": [{"id": 71 + j, "name": n, "character": r, "profile_path": f"/{n}.f.jpg" if j != 6 else None} for j, (n, r) in enumerate(CAST)]}, "images": {"backdrops": [{"file_path": f"/st{j}.jpg", "iso_639_1": None} for j in range(5)], "logos": [{"file_path": "/x.svg", "iso_639_1": None}, {"file_path": f"/{c_title}.l.png", "iso_639_1": "ru"}]}, "videos": {"results": [{"site": "YouTube", "key": "enenenenen1", "type": "Trailer", "official": True, "iso_639_1": "en"}, {"site": "YouTube", "key": f"rutrailer{int(c.split('/')[1]) % 100:02}", "type": "Trailer", "official": False, "iso_639_1": "ru"}]}})
            if c.startswith("tv/"):
                i = int(c[3:]) - 500; eps = lambda s: [{"episode_number": e, "name": f"Глава {e}", "air_date": "2024-01-01" if (s, e) != (2, 5) else "2099-01-01", "runtime": 48, "overview": "Ночью в эфире появляется чужой голос.", "still_path": f"/{SHOWS[i][0]}{s}{e}.b.jpg"} for e in range(1, 6)]
                return self.out({**self.card(i, True), "seasons": [{"season_number": 0, "episode_count": 3}, {"season_number": 1, "episode_count": 5}, {"season_number": 2, "episode_count": 5}], "number_of_episodes": 10, "external_ids": {"imdb_id": "tt1"}, "credits": {"crew": [{"id": 71, "name": "Олена Хвиля", "job": "Director"}, {"id": 72, "name": "Марк Юрьев", "job": "Screenplay"}, {"id": 73, "name": "Ида Норд", "job": "Original Music Composer"}], "cast": [{"id": 71 + j, "name": n, "character": r, "profile_path": f"/{n}.f.jpg" if j != 6 else None} for j, (n, r) in enumerate(CAST)]}, "images": {"backdrops": [{"file_path": f"/st{j}.jpg", "iso_639_1": None} for j in range(5)], "logos": [{"file_path": "/x.svg", "iso_639_1": None}, {"file_path": f"/{c_title}.l.png", "iso_639_1": "ru"}]}, "videos": {"results": [{"site": "YouTube", "key": "enenenenen1", "type": "Trailer", "official": True, "iso_639_1": "en"}, {"site": "YouTube", "key": f"rutrailer{int(c.split('/')[1]) % 100:02}", "type": "Trailer", "official": False, "iso_639_1": "ru"}]}, "genres": [{"name": "триллер"}], **{f"season/{s}": {"episodes": eps(s)} for s in (1, 2) if f"season/{s}" in self.q.get("append_to_response", "")}})
        if p == "/lite/events": k = "k" + str(len(self.runs)); self.runs[k] = [time.time(), self.q]; LOG.append(["lampac", "events", self.q.get("kinopoisk_id"), self.q["serial"]]); return self.out({"life": True, "memkey": k})
        if p == "/lifeevents":
            t0, q = self.runs[self.q["memkey"]]; n = min(10, int((time.time() - t0) / .35)); al = [("Пустой", "none", False), ("Альфа - 4K", "alpha", True), ("Бета - 1080p", "beta", True), ("Гамма", "gamma", True), ("Нужна Lampa", "rchy", True), ("Старый", "html", True), ("Дельта ~ 2160p", "delta", True), ("Геосайт (Грузинский)", "geo", True), ("Эпсилон ~ 720p", "eps", True), ("Pid<s>T</s>or ~ 2160p", "pidtor", True)]
            return self.out({"ready": n == 10, "tasks": 10, "head": n > 1, "pending": [a[1] for a in al[n:]], "online": sorted([{"name": a, "url": f"{host}/lite/{b}", "index": i, "show": c, "balanser": b, "rch": b == "rchy"} for i, (a, b, c) in enumerate(al[:n])], key=lambda x: not x["show"])})
        if p.startswith("/lite/"):
            b, tv, s = p[6:], self.q.get("serial") == "1", self.q.get("s"); v = self.q.get("t", "0"); here = f"{host}/lite/{b}?rjson=true&serial=1"
            T9 = [("Дубляж, LostFilm", "2160p", "24.6 GB /  HDR  / H.265  / Dolby Vision ", 152, "a"), ("Дубляж", "1080p", "9.8 GB /  SDR ", 64, "b"), ("Многоголосый", "1080p", "4.1 GB /  SDR  / H.265 ", 3, "c"), ("", "720p", "2.2 GB /  SDR ", 0, "d")]  # раздачи - так их отдаёт модуль PidTor
            if b == "pidtor" and tv and not s: return self.out({"type": "season", "data": [{"method": "link", "id": i, "url": f"{here}&s={i}", "name": f"{i} сезон"} for i in (1, 2)]})
            if b == "pidtor" and tv: return self.out({"type": "similar", "data": [{"method": "link", "url": f"{host}/lite/pidtor/serial/{h * 40}?s={s}&rjson=true", "similar": True, "year": 0, "title": v9, "details": f"{q} / {m} / {n}"} for v9, q, m, n, h in T9]})
            if b == "pidtor": return self.out({"type": "movie", "data": [{"method": "play", "url": f"{host}/lite/pidtor/s{h * 40}?tr=x", "translate": v9 or "По умолчанию", "voice_name": f"{q} / {m} / {n}", "quality": None, "maxquality": q, "title": v9} for v9, q, m, n, h in T9]})
            if b.startswith("pidtor/serial/"): LOG.append(["torrent", "files", b[-3:]]); time.sleep(1); return self.out({"type": "episode", "data": [{"method": "play", "url": f"{host}/lite/pidtor/s{b[14:]}?tr=x&tsid={k + 1}", "s": int(s), "e": k + 1, "name": f"Mayak.S0{s}E0{e}.1080p.mkv", "title": "x"} for k, e in enumerate((2, 1, 3, 4, 5))]})
            if b.startswith("pidtor/s"): LOG.append(["torrent", "play", b[8:11], self.q.get("tsid")]); time.sleep(1.5); return self.file(film(1))
            voices = [{"method": "link", "url": f"{here}&s={s}&t={i}", "active": str(i) == v, "name": n} for i, n in enumerate(("Дубляж", "Многоголосый", "Оригинал"))]
            if b == "none": return self.out({})
            if b == "html":
                return self.out(("<div class=\"videos__line\"><div class=\"videos__item videos__movie selector focused\" media=\"\" data-json='" + json.dumps({"method": "play", "url": f"{host}/media/1", "title": "Старый"}, ensure_ascii=False) + "'><div class=\"videos__item-imgbox videos__movie-imgbox\"></div><div class=\"videos__item-title\">Дубляж &amp; Ко</div></div><!--1080p--></div>").encode(), "text/html")
            if tv and not s: return self.out({"type": "season", "maxquality": "2160p", "data": [{"method": "link", "id": i, "url": f"{here}&s={i}", "name": f"{i} сезон"} for i in (1, 2)]})
            if tv: return self.out({"type": "episode", "voice": voices, "data": [{"method": "call", "url": f"{host}/lite/{b}/video?s={s}&e={e}&t={v}", "stream": "x", "s": int(s), "e": e, "name": f"{e} серия", "title": f"x ({e} серия)"} for e in range(1, 6)]})
            if b.endswith("/video"): LOG.append(["lampac", "play", self.q["s"], self.q["e"], v]); return self.out({"method": "play", "url": f"{host}/media/{LONG} or http://127.0.0.1:1/x", "quality": {"2160p": f"{host}/media/2", "1080p": f"{host}/media/{LONG}"}, "headers": {"Referer": "http://x.example/"}, "subtitles": [{"method": "link", "url": f"{host}/lite/subs", "label": "Русские"}], "segments": {"ad": [], "skip": [{"start": 2, "end": 9}]}})
            if b == "subs": return self.out("1\n00:00:00,500 --> 00:00:20,000\nСубтитры Lampac\n".encode(), "text/plain")
            if b == "gamma": return self.out({"type": "similar", "data": [{"method": "link", "url": f"{host}/lite/beta?rjson=true&serial=0", "similar": True, "year": 2019, "title": "Похожее название", "details": "другой год"}]})
            if b == "geo": return self.out({"type": "movie", "data": [{"method": "play", "url": f"{host}/media/1", "translate": "По умолчанию", "maxquality": "1080p"}]})
            if b == "eps": return self.out({"type": "movie", "data": [{"method": "play", "url": f"{host}/media/1", "translate": n, "details": d} for n, d in (("LostFilm", ""), ("Дубляж [TS]", "звук из кинозала"), ("Украинский дубляж", ""), ("Одноголосый, Гаврилов", ""))]})
            if b == "delta": return self.out({"type": "movie", "data": [{"method": "play", "url": f"{host}/media/2", "translate": "Дубляж [Rus, Чистый звук]"}]})
            return self.out({"type": "movie", "data": [{"method": "play", "url": f"{host}/media/{i + 1}", "quality": {"2160p": f"{host}/media/{i + 1}", "1080p": f"{host}/media/3"}, "translate": n, "maxquality": q, "title": n} for i, (n, q) in enumerate((("Дубляж", "2160p"), ("Многоголосый", "1080p"), ("Оригинал", "1080p")))]})
        self.no()
def udp(n, reply):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", port + n))
    while True:
        d, a = s.recvfrom(9000); r = reply(d); r and s.sendto(r, a)
def dns(_d):
    nm = lambda t: b"".join(bytes([len(x.encode())]) + x.encode() for x in t.split(".")) + b"\0"
    a = nm("_smb._tcp.local") + struct.pack(">HHI", 12, 1, 60); full = nm("NAS._smb._tcp.local"); a += struct.pack(">H", len(full)) + full
    srv = struct.pack(">HHH", 0, 0, 445) + nm("nas.local"); a += full + struct.pack(">HHIH", 33, 1, 60, len(srv)) + srv
    return struct.pack(">HHHHHH", 0, 0x8400, 0, 2, 0, 0) + a
jd = lambda i, n, q: json.dumps({"Address": f"http://127.0.0.1:{P[q]}", "Id": i, "Name": n}).encode()
for n, r in ((10, lambda d: f"HTTP/1.0 200 OK\r\nContent-Type: plex/media-server\r\nName: Домашний Plex\r\nPort: {P['plex']}\r\nResource-Identifier: plexbox\r\n".encode()), (11, lambda d: jd("jellyfin", "Гостиная", "jellyfin") if b"Jelly" in d else jd("emby", "Дача", "emby")), (12, lambda d: f"HTTP/1.1 200 OK\r\nLOCATION: http://127.0.0.1:{P['dlna']}/desc.xml\r\nST: x\r\n\r\n".encode()), (13, dns)): threading.Thread(target=udp, args=(n, r), daemon=True).start()
for n, h in (("plex", Plex), ("jellyfin", Jelly), ("emby", Emb), ("subsonic", Sonic), ("dlna", Dl), ("lampac", Lampac)): threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", P[n]), h).serve_forever, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", P["tv"]), Tv).serve_forever()
