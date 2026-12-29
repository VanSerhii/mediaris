"""Чужие плееры: VLC, mpv, Celluloid и всё, что в системе умеет открывать видео.
Адрес, место, субтитры и подписи передаём так, как понимает каждый. Обратно узнаём место остановки: у mpv через его сокет, у остальных через MPRIS."""
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID
from .base import _
from .ui import scrolled

KINDS = ("celluloid", "vlc", "mpv")  # celluloid раньше: в его ключах тоже есть mpv
FIELD = re.compile(r"^%[uUfF]$")
BUS = "org.mpris.MediaPlayer2."


def kind(ident):
    ident = ident.lower()
    return next((k for k in KINDS if k in ident), "")


def players():
    """[(ключ, название, Gio.AppInfo)] - установленные видеоплееры. Браузеры и редакторы видео тоже открывают mp4, но плеерами себя не называют."""
    found = {}
    for sort in ("video/mp4", "video/x-matroska", "video/mpeg"):
        for a in Gio.AppInfo.get_all_for_type(sort):
            ident = a.get_id() or ""
            if not ident or ident in found or ident.startswith(APP_ID) or not a.should_show():
                continue
            if "Player" in (a.get_categories() or "").split(";") or kind(ident):
                found[ident] = (ident, a.get_display_name(), a)
    return sorted(found.values(), key=lambda p: (not kind(p[0]), p[1].casefold()))


def options():
    """Для списка в настройках."""
    return [("app", _("Плеер Mediaris")), *((ident, name) for ident, name, _a in players())]


def pick(ident):
    return next((p for p in players() if p[0] == ident), None)


def command(exe, ident, uri, title="", spot=0.0, headers=None, subs=(), gate=""):
    """Строка запуска: берём свою у программы и ставим ключи перед адресом."""
    headers = dict(headers or {})
    agent, refer = (next((headers.pop(k) for k in list(headers) if k.lower() == name), "") for name in ("user-agent", "referer"))
    before, after, sort = [], [], kind(ident)
    clean = " ".join(title.split())
    if sort in ("mpv", "celluloid"):
        lead = "--" if sort == "mpv" else "--mpv-"
        put = lambda k, v: before.append(f"{lead}{k}={v}")
        if spot > 5:
            put("start", f"{spot:.1f}")
        if clean:
            put("force-media-title", clean)
        if agent:
            put("user-agent", agent)
        if refer:
            put("referrer", refer)
        for k, v in headers.items():
            put("http-header-fields-append", f"{k}: {v}")
        for s in subs:
            put("sub-files-append", s)
        if gate and sort == "mpv":
            put("input-ipc-server", gate)
    elif sort == "vlc":
        before += ["--no-one-instance", "--play-and-exit"]
        after += [f":start-time={spot:.1f}"] if spot > 5 else []
        after += [f":meta-title={clean}"] if clean else []
        after += [f":http-user-agent={agent}"] if agent else []
        after += [f":http-referrer={refer}"] if refer else []
        after += [f":input-slave={'#'.join(s if '://' in s else GLib.filename_to_uri(s, None) for s in subs)}"] if subs else []
    ok, argv = GLib.shell_parse_argv(exe)
    out, put_ = [], False
    for word in argv:
        if FIELD.match(word):
            if put_:
                continue
            put_ = True
            edge = next((i for i, w in enumerate(out) if w in ("--", "@@", "@@u")), len(out))
            out[edge:edge] = before
            out += [uri, *after]
        elif not re.match(r"^%[a-zA-Z]$", word) and not (sort == "vlc" and word == "--started-from-file"):
            out.append(word)
    return out if put_ else [*out, *before, uri, *after]


def left(ident, headers):
    """Какие заголовки источника этому плееру не передать: без них часть ссылок не откроется."""
    names = {k.lower() for k in headers or {}}
    return names if not kind(ident) else names - {"user-agent", "referer"} if kind(ident) == "vlc" else set()


# ---- выбор -------------------------------------------------------------------------------
def wanted(app):
    """Какой чужой плеер сейчас просят: разово из меню или всегда по настройке. None - свой."""
    once, app.once = getattr(app, "once", None), None
    if once and once[1] > time.time():
        return None if once[0] == "app" else pick(once[0])
    ident = app.settings["film_player"]
    if ident == "app":
        return None
    found = pick(ident)
    if not found:
        app.settings.put("film_player", "app")
        app.toast(_("Выбранного плеера больше нет, показываю в своём"))
    return found


