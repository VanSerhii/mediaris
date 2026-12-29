"""Местный сервер для проверок: список каналов, программа, потоки, каталог радио. python3 demo_server.py ПАПКА ПОРТ"""
import gzip, http.server, json, os, sys, time, random
top, port = sys.argv[1], int(sys.argv[2])
CH = [("Первый плюс", "Общие"), ("Новости 24", "Новости"), ("Кинозал HD", "Кино"), ("Спорт Арена", "Спорт"), ("Планета", "Познавательные"), ("Мульт", "Детские"), ("Музыка ТВ", "Музыка"), ("История HD", "Познавательные"), ("Культура", "Общие"), ("Наука", "Познавательные"), ("Дом и сад", "Общие"), ("Сериал HD", "Кино"), ("Регион 5", "Общие"), ("Путешествия", "Познавательные"), ("КиноЛивинг", "Кино"), (".sci-fi HD", "Кино"), ("НТВ Пёс", "Кино")]
SHOWS = {"Новости": ["Новости часа", "Главное за день", "Экономика", "Интервью", "Погода и дороги"], "Кино": ["Тихие горы", "Дюны на закате", "Последний поезд", "Маршрут 7", "Полярная ночь"], "Спорт": ["Хоккей. Прямой эфир", "Обзор тура", "Биатлон. Эстафета", "Шахматы: партия дня"], "Познавательные": ["Океан внутри", "Мосты мира", "Как это построено", "Ночное небо", "Лесные истории"], "Детские": ["Ёжик и компания", "Весёлые буквы", "Мастерская"], "Музыка": ["Живой концерт", "Хиты недели", "Джаз вечером"], "Общие": ["Доброе утро", "Большая кухня", "Вечерний разговор", "Своими руками", "Город говорит"]}
f = lambda t: time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(t))
def m3u():
    out = [f'#EXTM3U url-tvg="http://127.0.0.1:{port}/epg.xml.gz"']
    for i, (n, g) in enumerate(CH):
        out += [f'#EXTINF:-1 tvg-id="c{i}" tvg-logo="{'http://127.0.0.1:1/dead.png' if i == 2 else ''}" group-title="{g}"' + (' catchup="shift" catchup-days="3"' if i % 2 == 0 else "") + f",{n}", f"http://127.0.0.1:{port}/live/{i}.ts"]
    return "\n".join(out)
def epg():
    random.seed(7); now = int(time.time()) // 86400 * 86400; o = ['<?xml version="1.0"?><tv>']
    for i, (n, g) in enumerate(CH): o.append(f'<channel id="c{i}"><display-name>{n}</display-name><icon src="http://127.0.0.1:{port}/logos/{i}.png"/></channel>')
    for i, (n, g) in enumerate(CH):
        t = now - 2 * 86400
        while t < now + 3 * 86400:
            d = random.choice([1800, 2700, 3600, 3600, 5400, 7200]); s = random.choice(SHOWS[g])
            o.append(f'<programme channel="c{i}" start="{f(t)}" stop="{f(t+d)}"><title>{s}</title><desc>Подробный рассказ о том, что происходит в выпуске, и гости в студии.</desc><category>{g}</category></programme>'); t += d
    return gzip.compress(("".join(o) + "</tv>").encode())
ST = [("Jazz Harbour", "jazz", "DE", 192), ("Nachtfahrt", "electronic", "DE", 128), ("Радио Маяк-Север", "pop", "KZ", 128), ("Classic Hall", "classical", "AT", 320), ("Lo-Fi Kitchen", "lofi", "FR", 192), ("Rock Garage 98", "rock", "GB", 256), ("Radio Costa", "latin", "ES", 128), ("Ambient Drift", "ambient", "SE", 256), ("Старый винил", "80s", "UA", 192), ("Metal Forge", "metal", "FI", 320), ("Chill Terrace", "chillout", "IT", 192), ("Deep House Club", "house", "NL", 320)]
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def out(self, body, kind="text/plain"):
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/tv.m3u": return self.out(m3u().encode())
        if p == "/epg.xml.gz": return self.out(epg())
        if p.startswith("/logos/"):
            q = top + p
            return self.out(open(q, "rb").read(), "image/png") if os.path.exists(q) else self.send_error(404)
        if "/json/countries" in p: return self.out(json.dumps([{"iso_3166_1": c, "stationcount": n} for c, n in (("DE", 5512), ("FR", 2711), ("UA", 610), ("PL", 580))]).encode())
        if "/json/stations/search" in p:
            return self.out(json.dumps([{"stationuuid": f"00000000-0000-0000-0000-{i:012}", "name": n, "url_resolved": f"http://127.0.0.1:{port}/radio/{i}", "favicon": f"http://127.0.0.1:{port}/logos/{i}.png" if i % 3 else "", "tags": t, "countrycode": c, "codec": "MP3", "bitrate": b, "votes": 5} for i, (n, t, c, b) in enumerate(ST)]).encode())
        if p.startswith("/radio/"):
            song = next(os.path.join(d, x) for d, _s, fs in os.walk(top) for x in sorted(fs) if x.endswith(".mp3")); data = open(song, "rb").read()
            icy = self.headers.get("Icy-MetaData") == "1"; self.send_response(200); self.send_header("Content-Type", "audio/mpeg"); self.send_header("icy-name", "Demo")
            if icy: self.send_header("icy-metaint", "16000")
            self.end_headers(); first = True
            try:
                while True:
                    for i in range(0, len(data) - 16000, 16000):
                        self.wfile.write(data[i:i + 16000])
                        if icy: t = "StreamTitle='Neon Orchard - Late Bloom';".encode() if first else b""; first = False; n = (len(t) + 15) // 16; self.wfile.write(bytes([n]) + t.ljust(n * 16, b"\0"))
                        time.sleep(.35)
            except OSError: return
        if p.startswith("/live/"):
            n = int(p[6:].split(".")[0]) % 6
            if p.startswith("/live/12"): return self.send_error(404)
            self.send_response(200); self.send_header("Content-Type", "video/mp2t"); self.end_headers()
            pr = __import__("subprocess").Popen(["ffmpeg", "-v", "error", "-re", "-readrate_initial_burst", "4", "-stream_loop", "-1", "-i", f"{top}/live/{n}.ts", "-c", "copy", "-f", "mpegts", "-"], stdout=-1)
            try:
                while b := pr.stdout.read(18800): self.wfile.write(b)
            except OSError: pass
            pr.kill(); pr.wait(); return
        self.send_error(404)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
