"""Умные плейлисты: человек задаёт правила, а песни подбираются сами каждый раз, когда список открывают."""
import json
import time

from gi.repository import Adw, GLib, Gtk

from .base import _, fold, plural, span
from .ui import icon_button

LOSSLESS = "codec IN ('FLAC','WAV','ALAC','APE','WV','AIFF','AIF','DSF','DFF','TTA')"


def fields():
    """поле: (название, вид значения, [(условие, название)])"""
    text = [("has", _("содержит")), ("is", _("точно")), ("not", _("не содержит"))]
    count = [("more", _("не меньше")), ("less", _("не больше"))]
    days = [("in", _("не раньше, дней назад")), ("out", _("раньше, дней назад"))]
    return {"genre": (_("Жанр"), "genre", text), "artist": (_("Исполнитель"), "text", text), "album": (_("Альбом"), "text", text), "title": (_("Название"), "text", text),
            "year": (_("Год"), "number", count), "plays": (_("Сколько раз слушали"), "number", count), "last": (_("Когда слушали"), "number", days), "added": (_("Когда добавлено"), "number", days),
            "minutes": (_("Длительность в минутах"), "number", count), "fav": (_("Любимое"), "none", [("yes", _("да")), ("no", _("нет"))]), "pure": (_("Без потерь"), "none", [("yes", _("да")), ("no", _("нет"))])}


def orders():
    return [("random", _("Каждый раз по-новому")), ("plays", _("Сначала частые")), ("last", _("Сначала давно не игравшие")), ("added", _("Сначала новые")), ("year", _("По году")), ("artist", _("По исполнителю"))]


BY = {"random": "random()", "plays": "plays DESC, last DESC", "last": "last, plays DESC", "added": "added DESC", "year": "year, artist COLLATE NOCASE, album, disc, track", "artist": "artist COLLATE NOCASE, year, album, disc, track"}
USUAL = {"rules": [["last", "out", 90], ["plays", "more", 2]], "every": True, "order": "random", "limit": 50}


def rule(field, how, value):
    """Одно правило -> (условие SQL, значения)."""
    now = time.time()
    if field in ("genre", "artist", "album", "title"):
        words, name = fold(value), "genre" if field == "genre" else field
        if not words:
            return "1", []
        if field == "artist":
            name = "artist || ' ' || albumartist" if how != "is" else "artist"
        return {"has": f"fold({name}) LIKE ?", "not": f"fold({name}) NOT LIKE ?", "is": f"fold({name})=?"}[how], [words if how == "is" else f"%{words}%"]
    if field in ("fav", "pure"):
        good = "fav>0" if field == "fav" else LOSSLESS
        return good if how == "yes" else f"NOT ({good})", []
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "1", []
    if field in ("last", "added"):
        edge = now - number * 86400
        return (f"{field}>=?" if how == "in" else f"{field}>0 AND {field}<?" if field == "last" else f"{field}<?"), [edge]
    name = "duration/60.0" if field == "minutes" else field
    return f"{name}{'>=' if how == 'more' else '<='}?" + (" AND year>0" if field == "year" else ""), [number]


def songs(db, plan):
    """Песни по правилам. Незнакомые правила из более новой версии пропускаются."""
    db.con.create_function("fold", 1, lambda t: fold(t or ""), deterministic=True)
    parts, args = [], []
    for field, how, value in plan.get("rules") or []:
        try:
            sql, more = rule(field, how, value)
        except KeyError:
            continue
        parts.append(f"({sql})")
        args += more
    where = (" AND " if plan.get("every", True) else " OR ").join(parts) or "1"
    limit = int(plan.get("limit") or 0)
    return db.all(f"SELECT * FROM tracks WHERE {where} ORDER BY {BY.get(plan.get('order'), BY['random'])} LIMIT ?", *args, limit if limit > 0 else -1)


def words(plan):
    """Правила одной строкой."""
    names, out = fields(), []
    for field, how, value in plan.get("rules") or []:
        if field in names:
            title, kind, hows = names[field]
            out.append(f"{title}: {dict(hows).get(how, '')}" + ("" if kind == "none" else f" {value}"))
    return (f" {_('и')} " if plan.get("every", True) else f" {_('или')} ").join(out)


def read(row):
    try:
        return {**USUAL, **json.loads(row.plan)}
    except ValueError:
        return dict(USUAL)


