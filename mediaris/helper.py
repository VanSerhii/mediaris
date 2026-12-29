"""Помощник: выполняет понятое в mind.py и отвечает словами. Окно разговора - в assist.py."""
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import advise, mind, radio, taste
from .base import _, fold, hhmm, span

GOOD = .9  # с такого сходства названий сомнений нет


@dataclass
class Reply:
    text: str = ""
    rows: list = field(default_factory=list)   # (значок, картинка, заголовок, подпись, действие, пропорции)
    act: object = None      # что сделать сразу
    close: bool = False     # разговор окончен, окно не нужно
    hints: list = field(default_factory=list)
    source: str = ""        # кто ответил, если не сама программа


@dataclass
class Found:
    rank: int
    score: float
    place: str
    title: str
    go: object
    icon: str = "mx-film-symbolic"
    image: str = ""
    note: str = ""
    item: object = None


class Helper:
    """Один на программу: помнит, о чём речь, поэтому «другое», «второй» и «а кто там играет?» понятны."""

    trouble = ""  # что помешало искать

    def __init__(self, app):
        self.app = app
        self.name, self.last, self.film, self.rows, self.picks, self.pool, self.wish, self.token, self.tastes, self.count = "", "", None, [], [], [], None, 0, {}, 0

    # ---- вход --------------------------------------------------------------------------
    def understands(self, text):
        return mind.understand(text, self.last) is not None

    def ask(self, text, done, spoken=False):
        """done(Reply) - один раз, в главном потоке."""
        self.token += 1
        token = self.token
        act = mind.understand(text, self.last)
        self.name = act.name if act else ""
        give = lambda r: token == self.token and done(r)
        if not act:
            return self._else(text, give, spoken)
        call = getattr(self, "do_" + act.name, None)
        reply = call(act, give) if call else None
        if reply is not None:
            give(reply)

    def _else(self, text, give, spoken):
        """Не команда: спросить большую модель, если её подключили, иначе искать."""
        from . import brain
        if brain.on(self.app) and len(text.split()) > 2:
            facts = self.facts()  # база живёт в главном потоке
            return self.app.background(lambda: brain.think(self.app.settings, text, facts), lambda r: self._brain(r, text, give))
        self._search(mind.tidy(text), "", give)

    def _brain(self, r, text, give):
        """Модель либо назвала команду - её разбираем теми же правилами, - либо ответила сама."""
        act = mind.understand(r.get("command") or "", self.last) if r.get("command") else None
        if act and hasattr(self, "do_" + act.name):
            reply = getattr(self, "do_" + act.name)(act, give)
            return give(reply) if reply is not None else None
        if r.get("answer"):
            return give(Reply(r["answer"], source=_("Ответила языковая модель: она может ошибаться")))
        self._search(mind.tidy(text), "", give)

    def facts(self):
        w, m = self.app.window, self.app.player.current
        likes = [taste.names()[k] for k, v in sorted(taste.profile(self.app)[0].items(), key=lambda x: -x[1])[:4] if v > .2]
        return {"now": " - ".join(x for x in w.names() if x) if m else "", "likes": likes, "film": self.film.title if self.film else ""}

    # ---- простые ответы -------------------------------------------------------------------
    def do_hush(self, _a, _g):
        self.app.voice.stop()
        self.last = ""
        return Reply(close=True)

    def do_thanks(self, *_a):
        return Reply(_("Пожалуйста!"), close=True)

    def do_hello(self, *_a):
        return Reply(_("Здравствуйте! Что включить или подобрать?"), hints=hints())

    def do_help(self, *_a):
        return Reply(_("Включаю фильмы, каналы, радио и музыку по названию, советую, что посмотреть, рассказываю о фильме, управляю плеером. Просто скажите своими словами."), hints=hints())

    def do_time(self, *_a):
        return Reply(f"{_('Сейчас')} {time.strftime('%H:%M')}.")

    def do_date(self, *_a):
        import datetime
        from .base import long_date
        months = [_("января"), _("февраля"), _("марта"), _("апреля"), _("мая"), _("июня"), _("июля"), _("августа"), _("сентября"), _("октября"), _("ноября"), _("декабря")]
        week = [_("понедельник"), _("вторник"), _("среда"), _("четверг"), _("пятница"), _("суббота"), _("воскресенье")]
        return Reply(long_date(datetime.date.today(), months, week) + ".")

    # ---- плеер ----------------------------------------------------------------------------------
    def _player(self, live=True):
        m = self.app.player.current
        return m if m and (live or not m.live) else None

    def _nothing(self):
        return Reply(_("Сейчас ничего не играет."), hints=hints())

    def _do(self, text, act, live=True):
        return Reply(text, act=act, close=True) if self._player(live) else self._nothing()

    def do_pause(self, *_a):
        return self._do(_("Пауза."), self.app.player.pause)

    def do_resume(self, a, give):
        p = self.app.player
        return Reply(act=p.resume, close=True) if p.current else self.do_go_on(a, give)

    def do_next(self, *_a):
        return self._do("", self.app.player.next)

    def do_prev(self, *_a):
        return self._do("", self.app.player.previous)

    def do_next_channel(self, *_a):
        return self._do("", lambda: self.app.window.switch_channel(1))

    def do_prev_channel(self, *_a):
        return self._do("", lambda: self.app.window.switch_channel(-1))

    def do_louder(self, *_a):
        return self._volume(self.app.settings["volume"] + 15)

    def do_quieter(self, *_a):
        return self._volume(self.app.settings["volume"] - 15)

    def do_volume(self, a, _g):
        return Reply(f"{_('Громкость')} {self.app.settings['volume']:.0f} %") if a.n is None else self._volume(a.n)

    def _volume(self, value):
        p, value = self.app.player, max(0, min(150, value))
        if p.current and p.untouched:
            return Reply(_("Громкость меняйте на ресивере: звук идёт на него без изменений"))
        return Reply(f"{_('Громкость')} {value:.0f} %", act=lambda: (p.set_volume(value), self.app.window.say_volume()), close=True)

    def do_mute(self, *_a):
        return Reply(act=lambda: self.app.player.set_mute(True), close=True)

    def do_unmute(self, *_a):
        return Reply(act=lambda: self.app.player.set_mute(False), close=True)

    def do_seek(self, a, _g):
        return self._do("", lambda: self.app.player.skip(a.n or 30))

    def do_seek_back(self, a, _g):
        return self._do("", lambda: self.app.player.skip(-(a.n or 30)))

    def do_skip_intro(self, *_a):
        stage = self.app.window.stage
        return Reply(act=lambda: stage.leap.emit("clicked"), close=True) if stage.leap.get_visible() else self._do("", lambda: self.app.player.skip(85), False)

    def do_restart(self, *_a):
        w = self.app.window
        return self._do(_("Включаю с начала."), lambda: w.watch_from_start() if self.app.player.current.live else self.app.player.seek(0))

    def do_faster(self, *_a):
        p = self.app.player
        return self._do("", lambda: self.app.pods.speed(p.speed + .25) if self.app.pods.now else self.app.window._speed(.25), False)

    def do_slower(self, *_a):
        return self._do("", lambda: self.app.pods.speed(self.app.player.speed - .25) if self.app.pods.now else self.app.window._speed(-.25), False)

    def do_speed(self, a, _g):
        return self._do("", lambda: self.app.player.set_speed(a.n if a.n and a.n <= 4 else 1), False)

    def do_full(self, *_a):
        w = self.app.window
        return self._do("", lambda: (w.expand(), w.is_fullscreen() or w.toggle_fullscreen()))

    def do_small(self, *_a):
        w = self.app.window
        return Reply(act=lambda: w.toggle_fullscreen() if w.is_fullscreen() else w.collapse(), close=True)

    def do_close(self, *_a):
        return self._do("", self.app.window.close_media)

    def do_back(self, *_a):
        w = self.app.window
        return Reply(act=lambda: w.collapse() if w.stage_full or w.now_open else w.navs[w.stack.get_visible_child_name()].pop(), close=True)

    def do_subs(self, *_a):
        p = self.app.player
        rows = p.tracks("sub")
        if not p.current or not rows:
            return Reply(_("Субтитров нет") + ".") if p.current else self._nothing()
        return Reply(_("Включаю субтитры."), act=lambda: p.set_track("sub", next((t["id"] for t in rows if not t.get("selected")), rows[0]["id"])), close=True)

    def do_subs_off(self, *_a):
        return self._do(_("Субтитры выключены."), lambda: self.app.player.set_track("sub", 0))

    def do_audio(self, *_a):
        from .stage import track_name
        p = self.app.player
        rows = p.tracks("audio")
        if len(rows) < 2:
            return Reply(_("Другой звуковой дорожки здесь нет.")) if p.current else self._nothing()
        at = next((i for i, t in enumerate(rows) if t.get("selected")), 0)
        new = (at + 1) % len(rows)
        return Reply(track_name(rows[new], new + 1), act=lambda: p.set_track("audio", rows[new]["id"]), close=True)

    def do_halt(self, *_a):
        return self._do(_("Остановлюсь, когда это закончится."), lambda: setattr(self.app.player, "halt", True))

    # ---- подкасты ------------------------------------------------------------------------------
    def do_bookmark(self, *_a):
        return Reply(_("Закладка поставлена."), act=self.app.pods.mark, close=True) if self.app.pods.now else Reply(_("Закладки ставятся в подкастах, а сейчас подкаст не играет."))

    def do_chapter(self, *_a):
        p = self.app.player
        after = next((c for c in p.chapters if c.get("time", 0) > p.time + 1), None)
        return Reply(f"{after.get('title') or _('Следующая глава')}.", act=lambda: p.seek(after["time"]), close=True) if p.current and after else Reply(_("Дальше глав нет."))

    def do_pod_new(self, *_a):
        from . import podcasts
        from .podpage import left_text
        rows = podcasts.fresh(self.app.db, 6)
        if not rows:
            return Reply(_("Новых выпусков нет") + ".")
        pods = self.app.pods
        self.rows = [Found(3, 1, r.pod_title, r.title, lambda r=r: pods.play_from(r), "mx-podcast-symbolic", r.image or r.pod_image, f"{r.pod_title} · {left_text(r)}") for r in rows]
        self.last = "list"
        return Reply(f"{_('Новое в подкастах')}: {'; '.join(r.pod_title + ' - ' + r.title for r in rows[:2])}.", [self._row(f) for f in self.rows])

    def do_pod_find(self, a, _g):
        w = self.app.window

        def go():
            w.go("podcasts", True)
            w.pages["podcasts"].search.set_text(a.text) if a.text else w.pages["podcasts"].show_mode("find")
        return Reply(f"{_('Ищу подкасты')}: {a.text}." if a.text else _("Вот что сейчас слушают."), act=go, close=True)

    def _podcast(self, text, give):
        """Свой подкаст, иначе из каталога: включаем недослушанное или свежий выпуск."""
        from . import podcasts
        app, db = self.app, self.app.db
        if not text:
            rows = podcasts.going(db, 1) or podcasts.fresh(db, 1)
            return give(Reply(f"{_('Включаю')}: {rows[0].title}. {rows[0].pod_title}.", act=lambda: app.pods.play_from(rows[0]), close=True) if rows else Reply(_("Подписок пока нет") + ".", act=lambda: app.window.go("podcasts")))
        pods = db.all("SELECT * FROM pods WHERE title!='' AND sub<5 ORDER BY sub DESC")
        at = mind.closest(text, [p.title for p in pods], .8)

        def start(ident, title):
            r = db.one(podcasts.JOIN + "WHERE e.pod=? AND e.done=0 AND e.kind!='trailer' ORDER BY e.position>30 DESC, CASE WHEN e.position>30 THEN e.last ELSE e.date*(1-2*p.serial) END DESC LIMIT 1", ident)
            give(Reply(f"{_('Включаю')}: {title}. {r.title}.", act=lambda: app.pods.play_from(r), close=True) if r else Reply(f"{_('Не нашёл')}: {text}."))
        if at is not None:
            return start(pods[at].id, pods[at].title)
        settings = app.settings

        def found(result):
            rows, wrong = result
            i = mind.closest(text, [r["title"] for r in rows], .6) if rows else None
            if i is None:
                return give(Reply(f"{_('Не нашёл')}: {text}." + (f" {wrong[0]}." if wrong else "")))
            ident = podcasts.add(db, rows[i]["feed"], rows[i]["image"], rows[i]["apple"])
            app.pods.refresh(ident, lambda error: give(Reply(f"{rows[i]['title']}: {error}")) if error else start(ident, rows[i]["title"]))
        app.background(lambda: safe(lambda: podcasts.search(text, settings), ([], [])), found)

    def _open_book(self, ident):
        from . import books
        row = books.spot(self.app.db, ident)
        if row:
            self.app.pods.open_book(row.id)

    def _book(self, text):
        """Аудиокнига по названию или автору; без названия - та, которую слушали последней."""
        from . import books
        from .bookpage import left_words
        rows = books.listing(self.app.db)
        if not rows:
            return Reply(_("Аудиокниг пока нет. Добавьте папку в разделе «Аудиокниги»."), act=lambda: self.app.window.go("books"))
        if not text:
            b = next((r for r in rows if not r.finished), rows[0])
        else:
            at = mind.closest(text, [r.title for r in rows], .72)
            at = mind.closest(text, [r.author or "" for r in rows], .8) if at is None else at
            if at is None:
                at = next((i for i, r in enumerate(rows) if any(w in r.search.split() for f in forms(text) for w in f.split() if len(w) > 4)), None)
            if at is None:
                return Reply(f"{_('Не нашёл')}: {text}.")
            b = rows[at]
        return Reply(f"{_('Включаю')}: {b.title}, {left_words(b)}.", act=lambda: self._open_book(b.id), close=True)

    def do_book_left(self, _a, _g):
        from . import books
        from .bookpage import forecast, left_words
        now = self.app.player.current
        ident = now.extra.get("book") if now else 0
        b = books.one(self.app.db, ident) if ident else next(iter(books.listing(self.app.db, "", "last", "now", 1)), None)
        if not b:
            return Reply(_("Начатых книг нет."))
        plan = forecast(self.app.db, b, b.speed or self.app.settings["book_speed"])
        return Reply(f"{b.title}: {left_words(b)}." + (f" {plan}." if plan else ""))

    def do_sleep(self, a, _g):
        if not a.n:
            return Reply(_("Через сколько остановить? Например: через полчаса."))
        return Reply(f"{_('Остановлю через')} {span(a.n)}.", act=lambda: setattr(self.app.window, "sleep_at", time.time() + a.n), close=True)

    def do_nosleep(self, *_a):
        return Reply(_("Таймер сна выключен."), act=lambda: setattr(self.app.window, "sleep_at", 0), close=True)

    def do_love(self, *_a):
        w = self.app.window
        if w.loved() is None:
            return self.do_later(None, None) if self._screen() else self._nothing()
        return Reply(_("Уже в любимых.")) if w.loved() else Reply(_("Добавляю в любимые."), act=w.love, close=True)

    # ---- разделы ------------------------------------------------------------------------------------
    def do_open(self, a, _g):
        w = self.app.window
        if a.text == "lampa":
            from . import base
            return Reply(act=self.app.show_client, close=True) if base.lampa() else Reply(_("Такого раздела нет."))
        if not w.nav[a.text].get_visible():
            return Reply(_("Этот раздел сейчас выключен в настройках."))
        return Reply(act=lambda: w.go(a.text), close=True)

    def do_settings(self, *_a):
        return Reply(act=self.app.window.show_settings, close=True)

    def do_guide(self, *_a):
        return Reply(act=self.app.window.show_help, close=True)

    # ---- что сейчас -----------------------------------------------------------------------------------
    def do_playing(self, *_a):
        w, m = self.app.window, self._player()
        if not m:
            return self._nothing()
        title, under = w.names()
        words = [f"{title}." if not under else f"{title}: {under}."]
        if m.kind == "channel" and w.programme_next:
            words.append(f"{_('Потом')}, {hhmm(w.programme_next.start)}: {w.programme_next.title}.")
        self.last = "film" if not m.live else ""
        return Reply(" ".join(words))

    def do_now_who(self, *_a):
        w, m = self.app.window, self._player()
        if not m:
            return self._nothing()
        if m.kind == "station" and not self.app.player.stream_title:
            return Reply(_("Станция не сообщает название песни."))
        title, under = w.names()
        return Reply(f"{title}." if m.kind == "station" else f"{under}: {title}.")

    def do_left(self, *_a):
        w, p = self.app.window, self.app.player
        if not p.current:
            return self._nothing()
        end = w.programme.stop - time.time() if p.current.kind == "channel" and w.programme else p.duration - p.time if p.duration and not p.current.live else 0
        if end <= 0:
            return Reply(_("Это прямой эфир, конца у него нет."))
        return Reply(f"{_('Осталось')} {span(end)}, {_('до')} {hhmm(time.time() + end)}.")

    # ---- телевидение ------------------------------------------------------------------------------------
    def _channel(self, name, n=None):
        """Канал по имени на слух, иначе по номеру."""
        rows = self.app.db.channels("live")
        at = None
        for form in forms(name):
            at = mind.closest(form, [r.name for r in rows], .78)
            if at is not None:
                break
        if at is None and n:
            at = next((i for i, r in enumerate(rows) if r.num == n), n - 1 if 0 < n <= len(rows) else None)
        return (rows, at) if at is not None else (rows, None)

    def do_on_air(self, a, _g):
        rows, at = self._channel(a.text, mind.number(a.text))
        if at is None:
            return Reply(f"{_('Не нашёл такой канал')}: {a.text}.")
        ch, now = rows[at], time.time()
        t = time.localtime(now)
        evening = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 19, 0, 0, 0, 0, -1))
        start = max(now, evening) if a.kind else now
        list_ = self.app.db.programme(ch.epg, start, start + 5 * 3600)[:6]
        play = lambda: self.app.window.play_channels(rows, at)
        if not list_:
            return Reply(f"{ch.name}: {_('программы передач нет')}.", [("mx-tv-symbolic", ch.logo, ch.name, _("Включить"), play, 1.5)])
        words = f"{ch.name}. {hhmm(list_[0].start)}: {list_[0].title}." + (f" {_('Потом')}, {hhmm(list_[1].start)}: {list_[1].title}." if len(list_) > 1 else "")
        return Reply(words, [("mx-tv-symbolic", ch.logo, x.title, f"{hhmm(x.start)} – {hhmm(x.stop)}", play if x.start <= now else (lambda x=x: self.app.window.programme_dialog(ch, x)), 1.5) for x in list_])

    def _shows(self, text, days=7, limit=8):
        db = self.app.db
        db.con.create_function("fold", 1, fold, deterministic=True)
        now = time.time()
        for form in forms(text):
            stem = "%" + (form[:-1] if len(form) > 5 else form) + "%"
            rows = db.all("""SELECT e.*, c.id cid, c.name cname, c.logo clogo FROM epg e JOIN channels c ON c.epg=e.ch AND c.kind='live'
                WHERE e.stop>? AND e.start<? AND fold(e.title) LIKE ? GROUP BY e.ch, e.start ORDER BY e.start LIMIT ?""", now, now + days * 86400, stem, limit)
            if rows:
                return rows
        return []

    def do_remind_when(self, a, _g):
        from .dialogs import day_name
        db, w = self.app.db, self.app.window
        rows = self._shows(a.text)
        if not rows:
            return Reply(f"{_('В программе передач на неделю этого нет')}: {a.text}.")
        r = rows[0]
        when = _("идёт сейчас") if r.start <= time.time() else f"{day_name(r.start).lower()}, {hhmm(r.start)}"
        return Reply(f"{r.title}: {when}, {r.cname}.", [("mx-guide-symbolic", x.clogo, x.title, f"{x.cname} · {day_name(x.start)}, {hhmm(x.start)}",
                                                             (lambda x=x: w.play_channels([db.channel(x.cid)], 0)) if x.start <= time.time() else (lambda x=x: w.programme_dialog(db.channel(x.cid), x)), 1.5) for x in rows])

    def do_record(self, a, _g):
        app, w, m = self.app, self.app.window, self._player()
        if a.text:
            rows = [r for r in self._shows(a.text) if r.stop > time.time() + 60]
            if rows:
                r = rows[0]
                from .dialogs import day_name
                return Reply(f"{_('Запишу')} «{r.title}»: {r.cname}, {day_name(r.start).lower()}, {hhmm(r.start)}.", act=lambda: app.plan_record(app.db.channel(r.cid), r.title, r.start, r.stop))
            return Reply(f"{_('В программе передач на неделю этого нет')}: {a.text}.")
        if not m or not m.live:
            return Reply(_("Записать можно канал или радио: сначала включите его.")) if m else self._nothing()
        return Reply(_("Запись уже идёт.")) if app.player.recording else Reply(_("Записываю."), act=w.record, close=True)

    def do_record_stop(self, *_a):
        return Reply(_("Останавливаю запись."), act=self.app.window.record, close=True) if self.app.player.recording else Reply(_("Сейчас ничего не записывается."))

    # ---- включить и найти -------------------------------------------------------------------------------------
    def near(self, text, kind=""):
        """Свои файлы, телевидение, станции и музыка: то, что в базе. Ранг - порядок, в котором человеку отдаётся предпочтение."""
        db, w, out = self.app.db, self.app.window, []
        looks = lambda name: max(mind.likeness(f, name) for f in forms(text))

        def add(rank, names, row, title, go, icon, image, note=""):
            score = max(looks(n) for n in names if n) if any(names) else 0
            if score >= .7:
                out.append(Found(rank, score, note or _("Этот компьютер"), title, go, icon, image, note or _("Этот компьютер")))
        if kind in ("", "film"):
            for r in db.all("SELECT * FROM videos GROUP BY coalesce(nullif(show,''), path)"):
                goal = (lambda r=r: w.play_video(self._going(r)))
                add(1, [r.show or r.title], r, r.show or r.title, goal, "mx-film-symbolic", r.thumb)
            first = fold(text).split()[0][:4]
            for r in db.channels("movie", "", first, 300) + db.channels("series", "", first, 100):
                add(2, [re.sub(r"\s*[\[(].*?[\])]\s*", " ", r.name)], r, r.name, lambda r=r: w.play_movie(r), "mx-film-symbolic", r.logo, _("ТВ"))
        if kind in ("", "tv"):
            rows = db.channels("live")
            for i, r in enumerate(rows):
                add(2, [r.name], r, r.name, lambda i=i: w.play_channels(rows, i), "mx-tv-symbolic", r.logo, _("ТВ"))
        if kind in ("", "radio"):
            for r in db.all("SELECT * FROM stations ORDER BY fav DESC, plays DESC"):
                add(3, [r.name], r, r.name, lambda r=r: w.play_station(dict(r)), "mx-radio-symbolic", r.icon, _("Радио"))
        if kind in ("", "music"):
            for r in db.artists():
                add(4, [r.name], r, r.name, lambda r=r: w.play_tracks(db.all("SELECT * FROM tracks WHERE artist=? ORDER BY album, disc, num", r.name), 0), "mx-artist-symbolic", r.cover, _("Музыка"))
            for r in db.albums():
                add(4, [r.album, f"{r.aa} {r.album}"], r, f"{r.aa} – {r.album}", lambda r=r: w.play_tracks(db.album(r.aa, r.album), 0), "mx-album-symbolic", r.cover, _("Музыка"))
            stems = {x[:4] for f in forms(text) for x in fold(f).split() if len(x) > 2} or {fold(text)}  # песен бывают десятки тысяч: сравниваем только подходящие
            for r in db.all(f"SELECT * FROM tracks WHERE {' OR '.join(['search LIKE ?'] * len(stems))} LIMIT 3000", *(f"%{x}%" for x in stems)):
                add(4, [r.title, f"{r.artist} {r.title}", f"{r.title} {r.artist}"], r, f"{r.artist} – {r.title}" if r.artist else r.title, lambda r=r: w.play_tracks([r], 0), "mx-music-symbolic", r.cover, _("Музыка"))
        return out

    def _going(self, r):
        """Сериал продолжаем с того места, где остановились."""
        if not r.show:
            return r
        return self.app.db.one("SELECT * FROM videos WHERE show=? AND watched=0 ORDER BY last=0, last DESC, season, episode LIMIT 1", r.show) or r

    def far(self, text, kind=""):
        """Серверы - все сразу, каждому не больше восьми секунд; потом каталог радио. Работает в стороне от окна."""
        servers = [s for s in self.app.hub.servers if s.searches and s.state == "on"] if kind in ("", "film", "music") else []
        out = []

        def one(server):
            seen, rows = set(), []
            for form in forms(text)[:2]:
                try:
                    items = server.search(form)
                except Exception as error:  # один молчит - остальные ответят
                    print("helper:", server.kind, type(error).__name__, error)
                    break
                for n, i in enumerate(items[:12]):
                    music = i["type"] in ("track", "album", "artist")
                    if i["type"] not in ("movie", "show", "track", "album", "artist") or kind == "film" and music or kind == "music" and not music or i.ref in seen:
                        continue
                    seen.add(i.ref)
                    score = max(mind.likeness(f, x) for f in forms(text) for x in (i.title, i.original, f"{i.artist or ''} {i.title}" if music else "") if x)
                    if server.kind == "lampac" and not n:
                        score = max(score, .74)  # каталог понимает название лучше нашего сравнения букв
                    if score >= .7:
                        rows.append(Found(5 if server.kind == "lampac" else 0, score, server.title, i.title, None, "mx-music-symbolic" if music else "mx-film-symbolic", i.cover, server.title, i))
            return rows
        if servers:
            with ThreadPoolExecutor(len(servers)) as pool:
                for job in [pool.submit(one, s) for s in servers]:
                    try:
                        out += job.result(12)
                    except Exception:
                        pass
        if kind == "radio":
            try:
                genre = next((tag for tag, name in radio.GENRES if any(fold(f) in (fold(name), fold(_(name)), tag) for f in forms(text))), "")
                rows = radio.stations("", genre, "", 20) if genre else [r for f in forms(text, True) for r in radio.stations(f, "", "", 20)]
                out += [Found(3, 1 if genre else max(mind.likeness(f, r["name"]) for f in forms(text)), _("Радио"), r["name"], lambda r=r: self.app.window.play_station(r), "mx-radio-symbolic", r["icon"], ", ".join(x for x in (r["country"], (r["tags"] or "").split(",")[0]) if x)) for r in rows]
            except Exception as error:
                print("helper: radio", type(error).__name__, error)
                self.trouble = str(error)
        return [f for f in out if f.score >= .7]

    def do_play(self, a, give):
        """Сначала то, что есть у вас: серверы, этот компьютер, ТВ, радио, музыка. И только потом каталог Lampac."""
        if a.kind == "podcast":
            return self._podcast(a.text, give)
        if a.kind == "book":
            return self._book(a.text)
        if not a.text:
            return self._any(a.kind)
        near = self.near(a.text, a.kind)
        kind = a.kind
        if not kind and self.app.settings["pod_on"]:
            pods = self.app.db.all("SELECT * FROM pods WHERE sub=1 AND title!=''")
            for r in pods:
                score = max(mind.likeness(f, r.title) for f in forms(a.text))
                if score >= GOOD:
                    near.append(Found(3, score, _("Подкасты"), r.title, lambda r=r: self._podcast(r.title, lambda reply: reply.act and reply.act()), "mx-podcast-symbolic", r.image, _("Подкасты")))

        if not kind:
            for r in self.app.db.all("SELECT id, title, author, image FROM pods WHERE sub=5"):
                score = max(mind.likeness(f, r.title) for f in forms(a.text))
                if score >= GOOD:
                    near.append(Found(3, score, _("Аудиокниги"), r.title, lambda r=r: self._open_book(r.id), "mx-book-symbolic", r.image, r.author or _("Аудиокниги")))

        def got(far):
            rows = near + far
            if not rows and not kind:  # может быть, это станция, которой у вас ещё нет
                return self.app.background(lambda: safe(lambda: self.far(a.text, "radio")), lambda more: self._play(a, more, give))
            self._play(a, rows, give)
        if any(f.score >= GOOD and f.rank in (2, 3) for f in near) and kind in ("tv", "radio"):
            return self._play(a, near, give)
        if kind == "tv":
            rows, at = self._channel(a.text, a.n)
            if at is not None:
                near = [Found(2, 1, _("ТВ"), rows[at].name, lambda: self.app.window.play_channels(rows, at), "mx-tv-symbolic", rows[at].logo, _("ТВ"))]
            return self._play(a, near, give)
        self.app.background(lambda: safe(lambda: self.far(a.text, kind)), got)

    def _play(self, a, rows, give):
        rows = order(rows)
        if not rows:
            self.last = ""
            trouble, self.trouble = self.trouble, ""
            return give(Reply(f"{_('Не нашёл')}: {a.text}." + (f" {trouble}." if trouble else "")))
        best = rows[0]
        self.rows, self.last = rows[:8], "list"
        self._note(best)
        others = [self._row(f) for f in rows[1:6]]
        if best.score < .8 and len(rows) > 1:  # похоже, но не уверены: пусть выберет человек
            return give(Reply(_("Точно такого нет. Вот похожее, скажите какое по счёту:"), [self._row(f) for f in rows[:6]]))
        give(Reply(f"{_('Включаю')}: {best.title}. {best.place}." if best.place else f"{_('Включаю')}: {best.title}.", others, act=lambda: self.start(best), close=True))

    def _note(self, f):
        if f.item is not None and f.item["type"] in ("movie", "show"):
            self.film = f.item

    def start(self, f):
        """Включить найденное: фильм - сразу, сериал - со следующей серии, альбом и исполнителя - подряд."""
        if f.item is None:
            return f.go()
        from .network import next_episode, open_item, start
        app, i = self.app, f.item
        server = app.hub.get(i["server"])
        if i["type"] in ("movie", "track") or server and server.kind == "lampac":
            return start(app, i)
        if i["type"] == "show":
            def episodes(rows):
                goal = next_episode(app.hub.overlay(rows) or rows)
                start(app, goal) if goal else open_item(app, i)
            from .hub import ask
            return ask(app, lambda: [e for e in server.children(i) if e["type"] == "episode"], episodes)

        def tracks():
            rows = server.children(i)
            if i["type"] == "artist":
                rows = [t for album in rows[:6] for t in (server.children(album) if album["type"] == "album" else [album])]
            return [t for t in rows if t["type"] == "track"]
        from .hub import ask
        ask(app, tracks, lambda rows: app.hub.play(server, rows) if rows else open_item(app, i))

    def _row(self, f):
        return (f.icon, f.image, f.title, " · ".join(x for x in (str(f.item.year or "") if f.item is not None else "", f.note or f.place) if x), lambda: self.start(f), 1 if "music" in f.icon or "radio" in f.icon or "podcast" in f.icon else 1.5 if "tv" in f.icon else 2 / 3)

    def _any(self, kind):
        """«Включи музыку», «включи радио» - без названия."""
        db, w = self.app.db, self.app.window
        if kind == "music":
            if not db.value("SELECT 1 FROM tracks LIMIT 1"):
                return Reply(_("Музыки на этом компьютере пока нет. Добавьте папку в разделе «Музыка» или назовите исполнителя с сервера."))
            return Reply(_("Включаю вашу музыку."), act=lambda: w.play_tracks(db.find_tracks(), 0, True), close=True)
        if kind == "radio":
            r = db.one("SELECT * FROM stations ORDER BY last DESC, fav DESC LIMIT 1")
            return Reply(f"{_('Включаю')}: {r.name}.", act=lambda: w.play_station(dict(r)), close=True) if r else Reply(_("Какую станцию или жанр? Например: включи радио джаз."))
        rows = db.channels("live", "*last", "", 40) or db.channels("live")
        if not rows:
            return Reply(_("Каналов пока нет: добавьте подписку в разделе «ТВ»."))
        return Reply(f"{_('Включаю')}: {rows[0].name}.", act=lambda: w.play_channels(rows, 0), close=True)

    def do_find(self, a, give):
        self._search(a.text, a.kind, give)

    def _search(self, text, kind, give):
        near = self.near(text, kind)

        def got(far):
            rows = order(near + far)
            if not rows and not kind:
                return self.app.background(lambda: safe(lambda: self.far(text, "radio")), lambda more: tell(order(more)))
            tell(rows)

        def tell(rows):
            if not rows:
                self.last = ""
                return give(Reply(f"{_('Ничего не нашлось')}: {text}.", hints=hints()))
            self.rows, self.last = rows[:8], "list"
            self._note(rows[0])
            best = rows[0]
            words = f"«{best.title}»: {best.place}." if best.score >= GOOD else f"{_('Похоже на')} «{best.title}»: {best.place}."
            give(Reply(words + " " + _("Включить?"), [self._row(f) for f in rows[:8]]))
        self.app.background(lambda: safe(lambda: self.far(text, kind)), got)

    def do_go_on(self, _a, _g):
        """Последнее недосмотренное, где бы оно ни было."""
        import json
        from .servers import Item
        app, db = self.app, self.app.db
        file = db.one("SELECT * FROM videos WHERE position>30 AND watched=0 ORDER BY last DESC LIMIT 1")
        net = next((r for r in db.all("SELECT * FROM remote WHERE position>30 AND watched=0 ORDER BY last DESC LIMIT 5") if app.hub.get(r.server)), None) if app.settings["net_on"] else None
        if net and (not file or net.last > file.last):
            i = Item(json.loads(net.item))
            from .network import start
            return Reply(f"{_('Продолжаю')}: {i.show or i.title}.", act=lambda: start(app, i), close=True)
        if file:
            return Reply(f"{_('Продолжаю')}: {file.show or file.title}.", act=lambda: app.window.play_video(file), close=True)
        return Reply(_("Недосмотренного нет. Подобрать что-нибудь?"), hints=hints())

    # ---- совет ------------------------------------------------------------------------------------------------
    def do_advise(self, a, give):
        self.wish = a.wish
        self._think(give)

    def _think(self, give):
        app, wish = self.app, self.wish
        lampac = any(s.kind == "lampac" and s.state == "on" for s in app.hub.servers)
        if (wish.near or wish.who) and not lampac:
            self.last = ""
            return give(Reply(_("Похожие фильмы и роли актёров беру из каталога Lampac, а он не подключён.")) if self._catalogue() else Reply(_("По актёрам и похожим фильмам пока искать не умею. Назовите жанр или год.")))

        def ready():
            tastes, self.count = taste.profile(app)
            self.tastes = tastes
            liked = [k for k, v in sorted(tastes.items(), key=lambda x: -x[1]) if v > .3]
            near = advise.at_hand(app, wish) if not wish.near and not wish.who else []
            app.background(lambda: safe(lambda: advise.from_afar(app, wish, liked)), lambda far: self._offer(near + far, give))
        if app.settings["taste_on"] and time.time() - getattr(app, "learned", 0) > 1800:
            app.learned = time.time()
            return taste.learn(app, ready)
        ready()

    @staticmethod
    def _catalogue():
        from . import base
        return base.lampa()

    def _offer(self, pool, give):
        self.pool = pool
        self.picks = advise.rank(pool, self.wish, self.tastes, taste.seen(self.app), advise.shown(self.app))
        self.last = "advice"
        if self.picks and self.picks[0].item is not None:
            self.film = self.picks[0].item
        give(self._picks_reply())

    def _picks_reply(self):
        text = advise.answer(self.picks, self.wish, self.tastes, self.count)
        if not self.picks:
            self.last = ""
            return Reply(text, hints=hints())
        note = lambda p: " · ".join(x for x in (str(p.year or ""), f"★ {p.rating:.1f}" if p.rating else "", span(p.minutes * 60) if p.minutes and p.kind == "movie" else "", p.why or p.place) if x)
        return Reply(text, [("mx-tv-symbolic" if p.live else "mx-film-symbolic", p.cover, p.title, note(p), lambda p=p: self._go(p), 1.5 if p.live else 2 / 3) for p in self.picks],
                     hints=[_("Другое"), _("Покороче"), _("Поновее"), _("О чём он?"), _("Кто играет?")])

    def _go(self, p):
        advised = advise.shown(self.app)
        advised[f"{p.kind}:{fold(p.title)}"] = time.time()
        self.app.settings.put("advised", advised)
        if p.item is None:
            return p.play()
        self.start(Found(0, 1, p.place, p.title, None, item=p.item))

    def do_alike(self, _a, give):
        film = self.film if self.last else self._screen() or self.film
        if film is None:
            return Reply(_("О каком фильме? Назовите его."))
        self.wish = advise.Wish(asked=True, near=film.title)
        self._think(give)

    def do_more(self, _a, give):
        if self.last != "advice":
            return Reply(_("Скажите по-другому, что найти."))
        advised = advise.shown(self.app)
        for p in self.picks:
            advised[f"{p.kind}:{fold(p.title)}"] = time.time()
        self.app.settings.put("advised", advised)
        names = {(p.kind, p.title) for p in self.picks}
        rest = [p for p in self.pool if (p.kind, p.title) not in names]
        self._offer(rest, give) if rest else self._think(give)

    def do_seen(self, _a, give):
        if self.last != "advice" or not self.picks:
            return Reply(_("Понял."))
        p = self.picks[0]
        taste.refuse(self.app, p.title, p.year, p.tmdb, p.kind)
        self._offer([x for x in self.pool if not (x.kind == p.kind and x.title == p.title)], give)

    def do_refine(self, a, give):
        w = self.wish
        if self.last != "advice" or not w:
            return Reply(_("Сначала спросите, что посмотреть."))
        year = time.localtime().tm_year
        if a.text == "shorter":
            known = [p.minutes for p in self.picks if p.minutes and p.kind == "movie"]
            w.minutes, w.kind = max(60, min(min(known, default=110) - 5, 105)), "movie"
        elif a.text == "newer":
            w.old, w.until, w.since = False, 0, max(year - 4, w.since)
        elif a.text == "older":
            w.fresh, w.since, w.until = False, 0, min(w.until or 9999, 2000)
        elif a.text == "mine":
            w.here = True
        else:
            w.keys = ["comedy" if a.text == "funny" else "horror"]
        self._think(give)

    def do_narrow(self, a, give):
        """«Лучше комедию» - прежняя просьба с поправкой."""
        for name in ("keys", "kind", "kids", "here", "minutes", "since", "until", "land", "no", "fresh", "old"):
            if getattr(a.wish, name):
                setattr(self.wish, name, getattr(a.wish, name))
        self._think(give)

    def do_pick(self, a, _g):
        rows = self.picks if self.last == "advice" else self.rows
        at = len(rows) - 1 if a.n == -1 else int(a.n) - 1
        if not 0 <= at < len(rows):
            return Reply(f"{_('В списке всего')} {len(rows)}.")
        chosen = rows[at]
        self._note(chosen) if isinstance(chosen, Found) else setattr(self, "film", chosen.item or self.film)
        return Reply(f"{_('Включаю')}: {chosen.title}.", act=lambda: self.start(chosen) if isinstance(chosen, Found) else self._go(chosen), close=True)

    def do_yes(self, a, give):
        if self.last == "advice" and self.picks or self.last == "list" and self.rows:
            a.n = 1
            return self.do_pick(a, give)
        if self.last == "film" and self.film is not None:
            return Reply(f"{_('Включаю')}: {self.film.title}.", act=lambda: self.start(Found(0, 1, "", self.film.title, None, item=self.film)), close=True)
        return Reply(_("Что включить?"), hints=hints())

    def do_like(self, a, give, ban=False):
        s = self.app.settings
        s.put("taste_like", [k for k in s["taste_like"] if k not in a.keys] + ([] if ban else a.keys))
        s.put("taste_ban", [k for k in s["taste_ban"] if k not in a.keys] + (a.keys if ban else []))
        names = ", ".join(taste.names()[k].lower() for k in a.keys)
        if self.last == "advice" and self.wish and ban:
            self.wish.no = a.keys
            self.wish.keys = [k for k in self.wish.keys if k not in a.keys]
            return self._think(lambda r: (setattr(r, "text", f"{_('Запомнил, не предлагать')}: {names}. {r.text}"), give(r)))
        return Reply(f"{_('Запомнил, не предлагать') if ban else _('Запомнил, вам нравится')}: {names}.")

    def do_dislike(self, a, give):
        return self.do_like(a, give, True)

    # ---- о фильме -----------------------------------------------------------------------------------------------
    def _screen(self):
        """Фильм, который на экране: открытая страница или то, что играет."""
        app, w = self.app, self.app.window
        page = w.navs[w.stack.get_visible_child_name()].get_visible_page()
        if hasattr(page, "voices") and hasattr(page, "item") and page.get_mapped():
            return page.item
        m = app.player.current
        if m and isinstance(m.ref, str) and m.ref.startswith("net:"):
            import json
            from .servers import Item
            r = app.db.one("SELECT * FROM remote WHERE ref=?", m.ref)
            if r:
                return Item(json.loads(r.item))
        return None

    def _about(self, a, give, tell):
        """Находит фильм, о котором спросили, узнаёт подробности и отвечает."""
        app, text = self.app, a.text
        film = None if text else (self.film if self.last in ("advice", "film", "list") and self.film is not None else self._screen() or self.film)
        if not text and film is None:
            m = app.player.current
            if not m or m.live:
                if m and m.kind == "channel" and app.window.programme:
                    x = app.window.programme
                    if a.name == "about" and x.descr:
                        return give(Reply(f"{x.title}. {short(x.descr)}"))
                    text = x.title
                else:
                    return give(Reply(_("О каком фильме? Назовите его.")))
            else:
                text = m.title

        def work():
            i = film
            if i is None:
                rows = [f for f in order(self.far(text, "film")) if f.item is not None]
                i = rows[0].item if rows else None
            if i is None:
                return None
            server = app.hub.get(i["server"])
            if not server:
                return i
            if i["type"] == "episode" and i.showid:
                i = server.item(id=i.showid, type="show", title=i.show)
            try:
                full = server.details(i)
            except Exception as error:
                print("helper: details", type(error).__name__, error)
                return i
            if server.kind != "lampac" and (a.name == "who_made" and not full.makers or not full.summary):  # дома сведений мало - спросим каталог
                for other in app.hub.servers:
                    if other.kind == "lampac" and other.state == "on":
                        try:
                            twin = [x for x in other.search(full.title) if x["type"] == full["type"] and (not full.year or abs((x.year or 0) - full.year) <= 1)]
                            if twin:
                                more = other.details(twin[0])
                                full["crew"], full["summary"] = more.crew, full.summary or more.summary
                        except Exception:
                            pass
            return full

        def done(i):
            if i is None:
                self.last = ""
                return give(Reply(f"{_('Не нашёл такой фильм')}: {text}."))
            self.film, self.last = i, "film"
            words = tell(i)
            cover = [("mx-film-symbolic", i.cover or i.wide, i.title, " · ".join(x for x in (str(i.year or ""), f"★ {i.rating:.1f}" if i.rating else "", span(i.duration) if i.duration and i["type"] == "movie" else "") if x), lambda: self._open(i), 2 / 3)]
            give(Reply(words, cover, hints=[_("Включи"), _("О чём он?"), _("Кто играет?"), _("Кто снял?"), _("Похожее")]))
        app.background(lambda: safe(work, None), done)

    def _open(self, i):
        from .network import open_item
        self.app.window.collapse() if self.app.window.stage_full else None
        self.app.window.go("net")
        open_item(self.app, i)

    def do_about(self, a, give):
        self._about(a, give, lambda i: f"«{i.title}»" + (f", {i.year}. " if i.year else ". ") + (short(i.summary) if i.summary else _("Описания нет.")))

    def do_who_made(self, a, give):
        def tell(i):
            names = i.makers or [n for role, people in i.crew or [] if role in ("Режиссёр", "Создатели") for n, _id in people]
            return f"«{i.title}»: {_('снял')} {', '.join(names[:3])}." if names else f"«{i.title}»: {_('режиссёр не указан')}."
        self._about(a, give, tell)

    def do_cast(self, a, give):
        self._about(a, give, lambda i: f"«{i.title}»: {_('играют')} {', '.join(c[0] for c in i.cast[:5])}." if i.cast else f"«{i.title}»: {_('актёры не указаны')}.")

    def do_rating(self, a, give):
        self._about(a, give, lambda i: f"«{i.title}»: {_('оценка')} {i.rating:.1f} {_('из 10')}." if i.rating else f"«{i.title}»: {_('оценки нет')}.")

    def do_length(self, a, give):
        self._about(a, give, lambda i: f"«{i.title}»: {span(i.duration)}." if i.duration else f"«{i.title}»: {_('длительность не указана')}.")

    def do_later(self, _a, _g):
        from . import later
        i = self.film if self.last in ("advice", "film", "list") and self.film is not None else self._screen()
        if i is None or i["type"] not in ("movie", "show"):
            return Reply(_("Сначала назовите фильм."))
        if later.has(self.app, i):
            return Reply(f"«{i.title}»: {_('уже в списке «Буду смотреть»')}.")
        return Reply(f"«{i.title}»: {_('добавлено в «Буду смотреть»')}.", act=lambda: later.toggle(self.app, i))


