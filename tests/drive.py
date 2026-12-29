"""Запускает настоящую программу и выполняет шаги: drive.py СЦЕНАРИЙ.py . В сценарии генератор steps(app), yield СЕКУНДЫ."""
import os, sys, subprocess, traceback, time
sys.path.insert(0, "/usr/share/mediaris" if os.environ.get("INSTALLED") else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gi
for n in ("Gtk", "Gsk"): gi.require_version(n, "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk
from mediaris import app as appmod, radio, engine
if os.environ.get("RADIO"): radio.BASE = os.environ["RADIO"]
OUT = os.environ.get("OUT", "/work/docs/screenshots")
real = engine.Player.__init__
engine.Player.__init__ = lambda self, s, **o: real(self, s, **{**({} if os.environ.get("SOUND") else {"ao": "null"}), **o})
bad = []
def shot(name): subprocess.run(["import", "-window", "root", f"{OUT}/{name}.png"])
def ok(name, cond, info=""): print("✓" if cond else "✗", name, info, flush=True); cond or bad.append(name)
def find(w, test):
    if test(w): return w
    c = w.get_first_child()
    while c:
        r = find(c, test)
        if r: return r
        c = c.get_next_sibling()
sys.excepthook = lambda *a: (traceback.print_exception(*a), bad.append("исключение"))
scope = {"shot": shot, "ok": ok, "Gtk": Gtk, "GLib": GLib, "find": find, "time": time, "os": os}
exec(open(sys.argv[1]).read(), scope)
if os.environ.get("NET"):  # домашние серверы понарошку: tests/net_server.py
    from mediaris import servers
    N = int(os.environ["NET"]); servers.PlexLogin.BASE = f"http://127.0.0.1:{N + 5}"
    servers.SHOUT = {k: [("127.0.0.1", N + i)] for k, i in (("gdm", 10), ("jelly", 11), ("ssdp", 12), ("mdns", 13))}
    servers.lampac.PORT = N + 6; servers.LAMPAC_HOSTS = ["127.0.0.1"]
app = appmod.App(); app.settings["terms"] = 0 if os.environ.get("ASK") else 9; app.quiet_sound = "" if os.environ.get("SOUND") else "null"
def run():
    gen = scope["steps"](app)
    def go():
        try: wait = next(gen)
        except StopIteration: print("ИТОГ: ошибок", len(bad), bad, flush=True); app.leave(); return False
        except Exception: traceback.print_exc(); print("ИТОГ: сбой", flush=True); os._exit(1)
        GLib.timeout_add(int(wait * 1000), go); return False
    GLib.timeout_add(1500, go); return False
once = []
app.connect_after("activate", lambda *_a: once or (once.append(1), GLib.idle_add(run)))
app.run([])
