"""Аудиокниги, день и ночь, перенос: проверка без окна. python3 tests/test_books.py [ПАПКА С КНИГАМИ]"""
import json, os, shutil, sys, tempfile, time
TMP = tempfile.mkdtemp(); os.environ.update(HOME=TMP, XDG_CONFIG_HOME=TMP + "/c", XDG_DATA_HOME=TMP + "/d", XDG_CACHE_HOME=TMP + "/k")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mediaris import backup, base, books, day, podcasts, scan
from mediaris.db import DB
bad = n = 0
def ok(name, good, note=""):
    global bad, n
    n += 1; bad += not good
    if not good: print("✗", name, note)
base.set_language("ru")
# ---- имена и порядок
ok("порядок глав", sorted(["Глава 10.mp3", "Глава 2.mp3", "Глава 1.mp3"], key=books.order) == ["Глава 1.mp3", "Глава 2.mp3", "Глава 10.mp3"])
ok("автор и чтец из папки", books.split_name("Илья Сомов - История звёзд (читает Анна Вереск)") == ("Илья Сомов", "История звёзд", "Анна Вереск"), books.split_name("Илья Сомов - История звёзд (читает Анна Вереск)"))
ok("просто название", books.split_name("Город_за_туманом") == ("", "Город за туманом", ""))
for bad_, good in (("Ãëàâà 1", "Глава 1"), ("Müller", "Müller"), ("Été à Paris", "Été à Paris"), ("Глава", "Глава"), ("Çà et là", "Çà et là")): ok("подпись " + good, scan.unmess(bad_) == good, scan.unmess(bad_))
g = books.group(["/b/А/К/CD1/1.mp3", "/b/А/К/CD2/1.mp3", "/b/x.mp3", "/b/А/п.m4b", "/b/А/в.m4b", "/b/12/1.mp3"], ["/b"])
ok("диски - одна книга", len(g["/b/А/К"]) == 2, g); ok("m4b отдельно", "/b/А/п.m4b" in g and "/b/А/в.m4b" in g); ok("файл в корне", g.get("/b/x.mp3") == ["/b/x.mp3"]); ok("книга с именем-числом", "/b/12" in g, g)
ok("отмотка", [books.rewind(x) for x in (60, 7200, 2 * 86400, 30 * 86400)] == [3, 10, 20, 40])
# ---- настоящие файлы
ROOT = sys.argv[1] if len(sys.argv) > 1 else "/srv/books"
if os.path.isdir(ROOT):
    db = DB(TMP + "/x.db"); r = books.scan(db, [ROOT], ["/srv/books_m"]); L = {b.title: b for b in books.listing(db)}
    ok("книг", len(L) == 11 and r["added"] == 12, (sorted(L), r))
    b = L["Город за туманом"]; ok("автор, чтец, год", (b.author, b.voice, b.year, b.n) == ("Вера Лунина", "Пётр Ясень", 2019, 12), tuple(b)); ok("описание cp1251", b.descr.startswith("Маленький порт"), b.descr); ok("обложка", os.path.exists(b.image))
    e = db.all("SELECT * FROM episodes WHERE pod=? ORDER BY number", b.id); ok("глава 10 на месте", e[9].title == "Лампа в окне", [x.title for x in e])
    b = L["Краткая история звёзд"]; ok("диски", (b.author, b.voice, b.n) == ("Илья Сомов", "Анна Вереск", 6), tuple(b)); ok("номера вместо 01", db.value("SELECT title FROM episodes WHERE pod=?", b.id) == "№ 1", db.value("SELECT title FROM episodes WHERE pod=?", b.id))
    b = L["Хлеб и соль"]; row = db.one("SELECT * FROM episodes WHERE pod=? ORDER BY id LIMIT 1", b.id); ok("главы m4b", [c["title"] for c in podcasts.chapters(row)] == ["Вступление", "Закваска", "Печь", "Стол"], row.marks); ok("чтец m4b", b.voice == "Олег Дрозд", b.voice)
    b = L["Зимняя дорога"]; ok("старые подписи", b.author == "Николай Ветров", b.author)
    ok("второй обход пуст", books.scan(db, [ROOT], ["/srv/books_m"]) == {"added": 0, "removed": 0})
    b = L["Город за туманом"]; e = db.all("SELECT * FROM episodes WHERE pod=? ORDER BY number", b.id)
    ok("начало", books.spot(db, b.id).number == 1); db.run("UPDATE episodes SET done=1 WHERE pod=? AND number<4", b.id); ok("следующая глава", books.spot(db, b.id).number == 4); db.run("UPDATE episodes SET position=100, last=5 WHERE id=?", e[3].id); ok("начатая глава", books.spot(db, b.id).number == 4)
    one = books.one(db, b.id); ok("прослушано", abs(one.heard - (320 + 340 + 360 + 100)) < 3, one.heard); ok("слушаю", [x.title for x in books.listing(db, state="now")] == ["Город за туманом"]); db.run("UPDATE episodes SET done=1 WHERE pod=?", L["Зимняя дорога"].id); ok("прослушанные", [x.title for x in books.listing(db, state="done")] == ["Зимняя дорога"])
    ok("поиск по чтецу", [x.title for x in books.listing(db, "ясень")] == ["Город за туманом"]); ok("подкасты не путаются", podcasts.going(db) == [])
    ok("диск отключили - книги целы", books.scan(db, ["/нет/такой"], []) and db.value("SELECT count(*) FROM pods") in (0, 12))
