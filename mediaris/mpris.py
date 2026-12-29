"""Управление из панели GNOME, с клавиатуры, наушников и виджета: MPRIS2 и свой интерфейс D-Bus."""
import os
import time

from gi.repository import Gio, GLib

from . import APP_ID, NAME
from .base import cache_path, key

XML = """<node>
<interface name="org.mpris.MediaPlayer2"><method name="Raise"/><method name="Quit"/>
<property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
<property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
<property name="DesktopEntry" type="s" access="read"/><property name="SupportedUriSchemes" type="as" access="read"/>
<property name="SupportedMimeTypes" type="as" access="read"/></interface>
<interface name="org.mpris.MediaPlayer2.Player"><method name="Next"/><method name="Previous"/><method name="Pause"/>
<method name="PlayPause"/><method name="Stop"/><method name="Play"/><method name="Seek"><arg type="x" direction="in"/></method>
<method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
<method name="OpenUri"><arg type="s" direction="in"/></method><signal name="Seeked"><arg type="x"/></signal>
<property name="PlaybackStatus" type="s" access="read"/><property name="LoopStatus" type="s" access="readwrite"/>
<property name="Rate" type="d" access="readwrite"/><property name="Shuffle" type="b" access="readwrite"/>
<property name="Metadata" type="a{sv}" access="read"/><property name="Volume" type="d" access="readwrite"/>
<property name="Position" type="x" access="read"/><property name="MinimumRate" type="d" access="read"/>
<property name="MaximumRate" type="d" access="read"/><property name="CanGoNext" type="b" access="read"/>
<property name="CanGoPrevious" type="b" access="read"/><property name="CanPlay" type="b" access="read"/>
<property name="CanPause" type="b" access="read"/><property name="CanSeek" type="b" access="read"/>
<property name="CanControl" type="b" access="read"/></interface>
<interface name="io.github.VanSerhii.Mediaris"><method name="Love"/><method name="Expand"/>
<method name="Favourites"><arg type="a(ssss)" direction="out"/></method>
<method name="PlayFavourite"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
<method name="Compact"/><method name="Settings"/><method name="PlayAt"><arg type="i" direction="in"/></method>
<method name="Bands"><arg type="ay" direction="out"/><arg type="i" direction="out"/><arg type="i" direction="out"/></method>
<property name="Widget" type="(sdbb)" access="read"/><property name="Colors" type="as" access="read"/>
<property name="Next" type="a(iss)" access="read"/><property name="Programme" type="(sxxsx)" access="read"/>
<property name="Mini" type="b" access="read"/><property name="Loved" type="s" access="read"/>
<property name="Kind" type="s" access="read"/><property name="Wave" type="ad" access="read"/></interface></node>"""
ROOT, PLAYER, OWN = "org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player", APP_ID
PATH = "/org/mpris/MediaPlayer2"


