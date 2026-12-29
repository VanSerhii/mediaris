"""«Предложи что-нибудь на вечер»: понимает просьбу, подбирает по вкусам и объясняет, почему именно это. Всё считается на этом компьютере."""
import json
import random
import re
import time
from dataclasses import dataclass, field

from gi.repository import Adw, GLib, Gtk

from . import find, taste
from .art import Cover
from .base import _, fold, hhmm, span
from .servers import Item
from .ui import box, clear, icon_button, label, pill, scrolled

ASK = re.compile(r"предлож|посовет|порекоменд|подбер|подскаж|что (?:бы |мне |нам |сегодня |вечером )*(?:посмотреть|глянуть|включить)|чего бы|не знаю,? что|на вечер|"
                 r"порадь|запропон|порекоменд|підбер|що (?:б |би |мені |нам |сьогодні )*(?:подивит|глянут)|на вечір|"
                 r"suggest|recommend|what (?:should|to|can|shall)[\w ]*watch|for tonight|"
                 r"empfiehl|empfehl|vorschlag|schlag[\w ]*vor|was (?:soll|kann)[\w ]*(?:schauen|sehen|gucken)|heute abend|"
                 r"recomi[eé]nd|sugi[eè]r|qu[eé] (?:puedo |podemos )?ver|esta noche|recommande|propose|conseille|que regarder|ce soir|"
                 r"consiglia|suggerisc|cosa (?:posso |possiamo )?(?:guardare|vedere)|stasera|zaproponuj|pole[cć]|doradź|co (?:mam |mog[eę] )?obejrze|na wiecz[oó]r|"
                 r"recomend|suger|sugir|o que (?:assistir|ver)|hoje [aà] noite|[oö]ner|tavsiye|ne izle")
VAGUE = re.compile(r"что-?(?:то|нибудь)|чего-?нибудь|щось|що-?небудь|something|etwas|\balgo\b|quelque chose|qualcosa|co[sś]\b|alguma coisa|bir [sş]ey")  # само по себе это может быть и название фильма
SEE = re.compile(r"посмотреть|глянуть|подивит|глянут|\bwatch|sehen|schauen|\bver\b|regarder|guardare|vedere|obejrze|assistir|izle")
SHOW = re.compile(r"сериал|серіал|series|\bshow|serie|serial|dizi")
FILM = re.compile(r"фильм|фільм|\bкино\b|\bкіно\b|movie|film\b|pel[ií]cul|filme\b")
SONG = re.compile(r"послушать|музык|песн|послухат|музик|пісн|listen|music|song|h[oö]ren|musik|escuchar|m[uú]sica|[eé]couter|musique|ascoltare|musica|pos[lł]ucha|muzyk|ouvir|m[uü]zik|dinle")
HERE = re.compile(r"у меня|из моего|\bдома\b|на (?:моем |домашн\w+ )?сервер|на диске|без интернет|у мене|вдома|i have|at home|my (?:server|library)|zu hause|en casa|chez moi|a casa|w domu|em casa|evde")
LIVE = re.compile(r"по тв\b|по телевиз|на телевиз|по телику|on tv|im fernsehen|en la tele|[aà] la t[eé]l[eé]|in tv|w telewizji|na tv|televizyonda")
SHORT = re.compile(r"коротк|недолг|недлинн|быстреньк|short|quick|kurz|corto|corta|court|breve|kr[oó]tk|curto|k[iı]sa")
KIDS = re.compile(r"детск|детям|детей|детьми|ребен|всей сем|с сем|дитяч|дітям|дітей|дітьми|дитин|родин|\bkids|children|whole family|kinder|dzieci|ni[nñ]os|enfants|bambini|crian[cç]as|[cç]ocuk")
FRESH = re.compile(r"новое|новинк|нового|новый|свежее|свежий|недавн|новеньк|нове\b|нового|свіж|\bnew|recent|neue|nuevo|nouveau|nuov[oi]|nowe|novo|yeni")
OLD = re.compile(r"стар(?:ое|ый|ого|еньк)|классик|класик|classic|klassik|cl[aá]sic|classique|classico|klasyk|klasik")
MOODS = {"comedy": r"весел|смешн|легк|позитив|поржать|посмеят|смішн|\bfunny|\blight|lustig|śmieszn|divertid|dr[oô]le|divertente|engra[cç]ad|komik", "horror": r"страшн|жутк|моторош|scary|gruselig|straszn|miedo|\bpeur|paura|medo\b|korkun",
         "drama": r"грустн|душевн|трогательн|зворушл|сумн|\bsad\b|traurig|triste", "thriller": r"напряж|захватыв|держит в|напруж|tense|spannend|trzymaj"}


@dataclass
class Wish:
    """Что человек попросил."""
    asked: bool = False
    keys: list = field(default_factory=list)
    kind: str = ""        # movie, show или всё равно
    minutes: int = 0      # не длиннее
    here: bool = False
    live: bool = False
    kids: bool = False
    fresh: bool = False
    old: bool = False
    music: bool = False
    no: list = field(default_factory=list)  # чего не хочется
    since: int = 0
    until: int = 0
    land: str = ""        # страна, ключ из lampac.COUNTRIES
    near: str = ""        # похоже на этот фильм
    who: str = ""         # с этим артистом или этого режиссёра

    @property
    def plain(self):
        return not (self.no or self.since or self.until or self.land or self.near or self.who or self.keys or self.kind or self.minutes or self.here or self.live or self.kids or self.fresh or self.old)


