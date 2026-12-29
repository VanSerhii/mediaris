"""Режим «с дивана»: крупно, во весь экран, и вся программа слушается стрелок, пульта и геймпада."""
import time

from gi.repository import Adw, Gdk, GLib, Gtk

from .base import _

UP, DOWN, LEFT, RIGHT = "up", "down", "left", "right"
ARROWS = {Gdk.KEY_Up: UP, Gdk.KEY_Down: DOWN, Gdk.KEY_Left: LEFT, Gdk.KEY_Right: RIGHT, Gdk.KEY_KP_Up: UP, Gdk.KEY_KP_Down: DOWN, Gdk.KEY_KP_Left: LEFT, Gdk.KEY_KP_Right: RIGHT}
BACK = {Gdk.KEY_Escape, Gdk.KEY_BackSpace, Gdk.KEY_Back}
ENTER = {Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_Select}
BIGGER = 1.2  # во столько раз всё крупнее обычного
# кнопки геймпада (номера ядра Linux) -> действие
PAD = {304: "ok", 305: "back", 307: "play", 308: "menu", 310: "prev", 311: "next", 314: "home", 315: "couch", 316: "home", 544: UP, 545: DOWN, 546: LEFT, 547: RIGHT}


def bounds(widget, root):
    good, r = widget.compute_bounds(root)
    return (r.get_x(), r.get_y(), r.get_width(), r.get_height()) if good and r.get_width() > 1 and r.get_height() > 1 else None


def children(widget):
    child = widget.get_first_child()
    while child:
        yield child
        child = child.get_next_sibling()


def places(widget, out):
    """Всё, на что можно встать, внутри widget."""
    for child in children(widget):
        if not child.get_mapped() or not child.get_sensitive() or not child.get_child_visible() or isinstance(child, (Gtk.WindowControls, Gtk.Popover)):
            continue
        if isinstance(child, Gtk.Revealer) and not child.get_reveal_child() or child.get_opacity() < .05 or not child.get_can_focus():
            continue
        inner = len(out)
        places(child, out)
        if child.get_focusable() and not isinstance(child, (Gtk.ScrolledWindow, Gtk.Label, Gtk.ListView, Gtk.GridView, Gtk.ListBox, Gtk.FlowBox, Gtk.TextView)):
            if len(out) == inner or isinstance(child, (Gtk.ListBoxRow, Gtk.Text)) or child.get_first_child() and child.get_parent() and isinstance(child.get_parent(), (Gtk.ListView, Gtk.GridView)):
                out.append(child)
    return out


def cost(now, spot, way):
    """Насколько далеко spot в сторону way; None - он не там. Сосед в той же строке или столбце ближе остальных."""
    x, y, w, h = now
    a, b, c, d = spot
    if way in (LEFT, RIGHT):
        x, y, w, h, a, b, c, d = y, x, h, w, b, a, d, c
    ahead = b + d / 2 - y - h / 2 if way in (DOWN, RIGHT) else y + h / 2 - b - d / 2
    gap = max(0, b - y - h if way in (DOWN, RIGHT) else y - b - d)
    if ahead <= max(4, min(h, d) * .4):
        return None
    aside = max(0, a - x - w, x - a - c)
    middle = abs(a + c / 2 - x - w / 2) if way in (LEFT, RIGHT) else abs(a - x)
    return gap + aside * (6 if way in (LEFT, RIGHT) else 2.5) + middle * .12


def choose(now, spots, way, level=False):
    """Ближайший сосед. level - в стороны ходим только по своей строке, иначе «вправо» уводило бы на другую полку."""
    if level and way in (LEFT, RIGHT):
        spots = [s if s and min(now[1] + now[3], s[1] + s[3]) - max(now[1], s[1]) > 2 else None for s in spots]
    best = min(((c, i) for i, spot in enumerate(spots) if spot and (c := cost(now, spot, way)) is not None), default=None)
    return best[1] if best else None


