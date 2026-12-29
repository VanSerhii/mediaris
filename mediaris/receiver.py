"""Куда уходит звук: колонки, HDMI, оптика, USB, Bluetooth, AirPlay. И передача на ресивер без изменений (passthrough)."""
import glob
import json
import os
import re
import subprocess
import tempfile

from .base import _

# имя в mpv, название, имя у PipeWire, номер в описании HDMI, проходит ли по оптике, кодеки дорожек
FORMATS = [("ac3", "Dolby Digital", "AC3", 0x2, True, ("ac3",)),
           ("eac3", "Dolby Digital Plus, Atmos", "EAC3", 0xA, False, ("eac3",)),
           ("dts", "DTS", "DTS", 0x7, True, ("dts", "dca")),
           ("dts-hd", "DTS-HD, DTS:X", "DTSHD", 0xB, False, ("dts", "dca")),
           ("truehd", "Dolby TrueHD, Atmos", "TRUEHD", 0xC, False, ("truehd", "mlp"))]
KINDS = {"hdmi": ("video-display-symbolic", "HDMI"), "optic": ("audio-card-symbolic", "S/PDIF"), "usb": ("drive-harddisk-usb-symbolic", "USB"),
         "bluetooth": ("bluetooth-active-symbolic", "Bluetooth"), "airplay": ("network-wireless-symbolic", "AirPlay"),
         "net": ("network-server-symbolic", ""), "card": ("audio-speakers-symbolic", ""), "effect": ("mx-eq-symbolic", "")}
CARRY = ("hdmi", "optic", "usb")  # только по таким проводам Dolby и DTS можно передать нетронутыми


def _run(*command, wait=4):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=wait).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def kind(props):
    text = " ".join(str(props.get(k, "")) for k in ("node.name", "node.description", "device.profile.name", "api.alsa.path", "device.api", "factory.name")).lower()
    if "raop" in text:
        return "airplay"
    if "bluez" in text:
        return "bluetooth"
    if re.search(r"\b(rtp|roc|snapcast|tunnel)[-_. ]", text):
        return "net"
    if not (props.get("device.api") or props.get("device.id") or props.get("api.alsa.path") or str(props.get("node.name", "")).startswith("alsa_")):
        return "effect"  # Auralis, Easy Effects и подобные: принимают обычный звук и передают его дальше
    if "hdmi" in text or "displayport" in text:
        return "hdmi"
    if "iec958" in text or "spdif" in text or "s/pdif" in text:
        return "optic"
    if props.get("device.bus") == "usb" or "usb" in text:
        return "usb"
    return "card"


def sinks(dump=None):
    """Выходы звука, которые сейчас видит система: [{id, name, title, kind, card, main}]."""
    try:
        rows = json.loads(dump if dump is not None else _run("pw-dump") or "[]")
    except ValueError:
        return []
    main = ""
    for r in rows:
        for m in r.get("metadata") or []:
            if m.get("key") == "default.audio.sink" and isinstance(m.get("value"), dict):
                main = m["value"].get("name", "")
    out = []
    for r in rows:
        props = (r.get("info") or {}).get("props") or {}
        if props.get("media.class") in ("Audio/Sink", "Audio/Sink/Virtual", "Audio/Duplex") and props.get("node.name"):
            card = props.get("api.alsa.pcm.card", props.get("alsa.card"))
            out.append({"id": r["id"], "name": props["node.name"], "title": props.get("node.description") or props.get("node.nick") or props["node.name"],
                        "kind": kind(props), "card": int(card) if str(card or "").isdigit() else None, "main": props["node.name"] == main})
    seen = {}
    for r in sorted(out, key=lambda r: not r["main"]):  # у обработчиков звука бывает по два выхода с одним именем, нужен рабочий
        seen.setdefault((r["title"], r["kind"]) if r["kind"] == "effect" else r["name"], r)
    return [r for r in out if r in seen.values()]


def monitors(root="/proc/asound"):
    """Что ресивер или телевизор сам сообщает о себе по HDMI: [{card, name, codes, channels}]."""
    out = []
    for path in sorted(glob.glob(os.path.join(root, "card*", "eld#*"))):
        try:
            with open(path) as f:
                text = f.read()
        except OSError:
            continue
        found = dict(re.findall(r"^(\w+)\s+(.*)$", text, re.M))
        if found.get("eld_valid", "0").strip() != "1":
            continue
        codes, channels = set(), 0
        for key, value in found.items():
            code = re.match(r"\[0x([0-9a-f]+)\]", value) if key.endswith("_coding_type") else None
            if code:
                codes.add(int(code[1], 16))
                if int(code[1], 16) == 1:
                    channels = max(channels, int(found.get(key.replace("_coding_type", "_channels"), "0").strip() or 0))
        out.append({"card": int(re.search(r"card(\d+)", path)[1]), "name": found.get("monitor_name", "").strip(), "codes": codes, "channels": channels})
    return out


def chosen(settings, rows):
    """Выход, на который пойдёт звук."""
    if settings["audio_device"].startswith("alsa/"):
        name = settings["audio_device"]
        return {"id": None, "name": name, "title": name, "kind": "hdmi" if "hdmi" in name else "optic", "card": None, "main": False}
    name = settings["audio_device"].partition("/")[2]
    return next((r for r in rows if r["name"] == name), None) or next((r for r in rows if r["main"]), None)


