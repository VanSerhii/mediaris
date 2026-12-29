"""Свои поправки произношения: как написано и как читать."""
import re

from gi.repository import Adw, GLib

from . import say, stress
from .base import _
from .ui import icon_button


def shown(how):
    """«замОк» и «замо'к» -> «замо́к»."""
    out = []
    for part in how.split():
        word, n = stress.split(part)
        out.append(stress.put_marks(word, {word: n}) if n else word)
    return " ".join(out)


class Words(Adw.PreferencesDialog):
    __gtype_name__ = "MxWords"

    def __init__(self, app):
        super().__init__(title=_("Произношение"), content_width=app.window.fitted(560, True), content_height=app.window.fitted(660))
        self.app, self.rows = app, []
        page = Adw.PreferencesPage()
        new = Adw.PreferencesGroup(description=_("Ударную букву напишите заглавной: «замОк». Иностранное слово можно написать, как оно слышится: «Tenet» - «тЭнэт»"))
        self.word, self.how = Adw.EntryRow(title=_("Как написано")), Adw.EntryRow(title=_("Как читать"))
        self.try_ = Adw.ButtonRow(title=_("Послушать"), start_icon_name="audio-volume-high-symbolic")
        self.keep = Adw.ButtonRow(title=_("Запомнить"))
        self.keep.add_css_class("suggested-action")
        for row in (self.word, self.how):
            row.connect("changed", lambda *_a: self.look())
            new.add(row)
        new.add(self.try_)
        last = Adw.PreferencesGroup()
        last.add(self.keep)
        self.try_.connect("activated", lambda *_a: self.hear(self.word.get_text().strip(), self.how.get_text().strip()))
        self.how.connect("entry-activated", lambda *_a: self.keep.get_sensitive() and self.save())
        self.keep.connect("activated", lambda *_a: self.save())
        self.group = Adw.PreferencesGroup(title=_("Уже исправлено"))
        for g in (new, last, self.group):
            page.add(g)
        self.add(page)
        self.look()
        self.fill()

    def look(self):
        word, how = self.word.get_text().strip(), self.how.get_text().strip()
        fine = bool(word and re.search(r"[А-Яа-яЁё]", how))
        self.keep.set_sensitive(fine)
        self.try_.set_sensitive(fine)
        self.how.set_title(f"{_('Как читать')}: {shown(how)}" if fine else _("Как читать"))

    def hear(self, word, how):
        """Проба идёт через настоящий голос с временной поправкой."""
        s = self.app.settings
        if not say.ready():
            return self.add_toast(Adw.Toast(title=_("Сначала скачайте голос для ответов")))
        self.app.voice.say(f"{word}. {_('Включаю')} «{word}».", own={word: how})

    def save(self):
        s = self.app.settings
        s.put("voice_words", {**s["voice_words"], self.word.get_text().strip(): self.how.get_text().strip()})
        self.word.set_text("")
        self.how.set_text("")
        self.fill()
        self.word.grab_focus()

    def fill(self):
        for row in self.rows:
            self.group.remove(row)
        self.rows, s = [], self.app.settings
        for word, how in sorted(s["voice_words"].items()):
            row = Adw.ActionRow(title=GLib.markup_escape_text(word), subtitle=GLib.markup_escape_text(shown(how)))
            row.add_suffix(icon_button("audio-volume-high-symbolic", _("Послушать"), lambda w=word, h=how: self.hear(w, h), ["circular"]))
            row.add_suffix(icon_button("user-trash-symbolic", _("Убрать"), lambda w=word: (s.put("voice_words", {k: v for k, v in s["voice_words"].items() if k != w}), self.fill()), ["circular"]))
            self.group.add(row)
            self.rows.append(row)
        self.group.set_visible(bool(self.rows))
