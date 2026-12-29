"""Каталог подкастов понарошку: ответы как у Apple и fyyd, ленты, обложки, звук. python3 pod_server.py ПОРТ ПАПКА_СО_ЗВУКОМ"""
import colorsys, hashlib, io, json, os, sys, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
port, sounds = int(sys.argv[1]), sys.argv[2]; U = f"http://127.0.0.1:{port}"
PODS = [("Карта ночного неба", "Обсерватория «Полярис»", "Science", "Астрономы просто рассказывают о том, что видно над головой."), ("Люди и мосты", "Вера Лунина", "Society & Culture", "Истории инженеров, которые соединяют берега."), ("Утренний курс", "Редакция «Компас»", "News", "Главное за сутки за двадцать минут."),
        ("Дело о пропавшем маяке", "Студия «Эхо залива»", "True Crime", "Расследование в восьми сериях: куда исчез маяк на острове Туманный."), ("Хлеб и соль", "Марта Гай", "Arts", "Домашняя кухня без спешки."), ("Кофе с алгоритмом", "Ян и Лида", "Technology", "Программисты спорят и мирятся."), ("Тихий час", "Детская редакция", "Kids & Family", "Сказки на ночь."),
        ("Деньги на ветер", "Павел Ким", "Business", "Почему дела идут не по плану."), ("Второе дыхание", "Клуб «Старт»", "Health & Fitness", "Бег для тех, кто не любит бегать."), ("Архив 1905", "Историческая мастерская", "History", "Письма, дневники и забытые имена."), ("Без галстука", "Лёня Рыжов", "Comedy", "Смешно о серьёзном."), ("Синий экран", "Ида Норд", "TV & Film", "Кино, которое все пропустили.")]
