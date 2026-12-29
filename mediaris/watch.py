"""«Откуда смотреть»: онлайн-источники и раздачи, которые предлагает ваш сервер Lampac."""
import re
import time
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, GLib, Gtk

from . import base
from .art import Canvas, fade
from .base import _, plural
from .engine import Media
from .hub import ask
from .lampac import Node, row_name, row_quality
from .net import NetError
from .scenes import hidden
from .servers import Item
from .ui import box, clear, label, pill, scrolled, wide_chips


class Sweep(Canvas):
    """Кольцо: сколько источников уже ответило."""
    __gtype_name__ = "MxSweep"

    def __init__(self):
        super().__init__(54, 54, valign=Gtk.Align.CENTER)
        self.done, self.total, self.good = 0, 0, 0

    def put(self, done, total, good):
        self.done, self.total, self.good = done, total, good
        self.queue_draw()

    def draw(self, paint, w, h):
        paint.arc(w / 2, h / 2, w / 2 - 5, 0, 1, fade(self.ink, .12), 5)
        if self.total:
            paint.arc(w / 2, h / 2, w / 2 - 5, 0, self.done / self.total, self.accent, 5)
        paint.text(str(self.good), w / 2, h / 2 - 12, 17, self.ink, 700, .5)


def make_media(app, server, film, item, row, limit):
    """Строка источника как запись очереди: ссылку берём в последний момент, живёт она недолго."""
    episode = item["type"] == "episode"

    def late(media):
        address, quality, headers, subs, marks = server.resolve(row, limit)
        media.uri, media.headers = address, headers
        media.extra |= {"subs": subs, "marks": marks, "fixed": True}
        media.extra["quality"] = quality
    sub = f"{film.title} · {item.season}×{item.episode or 0:02}" if episode else str(film.year or "")
    return Media("video", f"lampac://{item.ref}", item.title or film.title, sub, item.wide or item.cover or film.wide or film.cover or "", item.ref,
                 item.duration or 0, extra={"net": item, "server": server, "late": late, "patience": 75 if btih(row.get("url")) else 20,
                                              "renew": 1 if btih(row.get("url")) else 3})


def play_rows(app, server, film, item, rows, episodes, restart=False):
    """Фильм - одна запись; серия - вместе с остальными сериями этой озвучки."""
    limit = app.settings["lampac_quality"]
    if item["type"] != "episode":
        medias, at = [make_media(app, server, film, item, rows[0], limit)], 0
    else:
        known = {(e.season, e.episode): e for e in episodes}
        medias, at = [], 0
        for row in rows:
            season, number_ = row.get("s") or item.season, row.get("e") or 0
            it = known.get((season, number_)) or Item(item, id=f"{film['id']}-{season}-{number_}", season=season, episode=number_, position=0, watched=False,
                                                      title=row_name(row, {}) or f"{_('Серия')} {number_}")
            if (season, number_) == (item.season, item.episode):
                at = len(medias)
            medias.append(make_media(app, server, film, it, row, limit))
    for media in medias:
        media.extra["other"] = lambda it=media.extra["net"]: Sources(app, server, film, it, episodes, False).present(app.window)
    app.hub.start(medias, at, medias[at].extra["net"], restart)


def dig(server, url, item, voice="", film=None, depth=0):
    """Идёт внутрь источника до того, что можно включить: сезон - нужный, озвучка - прежняя."""
    node = server.open(url, film)
    if node.kind == "season" and depth < 4 and item["type"] == "episode":
        spot = next((r for r in node.rows if str(r.get("id")) == str(item.season)), None)
        return dig(server, spot["url"], item, voice, None, depth + 1) if spot else Node("", note=_("Этого сезона здесь нет"))
    if voice and depth < 4 and node.voices:
        same = next((v for v in node.voices if v.get("name") == voice), None)
        if same and not same.get("active") and same.get("url"):
            return dig(server, same["url"], item, "", None, depth + 1)
    if node.kind == "episode" and "/pidtor/" in url:
        number_files(node.rows)
    if node.kind == "episode":
        wrong = [r for r in node.rows if r.get("s") and r["s"] != item.season]
        if len(wrong) == len(node.rows) and wrong:
            return Node("", note=_("Этого сезона здесь нет"))
        node.rows.sort(key=lambda r: r.get("e") or 0)
    return node


