"""Фильмы из Lampa на главной: добавленные кнопкой, начатые и закладки. Хранятся у вас, картинки - с вашего сервера."""
import json
import time

from gi.repository import Gdk, Gtk

from .base import _
from .servers import number
from .ui import Card, box, label, pill, shelf

LIMIT = 40


def ref(kind, ident):
    return f"{'tv' if kind == 'tv' else 'movie'}/{ident}"


def clean(card):
    """Описание со страницы -> только то, что нужно, и только нужного вида. Без номера фильм потом не открыть."""
    ident = str(card.get("id") or "")
    if not ident or len(ident) > 80 or any(c in ident for c in "\r\n\"'<>\\"):
        return None
    title = str(card.get("title") or "").strip()[:200]
    if not title:
        return None
    picture = str(card.get("picture") or "")
    return {"id": ident, "kind": "tv" if card.get("kind") == "tv" else "movie", "title": title, "year": str(card.get("year") or "")[:4],
            "picture": picture if picture.startswith(("/", "http://", "https://")) else "", "rating": round(number(card.get("rating"), float) or 0, 1),
            "source": "".join(c for c in str(card.get("source") or "tmdb") if c.isalnum() or c in "_-")[:30] or "tmdb"}


def save(db, card, **fields):
    """Добавляет или дополняет запись; возвращает её имя."""
    name = ref(card["kind"], card["id"])
    db.run("INSERT OR IGNORE INTO lampa(ref, card, last) VALUES(?,?,?)", name, json.dumps(card), time.time())
    fields["card"] = json.dumps(card)
    db.run(f"UPDATE lampa SET {', '.join(k + '=?' for k in fields)} WHERE ref=?", *fields.values(), name)
    return name


def mine(db, name):
    return bool(db.value("SELECT own FROM lampa WHERE ref=?", name))


def toggle(app, card):
    """Кнопка «На главную»: добавляет или убирает. Возвращает новое состояние."""
    on = not mine(app.db, ref(card["kind"], card["id"]))
    save(app.db, card, own=int(on), hidden=0, last=time.time())
    redraw(app)
    return on


def books(app, cards):
    """Закладки Lampa: приводим в соответствие с тем, что сейчас на странице."""
    db, old = app.db, {r.ref for r in app.db.all("SELECT ref FROM lampa WHERE book>0")}
    new, count = set(), len(cards)
    for i, card in enumerate(cards):
        name = ref(card["kind"], card["id"])
        if name not in new:
            new.add(name)
            save(db, card, book=count - i)
    for name in old - new:
        db.run("UPDATE lampa SET book=0 WHERE ref=?", name)
    if old != new:
        redraw(app)


def progress(db, card, position, duration):
    done = duration and position > duration * .95
    save(db, card, position=0 if done else position, duration=duration, last=time.time())


def rows(app):
    """Начатые, потом добавленные руками, потом закладки. Убранное с главной не возвращается."""
    book = "OR book>0" if app.settings["lampa_books"] else ""
    return app.db.all(f"SELECT * FROM lampa WHERE hidden=0 AND (own=1 OR position>60 {book}) ORDER BY position>60 DESC, own DESC, "
                      f"CASE WHEN own=1 OR position>60 THEN last ELSE book END DESC LIMIT {LIMIT}")


def redraw(app):
    if app.window:
        app.window.pages["home"].refresh()


def open_film(app, card):
    """Фильм открывается в окне Lampa, а если окно не нужно или его нет - своей страницей в программе."""
    from .client import chosen, engine
    from .network import open_item
    server = chosen(app)
    if server and card["source"] in ("tmdb", "cub") and card["id"].isdigit() and (not app.settings["lampa_window"] or not engine()):
        return open_item(app, server.item(id=("t" if card["kind"] == "tv" else "m") + card["id"], type="show" if card["kind"] == "tv" else "movie", title=card["title"]))
    app.show_client()
    if app.client:
        app.client.film(card)


def from_item(item, server):
    """Фильм со страницы встроенного каталога Lampac."""
    ident = str(item["id"])
    show = item["type"] != "movie"
    picture = str(item.cover or "")
    if picture.startswith(server.url) and "/t/p/" in picture:  # ключ сервера в базу не попадает
        picture = "/" + picture.split("/t/p/", 1)[1].split("/", 1)[-1].split("?")[0]
    return clean({"id": ident[1:].split("-")[0], "kind": "tv" if show else "movie", "title": item.title, "year": item.year, "picture": picture, "rating": item.rating})


def make_card(app, row, server):
    card = json.loads(row.card)

    def drop():
        app.db.run("UPDATE lampa SET own=0, position=0, hidden=1 WHERE ref=?", row.ref)
        redraw(app)
        app.toast(_("Убрано с главной"), _("Вернуть"), lambda: (app.db.run("UPDATE lampa SET own=?, position=?, hidden=0 WHERE ref=?", row.own, row.position, row.ref), redraw(app)))
    out = Card(app, 150, 2 / 3, "mx-film-symbolic", fixed=True,
               menu=lambda _r: [("media-playback-start-symbolic", _("Открыть"), lambda: open_film(app, card)), None, ("list-remove-symbolic", _("Убрать с главной"), drop)])
    picture = card["picture"]
    if picture.startswith("/"):
        picture = server.picture(picture, "w342") if server else ""
    part = row.position / row.duration if row.duration and row.position > 60 else 0
    out.put(row, picture, card["title"], card["year"], part, f"{card['rating']:.1f}" if card["rating"] else "")
    out.set_cursor(Gdk.Cursor.new_from_name("pointer"))
    out.set_focusable(True)
    click = Gtk.GestureClick(button=1)
    click.connect("released", lambda *_a: open_film(app, card))
    out.add_controller(click)
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _c, code, _n, _s: code in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and (open_film(app, card) or True))
    out.add_controller(keys)
    return out


def make_shelf(app):
    """Содержимое раздела главной или None, если Lampac не подключён."""
    from .client import chosen
    server = chosen(app)
    if not server:
        return None
    found = rows(app)
    if found:
        return shelf([make_card(app, r, server) for r in found])
    text = box(label(_("Соберите здесь свои фильмы"), "mx-title"),
               label(_("На странице фильма в Lampa нажмите «На главную». Начатые фильмы и закладки появятся сами."), "mx-soft", wrap=True), vertical=True, spacing=4, hexpand=True,
               valign=Gtk.Align.CENTER)
    return box(Gtk.Image(icon_name="mx-lampa-symbolic", pixel_size=40, css_classes=["mx-ink-video"]), text, pill(_("Открыть Lampa"), app.show_client), spacing=18, classes=["mx-tile"])