def safe(work, empty=()):
    """Ошибка в стороне не должна оставить человека без ответа."""
    try:
        return work()
    except Exception:
        traceback.print_exc()
        return list(empty) if empty is not None else None


# ---- мелочи ---------------------------------------------------------------------------------------------------
def forms(text, latin=False):
    """Название так, как сказано, с цифрами вместо слов и в именительном падеже; latin - ещё и латиницей."""
    text = " ".join(text.split())
    out = [text, " ".join(str(mind.CARDINAL.get(w, w)) for w in text.split())]
    if len(text.split()) == 1:
        out += mind.nominative(text)[:3]
    if latin and re.search(r"[а-я]", text):
        out.append(" ".join(mind.sound(w) or w for w in text.split()))
    return list(dict.fromkeys(x for x in out if x))


def order(rows):
    """Уверенные совпадения - по порядку мест, внутри места по сходству; потом похожее."""
    seen, out = set(), []
    for f in sorted(rows, key=lambda f: (f.score < GOOD, f.rank if f.score >= GOOD else 0, -f.score, f.rank)):
        mark = (f.place, fold(f.title))
        if mark not in seen:
            seen.add(mark)
            out.append(f)
    return out


def short(text, size=330):
    """Начало описания по целым предложениям: вслух длинное слушать тяжело."""
    out = ""
    for part in re.split(r"(?<=[.!?…])\s+", " ".join((text or "").split())):
        if out and len(out) + len(part) > size:
            break
        out += (" " if out else "") + part
    return out[:size * 2]


def hints():
    return [_("Что посмотреть вечером?"), _("Включи радио джаз"), _("Что сейчас идёт?"), _("Продолжи фильм")]