TALES = ["Почему небо чёрное, если звёзд бесконечно много", "Луна, которой не было", "Как потерять планету и найти её на кончике пера", "Письмо с края Солнечной системы", "Ночь длиной в полгода", "Телескоп из бочки", "Кто дал имена звёздам", "Метеорит в сарае", "Тень Земли", "Гость: Анна Вереск о кометах", "Радио молчит", "Семь минут тишины"]
NOTES = """<p>Говорим с <b>Анной Вереск</b> о том, откуда берутся кометы и почему их хвост смотрит не туда.</p><p>00:00 Вступление<br>00:45 Что такое комета<br>02:10 Хвост против ветра<br>03:20 Письма слушателей<br>04:30 Итоги</p><ul><li>Каталог комет: <a href="https://example.org/comets">example.org</a></li><li>Музыка: Lowland Trio</li></ul><p>Пишите нам на <a href="mailto:hello@example.org">почту</a>.</p>"""
VTT = "WEBVTT\n\n" + "\n\n".join(f"{i * 6 // 60:02}:{i * 6 % 60:02}.000 --> {(i * 6 + 5) // 60:02}:{(i * 6 + 5) % 60:02}.000\n<v {('Ведущий', 'Анна')[i % 2]}>{t}" for i, t in enumerate(["Добрый вечер, это «Карта ночного неба».", "Здравствуйте! Спасибо, что позвали.", "Сегодня говорим о кометах. С чего всё начинается?", "С очень далёкого и очень холодного места.", "Там миллиарды ледяных глыб?", "Да, и каждая ждёт своего случая.", "А почему хвост смотрит от Солнца?", "Потому что его сдувает солнечный ветер.", "То есть комета может лететь хвостом вперёд?", "Именно так, и это красиво."] * 5))
def cover(name, n=600):
    from PIL import Image, ImageDraw, ImageFont
    q = hashlib.md5(name.encode()).digest(); c = lambda a, l, s=.6: tuple(int(v * 255) for v in colorsys.hls_to_rgb((q[0] / 255 + a) % 1, l, s)); im = Image.new("RGB", (n, n)); d = ImageDraw.Draw(im)
    for y in range(n):
        k = y / n; A, B = c(0, .52), c(.14, .2); d.line([(0, y), (n, y)], tuple(int(A[j] * (1 - k) + B[j] * k) for j in range(3)))
    for i in range(5): r = n * (.62 - .11 * i); x, y = n * (.3 + q[1] / 400), n * (.25 + q[2] / 500); d.ellipse([x - r, y - r, x + r, y + r], outline=c(.08 * i, .75), width=7)
    try: f = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 78)
    except OSError: f = ImageFont.load_default(78)
    line, y = "", n - 40 - 88 * (len(name) // 13 + 1)
    for w in name.split() + [""]:
        if line and (not w or d.textlength(line + " " + w, f) > n - 70): d.text((36, y), line, (255, 255, 255), f); y += 88; line = w
        else: line = (line + " " + w).strip()
    b = io.BytesIO(); im.save(b, "JPEG", quality=88); return b.getvalue()
def found(i): t, a, g, _d = PODS[i]; return {"wrapperType": "track", "collectionId": 1000 + i, "collectionName": t, "artistName": a, "feedUrl": f"{U}/feed/{i}", "artworkUrl600": f"{U}/cover/{i}/100x100bb.jpg", "primaryGenreName": g, "trackCount": 12}
FILES = sorted(os.path.join(sounds, f) for f in os.listdir(sounds) if f.endswith(".mp3"))
EXTRA = {"n": 0}
def feed(i):
    t, a, g, d = PODS[i]; rows = []; e = lambda s: s.replace("&", "&amp;").replace("<", "&lt;"); serial = i == 3
    for k in range(-EXTRA["n"], 60 if i == 0 else 12):
        day = time.time() - 86400 * (k * (1 if i == 2 else 5) + (i % 4) * .9) - 3000; long = [300, 1260, 2700, 4300][(k + i) % 4]
        rows.append(f"""<item><title>{'Только что: ' if k < 0 else ''}{e(TALES[(k + i * 3) % 12])}</title><guid isPermaLink="false">{i}-{k}</guid><pubDate>{time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(day))}</pubDate><enclosure url="{U}/sound/{i}/{k}.mp3" length="1200000" type="audio/mpeg"/><itunes:duration>{300 if (k + i) % 4 == 0 else long}</itunes:duration>
<itunes:episode>{12 - k}</itunes:episode>{'<itunes:season>1</itunes:season>' if serial else ''}<content:encoded><![CDATA[{NOTES}]]></content:encoded><description>Коротко о выпуске и ссылки.</description>{f'<podcast:transcript url="{U}/words.vtt" type="text/vtt"/><podcast:person role="host" img="{U}/cover/5/x.jpg">Илья Сомов</podcast:person><podcast:person role="guest">Анна Вереск</podcast:person>' if i == 0 else ''}</item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:podcast="https://podcastindex.org/namespace/1.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>{e(t)}</title><itunes:author>{e(a)}</itunes:author><language>ru</language><link>https://example.org/{i}</link>
<description><![CDATA[<p>{d} Каждый выпуск можно слушать отдельно, порядок не важен.</p><p>Новые разговоры выходят раз в неделю. Мы читаем все письма и отвечаем на самые неожиданные вопросы в конце месяца. Подписывайтесь и рассказывайте друзьям.</p>]]></description><itunes:image href="{U}/cover/{i}/600.jpg"/><itunes:category text="{e(g)}"/>{'<itunes:type>serial</itunes:type>' if serial else ''}
<podcast:funding url="https://example.org/help">Поддержать выпуск</podcast:funding><podcast:podroll><podcast:remoteItem feedUrl="{U}/feed/{(i + 1) % 12}" title="{e(PODS[(i + 1) % 12][0])}"/></podcast:podroll>{''.join(rows)}</channel></rss>""".encode()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, data, kind="application/json", code=200, **h):
        data = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode(); self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(data)))
        for k, v in h.items(): self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        try: self.wfile.write(data)
        except OSError: pass
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); q = dict(urllib.parse.parse_qsl(u.query)); p = u.path.strip("/").split("/")
        if p[0] == "more": EXTRA["n"] += 1; return self.out({})
        if p[0] == "search": w = q["term"].lower().replace("ё", "е"); return self.out({"results": [found(i) for i, x in enumerate(PODS) if w in (x[0] + x[1] + x[3]).lower().replace("ё", "е")]})
        if p[0] == "lookup": i = int(q["id"]) - 1000; return self.out({"results": [found(i)] if 0 <= i < 12 else [{"collectionId": 1}]})
        if p[0] == "0.2": return self.out({"data": []})
        if "toppodcasts" in p: return self.out({"feed": {"entry": [{"im:name": {"label": x[0]}, "im:artist": {"label": x[1]}, "summary": {"label": x[3]}, "im:image": [{"label": f"{U}/cover/{i}/55x55bb.png"}, {"label": f"{U}/cover/{i}/170x170bb.jpg"}], "id": {"label": "x", "attributes": {"im:id": str(1000 + i)}}, "category": {"attributes": {"label": x[2]}}} for i, x in enumerate(PODS)] + [{"im:name": {"label": "Только в приложении"}, "im:artist": {"label": "Закрытая студия"}, "im:image": [{"label": f"{U}/cover/7/170x170bb.jpg"}], "id": {"attributes": {"im:id": "9999"}}}]}})
        if p[0] == "feed":
            tag = f'"{EXTRA["n"]}"'
            return self.out(b"", code=304) if self.headers.get("If-None-Match") == tag else self.out(feed(int(p[1])), "application/rss+xml", ETag=tag)
        if p[0] == "cover": return self.out(cover(PODS[int(p[1])][0]), "image/jpeg")
        if p[0] == "words.vtt": return self.out(VTT.encode(), "text/vtt")
        if p[0] == "sound":
            d = open(FILES[0], "rb").read(); r = self.headers.get("Range")
            if r: a, _x, b = r[6:].partition("-"); a = int(a); b = min(int(b) if b else len(d) - 1, len(d) - 1); return self.out(d[a:b + 1], "audio/mpeg", 206, Content_Range=f"bytes {a}-{b}/{len(d)}", Accept_Ranges="bytes")
            return self.out(d, "audio/mpeg", Accept_Ranges="bytes")
        self.out({}, code=404)
if __name__ == "__main__": ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
