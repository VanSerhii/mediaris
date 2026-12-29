"""Подкасты: чтение лент, главы, расшифровки, перенос подписок, загрузка с продолжением."""
import http.server, os, sys, tempfile, threading, time
tmp = tempfile.mkdtemp(); os.environ["XDG_DATA_HOME"] = tmp + "/d"; os.environ["XDG_CACHE_HOME"] = tmp + "/c"; os.environ["XDG_CONFIG_HOME"] = tmp + "/k"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mediaris import base, podcasts as P, net
from mediaris.db import DB
base.set_language("ru"); bad = n = 0
def ok(name, good, note=""):
    global bad, n
    n += 1; bad += not good
    if not good: print("✗", name, note)
def item(i, more="", guid=None, day=None, url=None):
    return f"""<item><title>Выпуск {i} &amp; друзья</title><guid>{guid or 'g%s' % i}</guid><pubDate>{time.strftime('%a, %d %b %Y %H:%M:%S +0000', time.gmtime(time.time() - 86400 * (day if day is not None else 40 - i)))}</pubDate>
<enclosure url="{url or '/a%s.mp3?x=1&amp;y=2' % i}" length="1000" type="audio/mpeg"/><itunes:duration>{i}:05</itunes:duration>{more}</item>"""
def feed(items, head=""):
    return f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:podcast="https://podcastindex.org/namespace/1.0" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:psc="http://podlove.org/simple-chapters">
