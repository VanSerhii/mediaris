"""День и ночь: светлая тема днём, тёмная вечером. По своим часам или по солнцу, без интернета и без слежки за местом."""
import math
import os
import re
import time

ZONES = ("/usr/share/zoneinfo/zone1970.tab", "/usr/share/zoneinfo/zone.tab", "/usr/share/zoneinfo/tzdata.zi")
_spot = {}


def zone():
    """Имя часового пояса системы: Europe/Warsaw."""
    name = (os.environ.get("TZ") or "").lstrip(":")
    if "/" in name and not name.startswith("/"):
        return name
    try:
        path = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in path:
            return re.sub(r"^(posix|right)/", "", path.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    try:
        with open("/etc/timezone") as f:
            return f.read().strip()
    except OSError:
        return ""


def _angle(text):
    """+5215 или +521500 -> градусы."""
    sign, digits = -1 if text[0] == "-" else 1, text[1:]
    wide = len(digits) % 2 + 2  # у долготы три цифры градусов
    return sign * (int(digits[:wide]) + int(digits[wide:wide + 2] or 0) / 60 + int(digits[wide + 2:wide + 4] or 0) / 3600)


def place(name=None):
    """Главный город пояса из системных таблиц: (широта, долгота) или None."""
    name = name or zone()
    if name in _spot:
        return _spot[name]
    _spot[name] = None
    for path in ZONES[:2]:
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    part = line.rstrip("\n").split("\t")
                    if not line.startswith("#") and len(part) > 2 and part[2] == name:
                        found = re.fullmatch(r"([+-]\d+)([+-]\d+)", part[1])
                        if found:
                            _spot[name] = (_angle(found[1]), _angle(found[2]))
                            return _spot[name]
        except OSError:
            continue
    return None


def sun(stamp, spot):
    """Восход и закат этого дня в секундах. None - полярный день, 0 - полярная ночь."""
    at = time.localtime(stamp)
    noon = time.mktime((at.tm_year, at.tm_mon, at.tm_mday, 12, 0, 0, 0, 0, -1))
    lat, lon = math.radians(spot[0]), spot[1]
    n = noon / 86400 + 2440587.5 - 2451545 - lon / 360
    n = round(n + lon / 360) - lon / 360
    m = math.radians((357.5291 + .98560028 * n) % 360)
    c = 1.9148 * math.sin(m) + .02 * math.sin(2 * m) + .0003 * math.sin(3 * m)
    way = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)
    middle = 2451545 + n + .0053 * math.sin(m) - .0069 * math.sin(2 * way)
    tilt = math.asin(math.sin(way) * math.sin(math.radians(23.44)))
    half = (math.sin(math.radians(-.833)) - math.sin(lat) * math.sin(tilt)) / (math.cos(lat) * math.cos(tilt))
    if half <= -1:
        return None
    if half >= 1:
        return 0
    half = math.degrees(math.acos(half)) / 360
    return tuple((middle + side * half - 2440587.5) * 86400 for side in (-1, 1))


def minutes(text, usual):
    try:
        h, m = text.split(":")
        return (int(h) * 60 + int(m)) % 1440
    except (ValueError, AttributeError):
        return usual


def bounds(settings, stamp=None):
    """Когда светлеет и темнеет: минуты от полуночи, либо None (всегда светло) или 0 (всегда темно)."""
    stamp = stamp or time.time()
    if settings["scheme_sun"]:
        spot = place()
        if spot:
            found = sun(stamp, spot)
            if not found:
                return found
            return tuple((lambda t: t.tm_hour * 60 + t.tm_min)(time.localtime(x)) for x in found)
    return minutes(settings["scheme_day"], 420), minutes(settings["scheme_night"], 1200)


def night(settings, stamp=None):
    """Пора ли тёмной теме."""
    stamp = stamp or time.time()
    edge = bounds(settings, stamp)
    if edge is None:
        return False
    if edge == 0:
        return True
    at = time.localtime(stamp)
    now, (day, dusk) = at.tm_hour * 60 + at.tm_min, edge
    if day == dusk:
        return False
    return not (day <= now < dusk if day < dusk else now >= day or now < dusk)


def text(minute):
    return f"{minute // 60}:{minute % 60:02}"
