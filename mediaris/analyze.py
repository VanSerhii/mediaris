"""Настоящая волна и спектр песни. Файл разбирается заранее, поэтому картинка точно совпадает со звуком."""
import math
import os
import subprocess

import numpy as np

from .base import cache_path, key

RATE = 22050
FPS = 30
BANDS = 48
POINTS = 900
SIZE = 2048
HOP = RATE // FPS


def edges(bands=BANDS, low=40.0, high=10500.0):
    freqs = np.geomspace(low, high, bands + 1)
    marks = freqs * SIZE / RATE
    return marks


class Bands:
    """Блок звука -> высоты полос 0..1."""

    def __init__(self):
        marks = edges()
        self.window = np.hanning(SIZE).astype(np.float32)
        bins = SIZE // 2 + 1
        weights = np.zeros((BANDS, bins), np.float32)
        for i in range(BANDS):
            a, b = marks[i], marks[i + 1]
            if b - a < 1.6:  # на басах полоса уже одного отсчёта: берём соседние с весом
                centre = (a + b) / 2
                left = int(centre)
                weights[i, left], weights[i, left + 1] = 1 - (centre - left), centre - left
            else:
                weights[i, int(round(a)):max(int(round(a)) + 1, int(round(b)))] = 1
            weights[i] /= max(1e-9, weights[i].sum())
        self.weights = weights
        self.tilt = np.linspace(-4, 16, BANDS, dtype=np.float32)  # верх музыки тише низа

    def levels(self, frames):
        power = np.abs(np.fft.rfft(frames * self.window, axis=-1)).astype(np.float32) ** 2
        level = 10 * np.log10(power @ self.weights.T / (SIZE * SIZE / 16) + 1e-10) + self.tilt
        return np.clip((level + 62) / 60, 0, 1)


def pcm(path, seconds=0):
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE)]
    if seconds:
        command += ["-t", str(seconds)]
    return subprocess.Popen(command + ["-f", "s16le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL)


def cached(path):
    try:
        return cache_path("wave", key(f"{path}{os.path.getmtime(path)}") + ".npz")
    except OSError:
        return ""


def analyze(path, length=0, limit=3 * 3600):
    """Возвращает путь к .npz: wave [POINTS x 3] - низ, середина, верх; bands [кадры x BANDS]."""
    target = cached(path)
    if not target:
        return ""
    if os.path.exists(target):
        os.utime(target)
        return target
    if length > limit:
        return ""
    spectrum_wanted = length < 1200
    maker, process = Bands(), pcm(path)
    tail = np.zeros(SIZE - HOP, np.float32)
    spectrum, parts = [], []
    block = HOP * FPS * 20
    # три части громкости простыми фильтрами: разность средних
    while True:
        raw = process.stdout.read(block * 2)
        if not raw:
            break
        sound = np.frombuffer(raw[:len(raw) // 2 * 2], "<i2").astype(np.float32) / 32768
        if len(sound) % HOP:
            sound = np.pad(sound, (0, HOP - len(sound) % HOP))
        whole = np.concatenate([tail, sound])
        frames = np.lib.stride_tricks.sliding_window_view(whole, SIZE)[::HOP]
        tail = whole[-(SIZE - HOP):]
        if spectrum_wanted:
            spectrum.append((maker.levels(frames) * 255).astype(np.uint8))
        chunk = sound.reshape(-1, HOP)
        power = np.abs(np.fft.rfft(chunk, axis=1)) ** 2 / (HOP * HOP / 2)
        step = RATE / HOP
        low, mid = int(200 / step), int(2500 / step)
        parts.append(np.sqrt(np.stack([power[:, 1:low].sum(1), power[:, low:mid].sum(1),
                                       power[:, mid:].sum(1)], 1)).astype(np.float32))
    process.stdout.close()
    process.wait()
    if not parts:
        return ""
    loud = np.concatenate(parts)
    marks = np.linspace(0, len(loud), POINTS + 1).astype(int)
    wave = np.stack([loud[a:max(a + 1, b)].max(0) * .6 + loud[a:max(a + 1, b)].mean(0) * .4
                     for a, b in zip(np.minimum(marks[:-1], len(loud) - 1), marks[1:])])
    top = np.percentile(wave.sum(1), 99.5) or 1
    wave = np.clip(wave / max(top, 1e-4), 0, 1)
    bands = np.concatenate(spectrum) if spectrum else np.zeros((0, BANDS), np.uint8)
    temp = target + ".part.npz"
    np.savez(temp, wave=wave.astype(np.float32), bands=bands)
    os.replace(temp, target)
    _trim()
    return target


def _trim(limit=400 * 1024 * 1024):
    folder = cache_path("wave")
    files = sorted(((e.stat().st_mtime, e.stat().st_size, e.path) for e in os.scandir(folder)), reverse=True)
    total = 0
    for _m, size, path in files:
        total += size
        if total > limit:
            os.unlink(path)


# ---- эквалайзер: та же формула, что у фильтра ffmpeg «equalizer» -----------

EQ_FREQS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
EQ_WIDTH = 1.3  # октавы


def eq_curve(gains, freqs, rate=48000):
    """Настоящая частотная характеристика цепочки фильтров, дБ."""
    freqs = np.asarray(freqs, float)
    z = np.exp(-1j * 2 * math.pi * freqs / rate)
    total = np.zeros_like(freqs)
    for centre, gain in zip(EQ_FREQS, gains):
        if abs(gain) < .01:
            continue
        a = 10 ** (gain / 40)
        w = 2 * math.pi * centre / rate
        alpha = math.sin(w) * math.sinh(math.log(2) / 2 * EQ_WIDTH * w / math.sin(w))
        b0, b1, b2 = 1 + alpha * a, -2 * math.cos(w), 1 - alpha * a
        a0, a2 = 1 + alpha / a, 1 - alpha / a
        total += 20 * np.log10(np.abs((b0 + b1 * z + b2 * z * z) / (a0 + b1 * z + a2 * z * z)))
    return total


PRESETS = {
    "flat": ("Ровно", [0] * 10), "bass": ("Бас", [7, 6, 5, 2.5, 0, 0, 0, 0, 0, 0]),
    "rock": ("Рок", [5, 4, 2, 0, -1, -.5, 1.5, 3, 4, 4]), "pop": ("Поп", [-1, 1, 3, 4, 3, 1, 0, 0, 1, 1.5]),
    "electronic": ("Электроника", [6, 5, 2, 0, -2, 0, 1, 2, 4, 5]),
    "hiphop": ("Хип-хоп", [6, 5, 2, 3, -1, -1, 1, 0, 2, 3]),
    "jazz": ("Джаз", [3, 2, 1, 2, -1, -1, 0, 1, 2, 3]), "classic": ("Классика", [3, 2, 1, 1, 0, 0, 0, 1.5, 3, 4]),
    "acoustic": ("Акустика", [4, 4, 3, 1, 1.5, 1.5, 3, 3.5, 3, 2]),
    "vocal": ("Голос", [-3, -3, -2, 1, 3.5, 4, 3.5, 2, 0, -1]),
    "cinema": ("Кино", [5, 4, 2, 0, 0, 1.5, 2.5, 2.5, 2, 1]), "news": ("Новости и речь", [-8, -5, -1, 1, 2, 4, 5, 3, 0, -3]),
    "laptop": ("Динамики ноутбука", [-4, 0, 4, 5, 3, 1, 1.5, 2, 3, 3]),
    "night": ("Тихо ночью", [-3, -2, 0, 1, 2, 2, 1.5, 0, -2, -3]),
}
