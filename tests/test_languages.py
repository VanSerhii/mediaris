"""Переводы: полнота, подстановки, числа, формы числа. python3 tests/test_languages.py"""
import datetime, glob, json, os, re, subprocess, sys
top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, top)
from mediaris import base
bad = []


def ok(name, value, more=""):
    print("✓" if value else "✗", name, "" if value else more)
    if not value:
        bad.append(name)


ok("все тексты переведены", "без перевода 0," in subprocess.run([sys.executable, top + "/tools/strings.py"], capture_output=True, text=True).stdout)
marks = lambda t: sorted(re.findall(r"\{\w*\}|%\w|https?://|smb://|Ctrl\+\S|Esc|Mediaris|Lampac?", t))
for path in sorted(glob.glob(top + "/mediaris/lang/*.json")):
    table, code = json.load(open(path)), os.path.basename(path)[:2]
    ok(f"{code}: названия и клавиши на месте", all(set(marks(k)) <= set(marks(v)) | {"Lampa"} for k, v in table.items()), [k[:50] for k, v in table.items() if not set(marks(k)) <= set(marks(v)) | {"Lampa"}][:4])
forms = {"ru": "0 каналов,1 канал,3 канала,12 каналов,21 канал", "uk": "0 каналів,1 канал,3 канали,12 каналів,21 канал", "pl": "0 kanałów,1 kanał,3 kanały,12 kanałów,21 kanałów",
         "fr": "0 chaîne,1 chaîne,3 chaînes,12 chaînes,21 chaînes", "de": "0 Kanäle,1 Kanal,3 Kanäle,12 Kanäle,21 Kanäle"}
for code, want in forms.items():
    base.set_language(code)
    got = ",".join(base.plural(n, "канал", "канала", "каналов") for n in (0, 1, 3, 12, 21))
    ok(f"{code}: числа", got == want, got)
for value, want in (("uk_UA.UTF-8", "uk"), ("pl_PL.UTF-8", "pl"), ("kk_KZ.UTF-8", "ru"), ("sv_SE.UTF-8", "en")):
    os.environ.update(LANGUAGE="", LC_ALL="", LC_MESSAGES="", LANG=value)
    base.set_language("")
    ok(f"система {value}", base.language == want, base.language)
print("ИТОГ:", "ошибок", len(bad))
sys.exit(bool(bad))
