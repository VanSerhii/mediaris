"""Тяжёлая работа в отдельном процессе: python3 -m mediaris.worker ЗАДАНИЕ ... Ответы - строки JSON."""
import json
import os
import sys
import time


def tell(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def main(argv):
    from . import base
    task, rest = argv[0], argv[1:]
    try:
        os.nice(8)
    except OSError:
        pass
    base.set_language(base.Settings()["language"])
    if task == "analyze":
        from .analyze import analyze
        tell(done=True, path=analyze(rest[0], float(rest[1] or 0)))
        return
    if task == "frame":
        from .scan import grab
        tell(done=True, path=grab(rest[0], float(rest[1]), rest[2], 320))
        return
    if task in ("speech", "speech-get", "say", "say-get"):
        from . import say, speech
        try:
            speech.listen(tell) if task == "speech" else speech.download(tell) if task == "speech-get" else say.download(tell) if task == "say-get" else say.speak(rest[2], int(rest[0]), tell, int(rest[1]) / 100, {**base.Settings()["voice_words"], **(json.loads(rest[3]) if len(rest) > 3 else {})})
        except Exception as error:  # нет микрофона, связи, места на диске: человеку нужен понятный ответ
            print("speech:", type(error).__name__, error, file=sys.stderr)
            tell(done=True, error=str(error) or type(error).__name__)
        return
    from .db import DB
    from .net import NetError
    db = DB()
    if task == "clean":
        from .room import clean
        clean(db)
        tell(done=True)
        return
    if task == "pod-sync":
        from . import sync
        settings = base.Settings()
        try:
            state, news = sync.run(db, settings, tell)
            return tell(done=True, state=state, news=news)
        except (NetError, OSError) as error:
            return tell(done=True, error=str(error), code=getattr(error, "code", 0))
    if task in ("pods", "pod", "pod-get"):
        from . import podcasts
        if task == "pods":  # часы с прошлой проверки или номера подкастов
            podcasts.tidy(db)
            total = podcasts.update(db, tell, [int(i) for i in rest[1:]], float(rest[0]))
            return tell(done=True, fresh=total)
        try:
            tell(done=True, path=podcasts.download(db, int(rest[0]), tell)) if task == "pod-get" else tell(done=True, fresh=podcasts.refresh(db, int(rest[0]), "force" in rest))
        except (NetError, OSError) as error:
            tell(done=True, error=str(error))
        return
    if task == "scan":
        from .scan import scan
        settings = base.Settings()
        out = scan(db, settings["music_dirs"], settings["video_dirs"], tell, settings["book_dirs"])
        from . import books
        more = books.scan(db, settings["book_dirs"], settings["music_dirs"], tell)
        out["added"] += more["added"]
        out["removed"] += more["removed"]
        tell(done=True, **out)
    elif task == "tv":
        from . import iptv
        idents = [int(i) for i in rest if i.isdigit()]
        for source in db.all("SELECT * FROM sources"):
            if idents and source.id not in idents:
                continue
            try:
                iptv.refresh(db, source, tell)
                tell(stage="listed", source=source.id)
            except NetError as error:
                tell(stage="error", source=source.id, name=source.name, text=str(error))
                continue
            try:
                iptv.load_epg(db, db.one("SELECT * FROM sources WHERE id=?", source.id), tell, *base.Settings()["epg_days"])
            except NetError as error:
                tell(stage="error", source=source.id, name=source.name,
                     text=base._("Программа передач") + ": " + str(error))
        if base.Settings()["tv_logos"]:
            from . import logos
            tell(stage="logos")
            try:
                logos.fill(db)
            except NetError as error:
                print("logos:", error, file=sys.stderr)
        db.join_logos()
        db.run("DELETE FROM epg WHERE stop < ?", time.time() - 8 * 86400)
        tell(done=True)
    elif task == "check":
        check(db, rest)


def check(db, idents):
    """Проверка каналов: отвечает ли сервер и похоже ли это на видео."""
    from concurrent.futures import ThreadPoolExecutor
    from . import net
    rows = [db.channel(int(i)) for i in idents] or db.channels()
    rows = [r for r in rows if r]

    def probe(row):
        headers = json.loads(row.headers) if row.headers else {}
        if not row.url.startswith("http"):
            return row.id, -1
        try:
            with net.open_url(row.url, headers.pop("User-Agent", ""), 8, headers) as answer:
                data = answer.read(512)
                kind = answer.headers.get("Content-Type", "")
            good = bool(data) and not (b"<html" in data.lower() or kind.startswith("text/html"))
            return row.id, int(good)
        except (net.NetError, OSError):
            return row.id, 0
    alive = 0
    with ThreadPoolExecutor(8) as pool:
        for done, (ident, good) in enumerate(pool.map(probe, rows), 1):
            db.run("UPDATE channels SET alive=? WHERE id=?", good, ident)
            alive += good > 0
            tell(stage="check", done=done, total=len(rows), alive=alive)
    tell(done=True, alive=alive, total=len(rows))


if __name__ == "__main__":
    main(sys.argv[1:])
