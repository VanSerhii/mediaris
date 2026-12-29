"""Живая подложка афиши Lampac: тихие кадры из самого фильма, как на афише Jellyfin.
Адрес фильма даёт сервер пользователя. Останавливаемся на первом источнике, у которого фильм есть, и дальше начинаем с него: сервер от афиши почти не нагружается."""
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .net import NetError

QUICK = ("collaps", "vibix", "hdvb", "veoveo", "videodb", "kinobase", "zetflix", "cdnvideohub", "flixcdn", "lift", "vkmovie", "rutubemovie", "kinotochka", "rezka", "filmix", "kinopub")
POOR = r"экранк|camrip|\bcam\b|\bts\b|телесин|трейлер|trailer"
ENOUGH = 22  # секунд на поиск одного фильма
absent = set()  # (сервер, источник): на сервере такого нет или он выключен
lucky = {}      # сервер -> источник, который отвечал последним


def hidden(app, name):
    """Источник, который пользователь не хочет видеть."""
    return (name or "").lower() in app.settings["lampac_hidden"]


def rows(server, url, film):
    """Фильм или первая серия у этого источника."""
    node = server.open(url, film, 10)
    if node.kind == "season" and node.rows:
        first = next((r for r in node.rows if str(r.get("id")) == "1"), node.rows[0])
        node = server.open(first["url"], None, 10)
    good = [r for r in node.rows if not re.search(POOR, " ".join(str(r.get(k) or "") for k in ("translate", "name", "voice_name", "details")).lower())]
    return good if node.kind in ("movie", "episode") else []


def look(server, film, name, url=""):
    """(адрес, заголовки, источник) или None."""
    from .watch import voice_kind
    try:
        found = rows(server, url or f"{server.url}/lite/{name}", film)
        if not found:
            return None
        found.sort(key=lambda r: voice_kind(str(r.get("translate") or r.get("name") or "")) != "dub")
        address, _quality, headers, _subs, _marks = server.resolve(found[0], 1080, 14)
        return address, headers, name
    except NetError as error:
        if error.code in (401, 403, 404):
            absent.add((server.id, name))
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def find(app, server, item, first="", skip=(), stop=lambda: False):
    """(адрес, заголовки, источник) или None. first - где нашлось в прошлый раз."""
    from .watch import is_torrent
    film, end = server.link(type(item)(item)), time.monotonic() + ENOUGH
    good = lambda n: n and n not in skip and (server.id, n) not in absent and not hidden(app, n)
    known = [n for n in dict.fromkeys((first, lucky.get(server.id))) if good(n)]
    rest = [n for n in QUICK if good(n) and n not in known]
    pool = ThreadPoolExecutor(4)
    try:
        for group in [[n] for n in known] + [rest[i:i + 4] for i in range(0, len(rest), 4)]:  # знакомый источник - один, незнакомые - по четыре
            if stop() or time.monotonic() > end:
                return None
            try:
                for job in as_completed([pool.submit(look, server, film, n) for n in group], max(1, end - time.monotonic())):
                    if job.result():
                        lucky[server.id] = job.result()[2]
                        return job.result()
            except TimeoutError:
                return None
        if lucky.get(server.id) or stop():
            return None
        listed = []  # на сервере стоят другие источники: спросим у него самого, какие
        server.sources(film, lambda found, _done, _all: listed.__setitem__(slice(None), found), lambda: stop() or bool(listed) or time.monotonic() > end)
        for r in [r for r in listed if good(r.get("balanser")) and not is_torrent(r)][:4]:
            row = look(server, film, r["balanser"], r.get("url") or "")
            if row:
                lucky[server.id] = row[2]
                return row
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
