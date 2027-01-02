"""Проверки без окна: python3 tests/test_core.py"""
import os, sys, tempfile, time, json, threading, gzip, http.server, functools
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
top = tempfile.mkdtemp(); os.environ.update(XDG_CONFIG_HOME=top+"/c", XDG_DATA_HOME=top+"/d", XDG_CACHE_HOME=top+"/k", LANG="ru_RU.UTF-8")
import numpy as np
from mediaris import base, db as dbm, iptv, analyze, net, scan
base.set_language("ru")
good = bad = 0
def ok(name, cond, info=""):
    global good, bad
    good += bool(cond); bad += not cond
    print("✓" if cond else "✗", name, info if not cond or info else "")

for path, want in {
    "/v/Interstellar.2014.2160p.UHD.BluRay.x265.mkv": ("Interstellar", 2014, "", 0, 0),
    "/v/Blade Runner 2049 (2017) [1080p].mkv": ("Blade Runner 2049", 2017, "", 0, 0),
    "/v/Dark.S02E05.Lost.and.Found.1080p.WEB-DL.mkv": ("Lost and Found", 0, "Dark", 2, 5),
    "/v/Чернобыль/Сезон 1/1x03 Открой широко.mkv": ("Открой широко", 0, "Чернобыль", 1, 3),
    "/v/2012.mkv": ("2012", 0, "", 0, 0), "/v/1917.2019.mkv": ("1917", 2019, "", 0, 0),
    "/v/отпуск_море.mp4": ("отпуск море", 0, "", 0, 0)}.items():
    got = base.film_name(path); ok("имя фильма " + os.path.basename(path), got == want, got if got != want else "")

text = '''#EXTM3U url-tvg="http://x/epg.xml.gz" catchup="shift" catchup-days="3"
#EXTINF:-1 tvg-id="one" tvg-logo="http://l/1.png" group-title="Новости, общие",Первый, главный HD
#EXTVLCOPT:http-user-agent=Smart TV
http://s/1.m3u8
#EXTINF:0 tvg-chno="7" catchup="default" catchup-source="http://a/{start}/{duration:60}/${end}/{Y}-{m}",Второй
#EXTGRP:Спорт
http://s/2.ts|Referer=http://r/&User-Agent=A%20B
#EXTINF:-1,Кино
http://s/film.mkv
'''
info, items = iptv.parse_m3u(text)
ok("M3U: адрес программы", info["epg"] == "http://x/epg.xml.gz")
ok("M3U: запятая в кавычках", items[0]["name"] == "Первый, главный HD" and items[0]["grp"] == "Новости, общие")
ok("M3U: заголовки", items[0]["headers"] == {"User-Agent": "Smart TV"} and items[1]["headers"] == {"Referer": "http://r/", "User-Agent": "A B"} and items[1]["url"] == "http://s/2.ts")
ok("M3U: номер, группа, фильм", items[1]["num"] == 7 and items[1]["grp"] == "Спорт" and items[2]["kind"] == "movie" and items[0]["kind"] == "live")
ok("время XMLTV", iptv.stamp("20261224180000 +0300") == iptv.stamp("20261224150000 +0000") == 1798124400)
ok("имя канала", iptv.plain("Первый канал HD (+2)") == iptv.plain("первый канал"))

now = int(time.time()); start, stop = now - 7200, now - 3600
class C(dict):
    __getattr__ = dict.get
ch = lambda **k: C({"catchup": "shift", "days": 3, "template": "", "url": "http://s/1.m3u8", **k})
ok("архив shift", iptv.archive_url(ch(), start, stop).startswith(f"http://s/1.m3u8?utc={start}&lutc="))
ok("архив по шаблону", iptv.archive_url(ch(catchup="default", template=items[1]["template"]), start, stop) == f"http://a/{start}/60/{stop}/" + time.strftime("%Y-%m", time.gmtime(start)))
ok("архив flussonic", iptv.archive_url(ch(catchup="flussonic", url="http://f/ch/index.m3u8?t=1"), start, stop) == f"http://f/ch/index-{start}-3600.m3u8?t=1")
ok("архив xtream", "/timeshift/u/p/60/" in iptv.archive_url(ch(catchup="xc", url="http://h:80/live/u/p/55.ts"), start, stop))
ok("архив: слишком давно", iptv.archive_url(ch(), now - 9 * 86400, now - 8 * 86400) == "")