def number_files(rows):
    """У раздачи вместо номеров серий - порядок файлов. Настоящий номер обычно есть в имени файла."""
    found = []
    for r in rows:
        name = str(r.get("name") or r.get("title") or "")
        m = re.search(r"[sс]\d{1,2}[ ._-]*[eе](\d{1,3})|\b\d{1,2}x(\d{2,3})\b|(?:серия|episode|\bep?)[ ._-]*(\d{1,3})", name, re.I) or re.search(r"(\d{1,3})[ ._-]*(?:серия|из)", name, re.I)
        found.append(int(next(x for x in m.groups() if x)) if m else 0)
    if all(found) and len(set(found)) == len(found):
        for r, n in zip(rows, found):
            r["e"] = n


def is_torrent(source):
    """Раздачи сервер отдаёт отдельным источником: PidTor, в других сборках Jac и подобные."""
    words = re.sub(r"<[^>]+>", "", f"{source.get('balanser') or ''} {source.get('name') or ''}").lower()
    return bool(re.search(r"pidtor|torr|торрент|\bjac(kett|red)?\b", words))


def swarm(text):
    """Подпись раздачи «1080p / 14.3 ГБ / HDR / H.265 / 152» -> размер в байтах, раздающие, отметки."""
    text = re.sub(r"<[^>]+>", " ", str(text or ""))
    found = re.search(r"(\d+(?:[.,]\d+)?)\s*(TB|ТБ|GB|ГБ|MB|МБ)", text, re.I)
    size = float(found[1].replace(",", ".")) * {"T": 1 << 40, "Т": 1 << 40, "G": 1 << 30, "Г": 1 << 30, "M": 1 << 20, "М": 1 << 20}[found[2][0].upper()] if found else 0
    seeds = re.search(r"/\s*(\d+)\s*$", text)
    marks = [m for m, rule in (("HDR", r"\bHDR"), ("Dolby Vision", r"dolby vision"), ("H.265", r"h\.?265|hevc")) if re.search(rule, text, re.I)]
    return int(size), int(seeds[1]) if seeds else None, marks


def size_text(n):
    return "" if not n else f"{n / (1 << 30):.1f} {_('ГБ')}" if n >= 1 << 30 else f"{n / (1 << 20):.0f} {_('МБ')}"


def btih(url):
    found = re.search(r"/pidtor/(?:serial/|s)([a-zA-Z0-9]{32,64})", url or "")
    return found[1].lower() if found else ""


def fits(node, item):
    if node.kind == "movie":
        return bool(node.rows)
    return node.kind == "episode" and any((r.get("e") or 0) == item.episode for r in node.rows)


def watch(app, server, film, item, episodes=(), restart=False, choose=False, way=""):
    """Кнопка «Смотреть». Прежний выбор источника и озвучки включается сразу, иначе открывается окно выбора."""
    pick = app.db.one("SELECT * FROM picks WHERE ref=?", film.ref) if app.settings["lampac_auto"] and not choose else None
    if not pick or hidden(app, pick.source):
        return Sources(app, server, film, item, episodes, restart, way).present(app.window)
    app.toast(f"{_('Открываю')}: {pick.name}…")

    def work():
        server.link(film)
        url, _s, mark = pick.url.partition("#")
        node = dig(server, url, item, pick.voice, film)
        if mark:  # раздача: включаем ту же самую
            same = [r for r in node.rows if btih(r.get("url")) == mark] or [r for r in node.rows if node.kind == "similar" and row_name(r, film) == pick.voice][:1]
            if same and node.kind == "similar":
                node = dig(server, same[0]["url"], item)
            elif same:
                node.rows = same
        if not fits(node, item):
            raise NetError(node.note or _("Источник не ответил"))
        return node

    def done(node):
        rows = node.rows
        if node.kind == "movie" and pick.voice and "#" not in pick.url:
            rows = [r for r in rows if row_name(r, film) == pick.voice] or rows
        play_rows(app, server, film, item, rows, episodes, restart)

    def fail(error):
        app.toast(f"{pick.name}: {error}")
        Sources(app, server, film, item, episodes, restart).present(app.window)
    ask(app, work, done, fail)


