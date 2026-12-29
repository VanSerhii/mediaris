"""Пульт с телефона: маленькая страница, которую Mediaris отдаёт в домашней сети, и приложение для Android, которое находит её само.

Страница открывается только по адресу с секретным ключом (он внутри QR-кода) и только из своей сети. Приложение получает ключ после того,
как человек разрешил это на экране компьютера. Пока пульт выключен, порт закрыт."""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gi.repository import Adw, Gio, GLib, Gtk

from . import VERSION, base
from .art import Canvas, rgba
from .base import _
from .ui import box, label, pill

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(HERE, "remote.apk")  # приложение «Пульт Mediaris», исходный код в папке remote
CALL = b"mediaris?"  # этим словом приложение ищет компьютер в своей сети
WAIT = 60  # секунд на ответ человека
NAMES = {"up", "down", "left", "right", "ok", "back", "play", "prev", "next", "home", "menu", "couch"}


def address():
    """Адрес компьютера в домашней сети: тот, с которого он сам ходил бы наружу. Пакеты при этом не отправляются."""
    for goal in ("192.0.2.1", "10.255.255.255"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((goal, 9))
                found = s.getsockname()[0]
            except OSError:
                continue
        if near(found) and not found.startswith("127."):
            return found
    return ""


def mark():
    """Постоянная метка компьютера: по ней приложение узнаёт его и после смены адреса. Сам номер машины из неё не получить."""
    try:
        with open("/etc/machine-id") as f:
            text = f.read().strip()
    except OSError:
        text = socket.gethostname()
    return hashlib.sha256(f"mediaris {text}".encode()).hexdigest()[:16]


def near(host):
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


class Desk(BaseHTTPRequestHandler):
    """Один запрос телефона."""
    protocol_version = "HTTP/1.1"
    timeout = 20
    server_version, sys_version = "Mediaris", ""

    def log_message(self, *_a):
        pass

    def _send(self, code, data=b"", kind="text/plain; charset=utf-8", more=()):
        self.send_response(code)
        for name, value in more:
            self.send_header(name, value)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                            ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self'; manifest-src 'self'; connect-src 'self'" + self.server.phone.twin())):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _open(self, body=None):
        """То немногое, что доступно без ключа: назвать себя и попросить разрешения. Особый заголовок не даёт сделать это чужому сайту из браузера."""
        phone, path = self.server.phone, self.path.split("?")[0]
        if not near(self.client_address[0]) or self.headers.get("X-Mediaris") != "1":
            return False
        out = None
        if path == "/hello" and body is None:
            out = phone.hello()
        elif path == "/pair" and body is not None:
            out = phone.ask(lambda: phone.invite(body.get("name"), self.client_address[0]))
        elif path.startswith("/pair/") and body is None:
            out = phone.answer(path[6:])
        if out is None:
            return False
        self._send(200, json.dumps(out).encode(), "application/json")
        return True

    def _path(self):
        """Что просят, если ключ верный и телефон из своей сети."""
        phone = self.server.phone
        parts = self.path.split("?")[0].split("/")
        if not near(self.client_address[0]) or len(parts) < 3 or not hmac.compare_digest(parts[1].encode(), phone.key.encode()):
            self.close_connection = True
            self._send(404)
            return None
        return parts[2]

    def do_GET(self):
        if self.path == "/hello" or self.path.startswith("/pair/"):
            if self._open():
                return None
        what, phone = self._path(), self.server.phone
        if what is None:
            return
        if what == "":
            return self._send(200, phone.page().encode(), "text/html; charset=utf-8")
        if what == "ping":  # страница проверяет, открывается ли постоянный адрес компьютера
            return self._send(200, b"ok", more=(("Access-Control-Allow-Origin", "*"),))
        if what == "app.json":
            return self._send(200, json.dumps(phone.card()).encode(), "application/manifest+json")
        if what in ("icon-180.png", "icon-512.png"):
            with open(os.path.join(HERE, "remote-" + what), "rb") as f:
                return self._send(200, f.read(), "image/png")
        if what == "mediaris-remote.apk" and os.path.isfile(PROGRAM):
            with open(PROGRAM, "rb") as f:
                return self._send(200, f.read(), "application/vnd.android.package-archive", (("Content-Disposition", 'attachment; filename="mediaris-remote.apk"'),))
        if what == "state":
            return self._send(200, json.dumps(phone.ask(phone.state)).encode(), "application/json")
        if what == "cover":
            path = phone.ask(phone.cover)
            if path and os.path.isfile(path) and os.path.getsize(path) < 12 << 20:
                with open(path, "rb") as f:
                    return self._send(200, f.read(), "image/jpeg")
        self._send(404)

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0) if (self.headers.get("Content-Length") or "0").isdigit() else 0
        if self.path == "/pair" and size <= 4096:
            try:
                body = json.loads(self.rfile.read(size))
            except ValueError:
                body = None
            if isinstance(body, dict) and self._open(body):
                return None
            self.close_connection = True
            return self._send(403)
        what, phone = self._path(), self.server.phone
        if what is None:
            return
        if what != "do" or size > 4096:
            self.close_connection = True
            return self._send(404)
        try:
            order = json.loads(self.rfile.read(size))
            phone.ask(lambda: phone.obey(order))
        except (ValueError, TypeError, KeyError, AttributeError):
            return self._send(400)
        self._send(200, json.dumps(phone.ask(phone.state)).encode(), "application/json")