def understands(sink, screens):
    """{формат: да, нет или None - неизвестно}. HDMI отвечает точно, у оптики известен предел, остальное не знаем."""
    if sink and sink["kind"] == "optic":
        return {f[0]: None if f[4] else False for f in FORMATS}
    mine = [m for m in screens if sink and sink["card"] in (None, m["card"])] if sink and sink["kind"] == "hdmi" else []
    if not mine:
        return {f[0]: False if sink and sink["kind"] in ("bluetooth", "airplay") else None for f in FORMATS}
    codes = set().union(*(m["codes"] for m in mine))
    return {f[0]: f[3] in codes for f in FORMATS}


def wanted(settings, able):
    """Форматы, которые отдаём без изменений: отмеченные пользователем, а в режиме «сам» - те, что ресивер понимает."""
    picked = settings["pass_codecs"]
    if picked == ["auto"]:
        return [f[0] for f in FORMATS if able[f[0]] or able[f[0]] is None and f[4]]
    return [f[0] for f in FORMATS if f[0] in picked]


def find(settings, rows, screens):
    """Ресивер: (выход, что он понимает, что ему отдавать). Сначала выбранный выход, потом любой HDMI или оптика. Нет такого - (None, {}, [])."""
    first = chosen(settings, rows)
    for sink in [first] + [r for r in rows if r is not first and r["kind"] in ("hdmi", "optic")]:
        if sink and sink["kind"] in CARRY:
            able = understands(sink, screens)
            formats = wanted(settings, able)
            if sink["kind"] == "usb" and settings["pass_codecs"] == ["auto"]:
                continue  # обычные USB-наушники превратили бы такой поток в шум, поэтому только если форматы отмечены вручную
            if formats:
                return sink, able, formats
    return None, {}, []


def open_gate(sink, codecs):
    """PipeWire пропускает неизменённый звук, только если выходу разрешены эти форматы."""
    if not sink or sink["id"] is None:
        return
    names = " ".join(["PCM"] + [f[2] for f in FORMATS if f[0] in codecs])
    _run("pw-cli", "set-param", str(sink["id"]), "Props", "{ iec958Codecs: [ %s ] }" % names)


def passes(codec, codecs):
    """Пойдёт ли дорожка с таким кодеком на ресивер как есть."""
    return any(codec in f[5] and f[0] in codecs for f in FORMATS)


def describe(params):
    """Словами - что на самом деле уходит на выход прямо сейчас."""
    if not params:
        return ""
    form = params.get("format") or ""
    if form.startswith("spdif-"):
        name = next((f[1] for f in FORMATS if f[0] == form[6:].replace("dtshd", "dts-hd")), form[6:].upper())
        return f"{name.split(',')[0]} · {_('без изменений')}"
    count = params.get("channel-count") or 0
    shape = {1: _("моно"), 2: _("стерео"), 6: "5.1", 8: "7.1"}.get(count, f"{count} {_('кан.')}")
    return f"PCM {shape} · {(params.get('samplerate') or 0) / 1000:g} {_('кГц')}"


SPOTS = {2: ["FL", "FR"], 6: ["FL", "FR", "FC", "LFE", "BL", "BR"], 8: ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"]}


def spot_names():
    return {"FL": _("Левая передняя"), "FR": _("Правая передняя"), "FC": _("Центральная"), "LFE": _("Сабвуфер"), "BL": _("Левая задняя"), "BR": _("Правая задняя"),
            "SL": _("Левая боковая"), "SR": _("Правая боковая")}


def test_sound(count, coded=False):
    """Файл, где тон по очереди звучит в каждой колонке. coded - в Dolby Digital, чтобы проверить передачу на ресивер."""
    spots = SPOTS[6 if coded else count]
    path = os.path.join(tempfile.gettempdir(), f"mediaris-test-{len(spots)}{'-dd' if coded else ''}.mka")
    if not os.path.exists(path):
        tones = "|".join(f"0.25*sin(2*PI*{60 if n == 'LFE' else 520}*t)*between(t\\,{i * 1.2:.1f}\\,{i * 1.2 + .8:.1f})" for i, n in enumerate(spots))
        layout = {2: "stereo", 6: "5.1", 8: "7.1"}[len(spots)]
        _run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc={tones}:c={layout}:s=48000:d={len(spots) * 1.2}",
             *(["-c:a", "ac3", "-b:a", "640k"] if coded else ["-c:a", "flac"]), path, wait=25)
    return path if os.path.exists(path) else ""


class AirPlay:
    """Ресиверы и колонки AirPlay: PipeWire находит их сам, пока жив наш помощник. Настройки системы не меняются."""

    def __init__(self):
        self.process = None

    def set(self, on):
        if on and (not self.process or self.process.poll() is not None):
            try:
                self.process = subprocess.Popen(["pw-cli", "-m", "load-module", "libpipewire-module-raop-discover"], stdin=subprocess.PIPE,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self.process = None
        elif not on and self.process:
            self.process.terminate()
            self.process = None
