"""Картинки: загрузка в потоках, память, диск, цвета обложки."""
import colorsys
import io
import os
import sys
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Gdk, GLib

from . import net
from .base import cache_path, key


AGENT = "Mozilla/5.0 (X11; Linux x86_64) Mediaris/1.1"

ROOM = 128 << 20


class Images:
    def __init__(self):
        self.pool = ThreadPoolExecutor(6, "images")
        self.memory, self.waiting = OrderedDict(), {}
        self.colors, self.weight, self.tones = {}, 0, {}

    def get(self, uri, ready):
        """Готовая текстура сразу или None; ready(texture) вызовется позже."""
        if not uri:
            return None
        if uri in self.memory:
            self.memory.move_to_end(uri)
            return self.memory[uri] or None
        if uri in self.waiting:
            self.waiting[uri].append(ready)
        else:
            self.waiting[uri] = [ready]
            self.pool.submit(self._work, uri)
        return None

    @staticmethod
    def local(uri):
        """Файл с этой картинкой, если она уже на диске."""
        path = cache_path("logos", key(uri)) if "://" in uri or "\n" in uri else uri
        try:
            return path if os.path.getsize(path) > 0 else ""
        except OSError:
            return ""

    def _work(self, uri):
        texture = None
        try:
            path = uri
            if uri.startswith("frame|"):  # кадр из видео на сетевой папке или простом сервере
                path = cache_path("frames", key(uri) + ".jpg")
                if not os.path.exists(path):
                    from .scan import grab
                    path = grab(uri[6:], 90, path, 400, 12) or grab(uri[6:], 5, path, 400, 12)
            elif uri.startswith(("http://", "https://")) or "\n" in uri:
                path = cache_path("logos", key(uri))
                try:
                    known = os.stat(path)
                    # неудачу помним недолго: сервер мог просто не ответить
                    stale = known.st_mtime < time.time() - (60 * 86400 if known.st_size else 6 * 3600)
                except OSError:
                    stale = True
                if stale:
                    path = self._download(uri, path)
            if path and os.path.getsize(path) > 0:
                texture = Gdk.Texture.new_from_filename(path)
                if path != uri or path.endswith(".png"):
                    self.tones[uri] = tone(texture)
        except (GLib.Error, OSError, ValueError):
            texture = None
        except Exception as error:
            print("image:", type(error).__name__, file=sys.stderr)
        GLib.idle_add(self._done, uri, texture, priority=GLib.PRIORITY_DEFAULT)

    @staticmethod
    def _decode(data, size=400):
        from PIL import Image
        head = data[:400].lstrip().lower()
        if head.startswith((b"<svg", b"<?xml", b"<!--")) or b"<svg" in head:
            from gi.repository import GdkPixbuf, Gio
            stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
            pixbuf = GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, 400, 400, True, None)
            ok, data = pixbuf.save_to_bufferv("png", [], [])
        picture = Image.open(io.BytesIO(data))
        picture.load()
        picture = picture.convert("RGBA")
        solid = picture.getchannel("A").getbbox()  # пустые поля вокруг знака срезаем: он станет крупнее
        if solid and solid[2] - solid[0] > 8 and solid[3] - solid[1] > 8:
            picture = picture.crop(solid)
        picture.thumbnail((size, size))
        return picture

    @classmethod
    def _download(cls, uri, path):
        for address in uri.split("\n"):
            try:
                if "://" in address:
                    data = net.fetch(address, AGENT, timeout=12, limit=12 << 20)
                else:
                    with open(address, "rb") as f:
                        data = f.read()
                cls._decode(data, 1280 if address.endswith("#big") else 400).save(path + ".part", "PNG")
                os.replace(path + ".part", path)
                return path
            except Exception:
                continue
        open(path, "wb").close()
        return ""

    def _done(self, uri, texture):
        self.memory[uri] = texture or False
        self.weight += self._bytes(texture)
        while self.weight > ROOM and len(self.memory) > 40:  # считаем мегабайты, а не картинки: большие постеры весят по 3 МБ
            self.weight -= self._bytes(self.memory.popitem(last=False)[1])
        for ready in self.waiting.pop(uri, []):
            if texture:
                ready(texture)

    @staticmethod
    def _bytes(texture):
        return texture.get_width() * texture.get_height() * 4 if texture else 0

    def palette(self, uri, ready):
        """Три ярких цвета картинки для фона."""
        if not uri:
            return ready(None)
        if uri in self.colors:
            return ready(self.colors[uri])

        def work():
            path = cache_path("frames", key(uri) + ".jpg") if uri.startswith("frame|") else \
                cache_path("logos", key(uri)) if uri.startswith("http") or "\n" in uri else uri
            colors = pick_colors(path)
            GLib.idle_add(finish, colors, priority=GLib.PRIORITY_DEFAULT)

        def finish(colors):
            self.colors[uri] = colors
            ready(colors)
        self.pool.submit(work)


def tone(texture):
    """Насколько логотип теряется на белом и на тёмном: (доля, доля). По ней выбирается подложка."""
    import numpy
    loader = Gdk.TextureDownloader.new(texture)
    loader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = loader.download_bytes()
    dots = numpy.frombuffer(data.get_data(), numpy.uint8).reshape(texture.get_height(), stride)[::3, :texture.get_width() * 4].reshape(-1, 4)[::3]
    solid = dots[dots[:, 3] > 120]
    if len(solid) < 20 or len(solid) > len(dots) * .97:  # пустой или со своим фоном
        return None
    light = (solid[:, :3] / 255.0) ** 2.2 @ (.2126, .7152, .0722)
    return float((light > .42).mean()), float((light < .13).mean())


def pick_colors(path):
    from PIL import Image
    try:
        picture = Image.open(path).convert("RGB")
        picture.thumbnail((96, 96))
        small = picture.quantize(10)
        table, total = small.getpalette(), picture.width * picture.height
        found = []
        for count, index in small.getcolors():
            r, g, b = (c / 255 for c in table[index * 3:index * 3 + 3])
            h, l, s = colorsys.rgb_to_hls(r, g, b)
            weight = (count / total) ** .5 * (.15 + s) * (1 - abs(l - .5) * 1.3)
            found.append((weight, h, l, s))
        found.sort(reverse=True)
        chosen = []
        for _w, h, l, s in found:
            if all(min(abs(h - o[0]), 1 - abs(h - o[0])) > .06 or abs(l - o[1]) > .25 for o in chosen):
                chosen.append((h, l, s))
            if len(chosen) == 3:
                break
        while len(chosen) < 3:
            h, l, s = chosen[0]
            chosen.append(((h + .08 * len(chosen)) % 1, l, s))
        return [colorsys.hls_to_rgb(h, max(.38, min(.62, l)), min(.9, s * 1.15)) for h, l, s in chosen]
    except Exception:
        return None
