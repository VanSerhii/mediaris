"""Движок без окна: переходы, очередь, фильтры, обрывы эфира."""
import os, sys, tempfile, time, threading, http.server
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
top = tempfile.mkdtemp(); os.environ.update(XDG_CONFIG_HOME=top+"/c", XDG_DATA_HOME=top+"/d", XDG_CACHE_HOME=top+"/k", LANG="ru_RU.UTF-8")
from gi.repository import GLib
from mediaris import base; base.set_language("ru")
from mediaris.engine import Player, Media
good = bad = 0
def ok(name, cond, info=""):
    global good, bad
    good += bool(cond); bad += not cond; print("✓" if cond else "✗", name, info)
ctx = GLib.MainContext.default()
def spin(sec, until=lambda: False):
    end = time.time() + sec
    while time.time() < end and not until():
        ctx.iteration(False); time.sleep(.004)
    return until()
for i, d in enumerate((2, 2, 2)): os.system(f"ffmpeg -v error -y -f lavfi -i sine={300+i*200}:d={d} {top}/{i}.flac")
os.system(f"ffmpeg -v error -y -f lavfi -i testsrc2=s=320x180:r=25 -f lavfi -i sine -t 14 -c:v libx264 -preset ultrafast -g 25 -c:a aac -f mpegts {top}/live.ts")
s = base.Settings(); Player.MIN_HEARD = 1; p = Player(s, vo="null", ao="null")
log = []; p.connect("media", lambda _p: log.append(p.current and p.current.title)); done = []; p.connect("finished", lambda _p, m, t, w: done.append((m.title, round(t, 1), w)))
fails = []; p.connect("failed", lambda _p, t: fails.append(t)); ended = []; p.connect("ended", lambda _p: ended.append(1))
T = [Media("track", f"{top}/{i}.flac", str(i), duration=2) for i in range(3)]
p.play(T); t0 = time.time(); spin(9, lambda: ended); took = time.time() - t0
ok("три песни подряд", log == ["0", "1", "2"], log); ok("без пауз", took < 7.4, f"{took:.1f} с на 6 с звука")
ok("учёт прослушанного", len(done) == 3 and all(w and t > 1.2 for _n, t, w in done), done)
log.clear(); ended.clear(); p.play(T); spin(.6); p.set_repeat("one"); spin(3, lambda: len(log) > 1); ok("повтор одной", log == ["0", "0"], log)
p.set_repeat("all"); p.play(T, 2); log.clear(); spin(4, lambda: log); ok("повтор списка", log == ["0"], log); p.set_repeat("off")
p.play(T, 0); spin(.5); p.enqueue([Media("track", f"{top}/2.flac", "вставка")], after=True); log.clear(); spin(3, lambda: log); ok("играть следующей", log == ["вставка"], log)
p.remove(0); ok("убрать из очереди", [p.queue[i].title for i in p.order] == ["вставка", "1", "2"] and p.at == 0)
p.move(2, 1); p.next(); ok("переставить", p.current.title == "2")
p.set_shuffle(True); ok("вперемешку: текущая первой", p.at == 0 and p.current.title == "2" and sorted(p.order) == [0, 1, 2]); p.set_shuffle(False)
s.put("eq_on", True); p.set_eq([5] * 10); s.put("night", True); s.put("voice", True); spin(.3); ok("цепочка звука собрана", len(p.get("af")) == 3, [a["label"] for a in p.get("af")])
p.play([Media("track", f"{top}/1.flac", "1")]); spin(1, lambda: p.time > .4); ok("играет с фильтрами", p.time > .4)
f0 = p._af; p.set_eq([1] * 10); ok('полосы меняются на лету', p._af == f0)
p.play([Media("track", top + "/нет.mp3", "x")]); spin(3, lambda: fails); ok("нет файла", fails == ["Файл не найден"], fails); fails.clear()
data = open(top + "/live.ts", "rb").read(); hits = []
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if "404" in self.path: self.send_error(404); return
        hits.append(self.headers.get("User-Agent")); self.send_response(200); self.send_header("Content-Type", "video/mp2t"); self.end_headers()
        n = len(data) // 14
        try:
            for i in range(14):
                self.wfile.write(data[i*n:(i+1)*n]); time.sleep(.3 if i < 4 else .9)
        except OSError: pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{srv.server_port}"
p.play([Media("channel", u + "/a.ts", "Канал", headers={"User-Agent": "TV"})]); spin(6, lambda: p.time > 2)
ok("эфир играет, свой User-Agent", p.time > 2 and hits[0] == "TV" and p.has_video, hits)
f = p.record(top + "/rec"); spin(2.5); p.record(""); spin(.3); ok("запись эфира", f and os.path.getsize(f) > 20000, f and os.path.getsize(f))
w = p.live_window() or (0, 0); ok("запас для перемотки эфира", w and w[1] - w[0] > 2, w); p.seek(w[0] + .5); spin(.6); ok("назад по эфиру", p.time < 2.2, p.time)
n = len(hits); spin(16, lambda: len(hits) > n); ok("обрыв эфира: подключился снова", len(hits) > n)
p.play([Media("channel", u + "/404", "Нет")]); t0 = time.time(); spin(16, lambda: fails); ok("мёртвый канал: понятная ошибка", fails and "404" in fails[0], (fails, round(time.time() - t0, 1)))
p.play([Media("video", top + "/live.ts", "v", start=8)]); spin(3, lambda: p.time > 7.5); ok("продолжить с места", p.time > 7.5, p.time); spin(3, lambda: p.video_size[0]); ok("размер картинки", p.video_size == (320, 180))
asked = []; fails.clear()
def late(m): asked.append(p.time); m.uri = u + "/404" if len(asked) == 1 else top + "/live.ts"
p.play([Media("video", "lampac://x", "Фильм", extra={"late": late, "renew": 3})]); spin(9, lambda: p.time > .5); ok("первая ссылка мертва: берём свежую", len(asked) == 2 and p.time > .5 and not fails, (len(asked), fails))
asked.clear()
def dead(m): asked.append(1); m.uri = u + "/404"
p.play([Media("video", "lampac://y", "Фильм", extra={"late": dead, "renew": 1})]); spin(12, lambda: fails); ok("источник мёртв: не бесконечно", len(asked) == 2 and fails, (len(asked), fails))
p.play([Media("video", top + "/live.ts", "v", start=8)]); spin(3, lambda: p.video_size[0]); shot = p.screenshot(top + "/s"); ok("снимок кадра", os.path.exists(shot)); p.stop(); spin(.2); p.close(); print(f"ИТОГ: {good} из {good + bad}"); os._exit(bool(bad))