def ask(app, play):
    """«Открыть в другом плеере»: список установленных, один раз."""
    d = Adw.Dialog(title=_("Чем открыть"), content_width=420)
    listing = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE, margin_start=16, margin_end=16, margin_top=6, margin_bottom=20)
    found = players()
    for ident, name, info in [("app", _("Плеер Mediaris"), None), *found]:
        row = Adw.ActionRow(title=GLib.markup_escape_text(name), activatable=True)
        icon = Gtk.Image(pixel_size=32, icon_name=APP_ID) if not info else Gtk.Image(pixel_size=32, gicon=info.get_icon() or Gio.ThemedIcon.new("video-x-generic"))
        row.add_prefix(icon)
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))

        def go(_r, ident=ident):
            d.close()
            app.once = (ident, time.time() + 180)  # для Lampac между выбором и запуском ещё список источников
            play()
        row.connect("activated", go)
        listing.append(row)
    if not found:
        listing.append(Adw.ActionRow(title=_("Других плееров в системе нет"), subtitle=_("Установите, например, VLC или mpv из «Приложений», и они появятся здесь")))
    view = Adw.ToolbarView(content=scrolled(listing, propagate_natural_height=True))
    view.add_top_bar(Adw.HeaderBar())
    d.set_child(view)
    d.present(app.window)


