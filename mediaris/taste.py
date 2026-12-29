"""Вкусы: какие жанры человек смотрит чаще. Считается на этом компьютере по тому, что он сам смотрел, и никуда не отправляется."""
import json
import re
import time


from .base import _, fold

HALF = 120  # дней: через столько старый просмотр весит вдвое меньше
WORDS = {  # жанр: как его называют люди, серверы и программа передач на языках программы
    "detective": r"детектив|mystery|detective|krimi(?!nal)|kryminal|polic[ií]a[cl]|policier|giallo|dedektif|polisiye|misterio|myst[eè]re|mistero|mist[eé]rio|gizem",
    "comedy": r"комед|comed|komödi|komedi|com[eé]di[ea]|commedia|ситком|sitcom",
    "scifi": r"фантастик|фантастич|sci-?fi|science|нф и|fantascienza|ficci[oó]n|ficç|bilim|космос|космічн",
    "fantasy": r"фэнтези|фентез|fantas[yií]|fantezi|fantastique|magi",
    "thriller": r"триллер|трилер|thriller|suspens|gerilim|dreszczow", "crime": r"криминал|кримінал|crim(?:e|in|en)|krimin|suç|гангстер|gangster",
    "horror": r"ужас|жах(?!ов)|хоррор|horror|terror|horreur|korku|grusel", "action": r"боевик|бойовик|экшн|action|acci[oó]n|azione|aç[aã]o|aksiyon|akcj",
    "adventure": r"приключен|пригод|adventure|abenteuer|aventur|avventur|przygod|macera", "drama": r"драм|drama|dramma|dram\b|drame",
    "romance": r"мелодрам|романтик|романтич|про любовь|о любви|romance|romanti|liebes|romans|romântic|romantik|amor|amour", "family": r"семейн|сімейн|family|famili|famille|rodzin|aile\b",
    "cartoon": r"мульт|анимац|анімац|animat|animaci|animaz|animaç|zeichentrick|cartoon|dessin|çizgi|anime|аниме|аніме",
    "history": r"истори(?:я$|ческ|и\b)|історичн|histor(?:y|ical|isch|y?czn)|hist[oó]ri|histoire|storico|storia|tarih",
    "war": r"военн|воєнн|война|про войну|\bwar\b|krieg|wojenn|guerra|guerre|b[eé]lic|savaş", "docs": r"документ|познават|пізнав|documentar|dokument|belgesel"}
FOUND = {k: re.compile(v) for k, v in WORDS.items()}
COMMON = {"drama": .42, "comedy": .3, "action": .26, "thriller": .26, "adventure": .18, "crime": .16, "romance": .16, "scifi": .14, "family": .13, "horror": .12, "fantasy": .12}  # как часто жанр встречается у всех подряд


def names():
    from .lampac import GENRES
    return {**{k: _(v[0]) for k, v in GENRES.items()}, "cartoon": _("Мультфильмы")}


def keys(item):
    """Жанры фильма нашими словами: из названий, которые дал сервер, и номеров каталога."""
    out = []
    text = " | ".join(str(g) for g in item.get("genres") or [])
    if text:
        low = fold(text)
        out = [k for k, r in FOUND.items() if any(r.search(part.strip()) for part in low.split("|"))]
    if item.get("gids"):
        from .lampac import GENRES
        gids = set(item["gids"])
        out += [k for k, (_t, a, b) in GENRES.items() if k not in out and {a, b} - {0} & gids]
        if 16 in gids and "cartoon" not in out:
            out.append("cartoon")
    return out


# ---- что смотрели ------------------------------------------------------------------------
def weight(position, duration, watched, last):
    """Досмотрено - целый голос, начато - по доле, брошено в самом начале и забыто - слабое «нет»."""
    part = 1 if watched else min(1, (position or 0) / duration) if duration else .5
    old = max(0, (time.time() - (last or time.time())) / 86400)
    if part < .1:
        return -.25 if old > 14 else 0
    return part


def gather(app):
    """Снимок истории из базы: базу читаем в главном потоке, к серверам идём потом в стороне."""
    db, out = app.db, []
    for r in db.all("SELECT * FROM remote WHERE last>0 ORDER BY last DESC LIMIT 120"):
        item = json.loads(r.item)
        if item.get("type") not in ("movie", "episode", "show"):
            continue
        show = item["type"] == "episode" and item.get("showid")
        out.append({"ref": f"net:{r.server}:{item['showid'] if show else item['id']}", "server": r.server, "id": item["showid"] if show else item["id"],
                    "kind": "show" if show or item["type"] == "show" else "movie", "title": item.get("show") if show else item.get("title"), "year": 0 if show else item.get("year") or 0,
                    "tmdb": "" if show else item.get("tmdb") or "", "keys": [] if show else keys(item), "last": r.last or 0, "weight": weight(r.position, r.duration, r.watched, r.last)})
    for r in db.all("SELECT * FROM later ORDER BY added DESC LIMIT 60"):
        item = json.loads(r.item)
        out.append({"ref": "later:" + r.ref, "server": r.server, "id": item["id"], "kind": item["type"], "title": item.get("title"), "year": item.get("year") or 0, "tmdb": item.get("tmdb") or "",
                    "keys": keys(item), "last": r.added or 0, "weight": .6, "plan": True})
    for r in db.all("SELECT * FROM lampa WHERE position>300 ORDER BY last DESC LIMIT 60"):
        card = json.loads(r.card)
        if card.get("source") in ("tmdb", "cub"):
            out.append({"ref": "card:" + r.ref, "card": ("t" if card["kind"] == "tv" else "m") + str(card["id"]), "kind": "show" if card["kind"] == "tv" else "movie", "title": card["title"],
                        "year": int(card.get("year") or 0), "tmdb": str(card["id"]), "keys": [], "last": r.last or 0, "weight": weight(r.position, r.duration, 0, r.last)})
    seen = set()
    for r in db.all("SELECT * FROM videos WHERE (watched>0 OR position>300) ORDER BY last DESC LIMIT 60"):
        name = r.show or r.title
        if name not in seen:
            seen.add(name)
            out.append({"ref": "file:" + fold(name), "find": name, "kind": "show" if r.show else "movie", "title": name, "year": r.year or 0, "tmdb": "", "keys": [], "last": r.last or 0,
                        "weight": weight(r.position, r.duration, r.watched, r.last)})
    known = {r.ref: json.loads(r["keys"]) for r in db.all("SELECT ref, keys FROM taste")}
    for row in out:
        row["keys"] = row["keys"] or known.get(row["ref"]) or []
        row["asked"] = row["ref"] in known
    return out