def smart_page(app, ident):
    from .pages import list_page
    row = app.db.one("SELECT * FROM smart WHERE id=?", ident)
    if not row:
        return None
    kept = {}

    def load():
        fresh = app.db.one("SELECT * FROM smart WHERE id=?", ident)
        plan = read(fresh) if fresh else USUAL
        mark = json.dumps(plan)
        if plan["order"] == "random" and kept.get("mark") == mark:  # пока страница открыта, список не прыгает
            return kept["rows"]
        kept.update(mark=mark, rows=songs(app.db, plan))
        return kept["rows"]
    page = list_page(app, row.name, load, words(read(row)), "mx-smart-symbolic", tools=[
        ("document-edit-symbolic", _("Изменить правила"), lambda: Editor(app, ident).present(app.window)), ("view-refresh-symbolic", _("Подобрать заново"), lambda: (kept.clear(), page.refresh())),
        ("mx-queue-symbolic", _("Сохранить как обычный плейлист"), lambda: app.window.new_playlist([r["path"] for r in load()], row.name)),
        ("user-trash-symbolic", _("Удалить плейлист"), lambda: remove(app, ident))])
    page.smart = ident
    return page


def remove(app, ident):
    row = app.db.one("SELECT * FROM smart WHERE id=?", ident)
    app.db.run("DELETE FROM smart WHERE id=?", ident)
    app.window.fill_playlists()
    app.window.navs["music"].pop()

    def back():
        app.db.insert("smart", id=row.id, name=row.name, plan=row.plan, created=row.created)
        app.window.fill_playlists()
    app.toast(f"{_('Удалён плейлист')} «{row.name}»", _("Вернуть"), back)