class Mpris:
    def __init__(self, app):
        self.app, self.bus = app, None
        self.last, self._soon = {}, 0
        Gio.bus_own_name(Gio.BusType.SESSION, f"{ROOT}.mediaris", Gio.BusNameOwnerFlags.NONE, self._ready, None, None)
        p = app.player
        for signal in ("media", "state", "queue", "streamtitle"):
            p.connect(signal, lambda *_a: self.changed())
        app.settings.watchers.append(lambda name, _v: name.startswith("widget") and self.changed())
        self._seen = (0.0, 0.0)
        p.connect("position", self._position)

    def _ready(self, bus, _name):
        self.bus = bus
        for interface in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
            bus.register_object(PATH, interface, self._call, self._get, self._set)

    def _position(self, _p, t):
        old, mark = self._seen
        now = time.monotonic()
        rate = 0 if self.app.player.paused else self.app.player.speed
        if self.bus and abs(old + (now - mark) * rate - t) > 1.2:
            self.bus.emit_signal(None, PATH, PLAYER, "Seeked", GLib.Variant("(x)", (int(t * 1e6),)))
        self._seen = (t, now)

    def _call(self, _bus, _sender, _path, interface, method, args, answer):
        app, p, w = self.app, self.app.player, self.app.window
        args, result = args.unpack(), None
        if method in ("Raise", "Expand"):
            app.activate()
            if method == "Expand":
                w.expand()
        elif method == "Quit":
            GLib.idle_add(app.leave)
        elif method == "Next":
            p.next()
        elif method == "Previous":
            w._prev_channel() if p.current and p.current.kind == "channel" else p.previous()
        elif method in ("Pause", "Stop"):
            p.pause()
        elif method == "PlayPause":
            p.toggle()
        elif method == "Play":
            p.resume()
        elif method == "Seek":
            p.skip(args[0] / 1e6)
        elif method == "SetPosition":
            if args[0] == self._track():
                p.seek(args[1] / 1e6)
        elif method == "OpenUri":
            w.open_files([Gio.File.new_for_uri(args[0])])
        elif method == "Love":
            w.love()
        elif method == "Favourites":
            db = app.db
            rows = [("tv", str(r.id), r.name, self._local(r.logo)) for r in db.channels("live", "*fav", limit=8)]
            rows += [("radio", r.uuid, r.name, self._local(r.icon)) for r in
                     db.all("SELECT * FROM stations WHERE fav>0 ORDER BY fav LIMIT 8")]
            result = GLib.Variant("(a(ssss))", (rows,))
        elif method == "Compact":
            app.activate()
            w.toggle_mini()
        elif method == "Settings":
            app.activate()
            if w.mini:
                w.toggle_mini()
            w.show_settings("mx-pip-symbolic")
        elif method == "PlayAt":
            p.play_at(args[0])
        elif method == "Bands":
            result = GLib.Variant("(ayii)", self._bands())
        elif method == "PlayFavourite":
            app.play_favourite(*args)
        answer.return_value(result)

    @staticmethod
    def _local(uri):
        """Виджет сам в сеть не ходит: отдаём только уже скачанный значок."""
        if uri and (uri.startswith("http") or "\n" in uri):
            uri = cache_path("logos", key(uri))
        return uri if uri and os.path.exists(uri) and os.path.getsize(uri) else ""

    def _track(self):
        m = self.app.player.current
        return f"/io/github/VanSerhii/Mediaris/t{key(m.uri)}" if m else "/org/mpris/MediaPlayer2/TrackList/NoTrack"

    def _all(self):
        app, p, s = self.app, self.app.player, self.app.settings
        m, V = p.current, GLib.Variant
        data = {"mpris:trackid": V("o", self._track())}
        title, note = app.window.names() if app.window else ("", "")
        if m:
            data["xesam:title"] = V("s", title)
            data["xesam:artist"] = V("as", [note] if note else [])
            if m.extra.get("album"):
                data["xesam:album"] = V("s", m.extra["album"])
            if p.duration and not m.live:
                data["mpris:length"] = V("x", int(p.duration * 1e6))
            image = self._local(m.cover)
            if image:
                data["mpris:artUrl"] = V("s", Gio.File.new_for_path(image).get_uri())
            if "://" not in m.uri:
                data["xesam:url"] = V("s", Gio.File.new_for_path(m.uri).get_uri())
        repeat = {"off": "None", "one": "Track", "all": "Playlist"}[s["repeat"]]
        loved = app.window.loved() if app.window else None
        return {
            ROOT: {"CanQuit": V("b", True), "CanRaise": V("b", True), "HasTrackList": V("b", False), "Identity": V("s", NAME),
                   "DesktopEntry": V("s", APP_ID), "SupportedUriSchemes": V("as", ["file", "http", "https", "rtsp", "rtmp"]),
                   "SupportedMimeTypes": V("as", ["audio/*", "video/*"])},
            PLAYER: {"PlaybackStatus": V("s", "Stopped" if not m else "Paused" if p.paused else "Playing"),
                     "LoopStatus": V("s", repeat), "Rate": V("d", p.speed), "Shuffle": V("b", s["shuffle"]),
                     "Metadata": V("a{sv}", data), "Volume": V("d", s["volume"] / 100), "Position": V("x", int(p.time * 1e6)),
                     "MinimumRate": V("d", .25), "MaximumRate": V("d", 4.0),
                     "CanGoNext": V("b", p._neighbour(1) is not None), "CanGoPrevious": V("b", bool(m)),
                     "CanPlay": V("b", bool(m)), "CanPause": V("b", bool(m)), "CanSeek": V("b", bool(m and not m.live)),
                     "CanControl": V("b", True)},
            OWN: {**self._extra(), "Mini": V("b", bool(app.window and app.window.mini)), "Kind": V("s", m.kind if m else ""),
                  "Loved": V("s", "" if loved is None else "yes" if loved else "no"), "Wave": V("ad", self._wave())}}

    def _bands(self):
        """Спектр песни целиком для виджета: 16 полос, 15 раз в секунду. Виджет сам идёт по нему за временем."""
        w = self.app.window
        data = w.now.visual.bands if w else None
        if data is None or not len(data):
            return b"", 16, 15
        half = data[:len(data) // 2 * 2].reshape(-1, 2, data.shape[1]).max(1)
        return half.reshape(len(half), 16, -1).mean(2).astype("uint8").tobytes(), 16, 15

    def _extra(self):
        app, p, s, V = self.app, self.app.player, self.app.settings, GLib.Variant
        w = app.window
        colors = [f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}" for r, g, b in (w.colors if w and w.colors else [])]
        after = []
        if p.current and not p.current.live:
            for i in range(p.at + 1, min(len(p.order), p.at + 4)):
                m = p.queue[p.order[i]]
                after.append((i, m.title, m.subtitle))
        now, then = (w.programme, w.programme_next) if w else (None, None)
        return {"Widget": V("(sdbb)", (s["widget_place"], s["widget_opacity"] / 100, s["widget_bars"], s["widget_title"])),
                "Colors": V("as", colors), "Next": V("a(iss)", after),
                "Programme": V("(sxxsx)", (now.title, now.start, now.stop, then.title if then else "", then.start if then else 0)
                               if now else ("", 0, 0, "", 0))}

    def _wave(self):
        w = self.app.window
        wave = w.bar.wave.wave if w else None
        if wave is None:
            return []
        step = len(wave) // 60
        return [round(float(v), 3) for v in wave[:step * 60].sum(1).reshape(60, step).max(1).clip(0, 1)]

    def _get(self, _bus, _sender, _path, interface, name):
        return self._all()[interface].get(name)

    def _set(self, _bus, _sender, _path, _interface, name, value):
        p, value = self.app.player, value.unpack()
        if name == "Volume":
            p.set_volume(value * 100)
        elif name == "Rate" and value > 0:
            p.set_speed(value)
        elif name == "Shuffle":
            p.set_shuffle(value)
        elif name == "LoopStatus":
            p.set_repeat({"Track": "one", "Playlist": "all"}.get(value, "off"))
        return True

    def changed(self):
        if self.bus and not self._soon:
            self._soon = GLib.timeout_add(60, self._tell)

    def _tell(self):
        self._soon = 0
        for interface, data in self._all().items():
            fresh = {k: v for k, v in data.items() if k != "Position" and
                     (interface, k) not in self.last or k != "Position" and not self.last[(interface, k)].equal(v)}
            for k, v in fresh.items():
                self.last[(interface, k)] = v
            if fresh:
                self.bus.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                     GLib.Variant("(sa{sv}as)", (interface, fresh, [])))
        return False
