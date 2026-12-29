"""Подкасты вместе с телефоном: подписки и места остановки через Nextcloud (gPodder Sync) или сервер gpodder. Протокол общий с AntennaPod и Kasts."""
import base64
import calendar
import json
import platform
import re
import time
import urllib.parse

from . import net, podcasts
from .base import _, key


def tidy_url(text):
    text = text.strip().rstrip("/")
    if text and "://" not in text:
        text = "https://" + text
    return re.sub(r"/(?:index\.php(?:/.*)?|apps/.*|login.*)$", "", text)


def open_way(url):
    """Адрес без шифрования и не в домашней сети: пароль увидит любой по дороге."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    home = host in ("localhost", "::1") or host.endswith((".local", ".lan", ".home")) or re.match(r"^(?:127|10)\.|^192\.168\.|^172\.(?:1[6-9]|2\d|3[01])\.", host)
    return parts.scheme == "http" and not home


class Server:
    def __init__(self, kind, url, user, word):
        self.kind, self.url, self.user = kind, tidy_url(url), user
        self.device = "mediaris-" + (re.sub(r"[^\w.-]", "", platform.node(), flags=re.A) or key(user)[:8]).lower()
        self.head = {"Authorization": "Basic " + base64.b64encode(f"{user}:{word}".encode()).decode(), "Accept": "application/json"}

    def ask(self, path, data=None):
        head = dict(self.head)
        if data is not None:
            data = json.dumps(data, ensure_ascii=False).encode()
            head["Content-Type"] = "application/json"
        raw = net.fetch(self.url + path, timeout=30, limit=60 << 20, headers=head, data=data)
        try:
            return json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise net.NetError(_("По этому адресу нет службы синхронизации")) from None

    # ---- пути у двух видов серверов разные, содержимое одинаковое
    def _subs(self):
        return "/index.php/apps/gpoddersync/subscriptions" if self.kind == "nextcloud" else f"/api/2/subscriptions/{urllib.parse.quote(self.user)}/{self.device}.json"

    def _acts(self):
        return "/index.php/apps/gpoddersync/episode_action" if self.kind == "nextcloud" else f"/api/2/episodes/{urllib.parse.quote(self.user)}.json"

    def hello(self):
        """Проверить вход. У gpodder заодно знакомим сервер с этим компьютером."""
        if self.kind == "nextcloud":
            answer = self.ask(self._subs() + f"?since={int(time.time())}")
            if "add" not in answer:
                raise net.NetError(_("На этом Nextcloud не установлено приложение gPodder Sync"))
        else:
            self.ask(f"/api/2/auth/{urllib.parse.quote(self.user)}/login.json", {})
            try:
                self.ask(f"/api/2/devices/{urllib.parse.quote(self.user)}/{self.device}.json", {"caption": f"Mediaris ({platform.node()})", "type": "desktop"})
            except net.NetError as error:
                print("sync: device", error)

    def subscriptions(self, since):
        try:
            answer = self.ask(f"{self._subs()}?since={int(since)}")
        except net.NetError as error:
            if self.kind == "gpodder" and error.code == 404:  # сервер ещё не видел этот компьютер
                answer = {}
            else:
                raise
        add = list(answer.get("add") or [])
        if self.kind == "gpodder" and not since:  # у gpodder подписки у каждого устройства свои: в первый раз берём общие
            try:
                every = self.ask(f"/subscriptions/{urllib.parse.quote(self.user)}.json")
                add += [x if isinstance(x, str) else x.get("url") or "" for x in every] if isinstance(every, list) else []
            except net.NetError:
                pass
        return [u for u in dict.fromkeys(add) if u], list(answer.get("remove") or []), answer.get("timestamp") or 0

    def change(self, add, remove):
        path = self._subs().replace("/subscriptions", "/subscription_change/create") if self.kind == "nextcloud" else self._subs()
        return self.ask(path, {"add": add, "remove": remove})

    def actions(self, since):
        answer = self.ask(f"{self._acts()}?since={int(since)}")
        return [a for a in answer.get("actions") or [] if isinstance(a, dict)], answer.get("timestamp") or 0

    def tell(self, rows):
        path = self._acts() + ("/create" if self.kind == "nextcloud" else "")
        for i in range(0, len(rows), 100):
            self.ask(path, rows[i:i + 100])


def stamp(text):
    """Время действия всегда по Гринвичу."""
    if isinstance(text, (int, float)):
        return float(text)
    try:
        return calendar.timegm(time.strptime(str(text)[:19].replace(" ", "T"), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0.0


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return -1.0


def merge_subs(db, server, state, tell=lambda **k: None):
    """Сводит подписки. known - что было общим в прошлый раз: по нему видно, где подписались, а где отписались."""
    add, remove, when = server.subscriptions(state.get("subs") or 0)
    known = {podcasts.same(u) for u in state.get("known") or []}
    here = {podcasts.same(r.feed): r for r in db.all("SELECT * FROM pods WHERE sub=1")}
    there = {podcasts.same(u): u for u in add if u.startswith("http")}
    gone = {podcasts.same(u) for u in remove}
    fresh, dropped = [], 0
    for goal, url in there.items():
        if goal not in here and not (goal in known):  # подписались на телефоне; а если known - значит, отписались мы здесь
            fresh.append(podcasts.add(db, url, sub=1))
    for goal in gone - set(there):
        if goal in here and goal in known:
            podcasts.subscribe(db, here[goal].id, False)
            dropped += 1
    up = [r.feed for goal, r in here.items() if goal not in known and goal not in there and r.feed.startswith("http")]
    down = [u for u in state.get("known") or [] if podcasts.same(u) not in here and podcasts.same(u) not in gone]
    if up or down:
        server.change(up, down)
    for i, ident in enumerate(fresh):
        tell(stage="sync", part=(i + 1) / len(fresh))
        try:
            podcasts.refresh(db, ident)
        except net.NetError as error:
            print("sync:", error)
    state["subs"] = when or state.get("subs") or int(time.time())
    state["known"] = [r.feed for r in db.all("SELECT feed FROM pods WHERE sub=1") if r.feed.startswith("http")]
    return len(fresh), dropped, len(up), len(down)


def merge_places(db, server, state):
    """Сводит места остановки. Верим тому, кто слушал позже."""
    rows, when = server.actions(state.get("acts") or 0)
    feeds = {podcasts.same(r.feed): r.id for r in db.all("SELECT id, feed FROM pods WHERE sub<5")}
    last = {}
    for a in rows:
        what, at = str(a.get("action") or "").lower(), stamp(a.get("timestamp"))
        pod = feeds.get(podcasts.same(a.get("podcast") or ""))
        if pod and what in ("play", "new") and at >= last.get((pod, a.get("guid") or a.get("episode")), (0,))[0]:
            last[pod, a.get("guid") or a.get("episode")] = (at, a, what)
    taken = set()
    for (pod, _k), (at, a, what) in last.items():
        row = db.one("SELECT * FROM episodes WHERE pod=? AND (guid=? AND guid!='' OR url=?) ORDER BY guid=? DESC LIMIT 1", pod, a.get("guid") or "", a.get("episode") or "", a.get("guid") or "")
        if not row or (row.last or 0) >= at and (row.position > 5 or row.done):  # здесь слушали позже
            continue
        position, total = number(a.get("position")), number(a.get("total"))
        total = total if total > 0 else row.duration or 0
        if what == "new":
            db.run("UPDATE episodes SET position=0, done=0, last=? WHERE id=?", at, row.id)
        elif position < 0:
            continue
        else:
            done = total > 0 and (position >= total * .95 or total - position < 20 and total > 120)
            db.run("UPDATE episodes SET position=?, done=?, last=?, fresh=0 WHERE id=?", 0 if done else position, int(done), at, row.id)
        taken.add(row.id)
    began, out = time.time(), []
    for r in db.all("""SELECT e.*, p.feed FROM episodes e JOIN pods p ON p.id=e.pod WHERE p.sub<5 AND p.feed LIKE 'http%' AND e.last>? AND (e.position>5 OR e.done=1) ORDER BY e.last""", state.get("sent") or 0):
        if r.id in taken:
            continue
        a = {"podcast": r.feed, "episode": r.url, "guid": r.guid or "", "device": server.device, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(r.last))}
        length = int(r.duration or 0)
        if r.done and length:
            a |= {"action": "play", "started": 0, "position": length, "total": length}
        elif r.position > 5:
            a |= {"action": "play", "started": 0, "position": int(r.position), "total": max(length, int(r.position))}
        else:
            continue
        out.append(a)
    if out:
        server.tell(out)
    state["acts"], state["sent"] = when or state.get("acts") or int(began), began
    return len(taken), len(out)


def run(db, settings, tell=lambda **k: None):
    """Один обмен. Возвращает новое состояние и что изменилось."""
    server = Server(settings["sync_kind"], settings["sync_url"], settings["sync_user"], settings["sync_token"])
    state = dict(settings["sync_state"])
    fresh, dropped, up, down = merge_subs(db, server, state, tell)
    taken, sent = merge_places(db, server, state)
    state["when"] = time.time()
    return state, {"added": fresh, "removed": dropped, "sent": up + down, "places": taken, "marks": sent}


# ---- вход в Nextcloud через браузер ---------------------------------------------------------
def begin(url):
    """-> (страница входа, куда спрашивать, ключ)"""
    raw = net.fetch(tidy_url(url) + "/index.php/login/v2", agent=f"Mediaris ({platform.node()})", timeout=20, data=b"", method="POST")
    try:
        answer = json.loads(raw)
        return answer["login"], answer["poll"]["endpoint"], answer["poll"]["token"]
    except (ValueError, KeyError, TypeError):
        raise net.NetError(_("Это не похоже на Nextcloud")) from None


def poll(endpoint, token):
    """Вошёл ли человек. None - ещё нет, иначе (адрес, имя, пароль приложения)."""
    try:
        answer = json.loads(net.fetch(endpoint, timeout=20, data=urllib.parse.urlencode({"token": token}).encode(), method="POST"))
        return tidy_url(answer["server"]), answer["loginName"], answer["appPassword"]
    except net.NetError as error:
        if error.code == 404:
            return None
        raise
    except (ValueError, KeyError):
        return None