MANY = 24
KINDS = {"dub": "Дубляж", "many": "Многоголосый", "few": "Один-два голоса", "uk": "Украинская", "orig": "Оригинал", "other": "Другие языки"}
OWN = {"ru": r"дубл|\brus|русск", "uk": r"укр|\bukr|\bua\b", "pl": r"dubbing|lektor|polsk|\bpl\b", "de": r"deutsch|german|\bger?\b", "es": r"español|castellano|latino|spanish|\besp?\b",
       "fr": r"fran[cç]ais|french|\bvf\b|\bfr\b", "it": r"italian|\bita?\b", "pt": r"portugu|dublado|\bpt\b", "tr": r"türkçe|turkish|dublaj|\btr\b", "en": r"original|оригин|english|\beng?\b"}
FOREIGN = r"груз|georg|казах|kazakh|узбек|азерб|армян|польск|polsk|немец|deutsch|франц|french|испан|spanish|итал|italian|турец|türk|португ|portug|хинди|hindi"


def split_name(text):
    """«VideoHUB ~ 1080p» -> (имя, качество, точно ли). Тильдой сервер помечает качество, которое он только предполагает."""
    text = re.sub(r"<[^>]+>", "", text or "")
    found = re.match(r"^(.*?)\s+([-~])\s+(\S.*)$", text or "")
    return (found[1], found[3], found[2] == "-") if found else (text or "?", "", True)


def height(text):
    """Качество числом: по нему сравниваем."""
    text = str(text or "").upper()
    found = re.search(r"(2160|1440|1080|720|576|540|480|360|240)", text)
    if found:
        return int(found[1])
    return next((n for word, n in (("4K", 2160), ("UHD", 2160), ("QHD", 1440), ("2K", 1440), ("FHD", 1080), ("FULLHD", 1080), ("HD", 720), ("SD", 480)) if word in text), 0)


def quality_text(n):
    return "4K" if n >= 2160 else f"{n}p" if n else ""


def voice_kind(text):
    """Что за озвучка, по подписи источника."""
    text = (text or "").lower()
    for kind, words in (("other", FOREIGN), ("uk", r"укр|\bukr"), ("dub", r"дубл|\bdub"), ("few", r"одногол|двухгол|авторск|любительск|\b[ad]vo\b"), ("many", r"многогол|професс|закадр|\bmvo\b|lostfilm|кубик|hdrezka|rezka|newstudio|jaskier|tvshows|alexfilm|anilib"),
                        ("orig", r"оригин|original|\beng\b|english")):
        if re.search(words, text):
            return kind
    return ""


class Variant:
    """Один способ посмотреть: источник, озвучка и качество."""

    def __init__(self, source, voice, quality="", sure=True, note="", row=None, node=None, url=""):
        name, guess, known = split_name(source.get("name") or source.get("balanser"))
        self.source, self.name, self.voice, self.note = source, re.sub(r"\s*\((?:%s)[^)]*\)" % FOREIGN, "", name, flags=re.I), voice, note
        self.height = height(quality) or height(guess)
        self.sure = sure and bool(height(quality)) or known and bool(height(guess))
        self.row, self.node, self.url, self.broken = row, node, url, False
        whole = f"{voice} {note}"
        self.kind = "other" if re.search(FOREIGN, name.lower()) else voice_kind(whole)
        self.mine = bool(re.search(OWN.get(base.language, OWN["en"]), whole.lower())) and self.kind != "other"
        self.poor = bool(re.search(r"экранк|camrip|\bcam\b|\bts\b|телесин", whole.lower()))
        self.score, self.plain = 0, row_name(row, {}) if row else ""
        self.torrent, self.size, self.seeds, self.marks = is_torrent(source), 0, None, []
        if self.torrent:
            self.size, self.seeds, self.marks = swarm(note)
            self.mine = self.mine and self.kind != "orig"

    def weigh(self, limit, screen, past, last, first=""):
        """Насколько вариант хорош: понятная озвучка важнее лишних точек на экране, а рекламная копия из зала - в самый конец."""
        shown = min(self.height, limit or 9999)
        sharp = min(shown, 1080) / 100 + (3 if shown >= 2160 and screen > 1200 else 1 if shown > 1080 else 0)
        slavic = base.language in ("ru", "uk")
        voice = {"dub": 6, "many": 5, "few": 2.5, "uk": 3, "orig": 1, "other": -14, "": 3.5}[self.kind] if slavic else 3
        link = self.url or (self.row or {}).get("url")
        self.was = bool(past and past.source == self.source.get("balanser") and (past.voice in (self.voice, self.plain) if not self.torrent else past.url.endswith("#" + btih(link))))
        self.score = sharp + voice + (4 if self.mine else 0) - (14 if self.poor else 0) - (40 if self.broken else 0) + (.6 if last == self.source.get("balanser") else 0)
        if first and first == self.source.get("balanser") and self.kind != "other" and not self.poor and not self.broken:
            self.score += 30  # этот источник человек просил предлагать первым
        if self.torrent:  # раздаче важны раздающие; при прочих равных онлайн лучше: он начинается сразу
            self.score += -1.5 + (0 if self.seeds is None else -9 if not self.seeds else -4 if self.seeds < 5 else min(self.seeds, 200) / 100) - (1.5 if self.size > 45 << 30 else 0)
        return self


