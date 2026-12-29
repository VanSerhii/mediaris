"""Голосовой поиск. Речь распознаётся на этом компьютере и никуда не уходит: ни запись, ни текст.
Нужные файлы (движок sherpa-onnx и языковая модель) скачиваются один раз, после согласия, из официальных мест: PyPI и GitHub."""
import contextlib
import fcntl
import glob
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

from . import base
from .base import _

WHEELS = "https://files.pythonhosted.org/packages/"
MODELS = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
ENGINE = "2.0.4"
# язык: (модель, вид, мегабайт, сумма архива, файлы и их размер). Для турецкого хорошей небольшой модели нет.
RUSSIAN = ("sherpa-onnx-nemo-ctc-punct-giga-am-v3-russian-2025-12-16", "ctc", 156, "20e41e160efa6f2460a7ef6554cdbbb9e8fffb2b92e6bc708e9406bd8b9256ea",
           {"model.int8.onnx": 224893661, "tokens.txt": 2007})
EUROPE = ("sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8", "transducer", 466, "45894326b0394a80b928be7f80dad937e94275acd0ebbd8de356c95f4d539f9d",
          {"encoder.int8.onnx": 42455691, "encoder.int8.weights": 610897920, "decoder.int8.onnx": 11845274, "joiner.int8.onnx": 6355277, "tokens.txt": 93939})
MODEL = {"ru": RUSSIAN, **{k: EUROPE for k in ("uk", "en", "pl", "de", "es", "fr", "it", "pt")}}
PLACE = os.path.join(base.DATA, "speech")
RATE = 16000


def model():
    return MODEL.get(base.language)


def possible():
    """Есть ли смысл показывать микрофон на этом компьютере и языке."""
    return bool(model()) and platform.machine() == "x86_64" and sys.version_info >= (3, 10) and bool(recorder())


