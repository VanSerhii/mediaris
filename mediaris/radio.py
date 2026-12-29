"""Интернет-радио: открытый каталог radio-browser.info."""
import random
import socket
import urllib.parse

from . import net

SERVERS = ["de1.api.radio-browser.info", "de2.api.radio-browser.info", "fi1.api.radio-browser.info"]
BASE = None  # подмена для проверок
GENRES = [("pop", "Поп"), ("rock", "Рок"), ("electronic", "Электроника"), ("house", "Хаус"), ("jazz", "Джаз"),
          ("classical", "Классика"), ("chillout", "Чилаут"), ("lofi", "Lo-Fi"), ("ambient", "Эмбиент"),
          ("hiphop", "Хип-хоп"), ("metal", "Метал"), ("80s", "80-е"), ("90s", "90-е"), ("news", "Новости"),
          ("talk", "Разговорное"), ("folk", "Фолк")]


def _ask(path, **query):
    if BASE:
        servers = [BASE]
    else:
        servers = [f"https://{s}" for s in SERVERS]
        try:
            names = {socket.gethostbyaddr(a[4][0])[0] for a in
                     socket.getaddrinfo("all.api.radio-browser.info", 443, proto=socket.IPPROTO_TCP)}
            servers = [f"https://{n}" for n in names if n.endswith("radio-browser.info")] or servers
        except OSError:
            pass
        random.shuffle(servers)
    problem = None
    for server in servers[:3]:
        try:
            return net.fetch_json(f"{server}/json/{path}?" + urllib.parse.urlencode(query), timeout=12)
        except net.NetError as error:
            problem = error
    raise problem


def stations(search="", tag="", country="", limit=120):
    query = {"hidebroken": "true", "order": "clickcount", "reverse": "true", "limit": limit}
    if search:
        query["name"] = search
    if tag:
        query["tag"] = tag
    if country:
        query["countrycode"] = country
    rows, seen = [], set()
    for s in _ask("stations/search", **query):
        url = s.get("url_resolved") or s.get("url")
        name = " ".join((s.get("name") or "").split())
        if not url or not name or (name.casefold(), s.get("bitrate")) in seen:
            continue
        seen.add((name.casefold(), s.get("bitrate")))
        rows.append(dict(uuid=s.get("stationuuid") or url, name=name[:120], url=url, icon=s.get("favicon") or "",
                         tags=s.get("tags") or "", country=s.get("countrycode") or "", codec=s.get("codec") or "",
                         bitrate=int(s.get("bitrate") or 0), votes=int(s.get("votes") or 0)))
    return rows


def countries():
    return [(c["iso_3166_1"], c["stationcount"]) for c in _ask("countries", order="stationcount", reverse="true")
            if c.get("iso_3166_1")]


def clicked(uuid):
    """Каталог просит отмечать прослушивания: по ним строится популярность."""
    try:
        _ask(f"url/{urllib.parse.quote(uuid)}")
    except net.NetError:
        pass