# сервер: список, программа, Xtream
fmt = lambda t: time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(t))
xml = '<?xml version="1.0"?><tv><channel id="one"><display-name>Первый</display-name></channel><channel id="z9"><display-name>Второй HD</display-name></channel>' + "".join(
    f'<programme channel="{c}" start="{fmt(now-1800+i*3600)}" stop="{fmt(now+1800+i*3600)}"><title>{c} {i}</title><desc>Ё</desc></programme>' for c in ("one", "z9", "чужой") for i in range(5)) + "</tv>"
class H(http.server.BaseHTTPRequestHandler):
    names = "Первый"
    def log_message(self, *a): pass
    def do_GET(self):
        p = self.path; body = b""
        if p.startswith("/list"): body = text.replace("http://x/", f"http://127.0.0.1:{port}/").replace("http://s/1", H.names + "http://s/1" if 0 else "http://s/" + H.names[:0] + "1").encode()
        elif p.startswith("/epg"): body = gzip.compress(xml.encode())
        elif p.startswith("/player_api"):
            if "password=bad" in p: body = b'{"user_info":{"auth":0}}'
            elif "get_live_streams" in p: body = json.dumps([{"num": 1, "name": "X1", "stream_id": 5, "category_id": "2", "epg_channel_id": "one", "tv_archive": 1, "tv_archive_duration": "4"}]).encode()
            elif "get_vod_streams" in p: body = json.dumps([{"num": 1, "name": "Film", "stream_id": 6, "category_id": "2", "container_extension": "mkv"}]).encode()
            elif "categories" in p: body = b'[{"category_id":"2","category_name":"Cat"}]'
            elif "get_series_info" in p: body = b'{"info":{"plot":"p"},"episodes":{"1":[{"id":"9","episode_num":1,"title":"E1","container_extension":"mp4"}]}}'
            elif "get_series" in p: body = b'[{"series_id":3,"name":"Show","category_id":"2"}]'
            else: body = b'{"user_info":{"auth":1,"status":"Active","exp_date":"1900000000","max_connections":"2"}}'
        else: self.send_error(404); return
        self.send_response(200); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); port = srv.server_port
threading.Thread(target=srv.serve_forever, daemon=True).start()
d = dbm.DB()
sid = d.insert("sources", kind="m3u", name="Т", url=f"http://127.0.0.1:{port}/list")
src = lambda i: d.one("SELECT * FROM sources WHERE id=?", i)
ok("обновление списка", iptv.refresh(d, src(sid)) == 3)
n = iptv.load_epg(d, src(sid)); ok("программа: только нужные каналы", n == 10, n)
rows = {r.name: r for r in d.channels()}
ok("программа привязана по коду и имени", rows["Первый, главный HD"].epg == f"{sid}:one" and rows["Второй"].epg == f"{sid}:z9", [r.epg for r in rows.values()])
nowp = d.now_all(); ok("сейчас в эфире", nowp[f"{sid}:one"].title == "one 0")
d.toggle_fav("channels", "id", rows["Второй"].id); iptv.refresh(d, src(sid))
ok("избранное живёт после обновления", [r.name for r in d.channels(group="*fav")] == ["Второй"])
ok("поиск без регистра и ё", len(d.channels(search="ВТОР")) == 1)
xid = d.insert("sources", kind="xtream", name="X", url=f"127.0.0.1:{port}", user="u", **{"pass": "p"})
iptv.refresh(d, src(xid)); x = d.channels(group="Cat")[0]
ok("Xtream: канал, фильм, сериал", x.url.endswith("/live/u/p/5.ts") and x.days == 4 and len(d.channels("movie", "Cat")) == 1 and len(d.channels("series")) == 1)
ok("Xtream: серии", iptv.Xtream(f"127.0.0.1:{port}", "u", "p").seasons(3)["seasons"][1][0]["url"].endswith("/series/u/p/9.mp4"))
d.run("UPDATE sources SET pass='bad' WHERE id=?", xid)
try: iptv.refresh(d, src(xid)); ok("неверный пароль", False)
except net.NetError as e: ok("неверный пароль понятен, каналы целы", "пароль" in str(e) and len(d.channels(group="Cat")) == 1)
try: net.fetch("ftp://x"); ok("чужая схема", False)
except net.NetError: ok("чужая схема", True)
ok("отчёт без секретов", "secret" not in base.hide_secrets("open http://h/live/u/secret/1.ts password=secret"))

