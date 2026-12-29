"""Ответ голосом. Речь создаётся на этом компьютере моделью Supertonic 3 (Supertone Inc., OpenRAIL-M) или русскими голосами Piper
(«Дмитрий» и «Денис», записи CC0 из NabuCasa/voice-datasets). Движок тот же, что у распознавания."""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile

from . import base, speech, stress
from .base import _

NAME = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/" + NAME + ".tar.bz2"
SUM = "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"
SIZE = 123
FILES = {"duration_predictor.int8.onnx": 3700147, "text_encoder.int8.onnx": 36416150, "vector_estimator.int8.onnx": 78400833, "vocoder.int8.onnx": 25991073, "voice.bin": 517168,
         "unicode_indexer.bin": 262144, "tts.json": 8253}
PLACE = os.path.join(speech.PLACE, NAME)
# по-русски чужие имена читаются лучше, если написать их как слышится
LOUD = {"ru": {"Jellyfin": "Джеллифин", "Plex": "Плекс", "Emby": "Эмби", "Lampac": "Лампак", "Lampa": "Лампа", "Mediaris": "Медиарис", "DLNA": "ди эл эн эй"},
        "uk": {"Jellyfin": "Джеліфін", "Plex": "Плекс", "Emby": "Ембі", "Lampac": "Лампак", "Lampa": "Лампа", "Mediaris": "Медіаріс"}}


