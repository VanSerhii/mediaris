"""Архив передач: способы провайдеров, перемотка, переход к следующей передаче."""
import os, sys, tempfile, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(here), here]
top = tempfile.mkdtemp(); os.environ.update(XDG_CONFIG_HOME=top+"/c", XDG_DATA_HOME=top+"/d", XDG_CACHE_HOME=top+"/k", LANG="ru_RU.UTF-8")
from gi.repository import GLib
from mediaris import base, iptv; base.set_language("ru")
from mediaris.engine import Player, Media
from archive_server import Server, SEG
bad = 0
def ok(name, cond, info=""):
    global bad
    bad += not cond; print("✓" if cond else "✗", name, info)
ctx = GLib.MainContext.default()
def spin(sec, until=lambda: False):
    end = time.time() + sec
    while time.time() < end and not until():
        ctx.iteration(False); time.sleep(.004)
    return until()
org = int(time.time() - 200) // SEG * SEG; S = Server(top, org)
class C(dict):
    __getattr__ = dict.get
ch = lambda mode, days=3, how="auto": C(url=f"{S.url}/{mode}/index.m3u8?t=1", catchup=how, days=days, template="", headers="", source=1, id=1)
for mode, want in (("grow", "shift"), ("slide", "shift"), ("vod", "flussonic"), ("none", "")):
    ok(f"способ архива: {mode}", iptv.find_archive(ch(mode), org + 40, org + 100)[0] == want, iptv.find_archive(ch(mode), org + 40, org + 100))
ok("канал без отметки: архив найден", iptv.find_archive(ch("grow", 0, ""), org + 40, org + 100)[0] == "shift")
p = Player(base.Settings(), vo="null", ao="null"); names = []; p.connect("media", lambda _p: names.append(p.current and p.current.title))
def media(mode, how, start, length, title, offset=0):
    def make(second): return iptv.archive_url(ch(mode), start + int(second), start + length, how), float(int(second))
    return Media("archive", make(0)[0], title, duration=length, start=offset, extra={"make": make, "limit": lambda: time.time() - start - 20})
for mode, how in (("grow", "shift"), ("slide", "shift"), ("vod", "flussonic")):
    S.hits.clear(); p.play([media(mode, how, org + 40, 60, "первая"), media(mode, how, org + 100, 60, "вторая")]); spin(6, lambda: p.time > 1.5)
    ok(f"{mode}: играет с начала передачи", S.hits and S.hits[0] == 20 and 1 < p.time < 5, (S.hits[:3], round(p.time, 1)))
    ok(f"{mode}: длина из программы", p.duration == 60, p.duration)
    S.hits.clear(); p.seek(44); spin(6, lambda: p.active and p.time > 45); ok(f"{mode}: перемотка вперёд", 45 < p.time < 49, (S.hits[:2], round(p.time, 1)))
    p.skip(-10); p.skip(-10); p.skip(-10); ok(f"{mode}: нажатия складываются", 14 < p.time < 20, round(p.time, 1)); at = p.time; spin(.7); spin(6, lambda: p.active and p.time > at + 1); ok(f"{mode}: назад", at < p.time < at + 4, round(p.time, 1))
    names.clear(); p.seek(54); spin(16, lambda: names); spin(5, lambda: p.time > 1); ok(f"{mode}: следующая передача сама", names == ["вторая"] and p.time > 1, (names, round(p.time, 1)))
S.hits.clear(); p.play([media("slide", "shift", org + 40, 60, "x", 30)]); spin(6, lambda: p.time > 31); ok("с середины", S.hits[0] == 35 and 31 < p.time < 35, (S.hits[:2], round(p.time, 1)))
S.trip = 1; p.seek(8); spin(9, lambda: p.active and p.time > 9); ok("сбой сервера при перемотке: место не теряется", 9 < p.time < 13, round(p.time, 1))
p.play([Media("video", S.dir + "/0.ts", "v")]); spin(3, lambda: p.time > .3); ok("обычное видео после архива", p.time > .3 and p.offset == 0)
print("ИТОГ: ошибок", bad); os._exit(bool(bad))
