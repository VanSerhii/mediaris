"""Находит в коде все тексты для перевода и сверяет с таблицами: python3 tools/strings.py [--list]"""
import ast, glob, os, re, sys
top = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mediaris")
found = {}
cyr = re.compile("[а-яёА-ЯЁ]")
for path in sorted(glob.glob(top + "/*.py")):
    if "lang_" in path or path.endswith(("guide.py", "books.py", "stress.py")): continue
    own = path.endswith(("say.py", "mind.py", "brain.py"))  # числа и имена словами: это произношение, а не надписи
    tree = ast.parse(open(path).read())
    skip = set()
    for node in ast.walk(tree):  # пояснения к коду не переводим
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
            skip.add(id(node.body[0].value))
        if isinstance(node, ast.JoinedStr):
            skip.update(id(v) for v in node.values if isinstance(v, ast.Constant))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip and cyr.search(node.value):
            if not own or re.search(r"\\_\(" + re.escape(repr(node.value)[0:0]) + r"[\"']" + re.escape(node.value), open(path).read()):
                found.setdefault(node.value, os.path.basename(path))
ignore = {"[А-Яа-яЁё]", "[а-я]", "пятидесятых", "шестидесятых", "семидесятых", "восьмидесятых", "девяностых", "дев'яностих", "вісімдесятих", "сімдесятих", "нулевых", "нульових", "десятых", "казахск|казахськ|kazakh", "украинск|українськ|ukrain|ucrani|ucrain", "грузинск|грузинськ|georgian", "полтора час|півтори год|hour and a half", "новост|спорт|news|sport", "^\\s*(?:х/ф|т/с|м/ф|фильм|кино)\\s*[:.]?\\s*", "ё", "е", "(?i)(season|сезон|s\\d)", "обложка", "Русский", "Українська", "Қазақша", "Настройки: ", "Медиатека: ", "Последние сообщения проигрывателя:", "Последнее падение:"}
found = {k: v for k, v in found.items() if k not in ignore and "\\b" not in k and "\\d" not in k and len(k) > 1 and k not in ("трейлер", "трейлер українською") and not re.search(r"\|(official|teaser|дубляж)", k) and k.count("|") < 5 and not re.match(r"\\|\(\?i|(авек|нтв|тнт|стс)", k)}
sys.path.insert(0, os.path.dirname(top))
from mediaris.lang_en import TABLE
missing = [k for k in found if k not in TABLE]
if "--list" in sys.argv:
    print("\n".join(repr(k) for k in missing))
import json
sys.path.insert(0, top)
from mediaris import guide


def pairs(x):
    if isinstance(x, tuple) and len(x) == 2 and all(isinstance(i, str) for i in x) and cyr.search(x[0]):
        yield x[0]
    elif isinstance(x, (list, tuple)):
        for i in x:
            yield from pairs(i)


every = {k for k in TABLE if k in found} | set(pairs(guide.PAGES)) | set(pairs([list(guide.WITHOUT.values())])) | set(pairs(guide.GROUPS))
for path in sorted(glob.glob(top + "/lang/*.json")):
    have = json.load(open(path))
    lost = [k for k in every if not have.get(k)]
    missing += lost
    print(os.path.basename(path), len(have), "нет:", lost[:5])
print(f"Всего {len(found)}, без перевода {len(missing)}, лишних {len([k for k in TABLE if k not in found])}")
sys.exit(bool(missing))