def players(rate=44100):
    """Чем выводить звук, по порядку. Если первый откажет, звук отдаётся следующему."""
    fake = os.environ.get("MEDIARIS_SPEAKER")
    if fake:
        return [fake.split()]
    rows = [["pw-cat", "--playback", "--raw", "--format=s16", f"--rate={rate}", "--channels=1", "-"],  # без --raw он ждёт готовый звуковой файл и молча выходит
            ["pacat", "--playback", "--raw", "--format=s16le", f"--rate={rate}", "--channels=1", "--latency-msec=120", "--client-name=Mediaris"],
            ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-"]]
    return [r for r in rows if shutil.which(r[0])]


class Speaker:
    """Пишет звук в проигрыватель; отказал - всё сказанное начинает заново следующий."""

    def __init__(self, rate=44100):
        self.rows, self.told, self.out, self.why = players(rate), b"", None, ""

    def _open(self):
        self.log = tempfile.TemporaryFile()
        self.out = subprocess.Popen(self.rows[0], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log)

    def _failed(self):
        self.log.seek(0)
        self.why = f"{self.rows[0][0]}: {self.log.read().decode(errors='replace').strip()[-160:] or self.out.poll()}"
        self.out.kill() if self.out.poll() is None else None
        self.rows.pop(0)
        self.out = None

    def _give(self, data):
        self.out.stdin.write(data)
        self.out.stdin.flush()

    def write(self, data):
        self.told += data
        while self.rows:
            try:
                if self.out:
                    return self._give(data)
                self._open()
                return self._give(self.told)
            except OSError:
                self._failed()

    def finish(self):
        """Дождаться конца. Правда - если звук действительно проигран."""
        while self.rows:
            try:
                if not self.out:
                    self._open()
                    self._give(self.told)
                self.out.stdin.close()
                if self.out.wait() == 0:
                    return True
            except OSError:
                pass
            self._failed()
        return False

    def kill(self):
        if self.out and self.out.poll() is None:
            self.out.kill()


def possible():
    return platform.machine() == "x86_64" and bool(players())


def ready():
    return os.path.exists(os.path.join(speech.library(), "done")) and speech.complete(PLACE, FILES)


def weight():
    """Сколько скачивать, МБ."""
    return SIZE + speech.weight_engine()


BEST = 7  # по-русски на слух лучший


def voices():
    return [(i, f"{_('Женский') if i < 5 else _('Мужской')} {i % 5 + 1}") for i in (BEST, *(n for n in range(10) if n != BEST))]


def dictionary():
    """Словарь ударений: 800 тысяч русских слов из пакета espeak-ng-data."""
    for path in stress.SYSTEM:
        try:
            return stress.Book(path)
        except (OSError, ValueError, IndexError):
            continue
    return None


def corrected(text, own):
    """Свои поправки: {как написано: как читать}. -> (текст, ударения для словаря)"""
    marks = dict(stress.OWN)
    for word, how in own.items():
        clean = []
        for part in how.split():
            said, n = stress.split(part)
            clean.append(said)
            if n and said:
                marks[said] = n
        if clean:
            text = re.sub(rf"(?i)(?<!\w){re.escape(word)}(?!\w)", lambda _m, c=" ".join(clean): c, text)
    return text, marks


ONES = "ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать".split()
TENS = " . двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split(" ")
HUNDREDS = " сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split(" ")


def words(n):
    """Число словами по-русски, до 9999: цифры модель читает ненадёжно."""
    out = []
    if n >= 1000:
        k = n // 1000
        out += ([] if k == 1 else [{2: "две"}.get(k, ONES[k])]) + ["тысяча" if k == 1 else "тысячи" if k < 5 else "тысяч"]
        n %= 1000
        if not n:
            return " ".join(out)
    if n >= 100:
        out.append(HUNDREDS[n // 100])
        n %= 100
    if n >= 20:
        out.append(TENS[n // 10])
        n %= 10
    if n or not out:
        out.append(ONES[n])
    return " ".join(out)


def loud(text, language):
    """Текст с экрана -> текст для голоса."""
    for a, b in LOUD.get(language, {}).items():
        text = re.sub(rf"\b{a}\b", b, text)
    text = re.sub(r"[·|*_#]+", ", ", text)
    if language == "ru":
        text = re.sub(r"\d{1,4}", lambda m: words(int(m[0])), text)
    return re.sub(r"\s+", " ", text).strip()


def pieces(text):
    """По предложениям: первое звучит сразу, пока готовятся остальные."""
    out = []
    for part in re.split(r"(?<=[.!?…])\s+", text):
        if out and len(out[-1]) < 25:
            out[-1] += " " + part
        elif part:
            out.append(part)
    return out


# ---- отдельный процесс ---------------------------------------------------------------------
def download(tell):
    with speech.alone():
        whole = weight()
        done = speech.engine(tell, whole)
        if not ready():
            speech.unpack(URL, PLACE, tell, done, whole << 20, SUM)
    tell(done=True)


def make(who, marks):
    """Голос, готовый говорить: (движок, как сказать кусок текста)."""
    import sherpa_onnx as s
    cores = os.cpu_count() or 2
    at = lambda name: os.path.join(PLACE, name)
    tts = s.OfflineTts(s.OfflineTtsConfig(model=s.OfflineTtsModelConfig(num_threads=max(1, min(4, cores // 2)), supertonic=s.OfflineTtsSupertonicModelConfig(
        duration_predictor=at("duration_predictor.int8.onnx"), text_encoder=at("text_encoder.int8.onnx"), vector_estimator=at("vector_estimator.int8.onnx"), vocoder=at("vocoder.int8.onnx"),
        tts_json=at("tts.json"), unicode_indexer=at("unicode_indexer.bin"), voice_style=at("voice.bin")))))
    book = dictionary() if base.language == "ru" else None

    def one(part):
        how = s.GenerationConfig()
        # шагов больше - речь чище; на слабом процессоре важнее ответить без паузы
        how.sid, how.num_steps, how.speed, how.extra = who if 0 <= who < 10 else BEST, 16 if cores >= 4 else 8, 1.0, {"lang": base.language}
        return tts.generate(stress.put_marks(part, marks, book) if base.language == "ru" else part, how)
    return tts, one


def speak(text, voice, tell, loudness=1.0, own=None):
    import numpy
    sys.path.insert(0, speech.library())
    text, marks = corrected(loud(text, base.language), own or {}) if base.language == "ru" else (loud(text, base.language), {})
    tts, one = make(voice, marks)
    out = Speaker(tts.sample_rate)
    try:
        for i, part in enumerate(pieces(text)):
            sound = numpy.array(one(part).samples, dtype=numpy.float32)
            top = float(numpy.abs(sound).max()) if len(sound) else 0
            if top > .05:
                sound = sound * min(4, .7 / top)  # голоса записаны с разной громкостью
            if not i:
                tell(stage="speak")
            out.write((numpy.clip(numpy.concatenate([sound, numpy.zeros(int(tts.sample_rate * .22), numpy.float32)]) * loudness, -1, 1) * 32000).astype("<i2").tobytes())
        fine = out.finish()
    finally:
        out.kill()
    tell(done=True, **({} if fine else {"error": f"{_('Голос создан, но звук не проигрывается')}: {out.why}"}))


# ---- из окна программы -----------------------------------------------------------------------
class Voice:
    """Говорит по одному ответу: новый прерывает прежний."""

    def __init__(self, app):
        self.app, self.job, self.watchers = app, None, []

    def _tell(self):
        for call in list(self.watchers):
            call()

    @property
    def talking(self):
        return self.job is not None

    def wanted(self, asked):
        """asked - вопрос был голосом. По настройке отвечаем только на такие, на все или никогда."""
        how = self.app.settings["voice_answer"]
        return possible() and ready() and (how == "always" or how == "voice" and asked)

    def say(self, text, force=False, after=None, own=None):
        self.stop()
        if not text or not possible() or not ready():
            return False

        job = [None]

        def end():
            if self.job is job[0]:
                self.job = None
                self.duck(False)
                self._tell()
                if after:
                    after()

        def line(m):
            if m.get("stage") == "speak" and self.job is job[0]:
                self.duck(True)
            if m.get("error"):
                self.app.toast(m["error"])
        settings = self.app.settings
        self.job = job[0] = self.app.work(["say", str(settings["voice_id"]), str(settings["voice_loud"]), text[:900], *([json.dumps(own)] if own else [])], line, end)
        self._tell()
        return True

    def duck(self, on):
        """Пока звучит ответ, фильм и музыка становятся тише."""
        p, usual = self.app.player, self.app.player.loudness
        if p.current and not p.untouched:
            p.mpv["volume"] = usual * .3 if on else usual

    def stop(self):
        job, self.job = self.job, None
        if job and hasattr(job, "send_signal"):
            job.send_signal(15)
            self.duck(False)
            self._tell()
