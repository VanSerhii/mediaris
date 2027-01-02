"""Куда идёт звук: простой список в плеере и страница «Звук» в настройках."""
from gi.repository import Adw, GLib, Gtk

from . import receiver
from .base import _
from .ui import box, clear, label, pill


class Output:
    """Следит за выходами и передаёт выбор проигрывателю. Опрос идёт в фоне: система отвечает не сразу."""

    def __init__(self, app):
        self.app, self.sinks, self.screens = app, [], []
        self.sink, self.able, self.formats = None, {}, []  # ресивер, если он есть
        self.airplay = receiver.AirPlay()
        self.tester = self.timer = None
        self.views, self.wait, self.bad = [], 0, set()
        s, p = app.settings, app.player
        s.watchers.append(self._setting)
        if s["airplay"]:
            self.airplay.set(True)
        self.look()
        p.connect("sound", lambda *_a: self._soon())
        p.connect("refused", lambda *_a: self._refused())

    def _setting(self, name, value):
        if name in ("audio_device", "audio_channels", "pass_on", "pass_codecs"):
            self.bad.clear()
            self.apply()
            self._soon()
        elif name == "airplay":
            self.airplay.set(value)

    def _soon(self):
        """Подключили или отключили устройство: список обновится сам, но не чаще раза в полсекунды."""
        if not self.wait:
            self.wait = GLib.timeout_add(500, self._now)

    def _now(self):
        self.wait = 0
        self.look()
        return False

    def look(self):
        def work():
            return receiver.sinks(), receiver.monitors()

        def done(found):
            changed = found != (self.sinks, self.screens)
            self.sinks, self.screens = found
            self.apply()
            self.redraw(changed)
        self.app.background(work, done)

    def device(self):
        """Выбранный выход; если его отключили, звук идёт как в системе."""
        name = self.app.settings["audio_device"]
        gone = name.startswith("pipewire/") and self.sinks and not any(r["name"] == name[9:] for r in self.sinks)
        return "auto" if gone or name in self.bad else name

    @property
    def passing(self):
        return bool(self.app.settings["pass_on"] and self.sink and "pass" not in self.bad)

    def apply(self):
        s, p = self.app.settings, self.app.player
        self.sink, self.able, self.formats = receiver.find(s, self.sinks, self.screens)
        if not self.passing:
            return p.apply_output(self.device())
        sink, formats = self.sink, list(self.formats)
        name = sink["name"] if sink["id"] is None else "pipewire/" + sink["name"]

        def ready(_r):  # сначала разрешаем форматы в PipeWire, потом открываем выход
            if self.passing and (self.sink["name"], self.formats) == (sink["name"], formats):
                p.apply_output(name, formats)
        if getattr(p, "_output", None) != (name, s["audio_channels"], formats):
            self.app.background(lambda: receiver.open_gate(sink, formats), ready)

    def _refused(self):
        """Выход не берёт звук: не мучаем его, возвращаемся к обычному."""
        if self.passing:
            self.bad.add("pass")
            text = _("Ресивер не принял этот звук, играю обычным способом")
        elif self.app.settings["audio_device"] != "auto":
            self.bad.add(self.app.settings["audio_device"])
            text = _("Этот выход не отвечает, звук идёт как в системе")
        else:
            return
        self.apply()
        self.redraw(True)
        self.app.toast(text)

    def redraw(self, all_of_it):
        for view in list(self.views):
            view(all_of_it)

    def follow(self, widget, view):
        """view(всё ли заново) вызывается, пока widget виден."""
        widget.connect("map", lambda *_a: view in self.views or self.views.append(view))
        widget.connect("unmap", lambda *_a: view in self.views and self.views.remove(view))

    # ---- слова -----------------------------------------------------------------------
    def screen(self, sink):
        return next((m["name"] for m in self.screens if m["name"] and sink["card"] in (None, m["card"])), "") if sink["kind"] == "hdmi" else ""

    def words(self, r):
        """(значок, название, пояснение) для выхода - так, чтобы было понятно без знания звуковых карт."""
        icon, kind = receiver.KINDS[r["kind"]][0], r["kind"]
        if kind == "effect":
            return icon, r["title"], _("Улучшает звук и передаёт его дальше")
        if kind == "hdmi":
            return icon, self.screen(r) or _("Телевизор или ресивер"), _("По кабелю HDMI")
        if kind == "optic":
            return icon, _("Оптический выход"), r["title"]
        if kind == "card" and "pci" in r["name"]:
            return icon, _("Динамики или наушники"), _("Встроенный звук компьютера")
        return icon, r["title"], {"usb": "USB", "bluetooth": "Bluetooth", "airplay": _("По домашней сети, AirPlay"), "net": _("По домашней сети")}.get(kind, "")

    def choices(self):
        """[(имя для mpv, значок, название, пояснение)]"""
        main = next((r for r in self.sinks if r["main"]), None)
        out = [("auto", "computer-symbolic", _("Как в системе"), f"{_('Сейчас это')} {self.words(main)[1]}" if main else _("Туда же, куда и остальные программы"))]
        out += [("pipewire/" + r["name"], *self.words(r)) for r in self.sinks]
        own = self.app.settings["audio_device"]
        return out + ([(own, "video-display-symbolic", dict(self.direct()).get(own, own[5:]), _("Напрямую, мимо остальных программ"))] if own.startswith("alsa/") else [])

    def direct(self):
        """Цифровые выходы в обход PipeWire. HDMI показываем, только если к нему что-то подключено: иначе это пустые гнёзда."""
        rows, out = self.app.player.get("audio-device-list", []) or [], []
        for d in rows:
            if d["name"].startswith("alsa/hdmi:") and self.screens:
                out.append((d["name"], f"HDMI {', '.join(m['name'] for m in self.screens if m['name'])} · {_('гнездо')} {len(out) + 1}"))
        return out + [(d["name"], _("Оптический выход")) for d in rows if d["name"].startswith("alsa/iec958:")]

    def state(self):
        """Что с ресивером, одной фразой."""
        if self.sink:
            icon, name, by = self.words(self.sink)
            return f"{name}: " + ", ".join(f[1].split(",")[0] for f in receiver.FORMATS if f[0] in self.formats)
        screen = next((m for m in self.screens if m["name"]), None)
        if screen and not any(r["kind"] == "hdmi" for r in self.sinks):
            return f"{screen['name']} {_('подключён, но Ubuntu выводит звук не на него. Выберите его в настройках звука Ubuntu')}"
        if any(r["kind"] == "hdmi" for r in self.sinks):
            return _("Устройство на HDMI принимает только обычный звук. Dolby и DTS ему не нужны")
        return _("Не найден. Подключите ресивер кабелем HDMI или оптикой, и он появится здесь сам")

    def now(self):
        p = self.app.player
        return receiver.describe(p.out_params) if p.active else ""

    # ---- проверка колонок --------------------------------------------------------------
    def test(self, count, coded, tell):
        """Тон по очереди в каждой колонке; tell(имя колонки) - пока идёт, tell('') - закончили."""
        self.stop()
        self.app.player.pause()
        device = self.device()
        if coded and self.sink:
            device = self.sink["name"] if self.sink["id"] is None else "pipewire/" + self.sink["name"]

        def ready(path):
            if not path:
                return tell(_("Не получилось: нужен пакет ffmpeg"))
            import mpv
            s = self.app.settings
            self.tester = mpv.MPV(video=False, terminal=False, config=False, audio_client_name="Mediaris", audio_device=device, volume=70,
                                  audio_channels=s["audio_channels"] if count == 2 or s["audio_channels"] != "auto-safe" else "auto",
                                  audio_spdif="ac3" if coded else "", **({"ao": self.app.quiet_sound} if getattr(self.app, "quiet_sound", "") else {}))
            self.tester.play(path)
            spots, words = receiver.SPOTS[6 if coded else count], receiver.spot_names()

            def tick():
                try:
                    t = self.tester.time_pos if self.tester else None
                    over = not self.tester or self.tester.idle_active and self.started
                except (RuntimeError, OSError):
                    over = True
                if over:
                    self.timer = None
                    self.stop()
                    tell("")
                    return False
                if t is not None:
                    self.started = True
                    tell(words[spots[min(len(spots) - 1, int(t / 1.2))]])
                return True
            self.started = False
            self.timer = GLib.timeout_add(150, tick)

        def work():
            if coded and self.sink:
                receiver.open_gate(self.sink, self.formats)
            return receiver.test_sound(count, coded)
        self.app.background(work, ready)

    def stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.tester:
            tester, self.tester = self.tester, None
            self.app.pool.submit(tester.terminate)

    def close(self):
        self.stop()
        self.airplay.set(False)

    # ---- виджеты -------------------------------------------------------------------------
    def pick(self, name):
        s = self.app.settings
        if s["pass_on"] and not (self.sink and name.endswith("/" + self.sink["name"])):
            s.put("pass_on", False)  # выбрали другое место - значит, ресивер сейчас не нужен
        s.put("audio_device", name)
        self.redraw(True)

    def current(self):
        if self.passing:
            return self.sink["name"] if self.sink["id"] is None else "pipewire/" + self.sink["name"]
        return self.device()

    def brief(self, window):
        """Для вкладки «Звук» в плеере: крупный список мест и один переключатель, если есть ресивер."""
        holder, note = box(vertical=True, spacing=12), label("", "mx-note", wrap=True)

        def fill(whole=True):
            now = self.now()
            note.set_label(f"{_('Сейчас')}: {now}" if now else "")
            note.set_visible(bool(now))
            if not whole:
                return
            clear(holder)
            holder.append(label(_("Где слушать"), "heading"))
            rows, here = box(vertical=True, spacing=4), self.current()
            for name, icon, title, text in self.choices():
                on = name == here
                row = Gtk.Button(css_classes=["flat", "mx-place"] + (["on"] if on else []))
                row.set_child(box(Gtk.Image(icon_name=icon, pixel_size=20), box(label(title, "mx-title", cut=True), label(text, "mx-note", cut=True, visible=bool(text)),
                                                                              vertical=True, hexpand=True), Gtk.Image(icon_name="object-select-symbolic", visible=on), spacing=12))
                row.connect("clicked", lambda _b, n=name: self.pick(n))
                rows.append(row)
            holder.append(rows)
            if self.sink or self.screens:
                holder.append(label(_("Ресивер"), "heading"))
                if self.sink:
                    switch = Gtk.Switch(active=self.passing, valign=Gtk.Align.CENTER)
                    switch.connect("notify::active", lambda w, _p: self.app.settings.put("pass_on", w.get_active()))
                    holder.append(box(label(_("Dolby и DTS раскодирует ресивер"), hexpand=True, wrap=True), switch, spacing=10))
                holder.append(label(self.state(), "mx-note", wrap=True))
            holder.append(note)
            holder.append(pill(_("Все настройки звука…"), lambda: window.show_settings("audio-speakers-symbolic"), icon="audio-speakers-symbolic"))
        fill()
        self.follow(holder, fill)
        return holder

    def page(self, combo):
        """Группы для страницы «Звук» в настройках."""
        s = self.app.settings
        out = Adw.PreferencesGroup(title=_("Где слушать"), description=_("Список обновляется сам, когда вы что-то подключаете"))
        far = Adw.PreferencesGroup(title=_("Ресивер"), description=_("Для домашнего кинотеатра: ресивер получает Dolby и DTS прямо из фильма и сам раскладывает их по колонкам"))
        more = Adw.PreferencesGroup()
        level = Adw.PreferencesGroup(title=_("Громкость"))
        same = Adw.SwitchRow(title=_("Одна громкость с системой"), subtitle=_("Полоса двигает громкость самой Ubuntu. Звуковая карта делает это ступенями, и бывают слышны рывки. Выключено: у программы своя плавная громкость"), active=s["volume_system"])
        same.connect("notify::active", lambda r, _p: s.put("volume_system", r.get_active()))
        level.add(same)
        made = []

        def add(group, row):
            group.add(row)
            made.append((group, row))
            return row

        def tester(title, count, coded):
            row = Adw.ActionRow(title=title, subtitle=_("Короткий звук в каждой колонке по очереди"))
            button = Gtk.Button(label=_("Проверить"), valign=Gtk.Align.CENTER)

            def tell(text):
                row.set_subtitle(text or _("Готово. Все колонки были слышны?"))
            button.connect("clicked", lambda *_a: self.test(count() if callable(count) else count, coded, tell))
            row.add_suffix(button)
            return row

        def places(whole=True):
            if not whole:
                return
            for group, row in made:
                group.remove(row)
            made.clear()
            first, here = None, self.current()
            for name, icon, title, text in self.choices():
                row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=GLib.markup_escape_text(text))
                row.add_prefix(Gtk.Image(icon_name=icon))
                check = Gtk.CheckButton(active=name == here, group=first, valign=Gtk.Align.CENTER)
                first = first or check
                check.connect("toggled", lambda c, n=name: c.get_active() and n != self.current() and self.pick(n))
                row.add_suffix(check)
                row.set_activatable_widget(check)
                add(out, row)
            on = Adw.SwitchRow(title=_("Dolby и DTS раскодирует ресивер"), subtitle=GLib.markup_escape_text(self.state()), active=self.passing, sensitive=bool(self.sink))
            on.connect("notify::active", lambda r, _p: s.put("pass_on", r.get_active()))
            add(far, on)
            if self.sink:
                add(far, tester(_("Проверка Dolby Digital 5.1"), 6, True))
                far.set_description(_("Ресивер получает звук нетронутым, поэтому громкость меняется на нём самом, а эквалайзер и «Чёткий голос» не действуют"))
            elif self.screens and not any(r["kind"] == "hdmi" for r in self.sinks):
                go = add(far, Adw.ActionRow(title=_("Открыть настройки звука Ubuntu"), activatable=True))
                go.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
                go.connect("activated", lambda *_a: self.app.background(lambda: receiver._run("gnome-control-center", "sound"), lambda _r: None))
        places()
        self.follow(out, places)
        out.connect("map", lambda *_a: self.look())
        out.connect("unmap", lambda *_a: self.stop())

        extra = Adw.ExpanderRow(title=_("Дополнительно"), subtitle=_("Колонки, форматы, AirPlay. Обычно менять не нужно"))
        extra.add_row(combo("audio_channels", _("Колонки"), [("auto-safe", _("Как настроен выход")), ("stereo", _("Стерео")), ("5.1", "5.1"), ("7.1", "7.1")]))
        extra.add_row(tester(_("Проверка колонок"), lambda: {"5.1": 6, "7.1": 8}.get(s["audio_channels"], 2), False))
        air = Adw.SwitchRow(title=_("Искать ресиверы AirPlay"), subtitle=_("Найденные в домашней сети появятся в списке через несколько секунд"), active=s["airplay"])
        air.connect("notify::active", lambda r, _p: s.put("airplay", r.get_active()))
        extra.add_row(air)
        hand = s["pass_codecs"] != ["auto"]
        auto = Adw.SwitchRow(title=_("Форматы для ресивера выбирает программа"), subtitle=_("По тому, что ресивер сообщает о себе"), active=not hand)
        extra.add_row(auto)
        boxes = {}
        for name, title, _p, _c, _o, _k in receiver.FORMATS:
            boxes[name] = Adw.SwitchRow(title=title, active=name in (s["pass_codecs"] if hand else self.formats or ("ac3", "dts")), visible=hand)
            extra.add_row(boxes[name])

        def save(*_a):
            if not auto.get_active():
                s.put("pass_codecs", [n for n, r in boxes.items() if r.get_active()])

        def mode(*_a):
            for row in boxes.values():
                row.set_visible(not auto.get_active())
            s.put("pass_codecs", ["auto"]) if auto.get_active() else save()
        auto.connect("notify::active", mode)
        for row in boxes.values():
            row.connect("notify::active", save)
        for name, title in self.direct():
            row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=_("Напрямую, если обычным путём звука нет. Другие программы в это время молчат"))
            use = Gtk.Button(label=_("Выбрать"), valign=Gtk.Align.CENTER)
            use.connect("clicked", lambda _b, n=name: self.pick(n))
            row.add_suffix(use)
            extra.add_row(row)
        more.add(extra)
        state = Adw.ActionRow(title=_("Сейчас на выходе"), subtitle=self.now() or _("Ничего не играет"))
        self.follow(state, lambda _w: state.set_subtitle(self.now() or _("Ничего не играет")))
        extra.add_row(state)
        return out, level, far, more
