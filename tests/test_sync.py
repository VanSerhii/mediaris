"""Обмен подкастами: проверка без окна, с сервером понарошку."""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.request
TMP = tempfile.mkdtemp(); os.environ.update(HOME=TMP, XDG_CONFIG_HOME=TMP + "/c", XDG_DATA_HOME=TMP + "/d", XDG_CACHE_HOME=TMP + "/k")
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from mediaris import base, net, podcasts, sync
from mediaris.db import DB
bad = n = 0
def ok(name, good, note=""):
    global bad, n
    n += 1; bad += not good
    if not good: print("✗", name, note)
base.set_language("ru"); podcasts.refresh = lambda db, i, force=False: db.run("INSERT OR IGNORE INTO episodes(pod,guid,title,url,duration,date) SELECT id,'g-'||feed,'x',feed||'/1.mp3',1000,1 FROM pods WHERE id=?", i)
for kind, port in (("nextcloud", 8321), ("gpodder", 8322)):
    q = subprocess.Popen([sys.executable, HERE + "/sync_server.py", str(port)]); time.sleep(.8); U = f"http://127.0.0.1:{port}"
    def phone(**d): net.fetch(U + "/phone", data=json.dumps(d).encode())
    def state(): return json.loads(net.fetch(U + "/state"))
    def act(f, pos, at, total=1000, what="play"): return {"podcast": f, "episode": f + "/1.mp3", "guid": "g-" + f, "action": what, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)), "started": 0, "position": pos, "total": total}
    try:
        A, B, C, D = (f"http://feeds.example/{x}" for x in "abcd"); db = DB(TMP + f"/{kind}.db"); s = {"sync_kind": kind, "sync_url": U, "sync_user": "аня", "sync_token": "тайна", "sync_state": {}}
        def go(): s["sync_state"], news = sync.run(db, s); return news
        def pos(f): return tuple(db.one("SELECT round(position), done FROM episodes WHERE url=?", f + "/1.mp3"))
        sync.Server(kind, U, "аня", "тайна").hello()
        try: sync.Server(kind, U, "аня", "нет").hello(); ok(kind + ": чужой пароль", False)
        except net.NetError as e: ok(kind + ": чужой пароль", e.code == 401)
        now = time.time(); podcasts.add(db, A, sub=1); podcasts.refresh(db, 1); db.run("UPDATE episodes SET position=300, last=?", now - 500); phone(add=[B], acts=[act(B, 120, now - 900), act(B, 250, now - 800)])
        r = go(); ok(kind + ": первый раз", (r["added"], r["sent"], r["marks"]) == (1, 1, 1), r); ok(kind + ": подписки сошлись", sorted(state()["subs"]) == [A, B]); ok(kind + ": место с телефона", pos(B) == (250, 0), pos(B)); ok(kind + ": место на сервере", [a["position"] for a in state()["acts"] if a["podcast"] == A] == [300])
        k = len(state()["acts"]); r = go(); ok(kind + ": второй раз тихо", not any(r.values()) and len(state()["acts"]) == k, r)
        phone(acts=[act(A, 700, now + 5), act(B, 990, now + 6)]); r = go(); ok(kind + ": телефон позже", pos(A) == (700, 0) and pos(B) == (0, 1), (pos(A), pos(B)))
        db.run("UPDATE episodes SET position=800, last=? WHERE pod=1", now + 50); phone(acts=[act(A, 100, now + 20)]); r = go(); ok(kind + ": здесь позже", pos(A) == (800, 0) and state()["acts"][-1]["position"] == 800, (pos(A), state()["acts"][-1]))
        db.run("UPDATE episodes SET position=0, last=? WHERE pod=1", now + 90); go(); ok(kind + ": только открыл - телефон не сбит", all(a["position"] > 5 for a in state()["acts"]) and pos(A) == (800, 0), pos(A))
        phone(remove=[B]); podcasts.add(db, C, sub=1); r = go(); ok(kind + ": отписка с телефона", db.value("SELECT sub FROM pods WHERE feed=?", B) == 0 and sorted(state()["subs"]) == [A, C], (r, state()["subs"]))
        podcasts.subscribe(db, 1, False); phone(add=[D]); r = go(); ok(kind + ": отписка здесь", sorted(state()["subs"]) == [C, D] and db.value("SELECT sub FROM pods WHERE feed=?", D) == 1, state()["subs"]); r = go(); ok(kind + ": не возвращается", db.value("SELECT sub FROM pods WHERE id=1") == 0 and not r["added"])
        db.insert("pods", feed="book:/k", title="к", sub=5); db.run("INSERT INTO episodes(pod,guid,url,position,last,duration) SELECT id,'k','/k',50,?,100 FROM pods WHERE sub=5", now + 100); r = go(); ok(kind + ": книги остаются дома", not any("/k" == a["episode"] for a in state()["acts"]))
        if kind == "nextcloud":
            page, where, token = sync.begin(U); ok("вход через браузер", page.endswith("/flow")); ok("ещё не вошёл", sync.poll(where, token) is None); ok("вошёл", sync.poll(where, token) == (U, "аня", "тайна"))
    finally: q.kill()
ok("адрес", [sync.tidy_url(x) for x in ("cloud.example.com/", "https://a.b/index.php/apps/files", "http://a.b/nc/apps/gpoddersync")] == ["https://cloud.example.com", "https://a.b", "http://a.b/nc"], [sync.tidy_url(x) for x in ("cloud.example.com/", "https://a.b/index.php/apps/files", "http://a.b/nc/apps/gpoddersync")])
ok("без шифрования", [sync.open_way(x) for x in ("http://a.b", "https://a.b", "http://192.168.1.5", "http://10.0.0.2:80", "http://nas.local")] == [True, False, False, False, False])
shutil.rmtree(TMP); print("ИТОГ", f"{n - bad}/{n}", "ошибок", bad)