def resolve(app, rows):
    """В стороне: у чего жанров ещё нет, спрашиваем сервер, где это лежит, или каталог. И забираем историю с самих серверов: там видно и то, что смотрели на телевизоре."""
    from .find import same
    hub = app.hub
    catalogue = next((s for s in hub.servers if s.kind == "lampac" and s.state == "on"), None)
    left = 40
    for row in rows:
        if row["keys"] or row["asked"] or left <= 0:
            continue
        try:
            if "server" in row:
                server = hub.get(row["server"])
                if server and server.state == "on":
                    left -= 1
                    film = server.details(server.item(id=row["id"], type=row["kind"], title=row["title"]))
                    row.update(keys=keys(film), year=row["year"] or film.get("year") or 0, tmdb=row["tmdb"] or film.get("tmdb") or (str(film["id"])[1:] if server.kind == "lampac" else ""), title=film.get("title") or row["title"], asked=True)
            elif catalogue:
                left -= 1
                if "card" in row:
                    row.update(keys=keys(catalogue.details(catalogue.item(id=row["card"], type=row["kind"], title=row["title"]))), asked=True)
                else:
                    film = next((f for f in catalogue.search(row["find"]) if f["type"] == row["kind"] and same(f, row["find"], row["year"])), None)
                    row.update(keys=keys(film) if film else [], asked=True)
        except Exception:  # сервер спит или фильм удалён - узнаем в другой раз
            continue
    have = {r["ref"] for r in rows}
    for server in list(hub.servers):
        if server.state == "on" and hasattr(server, "watched"):
            try:
                for film, last in server.watched():
                    ref = f"net:{server.id}:{film['id']}"
                    if ref not in have:
                        rows.append({"ref": ref, "kind": film["type"], "title": film["title"], "year": film.get("year") or 0, "tmdb": film.get("tmdb") or "", "keys": keys(film), "last": last or time.time() - 60 * 86400,
                                     "weight": 1, "asked": True})
            except Exception:
                continue
    return rows


def learn(app, done=None):
    """Обновить вкусы. Зовётся при запуске, раз в несколько часов и перед советом."""
    rows = gather(app)

    def store(found):
        db = app.db
        db.run("BEGIN")
        db.run("DELETE FROM taste WHERE ref NOT LIKE 'no:%'")
        db.con.executemany("INSERT OR REPLACE INTO taste VALUES(?,?,?,?,?,?,?,?)", [(r["ref"], r["title"] or "", int(r["year"] or 0), str(r["tmdb"] or ""), r["kind"], json.dumps(r["keys"]), r["last"], r["weight"])
                                                                                for r in found if r["asked"] or r["keys"]])
        db.run("COMMIT")
        done and done()
    app.background(lambda: resolve(app, rows), store)


def profile(app):
    """{жанр: 0..1} и по скольким фильмам это посчитано. Частые у всех жанры, вроде драмы, сами по себе вкуса не показывают."""
    sums, count, now = {}, 0, time.time()
    for r in app.db.all("SELECT * FROM taste WHERE ref NOT LIKE 'no:%'"):
        found = json.loads(r["keys"])
        if not found:
            continue
        count += r.weight > 0
        w = r.weight * .5 ** (max(0, now - r.last) / 86400 / HALF)
        for k in found:
            sums[k] = sums.get(k, 0) + w / len(found) ** .5
    for k in list(sums):
        sums[k] = max(0, sums[k]) / (COMMON.get(k, .08) + .12)
    top = max(sums.values(), default=0)
    out = {k: v / top for k, v in sums.items() if top and v > 0}
    for k in app.settings["taste_like"]:
        out[k] = max(1.0, out.get(k, 0))
    for k in app.settings["taste_ban"]:
        out[k] = -1.0
    return out, count


def seen(app):
    """Что уже смотрели или просили не предлагать: [(вид, название, год, номер, ref)]."""
    return [(r.kind, r.title, r.year, r.tmdb, r.ref) for r in app.db.all("SELECT * FROM taste WHERE ref NOT LIKE 'later:%' AND (weight>=.85 OR ref LIKE 'no:%')")]


def refuse(app, title, year, tmdb, kind):
    """«Не предлагать»."""
    app.db.run("INSERT OR REPLACE INTO taste VALUES(?,?,?,?,?,?,?,?)", f"no:{kind}:{tmdb or fold(title)}", title, int(year or 0), str(tmdb or ""), kind, "[]", time.time(), 0)


def forget(app):
    app.db.run("DELETE FROM taste")
    app.settings.put("taste_like", [])
    app.settings.put("taste_ban", [])