class Scout:
    """Узнаёт, где можно посмотреть фильм. Один на страницу фильма и окно выбора, чтобы не спрашивать сервер дважды.
    Сначала смотрит недалеко: какие источники ответили, какие есть раздачи и что в самых многообещающих. Остальное - когда открыли окно выбора."""
    TOP, KEEP = 3, 600
    known = {}

    @classmethod
    def of(cls, app, server, film, item):
        key = (server.id, film["id"], item["id"])
        old = cls.known.get(key)
        if old and time.monotonic() - old.born < cls.KEEP and not getattr(old, "problem", ""):
            return old
        for k in [k for k, v in cls.known.items() if time.monotonic() - v.born > cls.KEEP and not v.watchers]:
            del cls.known[k]
        cls.known[key] = new = cls(app, server, film, item)
        return new

    def __init__(self, app, server, film, item):
        self.app, self.server, self.film, self.item = app, server, film, item
        self.born, self.token, self.deep, self.running, self.over, self.problem = time.monotonic(), 0, False, False, False, ""
        self.found, self.seen, self.asked, self.answered, self.variants, self.unclear = [], [], set(), set(), [], []
        self.checked, self.total, self.waiting, self.pool, self.watchers = 0, 0, 0, None, []

    def join(self, call, deep=False):
        """call() - что-то стало известно."""
        self.watchers.append(call)
        self.deep = self.deep or deep
        if not self.over and not self.running:
            self._begin()
        elif self.deep:
            self._spread()

    def leave(self, call):
        if call in self.watchers:
            self.watchers.remove(call)
        if not self.watchers:  # никому не нужно: недоспрошенное спросим в другой раз
            self.token += 1
            self.running, self.waiting, self.deep = False, 0, False
            self.asked = set(self.answered)
            if self.pool:
                self.pool.shutdown(wait=False, cancel_futures=True)
                self.pool = None

    def _tell(self):
        for call in list(self.watchers):
            call()

    def _begin(self):
        self.running, self.problem, token = True, "", self.token

        def tell(rows, done, total):
            GLib.idle_add(self._sources, token, rows, done, total, priority=GLib.PRIORITY_DEFAULT)

        def end(problem=""):
            if token == self.token:
                self.running, self.over, self.problem = False, True, str(problem)
                self._spread()
                self._tell()
        ask(self.app, lambda: self.server.sources(self.server.link(self.film), tell, lambda: token != self.token), lambda _r: end(), end)

    def _sources(self, token, rows, done, total):
        if token == self.token:
            if not self.app.settings["lampac_torrents"]:
                rows = [r for r in rows if not is_torrent(r)]
            rows = [r for r in rows if not hidden(self.app, r.get("balanser"))]
            self.found, self.checked, self.total = rows, done, total
            self._spread()
            self._tell()
        return False

    def _spread(self):
        """Кого спросить сейчас. Раздачи - сразу: это один поиск на сервере. Онлайн-источники - лучшие по подписи, а в окне выбора все."""
        fresh = [r for r in self.found if r.get("balanser") not in self.asked]
        if not self.deep:
            net = [r for r in self.found if not is_torrent(r)]
            guess = lambda r: (r.get("balanser") == self.app.settings["lampac_first"], not re.search(FOREIGN, (r.get("name") or "").lower()), min(height(split_name(r.get("name"))[1]), 2160))
            best = sorted(net, key=guess, reverse=True)[:self.TOP] if self.over else []
            opened = [r for r in net if r.get("balanser") in self.answered and any(v.source.get("balanser") == r.get("balanser") for v in self.variants)]
            fresh = [r for r in fresh if is_torrent(r) or r in best and len(opened) < self.TOP]
        for r in fresh:
            self.asked.add(r.get("balanser"))
            self.look(r)

    def look(self, source, url="", replace=None):
        """Заглянуть в источник. Четыре за раз, чтобы не мучить сервер."""
        self.waiting += 1
        token = self.token
        if not self.pool:
            self.pool = ThreadPoolExecutor(4)

        def work():
            try:
                node = dig(self.server, url or source["url"], self.item, "", None if url else self.film)
            except Exception as error:  # источник не ответил или ответил непонятно: остальным это не мешает
                node = Node("", note=str(error) if isinstance(error, NetError) else type(error).__name__)
            GLib.idle_add(done, node, priority=GLib.PRIORITY_DEFAULT)

        def done(node):
            if token != self.token:
                return False
            self.waiting -= 1
            self.answered.add(source.get("balanser"))
            if replace:
                self.unclear = [u for u in self.unclear if u[0] is not replace]
            self._take(source, node)
            self._tell()
            return False
        self.pool.submit(work)

    def _take(self, source, node):
        out = []
        if node.kind == "similar" and is_torrent(source):  # раздачи сезона: файлы внутри узнаем, когда выберут
            for r in node.rows[:80]:
                name = str(r.get("title") or r.get("name") or "").strip()
                note = str(r.get("details") or "")
                out.append(Variant(source, name, (re.search(r"\d{3,4}p", note) or [""])[0], True, note, url=r.get("url") or ""))
        elif node.kind == "similar":
            self.unclear.append((source, node.rows[:12]))
        elif not fits(node, self.item):
            return
        elif node.kind == "episode":
            row = next(r for r in node.rows if (r.get("e") or 0) == self.item.episode)
            for v in node.voices[:60]:
                on = v.get("active")
                out.append(Variant(source, v.get("name") or "", row_quality(row) or node.quality if on else node.quality, bool(on), row.get("details") or "" if on else "",
                                   node=node if on else None, url=v.get("url") or ""))
            if not any(v.node for v in out):
                out.append(Variant(source, "", row_quality(row) or node.quality, True, row.get("details") or "", node=node))
        else:
            seen = set()
            for r in node.rows[:80]:
                name = row_name(r, self.film)
                facts = (name, row_quality(r), re_note(r, name))
                if facts not in seen:
                    seen.add(facts)
                    out.append(Variant(source, "" if name == self.film.title else name, facts[1] or node.quality, True, facts[2], row=r, node=node))
        self.variants += out

    @property
    def busy(self):
        return not self.over or self.waiting > 0

    @property
    def torrents(self):
        """Умеет ли сервер торренты: такой источник есть в его списке, даже если этого фильма там не нашлось."""
        return any(is_torrent(r) for r in getattr(self.server, "all_sources", None) or self.found)

    def ranked(self, way=""):
        past = self.app.db.one("SELECT * FROM picks WHERE ref=?", self.film.ref)
        last = self.app.db.one("SELECT source FROM picks ORDER BY last DESC LIMIT 1")
        limit, big = self.app.settings["lampac_quality"], sight(self.app.window)
        rows = [v.weigh(limit, big, past, last.source if last else "", self.app.settings["lampac_first"]) for v in self.variants if not way or v.torrent == (way == "torrent")]
        return sorted(rows, key=lambda v: -v.score)