# ---- солнце
at = lambda *a: time.mktime((*a, 0, 0, 0, -1)); os.environ["TZ"] = "Europe/Warsaw"; time.tzset()
S = {"scheme_sun": True, "scheme_day": "07:00", "scheme_night": "20:00"}
ok("зима в Варшаве", [day.night(S, at(2026, 12, 28, h, 0)) for h in (6, 9, 14, 17, 23)] == [True, False, False, True, True]); ok("лето", not day.night(S, at(2026, 6, 28, 20, 30)) and day.night(S, at(2026, 6, 28, 22, 0)))
r = day.bounds(S, at(2026, 12, 28, 12, 0)); ok("восход 7:45, закат 15:30", abs(r[0] - 465) < 3 and abs(r[1] - 930) < 3, r)
S["scheme_sun"] = False; ok("по часам", [day.night(S, at(2026, 6, 1, h, 0)) for h in (6, 7, 19, 20)] == [True, False, False, True]); S.update(scheme_day="22:00", scheme_night="6:00"); ok("наоборот", [day.night(S, at(2026, 6, 1, h, 0)) for h in (23, 5, 6, 12)] == [False, False, True, True])
ok("полярный день и ночь", day.sun(at(2026, 6, 28, 12, 0), (69.6, 18.9)) is None and day.sun(at(2026, 12, 28, 12, 0), (69.6, 18.9)) == 0)
# ---- разделы
s = base.Settings(TMP + "/s.json"); ok("порядок обычный", base.sections(s)[:3] == ["home", "music", "video"]); s["nav_order"] = ["books", "tv"]; o = base.sections(s); ok("свой порядок", o.index("books") < o.index("tv") and set(o) == set(base.SECTIONS), o); base.show_section(s, "radio", False); ok("скрыт", not base.shows(s, "radio")); base.show_section(s, "podcasts", False); ok("подкасты свои", s["pod_on"] is False)
# ---- перенос
base.DATA = base.DATA; db = DB(); db.insert("servers", kind="plex", name="Дом", url="http://x", token="ТАЙНА"); db.insert("tracks", path=base.HOME + "/Музыка/а_б%.mp3", title="а", mtime=5, fav=1); db.insert("tracks", path="/mnt/диск/б.mp3", title="б", mtime=5); db.insert("epg", ch="1", start=1, stop=2, title="x"); db.insert("pods", feed="book:" + base.HOME + "/Книги/К", title="К", sub=5, link=base.HOME + "/Книги/К")
s = base.Settings(); s.update(music_dirs=[base.HOME + "/Музыка"], palette="ocean", width=999); s.save()
F = TMP + "/f.mediaris"; c = backup.save(F, db.path, s); ok("счёт", (c["servers"], c["books"], c["loved"]) == (1, 1, 1), c); ok("только свой", os.stat(F).st_mode & 0o777 == 0o600); about, _d = backup.look(F); ok("сведения", about["counts"] == c)
L_ = TMP + "/l.mediaris"; backup.save(L_, db.path, s, True, "слово 1"); ok("закрыт", backup.locked(L_) and not backup.locked(F) and "ТАЙНА".encode() not in open(L_, "rb").read()); ok("с паролем", backup.look(L_, "слово 1")[0]["counts"] == c)
def fails(call):
    try: call(); return ""
    except backup.Trouble as e: return str(e)
ok("чужой пароль", fails(lambda: backup.look(L_, "не то")) == "Пароль не подошёл", fails(lambda: backup.look(L_, "не то"))); open(TMP + "/z", "w").write("мусор"); ok("мусор", "не перенос" in fails(lambda: backup.look(TMP + "/z"))); raw = bytearray(open(F, "rb").read()); raw[len(raw) // 2] ^= 255; open(TMP + "/y", "wb").write(raw); ok("битый файл", fails(lambda: backup.look(TMP + "/y")) != "")
N = TMP + "/n.mediaris"; backup.save(N, db.path, s, False); import zipfile, io; ok("без ключей", "ТАЙНА".encode() not in zipfile.ZipFile(N).read("mediaris.db"))
db.con.close(); old = base.HOME; base.HOME = "/home/другой"; s["palette"] = "forest"; s["width"] = 777; s.save(); backup.prepare(F); pid = open(backup.WAIT + "/ready").read(); ok("ждёт запуска", backup.can_undo() == 0 and pid.startswith("done"))
ok("встал на место", backup.settle() == "done"); db = DB(); s = base.Settings(); ok("пути новые", {r.path for r in db.all("SELECT path FROM tracks")} == {"/home/другой/Музыка/а_б%.mp3", "/mnt/диск/б.mp3"}, [r.path for r in db.all("SELECT path FROM tracks")]); ok("книга переехала", db.value("SELECT feed FROM pods") == "book:/home/другой/Книги/К")
ok("настройки", s["palette"] == "ocean" and s["music_dirs"] == ["/home/другой/Музыка"] and s["width"] == 777, (s["palette"], s["music_dirs"], s["width"])); ok("сервер", db.value("SELECT token FROM servers") == "ТАЙНА"); ok("второй раз нечего", backup.settle() == "")
ok("можно отменить", backup.can_undo() > 0); db.con.close(); backup.undo(); ok("отменил", backup.settle() == "back" and base.Settings()["palette"] == "forest" and backup.can_undo() == 0)
shutil.rmtree(TMP); print("ИТОГ", f"{n - bad}/{n}", "ошибок", bad)
