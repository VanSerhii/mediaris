"""Большая языковая модель на этом компьютере или в домашней сети - по желанию. Программа её не скачивает: подключается к уже работающей Ollama или llama.cpp.
Модель может только ответить текстом или назвать команду, которую потом разбирают обычные правила; сама она ничего не запускает."""
import json
import re
import urllib.request

from . import base

PLACES = ("http://127.0.0.1:11434", "http://127.0.0.1:8080")


def on(app):
    return app.settings["brain"] == "on" and bool(app.settings["brain_url"])


def call(url, data=None, wait=60):
    request = urllib.request.Request(url, json.dumps(data).encode() if data else None, {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=wait) as answer:  # модель дома: посредник не нужен
        return json.loads(answer.read(2_000_000))


def models(url):
    """Какие модели есть по этому адресу; пусто - никто не отвечает."""
    try:
        return [m["id"] for m in call(url.rstrip("/") + "/v1/models", wait=3).get("data") or [] if m.get("id")]
    except (OSError, ValueError, AttributeError, KeyError):
        return []


def look(own=""):
    """Найти работающую модель: свой адрес, потом обычные места."""
    for url in dict.fromkeys(x for x in (own, *PLACES) if x):
        found = models(url)
        if found:
            return url.rstrip("/"), found
    return "", []


def rules(language, facts):
    name = {"ru": "Russian", "uk": "Ukrainian", "de": "German", "es": "Spanish", "fr": "French", "it": "Italian", "pl": "Polish", "pt": "Portuguese", "tr": "Turkish"}.get(language, "English")
    sample = {"ru": '«включи фильм НАЗВАНИЕ», «включи радио НАЗВАНИЕ», «включи канал НАЗВАНИЕ», «включи песню НАЗВАНИЕ», «посоветуй комедию», «посоветуй фильм похожее на НАЗВАНИЕ», «посоветуй фильм с АКТЁР», «кто снял фильм НАЗВАНИЕ», «когда будет ПЕРЕДАЧА», «что идёт на КАНАЛ», «пауза», «громче», «тише», «выключи через 30 минут»'}.get(
        language, '"play movie TITLE", "play radio NAME", "play channel NAME", "play song NAME", "recommend a comedy", "recommend a movie similar to TITLE", "who directed TITLE", "pause", "louder", "quieter"')
    return (f"You are the voice assistant of a media player. Reply with one JSON object and nothing else. If the user wants the player to do something or find something, use "
            f'{{"command": "..."}} with exactly one phrase built like these: {sample}. If the user describes a film without naming it, guess the film and use the command that plays or describes it. '
            f'Otherwise answer briefly in {name}, at most three short sentences: {{"answer": "..."}}. If you do not know, say so. Known: {json.dumps(facts, ensure_ascii=False)}')


def think(settings, text, facts):
    """{"command": …} или {"answer": …}; пусто - модель не справилась."""
    try:
        reply = call(settings["brain_url"] + "/v1/chat/completions", {"model": settings["brain_model"], "temperature": .2, "max_tokens": 700, "stream": False,
                                                                     "messages": [{"role": "system", "content": rules(base.language, facts)}, {"role": "user", "content": text[:500] + " /no_think"}]})
        return read(reply["choices"][0]["message"].get("content") or "")
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        print("brain:", type(error).__name__, error)
        return {}


def read(text):
    """Ответ модели -> словарь. Мысли вслух и обёртку отбрасываем, посторонние поля не берём."""
    text = re.sub(r"<think>.*?(?:</think>|$)", "", text, flags=re.S).strip()
    found = re.search(r"\{.*\}", text, re.S)
    if found:
        try:
            data = json.loads(found[0])
            return {k: " ".join(str(data[k]).split())[:700] for k in ("command", "answer") if data.get(k)} if isinstance(data, dict) else {}
        except ValueError:
            return {}
    return {"answer": " ".join(text.split())[:700]} if len(text) > 1 else {}
