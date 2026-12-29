"""База: медиатека, списки, каналы, программа передач, история. SQLite в режиме WAL."""
import os
import sqlite3
import time

from .base import DATA, fold

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks(id INTEGER PRIMARY KEY, path TEXT UNIQUE, mtime REAL, size INT, title TEXT,
 artist TEXT, albumartist TEXT, album TEXT, track INT, disc INT, year INT, genre TEXT, duration REAL, cover TEXT,
 codec TEXT, rate INT, bits INT, bitrate INT, added REAL, plays INT DEFAULT 0, last REAL DEFAULT 0,
 fav INT DEFAULT 0, search TEXT);
CREATE INDEX IF NOT EXISTS tracks_album ON tracks(albumartist, album);
CREATE TABLE IF NOT EXISTS videos(id INTEGER PRIMARY KEY, path TEXT UNIQUE, mtime REAL, size INT, title TEXT,
 year INT, show TEXT, season INT, episode INT, duration REAL, width INT, height INT, vcodec TEXT, hdr INT,
 thumb TEXT, added REAL, position REAL DEFAULT 0, watched INT DEFAULT 0, last REAL DEFAULT 0,
 fav INT DEFAULT 0, search TEXT);
CREATE TABLE IF NOT EXISTS playlists(id INTEGER PRIMARY KEY, name TEXT, created REAL);
CREATE TABLE IF NOT EXISTS playlist_items(playlist INT, pos INT, path TEXT);
CREATE INDEX IF NOT EXISTS pitems ON playlist_items(playlist, pos);
CREATE TABLE IF NOT EXISTS kids(kind TEXT, ref TEXT, title TEXT, image TEXT, added REAL, PRIMARY KEY(kind, ref));
CREATE TABLE IF NOT EXISTS smart(id INTEGER PRIMARY KEY, name TEXT, plan TEXT, created REAL);
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, kind TEXT, name TEXT, url TEXT, user TEXT DEFAULT '',
 pass TEXT DEFAULT '', epg_url TEXT DEFAULT '', ua TEXT DEFAULT '', updated REAL DEFAULT 0,
 epg_updated REAL DEFAULT 0, error TEXT DEFAULT '', info TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY, source INT, ident TEXT, kind TEXT, num INT, name TEXT,
 grp TEXT, logo TEXT, url TEXT, tvg TEXT, epg TEXT DEFAULT '', catchup TEXT DEFAULT '', days INT DEFAULT 0,
 template TEXT DEFAULT '', headers TEXT DEFAULT '', ext TEXT DEFAULT '', fav INT DEFAULT 0, plays INT DEFAULT 0,
 last REAL DEFAULT 0, position REAL DEFAULT 0, alive INT DEFAULT -1, search TEXT, UNIQUE(source, ident));
