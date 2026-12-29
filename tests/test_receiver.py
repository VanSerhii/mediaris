"""Звук на ресивер: поток IEC 61937 на выходе mpv, разбор ELD и списка выходов, настоящий PipeWire с нарочно созданными выходами."""
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mediaris import receiver as R
bad = 0
def ok(name, cond, info=""):
    global bad
    print("✓" if cond else "✗", name, info); bad += not cond
tmp = tempfile.mkdtemp()
# 1. ELD телевизора и ресивера - формат ядра Linux
def eld(card, name, sads):
    d = f"{tmp}/asound/card{card}"; os.makedirs(d, exist_ok=True)
    rows = [("monitor_present", "1"), ("eld_valid", "1"), ("monitor_name", name), ("connection_type", "HDMI"), ("sad_count", len(sads))]
    for i, (code, word, ch) in enumerate(sads): rows += [(f"sad{i}_coding_type", f"[0x{code:x}] {word}"), (f"sad{i}_channels", ch)]
    open(f"{d}/eld#0.0", "w").write("".join(f"{k}\t\t{v}\n" for k, v in rows))
eld(1, "DENON-AVR", [(1, "LPCM", 8), (2, "AC-3", 6), (7, "DTS", 6), (10, "E-AC-3/DD+ (Dolby Digital Plus)", 8), (11, "DTS-HD", 8), (12, "MLP (Dolby TrueHD)", 8)])
eld(2, "TV", [(1, "LPCM", 2), (2, "AC-3", 6)])
os.makedirs(f"{tmp}/asound/card3"); open(f"{tmp}/asound/card3/eld#0.0", "w").write("monitor_present\t\t0\neld_valid\t\t0\n")
m = R.monitors(f"{tmp}/asound"); ok("ELD прочитан", [(x["card"], x["name"], x["channels"]) for x in m] == [(1, "DENON-AVR", 8), (2, "TV", 2)], m)
hd = lambda c: {"id": 1, "kind": "hdmi", "card": c, "name": "x"}
ok("ресивер понимает всё", all(R.understands(hd(1), m).values())); a = R.understands(hd(2), m)
ok("телевизор - только Dolby Digital", [k for k, v in a.items() if v] == ["ac3"], a); auto = {"pass_codecs": ["auto"]}
ok("форматы сами: ресивер", R.wanted(auto, R.understands(hd(1), m)) == ["ac3", "eac3", "dts", "dts-hd", "truehd"]); ok("форматы сами: телевизор", R.wanted(auto, a) == ["ac3"])
ok("оптика", R.wanted(auto, R.understands({"kind": "optic", "card": 0}, m)) == ["ac3", "dts"]); ok("Bluetooth", R.wanted(auto, R.understands({"kind": "bluetooth", "card": None}, m)) == [])
ok("вручную", R.wanted({"pass_codecs": ["truehd"]}, a) == ["truehd"])
row = lambda n, k, main=False, card=None: {"id": 5, "name": n, "title": n, "kind": k, "card": card, "main": main}
auralis, speak, hdmi = row("auralis", "effect", True), row("alsa_output.pci.analog", "card", card=1), row("alsa_output.pci.hdmi", "hdmi", card=1); S0 = {"audio_device": "auto", **auto}
ok("Auralis не ресивер", R.find(S0, [auralis, speak], []) == (None, {}, []) and R.find({**S0, "pass_codecs": ["ac3"]}, [auralis, speak], [])[0] is None)
ok("ресивер найден рядом с Auralis", R.find(S0, [auralis, speak, hdmi], m)[0] is hdmi and "truehd" in R.find(S0, [auralis, hdmi], m)[2])
ok("USB только вручную", R.find(S0, [row("u", "usb", True)], [])[0] is None and R.find({**S0, "pass_codecs": ["ac3"]}, [row("u", "usb", True)], [])[2] == ["ac3"])
# 2. поток на выходе: ищем синхрослово 61937 и тип данных
import mpv
KIND = {"ac3": 1, "eac3": 21, "dts": 11}
for codec, args in (("ac3", ["-c:a", "ac3", "-b:a", "640k"]), ("eac3", ["-c:a", "eac3", "-b:a", "768k"]), ("dts", ["-c:a", "dca", "-strict", "-2", "-b:a", "1509k"]), ("truehd", ["-c:a", "truehd", "-strict", "-2"])):
    src, out = f"{tmp}/{codec}.mka", f"{tmp}/{codec}.pcm"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.2*sin(880*t)|0|0|0|0|0:c=5.1:s=48000:d=2", *args, src], check=True)
    p = mpv.MPV(video=False, config=False, terminal=False, ao="pcm", ao_pcm_file=out, ao_pcm_waveheader=False, audio_spdif="ac3,eac3,dts,dts-hd,truehd")
    seen = []; p.observe_property("audio-out-params", lambda _n, v: v and seen.append(v)); p.play(src); p.wait_for_playback(); p.terminate()
    data = open(out, "rb").read(); at = data.find(b"\x72\xf8\x1f\x4e"); kind = data[at + 4] & 0x1f if at >= 0 else None
    ok(f"{codec}: на выходе нетронутый поток", at >= 0 and (kind == KIND.get(codec, 22)), (at, kind, R.describe(seen[-1]) if seen else ""))
