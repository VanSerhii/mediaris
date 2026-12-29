"""Отдельное окно Lampa: сайт Lampa с вашего сервера, как в браузере, а кино показывает проигрыватель Mediaris."""
import json
import os
import re
import subprocess
import threading
import urllib.parse

import gi
from gi.repository import Adw, Gdk, GLib, Gtk

from . import APP_ID, NAME, VERSION, base, consent, find, lampa, outside
from .base import _
from .engine import Media
from .servers import number  # раньше lampac: он сам берёт оттуда основу
from .lampac import best_quality
from .network import Badge
from .ui import box, icon_button, label, menu_popover, pill

WebKit = None

ICON = os.path.join(GLib.get_user_data_dir(), "applications", APP_ID + ".Lampa.desktop")
OLD_ICON = ICON.replace(".Lampa.", ".Lampac.")  # имя из 1.5.0

# Компьютер Lampa узнаёт только по словам «Windows NT» и «Macintosh». Без них Linux для неё - неизвестный телевизор с пультом:
# наведение не работает, щелчок по стоящей мыши пропадает, а «Выйти» листает историю. Поэтому слово есть, но честно названо сходством.
AGENT = f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15 {NAME}/{VERSION} (desktop mouse, like Windows NT)"

# Lampa перед показом сообщает «create» и разрешает его отменить. Этим и пользуемся: фильм уходит программе,
# а место остановки возвращается на страницу. «Назад» на первой странице предлагает выйти и закрывает окно. Ролики YouTube остаются странице.
SCRIPT = r"""(function () {
  if (window.top !== window || window.__mediaris || location.origin !== ORIGIN) return;
  var store = window.localStorage, first = FIRST;
  try { for (var k in first) if (!store.getItem(k) || first[k][1]) store.setItem(k, first[k][0]); } catch (e) {}
  var M = window.__mediaris = {inner: INNER, jobs: {}, last: 0, list: null};
  function post(m) { window.webkit.messageHandlers.mediaris.postMessage(JSON.stringify(m)); }
  function leave() { post({type: 'exit'}); }
  window.close = leave;
  function full(u) { try { return new URL(String(u).split(' or ')[0].replace('&preload', '&play'), location.href).href; } catch (e) { return ''; } }
  function clean(t) { var d = document.createElement('div'); d.innerHTML = String(t || '').replace(/<[^>]+>/g, ' '); return d.textContent.trim(); }
  function plain(d) {
    var q = {}, t = d.timeline || {}, k;
    if (d.quality && typeof d.quality == 'object') for (k in d.quality) { var v = d.quality[k]; v = v && v.url ? v.url : v; if (typeof v == 'string' && v) q[k] = full(v); }
    var lazy = typeof d.url == 'function';
    return {title: clean(d.title), url: lazy || !d.url ? '' : full(d.url), lazy: lazy, quality: q, headers: d.headers || {}, segments: d.segments || {},
      subtitles: (Array.isArray(d.subtitles) ? d.subtitles : []).filter(function (s) { return s && s.url; }).map(function (s) { return {label: clean(s.label), url: full(s.url)}; }),
      time: +t.time || 0, percent: +t.percent || 0, duration: +t.duration || 0, picture: d.thumbnail || d.img ? full(d.thumbnail || d.img) : ''};
  }
  function same(a, b) {
    return a === b || typeof a.url == 'string' && a.url === b.url || a.timeline && b.timeline && a.timeline.hash && a.timeline.hash === b.timeline.hash;
  }
  function brief(a, page) {
    var tv = a.name || a.first_air_date || a.number_of_seasons || page && page.id == a.id && page.method == 'tv';
    return {id: a.id || '', kind: tv ? 'tv' : 'movie', title: a.title || a.name || '', year: String(a.release_date || a.first_air_date || '').slice(0, 4),
      picture: a.poster_path || a.poster || a.img || '', rating: +a.vote_average || 0, source: a.source || page && page.source || 'tmdb'};
  }
  function books() {
    var out = [];
    ['like', 'book', 'wath'].forEach(function (k) { try { (Lampa.Favorite.get({type: k}) || []).forEach(function (a) { out.push(brief(a)); }); } catch (e) {} });
    post({type: 'books', items: out.slice(0, 60)});
  }
  M.marked = MARKED;
  function key(c) { return c.kind + '/' + c.id; }
  M.paint = function () {
    Array.prototype.forEach.call(document.querySelectorAll('.mediaris-home'), function (b) {
      var on = M.marked.indexOf(b.getAttribute('data-ref')) >= 0;
      b.querySelector('span').textContent = on ? WORDS[1] : WORDS[0]; b.querySelector('svg').style.fill = on ? 'currentColor' : 'none'; b.querySelector('svg').style.fillOpacity = .4; });
  };
  M.film = function (c, tries, calm) {  // Lampa после запуска сама открывает первую страницу, поэтому ждём её и проверяем, что фильм остался сверху
    var now = window.appready && window.Lampa && Lampa.Activity.active(), again = function (n, k, ms) { setTimeout(function () { if (M.goal === c) M.film(c, n, k); }, ms); };
    tries = tries || 0; if (!tries && !calm) M.goal = c;
    if (!now || !now.component) return again(tries, 1, 250);
    if (Lampa.Player.opened && Lampa.Player.opened()) return;
    if (now.component == 'full' && now.id == c.id && now.method == c.kind) { if (tries && tries < 9) again(9, 1, 1500); return; }
    if (tries == 3 || tries > 9) return;
    if (calm === 1) return again(tries, 2, 500);
    var card = {id: c.id, source: c.source, poster_path: c.picture}; card[c.kind == 'tv' ? 'name' : 'title'] = c.title;
    Lampa.Activity.push({url: '', title: c.title, component: 'full', id: c.id, method: c.kind, card: card, source: c.source});
    again(tries == 9 ? 10 : tries + 1, 2, 1200);
  };
  function button(e) {
    var movie = e.data && e.data.movie, page = e.object, card, root, place, b;
    if (e.type != 'complite' || !movie || !page) return;
    card = brief(movie, page); if (page.method) card.kind = page.method == 'tv' ? 'tv' : 'movie';
    post({type: 'film', card: card});
    root = page.activity.render(); place = root.find('.full-start-new__buttons'); if (!place.length) place = root.find('.full-start__buttons');
    if (!place.length || place.find('.mediaris-home').length) return;
    b = $('<div class="full-start__button selector mediaris-home"><svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"><path d="M3 11.5 12 4l9 7.5M5.5 10v10h13V10M12 12.5v5M9.5 15h5"/></svg><span></span></div>');
    b.attr('data-ref', key(card)); b.on('hover:enter', function () { post({type: 'mark', card: card}); });
    place.append(b); M.paint();
  }
  function send(d, live) {
    var list = Array.isArray(M.list) && M.list.length ? M.list : Array.isArray(d.playlist) ? d.playlist : [], at = -1, i;
    list = list.filter(function (x) { return x && x.url; });
    for (i = 0; i < list.length && at < 0; i++) if (same(list[i], d)) at = i;
    list = at < 0 ? [d] : list.slice(); at = Math.max(0, at); list[at] = d;
    var card = {}, a;
    try { a = d.card || Lampa.Activity.active().movie || Lampa.Activity.active().card || {};
      card = brief(a, Lampa.Activity.active()); card.poster = card.picture;
      card.picture = a.backdrop_path ? Lampa.Api.img(a.backdrop_path, 'w780') : a.img || ''; if (card.picture) card.picture = full(card.picture); } catch (e) {}
    M.jobs = {}; M.jobs[++M.last] = list;
    post({type: 'play', id: M.last, at: at, live: live, card: card, items: list.map(plain)});
  }
  function wants(d) { return d && !M.inner && d.launch_player != 'inner' && d.launch_player != 'lampa' && typeof d.url == 'string' && !/youtu\.?be|youtube/.test(d.url) && /^https?:/.test(full(d.url)); }
  M.resolve = function (id, i) {
    var d = (M.jobs[id] || [])[i], done = false;
    function back() { if (!done) { done = true; post({type: 'ready', id: id, i: i, item: d ? plain(d) : null}); } }
    if (d && typeof d.url == 'function') { try { d.url(back); } catch (e) { back(); } } else back();
  };
  M.place = function (id, i, time, duration, begun) {
    var d = (M.jobs[id] || [])[i], t = d && d.timeline;
    if (!d) return;
    if (begun && typeof d.callback == 'function') try { d.callback(); } catch (e) {}
    if (!t || !duration) return;
    t.time = time; t.duration = duration; t.percent = Math.min(100, Math.round(time / duration * 100));
    try { typeof t.handler == 'function' ? t.handler(t.percent, t.time, t.duration) : Lampa.Timeline.update(t); } catch (e) {}
  };
  (function hook() {
    var L = window.Lampa, P = L && L.Player;
    if (!P || !P.listener || !P.playlist) return setTimeout(hook, 100);
    P.listener.follow('create', function (e) {
      if (!wants(e.data)) return;
      e.abort(); M.list = null;
      setTimeout(function () { send(e.data, false); }, 40);
    });
    var list = P.playlist, tv = P.iptv;
    P.playlist = function (l) { M.list = l; return list.apply(this, arguments); };
    if (tv) P.iptv = function (d) { if (!wants(d)) return tv.apply(this, arguments); M.list = null; send(d, true); };
    var began = Date.now(), S = L.Select, A = L.Activity, C = L.Controller, T = function (k) { return L.Lang.translate(k); };
    if (A && A.listener && S && C) A.listener.follow('backward', function (e) {
      if (e.count != 1 || Date.now() < began + 2000) return;
      var was = C.enabled().name;
      S.show({title: T('title_out'), items: [{title: T('title_out_confirm'), out: true}, {title: T('cancel')}],
        onSelect: function (a) { C.toggle(was); if (a.out) leave(); }, onBack: function () { C.toggle(was); }});
    });
    if (L.Listener) L.Listener.follow('full', function (e) { try { button(e); } catch (x) {} });
    (function ready() { if (!window.appready) return setTimeout(ready, 300); books(); var wait;
      if (L.Storage && L.Storage.listener) L.Storage.listener.follow('change', function (e) { if (e.name == 'favorite') { clearTimeout(wait); wait = setTimeout(books, 800); } }); })();
    post({type: 'hello'});
  })();
})();"""