class Phone:
    def __init__(self, app):
        self.app, self.server, self.port, self.watchers = app, None, 0, []
        self.caller, self.guest, self.quiet = None, None, 0

    @property
    def key(self):
        return self.app.settings["phone_key"]

    @property
    def link(self):
        host = address()
        return f"http://{host}:{self.port}/{self.key}/" if self.server and host else ""

    def start(self):
        """Включить. Порт постоянный, чтобы закладка на телефоне работала и завтра."""
        if self.server:
            return True
        s = self.app.settings
        if len(s["phone_key"]) < 20:
            s.put("phone_key", secrets.token_urlsafe(16))
        for port in (s["phone_port"], 0):
            try:
                self.server = ThreadingHTTPServer(("0.0.0.0", port), Desk)
                break
            except OSError:
                continue
        if not self.server:
            return False
        self.server.daemon_threads, self.server.phone = True, self
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, name="phone", daemon=True).start()
        try:
            self.caller = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.caller.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.caller.bind(("0.0.0.0", s["phone_port"]))
            threading.Thread(target=self._listen, args=(self.caller,), name="phone-call", daemon=True).start()
        except OSError:  # место занято: приложение найдёт компьютер перебором адресов
            self.caller = None
        return True

    def _listen(self, ear):
        """Отвечает приложению, которое спрашивает на всю сеть «Mediaris, ты где?»."""
        while True:
            try:
                data, who = ear.recvfrom(256)
                if data == CALL and near(who[0]):
                    ear.sendto(json.dumps(self.hello()).encode(), who)
            except OSError:
                if ear is not self.caller:
                    return
                time.sleep(1)

    def hello(self):
        return {"app": "mediaris", "id": mark(), "name": socket.gethostname(), "port": self.port, "version": VERSION}

    # ---- разрешение приложению ------------------------------------------------------------
    def invite(self, name, host):
        """Телефон просит стать пультом. На обоих экранах одинаковое число, решает человек у компьютера."""
        w = self.app.window
        if not w or self.app.settings["kids_on"] or self.guest and self.guest["state"] == "wait" or time.monotonic() < self.quiet:
            return {"state": "busy"}
        name = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(name or "")).split())[:40] or _("Телефон")
        self.guest = {"ticket": secrets.token_urlsafe(16), "code": f"{secrets.randbelow(9000) + 1000}", "state": "wait", "until": time.monotonic() + WAIT, "name": name, "host": host, "seen": time.monotonic()}
        Ask(self.app, self.guest)
        return {"state": "wait", "ticket": self.guest["ticket"], "code": self.guest["code"]}

    def answer(self, ticket):
        g = self.guest
        if not g or not hmac.compare_digest(g["ticket"].encode(), ticket.encode()):
            return {"state": "no"}
        g["seen"] = time.monotonic()
        if g["state"] == "wait" and time.monotonic() > g["until"]:
            g["state"] = "late"
        if g["state"] == "yes":
            return {"state": "yes", "key": self.key, **self.hello()}
        return {"state": g["state"]}

    def decide(self, guest, yes):
        if guest["state"] == "wait":
            guest["state"] = "yes" if yes else "no"
            if not yes:
                self.quiet = time.monotonic() + 20  # настойчивый телефон не засыплет окнами

    # ---- страница на домашнем экране --------------------------------------------------------
    def twin(self):
        """Постоянный адрес в домашней сети: имя компьютера не меняется, даже когда роутер выдаёт ему другой номер."""
        name = socket.gethostname().split(".")[0].lower()
        return f" http://{name}.local:{self.port}" if re.fullmatch(r"[a-z0-9-]+", name) else ""

    def card(self):
        here = f"/{self.key}/"
        return {"name": "Mediaris", "short_name": "Mediaris", "id": here, "start_url": here, "scope": here, "display": "standalone", "orientation": "portrait", "background_color": "#0d0d14", "theme_color": "#0d0d14",
                "icons": [{"src": here + "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}, {"src": here + "icon-180.png", "sizes": "180x180", "type": "image/png", "purpose": "any"}]}

    def stop(self):
        server, self.server = self.server, None
        ear, self.caller = self.caller, None
        if ear:
            try:
                ear.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            ear.close()
        if server:
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()

    def renew(self):
        """Новый ключ: все телефоны, подключённые раньше, отключаются."""
        self.app.settings.put("phone_key", secrets.token_urlsafe(16))

    def ask(self, work):
        """Выполнить в главном потоке и дождаться ответа."""
        out, ready = [], threading.Event()

        def run():
            try:
                out.append(work())
            except Exception as error:  # телефон не должен ронять программу
                print("phone:", type(error).__name__, error)
            ready.set()
            return False
        GLib.idle_add(run, priority=GLib.PRIORITY_DEFAULT)  # рисование окна не должно задерживать пульт
        ready.wait(5)
        return out[0] if out else None

    # ---- что показать телефону ------------------------------------------------------------
    def state(self):
        w, p, s = self.app.window, self.app.player, self.app.settings
        m = p.current if w else None
        focus = w.get_focus() if w else None
        out = {"title": "", "note": "", "time": 0, "length": 0, "paused": True, "live": False, "volume": round(s["volume"]), "muted": bool(s["muted"]), "cover": "", "skip": "", "subs": False,
               "typing": isinstance(focus, Gtk.Text), "couch": bool(w and w.couch.on)}
        if m:
            live = m.kind in ("channel", "station")
            now = w.programme if live and w.programme else None
            out |= {"title": m.title or "", "note": (now.title if now else m.subtitle) or "", "time": round(p.time, 1), "length": 0 if live else round(p.duration or 0, 1), "paused": bool(p.paused), "live": live,
                    "cover": base.key(m.uri + str(m.cover)) if self.cover() else "", "skip": w.stage.leap.get_child().get_label() if w.stage.leap.get_visible() else "", "subs": bool(p.tracks("sub"))}
        return out

    def cover(self):
        m = self.app.player.current
        return self.app.images.local(m.cover) if m and m.cover else ""

    def obey(self, order):
        """Команда с телефона: только из этого списка."""
        if not isinstance(order, dict):
            return
        w, p = self.app.window, self.app.player
        name, value = order.get("do"), order.get("value")
        if not w or not isinstance(name, str):
            return
        if name in NAMES:
            if name in ("up", "down", "left", "right", "ok") and not w.stage_full:
                w.present()
            w.couch.act(name)
        elif name == "seek" and p.current and isinstance(value, (int, float)):
            p.seek(max(0, min(float(value), p.duration or 0)))
            w.stage.wake()
        elif name == "jump" and p.current and isinstance(value, (int, float)):
            w.skip(max(-600, min(600, int(value))))
        elif name == "volume" and isinstance(value, (int, float)):
            p.set_volume(max(0, min(100, float(value))))
            w.say_volume()
        elif name == "mute":
            p.set_mute(not self.app.settings["muted"])
        elif name == "skip" and w.stage.leap.get_visible():
            w.stage._over_mark()
        elif name == "subs" and p.current:
            w.cycle_subs()
        elif name == "full" and p.current:
            w.toggle_fullscreen()
        elif name == "text" and isinstance(value, str):
            self.write(re.sub(r"[\x00-\x1f\x7f]", " ", value)[:200])

    def write(self, text):
        """Текст с телефона: в строку, где стоит курсор, а если её нет - в поиск по всему."""
        w = self.app.window
        focus = w.get_focus()
        if not isinstance(focus, Gtk.Text):
            w.collapse()
            w.show_search()
            GLib.timeout_add(450, lambda: self._put(text) and False)
        else:
            self._put(text)

    def _put(self, text):
        focus = self.app.window.get_focus()
        if isinstance(focus, Gtk.Text):
            focus.set_text(text)
            focus.set_position(-1)

    # ---- страница ---------------------------------------------------------------------------
    def page(self):
        words = {"none": _("Сейчас ничего не играет"), "find": _("Найти фильм, песню, канал"), "send": _("Отправить"), "live": _("Прямой эфир"), "lost": _("Нет связи с Mediaris"), "volume": _("Громкость"), "subs": _("Субтитры"),
                 "full": _("Во весь экран"), "back": _("Назад"), "home": _("Главная"), "couch": _("С дивана"), "menu": _("Найти"), "play": _("Играть или пауза"), "prev": _("Предыдущее"), "next": _("Следующее"), "mute": _("Без звука"),
                 "up": _("Вверх"), "down": _("Вниз"), "left": _("Влево"), "right": _("Вправо"),
                 "app": _("Поставить приложение"), "app_note": _("Само находит компьютер. Для Android"), "ios": _("На экран «Домой»"), "ios_note": _("Кнопка «Поделиться», затем «На экран „Домой“»"), "later": _("Не сейчас"), "other": _("Компьютер"),
                 "twin": self.twin().strip(), "has": os.path.isfile(PROGRAM)}
        with open(os.path.join(os.path.dirname(__file__), "phone.html"), encoding="utf-8") as f:
            text = f.read()
        safe = json.dumps(words, ensure_ascii=False).replace("<", "\\u003c")
        return text.replace("%LANG%", base.language).replace('"%WORDS%"', safe)


class Code(Canvas):
    """QR-код с адресом пульта: всегда тёмный на белом, иначе камера его не прочтёт."""
    __gtype_name__ = "MxCode"

    def __init__(self, text, size=236):
        super().__init__(size, size, halign=Gtk.Align.CENTER, accessible_role=Gtk.AccessibleRole.IMG)
        self.put(text)

    def put(self, text):
        import qrcode
        code = qrcode.QRCode(border=3, error_correction=qrcode.constants.ERROR_CORRECT_M)
        code.add_data(text)
        code.make(fit=True)
        self.cells = code.get_matrix()
        self.queue_draw()

    def draw(self, paint, w, h):
        n = len(self.cells)
        k = max(1, int(min(w, h) / n))
        x, y = (w - k * n) // 2, (h - k * n) // 2
        paint.box(x, y, k * n, k * n, rgba("#ffffff"), 12)
        ink = rgba("#000000")
        for i, row in enumerate(self.cells):
            start = None
            for j, on in enumerate([*row, False]):  # соседние клетки одной полосой: между ними не остаётся щелей
                if on and start is None:
                    start = j
                elif not on and start is not None:
                    paint.box(x + start * k, y + i * k, (j - start) * k, k, ink)
                    start = None


class Ask(Adw.Dialog):
    """«Этот телефон хочет стать пультом»: одинаковое число на обоих экранах."""
    __gtype_name__ = "MxPhoneAsk"

    def __init__(self, app, guest):
        w = app.window
        super().__init__(title=_("Новый пульт"), content_width=w.fitted(440, True))
        self.app, self.guest = app, guest
        yes = pill(_("Разрешить"), lambda: self._say(True), "suggested-action")
        row = Adw.WrapBox(child_spacing=10, line_spacing=8, align=.5, halign=Gtk.Align.CENTER)
        no = pill(_("Не разрешать"), lambda: self._say(False))
        row.append(no)
        row.append(yes)
        self.left = Gtk.ProgressBar(fraction=1, margin_start=30, margin_end=30)
        self.set_child(box(Gtk.Image(icon_name="phone-symbolic", pixel_size=54, css_classes=["accent"]), label(guest["name"], "mx-big", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER),
                           label(_("Этот телефон хочет управлять Mediaris. На его экране должно быть такое же число:"), wrap=True, xalign=.5, justify=Gtk.Justification.CENTER),
                           label(guest["code"], "mx-code", xalign=.5), self.left, row, vertical=True, spacing=16, margin_top=28, margin_bottom=26, margin_start=26, margin_end=26))
        self.set_focus(no)
        self.timer = GLib.timeout_add(500, self._tick)
        self.connect("closed", self._closed)
        w.present()
        self.present(w)
        if not w.is_active():  # окно могло быть за другими
            note = Gio.Notification.new(_("Новый пульт"))
            note.set_body(f"{guest['name']}: {guest['code']}")
            app.tell("phone", note, WAIT)

    def _tick(self):
        rest = self.guest["until"] - time.monotonic()
        self.left.set_fraction(max(0, rest / WAIT))
        if self.guest["state"] == "wait" and time.monotonic() - self.guest["seen"] > 8:  # на телефоне нажали «Отмена» или закрыли приложение
            self.guest["state"] = "gone"
        if rest <= 0 or self.guest["state"] == "gone":
            self.timer = 0
            self.close()
            return False
        return True

    def _say(self, yes):
        self.app.phone.decide(self.guest, yes)
        if yes:
            self.app.toast(_("Телефон подключён"))
        self.close()

    def _closed(self, *_a):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.guest["until"] > time.monotonic():
            self.app.phone.decide(self.guest, False)


class PhoneDialog(Adw.Dialog):
    __gtype_name__ = "MxPhone"

    def __init__(self, app):
        w = app.window
        super().__init__(title=_("Пульт с телефона"), content_width=w.fitted(460, True))
        self.app = app
        self.body = box(vertical=True, spacing=14, margin_start=22, margin_end=22, margin_bottom=22, margin_top=2)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.body, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, max_content_height=w.fitted(620)))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        app.settings.put("phone", True)
        self.fill(app.phone.start())

    def fill(self, good=True):
        from .ui import clear
        clear(self.body)
        link = self.app.phone.link if good else ""
        if not link:
            self.body.append(label(_("Компьютер не подключён к домашней сети. Подключите его к тому же Wi-Fi, что и телефон."), wrap=True, xalign=.5, justify=Gtk.Justification.CENTER, margin_top=20, margin_bottom=20))
            return
        self.body.append(label(_("Наведите камеру телефона на код"), "mx-h2", xalign=.5, wrap=True, justify=Gtk.Justification.CENTER))
        try:
            code = Code(link)
            code.update_property([Gtk.AccessibleProperty.LABEL], [link])
            self.body.append(code)
        except ImportError:
            pass
        for icon, title, text in ((("phone-symbolic", _("Android: есть приложение"), _("Откройте код и нажмите «Поставить приложение». Дальше оно само находит компьютер, даже если его адрес сменился.")),) if os.path.isfile(PROGRAM) else ()) + (
                ("list-add-symbolic", _("iPhone и iPad: значок на экране"), _("Откройте код в Safari, нажмите «Поделиться» и «На экран „Домой“». Пульт откроется без адресной строки.")),
                ("network-wireless-symbolic", _("Можно ничего не ставить"), _("Код откроет пульт прямо в браузере. Телефон должен быть в той же сети Wi-Fi."))):
            self.body.append(box(Gtk.Image(icon_name=icon, pixel_size=22, css_classes=["accent"], valign=Gtk.Align.START, margin_top=2), box(label(title, "mx-title", wrap=True), label(text, "mx-note", wrap=True), vertical=True, spacing=2, hexpand=True), spacing=14))
        self.body.append(label(link, "mx-note", wrap=True, selectable=True, xalign=.5, justify=Gtk.Justification.CENTER, focusable=False))
        copy = pill(_("Скопировать адрес"), lambda: self.app.copy(link), icon="edit-copy-symbolic")
        new = pill(_("Новый код"), lambda: (self.app.phone.renew(), self.fill()))
        new.set_tooltip_text(_("Телефоны, подключённые раньше, отключатся"))
        off = pill(_("Выключить пульт"), self._off)
        self.body.append(Adw.WrapBox(child_spacing=10, line_spacing=8, align=.5))
        for b in (copy, new, off):
            self.body.get_last_child().append(b)

    def _off(self):
        self.app.settings.put("phone", False)
        self.app.phone.stop()
        self.close()
