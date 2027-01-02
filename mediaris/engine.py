"""Проигрыватель на libmpv: очередь, звук, субтитры, прямые эфиры."""
import json
import locale
import os
import random
import re
import shutil
import sys
import time
from dataclasses import dataclass, field

from gi.repository import GLib, GObject

from . import receiver
from .analyze import EQ_FREQS, EQ_WIDTH
from .base import USER_AGENT, _

locale.setlocale(locale.LC_NUMERIC, "C")
import mpv  # noqa: E402  - libmpv требует точку в числах до загрузки

TUBE = re.compile(r"^(ytdl://)?(https?://)?([\w-]+\.)*(youtube\.com|youtu\.be|youtube-nocookie\.com)\b", re.I)


@dataclass
class Media:
    kind: str            # track, video, channel, archive, movie, station, url, episode
    uri: str
    title: str = ""
    subtitle: str = ""
    cover: str = ""      # файл или адрес картинки
    ref: object = None   # ключ в базе
    duration: float = 0
    headers: dict = field(default_factory=dict)
    start: float = 0
    extra: dict = field(default_factory=dict)

    @property
    def live(self):
        return self.kind in ("channel", "station")

    @property
    def visual(self):
        """Есть ли смысл показывать картинку, пока сам файл не ответил."""
        return self.kind in ("video", "channel", "archive", "movie", "url")


def track_media(row):
    return Media("track", row.path, row.title, row.artist, row.cover or "", row.path, row.duration or 0,
                 extra={"album": row.album, "albumartist": row.albumartist, "year": row.year, "codec": row.codec,
                        "rate": row.rate, "bits": row.bits, "bitrate": row.bitrate, "genre": row.genre, "track": row.track, "disc": row.disc})


def video_media(row):
    title = row.title
    sub = f"{row.show} · {row.season}×{row.episode:02}" if row.show else str(row.year or "")
    return Media("video", row.path, title, sub, row.thumb or "", row.path, row.duration or 0)


def channel_media(row):
    return Media("movie" if row.kind == "movie" else "channel", row.url, row.name, row.grp or "", row.logo or "",
                 row.id, headers=json.loads(row.headers) if row.headers else {}, extra={"epg": row.epg})


def station_media(row):
    return Media("station", row["url"], row["name"], "", row["icon"] or "", row["uuid"],
                 extra={k: row[k] for k in ("uuid", "name", "url", "icon", "tags", "country", "codec", "bitrate")})