# скорость на большом списке
big = "#EXTM3U\n" + "".join(f'#EXTINF:-1 tvg-id="i{i}" group-title="G{i%80}",Канал {i}\nhttp://h/{i}.ts\n' for i in range(30000))
open(top + "/big.m3u", "w").write(big); bid = d.insert("sources", kind="m3u", name="B", url=top + "/big.m3u")
t = time.time(); iptv.refresh(d, src(bid)); took = time.time() - t; ok("30 000 каналов", took < 6, f"{took:.1f} с")

# звук
m = top + "/m"; os.makedirs(m + "/Альбом")
f = lambda name, *a: os.system("ffmpeg -v error -y " + " ".join(a) + f" '{m}/{name}'")
f("Альбом/01 - Тон.flac", "-f lavfi -i sine=1000:d=8", "-metadata title='Тон' -metadata artist='Ёлка' -metadata album='Альбом' -metadata date=2020-01-02 -metadata track=1/9")
f("Группа - Песня.mp3", "-f lavfi -i sine=200:d=3")
os.makedirs(m + "/v"); f("v/Show.S01E02.mkv", "-f lavfi -i testsrc2=s=640x360:d=6 -c:v libx264 -preset ultrafast")
res = scan.scan(d, [m], [m]); ok("обход папок", res == {"added": 3, "removed": 0, "errors": 0}, res)
tr = d.find_tracks("елка")[0]; ok("теги", (tr.title, tr.year, tr.track, round(tr.duration)) == ("Тон", 2020, 1, 8), tuple(tr)[4:13])
ok("имя из файла", d.find_tracks("песня")[0].artist == "Группа")
v = d.one("SELECT * FROM videos"); ok("видео: сериал и кадр", v.show == "Show" and v.episode == 2 and os.path.exists(v.thumb) and v.height == 360)
os.unlink(m + "/Группа - Песня.mp3"); ok("удалённый файл исчезает", scan.scan(d, [m], [m])["removed"] == 1)
os.rename(m, m + "x"); ok("отключённый диск не стирает медиатеку", scan.scan(d, [m], [m])["removed"] == 0); os.rename(m + "x", m)
p = analyze.analyze(tr.path, 8); a = np.load(p); peak = int(a["bands"][60].argmax()); marks = analyze.edges() * analyze.RATE / analyze.SIZE
ok("спектр: пик на 1000 Гц", marks[peak] <= 1015 and marks[peak + 1] >= 985, f"{marks[peak]:.0f}-{marks[peak+1]:.0f}")
ok("спектр: кадры по времени", abs(len(a["bands"]) - 240) <= 2, len(a["bands"]))
ok("волна: середина громче", a["wave"][400, 1] > a["wave"][400, 0] * 3)
# кривая эквалайзера против настоящего фильтра
import subprocess
gains = [6, 0, -4, 0, 5, 0, 0, -6, 0, 3]
chain = ",".join(f"equalizer=f={q}:t=o:w={analyze.EQ_WIDTH}:g={g}" for q, g in zip(analyze.EQ_FREQS, gains))
raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc='if(eq(n,0),0.5,0)':s=48000:d=1", "-af", chain, "-f", "f32le", "-"], capture_output=True).stdout
real = 20 * np.log10(np.abs(np.fft.rfft(np.frombuffer(raw, "<f4"))) / .5 + 1e-9); q = np.array([40, 100, 125, 400, 500, 1000, 4000, 9000, 16000])
diff = np.abs(real[q] - analyze.eq_curve(gains, q)).max(); ok("кривая эквалайзера = фильтр", diff < .1, f"{diff:.3f} дБ")
from mediaris import servers
from mediaris import lampac
ok("отзыв без разметки", lampac.plain("**A** <b>b</b>&amp; [c](http://x)\r\n\n\n\nsnake_case *d*") == "A b& c\n\nsnake_case d", repr(lampac.plain("**A** <b>b</b>&amp; [c](http://x)\r\n\n\n\nsnake_case *d*")))
V = lambda k, t, l, o=False, s="YouTube": {"site": s, "key": k, "type": t, "iso_639_1": l, "official": o}
ok("трейлер: язык и вид", lampac.pick([V("a", "Trailer", "en", True), V("b", "Teaser", "ru"), V("c", "Trailer", "ru"), V("d", "Trailer", "ru", True, "Vimeo")], "ru") == "c" and lampac.pick([V("a", "Clip", "ru"), V("b", "Trailer", "en")], "ru") == "b" and lampac.pick([], "ru") == "")
from mediaris import engine
ok("YouTube только в его проигрывателе", all(map(engine.TUBE.search, ("https://www.youtube.com/watch?v=x", "https://youtu.be/x", "ytdl://https://m.youtube.com/x", "https://music.youtube.com/x"))) and not any(map(engine.TUBE.search, ("https://vimeo.com/1", "https://notyoutube.com/x", "https://a.example/youtube.com"))))
import json as J_, tempfile as F_
from mediaris import watch, art
ok("источники: имя и качество", [watch.split_name(x) for x in ("VideoHUB ~ 1080p", "Filmix - 480p", "VK Видео", "A-B - 4K HDR")] == [("VideoHUB", "1080p", False), ("Filmix", "480p", True), ("VK Видео", "", True), ("A-B", "4K HDR", True)])
ok("источники: качество числом", [watch.height(x) for x in ("4K HDR", "1080p Ultra", "FHD", "HD", "", None, "2160")] == [2160, 1080, 1080, 720, 0, 0, 2160])
ok("источники: вид озвучки", [watch.voice_kind(x) for x in ("Дубляж [Rus, Чистый звук]", "Проф. многоголосый", "Одноголосый, Гаврилов", "Украинский дубляж", "Оригинал", "LostFilm", "")] == ["dub", "many", "few", "uk", "orig", "many", ""])
base.language = "ru"; V2 = lambda n, v, q="", note="": watch.Variant({"name": n, "balanser": n}, v, q, note=note).weigh(0, 1080, None, "")
order = sorted([V2("Filmix - 480p", "Дубляж [Rus, Чистый звук]"), V2("Aladin ~ 2160p", "Дубляж"), V2("HDVB ~ 1080p", "Дубляж"), V2("Geosaitebi (Грузинский)", ""), V2("Cam ~ 1080p", "Дубляж [TS]"), V2("Collaps ~ 720p", "Оригинал")], key=lambda v: -v.score)
ok("источники: порядок как на записи", [v.name for v in order] == ["Aladin", "HDVB", "Filmix", "Collaps", "Cam", "Geosaitebi"], [(v.name, round(v.score, 1)) for v in order])
ok("названия: чужое письмо", bool(lampac.STRANGE.search("\uD06C\uB85C\uC2A4 2")) and not any(map(lampac.STRANGE.search, ("Дюна: часть третья", "Amélie", "Їжак", "Ağ", "Ελλάδα"))))
ok("торрент: узнаём источник", [watch.is_torrent({"balanser": b, "name": n}) for b, n in (("pidtor", "Pid<s>T</s>or ~ 2160p"), ("alpha", "Альфа"), ("jac", "Jac"), ("jacket2", "Жакет"), ("", "TorrServer"))] == [True, False, True, False, True])
ok("торрент: подпись раздачи", watch.swarm("2160p / 24.6 GB /  HDR  / H.265  / Dolby Vision  / 152") == (int(24.6 * (1 << 30)), 152, ["HDR", "Dolby Vision", "H.265"]) and watch.swarm("1080p / 700,5 МБ / SDR") == (int(700.5 * (1 << 20)), None, []) and watch.swarm("") == (0, None, []))
def files(*names):
    rows = [{"name": n, "e": i} for i, n in enumerate(names, 1)]; watch.number_files(rows); return [r["e"] for r in rows]