def engine():
    """Движок страниц занимает 40 МБ, поэтому загружается, только когда окно Lampa открывают."""
    global WebKit
    if WebKit is None:
        try:
            gi.require_version("WebKit", "6.0")
            from gi.repository import WebKit as found
            WebKit = found
        except (ValueError, ImportError):
            pass
    return WebKit


def chosen(app):
    """Подключённый сервер Lampac."""
    return next((s for s in app.hub.servers if s.kind == "lampac"), None)


_bus = {"n": 0, "old": None}


def quiet_bus():
    """WebKit на каждый звук страницы заводит в панели GNOME свой «плеер» и не убирает его. Процесс страницы запускаем без доступа
    к шине: звук остаётся, пустые плееры не появляются. Возвращает функцию, которая возвращает доступ остальным."""
    name, done = "DBUS_SESSION_BUS_ADDRESS", [False]
    if not _bus["n"]:
        _bus["old"] = os.environ.get(name)
        os.environ.pop(name, None)  # именно убрать: с неверным адресом защита WebKit аварийно закрывает всю программу
    _bus["n"] += 1

    def back(*_a):
        if not done[0]:
            done[0] = True
            _bus["n"] -= 1
            if not _bus["n"]:
                if _bus["old"] is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = _bus["old"]
        return False
    GLib.timeout_add_seconds(6, back)  # на случай, если страница так и не началась
    return back


