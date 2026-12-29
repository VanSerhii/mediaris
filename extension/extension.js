// Виджет Mediaris: что играет, живой спектр, управление, любимые каналы и мини-окно поверх остальных.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';
import {KEYS, WORDS} from './words.js';

const APP = 'io.github.VanSerhii.Mediaris';
const BUS = 'org.mpris.MediaPlayer2.mediaris';
const PATH = '/org/mpris/MediaPlayer2';
const PLAYER = 'org.mpris.MediaPlayer2.Player';
const PROPS = 'org.freedesktop.DBus.Properties';
const BASE = ['#9b8cff', '#ff4f81', '#35c8ff'];

const speech = GLib.get_language_names().map(n => n.slice(0, 2)).find(n => n in WORDS || n === 'ru' || n === 'be' || n === 'kk') ?? 'en';
const say = ru => WORDS[speech]?.[KEYS.indexOf(ru)] ?? ru;
const KINDS = {
    track: ['music', say('Музыка')], station: ['radio', say('Радио')],
    channel: ['tv', say('Прямой эфир')], archive: ['tv', say('Архив')],
};

const clock = s => {
    s = Math.max(0, Math.floor(s));
    const m = Math.floor(s / 60) % 60, h = Math.floor(s / 3600), r = `${s % 60}`.padStart(2, '0');
    return h ? `${h}:${`${m}`.padStart(2, '0')}:${r}` : `${m}:${r}`;
};
const hhmm = t => GLib.DateTime.new_from_unix_local(t).format('%H:%M');
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
// Цвет обложки делаем достаточно светлым, чтобы он читался на тёмном меню
const bright = hex => {
    const c = rgb(hex), top = Math.max(...c, 1), k = Math.max(1, 215 / top);
    return c.map(v => Math.min(255, Math.round(v * k + 18)));
};

function rounded(cr, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    cr.newSubPath();
    cr.arc(x + w - r, y + r, r, -Math.PI / 2, 0);
    cr.arc(x + w - r, y + h - r, r, 0, Math.PI / 2);
    cr.arc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
    cr.arc(x + r, y + r, r, Math.PI, 1.5 * Math.PI);
    cr.closePath();
}

function text(style, words = '') {
    const l = new St.Label({text: words, style_class: style, y_align: Clutter.ActorAlign.CENTER});
    l.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    return l;
}

function button(icon, name, action, size = 18, extra = '') {
    const b = new St.Button({
        style_class: `mediaris-button ${extra}`, can_focus: true, accessible_name: name,
        child: new St.Icon({[typeof icon === 'string' ? 'icon_name' : 'gicon']: icon, icon_size: size}),
        x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER,
    });
    b.connect('clicked', action);
    return b;
}