ok("торрент: номера серий", files("Mayak.S01E02.mkv", "Mayak.S01E01.mkv") == [2, 1] and files("3 серия.avi", "4 серия.avi") == [3, 4] and files("a.mkv", "b.mkv") == [1, 2] and files("x.S01E05.mkv", "extra.mkv") == [1, 2])
from mediaris import ways
ok("торрент: нужная скорость", ways.speed_text(int(24.6 * (1 << 30)), 7260).split()[-2] == "36" and ways.speed_text(0, 7260) == "" and ways.speed_text(1 << 30, 0) == "")
from mediaris import clips, speech, person
base.language = "ru"; F = {"id": "m1", "title": "Дюна: Часть третья", "original": "Dune: Part Three", "year": 2026}; D = {"id": "m2", "title": "Дюна", "original": "Dune", "year": 2021}
ok("трейлер: тот фильм", clips.choose(F, [("a", "Дюна 2 — трейлер (2024)", 150), ("b", "Дюна: Часть третья — Русский трейлер (2026)", 155), ("c", "Дюна часть третья полный фильм", 9000)]) == "b")
ok("трейлер: не продолжение", clips.choose(D, [("a", "Дюна 2 трейлер 2024", 150), ("b", "Дюна II - официальный трейлер", 150), ("c", "Дюна (2021) трейлер", 150)]) == "c")
ok("трейлер: без обзоров и чужих", clips.choose(D, [("a", "Дюна обзор трейлера 2021", 150), ("b", "Реакция на трейлер Дюна 2021", 200), ("c", "Песчаный червь трейлер 2021", 100), ("d", "Дюна 2021 трейлер", 4000)]) == "")
ok("трейлер: по оригинальному имени", clips.choose(F, [("x", "DUNE: PART THREE | Official Trailer", 150)]) == "x")
from mediaris import lampac as LP
V = lambda k, t, l, d, off=True, site="YouTube": {"key": k, "type": t, "iso_639_1": l, "published_at": d, "official": off, "site": site, "name": k}
from mediaris import scenes as SC, net as NT
class Srv:
    id, url = "s1", "http://x"
    asked = []
    def link(self, f): return f
    def open(self, url, film=None, wait=0):
        self.asked.append(url)
        if url.endswith("/lite/hdvb"): return LP.Node("movie", rows=[{"translate": "Дубляж [TS]", "url": "ts"}, {"translate": "Оригинал", "url": "o"}, {"translate": "Дубляж", "url": "d"}])
        e = NT.NetError("нет"); e.code = 404; raise e
    def resolve(self, row, limit, wait): return row["url"], "", {"Referer": "r"}, [], []
    def sources(self, *a): raise AssertionError("не нужно")