def recorder():
    fake = os.environ.get("MEDIARIS_MIC")
    if fake:
        return fake.split()
    if shutil.which("parec"):
        return ["parec", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=60", "--client-name=Mediaris"]
    if shutil.which("pw-record"):
        return ["pw-record", "--raw", "--format=s16", f"--rate={RATE}", "--channels=1", "-"]
    return None


def library():
    return os.path.join(PLACE, f"engine-{ENGINE}-py{sys.version_info[0]}{sys.version_info[1]}")


def complete(folder, files):
    """Все ли части на месте и целиком ли: наполовину скачанная модель не должна считаться готовой."""
    try:
        return all(os.path.getsize(os.path.join(folder, name)) == size for name, size in files.items())
    except OSError:
        return False


def have_model():
    return bool(model()) and complete(os.path.join(PLACE, model()[0]), model()[4])


def ready():
    return have_model() and os.path.exists(os.path.join(library(), "done"))


@contextlib.contextmanager
def alone():
    """Скачивает всегда кто-то один: второй ждёт и находит всё уже готовым."""
    os.makedirs(PLACE, exist_ok=True)
    with open(os.path.join(PLACE, "lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def weight():
    """Сколько мегабайт ещё скачать."""
    return weight_engine() + (0 if have_model() else model()[2])


# ---- отдельный процесс: python3 -m mediaris.worker speech|speech-get ----------------------------
def wheels():
    """Адреса и суммы движка: спрашиваем PyPI, он отдаёт сумму каждого файла."""
    tag = f"cp{sys.version_info[0]}{sys.version_info[1]}"
    out = []
    for name in ("sherpa-onnx-core", "sherpa-onnx"):
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{ENGINE}/json", timeout=20) as answer:
            files = json.load(answer)["urls"]
        fit = [f for f in files if f["filename"].endswith("x86_64.whl") and "manylinux" in f["filename"] and (name.endswith("core") or f"-{tag}-" in f["filename"])]
        if not fit:
            raise OSError(_("Для вашей версии системы движка распознавания пока нет"))
        out.append((fit[0]["url"], fit[0]["digests"]["sha256"]))
    return out


def grab(url, path, tell, start, whole, check=""):
    """Скачать файл, сообщая сколько готово, и сверить сумму."""
    total, digest = 0, hashlib.sha256()
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": base.USER_AGENT}), timeout=30) as answer, open(path, "wb") as f:
        while piece := answer.read(1 << 18):
            f.write(piece)
            digest.update(piece)
            total += len(piece)
            tell(part=min(.99, (start + total) / whole))
    if check and digest.hexdigest() != check:
        os.unlink(path)
        raise OSError(_("Файл скачался с ошибкой, попробуйте ещё раз"))
    return total


def weight_engine():
    return 0 if os.path.exists(os.path.join(library(), "done")) else 17


def engine(tell, whole):
    """Движок общий для распознавания и для голоса."""
    os.makedirs(PLACE, exist_ok=True)
    done = 0
    if weight_engine():
        shutil.rmtree(library(), ignore_errors=True)
        os.makedirs(library())
        for url, check in wheels():
            path = os.path.join(PLACE, "engine.part")
            done += grab(url, path, tell, done, whole << 20, check)
            with zipfile.ZipFile(path) as z:
                z.extractall(library())  # zipfile сам не пускает файлы за пределы папки
            os.unlink(path)
        open(os.path.join(library(), "done"), "w").close()
    return done


def unpack(url, goal, tell, done, whole, check=""):
    """Скачать архив модели и поставить её на место целиком: недокачанной она не бывает."""
    path, raw = os.path.join(PLACE, "model.part"), os.path.join(PLACE, "unpack")
    grab(url, path, tell, done, whole, check)
    shutil.rmtree(raw, ignore_errors=True)
    with tarfile.open(path) as t:
        t.extractall(raw, filter="data")
    os.unlink(path)
    shutil.rmtree(goal, ignore_errors=True)
    os.replace(glob.glob(raw + "/*/")[0].rstrip("/"), goal)
    shutil.rmtree(raw, ignore_errors=True)


def download(tell):
    with alone():
        whole, kind = weight(), model()
        done = engine(tell, whole)
        if not have_model():
            unpack(MODELS + kind[0] + ".tar.bz2", os.path.join(PLACE, kind[0]), tell, done, whole << 20, kind[3])
    tell(done=True)


def listen(tell):
    """Слушает до паузы после слов, самое большее десять секунд, и отдаёт текст."""
    import numpy
    sys.path.insert(0, library())
    mic = subprocess.Popen(recorder(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    tell(stage="listen")
    chunks, quiet, spoken, floor, began = [], 0.0, 0.0, None, time.monotonic()
    step = RATE // 20
    try:
        while time.monotonic() - began < 10:
            data = mic.stdout.read(step * 2)
            if len(data) < step * 2:
                break
            x = numpy.frombuffer(data, "<i2").astype(numpy.float32) / 32768
            chunks.append(x)
            loud = float(numpy.sqrt((x * x).mean()))
            floor = loud if floor is None else min(floor * 1.02 + 1e-5, max(loud, 1e-4))  # тишина в комнате у всех разная
            voice = loud > max(.012, floor * 3)
            spoken, quiet = (spoken + .05, 0) if voice else (spoken, quiet + .05)
            tell(level=min(1.0, loud * 9))
            if spoken > .25 and quiet > .9 or spoken < .1 and quiet > 6:
                break
    finally:
        mic.kill()
    if spoken < .15 or not chunks:
        return tell(done=True, text="")
    tell(stage="think")
    import sherpa_onnx
    place = os.path.join(PLACE, model()[0]) + "/"
    threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    if model()[1] == "ctc":
        r = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(model=place + "model.int8.onnx", tokens=place + "tokens.txt", num_threads=threads)
    else:
        r = sherpa_onnx.OfflineRecognizer.from_transducer(encoder=place + "encoder.int8.onnx", decoder=place + "decoder.int8.onnx", joiner=place + "joiner.int8.onnx", tokens=place + "tokens.txt",
                                                          model_type="nemo_transducer", num_threads=threads)
    s = r.create_stream()
    s.accept_waveform(RATE, numpy.concatenate(chunks))
    r.decode_stream(s)
    tell(done=True, text=tidy(s.result.text), wish=wish(s.result.text), raw=s.result.text)


WISH = (("radio", r"радио\w*|станци\w+|radio|station|sender|stacj\w+|emisora|emissora|stazione"), ("music", r"песн\w+|пісн\w+|музык\w+|музик\w+|альбом\w*|song|music|album|musik|lied|piosenk\w+|muzyk\w+|canci[oó]n|m[uú]sica|chanson|musique|canzone|musica"),
        ("tv", r"канал\w*|телеканал\w*|channel|kana[lł]\w*|canal|cha[iî]ne|canale"), ("film", r"фильм\w*|фільм\w*|сериал\w*|серіал\w*|мультфильм\w*|кино|кіно|movie|film\w*|serial\w*|series|serie\w*|pel[ií]cula"))


def wish(text):
    """О чём просят: «включи радио джаз» -> radio. Смотрим только первые слова, дальше уже само название."""
    head = re.sub(r"[«»„“”\"().,!?;:]+", " ", text or "").lower().split()[:4]
    return next((kind for word in head for kind, words in WISH if re.fullmatch(words, word)), "") if len(head) > 1 else ""


ASK = re.compile(r"^(?:(?:пожалуйста|я|хочу|давай|мне|посмотреть|смотреть|посмотрим|найди|найти|найдите|поищи|покажи|включи|открой|запусти|послушать|слушать|поставь|песню|песни|музыку|альбом|канал|телеканал|радиостанцию|станцию|радио|послухати|пісню|музику|радіо|song|music|album|channel|radio|fernsehsender|piosenkę|muzykę|kanał|canción|música|chanson|musique|canzone|musica|canale|canal|фильм|сериал|мультфильм|кино|"
                 r"знайди|покажи|увімкни|хочу подивитися|фільм|серіал|find|search for|search|show me|show|play|watch|the movie|movie|znajdź|pokaż|włącz|obejrzeć|serial|"
                 r"suche|zeige|spiele|busca|buscar|pon|cherche|montre|cerca|mostra|procura|procurar|film|filme|película)\s+)+", re.I)


def tidy(text):
    """«Хочу посмотреть „Дюна, часть третья“.» -> «Дюна часть третья»"""
    text = re.sub(r"\s+", " ", re.sub(r"[«»„“”\"().,!?;:]+", " ", text or "")).strip()
    short = ASK.sub("", text + " ").strip()
    return short or text