def minutes_in(low):
    if re.search(r"полтора час|півтори год|hour and a half", low):
        return 100
    found = re.search(r"(\d{2,3})\s*(?:мин|хв|min)", low)
    if found:
        return int(found[1]) + 5
    if re.search(r"(?:до|меньше|короче|длиннее|дольше|не больше|under|unter|менше)\s*(?:двух|2|two|zwei|двох)\s*(?:час|год|hour|stund)", low):
        return 122
    if re.search(r"\b(?:на|за|до) час\b|\b(?:на|до) годину|an hour|eine stunde", low):
        return 65
    return 105 if SHORT.search(low) else 0


NOT = re.compile(r"(?:\bбез|\bтолько не|\bкроме|\bне надо|\bне хочу|\bкрім|\bтільки не|\bwithout|\bnot?\b|\bexcept|\bohne|\bkein\w*|\bbez|\bsin|\bsans|\bsenza|\bsem|\bnie)\s+((?:\S+\s*){1,3})")
LANDS = {"RU": r"русск|российск|отечествен|російськ|\brussian|russisch|rosyjsk|\brus[oa]s?\b|\brusse", "UA": r"украинск|українськ|ukrain|ucrani|ucrain", "SU": r"советск|радянськ|soviet|sowjet|radzieck|sovi[eé]ti", "PL": r"польск|польськ|polish|polnisch|polsk|polac|polonais",
         "US": r"американ|голливуд|\bamerican|amerikan|ameryka|americain|hollywood", "GB": r"британск|английск|англійськ|british|britisch|brytyjsk|britanic|britannique|\binglese", "FR": r"французск|французьк|\bfrench|franz[oö]s|francusk|frances|francais", "DE": r"немецк|німецьк|\bgerman\b|deutsche|niemieck|aleman|allemand|tedesc",
         "IT": r"итальянск|італійськ|\bitalian|italien|wlosk", "ES": r"испанск|іспанськ|\bspanish|spanisch|hiszpansk|espanol|espagnol|spagnol", "TR": r"турецк|турецьк|\bturkish|turkisch|tureck|\bturc|\bturk", "KR": r"корейск|корейськ|дорам|korean|koreanisch|koreansk|corean|coreen",
         "IN": r"индийск|індійськ|болливуд|\bindian|indisch|indyjsk|bollywood", "KZ": r"казахск|казахськ|kazakh", "GE": r"грузинск|грузинськ|georgian", "NORTH": r"скандинавск|скандинавськ|шведск|датск|норвежск|scandinav|skandinav|escandinav"}
TENS = {"пятидесятых": 50, "шестидесятых": 60, "семидесятых": 70, "восьмидесятых": 80, "девяностых": 90, "дев'яностих": 90, "вісімдесятих": 80, "сімдесятих": 70, "нулевых": 0, "нульових": 0, "десятых": 10, "sixties": 60, "seventies": 70, "eighties": 80, "nineties": 90}


def years_in(low):
    """«девяностых», «80-х», «после 2015», «2023 года» -> с какого и по какой год."""
    now = time.localtime().tm_year
    for word, ten in TENS.items():
        if word in low.split():
            first = (2000 if ten < 30 else 1900) + ten
            return first, first + 9
    found = re.search(r"\b(19|20)?(\d0)(?:-?х|-?е|-?ті|-?s|-?er|'s)\b|\blat (\d0)\b|\ba[nñ]os (\d0)\b|\banos (\d0)\b|\banni (\d0)\b|\bann[eé]es (\d0)\b", low)
    if found:
        ten = int(next(x for x in found.groups()[1:] if x))
        first = (int(found[1]) * 100 if found[1] else 2000 if ten < 30 else 1900) + ten
        return first, first + 9
    found = re.search(r"((?:19|20)\d\d)", low)
    if not found or int(found[1]) > now:
        return 0, 0
    year = int(found[1])
    if re.search(r"после|новее|\bс 20|\bс 19|після|after|since|nach|\bseit|\bpo \d|despues|desde|apres|depuis|dopo|dal|depois", low):
        return year, 0
    if re.search(r"\bдо\b|старше|раньше|before|\bvor\b|przed|antes|avant|prima", low):
        return 0, year
    return year, year


WHO = re.compile(r"(?:с участием|с актером|с актрисой|за участю|где играет|де грає|with|starring|mit|z udzialem|con|avec|com)\s+(.{3,40})$|(?:фильм\w*|фільм\w*|кино|комеди\w+|боевик\w*|films?|movies?|сериал\w*)\s+(?:с|со|з|із|режиссера|от|by|von)\s+(.{3,40})$")
COMPANY = re.compile(r"дет|друз|жен|муж|девуш|парн|семь|подруг|мам|пап|ребен|хорош|высок|юмор|оценк|рейтинг|конц|субтитр|happy|good|high|friend|kids|famil|wife|\bmy\b|kinder|freund|dzie|amig|ami|hijos|bambin|amic|девушк|перевод")


