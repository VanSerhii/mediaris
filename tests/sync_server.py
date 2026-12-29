"""Сервер синхронизации понарошку, оба вида, по описанию протокола. python3 sync_server.py ПОРТ . POST /phone - то, что сделал «телефон»."""
import base64, json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
SUBS, ACTS, T, POLL = {}, [], [1000], {"n": 0}  # адрес -> (подписан, метка)
class H(BaseHTTPRequestHandler):
    def log_message(self, *_a): pass
    def out(self, data, code=200):
        raw = json.dumps(data).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def good(self): return self.headers.get("Authorization") == "Basic " + base64.b64encode("аня:тайна".encode()).decode()
    def body(self): return self.rfile.read(int(self.headers.get("Content-Length") or 0))
    def change(self, d):
        T[0] += 1
        for u in d.get("add", []): SUBS[u] = (True, T[0])
        for u in d.get("remove", []): SUBS[u] = (False, T[0])
    def do_GET(self):
        p = urlsplit(self.path); since = int(parse_qs(p.query).get("since", ["0"])[0])
        if p.path == "/state": return self.out({"subs": [u for u, v in SUBS.items() if v[0]], "acts": [a for _t, a in ACTS]})
        if not self.good(): return self.out({}, 401)
        if "/subscriptions" in p.path:
            if since > 10 ** 9: return self.out({"add": [], "remove": [], "timestamp": T[0]})
            return self.out({"add": [u for u, (on, t) in SUBS.items() if on and t > since], "remove": [u for u, (on, t) in SUBS.items() if not on and t > since], "timestamp": T[0]})
        if "episode" in p.path: return self.out({"actions": [a for t, a in ACTS if t > since], "timestamp": T[0]})
        self.out({}, 404)
    def do_POST(self):
        raw = self.body(); p = self.path
        if p == "/index.php/login/v2": return self.out({"poll": {"token": "жетон", "endpoint": f"http://127.0.0.1:{PORT}/index.php/login/v2/poll"}, "login": f"http://127.0.0.1:{PORT}/flow"})
        if p.endswith("/v2/poll"):
            POLL["n"] += 1
            return self.out({"server": f"http://127.0.0.1:{PORT}", "loginName": "аня", "appPassword": "тайна"}) if POLL["n"] > 1 else self.out([], 404)
        d = json.loads(raw or b"{}")
        if p == "/phone":
            self.change(d); T[0] += 1; ACTS.extend((T[0], a) for a in d.get("acts", [])); return self.out({})
        if not self.good(): return self.out({}, 401)
        if "subscription" in p: self.change(d); return self.out({"timestamp": T[0], "update_urls": []})
        if "episode" in p:
            T[0] += 1; ACTS.extend((T[0], a) for a in d); return self.out({"timestamp": T[0]})
        if "/auth/" in p or "/devices/" in p: return self.out({})
        self.out({}, 404)
PORT = int(sys.argv[1]); ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
