"""Понимает ли помощник просьбы: образцы на всех языках программы и подробно по-русски."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from mediaris import advise, base, brain, helper, mind
bad = n = 0
def ok(name, good, note=""):
    global bad, n
    n += 1; bad += not good
    if not good: print("✗", name, note)
SAMPLES = {"Кто снял Дюну?": ("", "who_made"), "Выключи через полчаса": ("", "sleep"), "Включи фильм Терминатор": ("", "play film"), "Включи Русское радио": ("", "play radio"), "Включи канал Дискавери": ("", "play tv"), "Продолжи фильм": ("", "go_on"),
           "Посоветуй комедию девяностых": ("", "advise"), "Что-то похожее на Интерстеллар": ("", "advise"), "Что посмотреть без ужасов": ("", "advise"), "Другое": ("advice", "more"), "Второй": ("advice", "pick"), "О чём этот фильм?": ("", "about"),
           "Что идёт на Первом канале?": ("", "on_air"), "Когда будет футбол?": ("", "remind_when"), "Что за песня?": ("", "now_who"), "Громче": ("", "louder"), "Перемотай на пять минут": ("", "seek"), "Другая озвучка": ("", "audio"), "Включи субтитры": ("", "subs"),
           "Запиши": ("", "record"), "Включи радио джаз": ("", "play radio"), "Что сейчас идёт?": ("", "playing"), "Что посмотреть вечером?": ("", "advise"), "Покороче": ("advice", "refine"), "Поновее": ("advice", "refine"), "О чём он?": ("advice", "about"),
           "Кто играет?": ("film", "cast"), "Включи": ("film", "yes"), "Кто снял?": ("film", "who_made"), "Похожее": ("film", "alike")}
for lang in base.LANGUAGES if hasattr(base, "LANGUAGES") else ("ru", "en", "uk", "de", "es", "fr", "it", "pl", "pt", "tr"):
    lang = lang[0] if isinstance(lang, tuple) else lang
    if lang in ("auto", ""): continue
    base.set_language(lang)
    for key, (last, want) in SAMPLES.items():
        a = mind.understand(base._(key), last); got = f"{a.name} {a.kind}".strip() if a else ""
        ok(f"{lang}: {base._(key)}", got.split()[:len(want.split())] == want.split(), f"ждали {want}, вышло {got}")
        if key == "Что посмотреть без ужасов" and a and a.wish: ok(f"{lang}: без ужасов", a.wish.no == ["horror"] and not a.wish.keys, a.wish)
        if key == "Посоветуй комедию девяностых" and a and a.wish: ok(f"{lang}: девяностых", (a.wish.since, a.wish.until) == (1990, 1999) and a.wish.keys == ["comedy"], a.wish)
        if key == "Что-то похожее на Интерстеллар" and a and a.wish: ok(f"{lang}: похожее", "нтерст" in a.wish.near or "nterst" in a.wish.near, a.wish)
        if key == "Выключи через полчаса" and a: ok(f"{lang}: полчаса", a.n == 1800, a.n)
        if key == "Перемотай на пять минут" and a: ok(f"{lang}: пять минут", a.n == 300, a.n)
base.set_language("ru")
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mind_ru.py")).read())
F = helper.Found
ok("сначала сервер, Lampac последним", [f.place for f in helper.order([F(5, 1, "Lampac", "Дюна", None), F(4, 1, "Музыка", "Дюна", None), F(1, .93, "Диск", "Дюна 2", None), F(0, .95, "Дом", "Дюна", None)])] == ["Дом", "Диск", "Музыка", "Lampac"])
ok("точное чужое лучше похожего своего", helper.order([F(0, .72, "Дом", "Луна", None), F(5, 1, "Lampac", "Дюна", None)])[0].place == "Lampac")
ok("модель: мысли отбрасываем", brain.read('<think>ну {"command": "x"}</think>```json\n{"command": "включи фильм Дюна", "run": "rm"}\n```') == {"command": "включи фильм Дюна"})
ok("модель: просто текст", brain.read("Это фильм 1999 года.") == {"answer": "Это фильм 1999 года."}); ok("модель: мусор", brain.read("{плохо") in ({}, {"answer": "{плохо"}) and brain.read("") == {})
ok("описание коротко", len(helper.short("Раз два три. " * 90)) <= 345)
print("ИТОГ", f"{n - bad}/{n}", "ошибок", bad)
