"""Одна громкость на двоих, по желанию: полоса в программе и громкость Ubuntu показывают и меняют одно и то же.
Громкость выхода звуковая карта меняет ступенями, их бывает слышно, поэтому по умолчанию у программы своя (glide.py).
До 100 % меняем громкость выхода в системе, а сама программа играет без ослабления. Выше 100 % усиливает уже программа."""
import re
import shutil

from gi.repository import Gio, GLib

SELF = .5  # столько секунд после своей правки не слушаем ответ системы: он может быть ещё старым


def parse(volume, mute):
    """Ответы pactl -> (проценты, выключен ли звук) или None."""
    levels = [int(v) for v in re.findall(r"(\d+)%", volume or "")]
    return (max(levels), "yes" in (mute or "")) if levels else None


class Common:
    def __init__(self, app):
        self.app, self.alive, self.busy, self.want, self.hush = app, False, False, None, 0.0
        self.watch = None
        self.asked = self.again = 0
        self.launcher = Gio.SubprocessLauncher(flags=Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        self.launcher.setenv("LC_ALL", "C", True)  # слова в ответах не должны зависеть от языка
        app.player.common = self
        app.settings.watchers.append(self._setting)
        self.start()

    @property
    def fits(self):
        """Общая громкость имеет смысл, когда звук идёт через систему, а не мимо неё или нетронутым в ресивер."""
        return self.app.settings["volume_system"] and not self.app.settings["audio_device"].startswith("alsa/") and not self.app.settings["pass_on"]

    def sink(self):
        name = self.app.settings["audio_device"]
        return name[9:] if name.startswith("pipewire/") else "@DEFAULT_SINK@"

    # ---- запуск и остановка --------------------------------------------------------
    def start(self):
        if not self.fits or self.watch or not shutil.which("pactl"):
            return
        try:
            self.watch = self.launcher.spawnv(["pactl", "subscribe"])
        except GLib.Error:
            return
        stream, watch = Gio.DataInputStream(base_stream=self.watch.get_stdout_pipe()), self.watch

        def line(s, result):
            try:
                text = s.read_line_finish_utf8(result)[0]
            except GLib.Error:
                text = None
            if watch is not self.watch:
                return
            if text is None:  # звуковая система перезапускается: подключимся снова
                self.watch = None
                self.set_alive(False)
                self.again = self.again or GLib.timeout_add_seconds(5, self._again)
                return
            if " on sink #" in text or " on server" in text:
                self.look()
            s.read_line_async(GLib.PRIORITY_DEFAULT, None, line)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, line)
        self.look()

    def _again(self):
        self.again = 0
        self.start()
        return False

    def stop(self):
        watch, self.watch = self.watch, None
        if watch:
            watch.force_exit()
        for name in ("asked", "again"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)
        self.set_alive(False)

    close = stop

    def _setting(self, name, _value):
        if name not in ("volume_system", "audio_device", "pass_on"):
            return
        if not self.fits:
            was = self.alive
            self.stop()
            if was:  # своя громкость начинается со 100 %: на слух ничего не меняется
                self.app.player.show_volume(max(100, self.app.settings["volume"]), False)
                self.app.player.apply_volume()
        elif self.watch:
            self.look()
        else:
            self.start()

    def set_alive(self, on):
        if on != self.alive:
            self.alive = on
            self.app.player.apply_volume()

    # ---- система -> программа --------------------------------------------------------
    def look(self):
        if not self.asked:
            self.asked = GLib.timeout_add(60, self._look)

    def _look(self):
        self.asked = 0
        watch = self.watch

        def got(answer):
            if watch is not self.watch or not watch:
                return
            now = parse(*answer)
            if not now:
                return self.set_alive(False)
            if self.busy or self.want or GLib.get_monotonic_time() / 1e6 - self.hush < SELF:
                return self.look() if not self.asked else None
            p, s = self.app.player, self.app.settings
            level, muted = now
            if level >= 100 and s["volume"] > 100 and self.alive:
                level = s["volume"]  # усиление программы поверх полной громкости системы
            self.alive = True
            p.show_volume(level if level == s["volume"] else min(100, level), muted)  # усиление самой Ubuntu второй раз не прибавляем
            p.apply_volume()
        self._ask(["get-sink-volume", "get-sink-mute"], got)

    def _ask(self, names, done, found=()):
        if len(found) == len(names):
            return done(found)
        self._run([names[len(found)], self.sink()], lambda text: self._ask(names, done, (*found, text)))

    def _run(self, args, done):
        def end(process, result):
            try:
                text = process.communicate_utf8_finish(result)[1]
            except GLib.Error:
                text = ""
            done(text or "")
        try:
            self.launcher.spawnv(["pactl", *args]).communicate_utf8_async(None, None, end)
        except GLib.Error:
            done("")

    # ---- программа -> система --------------------------------------------------------
    def put(self, level=None, mute=None):
        """Полосу тянут быстро: отправляем только последнее значение, следующее - когда применилось прежнее."""
        old = self.want or {}
        self.want = {**old, **({"volume": level} if level is not None else {}), **({"mute": mute} if mute is not None else {})}
        self._push()

    def _push(self):
        if self.busy or not self.want:
            return
        name = next(iter(self.want))
        value = self.want.pop(name)
        self.busy = True

        def done(_text):
            self.busy, self.hush = False, GLib.get_monotonic_time() / 1e6
            self._push()
        self._run(["set-sink-volume", self.sink(), f"{min(100, value):.0f}%"] if name == "volume" else ["set-sink-mute", self.sink(), str(int(value))], done)