const Indicator = GObject.registerClass(
class MediarisIndicator extends PanelMenu.Button {
    _init(ext) {
        super._init(0.5, 'Mediaris');
        this._ext = ext;
        this._slow = this._fast = 0;
        this._position = this._stamp = this._length = 0;
        this._wave = [];
        this._levels = new Array(16).fill(0);
        this._bands = null;
        this._colors = BASE;
        this._glyph = name => Gio.icon_new_for_string(`${ext.path}/icons/mx-${name}-symbolic.svg`);
        this._symbol = Gio.icon_new_for_string(`${ext.path}/mediaris-symbolic.svg`);
        this.add_style_class_name('mediaris-panel');

        // панель: обложка, живые столбики, название
        this._art = new St.Bin({style_class: 'mediaris-mini', y_align: Clutter.ActorAlign.CENTER});
        this._bars = new St.DrawingArea({style_class: 'mediaris-bars', y_align: Clutter.ActorAlign.CENTER});
        this._bars.connect('repaint', a => this._paintBars(a));
        this._label = text('mediaris-label');
        const line = new St.BoxLayout({style_class: 'mediaris-line'});
        for (const a of [this._art, this._bars, this._label])
            line.add_child(a);
        this.add_child(line);

        this.menu.box.add_style_class_name('mediaris-menu');
        const item = new PopupMenu.PopupBaseMenuItem({activate: false, hover: false, can_focus: false, style_class: 'mediaris-item'});
        const column = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'mediaris-column', x_expand: true});
        item.add_child(column);
        this.menu.addMenuItem(item);
        column.add_child(this._head());
        column.add_child(this._stageBox());
        column.add_child(this._controls());
        column.add_child(this._volumeRow());
        this._after = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'mediaris-after'});
        column.add_child(this._after);
        this._favs = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'mediaris-after'});
        column.add_child(this._favs);
        column.add_child(this._foot());

        this.connect('scroll-event', (_a, event) => {
            const step = {[Clutter.ScrollDirection.UP]: .05, [Clutter.ScrollDirection.DOWN]: -.05}[event.get_scroll_direction()];
            if (step)
                ext.changeVolume(step);
            return Clutter.EVENT_STOP;
        });
        this.menu.connect('open-state-changed', (_m, open) => {
            if (open) {
                this._fetch();
                this._fillFavs();
            }
            this._run();
        });
        this.connect('destroy', () => {
            for (const id of [this._slow, this._fast]) {
                if (id)
                    GLib.source_remove(id);
            }
        });
    }

    // ---- части меню --------------------------------------------------------
    _head() {
        const row = new St.BoxLayout({style_class: 'mediaris-top'});
        this._cover = new St.Bin({style_class: 'mediaris-cover'});
        const face = new St.Button({child: this._cover, accessible_name: say('Открыть Mediaris'), y_align: Clutter.ActorAlign.START});
        face.connect('clicked', () => this._leave('Expand'));
        const words = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true, style_class: 'mediaris-words'});
        const kind = new St.BoxLayout({style_class: 'mediaris-kind'});
        this._kindIcon = new St.Icon({icon_size: 13});
        this._kind = text('mediaris-kindname');
        this._kind.x_expand = true;
        this._heart = button(this._glyph('heart'), say('В любимые'), () => this._ext.call('Love'), 16, 'mediaris-small');
        for (const a of [this._kindIcon, this._kind, this._heart])
            kind.add_child(a);
        this._title = text('mediaris-title');
        this._title.clutter_text.line_wrap = true;
        this._title.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        this._artist = text('mediaris-artist');
        for (const a of [kind, this._title, this._artist])
            words.add_child(a);
        row.add_child(face);
        row.add_child(words);
        return row;
    }

    _stageBox() {
        const boxed = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL});
        this._line = new St.DrawingArea({style_class: 'mediaris-wave', reactive: true, x_expand: true});
        this._line.connect('repaint', a => this._paintWave(a));
        this._line.connect('button-press-event', (a, event) => {
            const [x] = event.get_coords();
            const [left] = a.get_transformed_position();
            if (this._length && this._track)
                this._ext.player('SetPosition', new GLib.Variant('(ox)', [this._track, Math.round((x - left) / a.width * this._length * 1e6)]));
            return Clutter.EVENT_STOP;
        });
        const times = new St.BoxLayout();
        this._now = text('mediaris-time');
        this._now.x_expand = true;
        this._total = text('mediaris-time');
        times.add_child(this._now);
        times.add_child(this._total);
        boxed.add_child(this._line);
        boxed.add_child(times);
        this._show = text('mediaris-next');
        boxed.add_child(this._show);
        return boxed;
    }

    _controls() {
        const row = new St.BoxLayout({style_class: 'mediaris-buttons', x_align: Clutter.ActorAlign.CENTER});
        const e = this._ext;
        this._shuffle = button('media-playlist-shuffle-symbolic', say('Вперемешку'), () => e.set('Shuffle', new GLib.Variant('b', !e.data.Shuffle)), 16);
        this._play = button('media-playback-start-symbolic', say('Играть или пауза'), () => e.player('PlayPause'), 24, 'mediaris-play');
        this._repeat = button('media-playlist-repeat-symbolic', say('Повтор'), () => {
            const order = ['None', 'Playlist', 'Track'];
            e.set('LoopStatus', new GLib.Variant('s', order[(order.indexOf(e.data.LoopStatus) + 1) % 3]));
        }, 16);
        for (const b of [this._shuffle, button('media-skip-backward-symbolic', say('Назад'), () => e.player('Previous'), 20), this._play,
            button('media-skip-forward-symbolic', say('Вперёд'), () => e.player('Next'), 20), this._repeat])
            row.add_child(b);
        return row;
    }

    _volumeRow() {
        const row = new St.BoxLayout({style_class: 'mediaris-volume'});
        this._loud = new St.Icon({icon_name: 'audio-volume-high-symbolic', icon_size: 15, y_align: Clutter.ActorAlign.CENTER});
        this._slider = new Slider(1);
        this._slider.x_expand = true;
        this._slider.accessible_name = say('Громкость');
        this._sliding = this._slider.connect('notify::value', () => this._ext.set('Volume', new GLib.Variant('d', this._slider.value)));
        row.add_child(this._loud);
        row.add_child(this._slider);
        return row;
    }

    _foot() {
        const row = new St.BoxLayout({style_class: 'mediaris-foot', x_expand: true});
        const add = (icon, name, action, extra = '') => {
            const inside = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'mediaris-footin'});
            inside.add_child(new St.Icon({[typeof icon === 'string' ? 'icon_name' : 'gicon']: icon, icon_size: 16, x_align: Clutter.ActorAlign.CENTER}));
            const l = text('mediaris-footname', name);
            l.x_align = Clutter.ActorAlign.CENTER;
            inside.add_child(l);
            const b = new St.Button({child: inside, style_class: `mediaris-footbutton ${extra}`, can_focus: true, x_expand: true, accessible_name: name});
            b.connect('clicked', action);
            row.add_child(b);
        };
        add('view-fullscreen-symbolic', say('Открыть'), () => this._leave('Expand'));
        add(this._glyph('pip'), say('Компактно'), () => this._leave('Compact'));
        add('emblem-system-symbolic', say('Настройки'), () => this._leave('Settings'));
        add('window-close-symbolic', say('Закрыть'), () => {
            this.menu.close();
            this._ext._ask('org.mpris.MediaPlayer2', 'Quit', null);
        }, 'mediaris-quit');
        return row;
    }

    _leave(method) {
        this.menu.close();
        this._ext.call(method);
    }

    // ---- данные ------------------------------------------------------------
    place(where) {
        const boxes = {left: Main.panel._leftBox, center: Main.panel._centerBox, right: Main.panel._rightBox};
        const goal = boxes[where] ?? boxes.right;
        const parent = this.container.get_parent();
        if (parent === goal)
            return;
        parent?.remove_child(this.container);
        goal.insert_child_at_index(this.container, where === 'right' ? 0 : goal.get_n_children());
    }

    refresh(data) {
        const meta = data.Metadata ?? {};
        const status = data.PlaybackStatus ?? 'Stopped';
        this.visible = status !== 'Stopped';
        if (!this.visible) {
            this.menu.close();
            this._playing = false;
            this._run();
            return;
        }
        const [place, opacity, bars, title] = data.Widget ?? ['right', .92, true, true];
        this.place(place);
        this._colors = (data.Colors?.length ? data.Colors : BASE);
        const [a, b, c] = [0, 1, 2].map(i => bright(this._colors[i] ?? this._colors[0]));
        this._tone = a;
        const dim = v => v.map(x => Math.round(x * .3 + 8)).join(',');
        this.menu.box.style = `background-color: transparent; background-gradient-direction: vertical; background-gradient-start: rgba(${dim(b)},${opacity}); background-gradient-end: rgba(${dim(c)},${opacity});`;
        this._play.style = `background-color: rgb(${a.join(',')}); color: #16161c;`;

        this._slider.style = `-barlevel-active-background-color: rgb(${a.join(',')}); -barlevel-background-color: rgba(255,255,255,.2);`;
        const name = meta['xesam:title'] ?? 'Mediaris';
        const art = meta['mpris:artUrl'];
        this._playing = status === 'Playing';
        this._length = (meta['mpris:length'] ?? 0) / 1e6;
        if (this._track !== meta['mpris:trackid']) {
            this._track = meta['mpris:trackid'];
            this._bands = null;
            this._position = 0;
            this._stamp = GLib.get_monotonic_time();
        }
        const wave = data.Wave ?? [];
        if (wave.length && !this._bands)
            this._ext.bands(this._track, got => (this._bands = got));
        this._wave = wave;
        this._programme = data.Programme?.[0] ? data.Programme : null;
        const [glyph, kind] = KINDS[data.Kind] ?? ['film', say('Видео')];
        this._kindIcon.gicon = this._glyph(glyph);
        this._kind.text = kind;
        this._title.text = name;
        this._artist.text = (meta['xesam:artist'] ?? []).join(', ');
        this._label.text = name;
        this._label.visible = title;
        this._bars.visible = bars;
        const live = ['channel', 'station'].includes(data.Kind);
        this._shuffle.visible = this._repeat.visible = !live;
        this._shuffle.opacity = data.Shuffle ? 255 : 110;
        this._repeat.opacity = data.LoopStatus === 'None' ? 110 : 255;
        this._repeat.child.icon_name = data.LoopStatus === 'Track' ? 'media-playlist-repeat-song-symbolic' : 'media-playlist-repeat-symbolic';
        this._play.child.icon_name = this._playing ? 'media-playback-pause-symbolic' : 'media-playback-start-symbolic';
        this._heart.visible = Boolean(data.Loved);
        this._heart.child.gicon = this._glyph(data.Loved === 'yes' ? 'heart-filled' : 'heart');
        this._heart.style = data.Loved === 'yes' ? 'color: #ff4f81;' : '';
        const picture = live ? 'contain' : 'cover';
        for (const [bin, size] of [[this._art, 14], [this._cover, 44]]) {
            bin.style = art ? `background-image: url("${art}"); background-size: ${picture};` : '';
            if (Boolean(bin.child) === Boolean(art))
                bin.child = art ? null : new St.Icon({gicon: this._symbol, icon_size: size});
        }
        this._slider.block_signal_handler(this._sliding);
        this._slider.value = Math.min(1, data.Volume ?? 1);
        this._slider.unblock_signal_handler(this._sliding);
        this._fillNext(data.Next ?? []);
        if (this.menu.isOpen)
            this._fetch();
        this._bars.queue_repaint();
        this._run();
    }

    _fetch() {
        this._ext.position(value => {
            this._position = value;
            this._stamp = GLib.get_monotonic_time();
            this._tick();
        });
    }

    _spot() {
        return this._position + (this._playing ? (GLib.get_monotonic_time() - this._stamp) / 1e6 : 0);
    }

    seeked(value) {
        this._position = value;
        this._stamp = GLib.get_monotonic_time();
    }

    // Таймеры живут, только пока есть что показывать
    _run() {
        const need = (id, on, wait, action) => {
            if (on && !id) {
                return GLib.timeout_add(GLib.PRIORITY_DEFAULT, wait, () => {
                    action();
                    return GLib.SOURCE_CONTINUE;
                });
            }
            if (!on && id) {
                GLib.source_remove(id);
                return 0;
            }
            return id;
        };
        const seen = this.visible && this._playing;
        this._slow = need(this._slow, this.visible && this.menu.isOpen, 500, () => this._tick());
        this._fast = need(this._fast, seen && (this.menu.isOpen || this._bars.visible), 66, () => this._dance());
        if (!seen) {
            this._levels.fill(0);
            this._bars.queue_repaint();
        }
    }

    _dance() {
        const b = this._bands;
        const row = b ? Math.floor(this._spot() * b.fps) : -1;
        for (let i = 0; i < 16; i++) {
            const goal = b && row >= 0 && (row + 1) * b.count <= b.data.length ? b.data[row * b.count + i] / 255 : 0;
            this._levels[i] += (goal - this._levels[i]) * (goal > this._levels[i] ? .7 : .3);
        }
        if (this._bars.visible)
            this._bars.queue_repaint();
        if (this.menu.isOpen)
            this._line.queue_repaint();
    }

    _tick() {
        if (this._programme) {
            const [, start, stop, next, at] = this._programme;
            this._now.text = hhmm(start);
            this._total.text = hhmm(stop);
            this._show.text = next ? `${say('Далее')} ${hhmm(at)}  ${next}` : '';
        } else {
            this._now.text = this._length ? clock(this._spot()) : '';
            this._total.text = this._length ? clock(this._length) : '';
            this._show.text = '';
        }
        this._show.visible = Boolean(this._show.text);
        this._line.visible = Boolean(this._length || this._programme);
        this._line.queue_repaint();
    }

    // ---- рисование ---------------------------------------------------------
    _paintBars(area) {
        const cr = area.get_context(), [w, h] = area.get_surface_size();
        const [r, g, b] = (this._tone ?? [155, 140, 255]).map(v => v / 255);
        const beat = GLib.get_monotonic_time() / 1e6;
        for (let i = 0; i < 5; i++) {
            // нет спектра (эфир, видео): спокойная волна вместо выдуманных уровней
            const v = this._bands ? Math.max(...this._levels.slice(i * 3, i * 3 + 3)) ** 1.3
                : this._playing ? .3 + .18 * Math.sin(beat * 2.2 - i * .9) : 0;
            const tall = Math.max(3, v * h);
            cr.setSourceRGBA(r, g, b, this._playing ? 1 : .5);
            rounded(cr, i * (w / 5) + .5, (h - tall) / 2, w / 5 - 1.5, tall, 1.5);
            cr.fill();
        }
        cr.$dispose();
    }

    _paintWave(area) {
        const cr = area.get_context(), [w, h] = area.get_surface_size();
        const [r, g, b] = (this._tone ?? [155, 140, 255]).map(v => v / 255);
        let part = this._length ? this._spot() / this._length : 0;
        if (this._programme)
            part = (GLib.get_real_time() / 1e6 - this._programme[1]) / Math.max(1, this._programme[2] - this._programme[1]);
        part = Math.max(0, Math.min(1, part));
        const wave = this._wave;
        if (!wave.length) {
            for (const [wide, alpha, tone] of [[w, .2, [1, 1, 1]], [w * part, 1, [r, g, b]]]) {
                cr.setSourceRGBA(...tone, alpha);
                rounded(cr, 0, h / 2 - 3, Math.max(6, wide), 6, 3);
                cr.fill();
            }
            cr.setSourceRGBA(1, 1, 1, 1);
            cr.arc(Math.max(7, Math.min(w - 7, w * part)), h / 2, 7, 0, 2 * Math.PI);
            cr.fill();
        } else {
            const step = w / wave.length;
            wave.forEach((v, i) => {
                const near = 1 - Math.min(1, Math.abs(i / wave.length - part) * 9);  // у места воспроизведения волна дышит
                const tall = Math.max(4, Math.min(h, Math.sqrt(v) * h * (.72 + near * .5 * this._levels[(i * 5) % 12])));
                cr.setSourceRGBA(...(i / wave.length <= part ? [r, g, b, 1] : [1, 1, 1, .26]));
                rounded(cr, i * step, (h - tall) / 2, Math.max(2, step - 2), tall, 2);
                cr.fill();
            });
        }
        cr.$dispose();
    }

    // ---- списки ------------------------------------------------------------
    _row(icon, title, note, action) {
        const line = new St.BoxLayout({style_class: 'mediaris-row', x_expand: true, x_align: Clutter.ActorAlign.FILL});
        if (icon)
            line.add_child(icon);
        const t = text('mediaris-rowname', title);
        t.x_expand = true;
        line.add_child(t);
        if (note)
            line.add_child(text('mediaris-rownote', note));
        const b = new St.Button({child: line, style_class: 'mediaris-rowbutton', can_focus: true, accessible_name: title, x_expand: true});
        b.connect('clicked', action);
        return b;
    }

    _fillNext(rows) {
        const mark = JSON.stringify(rows);
        if (mark === this._nextMark)
            return;
        this._nextMark = mark;
        this._after.destroy_all_children();
        this._after.visible = rows.length > 0;
        if (rows.length)
            this._after.add_child(text('mediaris-head', say('Дальше')));
        for (const [i, title, artist] of rows)
            this._after.add_child(this._row(null, title, artist, () => this._ext.call('PlayAt', new GLib.Variant('(i)', [i]))));
    }

    _fillFavs() {
        this._ext.favourites(rows => {
            this._favs.destroy_all_children();
            this._favs.visible = rows.length > 0;
            if (!rows.length)
                return;
            this._favs.add_child(text('mediaris-head', say('Любимые каналы и станции')));
            const line = new Clutter.GridLayout({column_spacing: 8, row_spacing: 8});
            const grid = new St.Widget({layout_manager: line, x_expand: true});
            rows.slice(0, 10).forEach(([kind, id, name, icon], i) => {
                const face = new St.Bin({style_class: 'mediaris-logo', style: icon ? `background-image: url("file://${icon}");` : ''});
                if (!icon)
                    face.child = new St.Icon({gicon: this._glyph(kind === 'tv' ? 'tv' : 'radio'), icon_size: 18});
                const b = new St.Button({child: face, style_class: 'mediaris-logobutton', can_focus: true, accessible_name: name});
                b.connect('clicked', () => {
                    this.menu.close();
                    this._ext.call('PlayFavourite', new GLib.Variant('(ss)', [kind, id]));
                });
                line.attach(b, i % 5, Math.floor(i / 5), 1, 1);
            });
            this._favs.add_child(grid);
        });
    }
});