<channel><title>Проверка</title><itunes:author>Автор</itunes:author><description>О &lt;b&gt;всём&lt;/b&gt;</description><itunes:image href="/i.jpg"/><itunes:category text="Technology"/>{head}{items}</channel></rss>""".encode()
pod, rows = P.parse(feed(item(1) + item(2, '<podcast:chapters url="/c.json" type="application/json+chapters"/><podcast:transcript url="/t.html" type="text/html"/><podcast:transcript url="/t.srt" type="application/srt"/><podcast:transcript url="/t.vtt" type="text/vtt"/><podcast:person role="guest" img="/p.jpg">Анна</podcast:person>') + "<item><title>Без звука</title></item>" + item(3, '<psc:chapters><psc:chapter start="00:00" title="Начало"/><psc:chapter start="1:00.5" title="Дальше"/></psc:chapters>'),
    '<podcast:funding url="https://x.y/z">Помочь</podcast:funding><podcast:podroll><podcast:remoteItem feedUrl="https://f.f/r"/></podcast:podroll>'), "https://site.org/feed.xml")
ok("название", pod["title"] == "Проверка" and pod["author"] == "Автор"); ok("картинка полным адресом", pod["image"] == "https://site.org/i.jpg", pod["image"]); ok("помощь автору", pod["fund"] == "https://x.y/z" and pod["fundword"] == "Помочь"); ok("совет автора", "f.f/r" in pod["roll"])
ok("без звука пропущен", len(rows) == 3); ok("знаки", rows[0]["title"] == "Выпуск 1 & друзья"); ok("адрес звука", rows[0]["url"] == "https://site.org/a1.mp3?x=1&y=2", rows[0]["url"]); ok("длительность", rows[0]["duration"] == 65); ok("дата", rows[0]["date"] > 0)
ok("расшифровка: лучший вид", rows[1]["words"].endswith("t.vtt")); ok("главы файлом", rows[1]["map"].endswith("c.json")); ok("люди", "Анна" in rows[1]["people"]); ok("главы в ленте", '"time": 60.5' in rows[2]["marks"], rows[2]["marks"])
broken = feed(item(1)).replace("друзья".encode(), "друзья & враги &nbsp; \x07".encode()); ok("лента с ошибками", "враги" in P.parse(broken, "https://a.b/")[1][0]["title"])
for text in (b"<html><body>404</body></html>", b"", b"{}", b"<rss></rss>"):
    try: P.parse(text, "https://a.b/"); ok("не лента", False, text)
    except net.NetError: ok("не лента", True)
bomb = b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "' + b"x" * 1000 + b'">' + b"".join(b'<!ENTITY %c "%s">' % (98 + i, b"&%c;" % (97 + i) * 50) for i in range(6)) + b']><rss><channel><title>&g;</title></channel></rss>'
t0 = time.time()
try: P.parse(bomb, "https://a.b/")
except net.NetError: pass
ok("раздувающаяся лента не вешает", time.time() - t0 < 3, time.time() - t0)
ok("секунды", [P.seconds(x) for x in ("1:02:03", "62:03", "3723", "", "вздор", "00:00:12.5")] == [3723, 3723, 3723, 0, 0, 12.5]); ok("даты", all(P.moment(x) > 1e9 for x in ("Tue, 02 Jan 2024 10:00:00 GMT", "2024-01-02T10:00:00Z")) and P.moment("вчера") == 0)
text = "<p>Гость: Анна.</p><p>00:00 Начало<br>05:30 - О погоде<br/>1:02:10 — Вопросы &amp; ответы</p>"
ok("главы из описания", [(c["time"], c["title"]) for c in P.chapters_from_notes(text)] == [(0, "Начало"), (330, "О погоде"), (3730, "Вопросы & ответы")], P.chapters_from_notes(text))
ok("время в скобках", [c["time"] for c in P.chapters_from_notes("(00:10) Раз\n(02:00) Два\n(10:00) Три")] == [10, 120, 600]); ok("время в конце строки", [c["title"] for c in P.chapters_from_notes("Раз 00:10\nДва 02:00\nТри 10:00")] == ["Раз", "Два", "Три"])
ok("случайное время - не главы", not P.chapters_from_notes("Встречаемся в 19:30 у входа, а в 21:00 расходимся. Эфир в 10:00.")); ok("главы длиннее выпуска", not P.chapters_from_notes(text, 600))
m = P.notes('<p onclick="x">Привет, <b>мир</b> <script>alert(1)</script></p><ul><li>12:34 тема<li><a href="https://a.b/?q=1&r=2">ссылка 10:10</a></ul> https://c.d/e. <a href="javascript:x">плохо</a> 5 < 6')
import gi; gi.require_version("Pango", "1.0"); from gi.repository import Pango
try: fine = Pango.parse_markup(m.replace("<a href", "<span font").replace("</a>", "</span>") if False else __import__("re").sub(r"</?a[^>]*>", "", m), -1, "\0")[0]
except Exception as e: fine = e
ok("разметка верная", fine is True, m); ok("скрипта нет", "alert" not in m and "javascript" not in m); ok("время - ссылка", '<a href="time:754">12:34</a>' in m, m); ok("внутри ссылки время не трогаем", "time:610" not in m); ok("голая ссылка", '<a href="https://c.d/e">' in m, m); ok("знак меньше", "5 &lt; 6" in m, m)
ok("незакрытые метки", P.notes("<p><b>раз <i>два</b> три") .count("<b>") == P.notes("<p><b>раз <i>два</b> три").count("</b>")); ok("простой текст", P.notes("a & b\nв 1:00") == 'a &amp; b\nв <a href="time:60">1:00</a>', P.notes("a & b\nв 1:00"))
vtt = "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\n<v Анна>Привет,\n\n00:02.500 --> 00:04.000\n<v Анна>это мы.\n\n00:00:05.000 --> 00:00:06.000\n<v Пётр>Да!"
ok("vtt", P.read_words(vtt) == [(1.0, "Анна: Привет, это мы."), (5.0, "Пётр: Да!")], P.read_words(vtt)); ok("srt", P.read_words("1\r\n00:00:01,500 --> 00:00:03,000\r\nРаз два.\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,000\r\nТри.") == [(1.5, "Раз два."), (4.0, "Три.")])
ok("json", P.read_words('{"segments":[{"startTime":1,"body":"Раз."},{"startTime":3.5,"body":"Два."}]}') == [(1.0, "Раз."), (3.5, "Два.")])
ok("ссылки", [P.address(x) for x in ("https://podcasts.apple.com/ru/podcast/имя/id1234567?i=1", "https://a.b/feed", "feed://a.b/x", "podcast:https://a.b/x", "история мира", "ab.c")] == [("apple", "1234567"), ("feed", "https://a.b/feed"), ("feed", "https://a.b/x"), ("feed", "https://a.b/x"), None, None])
ok("большая обложка", P._big("https://is1.mzstatic.com/a/170x170bb.png") == "https://is1.mzstatic.com/a/600x600bb.png")
# живой сервер
state = {"items": item(1) + item(2), "asked": [], "cut": 0}; SOUND = os.urandom(900000)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        state["asked"].append((self.path, self.headers.get("If-None-Match"), self.headers.get("Range")))
        if self.path.startswith("/a"):
            a = int((self.headers.get("Range") or "bytes=0-")[6:-1]); part = SOUND[a:]; self.send_response(206 if a else 200); self.send_header("Content-Length", str(len(part))); self.end_headers()
            self.wfile.write(part[:300000] if state["cut"] else part); return
        tag = '"%d"' % len(state["items"])
        if self.path == "/gone": self.send_response(404); self.end_headers(); return
        if self.headers.get("If-None-Match") == tag: self.send_response(304); self.end_headers(); return
        d = feed(state["items"]); self.send_response(200); self.send_header("ETag", tag); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
S = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=S.serve_forever, daemon=True).start(); U = f"http://127.0.0.1:{S.server_port}"
db = DB(tmp + "/t.db"); a = P.add(db, U + "/feed", sub=1); ok("тот же адрес", P.add(db, U.replace("http:", "https:") + "/feed/") == a); ok("первое чтение без новых", P.refresh(db, a) == 0 and db.value("SELECT count(*) FROM episodes") == 2); ok("не менялось", P.refresh(db, a) == 0 and state["asked"][-1][1])
e = db.one("SELECT * FROM episodes WHERE guid='g1'"); db.run("UPDATE episodes SET position=100, last=5 WHERE id=?", e.id)
state["items"] = item(2) + item(3, day=0) + item(4, guid="другая", url="/a2.mp3?x=1&amp;y=2")
ok("новый выпуск один", P.refresh(db, a) == 1, db.value("SELECT count(*) FROM episodes")); ok("начатый остался", db.value("SELECT position FROM episodes WHERE id=?", e.id) == 100); ok("новое в списке", [r.guid for r in P.fresh(db)][0] == "g3")
b = P.add(db, U + "/gone", sub=1); got = []; ok("одна лента не мешает другим", P.update(db, lambda **k: got.append(k), [a, b]) == 0 and len(got) == 2 and any(g["error"] for g in got), got); ok("ошибка записана", db.value("SELECT error FROM pods WHERE id=?", b))
x = db.one("SELECT * FROM episodes WHERE guid='g3'"); state["cut"] = 1
try: P.download(db, x.id, lambda **k: None); ok("обрыв замечен", False)
except net.NetError as err: ok("обрыв замечен", True)
state["cut"] = 0; path = P.download(db, x.id, lambda **k: None); ok("продолжено с места", state["asked"][-1][2] == "bytes=300000-", state["asked"][-1]); ok("файл целый", open(path, "rb").read() == SOUND); ok("в базе", db.value("SELECT file FROM episodes WHERE id=?", x.id) == path)
P.erase(db, db.one("SELECT * FROM episodes WHERE id=?", x.id)); ok("файл убран", not os.path.exists(path) and not db.value("SELECT file FROM episodes WHERE id=?", x.id))
db.run("UPDATE episodes SET file='/etc/hostname' WHERE id=?", x.id); P.erase(db, db.one("SELECT * FROM episodes WHERE id=?", x.id)); ok("чужое не трогаем", os.path.exists("/etc/hostname"))
o = P.opml_write(db); ok("OPML туда и обратно", {u for u, _t in P.opml_read(o)} == {U + "/feed", U + "/gone"}); ok("OPML с голым &", P.opml_read(b'<opml><body><outline xmlUrl="http://a.b/?x=1&y=2" text="A"/></body></opml>') == [("http://a.b/?x=1&y=2", "A")])
db.run("UPDATE episodes SET duration=1500, date=? WHERE guid='g3'", time.time()); ok("есть полчаса", [r.guid for r in P.fitting(db, 30)] == ["g1"] or len(P.fitting(db, 30)) == 1, [r.guid for r in P.fitting(db, 30)])
P.subscribe(db, b, False); db.run("UPDATE pods SET added=1 WHERE id=?", b); P.tidy(db); ok("просмотренное мельком забыто", not db.value("SELECT 1 FROM pods WHERE id=?", b) and db.value("SELECT 1 FROM pods WHERE id=?", a))
print("ИТОГ", f"{n - bad}/{n}", "ошибок", bad)
