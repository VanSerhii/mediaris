"""Проверка домашних серверов на местных двойниках: python3 tests/test_servers.py [ПАПКА]"""
import json, os, subprocess, sys, time, urllib.request
top = sys.argv[1] if len(sys.argv) > 1 else "/srv/media"; here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(here))
import gi
for n, v in (("Gtk", "4.0"), ("Gsk", "4.0"), ("Adw", "1")): gi.require_version(n, v)
from mediaris import servers as S, net
from mediaris.net import NetError
PORT = 8200; box = subprocess.Popen([sys.executable, here + "/net_server.py", top, str(PORT)]); time.sleep(1.2); bad = []
def ok(name, good, info=""): print("✓" if good else "✗", name, "" if good else info); good or bad.append(name)
def plays(url, name):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", url], capture_output=True, text=True, timeout=30); ok(name, bool(r.stdout.strip()), r.stderr[-200:])
log = lambda: json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/_log"))
def denied(call):
    try: call(); return False
    except NetError as e: return e.code == 401 or "пароль" in str(e)
try:
    S.PlexLogin.BASE = f"http://127.0.0.1:{PORT + 5}"
    L = S.PlexLogin("me"); ok("plex: страница входа", "clientID=me" in L.page and "code=abc" in L.page); ok("plex: ждём разрешения", L.token() == ""); t = L.token(); ok("plex: разрешение получено", t == "account")
    rows = L.servers(t); ok("plex: серверы учётной записи", [r["name"] for r in rows] == ["Домашний Plex"], rows)
    p = S.make({"id": 1, **rows[0]}, "me"); ok("plex: адрес выбран из живых", p.check() and p.url.endswith(str(PORT)), (p.url, p.problem))
    ok("plex: чужой ключ не проходит", not S.make({"id": 1, "kind": "plex", "url": p.url, "token": "zzz"}, "me").check())
    libs = p.libraries(); ok("plex: библиотеки", [(l.title, l.n) for l in libs] == [("Фильмы", 8), ("Сериалы", 2)], libs)
    home = p.home(); ok("plex: продолжить", home[0][0] == "going" and [i.type for i in home[0][2]] == ["movie", "episode"] and home[0][2][0].position == 1900)
    films, n = p.browse(libs[0], 0, 5); ok("plex: страница фильмов", len(films) == 5 and n == 8 and films[0].quality == "4K" and films[0].rating == 8.1, films[:1])
    ok("plex: поиск в библиотеке", [f.title for f in p.browse(libs[0], text="сад")[0]] == ["Стеклянный сад"]); ok("plex: общий поиск", [f.title for f in p.search("залив")] == ["Огни залива"])
    full = p.details(films[0]); ok("plex: актёры и описание", len(full.cast) == 8 and full.cast[0][2] and "маяка" in full.summary)
    subs, marks = p.extras(films[0]); ok("plex: субтитры и заставка", len(subs) == 1 and marks == [(2.0, 9.0, "intro")], (subs, marks))
    show = p.browse(libs[1])[0][0]; e = p.children(show); ok("plex: серии", len(e) == 8 and (e[4].season, e[4].episode) == (2, 1) and e[0].watched and show.seen == 2)
    plays(p.stream(films[2]), "plex: поток"); p.stream(films[2], 4); plays(p.stream(films[2], 4), "plex: сжатый поток"); ok("plex: битрейт", ["plex", "transcode", "4000"] in log())
    p.report(films[0], "playing", 61, 7000); p.mark(films[2], True); ok("plex: место и отметка", ["plex", "playing", "f0", 61000] in log() and ["plex", "scrobble", "f2"] in log() and p.details(films[2]).watched)
    ok("plex: картинка", net.fetch(films[0].cover)[:2] == b"\xff\xd8")
    for kind, off in (("jellyfin", 1), ("emby", 2)):
        found = S.identify(f"127.0.0.1:{PORT + off}", "me"); ok(f"{kind}: узнан по адресу", found["kind"] == kind, found); j = S.make({"id": 2, **found}, "me")
        ok(f"{kind}: неверный пароль", denied(lambda: j.login("sergey", "нет"))); j.login("sergey", "secret"); ok(f"{kind}: вход", j.token == "jkey" and j.check(), j.problem)
        libs = j.libraries(); ok(f"{kind}: библиотеки", [(l.title, l.n) for l in libs] == [("Кино", 6), ("Сериалы", 1)], libs)
        h = j.home(); ok(f"{kind}: продолжить и следующая серия", [i.type for i in h[0][2]] == ["movie", "episode"] and h[0][2][0].position == 2400, h[0])
        f = j.browse(libs[0])[0]; ok(f"{kind}: фильм", f[1].quality == "4K HDR" and f[1].back, f[1]); e = j.children(j.browse(libs[1])[0][0]); ok(f"{kind}: серии", len(e) == 8 and e[5].season == 2)
        plays(j.stream(f[1]), f"{kind}: поток"); subs, marks = j.extras(f[1]); ok(f"{kind}: субтитры", len(subs) == 1 and net.fetch(subs[0][0])[:1] == b"1")
        if kind == "jellyfin": ok("jellyfin: заставка", marks == [(3.0, 8.0, "intro")]); c, s = j.quick(); q = S.make({"id": 3, **found}, "me"); ok("jellyfin: вход по коду", c == "482913" and not q.quick_done(s) and q.quick_done(s) and q.check())
        j.report(f[1], "start", 0, 100); j.report(f[1], "playing", 42, 100); j.report(f[1], "stopped", 43, 100); ok(f"{kind}: отчёт о просмотре", [x[1] for x in log() if x[0] == kind and x[2] == "f1"] == ["Playing", "Progress", "Stopped"], log())
        j.mark(f[2], True); ok(f"{kind}: просмотрено", j.details(f[2]).watched); ok(f"{kind}: поиск", len(j.search("сад")) == 1)
    n = S.identify(f"http://127.0.0.1:{PORT + 3}"); ok("navidrome: узнан", n["kind"] == "subsonic" and n["name"] == "Navidrome", n)
    m = S.make({"id": 4, **n, "user": "sergey", "token": S.Subsonic.seal("secret")}); ok("navidrome: вход", m.check(), m.problem); ok("navidrome: пароль не хранится", "secret" not in m.token)
    ok("navidrome: неверный пароль", denied(S.make({"id": 4, **n, "user": "sergey", "token": S.Subsonic.seal("x")}).ping))
    libs = m.libraries(); a = m.browse(libs[0])[0]; ok("navidrome: альбомы", len(a) == 5 and a[0].artist == "Полярный круг"); t = m.children(a[0]); ok("navidrome: песни", len(t) == 4 and t[1].title == "Дорога"); plays(m.stream(t[1]), "navidrome: поток")
    ok("navidrome: плейлист", len(m.children(m.browse(libs[1])[0][0])) == 3); ok("navidrome: поиск", len(m.search("берега")) == 1)
    from mediaris import lampac as LP
    for a, b in {"192.168.1.5": ("http://192.168.1.5:9118", ""), "http://h.example/online/js/K%40y": ("http://h.example", "K@y"), "https://h.example/lampac/online.js?token=t1": ("https://h.example/lampac", "t1"), "nas.local:9118/on.js": ("http://nas.local:9118", ""), "https://h.example/?uid=u7": ("https://h.example", "u7")}.items(): ok("lampac: ссылка " + a, LP.split_link(a) == b, LP.split_link(a))
    A = f"127.0.0.1:{PORT + 6}"; f = S.identify(A, "me", kind="lampac"); ok("lampac: узнан", f["kind"] == "lampac" and f["token"] == "", f); ok("lampac: узнан и без подсказки", S.identify(A)["kind"] == "lampac"); f2 = S.identify(f"http://{A}/online/js/homekey"); ok("lampac: ссылка с ключом", f2["token"] == "homekey" and f2["url"] == "http://" + A, f2)
    x = S.make({"id": 7, **f}, "me"); ok("lampac: без ключа не пускает", not x.check() and "своих" in x.problem, x.problem); x = S.make({"id": 7, **f, "token": "bad"}, "me"); ok("lampac: чужой ключ", not x.check() and "не принял" in x.problem, x.problem)
    l = S.make({"id": 7, **f2}, "me"); ok("lampac: вход", l.check(), l.problem); ok("lampac: ключ не уходит на чужие адреса", "homekey" not in l.sign("http://127.0.0.1:82061/x") and "homekey" not in l.sign("https://other.example/x") and "token=homekey" in l.sign(l.url + "/x"))
    libs = l.libraries(); ok("lampac: разделы каталога", len(libs) == 4 and len(libs[0].covers) == 4, libs); fl, n = l.browse(libs[0], 0, 80); ok("lampac: каталог", len(fl) == 80 and n == 640 and len({r.id for r in fl}) == 80, (len(fl), n)); ok("lampac: поиск", {r.type for r in l.search("а")} == {"movie", "show"})
    d = l.link(l.details(fl[0])); ok("lampac: карточка", d.duration == 7260 and len(d.cast) == 8 and d.tube == "rutrailer00" and d.logo and d.kinopoisk == "258687", d); got = []; l.sources(d, lambda *a: got.append(a), lambda: False); v_ = l.votes(d); r_ = l.reviews(d); t_ = l.talk(d); ok("lampac: реакции, рецензии, отзывы", v_["fire"] == 1840 and len(r_) == 1 and r_[0]["who"] == "Олег Маяков" and "<" not in r_[0]["text"] and len(t_[0]) == 10 and t_[1] == 14 and all("@" not in x["who"] for x in t_[0]), (v_, len(r_), t_[1])); g_ = next(x for x in l.genres() if x["id"] == "genre:detective"); f_ = l.browse(g_)[0]; g_["shows"] = True; o_ = l.browse(g_, 0, 20)[0]; ok("lampac: жанры и название без перевода", len(f_) == 80 and o_[0].title == "Signal" and o_[0].summary.startswith("A radio"), (len(f_), o_[:1])); ok("lampac: полки и поиск", [x[0] for x in l.home()] == ["new", "new", "more", "more"] and l.find("бер")[0].title == "Дальний берег"); ok("lampac: источники приходят по одному", len(got) > 2 and [r["balanser"] for r in got[-1][0]] == ["alpha", "beta", "gamma", "html", "delta", "geo", "eps", "pidtor"] and got[-1][1:] == (10, 10), got[-1])
    src = {r["balanser"]: r["url"] for r in got[-1][0]}; m = l.open(src["alpha"], d); ok("lampac: варианты фильма", m.kind == "movie" and [LP.row_name(r, d) for r in m.rows] == ["Дубляж", "Многоголосый", "Оригинал"] and LP.row_quality(m.rows[0]) == "4K"); u = l.resolve(m.rows[0], 1080); ok("lampac: предел качества", u[1] == "1080p" and "/media/3" in u[0], u); plays(u[0], "lampac: поток")
    h = l.open(src["html"], d); ok("lampac: старый формат ответа", h.kind == "movie" and h.rows[0]["name"].startswith("Дубляж & Ко"), h.rows); ok("lampac: похожие названия", l.open(src["gamma"], d).kind == "similar")
    s = l.details(l.browse(libs[1])[0][0]); e = l.children(s); ok("lampac: серии, без невышедших", len(e) == 9 and e[-1].episode == 4, [(i.season, i.episode) for i in e])
    from mediaris import watch as W
    nd = W.dig(l, src["beta"], e[6], "Оригинал", s); ok("lampac: сезон и озвучка найдены", nd.kind == "episode" and W.fits(nd, e[6]) and next(v["name"] for v in nd.voices if v["active"]) == "Оригинал", nd.voices); u = l.resolve(nd.rows[1]); ok("lampac: серия по запросу", u[1] == "2160p" and u[2] == {"Referer": "http://x.example/"} and len(u[3]) == 1 and u[4] == [(2.0, 9.0, "intro")], u); plays(u[0], "lampac: поток серии")
    LP.PORT = PORT + 6; near = []; LP.neighbours(lambda *a: near.append(a), ["127.0.0.1", "127.0.0.2"]); ok("lampac: найден в сети", (f"http://{A}", "127.0.0.1") in near, near); S.LAMPAC_HOSTS = ["127.0.0.1"]
    S.SHOUT = {k: [("127.0.0.1", PORT + i)] for k, i in (("gdm", 10), ("jelly", 11), ("ssdp", 12), ("mdns", 13))}; seen = []; S.discover(seen.append, 1.5)
    ok("поиск в сети: нашлись все", sorted(x["kind"] for x in seen if x["name"] != "") == ["dlna", "emby", "jellyfin", "lampac", "plex", "share"], seen); ok("поиск: папка NAS", any(x["url"] == "smb://127.0.0.1/" and x["name"] == "NAS" for x in seen), seen)
    d = S.make({"id": 5, **next(x for x in seen if x["kind"] == "dlna")}); ok("dlna: отвечает", d.check(), d.problem); libs = d.libraries(); ok("dlna: разделы", [x.title for x in libs] == ["Видео", "Музыка"])
    r = d.browse(libs[0])[0]; ok("dlna: папка и фильмы", [x.type for x in r] == ["folder", "video", "video", "video"] and r[1].duration == 70 and r[1].quality == "HD" and r[1].title.endswith("& Ко"), r[1]); plays(d.stream(r[1]), "dlna: поток")
    d.extra["control"] = "http://127.0.0.1:1/ctl"; ok("dlna: сменился адрес каталога", d.check(), d.problem)
    f = S.make({"id": 6, "kind": "share", "url": "file://" + top + "/Видео/Фильмы", "name": "Папка"}); ok("папка: отвечает", f.check(), f.problem); r = f.browse(f.item(id=f.url, type="folder"))[0]; ok("папка: содержимое", any(x.type == "video" and x.url.startswith("/") for x in r) or any(x.type == "folder" for x in r), r[:2])
    ok("адрес smb", S.identify(r"\\nas\films") == {"kind": "share", "name": "films", "url": "smb://nas/films"})
    try: S.identify("127.0.0.1:1"); ok("нет сервера", False)
    except NetError as e: ok("нет сервера", bool(str(e)))
finally: box.kill()
print("ИТОГ: ошибок", len(bad), bad)
