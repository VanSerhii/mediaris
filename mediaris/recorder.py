"""Запись канала в файл. Отдельный процесс: его запускает systemd в назначенное время или сама программа.
python3 -m mediaris.recorder НОМЕР"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

from . import APP_ID, base
from .base import CONFIG, _
from .db import DB

UNITS = os.path.join(os.path.dirname(CONFIG), "systemd/user")
SERVICE = "/usr/lib/systemd/user/mediaris-record@.service"
REPEATS = [("", "Один раз"), ("daily", "Каждый день"), ("work", "По будням"), ("weekly", "Раз в неделю")]


def folder(settings, sound=False):
    if settings["record_dir"]:
        return settings["record_dir"]
    from gi.repository import GLib
    return os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC if sound else GLib.UserDirectory.DIRECTORY_VIDEOS) or base.HOME, "Mediaris")


# ---- расписание systemd ----------------------------------------------------

def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def arm(ident, start):
    """Просит systemd начать запись в срок, даже если окно программы закрыто."""
    if not os.path.exists(SERVICE) or not shutil.which("systemctl"):
        return False
    name = f"mediaris-record@{ident}.timer"
    moment = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(max(start, time.time() + 2)))
    base.write_atomic(os.path.join(UNITS, name), f"[Unit]\nDescription=Mediaris: recording {ident}\n\n[Timer]\n"
                      f"OnCalendar={moment}\nAccuracySec=1s\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n")
    return _systemctl("daemon-reload") and _systemctl("enable", "--now", name)


def disarm(ident):
    name = f"mediaris-record@{ident}.timer"
    path = os.path.join(UNITS, name)
    if os.path.exists(path):
        _systemctl("disable", "--now", name)
        try:
            os.unlink(path)
        except OSError:
            pass
        _systemctl("daemon-reload")


def alive(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"mediaris.recorder" in f.read()
    except OSError:
        return False


def add(db, settings, channel, title, start, stop, repeat=""):
    ident = db.insert("timers", kind="record", channel=channel, title=title, start=int(start), stop=int(stop), repeat=repeat)
    if start - settings["rec_before"] * 60 > time.time() + 5:
        arm(ident, start - settings["rec_before"] * 60)
    return ident


def drop(db, ident):
    row = db.one("SELECT * FROM timers WHERE id=?", ident)
    if row and row.state == "work" and alive(row.pid):
        os.kill(row.pid, signal.SIGTERM)
    disarm(ident)
    db.run("DELETE FROM timers WHERE id=?", ident)


def following(start, repeat):
    """Следующий раз для повтора: то же местное время, с учётом перевода часов."""
    t = list(time.localtime(start))
    while True:
        t[2] += 7 if repeat == "weekly" else 1
        t[8] = -1
        moment = time.mktime(tuple(t))
        day = time.localtime(moment)
        if moment > time.time() and (repeat != "work" or day.tm_wday < 5):
            return int(moment)


# ---- сама запись -----------------------------------------------------------

def notify(title, text, path=""):
    """Без имени программы в подсказках: уведомление ждёт в списке, но число на значке программы док не рисует."""
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                      "Notify", GLib.Variant("(susssasa{sv}i)", ("Mediaris", 0, APP_ID, title, text, [], {}, -1)),
                      None, 0, 3000, None)
    except GLib.Error:
        pass


def command(row, seconds, target):
    headers = json.loads(row.headers) if row.headers else {}
    line = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
    if row.url.startswith("http"):
        line += ["-user_agent", headers.pop("User-Agent", base.USER_AGENT)]
        if headers:
            line += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
        line += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "10", "-rw_timeout", "20000000"]
    return line + ["-i", row.url, "-t", str(int(seconds)), "-map", "0:v?", "-map", "0:a?", "-c", "copy", target]


def finish(path, title, place, sound):
    """Готовая запись радио: из общего контейнера в обычный файл, который понимает любой телефон, с названием песни. -> путь или ''"""
    try:
        if os.path.getsize(path) < 4000:
            os.unlink(path)
            return ""
    except OSError:
        return ""
    if not sound:
        return path
    try:
        codec = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return path
    suffix = {"mp3": "mp3", "aac": "m4a", "opus": "opus", "vorbis": "ogg", "flac": "flac"}.get(codec)
    if not suffix:
        return path
    target = os.path.splitext(path)[0] + "." + suffix
    artist, dash, song = title.partition(" - ")
    tags = {"title": song if dash else title, "artist": artist if dash else place, "album": place, "comment": f"Mediaris, {time.strftime('%d.%m.%Y %H:%M')}"}
    line = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", path, "-map", "0:a:0", "-c", "copy", *(["-bsf:a", "aac_adtstoasc"] if suffix == "m4a" else []), "-map_metadata", "-1"]
    for name, value in tags.items():
        line += ["-metadata", f"{name}={value}"]
    if subprocess.run([*line, target], stdin=subprocess.DEVNULL).returncode == 0 and os.path.exists(target) and os.path.getsize(target) > 2000:
        os.unlink(path)
        return target
    if os.path.exists(target):
        os.unlink(target)
    return path


class Recorder:
    def __init__(self, ident):
        self.db, self.settings, self.ident = DB(), base.Settings(), ident
        base.set_language(self.settings["language"])
        self.process, self.stopped = None, False

    def halt(self, *_a):
        self.stopped = True
        if self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)  # ffmpeg дописывает конец файла

    def run(self):
        db, ident = self.db, self.ident
        # запись берёт только один процесс, кто бы ни запустил его первым
        if not db.run("UPDATE timers SET state='work', pid=? WHERE id=? AND state='wait'", os.getpid(), ident).rowcount:
            return 0
        timer = db.one("SELECT * FROM timers WHERE id=?", ident)
        row = db.channel(timer.channel)
        end = timer.stop + self.settings["rec_after"] * 60
        if timer.repeat:
            start = following(timer.start, timer.repeat)
            add(db, self.settings, timer.channel, timer.title, start, start + timer.stop - timer.start, timer.repeat)
        if not row or time.time() > timer.stop - 5:
            db.run("UPDATE timers SET state='miss' WHERE id=?", ident)
            disarm(ident)
            return 0
        signal.signal(signal.SIGTERM, self.halt)
        signal.signal(signal.SIGINT, self.halt)
        guard = None
        if shutil.which("systemd-inhibit"):
            guard = subprocess.Popen(["systemd-inhibit", "--what=sleep:idle", "--who=Mediaris", f"--why={timer.title}",
                                      "sleep", str(int(max(1, end - time.time())))], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        parts = []
        try:
            parts = self.capture(timer, row, end)
        finally:
            if guard:
                guard.terminate()
        path = self.join(parts)
        good = bool(path) and os.path.getsize(path) > 100000
        db.run("UPDATE timers SET state=?, file=?, pid=0 WHERE id=?", "done" if good else "fail", path, ident)
        if self.settings["notify"]:
            notify(_("Запись готова") if good else _("Запись не получилась"), timer.title)
        disarm(ident)
        return 0 if good else 1

    def capture(self, timer, row, end):
        where = folder(self.settings)
        os.makedirs(where, exist_ok=True)
        name = re.sub(r"[^\w .()-]+", "_", timer.title)[:70].strip() or "TV"
        stem = os.path.join(where, f"{name} {time.strftime('%Y-%m-%d %H-%M')}")
        parts, misses = [], 0
        while time.time() < end - 2 and not self.stopped and misses < 8:
            path = f"{stem}{f' {len(parts) + 1}' if parts else ''}.mkv"
            self.db.run("UPDATE timers SET file=? WHERE id=?", parts[0] if parts else path, self.ident)
            begun = time.time()
            self.process = subprocess.Popen(command(row, end - begun, path), stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while self.process.poll() is None:
                if time.time() > end + 25:
                    self.process.send_signal(signal.SIGINT)
                time.sleep(.5)
            if os.path.exists(path) and os.path.getsize(path) > 50000:
                parts.append(path)
                misses = 0 if time.time() - begun > 60 else misses + 1
            else:
                misses += 1
                if os.path.exists(path):
                    os.unlink(path)
            if time.time() < end - 2 and not self.stopped:  # эфир оборвался: пробуем снова
                time.sleep(min(30, 3 * misses + 2))
        return parts

    @staticmethod
    def join(parts):
        """Куски после обрывов склеиваются без перекодирования."""
        if len(parts) < 2:
            return parts[0] if parts else ""
        plan, whole = parts[0] + ".txt", parts[0] + ".join.mkv"
        with open(plan, "w") as f:
            f.writelines("file '{}'\n".format(p.replace("'", "'\\''")) for p in parts)
        done = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", plan, "-map", "0",
                               "-c", "copy", whole], stdin=subprocess.DEVNULL).returncode == 0
        os.unlink(plan)
        if done and os.path.getsize(whole) > sum(map(os.path.getsize, parts)) * .8:
            os.replace(whole, parts[0])
            for p in parts[1:]:
                os.unlink(p)
        elif os.path.exists(whole):
            os.unlink(whole)
        return parts[0]


if __name__ == "__main__":
    sys.exit(Recorder(int(sys.argv[1])).run())