class Couch:
    def __init__(self, app, window):
        self.app, self.window, self.on, self.held, self.stick = app, window, False, 0, {}
        self.pads, self.monitor, self.before, self.spot = [], None, None, None
        self.wait, self.main = 0, False
        self.led = False     # ведут пультом или геймпадом: рамка видна и в обычном режиме
        self.hidden = False  # указатель спрятан
        window.connect("notify::focus-widget", lambda *_a: self._mark())
        GLib.timeout_add(1500, lambda: self._listen() and False)

    # ---- вкл и выкл -------------------------------------------------------------------
    def toggle(self, on=None):
        w, s, on = self.window, self.app.settings, not self.on if on is None else on
        if on == self.on:
            return
        self.on = on
        if on:
            if w.mini:
                w.toggle_mini()
            self.before = w.is_fullscreen()
            w.add_css_class("mx-couch")
            w.add_css_class("mx-led")
            w.fullscreen()
        else:
            w.remove_css_class("mx-couch")
            w.remove_css_class("mx-led")
            self.led = False
            self.show_mouse()
            if not self.before:
                w.unfullscreen()
        s.put("couch", on)
        self._mark()
        w.resize_again()
        self.app.toast(_("Режим «с дивана»: стрелки, Enter, Назад. Выйти - F10") if on else _("Обычный вид"))
        if on:
            GLib.timeout_add(500, lambda: self.first() and False)

    def lead(self):
        """Взяли пульт в обычном режиме: показываем рамку там, где стоим."""
        if not self.on and not self.led:
            self.led = True
            self.window.add_css_class("mx-led")
            self._mark()

    def show_mouse(self):
        if self.hidden:
            self.hidden = False
            self.window.set_cursor(None)

    def mouse(self):
        """Тронули мышь: указатель возвращается в любом режиме, а рамка пульта уходит."""
        self.show_mouse()
        if self.led:
            self.led = False
            if not self.on:
                self.window.remove_css_class("mx-led")
                self._mark()

    @property
    def factor(self):
        return BIGGER if self.on else 1.0

    # ---- где мы -------------------------------------------------------------------------
    def root(self):
        """Самый верхний слой: меню, окно поверх, плеер или страница."""
        w = self.window
        focus = w.get_focus()
        menu = focus and focus.get_ancestor(Gtk.Popover)
        if menu and menu.get_mapped():
            return menu
        top = w.get_visible_dialog()
        if top:
            return top
        return w.stage if w.stage_full else w.now if w.now_open else w.deck.shell

    def _mark(self):
        """Рамка только у того места, где стоим: :focus-visible в GTK достаётся и всем, кто снаружи."""
        if self.spot:
            self.spot.remove_css_class("mx-spot")
        self.spot = self.window.get_focus() if self.on or self.led else None
        if isinstance(self.spot, Gtk.Text):
            self.spot = self.spot.get_parent()
        if isinstance(self.spot, (Adw.Dialog, Gtk.ScrolledWindow)):
            self.spot = None
        if self.spot:
            self.spot.add_css_class("mx-spot")

    def land(self, widget):
        """Встать на widget: рамка видна, список подъезжает сам."""
        self.window.set_focus_visible(True)
        widget.grab_focus()
        self.window.set_focus_visible(True)
        return True

    def first(self):
        """Первое место на странице: главная кнопка, иначе то, что выше и левее, но не боковая панель."""
        root = self.root()
        inside = root
        if root is self.window.stage and root.transport.play.get_mapped():
            return self.land(root.transport.play)
        if root is self.window.deck.shell:
            inside = self.window.stack.get_visible_child() or root
        spots = [(w, b) for w in places(inside, []) if (b := bounds(w, root)) and b[1] > -5 and b[1] < root.get_height()]
        if not spots:
            return False
        main = next((w for w, _b in spots if w.has_css_class("suggested-action") or w.has_css_class("mx-billplay")), None)
        self.main = main is not None
        head = [w for w in spots if not w[0].get_ancestor(Adw.HeaderBar)] or spots
        return self.land(main or min(head, key=lambda s: (round(s[1][1] / 40), s[1][0]))[0])

    def move(self, way):
        """Шаг стрелкой: сначала внутри своей полки, потом страницы, потом всего окна."""
        focus, root = self.window.get_focus(), self.root()
        if not focus or not focus.get_mapped() or not focus.is_ancestor(root):
            return self.first()
        if isinstance(focus, (Gtk.Scale,)) and way in (LEFT, RIGHT):
            return False
        if isinstance(focus, Gtk.Text) and way in (LEFT, RIGHT) and focus.get_text():
            return False
        now = bounds(focus, root)
        if not now:
            return self.first()
        wide, tall, side = root.get_width(), root.get_height(), self.window.side
        beside = focus.is_ancestor(side)
        if beside and way == LEFT:
            return True
        area = focus.get_parent()
        while area:
            last = area is root
            if last or area is side or isinstance(area, (Gtk.ScrolledWindow, Gtk.Popover)):
                found = [w for w in places(area, []) if w is not focus and not focus.is_ancestor(w)]
                spots = [bounds(w, root) for w in found]
                for i, b in enumerate(spots):  # поперёк хода идём только по тому, что видно на экране
                    if b and (not -5 < b[0] + b[2] / 2 < wide + 5 if way in (UP, DOWN) else not -5 < b[1] + b[3] / 2 < tall + 5):
                        spots[i] = None
                    if b and last and not beside and found[i].is_ancestor(side) and way != LEFT:  # на панель разделов - только влево
                        spots[i] = None
                at = choose(now, spots, way, not beside)
                if at is None and last and way == LEFT:  # левее в строке ничего нет: на панель, на открытый раздел
                    here = next((b for b in side.nav.values() if b.get_active() and b.get_mapped()), None)
                    return self.land(here) if here else True
                if at is not None:
                    return self.land(found[at])
            if last or area is side and way in (UP, DOWN):
                break
            area = area.get_parent()
        return True

    def press(self):
        """Enter с пульта или геймпада."""
        focus = self.window.get_focus()
        if not focus or not focus.get_mapped():
            return self.first()
        for c in [focus.observe_controllers().get_item(i) for i in range(focus.observe_controllers().get_n_items())]:
            if type(c) is Gtk.EventControllerKey and c.get_propagation_phase() != Gtk.PropagationPhase.NONE and not isinstance(focus, (Gtk.Button, Gtk.ListBoxRow, Gtk.Text)):
                if c.emit("key-pressed", Gdk.KEY_Return, 0, Gdk.ModifierType(0)):
                    return True
        if isinstance(focus, Gtk.Text):
            focus.emit("activate")
            return True
        return focus.activate()

    def back(self):
        """Назад: закрыть верхнее, вернуться на страницу выше."""
        w = self.window
        focus = w.get_focus()
        menu = focus and focus.get_ancestor(Gtk.Popover)
        if menu and menu.get_mapped():
            menu.popdown()
        elif w.get_visible_dialog():
            w.get_visible_dialog().close()
        elif w.stage_full and w.stage.side.get_reveal_child():
            w.stage.close_side()
        elif w.stage_full and focus and focus.is_ancestor(w.stage):
            w.set_focus(None)  # с кнопок плеера обратно к фильму
        elif w.stage_full or w.now_open:
            w.collapse()
            self.soon()
        elif not w.navs[w.stack.get_visible_child_name()].pop():
            if w.stack.get_visible_child_name() != "home":
                w.go("home")
            self.soon()
        else:
            self.soon()
        return True

    def soon(self):
        """Страница сменилась: встать на неё. Она наполняется не сразу и порой пересобирается: пока ничего не нажали, следим, чтобы место не потерялось."""
        self.wait = turn = self.wait + 1
        left = [40]

        def look():
            if turn != self.wait or not (self.on or self.led):  # уже нажали стрелку или ушли дальше
                return False
            focus, side = self.window.get_focus(), self.window.side
            lost = focus is None or not focus.get_mapped() or focus.is_ancestor(side) and self.root() is self.window.deck.shell
            if lost or not self.main and left[0] > 25:
                self.first()
            left[0] -= 1
            return left[0] > 0
        self.main = False
        GLib.timeout_add(380, lambda: look() and GLib.timeout_add(300, look) and False)

    # ---- клавиши ------------------------------------------------------------------------
    def key(self, code):
        """Клавиатура или пульт в этом режиме. True - клавиша наша."""
        self.wait = self.wait + 1
        w = self.window
        if self.on:  # прячем только на телевизоре, где мышь не нужна; вернётся, когда её тронут
            self.hidden = True
            w.set_cursor_from_name("none")
        focus = w.get_focus()
        if code in ARROWS:
            way = ARROWS[code]
            if w.stage_full and w.get_visible_dialog() is None and not w.stage.side.get_reveal_child():
                live = bool(self.app.player.current and self.app.player.current.kind == "channel")
                if not focus or not focus.is_ancestor(w.stage):
                    if way == DOWN and not live:  # вниз - к кнопкам плеера
                        w.stage.wake()
                        return self.first()
                    return False  # перемотка, громкость и каналы - как обычно
                w.stage.wake()
            return self.move(way)
        if code in ENTER:
            if w.stage_full and w.get_visible_dialog() is None and (not focus or not focus.is_ancestor(w.stage)):
                self.app.player.toggle()
                w.stage.wake()
                return True
            return self.press() if focus and focus.get_mapped() else self.first()
        if code in BACK:
            if code == Gdk.KEY_BackSpace and isinstance(focus, (Gtk.Text, Gtk.TextView)):
                return False
            return self.back()
        if code == Gdk.KEY_HomePage:
            return self.act("home")
        return False

    def act(self, name):
        """Одно действие для геймпада и пульта с телефона."""
        w, p = self.window, self.app.player
        w.touched = time.monotonic()
        codes = {UP: Gdk.KEY_Up, DOWN: Gdk.KEY_Down, LEFT: Gdk.KEY_Left, RIGHT: Gdk.KEY_Right, "ok": Gdk.KEY_Return, "back": Gdk.KEY_Escape}
        live = bool(p.current and p.current.kind == "channel")
        if name in codes:
            self.lead()
            if not self.key(codes[name]) and p.current and (w.stage_full or w.now_open):
                {UP: lambda: w.switch_channel(-1) if live else w._louder(5), DOWN: lambda: w.switch_channel(1) if live else w._louder(-5),
                 LEFT: lambda: w.skip(-10), RIGHT: lambda: w.skip(10)}.get(name, lambda: None)()
        elif name == "play":
            if p.current:
                p.toggle()
                w.stage.wake()
        elif name in ("prev", "next"):
            if p.current:
                w.switch_channel(1 if name == "next" else -1) if live else p.next() if name == "next" else p.previous()
        elif name == "home":
            top = w.get_visible_dialog()
            if top:
                top.close()
            w.go("home")
            w.navs["home"].pop_to_tag("home")
            self.soon()
        elif name == "menu":
            if w.stage_full:
                w.stage.open_side("sub")
                self.soon()
            elif w.get_visible_dialog() is None:
                w.show_search()
        elif name == "couch":
            self.toggle()
        return True

    # ---- геймпад ------------------------------------------------------------------------
    def _listen(self):
        try:
            import gi
            gi.require_version("Manette", "0.2")
            from gi.repository import Manette
        except (ImportError, ValueError):
            return
        self.monitor = Manette.Monitor()
        self.monitor.connect("device-connected", lambda _m, d: self._pad(d, True))
        walk = self.monitor.iterate()
        more, device = walk.next()
        while more:
            self._pad(device, False)
            more, device = walk.next()

    def _pad(self, device, fresh):
        self.pads.append(device)
        device.connect("disconnected", lambda d: self.pads.remove(d) if d in self.pads else None)
        device.connect("button-press-event", lambda _d, e: self._button(e.get_button()))
        device.connect("button-release-event", lambda _d, _e: self._free())
        device.connect("absolute-axis-event", lambda _d, e: self._axis(*e.get_absolute()))
        device.connect("hat-axis-event", lambda _d, e: self._hat(*e.get_hat()))
        if fresh:
            self.app.toast(f"{_('Геймпад подключён')}: {device.get_name()}")

    def _button(self, found):
        good, number_ = found
        name = PAD.get(number_) if good else None
        if name and self.window.is_active():
            self.act(name)
            if name in (UP, DOWN, LEFT, RIGHT):
                self._hold(name)

    def _hat(self, good, axis, value):
        if good and self.window.is_active():
            self._free()
            name = {(16, -1): LEFT, (16, 1): RIGHT, (17, -1): UP, (17, 1): DOWN}.get((axis, int(value)))
            if name:
                self.act(name)
                self._hold(name)

    def _axis(self, good, axis, value):
        """Левый стик - те же стрелки: отклонили - шаг, держим - ещё шаги."""
        if not good or axis not in (0, 1) or not self.window.is_active():
            return
        name = "" if abs(value) < .55 else ((LEFT, RIGHT), (UP, DOWN))[axis][value > 0]
        if name != self.stick.get(axis, "") and (name or abs(value) < .35):
            self.stick[axis] = name
            self._free()
            if name:
                self.act(name)
                self._hold(name)

    def _hold(self, name):
        self._free()

        def again():
            self.act(name)
            self.held = GLib.timeout_add(130, again)
            return False
        self.held = GLib.timeout_add(420, again)

    def _free(self):
        if self.held:
            GLib.source_remove(self.held)
            self.held = 0