# ---- запуск --------------------------------------------------------------------------------
def launch(app, player, medias, at):
    """Открывает фильм в чужом плеере. Ссылку узнаём в стороне: у Lampac она появляется только перед показом."""
    ident, name, info = player
    media = medias[at]
    if app.player.active and not app.player.paused:
        app.player.pause()
    app.toast(f"{_('Открываю')}: {name}…")
    around = Gdk.Display.get_default().get_app_launch_context()
    around.set_timestamp(Gdk.CURRENT_TIME)
    token = around.get_startup_notify_id(info, []) or ""

    def work():
        try:
            if "late" in media.extra:
                media.extra["late"](media)
            uri, spot = media.uri, media.start
            if "make" in media.extra:
                uri, _shift = media.extra["make"](spot)
                spot = 0
            subs = [s[0] for s in media.extra.get("subs") or [] if s and s[0]]
            server = media.extra.get("server")
            if server and "late" not in media.extra:
                try:
                    subs = [s[0] for s in server.extras(media.extra["net"])[0] if s and s[0]]
                except Exception:  # без субтитров фильм всё равно пойдёт
                    pass
            gate = os.path.join(GLib.get_user_runtime_dir(), "mediaris", f"mpv-{time.monotonic_ns()}") if kind(ident) == "mpv" else ""
            if gate:
                os.makedirs(os.path.dirname(gate), mode=0o700, exist_ok=True)
            if "://" not in uri:
                uri = GLib.filename_to_uri(uri, None)
            line = command(info.get_commandline() or "", ident, uri, media.title if not media.subtitle or media.kind == "movie" else f"{media.title} · {media.subtitle}", spot, media.headers, subs[:12], gate)
            room = {**os.environ, **({"XDG_ACTIVATION_TOKEN": token, "DESKTOP_STARTUP_ID": token} if token else {})}
            for odd in ("PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "GSK_RENDERER"):
                room.pop(odd, None)
            job = subprocess.Popen(line, env=room, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as problem:
            error = str(problem) or type(problem).__name__
            GLib.idle_add(lambda: app.toast(f"{name}: {error}") and False)
            return
        if left(ident, media.headers):
            GLib.idle_add(lambda: app.toast(_("Этому источнику нужны особые данные, которые плеер не принимает. Если фильм не пойдёт, откройте его в Mediaris, mpv или VLC")) and False)
        Follow(app, player, medias, at, uri, job, gate).run()
    threading.Thread(target=work, name="outside", daemon=True).start()


class Follow:
    """Следит за чужим плеером, пока он открыт, и переносит место остановки к себе и на сервер."""

    STEP = 4

    def __init__(self, app, player, medias, at, uri, job, gate):
        self.app, self.player, self.medias, self.at = app, player, medias, at
        self.media, self.uri, self.job, self.gate = medias[at], uri, job, gate
        self.time, self.length, self.heard = 0.0, 0.0, 0.0
        self.over = False
        self.leap = 0 if kind(player[0]) else self.media.start

    def run(self):
        began, silent, last, bus = time.monotonic(), 0, None, None
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            pass
        while True:
            for _i in range(self.STEP * 2):  # закрытие окна замечаем сразу, место спрашиваем реже
                time.sleep(.5)
                if self.job.poll() is not None and self.gate:
                    break
            got = self.ask_mpv() if self.gate else self.ask_bus(bus)
            alive = self.job.poll() is None
            if got == "other":  # человек открыл там что-то другое
                break
            if got:
                silent = 0
                now, self.length = got[0], got[1] or self.length
                if last is not None and 0 < now - last < self.STEP * 4:
                    self.heard += now - last
                last = now
                if now > 0:
                    self.time = now
                    GLib.idle_add(self.save)
            else:
                silent += 1
            if self.gate and not alive or not alive and silent > 1 and time.monotonic() - began > 15:
                break
        code = self.job.poll()
        if code is not None and self.length > 60 and self.length - self.time < self.STEP * 2 + 2:  # закрылся на последних секундах - фильм кончился сам
            self.time, self.over = self.length, True
            GLib.idle_add(self.save)
        if self.gate:
            try:
                os.unlink(self.gate)
            except OSError:
                pass
        GLib.idle_add(self.end, code)

    # ---- где сейчас ------------------------------------------------------------
    def ask_mpv(self):
        out = []
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1.5)
                s.connect(self.gate)
                for i, name in enumerate(("time-pos", "duration"), 1):
                    s.sendall(json.dumps({"command": ["get_property", name], "request_id": i}).encode() + b"\n")
                text = b""
                while text.count(b'"request_id"') < 2:
                    piece = s.recv(65536)
                    if not piece:
                        break
                    text += piece
            for line in text.decode("utf-8", "replace").splitlines():
                found = json.loads(line)
                if found.get("request_id") in (1, 2):
                    out.append((found["request_id"], found.get("data") or 0))
        except (OSError, ValueError):
            return None
        out = dict(out)
        return (float(out[1]), float(out.get(2) or 0)) if out.get(1) else None

    def ask_bus(self, bus):
        """MPRIS: плеер сам говорит, что и где играет."""
        if not bus:
            return None
        call = lambda name, path, face, what, args, kind_: bus.call_sync(name, path, face, what, args, GLib.VariantType.new(kind_), Gio.DBusCallFlags.NO_AUTO_START, 900, None).unpack()[0]
        try:
            names = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames", None, "(as)")
            word = kind(self.player[0]) or self.player[0].removesuffix(".desktop").split(".")[-1].lower()
            for name in names:
                if not name.startswith(BUS) or word not in name.lower():
                    continue
                get = lambda what: call(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (BUS + "Player", what)), "(v)")
                about = get("Metadata")
                url = str(about.get("xesam:url") or "")
                if url and self.uri and tail(url) != tail(self.uri):
                    if self.time:
                        return "other"
                    continue
                if get("PlaybackStatus") == "Stopped":
                    return None
                at, whole = get("Position") / 1e6, (about.get("mpris:length") or 0) / 1e6
                if self.leap > 5 and whole:  # ключа для места у плеера нет - перематываем сами, один раз
                    leap, self.leap = self.leap, 0
                    if at < leap:
                        bus.call_sync(name, "/org/mpris/MediaPlayer2", BUS + "Player", "Seek", GLib.Variant("(x)", (int((leap - at) * 1e6),)), None, Gio.DBusCallFlags.NO_AUTO_START, 900, None)
                        return None
                return at, whole
        except (GLib.Error, TypeError, AttributeError):
            pass
        return None

    # ---- запомнить -------------------------------------------------------------
    def save(self):
        if self.length > 60 and self.time > 5:
            self.app._place(self.media, self.time, self.length)
        return False

    def end(self, code):
        app, m = self.app, self.media
        if code not in (0, None) and not self.time:
            app.toast(f"{self.player[1]}: {_('фильм не открылся')}")
        whole = self.length > 60 and self.time > self.length * .95
        if self.heard > 3:
            app.db.listened("video", m.ref or "", m.title, m.subtitle, self.heard)
        if self.time > 5 and self.length > 60 and m.extra.get("server") and m.extra.get("net"):
            app.hub._send({"server": m.extra["server"], "item": m.extra["net"], "length": self.length}, "stopped", self.time)
            if whole:
                app.hub.whole(m)
        if app.window:
            app.window.refresh_page()
        if self.over and app.settings["autonext"] and self.at + 1 < len(self.medias):
            launch(app, self.player, self.medias, self.at + 1)
        return False


def tail(url):
    """Адреса сравниваем без ключей и способа записи: плеер может записать их по-своему."""
    return urllib.parse.unquote(url).split("?")[0].removeprefix("file://").rstrip("/")