_calm = {}


def calm():
    """Общая сессия для роликов и поиска: ничего не хранит на диске и живёт, пока работает программа. Пустая страница-якорь держит её в списках WebKit.
    С отдельной сессией на каждую страницу WebKit изредка аварийно закрывал всю программу (bugs.webkit.org 304518)."""
    if not _calm:
        WebKit = engine()
        _calm["session"] = WebKit.NetworkSession.new_ephemeral()
        _calm["anchor"] = WebKit.WebView(network_session=_calm["session"])
    return _calm["session"]


def retire(web):
    """Закрыть страницу сразу и до конца, не дожидаясь сборки мусора, но не изнутри её собственного сигнала."""
    web.set_is_muted(True)
    web.stop_loading()

    def away():
        if web.get_parent():  # рамка масштаба ещё держит страницу
            web.unparent()
        web.run_dispose()
        return False
    GLib.idle_add(away, priority=GLib.PRIORITY_DEFAULT)


def web(url):
    return url if re.match(r"https?://[^/]", url or "") else ""


class Client(Adw.ApplicationWindow):
    __gtype_name__ = "MxClient"

    def __init__(self, app, server):
        s = app.settings
        super().__init__(application=app, title=f"Lampa - {NAME}", icon_name=APP_ID, default_width=s["client_width"], default_height=s["client_height"],
                         width_request=360, height_request=300, css_classes=["mx-client"])
        self.app, self.server = app, server
        self.root = server.url + "/"
        self.job, self.medias, self.waits, self.told = 0, [], {}, 0
        self.from_full = self.main_hidden = self.talks = False
        self.goal = self.card = None
        self.known, self.known_last = set(), ""
        folder = os.path.join(base.DATA, "lampac")
        self.session = WebKit.NetworkSession.new(folder, os.path.join(base.CACHE, "lampac"))
        self.session.connect("download-started", lambda _s, d: d.cancel())
        self.content = WebKit.UserContentManager()
        self.content.register_script_message_handler("mediaris", None)
        self.content.connect("script-message-received::mediaris", self._message)
        self._script()
        options = WebKit.Settings(enable_developer_extras=False, media_playback_requires_user_gesture=False, enable_smooth_scrolling=True,
                                  enable_back_forward_navigation_gestures=False, user_agent=AGENT)
        self.freed = quiet_bus()
        self.view = WebKit.WebView(network_session=self.session, user_content_manager=self.content, settings=options, zoom_level=s["client_zoom"], vexpand=True)
        dark = Gdk.RGBA()
        dark.parse("#1d1f20")
        self.view.set_background_color(dark)
        self.view.connect("load-changed", self._load)
        self.view.connect("load-failed", self._failed)
        self.view.connect("decide-policy", self._policy)
        self.view.connect("permission-request", lambda _v, r: r.deny() or True)
        self.view.connect("context-menu", lambda *_a: True)
        self.view.connect("web-process-terminated", lambda *_a: self._problem(_("Страница неожиданно закрылась"), ""))
        self.view.connect("close", lambda *_a: self.close())
        self.view.connect("enter-fullscreen", lambda *_a: self.fullscreen() or False)
        self.view.connect("leave-fullscreen", lambda *_a: self.unfullscreen() or False)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=260)
        wait = box(Badge("lampac", 84), Adw.Spinner(width_request=34, height_request=34), label(_("Открываю Lampa…"), "mx-title", xalign=.5),
                   label(consent.short(), "mx-soft", wrap=True, xalign=.5, justify=Gtk.Justification.CENTER, max_width_chars=46), vertical=True, spacing=20,
                   valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, margin_start=20, margin_end=20)
        self.fault = Adw.StatusPage(icon_name="network-error-symbolic")
        self.fault.set_child(box(pill(_("Повторить"), self.home, "suggested-action"), pill(_("Настройки"), self._settings), spacing=10, halign=Gtk.Align.CENTER))
        self.stack.add_named(wait, "wait")
        self.stack.add_named(self.view, "page")
        self.stack.add_named(self.fault, "fault")
        self.head = Adw.HeaderBar(title_widget=Adw.WindowTitle(title="Lampa", subtitle=server.url.split("://")[-1]))
        self.head.pack_start(icon_button("go-previous-symbolic", _("Назад"), self.back))
        self.head.pack_start(icon_button("go-home-symbolic", _("В начало"), self.home))
        more = icon_button("open-menu-symbolic", _("Меню"), lambda: menu_popover(more, self._menu()))
        self.head.pack_end(more)
        self.head.pack_end(icon_button("view-fullscreen-symbolic", _("Весь экран (F11)"), self.toggle_full))
        self.bars = Adw.ToolbarView(content=self.stack)
        self.bars.add_top_bar(self.head)
        self.toasts = Adw.ToastOverlay(child=self.bars)
        self.set_content(self.toasts)
        if s["client_max"]:
            self.maximize()
        self.connect("notify::fullscreened", lambda *_a: self.bars.set_reveal_top_bars(not self.is_fullscreen()))
        self.connect("close-request", self._closing)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        aside = Gtk.GestureClick(button=8, propagation_phase=Gtk.PropagationPhase.CAPTURE)  # боковая кнопка мыши
        aside.connect("pressed", lambda *_a: self.back())
        self.view.add_controller(aside)
        self.links = [(app.player, app.player.connect(n, f)) for n, f in (("media", self._media), ("position", self._position), ("ended", lambda *_a: self.finish()))]
        self.home()

    # ---- страница -------------------------------------------------------------------
    def _script(self):
        """Ключ и язык страница получает до запуска, плеер - сразу после. Скрипт работает только на вашем сервере."""
        token, first = self.server.token, {"language": (base.language if base.language in ("ru", "en", "uk", "pt") else "en", False)}
        if token:
            first["account_email" if "@" in token else "lampac_unic_id"] = (token, True)
        place = urllib.parse.urlsplit(self.root)
        code = SCRIPT.replace("FIRST", json.dumps(first), 1).replace("ORIGIN", json.dumps("{0.scheme}://{0.netloc}".format(place)), 1).replace("MARKED", json.dumps(self._marked()), 1).replace("WORDS[1] : WORDS[0]", f"{json.dumps(_('Убрать с главной'))} : {json.dumps(_('На главную'))}", 1).replace("INNER", json.dumps(self.app.settings["client_player"] == "page"), 1)
        self.content.remove_all_scripts()
        self.content.add_script(WebKit.UserScript.new(code, WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, [f"{place.scheme}://{place.hostname}/*"], None))

    def _marked(self):
        return [r.ref for r in self.app.db.all("SELECT ref FROM lampa WHERE own=1")]

    def film(self, card):
        """Показать страницу фильма: сразу или когда Lampa загрузится."""
        self.goal = card
        if self.talks:
            self.goal = None
            self.run(f"__mediaris.film({json.dumps(card)})")

    def home(self):
        self.talks = False
        self._script()  # список отмеченных фильмов на странице должен быть свежим
        self.stack.set_visible_child_name("wait")
        self.freed()
        self.freed = quiet_bus()
        self.view.load_uri(self.root)

    def back(self):
        self.run("window.Lampa && Lampa.Controller.back()")
        self.view.grab_focus()

    def run(self, code):
        self.view.evaluate_javascript(code, -1, None, None, None, None)

    def _load(self, view, event):
        if event == WebKit.LoadEvent.COMMITTED:
            self.freed()
            answer = view.get_main_resource() and view.get_main_resource().get_response()
            code = answer.get_status_code() if answer else 200
            if code >= 400:
                text = _("На этом сервере нет страницы Lampa. Каталог работает и без неё: раздел «Сеть»") if code == 404 else f"HTTP {code}"
                return self._problem(_("Сервер не показал страницу"), text)
        if event == WebKit.LoadEvent.FINISHED and self.stack.get_visible_child_name() == "wait":
            self.stack.set_visible_child_name("page")
            view.grab_focus()

    def _failed(self, _view, _event, _uri, error):
        self.freed()
        if not error.matches(WebKit.NetworkError.quark(), WebKit.NetworkError.CANCELLED) and error.code != 102:  # 102 - переход прерван нами
            self._problem(_("Сервер не отвечает"), f"{self.server.url}\n{error.message}")
        return True

    def _problem(self, title, text):
        self.fault.set_title(title)
        self.fault.set_description(GLib.markup_escape_text(text))
        self.stack.set_visible_child_name("fault")

    def _policy(self, _view, decision, kind):
        """Окно остаётся на вашем сервере, посторонние ссылки открывает браузер."""
        if kind == WebKit.PolicyDecisionType.RESPONSE:
            return False
        action = decision.get_navigation_action()
        url = action.get_request().get_uri()
        if url.startswith("exit:"):  # так закрываются приложения на приставках
            decision.ignore()
            GLib.idle_add(lambda: self.close() and False)
            return True
        if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION or (not action.get_frame_name() and self._outside(url)):
            if web(url) and action.is_user_gesture():
                Gtk.UriLauncher(uri=url).launch(self, None, None)
            if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION or not self._frame(url):
                decision.ignore()
                return True
        return False

    def _outside(self, url):
        a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(self.root)
        return url != "about:blank" and (a.scheme, a.netloc) != (b.scheme, b.netloc)

    @staticmethod
    def _frame(url):
        """Ролики во вставке страницы: это не уход с сервера."""
        return bool(re.match(r"https://(www\.)?(youtube(-nocookie)?\.com|youtu\.be|player\.vimeo\.com)/", url))

    # ---- кино -------------------------------------------------------------------------
    def _message(self, _manager, value):
        try:
            m = json.loads(value.to_string())
            if m["type"] == "ready":
                wait = self.waits.pop((m["id"], m["i"]), None)
                if wait:
                    wait["item"] = m["item"]
                    wait["event"].set()
            elif m["type"] == "exit":
                GLib.idle_add(lambda: self.close() and False)
            elif m["type"] == "hello":
                self.talks = True
                if self.goal:
                    self.film(self.goal)
            elif m["type"] == "mark":
                card = lampa.clean(m["card"])
                if card:
                    on = lampa.toggle(self.app, card)
                    self.run(f"__mediaris.marked = {json.dumps(self._marked())}; __mediaris.paint()")
                    self.toasts.add_toast(Adw.Toast(title=_("Добавлено на главную") if on else _("Убрано с главной"), timeout=2))
            elif m["type"] == "books":
                lampa.books(self.app, [c for c in map(lampa.clean, m["items"][:60]) if c])
            elif m["type"] == "play":
                self._play(m)
            elif m["type"] == "film":
                self._owned(m["card"])
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            print("lampac:", type(error).__name__, error)

    def fill(self, media, item):
        """Описание со страницы -> то, что понимает проигрыватель. Берём только адреса сети."""
        address, quality = best_quality({k: u for k, u in item["quality"].items() if web(u)}, self.app.settings["lampac_quality"])
        media.uri = web(address or item["url"])
        if not media.uri:
            raise RuntimeError(_("Источник не дал ссылку"))
        media.headers = {str(k): str(v) for k, v in item["headers"].items() if not re.search(r"[\r\n]", f"{k}{v}")}
        marks = [(number(p.get("start"), float), number(p.get("end"), float), "ad" if kind.startswith("ad") else "intro")
                 for kind, spots in item["segments"].items() for p in spots or []]
        media.extra |= {"subs": [(s["url"], "", s["label"]) for s in item["subtitles"] if web(s["url"])], "marks": marks, "quality": quality}

    def _make(self, job, i, item, card, live):
        def late(media):
            fresh = item
            if item["lazy"]:  # ссылку на следующую серию страница узнаёт сама, когда до неё дойдёт очередь
                wait = self.waits[(job, i)] = {"event": threading.Event(), "item": None}
                GLib.idle_add(lambda: self.run(f"__mediaris.resolve({job}, {i})") and False, priority=GLib.PRIORITY_DEFAULT)
                if not wait["event"].wait(45) or not wait["item"]:
                    raise RuntimeError(_("Источник не ответил"))
                fresh = wait["item"]
            self.fill(media, fresh)
        title = item["title"] or card.get("title") or _("Видео")
        sub = card.get("title") if card.get("title") and card["title"] != title else card.get("year") or ""
        media = Media("video", f"lampa://{job}/{i}", title, sub, web(item["picture"]) or web(card.get("picture")), None, item["duration"],
                      extra={"late": late, "fixed": True, "client": self, "place": lambda t, d, seen: self.place(i, d if seen else t, d)})
        if not live and self.app.settings["resume"] and item["time"] > 30 and item["percent"] < 95:
            media.start = item["time"] - 3
        return media

    def _play(self, m):
        w, app = self.app.window, self.app
        self.job, self.told = m["id"], 0
        card = m.get("card") or {}
        self.card = None if m["live"] else lampa.clean(card | {"picture": card.get("poster")})
        self.medias = [self._make(self.job, i, item, card, m["live"]) for i, item in enumerate(m["items"])]
        self.from_full, self.main_hidden = self.is_fullscreen(), self.main_hidden or not w.get_visible()
        app.settings["shuffle"] = False
        other = None if m["live"] else outside.wanted(app)
        if other:
            medias, self.medias = self.medias, []
            return outside.launch(app, other, medias, m["at"])
        app.show_main()
        w.start(self.medias, m["at"])
        if self.from_full:
            w.fullscreen()
        spot = self.medias[m["at"]].start
        if spot:
            GLib.timeout_add(900, lambda: w.stage.say(f"{_('Продолжаю с')} {base.clock(spot)}", 2.2) and False)

    def _owned(self, card):
        """Открыли страницу фильма, а он уже есть дома: говорим об этом один раз."""
        card = lampa.clean(card)
        name = card and f"{card['kind']}:{card['id']}"
        if not card or name in self.known:
            return
        self.known.add(name)

        def got(place, note, go):
            if len(self.known) and self.known_last != name:
                self.known_last = name
                toast = Adw.Toast(title=f"{_('Уже есть у вас')}: {GLib.markup_escape_text(place)}{' · ' + GLib.markup_escape_text(note) if note else ''}", button_label=_("Открыть"), timeout=8)
                toast.connect("button-clicked", lambda *_a: (self.app.show_main(), go()))
                self.toasts.add_toast(toast)
        find.owned(self.app, card["title"], card["year"], card["id"] if card["source"] in ("tmdb", "cub") else "", "", "show" if card["kind"] == "tv" else "movie", got)

    def lighten(self):
        """Временные файлы страницы при открытом окне убирает сам WebKit, вход и закладки остаются."""
        self.session.get_website_data_manager().clear(WebKit.WebsiteDataTypes.DISK_CACHE | WebKit.WebsiteDataTypes.MEMORY_CACHE, 0, None, lambda m, r: m.clear_finish(r))

    def mine(self):
        return self.app.player.current in self.medias

    def place(self, i, time, duration):
        self.run(f"__mediaris.place({self.job}, {i}, {float(time)}, {float(duration)}, false)")
        if self.card and duration > 300:  # короткие ролики - это трейлеры, им на главной не место
            lampa.progress(self.app.db, self.card, time, duration)

    def _position(self, player, _t):
        """Первые секунды пошли: страница отмечает фильм начатым."""
        if player.current is not self.told and self.mine() and player.time > 1:
            self.told = player.current
            self.run(f"__mediaris.place({self.job}, {self.medias.index(player.current)}, {float(player.time)}, {float(player.duration)}, true)")

    def _media(self, player):
        if self.medias and not player.current:
            self.finish()

    def finish(self):
        """Просмотр закончен: возвращаемся на страницу, большое окно уходит, если его не открывали."""
        if not self.medias:
            return
        w, self.medias = self.app.window, []
        if self.card:
            lampa.redraw(self.app)

        def back():
            if w.is_fullscreen():
                w.unfullscreen()
            if self.main_hidden:
                w.set_visible(False)
                self.main_hidden = False
            self.present()
            if self.from_full:
                self.fullscreen()
            self.view.grab_focus()
            return False
        GLib.idle_add(back)

    # ---- окно ---------------------------------------------------------------------------
    def toggle_full(self):
        self.unfullscreen() if self.is_fullscreen() else self.fullscreen()

    def zoom(self, step):
        s = self.app.settings
        s.put("client_zoom", round(min(2.5, max(.5, s["client_zoom"] + step)), 2) if step else 1.0)
        self.view.set_zoom_level(s["client_zoom"])
        self.toasts.dismiss_all()
        self.toasts.add_toast(Adw.Toast(title=f"{_('Размер')}: {round(s['client_zoom'] * 100)} %", timeout=1))

    def _key(self, _c, code, _hard, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if code == Gdk.KEY_F11:
            self.toggle_full()
        elif code == Gdk.KEY_F5 or ctrl and code == Gdk.KEY_r:
            self.home()
        elif ctrl and code in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom(.1)
        elif ctrl and code in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom(-.1)
        elif ctrl and code in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.zoom(0)
        elif ctrl and code in (Gdk.KEY_w, Gdk.KEY_q):
            self.close()
        else:
            return False
        return True

    def _settings(self):
        self.app.show_main()
        self.app.window.show_settings("mx-lampa-symbolic")

    def _menu(self):
        page = self.app.settings["client_player"] == "page"
        return [("view-refresh-symbolic", _("Обновить страницу"), self.home), ("zoom-in-symbolic", _("Крупнее"), lambda: self.zoom(.1)),
                ("zoom-out-symbolic", _("Мельче"), lambda: self.zoom(-.1)), None,
                ("mx-film-symbolic", _("Показывать в плеере Mediaris") if page else _("Показывать в плеере страницы"),
                 lambda: self.app.settings.put("client_player", "app" if page else "page")),
                ("web-browser-symbolic", _("Открыть в браузере"), lambda: Gtk.UriLauncher(uri=self.root).launch(self, None, None)), None,
                ("mx-home-symbolic", _("Главное окно Mediaris"), self.app.show_main), ("emblem-system-symbolic", _("Настройки"), self._settings),
                ("user-trash-symbolic", _("Забыть вход и данные страницы"), self.wipe)]

    def inner(self, on):
        self._script()
        self.run(f"if (window.__mediaris) __mediaris.inner = {json.dumps(on)}")

    def wipe(self):
        self.session.get_website_data_manager().clear(WebKit.WebsiteDataTypes.ALL, 0, None, lambda m, r: (m.clear_finish(r), self.home()))

    def _closing(self, *_a):
        s, app = self.app.settings, self.app
        s["client_max"] = self.is_maximized()
        if not self.is_maximized() and not self.is_fullscreen():
            s["client_width"], s["client_height"] = self.get_width(), self.get_height()
        s.save()
        for thing, link in self.links:
            thing.disconnect(link)
        for wait in self.waits.values():
            wait["event"].set()
        app.client = None
        self.view.try_close()
        if not app.window.get_visible() and not app.player.active:
            GLib.idle_add(app.leave)
        return False


def allowed():
    """WebKit держит страницы в песочнице bwrap. Если система её запретила, он уронил бы всю программу - узнаём заранее."""
    if os.environ.get("WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS") == "1":
        return True
    try:
        return subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"], stderr=subprocess.DEVNULL, timeout=4).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def show(app):
    """Открывает окно Lampa или говорит, чего не хватает."""
    if not base.lampa():
        app.show_main()
        return app.toast(_("Окно Lampa есть, когда язык программы русский или украинский"))
    server = chosen(app)
    if not server:
        app.show_main()
        if app.db.value("SELECT 1 FROM servers WHERE kind='lampac'"):
            app.toast(_("Lampac выключен"), _("Включить"), lambda: (app.settings.put("net_on", True), app.settings.put("lampac_on", True), show(app)))
        else:
            app.window.connect_server({"kind": "lampac", "name": "", "url": "", "extra": {}})
        return
    if not engine():
        app.show_main()
        return app.toast(_("Для этого окна нужен пакет gir1.2-webkit-6.0"), _("Скопировать команду"),
                         lambda: app.window.get_clipboard().set("sudo apt install gir1.2-webkit-6.0"))
    if not app.client and not allowed():
        app.show_main()
        app.toast(_("Система не разрешила отдельное окно, открываю в браузере"))
        return Gtk.UriLauncher(uri=server.url + "/").launch(app.window, None, None)
    if app.client and (app.client.server.url, app.client.server.token) != (server.url, server.token):
        app.client.close()
    if not app.client:
        app.client = Client(app, server)
    app.client.present()
    consent.ask(app, app.client)


def hush():
    """Значок Lampa в меню приложений виден только на тех языках, где она есть."""
    if os.path.exists(ICON):
        with open(ICON) as src:
            text = src.read()
        clean = text.replace("NoDisplay=true\n", "")
        fresh = clean if base.lampa() else clean.rstrip("\n") + "\nNoDisplay=true\n"
        if fresh != text:
            with open(ICON, "w") as out:
                out.write(fresh)


def icon(on=None):
    """Отдельный значок Lampa в меню приложений: есть ли он, поставить или убрать."""
    if os.path.exists(OLD_ICON):
        os.remove(OLD_ICON)
        icon(True)
    if on is None:
        return os.path.exists(ICON)
    if on:
        os.makedirs(os.path.dirname(ICON), exist_ok=True)
        with open(ICON, "w") as out:
            out.write(f"[Desktop Entry]\nType=Application\nName=Lampa\nComment={_('Lampa с вашего сервера в отдельном окне')}\nExec=mediaris --lampa\n"
                      f"Icon={APP_ID}\nTerminal=false\nStartupNotify=true\nCategories=AudioVideo;Video;Player;\n")
    elif os.path.exists(ICON):
        os.remove(ICON)
    return on