def sight(window):
    """Сколько точек по короткой стороне экрана: на обычном мониторе гнаться за 4K незачем."""
    try:
        m = window.get_display().get_monitor_at_surface(window.get_surface())
        return int(min(m.get_geometry().width, m.get_geometry().height) * m.get_scale())
    except AttributeError:
        return 1080


def torrent_talk(app, then):
    """Раздача могла остаться выбранной с прошлого раза: пока человек не согласился, она не включится."""
    if app.settings["torrent_ok"]:
        return then()
    from .torrents import ask as notice
    notice(app, app.window, lambda yes: yes and then())


picked = []  # кому сказать, что для фильма выбран источник


def launch(app, server, film, item, episodes, v, restart=False, ready=None, fail=None):
    """Включить вариант и запомнить его для этого фильма."""
    def begin(rows):
        link = v.url or (v.row or {}).get("url")
        mark = "#" + btih(link) if v.torrent and btih(link) else ""
        app.db.run("INSERT OR REPLACE INTO picks VALUES(?,?,?,?,?,?,?)", film.ref, v.source.get("balanser") or "", v.name, v.source["url"] + mark, v.voice or (film.title if v.row else ""), item.season or 0, time.time())
        if ready:
            ready()
        play_rows(app, server, film, item, rows, episodes, restart)
        for call in list(picked):
            call()

    def bad(error):
        v.broken = True
        app.toast(f"{v.name}: {error or _('Источник не ответил')}")
        if fail:
            fail()

    def go():
        if v.node and (v.row or v.node.kind == "episode"):
            return begin([v.row] if v.row else v.node.rows)
        app.toast(_("Торрент собирается, это до минуты…") if v.torrent else f"{_('Открываю')}: {v.name}…")
        ask(app, lambda: dig(server, v.url, item, "", None), lambda node: begin(node.rows) if fits(node, item) else bad(node.note or v.torrent and _("В этой раздаче нет нужной серии")), bad)
    torrent_talk(app, go) if v.torrent else go()


