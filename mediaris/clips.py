"""Трейлеры. Первым - YouTube, по списку из каталога TMDB: так же делает Lampa. Его проигрыватель показываем целиком и без надписей поверх, таковы его условия.
Нет ролика или его нельзя показывать вне YouTube - берём VK Видео и Rutube. Их правила вставки надписи поверх видео не запрещают, поэтому они идут фоном во всю афишу.
Пошла реклама - ролик убираем, прятать её под надписями нельзя.

Rutube отдаёт поиск открыто. У VK открытого поиска для программ нет, поэтому страница поиска открывается так же, как в браузере:
одна на фильм, а найденное помнится месяц. Попросил сайт доказать, что вы человек, - отступаем и берём следующий источник."""
import json
import os
import re
import time
import urllib.parse

from gi.repository import GLib, Gtk

from . import base, net
from .base import _

YT_SCRIPT = "https://www.youtube.com/iframe_api"
NAMES = {"yt": "YouTube", "vk": "VK Видео", "rutube": "Rutube"}
VK_SEARCH = "https://vkvideo.ru/?q="
VK_PLAYER = "https://vk.com/video_ext.php"
VK_SCRIPT = "https://vk.com/js/api/videoplayer.js"
RUTUBE = "https://rutube.ru"
KEEP, MISS = 30 * 86400, 86400
SHORT, LONG = 35, 330  # трейлер идёт от полуминуты до пяти с половиной минут

BAD = re.compile(r"реакци|обзор|разбор|мнени|пароди|фан[- ]?(?:трейлер|made|фильм)|fan[- ]?made|concept|концепт|reaction|review|игр[аыо]\b|gameplay|геймплей|перевод гоблин|прикол|смешн|все серии|полный фильм|full movie|#shorts|саундтрек|soundtrack|\bost\b", re.I)
WORD = re.compile(r"трейлер|трейлєр|тизер|trailer|teaser|zwiastun|tráiler|bande[- ]annonce|fragman", re.I)
SAY = {"ru": "трейлер", "uk": "трейлер українською", "pl": "zwiastun", "de": "trailer deutsch", "es": "tráiler español", "fr": "bande annonce", "it": "trailer italiano", "pt": "trailer dublado", "tr": "fragman"}
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}


def words(text):
    text = base.fold(re.sub(r"[^\w]+", " ", str(text or ""))).split()
    return [ROMAN.get(w, w) for w in text]


def follows(name, title):
    """Что идёт в подписи сразу после названия; None - названия там нет."""
    n, t = words(name), words(title)
    for i in range(len(t) - len(n) + 1):
        if n and t[i:i + len(n)] == n:
            return t[i + len(n):], t[:i]
    return None


def suits(item, title, seconds=0):
    """Насколько подпись похожа на трейлер именно этого фильма; 0 - не он."""
    if not WORD.search(title or "") or BAD.search(title) or seconds and not SHORT <= seconds <= LONG:
        return 0
    year = int(item.get("year") or 0)
    best = 0
    for name in {item.get("title") or "", item.get("original") or ""} - {""}:
        found = follows(name, title)
        if not found:
            continue
        after, before = found
        if after and re.fullmatch(r"\d{1,2}", after[0]) and not (len(after) > 1 and after[1] in ("сезон", "season", "sezon")):  # «Дюна 2», когда ищем «Дюну»
            continue
        years = [int(w) for w in words(title) if re.fullmatch(r"(19|20)\d\d", w)]
        if year and years and min(abs(y - year) for y in years) > 1:
            continue
        if len(words(name)) == 1 and not years and (len(after) > 5 or len(before) > 3):  # одно слово без года - это может быть что угодно
            continue
        score = 10 + (4 if years else 0) + (2 if not before else 0) - min(4, len(before))
        text = title.lower()
        score += (3 if re.search(r"официальн|official", text) else 0) + (2 if re.search(r"дублир|дубляж|русск|українськ|dubbing", text) and base.language in ("ru", "uk", "pl") else 0)
        score -= 3 if re.search(r"тизер|teaser", text) else 0
        best = max(best, score)
    return best


def choose(item, rows):
    """[(номер, подпись, секунд)] -> номер лучшего или ""."""
    good = sorted(((suits(item, title, seconds), -i, ident) for i, (ident, title, seconds) in enumerate(rows)), reverse=True)
    return good[0][2] if good and good[0][0] > 0 else ""


def question(item):
    language = base.language if base.language in SAY else ""
    return " ".join(str(x) for x in (item.get("title"), item.get("year") or "", SAY.get(language, "trailer")) if x)