class Ap: settings = {"lampac_hidden": ["aladin"]}
ok("подложка: дубляж, не экранка", SC.find(Ap, Srv(), {"id": "m1"}) == ("d", {"Referer": "r"}, "hdvb"))
time.sleep(.2); Srv.asked.clear(); ok("подложка: дальше сразу к знакомому", SC.find(Ap, Srv(), {"id": "m2"})[2] == "hdvb" and len(Srv.asked) == 1, Srv.asked)
ok("скрытый источник", SC.hidden(Ap, "Aladin") and not SC.hidden(Ap, None))
from mediaris import aid as AI, subs as SU, couch as CO, phone as PO, later as LA
from mediaris.servers import Item as It
ok("метки: пустые края и мусор", AI.read({"intro": [{"start_ms": None, "end_ms": 60000}], "recap": [{"start_ms": 61000, "end_ms": 62000}], "credits": [{"start_ms": 2700000, "end_ms": None}]}, 2800) == [(0.0, 60.0, "intro"), (2700.0, 2800, "credits")])
class Md:
    def __init__(self, **k): self.extra = {"net": It(k)}
ok("метки: номер серии и фильма", AI.place(Md(kind="lampac", type="episode", id="x", showid="t77", season=2, episode=3)) == {"tmdb_id": "77", "season": 2, "episode": 3} and AI.place(Md(kind="jellyfin", type="movie", id="9f", tmdb="603")) == {"tmdb_id": "603"} and AI.place(Md(kind="dlna", type="movie", id="a")) is None)
with open("/tmp/hash.bin", "wb") as f: f.write(b"\1" + b"\0" * 199999)
ok("отпечаток файла", SU.film_hash("/tmp/hash.bin") == f"{200001:016x}" and SU.film_hash("/tmp/none") == "", SU.film_hash("/tmp/hash.bin"))
row = [(0, 0, 100, 50), (120, 5, 100, 50), (240, 0, 100, 50), (10, 80, 100, 50), (900, 60, 40, 20)]
ok("стрелки: соседи", [CO.choose(row[0], [None] + row[1:], w, True) for w in ("right", "down", "left", "up")] == [1, 3, None, None] and CO.choose(row[2], row[:2] + [None] + row[3:], "left", True) == 1)
ok("пульт: только своя сеть", [PO.near(h) for h in ("192.168.1.5", "10.0.0.2", "::ffff:192.168.0.9", "fe80::1%eth0", "8.8.8.8", "мусор")] == [True] * 4 + [False] * 2)
ok("список: подпись", LA.note({"type": "show"}, False, "2×05,2099-01-14") == "2×05 · 14.01.2099" and LA.note({"type": "movie"}, True, ",2020-01-01") != "")
from mediaris import outside as OU, find as FI, speech as SP, room as RO
c = OU.command("mpv --player-operation-mode=pseudo-gui -- %U", "mpv.desktop", "http://a/b", "Имя\nещё", 40, {"User-Agent": "Z", "Referer": "http://r", "X-A": "1"}, ["http://s"], "/g")
ok("mpv: ключи до --", c.index("--start=40.0") < c.index("--") and c[-1] == "http://a/b" and "--force-media-title=Имя ещё" in c and "--http-header-fields-append=X-A: 1" in c, c)
c = OU.command("/usr/bin/vlc --started-from-file %U", "vlc.desktop", "http://a/b", "Имя", 40, {"User-Agent": "Z"}, ["http://s"])
ok("vlc: свойства после адреса", "--started-from-file" not in c and c.index(":start-time=40.0") > c.index("http://a/b") and ":http-user-agent=Z" in c, c)
c = OU.command("/usr/bin/flatpak run --command=x --file-forwarding io.mpv.Mpv @@u %U @@", "io.mpv.Mpv.desktop", "file:///a b", spot=9)
ok("flatpak: ключи до @@u", c.index("--start=9.0") < c.index("@@u") < c.index("file:///a b") < c.index("@@"), c)
ok("прочий плеер: только адрес", OU.command("showtime --new-window %U", "org.gnome.Showtime.desktop", "u", "т", 9) == ["showtime", "--new-window", "u"] and OU.command("foo", "foo.desktop", "u") == ["foo", "u"])
ok("чего плеер не примет", OU.left("vlc", {"User-Agent": 1, "X-A": 1}) == {"x-a"} and not OU.left("mpv", {"X": 1}) and OU.left("totem", {"Referer": 1}) == {"referer"})
ok("тот же фильм", FI.same({"title": "Дюна: Часть вторая", "year": 2024}, "дюна часть вторая", 2023) and not FI.same({"title": "Дюна", "year": 1984}, "Дюна", 2021) and FI.same({"title": "X", "tmdb": "5"}, "Y", 0, "5") and not FI.same({"title": "Y", "tmdb": "6"}, "Y", 0, "5") and FI.same({"title": "Dune", "year": 2021}, "Дюна", 2021, "", "Dune"))
ok("голос: что просили", [SP.wish(t) for t in ("Включи радио джаз.", "найди фильм Дюна", "поставь песню Лето", "канал Планета", "Дюна", "радио")] == ["radio", "film", "music", "tv", "", ""])
ok("голос: само название", [SP.tidy(t) for t in ("Включи радио джаз.", "Поставь песню «Лето».", "Хочу посмотреть Дюна, часть третья")] == ["джаз", "Лето", "Дюна часть третья"], [SP.tidy(t) for t in ("Включи радио джаз.", "Поставь песню «Лето».", "Хочу посмотреть Дюна, часть третья")])
from mediaris import advise as AV, taste as TA, say as SY
q = lambda t: {k: v for k, v in vars(AV.parse(t)).items() if v}
ok("просьба: на вечер", q("Предложи мне, пожалуйста, посмотреть что-то на вечер") == {"asked": True})
ok("просьба: уточнения", q("Посоветуй детектив не длиннее двух часов") == {"asked": True, "keys": ["detective"], "minutes": 122} and q("что посмотреть с детьми") == {"asked": True, "kids": True} and q("посоветуй сериал из моего сервера") == {"asked": True, "kind": "show", "here": True}, q("Посоветуй детектив не длиннее двух часов"))
ok("просьба: названия фильмов не просьбы", not any(AV.parse(t).asked for t in ("Дюна", "Что-то не так с Гектором", "История игрушек", "Настоящий детектив", "Криминальное чтиво", "Хороший, плохой, злой", "Something's Gotta Give", "Ужас Амитивилля")), [t for t in ("Дюна", "Что-то не так с Гектором", "История игрушек", "Настоящий детектив", "Криминальное чтиво", "Хороший, плохой, злой", "Something's Gotta Give", "Ужас Амитивилля") if AV.parse(t).asked])
ok("просьба: другие языки", all(AV.parse(t).asked for t in ("порадь щось на вечір", "suggest something funny for tonight", "Zaproponuj coś na wieczór", "Was soll ich heute Abend schauen", "Que regarder ce soir ?", "¿Qué puedo ver esta noche?", "Cosa posso guardare stasera?", "O que assistir hoje à noite?", "Bu akşam ne izlesem")))
ok("жанры по-разному названы", TA.keys({"genres": ["Mystery", "Боевик и Приключения"]}) == ["detective", "action", "adventure"] and TA.keys({"gids": [9648, 16]}) == ["detective", "cartoon"], TA.keys({"genres": ["Mystery", "Боевик и Приключения"]}))
pk = lambda t, keys, **k: AV.Pick(t, k.pop("year", 2020), keys=keys, **k)
rows = [pk("А", ["comedy"], rating=9), pk("Б", ["detective"], rating=7), pk("В", ["horror"], rating=9), pk("Г", ["detective"], rating=8, minutes=170), pk("Д", ["family", "cartoon"], rating=7)]
got = lambda w, t={"detective": 1.0, "horror": -1.0}, known=(): [p.title for p in AV.rank([pk(p.title, p.keys, rating=p.rating, minutes=p.minutes) for p in rows], w, t, known, {}, spice=0)]
ok("совет: любимое первым, запрещённого нет", got(AV.Wish())[:2] == ["Г", "Б"] and "В" not in got(AV.Wish()), got(AV.Wish()))
ok("совет: просьба важнее", got(AV.Wish(keys=["comedy"])) == ["А"] and got(AV.Wish(kids=True)) == ["Д"] and "Г" not in got(AV.Wish(minutes=105)))
ok("совет: виденного нет", "Г" not in got(AV.Wish(), known=[("movie", "г", 2020, "", "x")]))
ok("голос: числа словами", [SY.words(n) for n in (0, 21, 114, 1917, 2001, 9000)] == ["ноль", "двадцать один", "сто четырнадцать", "тысяча девятьсот семнадцать", "две тысячи один", "девять тысяч"], [SY.words(n) for n in (0, 21, 114, 1917, 2001, 9000)])
ok("голос: имена и предложения", SY.loud("На Jellyfin: «Дюна 2»", "ru") == "На Джеллифин: «Дюна два»" and len(SY.pieces("Вы часто смотрите: детективы, криминал. Советую «Огни залива». Уже есть.")) == 2)
ok("трейлеры каталога: порядок", [k for k, *_r in LP.tubes([V("en", "Trailer", "en", "2026"), V("old", "Trailer", "ru", "2024"), V("new", "Trailer", "ru", "2025"), V("cam", "Clip", "ru", "2026"), V("tz", "Teaser", "ru", "2026"), V("vm", "Trailer", "ru", "2026", site="Vimeo"), V("bts", "Behind the Scenes", "ru", "2026")], "ru")] == ["new", "old", "tz", "en", "cam"])
ok("трейлер: длительность", [clips.lengths(t) for t in ("2:35Дюна", "1:58:00 фильм", "без", "10:05")] == [155, 7080, 0, 605])
ok("голос: лишние слова", [speech.tidy(t) for t in ("Хочу посмотреть «Чужой Ромул».", "Дюна, часть третья", "Найди фильм Начало", "Фильм")] == ["Чужой Ромул", "Дюна часть третья", "Начало", "Фильм"], [speech.tidy(t) for t in ("Хочу посмотреть «Чужой Ромул».", "Дюна, часть третья", "Найди фильм Начало", "Фильм")])
ok("артист: возраст и десятилетия", person.age("1979-12-27", "2020-12-26") == 40 and person.age("1979-12-27", "2020-12-27") == 41 and person.age("") == 0 and person.years([{"year": 1994}, {"year": 2016}, {"year": 0}]) == [(1990, 1), (2000, 0), (2010, 1)])
class W3: settings = {"lampac_first": "vkmovie"}
vk = watch.Variant({"name": "VK Видео ~ 2160p", "balanser": "vkmovie"}, "Дюна 2021 Дубляж", "1080p").weigh(0, 1080, None, "", "vkmovie"); up = watch.Variant({"name": "Альфа", "balanser": "a"}, "Дубляж", "2160p").weigh(0, 2160, None, "", "vkmovie")
ok("источники: VK первым", vk.score > up.score and watch.Variant({"name": "VK", "balanser": "vkmovie"}, "Дубляж [TS]", "1080p").weigh(0, 1080, None, "", "vkmovie").score < up.score)
lum = lambda c: sum(k * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
ok("белое на кнопке читается", all(1.05 / (lum(art.under_white(c)) + .05) > 4.3 for c in ((.8, .7, .6), (1, 1, .3), (.3, .9, .9), (.1, .1, .1))))
ok("ключ YouTube", servers.youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1") == servers.youtube("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ" and servers.youtube("https://vimeo.com/1") == "")
from mediaris import light as LI, saver as SA
import numpy as NP
ear = LI.Ear(1); quiet = NP.full(48, .1, NP.float32); hit = quiet.copy(); hit[:8] = .9
for i in range(600): ear.hear(hit if i % 30 < 4 else quiet, 1 / 60)
ok("скринсейвер: удары музыки", 18 <= round(ear.goal) <= 21, ear.goal)
for i in range(600): ear.hear(hit if i % 6 < 3 else quiet, 1 / 60)
ok("скринсейвер: не чаще трёх вспышек в секунду", ear.goal <= 51, ear.goal)
for i in range(300): ear.hear(NP.zeros(48, NP.float32), 1 / 60)
ok("скринсейвер: тишина", ear.loud < .01 and ear.beat < .01)
tune = lambda c: [max(range(3), key=lambda i: t[i]) for t in SA.tones(c, "fluid")]
ok("скринсейвер: цвета обложки", tune(["#ff6a3d"])[0] == 0 and len({tuple(t) for t in SA.tones(["#ff6a3d", "#ff6b3e", "#ff6c3f"], "fluid")}) == 3 and SA.tones(["#808080"], "fluid") == SA.tones(None, "fluid"))
ok("скринсейвер: выбор картин", SA.chosen({"saver_off": ["fluid"]}) == list(LI.SCENES[1:]) and len(SA.chosen({"saver_off": list(LI.SCENES)})) == 9 and all(os.path.exists(os.path.join(LI.HERE, n + ".jpg")) for n in LI.SCENES))
from mediaris.glide import Glide, nearer
import time as TM
way = [100.0]
while way[-1] != 20: way.append(nearer(way[-1], 20))
ok("громкость: мелкие шаги", len(way) < 80 and all(a / b <= 1.031 for a, b in zip(way, way[1:])), len(way))
seen = []; g = Glide(seen.append, 100); g.to(40); TM.sleep(.15); g.to(80); TM.sleep(1); g.to(0); TM.sleep(1.8); g.close()
ok("громкость: доходит до цели и до тишины", seen[-1] == 0 and 80 in seen and not g.thread.is_alive(), seen[-3:])
def level(saved):
    path = os.path.join(tempfile.mkdtemp(), "s.json"); json.dump(saved, open(path, "w")); s = base.Settings(path); return s["volume"], s["muted"], s["volume_system"]
ok("громкость: переход со старой версии", level({"volume": 35.0, "muted": True}) == (100, False, False) and level({"volume": 35.0, "volume_common": False}) == (35, False, False) and level({"volume": 60.0, "volume_system": False}) == (60, False, False) and level({"volume": 130.0}) == (130, False, False))
print(f"ИТОГ: {good} из {good + bad}"); sys.exit(bool(bad))