class Sources(Adw.Dialog):
    """«Откуда смотреть»: спрашивает все источники сервера, собирает озвучки и качество в один список и советует лучшее."""

    def __init__(self, app, server, film, item, episodes, restart, way=""):
        w = app.window
        super().__init__(title=_("Откуда смотреть"), content_width=w.fitted(980, True), content_height=w.fitted(760))
        self.app, self.server, self.film, self.item, self.episodes, self.restart = app, server, film, item, list(episodes), restart
        self.gone, self.scout, self.way = False, Scout.of(app, server, film, item), way
        self.quality, self.kind, self.timer, self.shown, self.marks = "", "", 0, MANY, ()
        from .network import Backdrop
        episode = item["type"] == "episode"
        back = Backdrop(app, 190)
        back.set_image(item.wide if episode and item.wide else film.back or film.wide or film.cover)
        self.sweep = Sweep()
        self.line = label(_("Спрашиваю источники…"), "mx-note", cut=True)
        sub = f"{_('Сезон')} {item.season}, {_('серия')} {item.episode}  ·  {item.title}" if episode else "  ·  ".join(x for x in (str(film.year or ""), ", ".join((film.genres or [])[:2])) if x)
        head = box(box(label(film.title, "mx-big", cut=True), label(sub, "mx-title", cut=True, visible=bool(sub)), self.line, vertical=True, spacing=3, hexpand=True, valign=Gtk.Align.END),
                   self.sweep, spacing=16, margin_start=28, margin_end=28, margin_bottom=16, margin_top=60, valign=Gtk.Align.END)
        self.sweep.set_valign(Gtk.Align.END)
        self.best = box(vertical=True)
        self.filters = box(vertical=True, spacing=8)
        self.list = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=1, homogeneous=True, column_spacing=10, row_spacing=10, css_classes=["mx-flow"])
        self.more = pill(_("Показать ещё"), self._more)
        self.more.set_halign(Gtk.Align.CENTER)
        self.ask_box = box(vertical=True, spacing=8)
        self.note = label("", "mx-soft", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER, margin_top=40, margin_bottom=40, visible=False)
        self.spin = Adw.Spinner(width_request=40, height_request=40, halign=Gtk.Align.CENTER, margin_top=50, margin_bottom=50)
        lower = box(self.spin, self.note, self.best, self.filters, self.list, self.more, self.ask_box, vertical=True, spacing=14, margin_start=24, margin_end=24, margin_bottom=26, margin_top=6)
        layers = Gtk.Overlay(child=back)
        page = box(head, lower, vertical=True, valign=Gtk.Align.START)
        layers.add_overlay(page)
        layers.set_measure_overlay(page, True)
        view = Adw.ToolbarView(content=scrolled(layers), extend_content_to_top_edge=True)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_child(view)
        self.connect("closed", lambda *_a: self._bye())

        self.scout.join(self._later, True)
        self._later()

    @property
    def variants(self):
        return self.scout.variants

    @property
    def unclear(self):
        return self.scout.unclear

    def _bye(self):
        self.gone = True
        self.scout.leave(self._later)
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    # ---- показ ------------------------------------------------------------------------
    def _later(self):
        """Ответы приходят пачками: перерисовываем не чаще трёх раз в секунду."""
        if not self.timer and not self.gone:
            self.timer = GLib.timeout_add(300, self._draw)

    def _busy(self):
        return self.scout.busy

    def _draw(self):
        self.timer = 0
        c = self.scout
        if self.way and c.over and not c.waiting and not any(v.torrent == (self.way == "torrent") for v in c.variants):
            self.way = ""  # этим путём ничего нет - показываем всё, что нашлось
        everything = c.ranked()
        rows = [v for v in everything if not self.way or v.torrent == (self.way == "torrent")]
        self.sweep.put(c.checked if not c.over else 1, c.total if not c.over else 1, len(rows))
        self.line.set_label(plural(len(rows), "вариант", "варианта", "вариантов") + "  ·  " + (_("ещё ищу…") if self._busy() else plural(len({v.name for v in rows}), "источник", "источника", "источников"))
                            if rows else _("Спрашиваю источники…") if self._busy() else "")
        self.spin.set_visible(not rows and self._busy())
        empty = not rows and not self._busy()
        self.note.set_visible(empty)
        if empty:
            self.note.set_label(c.problem or (_("Точного совпадения нет. Проверьте похожие названия ниже") if self.unclear else _("Ни один источник этого не нашёл")))
        self._draw_filters(rows, everything)
        good = [v for v in rows if (not self.quality or self._step(v) == self.quality) and (not self.kind or v.kind == self.kind)]
        self._draw_best(good, rows)
        clear(self.list)
        rest = good[1:]
        for v in rest[:self.shown]:
            self.list.append(Gtk.FlowBoxChild(child=self._card(v), focusable=False))
        self.list.set_visible(bool(rest))
        self.more.set_visible(len(rest) > self.shown)
        self._draw_unclear()
        return False

    @staticmethod
    def _step(v):
        return "4k" if v.height >= 2160 else "fhd" if v.height >= 1080 else "hd" if v.height >= 720 else "sd" if v.height else "none"

    def _draw_filters(self, rows, everything):
        steps = [k for k in ("4k", "fhd", "hd", "sd") if any(self._step(v) == k for v in rows)]
        kinds = [k for k in KINDS if k and any(v.kind == k for v in rows)]
        ways = [k for k in ("net", "torrent") if any(v.torrent == (k == "torrent") for v in everything)]
        if (steps, kinds, ways) == self.marks:
            return
        self.marks = (steps, kinds, ways)
        clear(self.filters)
        names = {"4k": "4K", "fhd": "1080p", "hd": "720p", "sd": _("Ниже 720p")}
        for name, options, now in (("way", [("", _("Онлайн и торренты"))] + [(k, {"net": _("Онлайн через Lampac"), "torrent": _("Торрент")}[k]) for k in ways], self.way), ("quality", [("", _("Любое качество"))] + [(k, names[k]) for k in steps], self.quality), ("kind", [("", _("Любая озвучка"))] + [(k, _(KINDS[k])) for k in kinds], self.kind)):
            if len(options) > 2:
                self.filters.append(wide_chips(options, now, lambda v, name=name: self._filter(name, v)))
        self.filters.set_visible(self.filters.get_first_child() is not None)

    def _filter(self, name, value):
        if getattr(self, name) != value:
            setattr(self, name, value)
            if name == "way":
                self.quality = self.kind = ""
                self.marks = ()
            self.shown = MANY
            self._later()

    def _badge(self, v, big=False):
        text = quality_text(v.height)
        mark = label(text if v.sure else f"≈{text}" if text else "?", "mx-quality", f"mx-q-{self._step(v)}", *(["big"] if big else []), xalign=.5, valign=Gtk.Align.CENTER)
        mark.set_tooltip_text(_("Качество известно точно") if v.sure and text else _("Источник назвал качество примерно") if text else _("Источник не сказал, какое качество"))
        return mark

    def _words(self, v):
        return v.voice or _("Озвучка не указана"), " · ".join(x for x in (_("Торрент") if v.torrent else v.name, facts_of(v) if v.torrent else v.note, _("запись из кинозала") if v.poor else "", _("не открылся") if v.broken else "") if x)

    def _draw_best(self, good, rows):
        clear(self.best)
        if not good:
            if rows:
                self.best.append(label(_("С такими условиями ничего нет"), "mx-soft", xalign=.5, margin_top=20, margin_bottom=20))
            return
        v = good[0]
        title, note = self._words(v)
        why = _("Как в прошлый раз") if v.was else _("Советуем: лучшее из найденного") if not self._busy() else _("Пока лучшее из найденного")
        go = pill(_("Смотреть"), lambda: self._play(v), "suggested-action", icon="media-playback-start-symbolic")
        go.set_valign(Gtk.Align.CENTER)
        narrow = self.app.window.narrow
        line = box(self._badge(v, True), box(label(why, "mx-why", cut=True), label(title, "mx-h2", wrap=True, lines=2, cut=True), label(note, "mx-note", cut=True), vertical=True, spacing=3, hexpand=True, valign=Gtk.Align.CENTER),
                   None if narrow else go, spacing=18)
        self.best.append(box(line, go if narrow else None, vertical=True, spacing=14, classes=["mx-best"]))

    def _card(self, v):
        title, note = self._words(v)
        row = box(self._badge(v), box(label(title, "mx-title", cut=True), label(note, "mx-note", cut=True), vertical=True, spacing=2, hexpand=True, valign=Gtk.Align.CENTER),
                  label(_("прошлый раз"), "mx-tag", valign=Gtk.Align.CENTER, visible=v.was), Gtk.Image(icon_name="media-playback-start-symbolic", css_classes=["dim-label"]), spacing=14)
        button = Gtk.Button(child=row, css_classes=["flat", "mx-variant"], tooltip_text=f"{title}\n{note}")
        button.connect("clicked", lambda *_a: self._play(v))
        return button

    def _draw_unclear(self):
        """Источник нашёл похожие названия: какое из них наше, решает человек."""
        clear(self.ask_box)
        if not self.unclear or self._busy() or self.way == "torrent":
            return
        self.ask_box.append(label(_("Похожие названия"), "mx-title", margin_top=10))
        self.ask_box.append(label(_("Эти источники не уверены, что нашли именно ваш фильм. Щёлкните по верному"), "mx-note", wrap=True))
        for source, rows in self.unclear[:6]:
            chips = Adw.WrapBox(child_spacing=6, line_spacing=6)
            for r in rows:
                b = Gtk.Button(label=" · ".join(str(x) for x in (r.get("title") or r.get("name") or "?", r.get("year") or "") if x), css_classes=["mx-chip"], tooltip_text=re.sub(r"<[^>]+>", " ", str(r.get("details") or "")) or None)
                b.connect("clicked", lambda b, s=source, r=r: (b.set_sensitive(False), self.scout.look(s, r["url"], s)))
                chips.append(b)
            self.ask_box.append(box(label(split_name(source.get("name") or source.get("balanser"))[0], "mx-note"), chips, vertical=True, spacing=5))

    def _more(self):
        self.shown += MANY
        self._later()

    # ---- включить ------------------------------------------------------------------------
    def _play(self, v):
        self.best.set_sensitive(False)
        self.list.set_sensitive(False)

        def back():
            if not self.gone:
                self.best.set_sensitive(True)
                self.list.set_sensitive(True)
                self._later()
        if v.torrent and not self.app.settings["torrent_ok"]:
            back()
        launch(self.app, self.server, self.film, self.item, self.episodes, v, self.restart, self.close, back)


def facts_of(v, seeds=True):
    """Раздача в двух словах: размер, раздающие, что с картинкой."""
    return " · ".join(x for x in (size_text(v.size), plural(v.seeds, "раздаёт", "раздают", "раздают") if seeds and v.seeds is not None else "", *v.marks) if x)


def re_note(row, name):
    words = " · ".join(re.sub(r"<[^>]+>", " ", str(x)).strip() for x in (row.get("voice_name"), row.get("details")) if x)
    return "" if words == name else words