def parse(text):
    """Просьба своими словами -> Wish. asked=False - это обычный поиск по названию."""
    low = fold(re.sub(r"[«»„“”\"().,!?;:]+", " ", text or ""))
    low = re.sub(r"\s+", " ", low).strip()
    whole, banned = low, []
    for m in NOT.finditer(low):
        for k, r in taste.FOUND.items():
            if k not in banned and any(r.search(x) for x in m[1].split()):
                banned.append(k)
        for word in m[1].split():
            if banned and any(r.search(word) for r in taste.FOUND.values()):
                low = low.replace(word, " ", 1)
    near = re.search(r"(?:похож\w+ на|вроде|наподобие|в духе|схож\w+ на|типу|на кшталт|similar to|something like|(?:movies?|films?|shows?) like|[aä]hnlich wie|podobn\w+ do|parecid\w+ a|comme|simile a|parecido com)\s+(.{2,60})$", low)
    if near:
        low = low[:near.start()] + " "
    who = WHO.search(low)
    who = (who[1] or who[2] or "").strip() if who else ""
    who = "" if COMPANY.search(who) or any(r.search(who) for r in taste.FOUND.values()) else who
    w = Wish(keys=[k for k, r in taste.FOUND.items() if r.search(low)])
    w.no, w.near, w.who = banned, re.sub(r"^(?:фильм|сериал|movie|film|фільм|серіал|the movie)\s+", "", near[1]).strip() if near else "", who
    w.since, w.until = years_in(low)
    w.land = next((k for k, r in LANDS.items() if re.search(r, low)), "")
    w.keys += [k for k, r in MOODS.items() if k not in w.keys and re.search(r, low)]
    w.kind = "show" if SHOW.search(low) else "movie" if FILM.search(low) else ""
    w.minutes, w.here, w.live, w.kids = minutes_in(low), bool(HERE.search(low)), bool(LIVE.search(low)), bool(KIDS.search(low))
    w.fresh, w.old, w.music = bool(FRESH.search(low)), bool(OLD.search(low)), bool(SONG.search(low))
    w.asked = bool(ASK.search(low)) or bool(VAGUE.search(low)) and (not w.plain or bool(SEE.search(low)))
    if not w.asked and w.keys and len(low.split()) <= 4:  # «хочу посмотреть детектив», «покажи комедию»
        rest = low
        for r in (*taste.FOUND.values(), *(re.compile(x) for x in MOODS.values()), SHOW, FILM):
            rest = " ".join(x for x in rest.split() if not r.search(x))
        w.asked = not re.sub(r"\b(?:хочу|хочется|посмотреть|смотреть|покажи|включи|найди|мне|давай|хороший|хорошую|хорошее|хочу|подивитися|покажи|show|me|i|want|to|watch|a|an|good|find)\b", "", rest).strip() and \
            bool(re.search(r"хочу|хочется|посмотреть|подивит|want|watch|покажи|show me|давай|хорош|good", low))
    if near or who and (w.kind or w.asked):
        w.asked = True
    if not w.asked and not w.plain and (w.kind or w.keys) and re.match(r"(?:хочу|хочется|давай|покажи|включи|найди|поищи|предложи|нужен|нужна|хочеться|увімкни|знайди|find|show|play|i want|give me|zeig|ich will|pokaz|quiero|je veux|voglio|quero)", whole):
        w.asked = bool(w.no or w.since or w.until or w.land or w.who or re.search(r"посмотреть|подивит|watch|какой-?нибудь|какую-?нибудь|какое-?нибудь|\bsome\b", whole))
    return w


@dataclass
class Pick:
    title: str
    year: int = 0
    kind: str = "movie"
    rating: float = 0
    minutes: int = 0
    keys: list = field(default_factory=list)
    cover: str = ""
    place: str = ""
    own: bool = False
    why: str = ""
    tmdb: str = ""
    about: str = ""
    item: object = None
    play: object = None
    open: object = None
    bonus: float = 0
    score: float = 0
    live: bool = False
    land: str = ""


# ---- из чего выбирать --------------------------------------------------------------------------
def from_item(server, i, own=True, bonus=0.0):
    return Pick(i.title or "", i.year or 0, i["type"], i.rating or 0, round((i.duration or 0) / 60), taste.keys(i), i.cover or i.wide or "", server.title, own, tmdb=str(i.tmdb or (str(i["id"])[1:] if server.kind == "lampac" else "")),
                about=i.summary or "", item=i, bonus=bonus)