p = mpv.MPV(video=False, config=False, terminal=False, ao="pcm", ao_pcm_file=f"{tmp}/x.pcm", audio_spdif=""); p.play(f"{tmp}/ac3.mka"); p.wait_for_playback(); p.terminate()
ok("выключено - обычный звук", open(f"{tmp}/x.pcm", "rb").read().find(b"\x72\xf8\x1f\x4e") < 0)
# 3. файлы для проверки колонок
for n, c in ((2, False), (6, False), (8, False), (6, True)):
    f = R.test_sound(n, c); info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", f], capture_output=True, text=True).stdout)["streams"][0] if f else {}
    ok(f"тон {n} {'Dolby' if c else ''}", info.get("channels") == n, info.get("codec_name"))
# 4. настоящий PipeWire
if os.environ.get("PIPEWIRE"):
    run = tmp + "/run"; os.makedirs(run, mode=0o700); os.environ["XDG_RUNTIME_DIR"] = run
    procs = [subprocess.Popen(["pipewire"], stderr=subprocess.DEVNULL)]; time.sleep(1); procs.append(subprocess.Popen(["wireplumber"], stderr=subprocess.DEVNULL)); time.sleep(2)
    make = lambda name, title: subprocess.Popen(["pw-cli", "-m", "create-node", "adapter", '{ factory.name=support.null-audio-sink node.name="%s" node.description="%s" media.class=Audio/Sink object.linger=true audio.position=[FL FR FC LFE SL SR] }' % (name, title)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs += [make("alsa_output.pci-0000_01_00.1.hdmi-surround", "HDMI ресивер"), make("bluez_output.AA", "Наушники")]; time.sleep(2)
    s = R.sinks(); ok("выходы найдены", sorted(x["kind"] for x in s if "Dummy" not in x["title"])[:2] == ["bluetooth", "hdmi"], [(x["name"], x["kind"], x["main"]) for x in s])
    h = next((x for x in s if x["kind"] == "hdmi"), None)
    if h:
        ok("выбранный выход", R.chosen({"audio_device": "pipewire/" + h["name"]}, s) is h)
        r = subprocess.run(["pw-cli", "set-param", str(h["id"]), "Props", "{ iec958Codecs: [ PCM AC3 DTS EAC3 ] }"], capture_output=True, text=True); ok("форматы разрешены PipeWire", r.returncode == 0 and "Error" not in r.stderr + r.stdout, (r.stdout + r.stderr)[-160:])
        p = mpv.MPV(video=False, config=False, terminal=False, ao="pipewire", audio_device="pipewire/" + h["name"], audio_channels="5.1"); got = []
        p.observe_property("audio-out-params", lambda _n, v: v and got.append(v)); names = [d["name"] for d in p.audio_device_list]; p.play(f"{tmp}/ac3.mka"); time.sleep(1.5)
        ok("mpv видит те же имена", "pipewire/" + h["name"] in names, names); ok("играет 5.1 в выбранный выход", got and got[-1].get("channel-count") == 6, got[-1:] and R.describe(got[-1])); p.terminate()
    a = R.AirPlay(); a.set(True); time.sleep(1.5); ok("поиск AirPlay работает", a.process and a.process.poll() is None); a.set(False)
    for x in reversed(procs): x.terminate()
print("ИТОГ: ошибок", bad); sys.exit(bool(bad))