class Player(GObject.Object):
    MIN_HEARD = 3

    __gsignals__ = {
        "media": (GObject.SignalFlags.RUN_FIRST, None, ()),        # сменилось то, что играет
        "state": (GObject.SignalFlags.RUN_FIRST, None, ()),        # пауза, загрузка, громкость, перемотка
        "position": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "tracks": (GObject.SignalFlags.RUN_FIRST, None, ()),       # дорожки, главы, размер картинки
        "queue": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "recorded": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "streamtitle": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "finished": (GObject.SignalFlags.RUN_FIRST, None, (object, float, bool)),  # что, сколько слушали, до конца
        "sound": (GObject.SignalFlags.RUN_FIRST, None, ()),        # что уходит на выход; список выходов
        "refused": (GObject.SignalFlags.RUN_FIRST, None, ()),      # выход не принял звук
        "ended": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, settings, **options):
        super().__init__()
        self.settings = settings
        self.common = None           # громкость, общая с системой: common_volume.py
        self.queue, self.order, self.at = [], [], -1
        self.current = None
        self.paused, self.loading, self.active = True, False, False
        self.time, self.duration = 0.0, 0.0
        self.has_video, self.video_size = False, (0, 0)
        self.tracks_list, self.chapters = [], []
        self.halt = False  # остановиться, когда доиграет это
        self.stream_title = ""
        self.speed = 1.0
        self.cache_range = None      # окно перемотки прямого эфира
        self.loop_a = self.loop_b = None
        self._chained = None
        self._heard, self._mark = 0.0, None
        self._tries, self._retry = 0, 0
        self._asked, self._spot = 0, 0.0  # сколько раз просили у источника свежую ссылку и на каком месте
        self._gen = 0
        self._eq_live = False
        self.offset = 0.0            # архив: с какой секунды передачи открыт поток
        self._hop, self._goal = 0, None
        base = dict(vo="libmpv", hwdec="auto-safe" if settings["hwdec"] else "no", idle="yes", osc=False,
                    input_default_bindings=False, input_vo_keyboard=False, terminal=False, ytdl=False,
                    audio_client_name="Mediaris", title="Mediaris", gapless_audio="weak", keep_open="no",
                    volume=0 if settings["muted"] else settings["volume"], volume_max=150, cache="auto",
                    audio_display="no", sub_auto="fuzzy", sub_font="Sans", osd_level=0,
                    network_timeout=20, video_timing_offset=0, scale="spline36", user_agent=USER_AGENT, config=False,
                    screenshot_format="png", audio_file_auto="no", deinterlace="auto" if settings["deinterlace"] else "no",
                    sub_ass_override="scale", replaygain=settings["gain"] if settings["gain"] != "off" else "no")
        base.update(options)
        self.log = []
        self.passing, self.out_params, self._hold = [], None, False
        self.mpv = mpv.MPV(log_handler=self._log, loglevel="warn", **base)
        self.apply_sub_style()
        self.apply_filters()
        for name in ("pause", "duration", "time-pos", "core-idle", "track-list", "chapter-list", "media-title",
                     "metadata", "video-out-params", "paused-for-cache", "speed", "seeking", "audio-out-params", "audio-device-list"):
            self.mpv.observe_property(name, self._property)
        self.mpv.register_event_callback(self._event)
        self._pending, self._scheduled = {}, False
        from .fade import Fader
        from .glide import Glide
        self.fader, self._soft, self._saving = None, 1.0, 0
        self.glide = Glide(self._level, self.mpv["volume"])
        self.fader = Fader(self, **options)
        settings.watchers.append(self._setting)

    # ---- события libmpv приходят из чужого потока ----------------------------
    def _log(self, level, prefix, text):
        self.log.append(f"{level} {prefix}: {text.strip()}")
        if prefix.startswith("ao/") and ("error state" in text or "Error during playback" in text):
            now = time.monotonic()  # mpv будет открывать такой выход снова и снова, картинка при этом дёргается
            self._refusals = [t for t in getattr(self, "_refusals", []) if now - t < 4] + [now]
            if len(self._refusals) == 3:
                GLib.idle_add(lambda: self.emit("refused") and False)
        del self.log[:-60]

    def _property(self, name, value):
        self._pending[name] = value
        if not self._scheduled:
            self._scheduled = True
            GLib.idle_add(self._flush, priority=GLib.PRIORITY_DEFAULT)

    def _flush(self):
        self._scheduled = False
        pending, self._pending = self._pending, {}
        state = False
        for name, value in pending.items():
            if name == "time-pos":
                if value is not None:
                    self._tick(value)
            elif name == "duration":
                self.duration = value or 0
                if self.sliding:  # длину передачи знаем из программы, поток её не сообщает
                    self.duration = self.current.duration
                state = True
            elif name == "pause":
                self.paused = bool(value) or not self.current
                self._mark = None
                state = True
            elif name in ("paused-for-cache", "seeking"):
                state = True
                self.loading = bool(value) and name == "paused-for-cache"
            elif name == "track-list":
                self.tracks_list = value or []
                self._hold = self._hold and not self.tracks_list
                self.has_video = any(t.get("type") == "video" and not t.get("albumart") and not t.get("image")
                                     for t in self.tracks_list)
                self.apply_filters()  # звук, который идёт на ресивер как есть, обрабатывать нельзя
                self.emit("tracks")
            elif name == "chapter-list":
                self.chapters = value or (self.current.extra.get("chapters") if self.current else None) or []
                self.emit("tracks")
            elif name == "video-out-params":
                if value:
                    self.video_size = (value.get("dw") or 0, value.get("dh") or 0)
                    self.emit("tracks")
            elif name == "audio-out-params":
                if value and value != self.out_params:
                    self.out_params = value
                    self.emit("sound")
            elif name == "audio-device-list":
                self.emit("sound")
            elif name == "metadata":
                self._metadata(value or {})
            elif name == "speed":
                self.speed = value or 1
                state = True
        if state:
            self.emit("state")
        return False

    @property
    def sliding(self):
        """Архив канала: поток открывается с любой секунды передачи, перемотка - новым запросом."""
        return self.current is not None and "make" in self.current.extra

    def _tick(self, value):
        now = time.monotonic()
        if self.sliding:
            if not self.active or self._hop:
                return  # последние вести прежнего потока
            value += self.offset
            if self.duration and value >= self.duration:
                return self._over()
        if not self.paused:
            if self._mark is not None:
                self._heard += min(1.5, now - self._mark)
            self._mark = now
        self.time = value
        if self.loading:
            self.loading = False
            self.emit("state")
        self.emit("position", value)

    def _metadata(self, data):
        if not self.current or self.current.kind != "station":
            return
        text = next((v for k, v in data.items() if k.lower() == "icy-title"), "").strip(" -")
        if text != self.stream_title:
            self.song_at = self.time if self.stream_title or self.time > 8 else None  # первая песня уже шла, когда включили
            self.stream_title = text
            self.emit("streamtitle", text)
            if self.recording and self.rec_song and text != self.rec_title:  # песня кончилась; хвост берём с запасом
                GLib.timeout_add(3000, lambda p=self.recording: self.recording == p and self.rec_song and self.record("") and False)

    def _event(self, event):
        ident = event.event_id.value
        if ident == mpv.MpvEventID.END_FILE:
            GLib.idle_add(self._ended, event.data.reason, event.data.error, self._gen, priority=GLib.PRIORITY_DEFAULT)
        elif ident == mpv.MpvEventID.FILE_LOADED:
            GLib.idle_add(self._loaded, self._gen, priority=GLib.PRIORITY_DEFAULT)

    def _loaded(self, gen):
        if gen != self._gen or not self.current:
            return
        self.active = True
        self.loading = False
        media = self.current
        if media.start > 5 and not media.live:
            self.seek(media.start)
            media.start = 0
        self._tries = 0 if media.kind not in ("channel", "archive") else self._tries
        self._stable = time.monotonic()
        self.outer_subs()
        self.emit("state")

    def outer_subs(self):
        """Субтитры, которые домашний сервер хранит отдельными файлами."""
        media = self.current
        subs, media.extra["subs"] = media.extra.get("subs") or [], []
        for url, lang, title in subs:
            try:
                self.mpv.command("sub-add", url, "auto", title or lang or "", lang or "und")
            except (SystemError, ValueError, OSError):
                continue
        if subs and not any(t.get("type") == "sub" and t.get("selected") for t in self.tracks_list) and self.settings["sub_lang"]:
            self.set("sid", "auto")

    def _ended(self, reason, error, gen):
        if gen != self._gen or not self.current or reason not in (0, 4):
            return
        media = self.current
        if reason == 0 and self._chained is not None:  # следующая песня уже пошла без паузы
            self._report(True)
            self.at, self._chained = self._chained, None
            self._begin(self.queue[self.order[self.at]], load=False)
            return
        short = self.sliding and self.time < self.duration - 45  # архив оборвался посреди передачи
        if media.live or media.kind == "archive" and (reason == 4 or short):
            if self.sliding:  # повтор - с того же места, даже если поток не успел начаться
                media.start = self.time
            steady = self.active and time.monotonic() - getattr(self, "_stable", 0) > 20
            self._tries = 1 if steady else self._tries + 1
            if self._tries <= 3:  # эфир оборвался: тихо подключаемся снова
                self.loading = True
                self.emit("state")
                if self._retry:
                    GLib.source_remove(self._retry)
                self._retry = GLib.timeout_add(600 * self._tries ** 2, self._again, self._gen)
                return
        if self._renew(media, reason):
            return
        if reason == 4:
            self._report(False)
            self.active = self.loading = False
            self.paused = True
            self.emit("state")
            self.emit("failed", self._why())
            return
        self._over()

    def _renew(self, media, reason):
        """Источник отказал сразу или оборвал фильм на середине: берём у сервера свежую ссылку и идём с того же места."""
        spot = self.time if self.active else media.start
        if not media.extra.get("renew") or reason == 0 and not 0 < spot < self.duration - max(90, self.duration * .05):
            return False
        if spot > self._spot + 60:  # с прошлого раза честно посмотрели больше минуты
            self._asked = 0
        if self._asked >= media.extra["renew"]:
            return False
        self._asked, self._spot = self._asked + 1, spot
        media.start = spot if spot > 5 else 0
        self.active, self.loading = False, True
        self.emit("state")
        if self._retry:
            GLib.source_remove(self._retry)
        self._retry = GLib.timeout_add(2500 * self._asked, self._again, self._gen)
        return True

    def _over(self):
        """То, что играло, закончилось: дальше по очереди."""
        media = self.current
        self._report(True)
        if self.settings["repeat"] == "one" and media.kind != "archive":
            self.play_at(self.at)
        elif self.halt or media.kind in ("video", "movie") and not self.settings["autonext"] or media.kind == "episode" and not self.settings["pod_next"] and not media.extra.get("book"):
            self.halt = False
            self._stop_here()
        elif not self.next(auto=True):
            self._stop_here()

    def finish(self):
        """Считать, что доиграло: конец выпуска человек попросил пропускать."""
        self._gen += 1
        self.mpv.command("stop")
        self._over()

    def _stop_here(self):
        if self.sliding:  # поток архива сам не кончается
            self._gen += 1
            self.mpv.command("stop")
        self.active, self.paused = False, True
        self.time = 0
        self.emit("position", 0)
        self.emit("state")
        self.emit("ended")

    def _again(self, gen):
        self._retry = 0
        if gen == self._gen and self.current:
            self._load(self.current)
        return False

    def _why(self):
        text = " ".join(self.log[-6:]).lower()
        code = re.search(r"http error (\d{3})", text)
        if code:
            words = {"401": _("нужен пароль"), "403": _("доступ запрещён"), "404": _("адрес не найден")}
            return _("Сервер ответил ошибкой") + f" {code[1]}" + (f": {words[code[1]]}" if code[1] in words else "")
        if "no such file" in text:
            return _("Файл не найден")
        if self.current and "://" in self.current.uri:
            return _("Поток не отвечает")
        return _("Файл не открывается: формат не поддерживается или файл повреждён")

    def _report(self, whole):
        if self.current and (whole or self._heard > self.MIN_HEARD):
            self.emit("finished", self.current, self._heard, whole)
        self._heard, self._mark = 0.0, None

    # ---- очередь ------------------------------------------------------------
    gate = None  # детский режим: играть можно только то, что запустил он сам

    def play(self, medias, at=0, shuffle=None):
        if self.gate and not self.gate():
            return
        medias = list(medias)
        if not medias:
            return
        if shuffle is not None:
            self.settings.put("shuffle", shuffle)
        self.queue = medias
        self._make_order(None if shuffle else at)
        self.play_at(self.order.index(at) if not shuffle else 0)
        self.emit("queue")

    def _make_order(self, first):
        self.order = list(range(len(self.queue)))
        if self.settings["shuffle"]:
            random.shuffle(self.order)
            if first is not None:
                self.order.remove(first)
                self.order.insert(0, first)

    def play_at(self, position):
        if not 0 <= position < len(self.order):
            return
        self._report(False)
        self.at = position
        self._begin(self.queue[self.order[position]])

    def _begin(self, media, load=True):
        if self.recording:
            self.record("")
        self.current = media
        self.time, self.duration = 0.0, media.duration
        self.stream_title, self.cache_range, self.song_at = "", None, None
        self.loop_a = self.loop_b = None
        self._tries = self._asked = 0
        self._spot = 0.0
        self._no_hop()
        self.has_video = media.visual
        self.video_size = (0, 0)
        if load:
            self._load(media)
        self.emit("media")
        self.emit("state")
        self._chain()

    def _late(self, media):
        """Адрес становится известен только перед запуском: источник выдаёт ссылку ненадолго."""
        import threading
        self._gen += 1
        gen, self._chained = self._gen, None
        self.active, self.loading = False, True
        self.mpv.command("stop")

        def found(error):
            if gen != self._gen or self.current is not media:
                return False
            if error:
                self.loading, self.paused = False, True
                self.emit("state")
                self.emit("failed", error)
                return False
            media.extra["ready"] = True
            self._load(media)
            self.emit("tracks")
            return False

        def work():
            try:
                media.extra["late"](media)
                error = ""
            except Exception as problem:
                error = str(problem) or type(problem).__name__
            GLib.idle_add(found, error, priority=GLib.PRIORITY_DEFAULT)
        threading.Thread(target=work, daemon=True).start()

    def _load(self, media):
        if "late" in media.extra and not media.extra.pop("ready", False):
            return self._late(media)
        self._gen += 1
        self._chained = None
        self.active, self.loading = False, True
        headers = dict(media.headers)
        m = self.mpv
        m["user-agent"] = headers.pop("User-Agent", "") or USER_AGENT
        m["referrer"] = headers.pop("Referer", "")
        m["http-header-fields"] = [f"{k}: {v}" for k, v in headers.items()]
        self.offset = 0.0
        if "make" in media.extra:
            media.uri, self.offset = media.extra["make"](media.start)
            self.time, self.duration, media.start = self.offset, media.duration, 0
        net = "://" in media.uri
        # список архива тянется до «сейчас»: без этого ffmpeg начнёт с конца, то есть с прямого эфира
        # подкасты: без fastseek ffmpeg ради перемотки качает всё, что лежит между старым местом и новым
        m["demuxer-lavf-o"] = {"live_start_index": "0"} if media.kind == "archive" and ".m3u8" in media.uri else {"fflags": "+fastseek"} if net and media.extra.get("episode") else {}
        m["ytdl"] = bool(media.kind == "url" and net and not TUBE.search(media.uri) and shutil.which("yt-dlp"))  # YouTube разрешает показ только своим проигрывателем
        m["network-timeout"] = media.extra.get("patience", 20)  # раздача собирается не сразу
        live = media.live
        m["cache"] = "yes" if net else "auto"
        m["demuxer-max-bytes"] = 96 << 20
        m["demuxer-max-back-bytes"] = (self.settings["tv_buffer"] if media.kind == "channel" else 64) << 20
        m["stream-lavf-o"] = {"reconnect": "1", "reconnect_streamed": "1", "reconnect_delay_max": "4"} \
            if net and live and ".m3u8" not in media.uri else {}
        m["audio-delay"], m["sub-delay"], m["speed"] = 0, 0, media.extra.get("speed", 1)
        m["ab-loop-a"] = m["ab-loop-b"] = "no"
        m["slang"] = [self.settings["sub_lang"]] if self.settings["sub_lang"] else []
        m["alang"] = [self.settings["audio_lang"]] if self.settings["audio_lang"] else []
        m["vid"] = "no" if media.kind in ("track", "station", "episode") else "auto"
        m["aid"], m["sid"] = "auto", "auto"
        self._hold = bool(self.passing)  # пока не знаем, что за звук, обработку не включаем
        self.apply_filters()
        m.command("loadfile", media.extra.get("direct") or media.uri, "replace")
        m["pause"] = self.paused = False

    def _chain(self):
        """Ставит следующую песню в хвост mpv: переход без паузы."""
        if self._chained is not None:
            self.mpv.command("playlist-clear")
            self._chained = None
        if not self.current or self.current.kind != "track" or self.settings["repeat"] == "one":
            return
        position = self._neighbour(1)
        if position is None or position == self.at:
            return
        media = self.queue[self.order[position]]
        if media.kind == "track":
            self.mpv.command("loadfile", media.uri, "append")
            self._chained = position

    def _neighbour(self, step):
        if not self.order:
            return None
        position = self.at + step
        if 0 <= position < len(self.order):
            return position
        return position % len(self.order) if self.settings["repeat"] == "all" or \
            self.current and self.current.kind == "channel" else None

    def next(self, auto=False):
        position = self._neighbour(1)
        if position is None:
            return False
        self.play_at(position)
        return True

    def previous(self):
        if self.time > 4 and self.current and not self.current.live:
            self.seek(0)
            return
        position = self._neighbour(-1)
        if position is None:
            self.seek(0)
        else:
            self.play_at(position)

    def enqueue(self, medias, after=False):
        if self.gate and not self.gate():
            return
        medias = list(medias)
        if not self.current or not self.queue:
            return self.play(medias)
        base = len(self.queue)
        self.queue += medias
        new = list(range(base, len(self.queue)))
        spot = self.at + 1 if after else len(self.order)
        self.order[spot:spot] = new
        self._chain()
        self.emit("queue")

    def remove(self, position):
        if position == self.at or not 0 <= position < len(self.order):
            return
        gone = self.order.pop(position)
        self.queue.pop(gone)
        self.order = [i - (i > gone) for i in self.order]
        self.at -= position < self.at
        self._chain()
        self.emit("queue")

    def move(self, position, to):
        if position == to or not (0 <= position < len(self.order) and 0 <= to < len(self.order)):
            return
        now = self.order[self.at]
        self.order.insert(to, self.order.pop(position))
        self.at = self.order.index(now)
        self._chain()
        self.emit("queue")

    def set_shuffle(self, on):
        self.settings.put("shuffle", on)
        if self.order:
            now = self.order[self.at]
            self._make_order(now)
            self.at = self.order.index(now)
            self._chain()
        self.emit("queue")
        self.emit("state")

    def set_repeat(self, mode):
        self.settings.put("repeat", mode)
        self._chain()
        self.emit("state")

    # ---- управление ---------------------------------------------------------
    def toggle(self):
        if not self.current:
            return
        if not self.active and not self.loading:
            self.play_at(self.at)
        else:
            self.mpv["pause"] = not self.paused

    def pause(self):
        if self.current:
            self.mpv["pause"] = True

    def resume(self):
        if self.current and self.paused:
            self.toggle()

    def stop(self):
        self._report(False)
        self._gen += 1
        if self.recording:
            self.record("")
        self._no_hop()
        self.current, self._chained = None, None
        self.active = self.loading = self.has_video = False
        self.paused = True
        self.mpv.command("stop")
        self.emit("media")
        self.emit("state")

    def seek(self, second, exact=True):
        if not self.current:
            return
        if self.sliding:
            return self._seek_archive(second)
        if not self.active:
            self.current.start = second
            return
        try:
            self.mpv.command("seek", max(0, second), "absolute" + ("" if exact else "+keyframes"))
            self.time = max(0, second)
            self.emit("position", self.time)
        except (SystemError, ValueError, OSError):
            pass

    def _seek_archive(self, second):
        """Что уже в памяти, перематывается сразу; остальное сервер отдаёт заново с нужной секунды."""
        second = max(0.0, min(second, self.duration - 5, self.current.extra["limit"]()))
        inside = second - self.offset
        ranges = (self.get("demuxer-cache-state", {}) or {}).get("seekable-ranges") or []
        near = abs(second - self.time) < 120  # дальше меткам времени потока верить нельзя: в архиве бывают разрывы
        if near and self.active and not self._hop and any(r["start"] <= inside < r["end"] - 1 for r in ranges):
            try:
                self.mpv.command("seek", inside, "absolute")
                self.time = second
                self.emit("position", second)
                self._goal = second
                GLib.timeout_add(900, self._check, second, self._gen)
                return
            except (SystemError, ValueError, OSError):
                pass
        self.time, self.loading, self._goal = second, True, None
        self._no_hop()
        self._hop = GLib.timeout_add(350, self._jump)  # несколько нажатий подряд - один запрос
        self.emit("position", second)
        self.emit("state")

    def _check(self, goal, gen):
        """Попали ли туда, куда просили; если нет - берём нужную секунду с сервера."""
        if gen == self._gen and goal == self._goal and not self._hop and abs(self.time - goal) > 6 * max(1, self.speed):
            self.time = goal
            self._jump()
        return False

    def _jump(self):
        self._hop = 0
        if self.sliding:
            self.current.start, self._tries = self.time, 0
            self._load(self.current)
        return False

    def _no_hop(self):
        if self._hop:
            GLib.source_remove(self._hop)
            self._hop = 0

    def skip(self, seconds):
        if self.sliding:
            self.seek(self.time + seconds)
        elif self.active:
            try:
                self.mpv.command("seek", seconds, "relative+exact" if abs(seconds) < 30 else "relative")
            except (SystemError, ValueError, OSError):
                pass

    def set_volume(self, value, save=True):
        value = max(0.0, min(150.0, float(value)))
        self.settings["volume"] = value
        self.apply_volume()
        if self.shared:
            self.common.put(level=value)
        if self.settings["muted"] and value:
            self.set_mute(False)
        if save and not self._saving:  # полосу тянут быстро: на диск пишем один раз
            self._saving = GLib.timeout_add(700, self._save_volume)
        self.emit("state")

    def _save_volume(self):
        self._saving = 0
        self.settings.save()
        return False

    def soften(self, part=1.0):
        """Временно тише: таймер сна, голосовой ответ. Громкость человека не меняется."""
        self._soft = part
        self.apply_volume()

    def _level(self, value):
        """Пишет громкость в движок. Вызывается из потока плавной громкости."""
        fader = self.fader
        for m in (self.mpv, fader.ghost if fader and fader.stage in ("swap", "mix") else None):
            try:
                if m:
                    m["volume"] = value
            except (SystemError, RuntimeError, AttributeError):
                pass

    def _gain(self, level):
        """Приглушение перехода, отдельно от громкости человека."""
        self.set("volume-gain", level)

    @property
    def shared(self):
        """Громкость общая с системой."""
        return bool(self.common and self.common.alive)

    @property
    def loudness(self):
        """С какой громкостью играть самой программе: при общей громкости тише делает система."""
        return max(100.0, self.settings["volume"]) if self.shared else self.settings["volume"]

    def apply_volume(self):
        quiet = self.settings["muted"] and not self.shared
        self.glide.to(0 if quiet else self.loudness * self._soft)

    def show_volume(self, value, muted):
        """Громкость поменяли в системе: только показать."""
        if abs(self.settings["volume"] - value) > .5 or self.settings["muted"] != muted:
            self.settings["volume"], self.settings["muted"] = float(value), muted
            self.emit("state")

    def set_mute(self, on):
        if self.shared:
            self.common.put(mute=on)
        self.settings.put("muted", on)
        self.apply_volume()
        self.emit("state")

    def set_speed(self, value):
        self.mpv["speed"] = max(.25, min(4, value))

    def live_window(self):
        """Запас прямого эфира в памяти: (начало, конец) по времени потока или None."""
        if not self.active or not self.current or not self.current.live:
            return None
        state = self.get("demuxer-cache-state", {})
        ranges = state.get("seekable-ranges") or []
        if not ranges:
            return None
        self.cache_range = (min(r["start"] for r in ranges), max(r["end"] for r in ranges))
        return self.cache_range

    def go_live(self):
        window = self.live_window()
        if window:
            self.seek(max(window[0], window[1] - 2))
            self.resume()

    # ---- дорожки и картинка -------------------------------------------------
    def tracks(self, kind):
        return [t for t in self.tracks_list if t.get("type") == kind and not t.get("albumart")]

    def set_track(self, kind, ident):
        self.mpv[{"audio": "aid", "sub": "sid", "video": "vid"}[kind]] = ident or "no"

    def add_subtitles(self, path, title=""):
        mine = next((t for t in self.tracks("sub") if t.get("external-filename") == path), None)
        if mine:  # этот файл уже подключён
            self.set_track("sub", mine["id"])
            return True
        try:
            self.mpv.command("sub-add", path, "select", *([title] if title else []))
            return True
        except (SystemError, ValueError, OSError):
            return False

    def get(self, name, default=None):
        try:
            value = getattr(self.mpv, name.replace("-", "_"))
            return default if value is None else value
        except (AttributeError, RuntimeError, SystemError, ValueError, OSError):
            return default

    def set(self, name, value):
        try:
            setattr(self.mpv, name.replace("-", "_"), value)
            return True
        except (AttributeError, RuntimeError, SystemError, ValueError, TypeError, OSError):
            return False

    def screenshot(self, folder):
        os.makedirs(folder, exist_ok=True)
        name = re.sub(r"[^\w .()-]+", "_", self.current.title or "video")[:60]
        path = os.path.join(folder, f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')}.png")
        try:
            self.mpv.command("screenshot-to-file", path, "subtitles")
            return path
        except (SystemError, ValueError, OSError):
            return ""

    def record(self, folder):
        """Пишет эфир в файл без перекодирования, начиная чуть раньше нажатия: это ещё лежит в памяти. Пустая папка - остановить."""
        if self.recording or not folder:
            done, self.recording, self.rec_song = self.recording, "", False
            if done:
                try:
                    self.mpv.command("dump-cache", "0", "no", "") if self.rec_dump else self.set("stream-record", "")
                except (SystemError, ValueError, OSError):
                    pass
                info = {"path": done, "seconds": time.monotonic() - self.rec_at + self.rec_early, "media": self.current, "title": self.rec_title, "from": self.rec_clock}
                GLib.timeout_add(700, lambda: self.emit("recorded", info) and False)  # mpv дописывает конец файла
            self.emit("state")
            return done
        os.makedirs(folder, exist_ok=True)
        m, window = self.current, self.live_window()
        self.rec_title = self.stream_title or m.extra.get("programme") or m.title
        name = re.sub(r"[^\w .()-]+", "_", self.rec_title)[:70].strip() or "Mediaris"
        path = os.path.join(folder, f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')}.{'mkv' if self.has_video else 'mka'}")
        start = max(window[0], self.time - 10) if window else self.time
        self.rec_song = False
        if m.kind == "station" and window and self.stream_title and self.settings["rec_song"]:
            start, self.rec_song = max(window[0], (self.song_at if self.song_at is not None else window[0]) - 1.5), True
        self.rec_dump, self.rec_early, self.rec_at, self.rec_clock = bool(window), max(0, self.time - start), time.monotonic(), time.time() - max(0, self.time - start)
        try:
            if window:
                self.mpv.command_async("dump-cache", f"{start:.3f}", "no", path, callback=lambda *_a, p=path: GLib.idle_add(self._dumped, p))
            elif not self.set("stream-record", path):
                return ""
        except (SystemError, ValueError, OSError):
            return ""
        self.recording = path
        self.emit("state")
        return path

    recording, rec_song, rec_dump, rec_early, rec_at, rec_clock, rec_title, song_at = "", False, False, 0.0, 0.0, 0.0, "", None

    def _dumped(self, path):
        """Запись кончилась сама: поток оборвался или место на диске вышло."""
        if self.recording == path:
            self.record("")
        return False

    def loop_mark(self):
        """Повтор отрезка: первое нажатие - начало, второе - конец, третье - снять."""
        if self.sliding:
            return
        if self.loop_a is None:
            self.loop_a = self.time
            self.set("ab-loop-a", self.time)
        elif self.loop_b is None and self.time > self.loop_a + .3:
            self.loop_b = self.time
            self.set("ab-loop-b", self.time)
        else:
            self.loop_a = self.loop_b = None
            self.set("ab-loop-a", "no")
            self.set("ab-loop-b", "no")
        self.emit("state")

    # ---- звук ---------------------------------------------------------------
    def apply_output(self, device="auto", formats=()):
        """Выход, число каналов и форматы, которые уходят на ресивер без изменений. Возвращает True, если что-то сменилось."""
        old, new = getattr(self, "_output", ("auto", "auto-safe", [])), (device, self.settings["audio_channels"], list(formats))
        if new == old:
            return False
        self._output, self.passing = new, new[2]
        if new[2] != old[2]:
            self.set("audio-spdif", ",".join(new[2]))
        if new[1] != old[1]:
            self.set("audio-channels", new[1])
        if new[0] != old[0]:
            self.set("audio-device", new[0])
        self.apply_filters()
        if new[2] != old[2] and self.active:
            self.reopen_audio()
        return True

    def reopen_audio(self):
        try:
            self.mpv.command("ao-reload")
        except (SystemError, ValueError, OSError):
            pass

    @property
    def untouched(self):
        """Дорожка уходит на ресивер без изменений."""
        track = next((t for t in self.tracks_list if t.get("type") == "audio" and t.get("selected")), None)
        return bool(self.passing and track and receiver.passes(track.get("codec") or "", self.passing))

    def apply_filters(self):
        s, chain = self.settings, []
        self._eq_live = bool(s["eq_on"])
        if s["eq_on"]:
            head = max(0.0, max(s["eq"]) * .7)  # запас, чтобы подъём полос не хрипел
            bands = [f"equalizer@b{i}=f={f}:t=o:w={EQ_WIDTH}:g={g:.2f}" for i, (f, g) in
                     enumerate(zip(EQ_FREQS, s["eq"]))]
            chain.append(f"@eq:lavfi=[volume@pre=volume={-head:.2f}dB,{','.join(bands)}]")
        media = self.current
        if s["voice"]:
            chain.append("@voice:lavfi=[highpass=f=90,equalizer=f=300:t=o:w=1:g=-2,equalizer=f=2800:t=o:w=1.6:g=5,"
                         "acompressor=threshold=0.08:ratio=3:attack=15:release=250:makeup=1.8,alimiter=limit=0.95]")
        if s["night"]:
            chain.append("@night:lavfi=[acompressor=threshold=0.05:ratio=6:attack=8:release=350:makeup=3,"
                         "alimiter=limit=0.9]")
        elif s["level_tv"] and media and media.live:
            chain.append("@level:lavfi=[dynaudnorm=f=400:g=15:p=0.7:m=6]")
        elif s["pod_even"] and media and media.kind == "episode":  # гость далеко от микрофона, ведущий близко
            chain.append("@level:lavfi=[dynaudnorm=f=300:g=21:p=0.8:m=8]")
        text = "" if self.untouched or self._hold else ",".join(chain)
        if text != getattr(self, "_af", None):
            self._af = text
            if not self.set("af", text):
                print("af:", text, file=sys.stderr)

    def set_eq(self, gains):
        gains = [round(max(-12.0, min(12.0, g)), 2) for g in gains]
        self.settings["eq"] = gains
        if not self.settings["eq_on"]:
            return
        if self.active and self._eq_live and "@eq" in getattr(self, "_af", ""):
            try:  # меняем живой фильтр: без щелчков и пауз
                for i, gain in enumerate(gains):
                    self.mpv.command("af-command", "eq", "gain", f"{gain}", f"equalizer@b{i}")
                self.mpv.command("af-command", "eq", "volume", f"{-max(0.0, max(gains) * .7):.2f}dB", "volume@pre")
                return
            except (SystemError, ValueError, OSError):
                self._af = None
        self.apply_filters()

    def apply_sub_style(self):
        self.set("sub-font-size", self.settings["sub_size"])
        self.set("sub-border-size", 2.2)
        self.set("sub-shadow-offset", 1)
        self.set("sub-margin-y", 40)

    def _setting(self, name, value):
        if name in ("night", "voice", "level_tv", "eq_on"):
            self.apply_filters()
        elif name == "gain":
            self.set("replaygain", "no" if value == "off" else value)
        elif name == "hwdec":
            self.set("hwdec", "auto-safe" if value else "no")
        elif name == "deinterlace":
            self.set("deinterlace", "auto" if value else "no")
        elif name == "sub_size":
            self.apply_sub_style()

    def close(self):
        if self._saving:
            GLib.source_remove(self._saving)
            self._save_volume()
        self.glide.close()
        self.fader.close()
        self._report(False)
        self._gen += 1
        self.mpv.terminate()
