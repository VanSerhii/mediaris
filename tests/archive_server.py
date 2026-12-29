"""Сервер телевидения с архивом для проверок. Режимы: grow - список от начала передачи до «сейчас» без конца,
slide - короткое окно, которое идёт вместе со временем, vod - законченная запись (flussonic), none - архива нет, всегда эфир."""
import http.server, os, subprocess, threading, time, urllib.parse
SEG = 2


class Server:
    def __init__(self, top, origin):
        """origin - момент, с которого начинаются номера кусков (кратен SEG)."""
        self.trip = 0  # сколько ближайших запросов списка сорвать
        self.dir, self.origin, self.hits, self.lists, self.born = top + "/hls", origin, [], [], {}
        os.makedirs(self.dir, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25", "-f", "lavfi", "-i", "sine", "-t", "240", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "50", "-keyint_min", "50", "-sc_threshold", "0", "-c:a", "aac", "-f", "hls", "-hls_time", str(SEG),
                        "-hls_list_size", "0", "-hls_segment_filename", self.dir + "/%d.ts", self.dir + "/x.m3u8"], check=True)
        self.count = len([n for n in os.listdir(self.dir) if n.endswith(".ts")])
        me = self  # noqa

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                name, q = url.path.split("/")[-1], dict(urllib.parse.parse_qsl(url.query))
                mode = url.path.split("/")[1]
                if name.endswith(".ts"):
                    n = int(name[:-3])
                    me.hits.append(n)
                    data = open(f"{me.dir}/{n % me.count}.ts", "rb").read()
                elif name.startswith("index") and name.endswith(".m3u8"):
                    me.lists.append(self.path)
                    if me.trip:
                        me.trip -= 1
                        return self.send_error(503)
                    data = me.playlist(mode, name, q, self.path)
                    if data is None:
                        return self.send_error(404)
                    data = data.encode()
                else:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"

    def number(self, moment):
        return int((moment - self.origin) // SEG)

    def playlist(self, mode, name, q, key):
        now = self.number(time.time())
        first, last, end = now - 5, now, ""  # эфир
        if name != "index.m3u8":
            if mode != "vod":
                return None
            start, length = (int(x) for x in name[6:-5].split("-"))
            first, end = self.number(start), "#EXT-X-ENDLIST\n"
            last = min(now, first + length // SEG)
        elif "utc" in q and mode in ("grow", "slide"):
            first = self.number(int(q["utc"]))
            if mode == "slide":
                first += int((time.time() - self.born.setdefault(key, time.time())) // SEG)
                last = min(now, first + 5)
        return f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{SEG}\n#EXT-X-MEDIA-SEQUENCE:{first}\n" + "".join(
            f"#EXTINF:{SEG}.0,\n/{mode}/s/{n}.ts\n" for n in range(first, last)) + end