class Editor(Adw.PreferencesDialog):
    """Правила умного плейлиста. Внизу сразу видно, сколько песен подошло."""
    __gtype_name__ = "MxSmartEditor"

    def __init__(self, app, ident=0):
        super().__init__(title=_("Умный плейлист"), content_width=app.window.fitted(680, True), content_height=app.window.fitted(680))
        self.app, self.ident = app, ident
        row = app.db.one("SELECT * FROM smart WHERE id=?", ident) if ident else None
        self.plan = json.loads(json.dumps(read(row) if row else USUAL))
        self.rows, self.wait = [], 0
        page = Adw.PreferencesPage()
        top = Adw.PreferencesGroup()
        self.name = Adw.EntryRow(title=_("Название"), text=row.name if row else "")
        top.add(self.name)
        self.group = Adw.PreferencesGroup(title=_("Какие песни брать"))
        self.every = Adw.ComboRow(title=_("Подходит, если выполнено"), model=Gtk.StringList.new([_("каждое правило"), _("хотя бы одно")]), selected=0 if self.plan["every"] else 1)
        self.every.connect("notify::selected", lambda *_a: self._put("every", not self.every.get_selected()))
        self.group.add(self.every)
        self.more = Adw.ButtonRow(title=_("Ещё правило"), start_icon_name="list-add-symbolic")
        self.more.connect("activated", lambda *_a: (self.plan["rules"].append(["genre", "has", ""]), self.fill()))
        how = Adw.PreferencesGroup(title=_("Что получится"))
        names = orders()
        order = Adw.ComboRow(title=_("Порядок"), model=Gtk.StringList.new([t for _k, t in names]), selected=next((i for i, (k, _t) in enumerate(names) if k == self.plan["order"]), 0))
        order.connect("notify::selected", lambda r, _p: self._put("order", names[r.get_selected()][0]))
        limits = [25, 50, 100, 200, 500, 0]
        limit = Adw.ComboRow(title=_("Сколько песен"), model=Gtk.StringList.new([str(n) if n else _("Все") for n in limits]), selected=limits.index(self.plan["limit"]) if self.plan["limit"] in limits else 1)
        limit.connect("notify::selected", lambda r, _p: self._put("limit", limits[r.get_selected()]))
        self.sum = Adw.ActionRow(css_classes=["mx-sumrow"])
        self.sum.add_prefix(Gtk.Image(icon_name="mx-smart-symbolic"))
        for r in (order, limit, self.sum):
            how.add(r)
        last = Adw.PreferencesGroup()
        self.done = Adw.ButtonRow(title=_("Сохранить"))
        self.done.add_css_class("suggested-action")  # свои классы строки не затираем
        self.done.connect("activated", lambda *_a: self.save())
        last.add(self.done)
        for g in (top, self.group, how, last):
            page.add(g)
        self.add(page)
        self.name.connect("changed", lambda *_a: self._look())
        self.fill()

    def _put(self, name, value):
        self.plan[name] = value
        self._look()

    def fill(self):
        for row in self.rows:
            self.group.remove(row)
        self.rows = []
        if self.more.get_parent():
            self.group.remove(self.more)
        for i in range(len(self.plan["rules"])):
            row = self._rule(i)
            self.rows.append(row)
            self.group.add(row)
        self.group.add(self.more)
        self._look()

    def _rule(self, i):
        """Строка: поле, условие, значение."""
        names, now = fields(), self.plan["rules"][i]
        keys = list(names)
        if now[0] not in names:
            now[:] = ["genre", "has", ""]
        _title, kind, hows = names[now[0]]
        row = Adw.PreferencesRow(activatable=False)
        line = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_top=10, margin_bottom=10, margin_start=12, margin_end=8)
        field = Gtk.DropDown(model=Gtk.StringList.new([names[k][0] for k in keys]), selected=keys.index(now[0]), valign=Gtk.Align.CENTER)

        def turn(*_a):
            key = keys[field.get_selected()]
            start = {"last": 30, "added": 30, "year": 2000, "plays": 5, "minutes": 4}.get(key, "")
            self.plan["rules"][i] = [key, names[key][2][0][0], start]
            GLib.idle_add(lambda: self.fill() and False)
        field.connect("notify::selected", turn)
        how = Gtk.DropDown(model=Gtk.StringList.new([t for _k, t in hows]), selected=next((n for n, (k, _t) in enumerate(hows) if k == now[1]), 0), valign=Gtk.Align.CENTER)
        how.connect("notify::selected", lambda d, _p: (now.__setitem__(1, hows[d.get_selected()][0]), self._look()))
        line.append(field)
        line.append(how)
        if kind == "number":
            top = {"year": 2100, "minutes": 600}.get(now[0], 9999)
            value = Gtk.SpinButton.new_with_range(0, top, 1)
            value.set_value(float(now[2] or 0))
            value.connect("value-changed", lambda w: (now.__setitem__(2, w.get_value_as_int()), self._look()))
            line.append(value)
        elif kind != "none":
            value = Gtk.Entry(text=str(now[2] or ""), hexpand=True, max_width_chars=22, valign=Gtk.Align.CENTER)
            value.connect("changed", lambda w: (now.__setitem__(2, w.get_text().strip()), self._look()))
            line.append(value)
            if kind == "genre":
                line.append(self._genres(value))
        line.append(icon_button("user-trash-symbolic", _("Убрать правило"), lambda: (self.plan["rules"].pop(i), self.fill()), ["circular", "flat"]))
        row.set_child(line)
        return row

    def _genres(self, entry):
        """Жанры, которые правда есть в вашей музыке."""
        from .ui import menu_popover
        button = icon_button("pan-down-symbolic", _("Жанры в вашей музыке"), None, ["circular"])
        button.connect("clicked", lambda b: menu_popover(b, [("mx-music-symbolic", f"{g.name} · {g.n}", lambda n=g.name: entry.set_text(n)) for g in self.app.db.genres()[:40]]
                                                         or [("dialog-information-symbolic", _("Жанров в подписях нет"), lambda: None)]))
        return button

    def _look(self):
        if self.wait:
            GLib.source_remove(self.wait)

        def go():
            self.wait = 0
            rows = songs(self.app.db, self.plan)
            self.sum.set_title(f"{plural(len(rows), 'песня', 'песни', 'песен')} · {span(sum(r.duration or 0 for r in rows))}" if rows else _("Ничего не подошло"))
            self.sum.set_subtitle(GLib.markup_escape_text(", ".join(f"{r.artist} - {r.title}" if r.artist else r.title for r in rows[:3])))
            self.done.set_sensitive(bool(self.name.get_text().strip()))
            return False
        self.wait = GLib.timeout_add(180, go)

    def save(self):
        name, plan, db, w = self.name.get_text().strip(), json.dumps(self.plan, ensure_ascii=False), self.app.db, self.app.window
        if not name:
            return
        if self.ident:
            db.run("UPDATE smart SET name=?, plan=? WHERE id=?", name, plan, self.ident)
        else:
            self.ident = db.insert("smart", name=name, plan=plan, created=time.time())
        self.close()
        w.fill_playlists()
        if getattr(w.navs["music"].get_visible_page(), "smart", 0) == self.ident:
            w.navs["music"].pop()
        w.open_smart(self.ident)
