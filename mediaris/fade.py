"""Плавный переход между песнями: уходящую доигрывает второй проигрыватель, пока основной уже начал следующую."""
import math
import sys
import time

from gi.repository import GLib

from .engine import USER_AGENT, mpv

EARLY = 5     # за сколько секунд до перехода готовим второй проигрыватель
SWAP = .09    # уходящая песня перебирается с основного на второй за это время
SILENT = -90.0


def decibels(part):
    return SILENT if part <= .00003 else max(SILENT, 20 * math.log10(part))


def same_album(a, b):
    """Песни подряд с одного альбома: там паузы и стыки задуманы автором."""
    if not a.extra.get("album") or a.extra.get("album") != b.extra.get("album"):
        return False
    one, two = a.extra.get("track") or 0, b.extra.get("track") or 0
    return two == one + 1 or two == 1 and one > 1


class Fader:
    def __init__(self, player, **options):
        self.p, self.options = player, options
        self.ghost, self.ready, self.of = None, False, None
        self.timer = self.go = 0
        self.begin, self.length, self.stage = 0.0, 0.0, ""
        self.own = False  # песню сейчас меняем мы сами
        player.connect("position", self._position)
        player.connect("media", lambda *_a: self.own or self.stop())
        player.connect("state", lambda *_a: self._follow())

    def wanted(self):
        """Сколько секунд смешивать на этом стыке. 0 - не смешивать."""
        p, s = self.p, self.p.settings
        m = p.current
        if not s["fade"] or not m or m.kind != "track" or s["repeat"] == "one" or p.halt or p.untouched or p.passing or p.speed != 1 or p.loop_a is not None:
            return 0
        spot = p._neighbour(1)
        if spot is None or spot == p.at:
            return 0
        after = p.queue[p.order[spot]]
        if after.kind != "track" or s["fade_album"] and not s["shuffle"] and same_album(m, after):
            return 0
        long = min(x for x in (p.duration, after.duration or p.duration))
        return min(s["fade"], long / 4) if long > 12 else 0

    # ---- подготовка --------------------------------------------------------------------
    def _position(self, p, t):
        if self.stage or not p.active or not p.duration:
            return
        left = p.duration - t
        if left > 13 + EARLY:
            return
        length = self.wanted()
        if length and 0.4 < left - length < EARLY:
            self._prepare(length)

    def _prepare(self, length):
        p, m = self.p, self.p.current
        self.stage, self.length, self.of = "ready", length, m
        try:
            if not self.ghost:
                self.ghost = mpv.MPV(**{**dict(vo="null", vid="no", idle="yes", terminal=False, config=False, ytdl=False, audio_client_name="Mediaris", input_default_bindings=False, input_vo_keyboard=False,
                                               audio_display="no", osd_level=0, volume_max=150, audio_file_auto="no", sub_auto="no"), **self.options})
            g = self.ghost
            for name in ("audio-device", "audio-channels", "replaygain", "volume", "mute", "af"):
                g[name] = p.mpv[name] if name != "af" else p._af or ""
            headers = dict(m.headers)
            g["user-agent"] = headers.pop("User-Agent", "") or USER_AGENT
            g["http-header-fields"] = [f"{k}: {v}" for k, v in headers.items()]
            g["volume-gain"] = SILENT
            g["pause"] = True
            self.at = p.duration - length
            g["start"] = f"{self.at:.3f}"
            g.command("loadfile", m.uri, "replace")
        except Exception as error:  # без перехода песни просто сменят друг друга как обычно
            print("fade:", error, file=sys.stderr)
            return self._drop()
        self.go = GLib.timeout_add(25, self._wait)

    def _wait(self):
        """Ждём назначенного мгновения; если к нему второй не готов, переход отменяется."""
        p = self.p
        if p.current is not self.of or not p.active:
            self.go = 0
            self._drop()
            return False
        left = self.at - self._now()
        if left > p.duration or left < -.35 or left > EARLY + 1:  # перемотали
            self.go = 0
            self._drop()
            return False
        if p.paused:
            return True
        if left > .06:
            return True
        self.go = 0
        if self._warm():
            self.ghost["pause"] = False
            self.stage, self.begin = "swap", time.monotonic()
            self.timer = GLib.timeout_add(12, self._step)
        else:
            self._drop()
        return False

    def _now(self):
        try:
            return self.p.mpv.time_pos or self.p.time
        except (SystemError, RuntimeError, AttributeError):
            return self.p.time

    def _warm(self):
        try:
            return self.ghost.time_pos is not None and not self.ghost.idle_active
        except (SystemError, RuntimeError, AttributeError):
            return False

    # ---- сам переход ----------------------------------------------------------------------
    def _step(self):
        p, now = self.p, time.monotonic()
        if self.stage == "swap":
            if self.ghost.core_idle and now - self.begin < .5:  # звук ещё не пошёл
                self.late = now
                return True
            k = min(1, (now - getattr(self, "late", self.begin)) / SWAP)
            self._gains(1 - k, k)
            if k >= 1:
                self.own = True
                try:
                    p._gain(SILENT)
                    p._report(True)
                    p.next(auto=True)
                finally:
                    self.own = False
                self.of, self.stage, self.begin = p.current, "mix", 0
            return True
        if self.stage != "mix":
            self.timer = 0
            return False
        if p.current is not self.of:
            self.timer = 0
            self._drop()
            return False
        if p.paused or not self.begin and not (p.active and self._now() > 0):  # следующая ещё открывается, или пауза
            if self.begin:
                self.begin += now - self.seen
            elif not hasattr(self, "since") or self.since[0] is not self.of:
                self.since = (self.of, now)
            elif now - self.since[1] > 4:
                self._ghost_gain(max(0, 1 - (now - self.since[1] - 4)))
            self.seen = now
            return True
        self.begin, self.seen = self.begin or now, now
        k = min(1, (now - self.begin) / self.length)
        self._gains(math.sin(k * math.pi / 2), math.cos(k * math.pi / 2))
        if k >= 1:
            self.timer = 0
            self._drop()
            return False
        return True

    def _gains(self, main, ghost):
        self.p._gain(decibels(main))
        self._ghost_gain(ghost)

    def _ghost_gain(self, part):
        try:
            self.ghost["volume-gain"] = decibels(part)
        except (SystemError, RuntimeError, AttributeError):
            pass

    def _follow(self):
        """Пауза, громкость и тишина - одни на двоих."""
        if self.stage not in ("swap", "mix") or not self.ghost:
            return
        p, g = self.p, self.ghost
        try:
            g["pause"], g["volume"], g["mute"] = bool(p.paused and not p.loading), p.loudness, p.settings["muted"] and not p.shared
        except (SystemError, RuntimeError):
            pass

    def _drop(self):
        for name in ("go", "timer"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)
        self.stage, self.of = "", None
        self.__dict__.pop("late", None)
        self.__dict__.pop("since", None)
        if self.ghost:
            try:
                self.ghost.command("stop")
            except (SystemError, RuntimeError):
                pass
        self.p._gain(0.0)

    def stop(self):
        """Человек сам выбрал другое: никаких хвостов."""
        if self.stage:
            self._drop()

    def close(self):
        self.stage = "off"
        if self.ghost:
            self.ghost.terminate()
            self.ghost = None