def rutube(item):
    data = json.loads(net.fetch(f"{RUTUBE}/api/search/video/?content_type=video&query={urllib.parse.quote(question(item))}", timeout=9, limit=6 << 20))
    rows = []
    for r in (data.get("results") or [])[:40]:
        if not any(r.get(k) for k in ("is_hidden", "is_deleted", "is_adult", "is_locked", "is_paid", "is_livestream", "is_audio")) and re.fullmatch(r"[0-9a-f]{32}", str(r.get("id"))):
            rows.append((r["id"], r.get("title") or "", int(r.get("duration") or 0)))
    return choose(item, rows)


LOOK = """(function () { var seen = 0, sent = '';
function rows() { var out = {}; document.querySelectorAll('a[href*="video-"], a[href*="video"]').forEach(function (a) {
  var m = /video(-?\\d+_\\d+)/.exec(a.getAttribute('href') || ''); if (!m) return; var b = a;
  for (var i = 0; i < 5 && b.parentElement && b.innerText.length < 25; i++) { if (b.parentElement.querySelectorAll('a[href*="video"]').length > 4) break; b = b.parentElement; }
  var t = [a.getAttribute('aria-label') || '', a.getAttribute('title') || '', b.innerText || ''].join(' ').replace(/\\s+/g, ' ').slice(0, 260); if (!out[m[1]] || out[m[1]].length < t.length) out[m[1]] = t; });
  return Object.keys(out).slice(0, 40).map(function (k) { return [k, out[k]]; }); }
var clock = setInterval(function () { var r = rows(), s = JSON.stringify(r); seen++; if (r.length && s != sent) { sent = s; window.webkit.messageHandlers.look.postMessage(s); } if (seen > 40) clearInterval(clock); }, 300); })();"""


def lengths(text):
    """Длительность из подписи карточки: «2:35» -> 155."""
    found = re.search(r"(?<![\d:])(?:(\d{1,2}):)?(\d{1,2}):(\d\d)(?![\d:])", text or "")
    return int(found[1] or 0) * 3600 + int(found[2]) * 60 + int(found[3]) if found else 0


class Search:
    """Страница поиска VK Видео. Живёт несколько секунд в невидимом углу и закрывается."""

    def __init__(self, item, host, done):
        from .client import calm, engine, quiet_bus
        self.item, self.host, self.done, self.web, self.timer = item, host, done, None, 0
        WebKit = engine()
        if not WebKit:
            GLib.idle_add(lambda: self.end("") and False)
            return
        content = WebKit.UserContentManager()
        content.register_script_message_handler("look", None)
        content.connect("script-message-received::look", lambda _c, v: self.look(v.to_string()))
        content.add_script(WebKit.UserScript.new(LOOK, WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.END, None, None))
        freed = quiet_bus()
        self.web = web = WebKit.WebView(network_session=calm(), user_content_manager=content, width_request=900, height_request=700, can_target=False, focusable=False,
                                        settings=WebKit.Settings(media_playback_requires_user_gesture=True, enable_developer_extras=False, auto_load_images=False),
                                        website_policies=WebKit.WebsitePolicies(autoplay=WebKit.AutoplayPolicy.DENY))
        web.connect("load-changed", lambda _v, e: e == WebKit.LoadEvent.COMMITTED and freed())
        web.connect("load-failed", lambda *_a: self.end("") or True)
        web.connect("web-process-terminated", lambda *_a: self.end(""))
        host.append(web)
        self.best = ""
        self.timer = GLib.timeout_add(9000, lambda: self.end(self.best) and False)
        web.load_uri(VK_SEARCH + urllib.parse.quote(question(item)))

    def look(self, text):
        try:
            rows = [(i, re.sub(r"(?<![\d:])(?:\d{1,2}:)?\d{1,2}:\d\d(?![\d:])", " ", t), lengths(t)) for i, t in json.loads(text)]  # время в подписи слипается с названием
        except (ValueError, TypeError):
            return
        first = not self.best
        self.best = choose(self.item, rows) or self.best
        if self.best and first and self.timer:  # нашёлся подходящий: дадим странице ещё чуть-чуть и закончим
            GLib.source_remove(self.timer)
            self.timer = GLib.timeout_add(700, lambda: self.end(self.best) and False)

    def end(self, found):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        web, self.web = self.web, None
        if web:
            from .client import retire
            if web.get_parent():
                self.host.remove(web)
            retire(web)
        done, self.done = self.done, None
        if done:
            done(found)

    def stop(self):
        self.done = None
        self.end("")