def at_hand(app, wish):
    """То, что видно сразу, из базы: диск, список «Буду смотреть», телевидение сегодня."""
    db, w, out = app.db, app.window, []
    for r in db.all("SELECT * FROM videos WHERE watched=0 AND (duration>1200 OR show<>'') GROUP BY coalesce(nullif(show,''), path) ORDER BY added DESC LIMIT 200"):
        known = db.one("SELECT keys FROM taste WHERE ref=?", "file:" + fold(r.show or r.title))
        left = (r.duration or 0) - (r.position or 0)
        begun = (r.position or 0) > 300 and left > 120
        out.append(Pick(r.show or r.title, r.year or 0, "show" if r.show else "movie", 0, round((left if begun else r.duration or 0) / 60), json.loads(known["keys"]) if known else [], r.thumb or "", _("Этот компьютер"), True,
                        play=lambda r=r: w.play_video(r), bonus=.35 if begun else 0, why=_("Вы не досмотрели") if begun else ""))
    if app.settings["net_on"]:
        for r in db.all("SELECT * FROM remote WHERE position>300 AND watched=0 AND last>? ORDER BY last DESC LIMIT 12", time.time() - 60 * 86400):
            i, server = Item(json.loads(r.item)), app.hub.get(r.server)
            if server and i["type"] in ("movie", "episode") and (r.duration or 0) - r.position > 300:
                p = from_item(server, i, server.kind != "lampac", .35)
                p.title, p.kind = (i.show, "show") if i["type"] == "episode" else (i.title, "movie")
                p.minutes, p.why = round(((r.duration or 0) - r.position) / 60), _("Вы не досмотрели")
                out.append(p)
        for r in db.all("SELECT * FROM later ORDER BY added DESC LIMIT 40"):
            server = app.hub.get(r.server)
            if server and not (r.ahead or "").strip(",") or server and r.fresh:
                p = from_item(server, Item(json.loads(r.item)), server.kind != "lampac", .3)
                p.why = _("Из вашего списка «Буду смотреть»")
                out.append(p)
    now = time.time()
    if not wish.here:
        movie = re.compile(r"кино|фильм|фільм|movie|film|cinema|pel[ií]cul|cine")
        for r in db.all("""SELECT e.title, e.start, e.stop, e.cat, e.descr, c.id cid, c.name cname, c.logo clogo FROM epg e JOIN channels c ON c.epg=e.ch AND c.kind='live'
                           WHERE e.start>? AND e.start<? AND e.stop-e.start>=4200 GROUP BY e.title ORDER BY e.start LIMIT 400""", now - 300, now + 7 * 3600):
            low = fold((r.cat or "") + " " + r.title + " " + (r.descr or "")[:160])
            found = [k for k, rx in taste.FOUND.items() if rx.search(low)]
            if movie.search(low) or found and not re.search(r"новост|спорт|news|sport", low):
                out.append(Pick(re.sub(r"^\s*(?:х/ф|т/с|м/ф|фильм|кино)\s*[:.]?\s*", "", r.title, flags=re.I).strip("«» \""), 0, "movie", 0, round((r.stop - r.start) / 60), found, r.clogo or "", r.cname, False, live=True, about=r.descr or "",
                                why=f"{_('Сегодня по ТВ')}: {hhmm(r.start)}, {r.cname}", bonus=.6 if wish.live else -.05,
                                play=(lambda r=r: w.play_channels([app.db.channel(r.cid)], 0)) if r.start <= now + 60 else (lambda r=r: w.programme_dialog(app.db.channel(r.cid), r))))
    return out


def from_afar(app, wish, liked):
    """Серверы: дома - непросмотренное, у Lampac - лучшее в нужных жанрах. В стороне от окна."""
    from .lampac import GENRES
    out = []
    for server in list(app.hub.servers):
        if server.state != "on" or wish.live:
            continue
        try:
            if server.kind in ("plex", "jellyfin", "emby"):
                for lib in server.libs or server.libraries():
                    if lib.get("content") in ("movies", "shows") and (not wish.kind or lib["content"] == wish.kind + "s"):
                        for sort in ("rating", "added"):
                            for i in server.browse(lib, 0, 200, sort, fresh=True)[0]:
                                if i["type"] in ("movie", "show") and not i.watched:
                                    out.append(from_item(server, i, True, .3))
            elif server.kind == "lampac" and not wish.here:
                if wish.near or wish.who:
                    out += close_to(server, wish)
                    continue
                if wish.land or wish.since or wish.until or wish.no:
                    for kind in ([wish.kind] if wish.kind else ["movie", "show"]):
                        for i in server.seek(kind, wish.keys, wish.no, wish.since, wish.until, wish.land):
                            p = from_item(server, i, False)
                            p.land = wish.land
                            out.append(p)
                    continue
                keys = [k for k in (wish.keys or liked[:3]) if k in GENRES] or (["family"] if wish.kids else [])
                for kind in ([wish.kind] if wish.kind else ["movie", "show"]):
                    for key in keys[:3] or [""]:
                        if key and not GENRES[key][2 if kind == "show" else 1]:
                            continue
                        if key:
                            rows = server.browse(server.item(id="genre:" + key, type="library", shows=kind == "show"), random.choice((0, 20, 40)) if not wish.fresh else 0, 40, "added" if wish.fresh else random.choice(("popular", "rating")))[0]
                        else:
                            rows = server.browse(server.item(id="cartoons" if wish.kids or "cartoon" in wish.keys else kind + "s", type="library"), random.choice((0, 20, 40)), 40, "added" if wish.fresh else "popular")[0]
                        out += [from_item(server, i, False) for i in rows if i.cover]
        except Exception as error:  # один сервер молчит - остальные всё равно ответят
            print("advise:", server.kind, type(error).__name__, error)
    return out


