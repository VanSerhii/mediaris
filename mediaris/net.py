"""Загрузка по сети: повторы, сжатие, понятные ошибки."""
import gzip
import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

from .base import USER_AGENT, _


class NetError(Exception):
    code = 0      # ответ сервера: 401, 404...
    ssl = False   # не понравился сертификат


def explain(error):
    if isinstance(error, urllib.error.HTTPError):
        return {401: _("Сервер не принял логин или пароль"), 403: _("Сервер запретил доступ"),
                404: _("Адрес не найден на сервере")}.get(error.code, _("Сервер ответил ошибкой") + f" {error.code}")
    reason = getattr(error, "reason", error)
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return _("Сервер не ответил вовремя")
    if isinstance(reason, ssl.SSLError):
        return _("Не удалось установить защищённое соединение")
    if isinstance(reason, socket.gaierror):
        return _("Нет связи с сервером: проверьте адрес и интернет")
    if isinstance(reason, ConnectionError):
        return _("Сервер отклонил соединение")
    return _("Ошибка загрузки") + f": {type(reason).__name__}"


trusted = set()  # домашние серверы с самоподписанным сертификатом, которым пользователь доверился сам


def _loose():
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    return context


def open_url(url, agent="", timeout=20, headers=None, data=None, method=None):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise NetError(_("Нужен адрес, который начинается с http:// или https://"))
    safe = urllib.parse.urlunsplit((parts.scheme, parts.netloc.encode("idna").decode() if not parts.netloc.isascii()
                                    else parts.netloc, urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=~"),
                                    urllib.parse.quote(parts.query, safe="=&%/:?@!$'()*+,;~[]"), ""))
    request = urllib.request.Request(safe, headers={"User-Agent": agent or USER_AGENT,
                                                    "Accept-Encoding": "gzip", **(headers or {})}, data=data, method=method)
    try:
        return urllib.request.urlopen(request, timeout=timeout, context=_loose() if parts.netloc in trusted else None)
    except (OSError, ValueError) as error:
        problem = NetError(explain(error))
        problem.code = getattr(error, "code", 0) or 0
        problem.ssl = isinstance(getattr(error, "reason", error), ssl.SSLError)
        raise problem from error


_final = {}  # адрес -> (куда он привёл, когда узнали)


def final(url, agent=""):
    """Последний адрес в цепочке переадресаций. Подкасты ведут через счётчики прослушиваний, по 3-6 сайтов подряд, и без этого цепочка проходится заново при каждой перемотке."""
    known = _final.get(url)
    if known and time.time() - known[1] < 900:
        return known[0]
    with open_url(url, agent, 12, {"Range": "bytes=0-0", "Accept-Encoding": "identity"}) as answer:
        found = answer.geturl()
    if len(_final) > 300:
        _final.clear()
    _final[url] = (found, time.time())
    return found


def fetch(url, agent="", timeout=20, limit=200 << 20, headers=None, data=None, method=None):
    with open_url(url, agent, timeout, headers, data, method) as answer:
        try:
            data = answer.read(limit + 1)
        except OSError as error:
            raise NetError(explain(error)) from error
        if len(data) > limit:
            raise NetError(_("Файл слишком большой"))
        if data[:2] == b"\x1f\x8b":
            try:
                data = gzip.decompress(data)
            except (OSError, EOFError, zlib.error) as error:
                raise NetError(_("Файл повреждён")) from error
        return data


def fetch_json(url, agent="", timeout=20):
    try:
        return json.loads(fetch(url, agent, timeout))
    except ValueError as error:
        raise NetError(_("Сервер прислал непонятный ответ")) from error
