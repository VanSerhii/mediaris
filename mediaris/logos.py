"""Недостающие логотипы каналов из открытого каталога iptv-org. Уходит только запрос двух таблиц, сравнение - на месте."""
import csv
import os
import re
import time

from . import net
from .base import cache_path, fold, write_atomic

ROOT = "https://raw.githubusercontent.com/iptv-org/database/master/data/"
NEAR = {"RU": 9, "UA": 8, "BY": 7, "KZ": 7, "MD": 6, "PL": 5, "LV": 5, "LT": 5, "EE": 5, "GE": 5, "UK": 4, "US": 4, "INT": 4,
        "IL": 4, "DE": 3, "TR": 3}
_QUALITY = re.compile(r"\b(u?hd|fhd|uhd|4k|8k|sd|hevc|h ?26[45]|orig(inal)?|50 ?fps|50|\d{3,4}[pi]|low|hq|raw|vip|backup|резерв)\b")
_TAIL = re.compile(r"\s(ru|ua|uk|by|kz|il|lt|lv|ee|de|pl|us|tr|md|ge|am|az|es|fr|it|ro|bg|cz|sk|gr|рф)$")
_SWAP = str.maketrans("авекмнорстух", "abekmhopctyx")  # «ТНТ» русскими и латинскими буквами выглядят одинаково


def squeeze(text):
    return re.sub(r"[\W_]+", "", text)


def forms(name):
    """Варианты имени от точного к более общему."""
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", fold(name))
    text = re.sub(r"\s+", " ", _QUALITY.sub(" ", text)).strip()
    cut = _TAIL.sub("", text)
    out = []
    for t in (text, cut):
        out.append(squeeze(t))
        out.append(squeeze(re.sub(r"\b(tv|тв|channel|канал|телеканал)\b", " ", t)))
    shift = re.sub(r"\s*[+-]\d+(\s*ч)?$", "", cut)  # «Первый +2» - тот же логотип
    out.append(squeeze(shift))
    seen = []
    for t in out:
        if len(t) > 1 and t not in seen:
            seen.append(t)
    return seen


def table(name, days=14):
    path = cache_path("tables", name)
    if not os.path.exists(path) or os.path.getmtime(path) < time.time() - days * 86400:
        try:
            write_atomic(path, net.fetch(ROOT + name, timeout=60))
        except net.NetError:
            if not os.path.exists(path):
                raise
    with open(path, encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


class Catalogue:
    def __init__(self):
        logos = {}
        for row in table("logos.csv"):
            kind = row["format"].upper()
            score = {"PNG": 3, "WEBP": 3, "JPEG": 2, "JPG": 2, "SVG": 1}.get(kind, 0) + 3 * (row["in_use"] == "TRUE") \
                + (not row["feed"])
            if row["url"].startswith("http") and score > logos.get(row["channel"], (0, ""))[0]:
                logos[row["channel"]] = (score, row["url"])
        self.names = {}
        for row in table("channels.csv"):
            if row["id"] not in logos or row["is_nsfw"] == "TRUE":
                continue
            weight = NEAR.get(row["country"], 1) - 3 * bool(row["closed"])
            for spot, name in enumerate([row["name"], *row["alt_names"].split(";")]):
                for step, form in enumerate(forms(name)[:3]):
                    rank = weight - .3 * bool(spot) - 2.5 * step
                    for key in {form, form.translate(_SWAP)}:
                        if rank > self.names.get(key, (-99, ""))[0]:
                            self.names[key] = (rank, logos[row["id"]][1])

    def find(self, name, code=""):
        for form in forms(name):
            for key in (form, form.translate(_SWAP)):
                if key in self.names:
                    return self.names[key][1]
        first = forms(name)[0]  # «НТВ Пёс», «НТВ Шеф» - ленты большого канала
        for brand in ("нтв", "тнт", "стс"):
            if fold(name).startswith(brand + " ") and first != brand:
                return self.names.get(brand, (0, ""))[1]
        return ""


def fill(db):
    """Подбирает логотип каждому каналу. Он последний в очереди: нужен, если адреса из списка и программы не открылись."""
    rows = db.all("SELECT id, name FROM channels WHERE kind='live'")
    if not rows:
        return 0
    book = Catalogue()
    found = [(url, r.id) for r in rows if (url := book.find(r.name))]
    db.run("BEGIN IMMEDIATE")
    db.con.executemany("UPDATE channels SET logo_web=? WHERE id=?", found)
    db.run("COMMIT")
    return len(found)