class Memory:
    """Что уже нашли: чтобы не искать один и тот же трейлер каждый раз."""

    def __init__(self):
        self.path = os.path.join(base.CACHE, "clips.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.rows = json.load(f)
        except (OSError, ValueError):
            self.rows = {}

    @staticmethod
    def key(item, kind):
        return f"{kind}|{base.language}|{item.get('id')}"

    def get(self, item, kind):
        row = self.rows.get(self.key(item, kind))
        return row[0] if row and time.time() - row[1] < (KEEP if row[0] else MISS) else None

    def put(self, item, kind, ident):
        self.rows[self.key(item, kind)] = [ident, int(time.time())]
        while len(self.rows) > 1500:
            del self.rows[next(iter(self.rows))]
        try:
            os.makedirs(base.CACHE, exist_ok=True)
            with open(self.path + ".part", "w", encoding="utf-8") as f:
                json.dump(self.rows, f, ensure_ascii=False)
            os.replace(self.path + ".part", self.path)
        except OSError:
            pass


memory = None


def recall():
    global memory
    memory = memory or Memory()
    return memory


class Find:
    """Ищет по очереди в выбранных источниках. done((kind, номер)) или done(None)."""

    def __init__(self, app, item, host, done, skip=(), order=None, server=None):
        self.app, self.item, self.host, self.done, self.search, self.skip, self.server = app, item, host, done, None, set(skip), server
        self.left = [k for k in (app.settings["hero_from"] if order is None else order) if (k in NAMES or k == "film" and server) and k not in skip]
        self._next()

    def _next(self):
        if not self.done:
            return
        if not self.left:
            return self._end(None)
        kind = self.left.pop(0)
        if kind == "film":
            return self._film()
        if kind == "yt":  # искать нечего: ролики назвал каталог
            key = next((t[0] for t in self.item.get("tubes") or [] if f"yt:{t[0]}" not in self.skip), "")
            return self._end(("yt", key)) if key else self._next()
        known = recall().get(self.item, kind)
        if known is not None:
            return self._end((kind, known)) if known else self._next()

        def found(ident, sure=True):
            if sure:
                recall().put(self.item, kind, ident)
            if self.done:
                self._end((kind, ident)) if ident else self._next()
        if kind == "vk":
            self.search = Search(self.item, self.host, found)
        else:
            def work():
                try:
                    return rutube(self.item), True
                except (net.NetError, ValueError, TypeError, AttributeError):  # нет связи или ответ не тот: запоминать нечего
                    return "", False
            self.app.background(work, lambda r: found(*r))

    def _film(self):
        """Кадры из самого фильма. Запоминаем не ссылку, она живёт недолго, а источник, у которого фильм есть."""
        from . import scenes
        key, bad = f"film:{self.server.id}", {k[5:] for k in self.skip if k.startswith("film:")}
        known = recall().get(self.item, key)
        if known == "" or len(bad) > 2:  # недавно искали и не нашли, или уже трижды не открылось
            return self._next()

        def work():
            try:
                return scenes.find(self.app, self.server, self.item, known or "", bad, lambda: not self.done), True
            except Exception as error:  # афиша обойдётся трейлером
                print("scenes:", type(error).__name__)
                return None, False

        def found(answer):
            if not self.done:
                return
            row, sure = answer
            if sure and not bad:
                recall().put(self.item, key, row[2] if row else "")
            self._end(("film", *row)) if row else self._next()
        self.app.background(work, found)

    def _end(self, result):
        done, self.done = self.done, None
        if done:
            done(result)

    def stop(self):
        self.done = None
        if self.search:
            self.search.stop()


def address(kind, ident):
    """Страница ролика на его сайте."""
    if kind == "yt":
        return f"https://www.youtube.com/watch?v={ident}"
    return f"https://vkvideo.ru/video{ident}" if kind == "vk" else f"{RUTUBE}/video/{ident}/"


def frame(kind, ident, loud=False, start=False):
    """Адрес проигрывателя для вставки."""
    if kind == "yt":
        return ident
    if kind == "vk":
        owner, _s, number = ident.partition("_")
        return f"{VK_PLAYER}?oid={owner}&id={number}&hd=4&js_api=1&autoplay={int(start)}" + ("" if loud else "&muted=1")
    return f"{RUTUBE}/play/embed/{ident}/?autoplay={str(start).lower()}&autostartmute={str(not loud).lower()}"


PAGE = """<!DOCTYPE html><html><head><meta name="referrer" content="strict-origin-when-cross-origin"><style>html,body{margin:0;height:100%;overflow:hidden;background:#000}
iframe{position:absolute;inset:0;width:100%;height:100%;border:0}#yt{position:absolute;inset:0;width:100%;height:100%}</style></head><body><script>
var F, P = null, kind = '', open = false, loud = false, SELF = SELFPLAY; function say(t) { window.webkit.messageHandlers.trailer.postMessage(t); }
function tell(t, d) { if (F && F.contentWindow) F.contentWindow.postMessage(JSON.stringify({type: 'player:' + t, data: d || {}}), '*'); }
function fetchjs(src, then) { var s = document.createElement('script'); s.src = src; s.onload = then; s.onerror = function () { say('fail'); }; document.head.appendChild(s); }
function yt(id) { document.body.innerHTML = '<div id="yt"></div>'; var last = false; window.onYouTubeIframeAPIReady = function () { P = new YT.Player('yt', {width: '100%', height: '100%', videoId: id,
  playerVars: {autoplay: 0, controls: 0, mute: 1, playsinline: 1, rel: 0, iv_load_policy: 3, fs: 0, disablekb: 1, origin: location.origin}, events: {onReady: ready, onError: function () { say('fail'); },
  onStateChange: function (e) { if (e.data == 1) say('play'); if (e.data == 0 && !last) { last = true; say('end'); } }}}); };
  setInterval(function () { if (!P || !P.getDuration) return; var a = P.getCurrentTime(), b = P.getDuration(); if (!b) return; say('t' + a / b); if (b - a < .7 && a > 5 && !last) { last = true; say('end'); } }, 250); fetchjs('YTSCRIPT'); }
function load(k, src) { kind = k; open = false; P = null; if (k == 'yt') return yt(src); if (k == 'vk' && !window.VK) return fetchjs('VKSCRIPT', function () { load(k, src); }); if (F) F.remove(); F = document.createElement('iframe'); F.allow = 'autoplay; encrypted-media; fullscreen; picture-in-picture; clipboard-write'; F.allowFullscreen = true;
  F.src = src; F.onload = function () { if (SELF) say('play'); if (k == 'vk') vk(); }; document.body.appendChild(F); }
function vk() { if (P) return; try { P = VK.VideoPlayer(F); } catch (e) { if (!SELF) say('fail'); return; }
  P.on('inited', ready); P.on('started', function () { say('play'); }); P.on('resumed', function () { say('play'); }); P.on('ended', function () { say('end'); }); P.on('error', function () { say('fail'); });
  P.on('adStarted', function () { say('ad'); }); P.on('timeupdate', function (s) { if (s && s.duration) say('t' + s.time / s.duration); }); setTimeout(ready, 2500); }
function ready() { if (!open) { open = true; if (!SELF) sound(false); say('cued'); } }
window.addEventListener('message', function (e) { if (kind != 'rutube' || !F || e.source != F.contentWindow) return; var m; try { m = typeof e.data == 'string' ? JSON.parse(e.data) : e.data; } catch (x) { return; }
  var t = String(m && m.type || ''), d = m && m.data || {}; if (t.indexOf('player:') != 0) return; t = t.slice(7);
  if (t == 'ready') ready(); else if (t == 'changeState' && d.state == 'playing') say('play'); else if (t == 'playComplete' || t == 'changeState' && d.state == 'completed') say('end'); else if (t == 'error') say('fail');
  else if (/^(ad|preroll|midroll|postroll)/i.test(t) && /start|play|show/i.test(t + (d.state || ''))) say('ad'); else if (t == 'currentTime' && d.duration) say('t' + (d.time || d.currentTime) / d.duration); });
function go(on) { sound(on); if (kind == 'yt') P && P.playVideo && P.playVideo(); else if (kind == 'vk') P && P.play(); else { tell('hideControls'); tell('play'); } }
function sound(on) { loud = on; if (kind == 'yt') { if (P && P.mute) on ? P.unMute() : P.mute(); } else if (kind == 'vk') { if (P) on ? P.unmute() : P.mute(); } else tell(on ? 'unMute' : 'mute'); }
function hold(on) { if (kind == 'yt') { if (P && P.playVideo) on ? P.pauseVideo() : P.playVideo(); } else if (kind == 'vk') { if (P) on ? P.pause() : P.play(); } else tell(on ? 'pause' : 'play'); }
</script></body></html>"""


def page(own=False):
    """own - ролик запускается сам, со своими кнопками, в окошке «Трейлер»."""
    return PAGE.replace("VKSCRIPT", VK_SCRIPT).replace("YTSCRIPT", YT_SCRIPT).replace("SELFPLAY", json.dumps(own))


def order_text(order):
    return ", ".join(NAMES[k] for k in order if k in NAMES) or _("выключены")


def corner():
    """Невидимое место для страницы поиска: она на экране, но её не видно."""
    return Gtk.Box(opacity=0, can_target=False, halign=Gtk.Align.START, valign=Gtk.Align.START)
