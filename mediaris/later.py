"""«Буду смотреть»: свой список фильмов и сериалов с любого сервера. У сериалов программа сама замечает новые серии."""
import json
import time

from gi.repository import Gio, GLib

from .base import _
from .hub import ask
from .net import NetError
from .servers import Item

EVERY = 6 * 3600   # не чаще раза в шесть часов на один сериал
SPARE = ("similar", "cast", "crew", "tubes", "stills", "clips", "money")
KINDS = ("movie", "show", "video")
watchers = []


def subject(app, item):
    """Что класть в список: серия и сезон превращаются в свой сериал."""
    if item["type"] in ("episode", "season") and item.showid:
        server = app.hub.get(item["server"])
        return server.item(id=item.showid, type="show", title=item.show, cover="", back=item.back, wide=item.back or item.wide) if server else None
    return item if item["type"] in KINDS else None


def has(app, item):
    item = subject(app, item)
    return bool(item) and bool(app.db.one("SELECT 1 FROM later WHERE ref=?", item.ref))


def changed():
    for call in list(watchers):
        call()


def remember(app, item):
    """Описание в списке становится полнее, когда открыли страницу фильма."""
    app.db.run("UPDATE later SET item=? WHERE ref=?", json.dumps({k: v for k, v in item.items() if k not in SPARE}), item.ref)


def toggle(app, item):
    """Добавить или убрать; возвращает, есть ли теперь в списке."""
    item = subject(app, item)
    if not item:
        return False
    if has(app, item):
        app.db.run("DELETE FROM later WHERE ref=?", item.ref)
        on = False
    else:
        app.db.run("INSERT INTO later(ref, server, item, added) VALUES(?,?,?,?)", item.ref, item["server"],
                   json.dumps({k: v for k, v in item.items() if k not in SPARE}), time.time())
        check(app, only=item.ref)
        on = True
    changed()
    return on


def done(app, item):
    """Фильм досмотрен - в списке ему больше нечего делать. Сериал остаётся: у него выходят серии."""
    if item["type"] in ("movie", "video") and has(app, item):
        app.db.run("DELETE FROM later WHERE ref=?", item.ref)
        changed()


def seen(app, item):
    """Страницу открыли - отметка «новая серия» больше не нужна."""
    if app.db.one("SELECT 1 FROM later WHERE ref=? AND fresh=1", item.ref):
        app.db.run("UPDATE later SET fresh=0 WHERE ref=?", item.ref)
        changed()


def rows(app, server=None):
    """Список: сначала те, где вышло новое, потом недавно добавленные. Серверы, которых сейчас нет, пропускаем."""
    out = []
    for r in app.db.all("SELECT * FROM later ORDER BY fresh DESC, added DESC"):
        if app.hub.get(r.server) and (server is None or r.server == server.id):
            out.append((Item(json.loads(r.item)), bool(r.fresh), r.ahead or ""))
    return out


def date_text(date):
    return ".".join(reversed(date.split("-")))


def note(item, fresh, ahead):
    """Подпись под карточкой: что вышло или когда ждать."""
    if ahead:
        number_, _comma, date = ahead.partition(",")
        if date > time.strftime("%Y-%m-%d"):
            return f"{number_} · {date_text(date)}" if number_ else f"{_('Выйдет')} {date_text(date)}"
    return _("Вышел") if fresh and item["type"] != "show" else ""


def cards(app, server=None, width=150):
    from .network import make_card, note_of
    out = []
    for item, fresh, ahead in rows(app, server):
        item = Item(item, quality=(_("Новая серия") if item["type"] == "show" else _("Вышел")) if fresh else item.quality)
        card = make_card(app, item, width)
        text = note(item, fresh, ahead) or note_of(item)
        card.note.set_label(text)
        card.note.set_visible(bool(text))
        out.append(card)
    return out


# ---- новые серии ------------------------------------------------------------------
def latest(server, item):
    """(номер последней вышедшей серии, её название, «2×05,2027-01-14» - что будет дальше). Ходит в сеть."""
    if server.kind == "lampac":
        m = server.tmdb(f"{'tv' if item['type'] == 'show' else 'movie'}/{str(item['id'])[1:]}")
        if item["type"] != "show":
            date = m.get("release_date") or ""
            return int(bool(date) and date <= time.strftime("%Y-%m-%d")), "", f",{date}" if date else ""
        last, after = m.get("last_episode_to_air") or {}, m.get("next_episode_to_air") or {}
        number_ = lambda e: (e.get("season_number") or 0) * 1000 + (e.get("episode_number") or 0)
        ahead = f"{after['season_number']}×{after['episode_number']:02},{after['air_date']}" if after.get("air_date") and after.get("season_number") and after.get("episode_number") else ""
        return number_(last), last.get("name") or "", ahead
    if item["type"] != "show":
        return 1, "", ""
    last = max(server.children(item), key=lambda e: (e.season or 0) * 1000 + (e.episode or 0), default=None)
    return ((last.season or 0) * 1000 + (last.episode or 0), last.title or "", "") if last else (0, "", "")


def check(app, only="", force=False):
    """Спросить серверы о новых сериях. Молча: нет связи - спросим в другой раз."""
    now = time.time()
    due = [r for r in app.db.all("SELECT * FROM later WHERE ref=? OR ?=''", only, only) if app.hub.get(r.server) and (force or now - r.checked > EVERY)]
    if not due:
        return

    def work():
        out = []
        for r in due:
            try:
                out.append((r, latest(app.hub.get(r.server), Item(json.loads(r.item)))))
            except (NetError, ValueError, KeyError, TypeError, AttributeError):
                continue
        return out

    def got(found):
        news = []
        for r, (number_, title, ahead) in found:
            new = r.last >= 0 and number_ > r.last  # при первой проверке только запоминаем, где сериал сейчас
            app.db.run("UPDATE later SET last=?, ahead=?, checked=?, fresh=max(fresh, ?) WHERE ref=?", max(number_, r.last), ahead, now, int(new), r.ref)
            if new:
                news.append((Item(json.loads(r.item)), number_, title))
        if found:
            changed()
        tell(app, news)
    ask(app, work, got, lambda _e: None)


def tell(app, news):
    if not news or not app.settings["later_tell"]:
        return
    first, number_, title = news[0]
    if len(news) > 1:
        say = Gio.Notification.new(_("Вышло новое из вашего списка"))
        say.set_body(", ".join(item.title or "" for item, _n, _t in news[:5]))
        say.set_default_action("app.show")
    else:
        show = first["type"] == "show"
        say = Gio.Notification.new(f"{_('Новая серия')}: {first.title}" if show else f"{_('Вышел')}: {first.title}")
        say.set_body(f"{number_ // 1000}×{number_ % 1000:02}" + (f" · {title}" if title else "") if show else _("Фильм из вашего списка"))
        say.set_default_action_and_target("app.film", GLib.Variant("s", first.ref))
    app.tell("later", say, 60)


def open_ref(app, ref):
    """Щелчок по уведомлению."""
    from .network import open_item
    row = app.db.one("SELECT * FROM later WHERE ref=?", ref)
    app.show_main()
    if row and app.hub.get(row.server):
        app.window.go("net")
        open_item(app, Item(json.loads(row.item)))