def close_to(server, wish):
    """Похожие на названный фильм или работы названного человека."""
    from .mind import nominative
    if wish.near:
        found = [i for i in server.search(wish.near) if i["type"] in ("movie", "show")]
        rows = server.details(found[0]).similar or [] if found else []
        wish.near = found[0].title if found else wish.near
        return [from_item(server, i, False, .8 - n * .04) for n, i in enumerate(rows)]
    for name in nominative(wish.who):
        found = [p for p in server.tmdb("search/person", query=name).get("results") or [] if p.get("popularity", 0) > .5]
        if found:
            wish.who = found[0].get("name") or name
            rows = [r for r in server.person(found[0]["id"])["works"] if r["kind_"] != "talk" and r["cover"]]
            return [from_item(server, i, False, .8 - n * .02) for n, i in enumerate(rows[:40])]
    return []


def shown(app):
    """Что уже советовали за последние дни: повторяться не надо."""
    return {k: t for k, t in app.settings["advised"].items() if t > time.time() - 4 * 86400}


def rank(picks, wish, tastes, known, recent, count=6, spice=.16):
    """Сортирует и разбавляет. Главное: просьба важнее вкусов, вкусы важнее оценок, своё важнее чужого."""
    now, best = time.localtime().tm_year, {}
    for p in picks:
        if not p.title:
            continue
        if wish.kind and p.kind != wish.kind and not (p.live and wish.kind == "movie"):
            continue
        if wish.here and not p.own or wish.live and not p.live:
            continue
        if wish.minutes and p.kind == "movie" and (p.minutes or 999 if p.own or p.live else p.minutes) > wish.minutes:
            continue
        hit = [k for k in wish.keys if k in p.keys]
        if wish.keys and not hit:
            continue
        if any(tastes.get(k, 0) < 0 for k in p.keys) and not hit:
            continue
        if wish.no and set(wish.no) & set(p.keys):
            continue
        if (wish.since or wish.until) and (not p.year or p.year < wish.since or wish.until and p.year > wish.until):
            continue
        if wish.land and p.land != wish.land:
            continue
        if wish.kids and (not {"cartoon", "family"} & set(p.keys) or {"horror", "thriller", "crime", "war"} & set(p.keys)):
            continue
        if wish.fresh and p.year and p.year < now - 2 or wish.old and (not p.year or p.year > now - 20):
            continue
        if p.why != _("Вы не досмотрели") and any(k == p.kind and (tmdb and tmdb == p.tmdb or find.same({"title": p.title, "year": p.year}, t, y)) for k, t, y, tmdb, _r in known):
            continue
        love = sorted((tastes.get(k, 0) for k in p.keys), reverse=True)[:3]
        near = sum(love) / (len(love) ** .5 * 1.3) if love else 0
        p.score = min(1.2, near) + (min(10, p.rating) - 6) * .13 * bool(p.rating) + p.bonus + (.25 if len(hit) > 1 else 0) + random.random() * spice - (.5 if recent.get(f"{p.kind}:{fold(p.title)}") else 0)
        if not p.why:
            liked = [k for k in p.keys if tastes.get(k, 0) > .35]
            liked.sort(key=lambda k: -tastes[k])
            p.why = f"{_('Вы любите')}: {taste.names()[liked[0]].lower()}" if liked else ""
        name = (p.kind, find.bare(p.title))
        old = best.get(name)
        if not old or (p.own, p.score) > (old.own, old.score):
            if old and old.why and old.bonus > p.bonus:
                p.why, p.bonus = old.why, old.bonus
            best[name] = p
    rows = sorted(best.values(), key=lambda p: -p.score)
    out, live, same = [], 0, {}
    for p in rows:  # не больше двух передач и не всё из одного жанра
        first = next(iter(p.keys), "")
        if p.live and live >= (count if wish.live else 1) or not wish.keys and first and same.get(first, 0) >= 3:
            continue
        live += p.live
        same[first] = same.get(first, 0) + 1
        out.append(p)
        if len(out) >= count:
            break
    return out


def answer(picks, wish, tastes, count):
    """Ответ словами: одинаковый на экране и вслух."""
    if not picks:
        return _("Подходящего не нашлось. Попросите иначе или отметьте любимые жанры.")
    top, words = picks[0], []
    if top.why == _("Вы не досмотрели"):
        words.append(f"{_('Вы не досмотрели')} «{top.title}».")
    else:
        liked = [k for k in sorted(tastes, key=lambda k: -tastes[k]) if tastes[k] > .45][:2]
        if wish.plain and liked and set(liked) & set(top.keys):
            words.append(f"{_('Вы часто смотрите')}: {', '.join(taste.names()[k].lower() for k in liked)}.")
        elif wish.plain and count < 3 and not liked:
            words.append(_("Ваших вкусов пока не знаю, поэтому выбираю по оценкам зрителей."))
        if wish.near:
            words.append(f"{_('Похоже на')} «{wish.near}».")
        elif wish.who:
            words.append(f"{wish.who}.")
        words.append(f"{_('Советую')} «{top.title}».")
    if top.live:
        words.append(f"{_('Это сегодня по ТВ, канал')} {top.place}.")
    elif top.own:
        words.append(f"{_('Уже есть у вас')}: {top.place}.")
    others = [p.title for p in picks[1:3]]
    if others:
        words.append(f"{_('Ещё подойдут')} " + f" {_('и')} ".join(f"«{t}»" for t in others) + ".")
    return " ".join(" ".join(words).split())