export default class MediarisExtension extends Extension {
    enable() {
        this.data = {};
        this._timers = new Set();
        this._cancel = new Gio.Cancellable();
        this._indicator = new Indicator(this);
        this._indicator.visible = false;
        Main.panel.addToStatusArea(this.uuid, this._indicator);
        this._bus = Gio.DBus.session;
        this._signals = [
            this._bus.signal_subscribe(BUS, PROPS, 'PropertiesChanged', PATH, null, Gio.DBusSignalFlags.NONE,
                (_c, _s, _p, _i, _n, args) => this._merge(args.recursiveUnpack()[1])),
            this._bus.signal_subscribe(BUS, PLAYER, 'Seeked', PATH, null, Gio.DBusSignalFlags.NONE,
                (_c, _s, _p, _i, _n, args) => this._indicator?.seeked(args.recursiveUnpack()[0] / 1e6)),
        ];
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, BUS, Gio.BusNameWatcherFlags.NONE, () => this._load(), () => {
            this.data = {};
            this._indicator?.refresh({});
        });
        this._windows = global.display.connect('window-created', (_d, win) => this._later(() => this._pin(win)));
    }

    disable() {
        this._cancel.cancel();
        this._signals.forEach(id => this._bus.signal_unsubscribe(id));
        Gio.bus_unwatch_name(this._watch);
        global.display.disconnect(this._windows);
        this._timers.forEach(id => GLib.source_remove(id));
        this._timers.clear();
        this.data = {};
        this._each(win => this._pin(win));
        this._indicator.destroy();
        this._indicator = this._bus = this._cancel = null;
    }

    _later(action, wait = 250) {
        const id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, wait, () => {
            this._timers.delete(id);
            action();
            return GLib.SOURCE_REMOVE;
        });
        this._timers.add(id);
    }

    _ask(iface, method, args, done) {
        this._bus.call(BUS, PATH, iface, method, args, null, Gio.DBusCallFlags.NO_AUTO_START, 3000, this._cancel, (bus, result) => {
            try {
                const answer = bus.call_finish(result);
                if (this._indicator)
                    done?.(answer);
            } catch (e) {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    console.debug(`Mediaris: ${e.message}`);
            }
        });
    }

    call(method, args = null) {
        this._ask(APP, method, args);
    }

    player(method, args = null) {
        this._ask(PLAYER, method, args);
    }

    set(name, value) {
        this._ask(PROPS, 'Set', new GLib.Variant('(ssv)', [PLAYER, name, value]));
    }

    favourites(done) {
        this._ask(APP, 'Favourites', null, answer => done(answer.recursiveUnpack()[0]));
    }

    position(done) {
        this._ask(PROPS, 'Get', new GLib.Variant('(ss)', [PLAYER, 'Position']), answer => done(answer.recursiveUnpack()[0] / 1e6));
    }

    // Спектр песни приходит один раз целиком, дальше виджет сам идёт за временем
    bands(track, done) {
        this._ask(APP, 'Bands', null, answer => {
            const data = answer.get_child_value(0).get_data_as_bytes().toArray();
            if (data.length && this.data.Metadata?.['mpris:trackid'] === track)
                done({data, count: answer.get_child_value(1).get_int32(), fps: answer.get_child_value(2).get_int32()});
        });
        this.position(value => this._indicator.seeked(value));
    }

    changeVolume(step) {
        this.set('Volume', new GLib.Variant('d', Math.max(0, Math.min(1.5, (this.data.Volume ?? 1) + step))));
    }

    _load() {
        for (const iface of [PLAYER, APP])
            this._ask(PROPS, 'GetAll', new GLib.Variant('(s)', [iface]), answer => this._merge(answer.recursiveUnpack()[0]));
    }

    _merge(data) {
        const mini = this.data.Mini;
        const paused = this.data.PlaybackStatus;
        Object.assign(this.data, data);
        if (this.data.PlaybackStatus !== paused)
            this.position(value => this._indicator.seeked(value));
        this._indicator?.refresh(this.data);
        if (this.data.Mini !== mini)
            this._later(() => this._each(win => this._pin(win, true)), 400);
    }

    _each(action) {
        for (const actor of global.get_window_actors())
            action(actor.meta_window);
    }

    // Мини-окно - поверх остальных и на всех рабочих столах, в правом нижнем углу
    _pin(win, moved = false) {
        if (!win || ![win.get_wm_class(), win.get_gtk_application_id?.()].includes(APP) || win.get_transient_for())
            return;
        if (this.data.Mini) {
            win.make_above();
            win.stick();
            if (moved) {
                const area = win.get_work_area_current_monitor();
                const box = win.get_frame_rect();
                win.move_frame(true, area.x + area.width - box.width - 20, area.y + area.height - box.height - 20);
            }
        } else if (win.is_above()) {
            win.unmake_above();
            win.unstick();
        }
    }
}