CREATE INDEX IF NOT EXISTS channels_kind ON channels(kind, num);
CREATE TABLE IF NOT EXISTS epg(source INT, ch TEXT, start INT, stop INT, title TEXT, descr TEXT, cat TEXT);
CREATE INDEX IF NOT EXISTS epg_time ON epg(ch, start);
CREATE TABLE IF NOT EXISTS stations(uuid TEXT PRIMARY KEY, name TEXT, url TEXT, icon TEXT, tags TEXT, country TEXT,
 codec TEXT, bitrate INT, votes INT, fav INT DEFAULT 0, last REAL DEFAULT 0, plays INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS history(ts REAL, kind TEXT, ref TEXT, title TEXT, extra TEXT, seconds REAL);
CREATE INDEX IF NOT EXISTS history_ts ON history(ts);
CREATE TABLE IF NOT EXISTS resume(path TEXT PRIMARY KEY, position REAL, duration REAL, title TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS timers(id INTEGER PRIMARY KEY, kind TEXT, channel INT, title TEXT, start INT, stop INT,
 state TEXT DEFAULT 'wait', file TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS servers(id INTEGER PRIMARY KEY, kind TEXT, name TEXT, url TEXT, user TEXT DEFAULT '',
 token TEXT DEFAULT '', extra TEXT DEFAULT '{}', added REAL);
CREATE TABLE IF NOT EXISTS later(ref TEXT PRIMARY KEY, server INT, item TEXT, added REAL, last INT DEFAULT -1, fresh INT DEFAULT 0, ahead TEXT DEFAULT '', checked REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS picks(ref TEXT PRIMARY KEY, source TEXT, name TEXT, url TEXT, voice TEXT, season INT, last REAL);
CREATE TABLE IF NOT EXISTS remote(ref TEXT PRIMARY KEY, server INT, item TEXT, position REAL, duration REAL, watched INT, last REAL);
CREATE TABLE IF NOT EXISTS taste(ref TEXT PRIMARY KEY, title TEXT, year INT, tmdb TEXT, kind TEXT, keys TEXT, last REAL, weight REAL);
CREATE TABLE IF NOT EXISTS pods(id INTEGER PRIMARY KEY, feed TEXT UNIQUE, title TEXT DEFAULT '', author TEXT DEFAULT '', descr TEXT DEFAULT '',
 image TEXT DEFAULT '', link TEXT DEFAULT '', lang TEXT DEFAULT '', cats TEXT DEFAULT '', fund TEXT DEFAULT '', fundword TEXT DEFAULT '', roll TEXT DEFAULT '',
 serial INT DEFAULT 0, apple TEXT DEFAULT '', sub INT DEFAULT 0, added REAL DEFAULT 0, checked REAL DEFAULT 0, etag TEXT DEFAULT '', modified TEXT DEFAULT '',
 newest REAL DEFAULT 0, error TEXT DEFAULT '', speed REAL DEFAULT 0, head INT DEFAULT 0, tail INT DEFAULT 0, auto INT DEFAULT 0, bell INT DEFAULT 1, search TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS episodes(id INTEGER PRIMARY KEY, pod INT, guid TEXT, title TEXT, descr TEXT, url TEXT, mime TEXT, size INT, duration REAL, date REAL,
 image TEXT, season INT, number INT, kind TEXT, link TEXT, marks TEXT, map TEXT, words TEXT, people TEXT, search TEXT, fresh INT DEFAULT 0, seen REAL DEFAULT 0,
 position REAL DEFAULT 0, done INT DEFAULT 0, last REAL DEFAULT 0, file TEXT DEFAULT '', later REAL DEFAULT 0, UNIQUE(pod, guid));
CREATE INDEX IF NOT EXISTS episodes_date ON episodes(pod, date);
CREATE INDEX IF NOT EXISTS episodes_new ON episodes(date);
CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY, episode INT, time REAL, note TEXT DEFAULT '', added REAL);
CREATE TABLE IF NOT EXISTS lampa(ref TEXT PRIMARY KEY, card TEXT, own INT DEFAULT 0, book INT DEFAULT 0, hidden INT DEFAULT 0,
 position REAL DEFAULT 0, duration REAL DEFAULT 0, last REAL DEFAULT 0);
"""


class Row(sqlite3.Row):
    """Строка базы с доступом через точку: row.title."""

    def __getattr__(self, name):
        try:
            return self[name]
        except IndexError:
            raise AttributeError(name) from None

    def get(self, name, default=None):
        return self[name] if name in self.keys() else default


class DB:
    def __init__(self, path=None):
        self.path = path or os.path.join(DATA, "mediaris.db")
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        fresh = not os.path.exists(self.path)
        self.con = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        if fresh:
            os.chmod(self.path, 0o600)  # внутри адреса подписок с паролями
        self.con.row_factory = Row
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "temp_store=MEMORY", "mmap_size=268435456"):
            self.con.execute("PRAGMA " + pragma)
        self.con.executescript(SCHEMA)
        self._grow()

    def _grow(self):
        """Добавляет новые столбцы в базу прежних версий."""
        have = {r[1] for r in self.con.execute("PRAGMA table_info(channels)")}
        try:
            for name in ("logo_list", "logo_epg", "logo_web", "logo_own"):
                if name not in have:
                    self.con.execute(f"ALTER TABLE channels ADD COLUMN {name} TEXT DEFAULT ''")
            if "logo_list" not in have:
                self.con.execute("UPDATE channels SET logo_list=coalesce(logo,'')")
                self.con.execute("UPDATE sources SET updated=0")  # каналы перечитаются, и логотипы найдутся
            if "arc" not in have:  # архив, найденный программой: глубина в днях
                self.con.execute("ALTER TABLE channels ADD COLUMN arc INT DEFAULT 0")
            have = {r[1] for r in self.con.execute("PRAGMA table_info(pods)")}
            for name, kind in (("voice", "TEXT DEFAULT ''"), ("year", "INT DEFAULT 0")):  # чтец и год: у аудиокниг
                if name not in have:
                    self.con.execute(f"ALTER TABLE pods ADD COLUMN {name} {kind}")
            have = {r[1] for r in self.con.execute("PRAGMA table_info(timers)")}
            for name, kind in (("repeat", "TEXT DEFAULT ''"), ("pid", "INT DEFAULT 0")):
                if name not in have:
                    self.con.execute(f"ALTER TABLE timers ADD COLUMN {name} {kind}")
        except sqlite3.OperationalError as error:  # второй процесс успел раньше
            if "duplicate column" not in str(error):
                raise

    def join_logos(self):
        """logo - адреса по очереди: свой, из списка, из программы, из каталога. Не открылся один - берём следующий."""
        self.run("""UPDATE channels SET logo=trim(logo_own || char(10) || logo_list || char(10) || logo_epg || char(10)
            || logo_web, char(10)) WHERE logo IS NOT trim(logo_own || char(10) || logo_list || char(10) || logo_epg
            || char(10) || logo_web, char(10))""")

    def all(self, sql, *args):
        return self.con.execute(sql, args).fetchall()

    def one(self, sql, *args):
        return self.con.execute(sql, args).fetchone()

    def value(self, sql, *args):
        row = self.con.execute(sql, args).fetchone()
        return row[0] if row else None

    def run(self, sql, *args):
        return self.con.execute(sql, args)

    def insert(self, table, **fields):
        names = ",".join(fields)
        marks = ",".join("?" * len(fields))
        return self.con.execute(f"INSERT INTO {table}({names}) VALUES({marks})", tuple(fields.values())).lastrowid

    # ---- музыка -------------------------------------------------------------
    def albums(self, order="artist", search="", artist=None, genre=None):
        by = {"artist": "aa COLLATE NOCASE, year, album", "title": "album COLLATE NOCASE", "year": "year DESC, album",
              "added": "added DESC", "plays": "plays DESC, album", "random": "random()"}[order]
        where, args = ["album != ''"], []
        for word in fold(search).split():
            where.append("search LIKE ?")
            args.append(f"%{word}%")
        if artist is not None:
            where.append("(albumartist = ? OR artist = ?)")
            args += [artist, artist]
        if genre is not None:
            where.append("genre = ?")
            args.append(genre)
        return self.all(f"""SELECT album, albumartist aa, max(year) year, max(cover) cover, count(*) n,
            sum(duration) duration, max(added) added, sum(plays) plays, max(genre) genre, max(rate) rate,
            max(bits) bits, max(codec) codec FROM tracks WHERE {' AND '.join(where)}
            GROUP BY albumartist, album ORDER BY {by}""", *args)

    def album(self, artist, album):
        return self.all("SELECT * FROM tracks WHERE albumartist=? AND album=? ORDER BY disc, track, title",
                        artist, album)

    def artists(self, search=""):
        return self.all("""SELECT albumartist name, count(DISTINCT album) albums, count(*) n, max(cover) cover,
            sum(plays) plays FROM tracks WHERE albumartist != '' AND search LIKE ? GROUP BY albumartist
            ORDER BY albumartist COLLATE NOCASE""", f"%{fold(search)}%")

    def genres(self):
        return self.all("""SELECT genre name, count(*) n, max(cover) cover FROM tracks WHERE genre != ''
            GROUP BY genre ORDER BY n DESC""")

    def find_tracks(self, search="", order="search", limit=-1, where="1"):
        words = fold(search).split()
        cond = " AND ".join(["search LIKE ?"] * len(words)) or "1"
        return self.all(f"SELECT * FROM tracks WHERE {cond} AND {where} ORDER BY {order} LIMIT {limit}",
                        *[f"%{w}%" for w in words])

    def track(self, path):
        return self.one("SELECT * FROM tracks WHERE path=?", path)

    def video(self, path):
        return self.one("SELECT * FROM videos WHERE path=?", path)

    def playlist(self, ident):
        return self.all("""SELECT t.*, p.pos, p.path AS ppath FROM playlist_items p LEFT JOIN tracks t ON t.path=p.path
            WHERE p.playlist=? ORDER BY p.pos""", ident)

    def playlist_set(self, ident, paths):
        with self.con:
            self.con.execute("BEGIN")
            self.con.execute("DELETE FROM playlist_items WHERE playlist=?", (ident,))
            self.con.executemany("INSERT INTO playlist_items VALUES(?,?,?)",
                                 [(ident, i, p) for i, p in enumerate(paths)])

    def playlist_add(self, ident, paths):
        have = [r[0] for r in self.all("SELECT path FROM playlist_items WHERE playlist=? ORDER BY pos", ident)]
        self.playlist_set(ident, have + list(paths))

    # ---- телевидение --------------------------------------------------------
    def channels(self, kind="live", group="", search="", limit=-1, archive=False):
        where, args = ["kind=?"], [kind]
        if archive:
            where.append("catchup!=''")
        order = "source, num"
        if group == "*fav":
            where.append("fav > 0")
            order = "fav, num"
        elif group == "*last":
            where.append("last > 0")
            order = "last DESC"
        elif group:
            where.append("grp=?")
            args.append(group)
        for word in fold(search).split():
            where.append("search LIKE ?")
            args.append(f"%{word}%")
        return self.all(f"SELECT * FROM channels WHERE {' AND '.join(where)} ORDER BY {order} LIMIT {limit}", *args)

    def groups(self, kind="live"):
        return self.all("""SELECT grp name, count(*) n FROM channels WHERE kind=? GROUP BY grp
            ORDER BY min(source), min(num)""", kind)

    def channel(self, ident):
        return self.one("SELECT * FROM channels WHERE id=?", ident)

    def now_all(self, stamp=None):
        """Что идёт сейчас, одним запросом для всех каналов: {ключ программы: передача}."""
        stamp = stamp or time.time()
        return {r.ch: r for r in self.all("SELECT * FROM epg WHERE start<=? AND stop>? AND start>?",
                                          stamp, stamp, stamp - 86400)}

    def programme(self, ch, start, stop):
        if not ch:
            return []
        return self.all("SELECT * FROM epg WHERE ch=? AND start<? AND stop>? AND start>? ORDER BY start",
                        ch, stop, start, start - 86400)

    def toggle_fav(self, table, column, ident):
        now = self.value(f"SELECT fav FROM {table} WHERE {column}=?", ident)
        new = 0 if now else (self.value(f"SELECT max(fav) FROM {table}") or 0) + 1
        self.run(f"UPDATE {table} SET fav=? WHERE {column}=?", new, ident)
        return bool(new)

    # ---- история ------------------------------------------------------------
    def forget(self, what):
        """Стирает историю раздела главной. Сами файлы, любимое и счётчики для подборок остаются."""
        for sql in {
            "going": ("UPDATE videos SET position=0 WHERE position>0", "UPDATE videos SET last=0 WHERE watched=1", "DELETE FROM resume",
                      "DELETE FROM remote", "UPDATE lampa SET position=0 WHERE position>0",
                      "UPDATE channels SET position=0 WHERE position>0"),
            "podcasts": ("UPDATE episodes SET position=0 WHERE position>0 AND kind!='book'",),
            "books": ("UPDATE episodes SET position=0, done=0, last=0 WHERE kind='book'",),
            "recent": ("UPDATE tracks SET last=0 WHERE last>0",),
            "air": ("UPDATE channels SET last=0 WHERE last>0 AND kind='live'",),
            "radio": ("UPDATE stations SET last=0, plays=0",),
            "week": ("DELETE FROM history",)}[what]:
            self.run(sql)

    def listened(self, kind, ref, title, extra, seconds, ts=None):
        self.insert("history", ts=ts or time.time(), kind=kind, ref=str(ref), title=title or "",
                    extra=extra or "", seconds=seconds)