# ---- окно ----------------------------------------------------------------------------------------
class Advice(Adw.Dialog):
    """Один главный совет крупно, рядом ещё пять, сверху ответ словами, снизу - почему так."""
    __gtype_name__ = "MxAdvice"

    def __init__(self, app, text="", spoken=False):
        w = app.window
        super().__init__(title=_("Что посмотреть"), content_width=w.fitted(980, True), content_height=w.fitted(760))
        self.app, self.spoken, self.token, self.pool, self.picks, self.at = app, spoken, 0, [], [], 0
        self.wish = parse(text)
        self.narrow = w.narrow
        self.told = label("", "mx-advicetold", wrap=True, hexpand=True, xalign=0)
        self.speaker = icon_button("audio-speakers-symbolic", _("Прочитать вслух"), self._voice, ["circular"], visible=False)
        self.main, self.more, self.why = box(vertical=True), box(vertical=True), box(vertical=True)
        self.chips = Adw.WrapBox(child_spacing=8, line_spacing=8)
        edge = 16 if self.narrow else 26
        body = box(box(self.told, self.speaker, spacing=12), self.chips, self.main, self.more, self.why, vertical=True, spacing=18, margin_start=edge, margin_end=edge, margin_top=6, margin_bottom=26)
        view = Adw.ToolbarView(content=scrolled(body))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.connect("closed", lambda *_a: self._gone())
        app.voice.watchers.append(self._talk)
        self.draw_chips()
        self.think()

    def _gone(self):
        self.token += 1
        if self._talk in self.app.voice.watchers:
            self.app.voice.watchers.remove(self._talk)
        self.app.voice.stop()

    # ---- просьба ------------------------------------------------------------------
    def draw_chips(self):
        clear(self.chips)
        w = self.wish
        likes = [k for k, v in sorted(taste.profile(self.app)[0].items(), key=lambda x: -x[1]) if v > 0][:4]
        rows = [(_("Фильм"), w.kind == "movie", lambda: setattr(w, "kind", "" if w.kind == "movie" else "movie")), (_("Сериал"), w.kind == "show", lambda: setattr(w, "kind", "" if w.kind == "show" else "show")),
                (_("Недолго"), bool(w.minutes), lambda: setattr(w, "minutes", 0 if w.minutes else 105)), (_("Только своё"), w.here, lambda: setattr(w, "here", not w.here)), (_("С детьми"), w.kids, lambda: setattr(w, "kids", not w.kids)),
                (_("Новое"), w.fresh, lambda: setattr(w, "fresh", not w.fresh))]
        for k in dict.fromkeys([*w.keys, *likes, "comedy", "detective", "scifi"][:7]):
            rows.append((taste.names()[k], k in w.keys, lambda k=k: w.keys.remove(k) if k in w.keys else w.keys.append(k)))
        for title, on, change in rows:
            b = Gtk.ToggleButton(label=title, active=on, css_classes=["mx-chip"])
            b.connect("toggled", lambda _b, change=change: (change(), self.draw_chips(), self.think()))
            self.chips.append(b)

    # ---- подбор -----------------------------------------------------------------------
    def think(self):
        app, wish = self.app, self.wish
        self.token += 1
        token = self.token
        app.voice.stop()
        self.told.set_label(_("Подбираю…"))
        self.speaker.set_visible(False)
        clear(self.main)
        clear(self.more)
        clear(self.why)
        self.main.append(Adw.Spinner(width_request=48, height_request=48, margin_top=70, margin_bottom=70, halign=Gtk.Align.CENTER))

        def ready():
            if token != self.token:
                return
            tastes, self.count = taste.profile(app)
            liked = [k for k, v in sorted(tastes.items(), key=lambda x: -x[1]) if v > .3]
            near = at_hand(app, wish)
            app.background(lambda: from_afar(app, wish, liked), lambda far: token == self.token and self.show_picks(near + far, tastes))
        if app.settings["taste_on"] and time.time() - getattr(app, "learned", 0) > 1800:  # свежее из истории: то, что досмотрели час назад, уже не советуем
            app.learned = time.time()
            taste.learn(app, ready)
        else:
            ready()

    def show_picks(self, pool, tastes):
        self.pool, self.tastes, self.at = pool, tastes, 0
        self.picks = rank(pool, self.wish, tastes, taste.seen(self.app), shown(self.app))
        text = answer(self.picks, self.wish, tastes, self.count)
        self.told.set_label(text)
        self.draw_main()
        self.draw_why()
        from . import say
        self.speaker.set_visible(say.possible() and say.ready())
        if self.app.voice.wanted(self.spoken):
            self.app.voice.say(text)
        elif self.spoken and self.app.settings["voice_answer"] != "off" and say.possible() and not say.ready():
            self.offer_voice()
        self.spoken = False

    def offer_voice(self):
        from .voice import get_voice
        self.why.append(box(label(_("Программа может отвечать вслух. Голос скачивается один раз и работает на вашем компьютере."), "mx-note", wrap=True, hexpand=True), pill(_("Скачать голос"), lambda: get_voice(self.app, self, lambda: self.app.voice.say(self.told.get_label())), icon="audio-speakers-symbolic"), spacing=12, classes=["mx-tip"]))

    def _voice(self):
        self.app.voice.stop() if self.app.voice.talking else self.app.voice.say(self.told.get_label())

    def _talk(self):
        self.speaker.set_icon_name("media-playback-stop-symbolic" if self.app.voice.talking else "audio-speakers-symbolic")

    # ---- рисунок -------------------------------------------------------------------------
    def _facts(self, p):
        return " · ".join(x for x in (_("Сериал") if p.kind == "show" else "", str(p.year or ""), f"★ {p.rating:.1f}" if p.rating else "", span(p.minutes * 60) if p.minutes and p.kind == "movie" else "", ", ".join(taste.names()[k].lower() for k in p.keys[:2])) if x)

    def go(self, p, watch):
        app, w = self.app, self.app.window
        self.close()
        advised = shown(app)
        advised[f"{p.kind}:{fold(p.title)}"] = time.time()
        app.settings.put("advised", advised)
        if p.item is None:
            return p.play()
        from .network import open_item, start
        if watch and p.kind == "movie":
            return start(app, p.item)
        w.go("net")
        open_item(app, p.item)

    def draw_main(self):
        clear(self.main)
        clear(self.more)
        if not self.picks:
            self.main.append(box(pill(_("Мои вкусы"), lambda: TasteDialog(self.app, self.think).present(self), "suggested-action", icon="starred-symbolic"), halign=Gtk.Align.CENTER, margin_top=30, margin_bottom=30))
            return
        p = self.picks[self.at]
        logo = p.live
        cover = Cover(self.app.images, size=150 if self.narrow else 218, ratio=1 if logo else 2 / 3, radius=16, icon="mx-tv-symbolic" if p.live else "mx-film-symbolic", contain=logo)
        cover.show_image(p.cover, p.title)
        cover.set_valign(Gtk.Align.START)
        cover.set_halign(Gtk.Align.START)
        words = box(label(p.title, "mx-advicetitle", wrap=True, lines=3, cut=True, xalign=0), label(self._facts(p), "mx-filmfact", wrap=True, xalign=0), vertical=True, spacing=9, hexpand=True, valign=Gtk.Align.CENTER)
        if p.why:
            words.append(box(Gtk.Image(icon_name="starred-symbolic", pixel_size=15), label(p.why, wrap=True, xalign=0), spacing=8, classes=["mx-advicewhy"], halign=Gtk.Align.START))
        if p.about:
            words.append(label(p.about, "mx-filmtext", wrap=True, lines=4, cut=True, xalign=0))
        if p.place and not p.live:
            words.append(label(f"{_('Уже есть у вас') if p.own else _('Где')}: {p.place}", "mx-ownedhead" if p.own else "mx-note", xalign=0, wrap=True))
        row = Adw.WrapBox(child_spacing=10, line_spacing=8, margin_top=4)
        row.append(pill(_("Смотреть") if not p.live else _("Открыть"), lambda: self.go(p, True), "suggested-action", "mx-main", icon="media-playback-start-symbolic"))
        if p.item is not None and p.kind == "movie":
            row.append(pill(_("Подробнее"), lambda: self.go(p, False), icon="dialog-information-symbolic"))
        row.append(pill(_("Другое"), self.again, icon="view-refresh-symbolic"))
        row.append(icon_button("action-unavailable-symbolic", _("Не предлагать это"), lambda: self.refuse(p), ["circular", "mx-round"]))
        words.append(row)
        self.main.append(box(cover, words, vertical=self.narrow, spacing=16 if self.narrow else 26, classes=["mx-advice"]))
        rest = [(i, x) for i, x in enumerate(self.picks) if i != self.at]
        if rest:
            line = Adw.WrapBox(child_spacing=14, line_spacing=14)
            for i, x in rest:
                small = Cover(self.app.images, size=118, ratio=1 if x.live else 2 / 3, radius=12, icon="mx-tv-symbolic" if x.live else "mx-film-symbolic", contain=x.live)
                small.show_image(x.cover, x.title)
                name = label(x.title, "mx-title", cut=True, xalign=0)
                note = label(x.place if x.own or x.live else self._facts(x), "mx-note", cut=True, xalign=0)
                card = Gtk.Button(child=box(small, name, note, vertical=True, spacing=4), css_classes=["flat", "mx-advicecard"], tooltip_text=f"{x.title}\n{x.why or self._facts(x)}", width_request=134)
                card.connect("clicked", lambda _b, i=i: (setattr(self, "at", i), self.draw_main()))
                name.set_max_width_chars(11)
                note.set_max_width_chars(11)
                line.append(card)
            self.more.append(box(label(_("Ещё варианты"), "mx-h2", xalign=0), line, vertical=True, spacing=10))

    def draw_why(self):
        clear(self.why)
        good = [(k, v) for k, v in sorted(self.tastes.items(), key=lambda x: -x[1]) if v > .05][:5]
        text = f"{_('Посчитано по просмотренному')}: {self.count}. {_('Ваши вкусы не покидают этот компьютер.')}" if self.count else _("Смотрите фильмы или отметьте любимые жанры, и советы станут точнее.")
        head = box(box(label(_("Ваши вкусы"), "mx-h2", xalign=0), label(text, "mx-note", wrap=True, xalign=0), vertical=True, spacing=2, hexpand=True), pill(_("Изменить"), lambda: TasteDialog(self.app, self.think).present(self)), spacing=12)
        self.why.append(head)
        for k, v in good:
            bar = Gtk.ProgressBar(fraction=max(.03, min(1, v)), hexpand=True, valign=Gtk.Align.CENTER, css_classes=["mx-tastebar"])
            name = label(taste.names()[k], xalign=0)
            name.set_size_request(120 if self.narrow else 170, -1)
            self.why.append(box(name, bar, spacing=12))

    def again(self):
        """Другой набор: показанное помечаем и считаем заново из уже собранного."""
        advised = shown(self.app)
        for p in self.picks:
            advised[f"{p.kind}:{fold(p.title)}"] = time.time()
        self.app.settings.put("advised", advised)
        self.app.voice.stop()
        for p in self.pool:
            if p.why.startswith(_("Вы любите")):
                p.why = ""
        self.show_picks(self.pool, self.tastes)

    def refuse(self, p):
        taste.refuse(self.app, p.title, p.year, p.tmdb, p.kind)
        self.pool = [x for x in self.pool if not (x.kind == p.kind and find.bare(x.title) == find.bare(p.title))]
        self.app.toast(f"{_('Больше не предложу')}: {p.title}")
        self.show_picks(self.pool, self.tastes)


class TasteDialog(Adw.Dialog):
    """Любимые и нелюбимые жанры: щелчок - нравится, ещё щелчок - не предлагать, ещё - всё равно."""
    __gtype_name__ = "MxTaste"

    def __init__(self, app, after=None):
        super().__init__(title=_("Мои вкусы"), content_width=app.window.fitted(600, True))
        self.app, self.after, self.dirty = app, after, False
        self.grid = Adw.WrapBox(child_spacing=10, line_spacing=10)
        learn = Adw.SwitchRow(title=_("Учиться на том, что я смотрю"), subtitle=_("Жанры просмотренного считаются на этом компьютере и никуда не отправляются"), active=app.settings["taste_on"])
        learn.connect("notify::active", lambda r, _p: (app.settings.put("taste_on", r.get_active()), r.get_active() or app.db.run("DELETE FROM taste WHERE ref NOT LIKE 'no:%'"), setattr(self, "dirty", True)))
        clean = Adw.ButtonRow(title=_("Забыть мои вкусы"), start_icon_name="user-trash-symbolic")
        clean.add_css_class("destructive-action")  # свои классы строки не затираем
        clean.connect("activated", lambda *_a: (taste.forget(app), setattr(self, "dirty", True), self.draw(), app.toast(_("Вкусы забыты"))))
        rows = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        rows.append(learn)
        rows.append(clean)
        body = box(label(_("Щёлкните по жанру: нравится. Ещё раз: не предлагать. Ещё раз: всё равно."), "mx-step", wrap=True, xalign=0), self.grid, rows, vertical=True, spacing=18, margin_start=20, margin_end=20, margin_top=4, margin_bottom=22)
        view = Adw.ToolbarView(content=scrolled(body, propagate_natural_height=True))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.connect("closed", lambda *_a: self.dirty and self.after and self.after())
        self.draw()

    def draw(self):
        s = self.app.settings
        clear(self.grid)
        for k, title in taste.names().items():
            state = "like" if k in s["taste_like"] else "ban" if k in s["taste_ban"] else ""
            b = Gtk.Button(child=box(Gtk.Image(icon_name={"like": "starred-symbolic", "ban": "action-unavailable-symbolic", "": "list-add-symbolic"}[state], pixel_size=15), label(title), spacing=8),
                           css_classes=["mx-chip", "mx-taste" + state])
            b.connect("clicked", lambda _b, k=k, state=state: self.turn(k, state))
            self.grid.append(b)

    def turn(self, k, state):
        s = self.app.settings
        s.put("taste_like", [x for x in s["taste_like"] if x != k] + ([k] if not state else []))
        s.put("taste_ban", [x for x in s["taste_ban"] if x != k] + ([k] if state == "like" else []))
        self.dirty = True
        self.draw()


def start_background(app):
    """Вкусы обновляются сами: через минуту после запуска и дальше раз в шесть часов."""
    def go():
        if app.settings["taste_on"]:
            app.learned = time.time()
            taste.learn(app)
        return False
    GLib.timeout_add_seconds(60, go)
    GLib.timeout_add_seconds(6 * 3600, lambda: go() or True)
