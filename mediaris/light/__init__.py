"""Движок заставок: сцены рисует видеокарта, всё движение берётся из музыки. О GTK здесь ничего не знают."""
import ctypes
import math
import os
import random

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
BANDS, ROWS = 48, 128
I, U, F, P = ctypes.c_int, ctypes.c_uint, ctypes.c_float, ctypes.c_void_p
CALLS = {
    "GetString": (ctypes.c_char_p, U), "GetError": (U,), "GetIntegerv": (None, U, P), "CreateShader": (U, U), "ShaderSource": (None, U, I, P, P), "CompileShader": (None, U),
    "GetShaderiv": (None, U, U, P), "GetShaderInfoLog": (None, U, I, P, P), "CreateProgram": (U,), "AttachShader": (None, U, U), "LinkProgram": (None, U), "GetProgramiv": (None, U, U, P),
    "GetProgramInfoLog": (None, U, I, P, P), "DeleteShader": (None, U), "DeleteProgram": (None, U), "UseProgram": (None, U), "GetUniformLocation": (I, U, ctypes.c_char_p),
    "Uniform1i": (None, I, I), "Uniform1f": (None, I, F), "Uniform2f": (None, I, F, F), "Uniform3f": (None, I, F, F, F), "Uniform4fv": (None, I, I, P), "GenTextures": (None, I, P), "DeleteTextures": (None, I, P),
    "BindTexture": (None, U, U), "ActiveTexture": (None, U), "TexParameteri": (None, U, U, I), "TexImage2D": (None, U, I, I, I, I, I, U, U, P), "TexSubImage2D": (None, U, I, I, I, I, I, U, U, P), "PixelStorei": (None, U, I),
    "GenFramebuffers": (None, I, P), "DeleteFramebuffers": (None, I, P), "BindFramebuffer": (None, U, U), "FramebufferTexture2D": (None, U, U, U, U, I), "CheckFramebufferStatus": (U, U),
    "GenRenderbuffers": (None, I, P), "DeleteRenderbuffers": (None, I, P), "BindRenderbuffer": (None, U, U), "RenderbufferStorage": (None, U, U, I, I), "FramebufferRenderbuffer": (None, U, U, U, U),
    "GenVertexArrays": (None, I, P), "DeleteVertexArrays": (None, I, P), "BindVertexArray": (None, U), "DrawArrays": (None, U, I, I), "Viewport": (None, I, I, I, I), "ClearColor": (None, F, F, F, F), "Clear": (None, U),
    "Enable": (None, U), "Disable": (None, U), "BlendFunc": (None, U, U), "DepthFunc": (None, U), "DepthMask": (None, ctypes.c_ubyte), "Finish": (None,), "ReadPixels": (None, I, I, I, I, U, U, P)}
TEX, RGBA, RGBA8, RGBA16F, HALF, BYTE, FBO = 0x0DE1, 0x1908, 0x8058, 0x881A, 0x140B, 0x1401, 0x8D40
SCENES = ("fluid", "glass", "field", "silk", "orb", "galaxy", "tunnel", "kaleido", "lava")
# свои цвета сцены, когда у песни нет обложки
TONES = {"fluid": ("#ff3d6e", "#4a5cff", "#ffa23d"), "glass": ("#3a5bff", "#ff3f8e", "#ff9a4d"), "field": ("#2f5bff", "#b13dff", "#ff8a5c"), "silk": ("#ff3d81", "#7a5cff", "#22c7ff"), "galaxy": ("#5b8cff", "#c04dff", "#ff9a5c"), "orb": ("#ff5a36", "#b02cff", "#2fb5ff"),
         "tunnel": ("#00b7ff", "#8a3dff", "#ff3d9a"), "kaleido": ("#ff4d6d", "#ffb02e", "#35c8ff"), "lava": ("#ff6a2b", "#e0218a", "#ffd24d")}


class Broken(Exception):
    """Видеокарта или драйвер не справились: заставка честно закроется, а не покажет мусор."""


class Ear:
    """Слушает спектр и достаёт из него то, что видно глазом: бас, середину, верх, удары."""

    def __init__(self, seed=None):
        self.level = np.zeros(BANDS, np.float32)
        self.rows = np.zeros((ROWS, BANDS), np.uint8)
        self.head, self.part, self.fresh = 0, 0.0, ROWS
        self.bass = self.mid = self.high = self.loud = self.beat = self.turn = self.goal = 0.0
        self.time, self.slow, self.soft, self.rest, self.top = 0.0, 0.0, 0.0, 0.0, .45
        self.luck = random.Random(seed)
        self.hits = np.zeros((16, 4), np.float32)
        self.hits[:, 2] = 99
        self.next = 0

    def hear(self, goal, dt, power=1.0):
        """goal - 48 полос 0..1, dt - секунды с прошлого кадра."""
        dt = min(max(dt, 0), .1)
        k = dt * 60
        # тихая и громкая запись должны двигать картинку одинаково: запоминаем недавнюю громкость
        peak = float(np.percentile(goal, 92))
        self.top = max(.28, self.top + (peak - self.top) * (.10 if peak > self.top else .0022) * k)
        want = np.clip(goal / self.top * .80 * power, 0, 1)
        rise = np.where(want > self.level, 1 - .50 ** k, 1 - .88 ** k)
        self.level += (want - self.level) * rise
        low = float(want[:7].mean())
        for name, now, fall in (("bass", float(self.level[:8].mean()), .9), ("mid", float(self.level[12:30].mean()), .9), ("high", float(self.level[32:].mean()), .88), ("loud", float(self.level.mean()), .95)):
            old = getattr(self, name)
            setattr(self, name, old + (now - old) * (1 - (.55 if now > old else fall) ** k))
        # удар: низ или середина резко выросли над своим средним
        self.rest -= dt
        snare = float(want[18:40].mean())
        jump = max(low - self.slow, (snare - self.soft) * 1.15)
        self.slow += (low - self.slow) * (1 - .93 ** k)
        self.soft += (snare - self.soft) * (1 - .93 ** k)
        self.beat *= math.exp(-dt * 5.2)
        if jump > .075 and max(low, snare) > .28 and self.rest <= 0:
            self.strike(min(1, .45 + jump * 2.6))
        if self.hits[0, 2] > 1.3 and self.loud > .16:  # ровная громкая музыка без ударов: события всё равно идут, но без вспышки
            self.strike(0)
        self.turn += (self.goal - self.turn) * (1 - .93 ** k)
        self.time += dt * (.42 + 1.05 * self.loud + .75 * self.bass + .5 * self.beat)
        self.hits[:, 2] += dt
        self.part += dt * 30
        while self.part >= 1:
            self.part -= 1
            self.head = (self.head + 1) % ROWS
            self.rows[self.head] = (self.level * 255).astype(np.uint8)
            self.fresh = min(ROWS, self.fresh + 1)
        self.rows[self.head] = (self.level * 255).astype(np.uint8)

    def strike(self, force):
        self.rest, self.beat, self.goal = .36, max(self.beat, force), self.goal + 1
        self.hits[:] = np.roll(self.hits, 1, 0)
        spread = self.luck.uniform
        self.hits[0] = (spread(-.62, .62), spread(.03, .31), 0, self.luck.random() * 50)


class Light:
    """Рисует сцену в нужный буфер. Вызывать только при текущем контексте OpenGL."""

    def __init__(self, address, es):
        self.gl = {}
        for name, (back, *args) in CALLS.items():
            at = address(b"gl" + name.encode())
            if not at:
                raise Broken("gl" + name)
            self.gl[name] = ctypes.CFUNCTYPE(back, *args)(at)
        self.es, self.programs, self.where, self.size, self.layers = es, {}, {}, None, {}
        self.renderer = (self.gl["GetString"](0x1F01) or b"").decode("utf-8", "replace")
        with open(os.path.join(HERE, "common.glsl"), encoding="utf-8") as f:
            self.common = ("#version 300 es\n" if es else "#version 330 core\n") + f.read()
        self.vao = self._make("GenVertexArrays")
        self.gl["BindVertexArray"](self.vao)
        self.spec = self._texture(0x8229, BANDS, ROWS, 0x1903, BYTE)  # R8
        self.gl["TexParameteri"](TEX, 0x2803, 0x2901)  # по времени - по кругу
        self.deep = self._kind()
        self.now = 0
        self.scene, self.old, self.mixin, self.args = None, False, 1.0, None
        self.first = True

    # ---- мелочи ------------------------------------------------------------------------------
    def _make(self, call):
        one = U()
        self.gl[call](1, ctypes.byref(one))
        return one.value

    def _free(self, call, name):
        self.gl[call](1, ctypes.byref(U(name)))

    def _texture(self, inner, w, h, form, kind, near=False):
        t = self._make("GenTextures")
        gl = self.gl
        gl["BindTexture"](TEX, t)
        for key, value in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
            gl["TexParameteri"](TEX, key, value)
        gl["TexImage2D"](TEX, 0, inner, w, h, 0, form, kind, None)
        return t

    def _kind(self):
        """Умеет ли видеокарта рисовать в точные цвета. Нет - хватит и обычных."""
        gl = self.gl
        t, f = self._texture(RGBA16F, 8, 8, RGBA, HALF), self._make("GenFramebuffers")
        gl["BindFramebuffer"](FBO, f)
        gl["FramebufferTexture2D"](FBO, 0x8CE0, TEX, t, 0)
        fine = gl["CheckFramebufferStatus"](FBO) == 0x8CD5
        gl["BindFramebuffer"](FBO, 0)
        self._free("DeleteFramebuffers", f)
        self._free("DeleteTextures", t)
        return fine

    def _layer(self, name, w, h, depth=False):
        gl = self.gl
        t = self._texture(RGBA16F if self.deep else RGBA8, w, h, RGBA, HALF if self.deep else BYTE)
        f = self._make("GenFramebuffers")
        gl["BindFramebuffer"](FBO, f)
        gl["FramebufferTexture2D"](FBO, 0x8CE0, TEX, t, 0)
        d = 0
        if depth:
            d = self._make("GenRenderbuffers")
            gl["BindRenderbuffer"](0x8D41, d)
            gl["RenderbufferStorage"](0x8D41, 0x81A5, w, h)  # DEPTH_COMPONENT16
            gl["FramebufferRenderbuffer"](FBO, 0x8D00, 0x8D41, d)
        if gl["CheckFramebufferStatus"](FBO) != 0x8CD5:
            raise Broken("framebuffer")
        gl["ClearColor"](0, 0, 0, 1)
        gl["Clear"](0x4000)
        self.layers[name] = (f, t, d, w, h)

    def _program(self, vert, frag):
        key = (vert, frag)
        if key in self.programs:
            return self.programs[key]
        gl, made = self.gl, []
        for kind, name in ((0x8B31, vert + ".vert"), (0x8B30, frag + ".frag")):
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                text = (self.common + f.read()).encode()
            s = gl["CreateShader"](kind)
            line = ctypes.c_char_p(text)
            gl["ShaderSource"](s, 1, ctypes.byref(line), None)
            gl["CompileShader"](s)
            self._check(s, 0x8B81, "Shader", name)
            made.append(s)
        p = gl["CreateProgram"]()
        for s in made:
            gl["AttachShader"](p, s)
        gl["LinkProgram"](p)
        self._check(p, 0x8B82, "Program", vert + "+" + frag)
        for s in made:
            gl["DeleteShader"](s)
        self.programs[key] = p
        return p

    def _check(self, thing, what, kind, name):
        good = I()
        self.gl[f"Get{kind}iv"](thing, what, ctypes.byref(good))
        if not good.value:
            text = ctypes.create_string_buffer(3000)
            self.gl[f"Get{kind}InfoLog"](thing, 3000, None, text)
            raise Broken(f"{name}: {text.value.decode('utf-8', 'replace')}")

    def _use(self, vert, frag, size, ear, dt, tones, **more):
        gl, p = self.gl, self._program(vert, frag)
        gl["UseProgram"](p)
        self.p, unit = p, 2

        def at(name):
            key = (p, name)
            if key not in self.where:
                self.where[key] = gl["GetUniformLocation"](p, name.encode())
            return self.where[key]
        gl["Uniform2f"](at("uR"), *size)
        for name, value in (("uT", ear.time), ("uDt", dt), ("uBass", ear.bass), ("uMid", ear.mid), ("uHigh", ear.high), ("uLoud", ear.loud), ("uBeat", ear.beat), ("uTurn", ear.turn), ("uHead", ear.head + min(1, ear.part) - 1)):
            gl["Uniform1f"](at(name), value)
        for name, c in zip(("uC1", "uC2", "uC3"), tones):
            gl["Uniform3f"](at(name), *c)
        gl["Uniform4fv"](at("uHit"), 16, ear.hits.ctypes.data_as(P))
        gl["Uniform1i"](at("uSpec"), 0)
        gl["Uniform1i"](at("uPrev"), 1)
        for name, value in more.items():
            if isinstance(value, tuple) and value[0] == "layer":
                gl["ActiveTexture"](0x84C0 + unit)
                gl["BindTexture"](TEX, value[1])
                gl["Uniform1i"](at(name), unit)
                unit += 1
            elif isinstance(value, tuple):
                gl["Uniform2f"](at(name), *value)
            else:
                gl["Uniform1f"](at(name), value)

    def _to(self, name):
        f, _t, _d, w, h = self.layers[name]
        self.gl["BindFramebuffer"](FBO, f)
        self.gl["Viewport"](0, 0, w, h)
        return w, h

    def _seen(self, name):
        return ("layer", self.layers[name][1])

    def _quad(self):
        self.gl["DrawArrays"](4, 0, 3)

    # ---- кадр --------------------------------------------------------------------------------
    def resize(self, w, h):
        """Размер, в котором считается сцена. При смене размера всё создаётся заново."""
        if self.size == (w, h):
            return
        self._drop()
        self.size = w, h
        for name in ("a", "b", "mix"):
            self._layer(name, w, h, name == "mix")
        for name, part in (("g1", 3), ("g1x", 3), ("g2", 10), ("g2x", 10)):
            self._layer(name, max(8, w // part), max(8, h // part))
        self.old, self.mixin, self.args = False, 1.0, None

    def change(self, scene):
        """Новая сцена проявляется поверх последнего кадра прежней."""
        if scene == self.scene:
            return
        if self.scene and self.size:
            if self.args:
                for name in ("old", "spare"):
                    if name not in self.layers:
                        self._layer(name, *self.size)
                self.gl["BindVertexArray"](self.vao)
                self._to("spare")
                self._use("full", "bake", *self.args, uLayer=self._seen("mix"), uGlow=self._seen("g1"), uGlow2=self._seen("g2"), uGlowing=self._glowing(), uOld=self._seen("old"), uMixin=float(self.mixin if self.old else 1))
                self._quad()
                self.layers["old"], self.layers["spare"] = self.layers["spare"], self.layers["old"]
                self.old, self.mixin = True, 0.0
        self.scene = scene
        for name in ("a", "b"):
            if name in self.layers:
                self._to(name)
                self.gl["ClearColor"](0, 0, 0, 1)
                self.gl["Clear"](0x4000)

    def draw(self, fbo, w, h, ear, dt, tones, show=1.0):
        gl, size = self.gl, self.size
        gl["BindVertexArray"](self.vao)
        gl["Disable"](0x0BE2)
        gl["Disable"](0x0B71)
        gl["Disable"](0x0C11)
        gl["ActiveTexture"](0x84C0)
        gl["BindTexture"](TEX, self.spec)
        gl["PixelStorei"](0x0CF5, 1)
        rows = np.ascontiguousarray(ear.rows)
        gl["TexSubImage2D"](TEX, 0, 0, 0, BANDS, ROWS, 0x1903, BYTE, rows.ctypes.data_as(P))
        past, now = ("a", "b") if self.now else ("b", "a")
        gl["ActiveTexture"](0x84C1)
        gl["BindTexture"](TEX, self.layers[past][1])
        args = self.args = size, ear, dt, tones
        if self.scene == "fluid" and not self.deep:  # течению нужны точные числа; старой видеокарте показываем стекло
            self.scene = "glass"
        getattr(self, "_" + self.scene, self._plain)(args, now)
        self.now ^= 1
        # свечение: два размытия, узкое и широкое
        for goal, other, source, cut in (("g1", "g1x", "mix", .55), ("g2", "g2x", "g1", 0.0)):
            gw, gh = self.layers[goal][3:]
            self._to(other)
            self._use("full", "soft", *args, uLayer=self._seen(source), uStep=(1 / gw, 0.0), uCut=cut)
            self._quad()
            self._to(goal)
            self._use("full", "soft", *args, uLayer=self._seen(other), uStep=(0.0, 1 / gh), uCut=0.0)
            self._quad()
        if self.old:
            self.mixin = min(1, self.mixin + dt / 1.8)
        gl["BindFramebuffer"](FBO, fbo)
        gl["Viewport"](0, 0, w, h)
        self._use("full", "final", *args, uLayer=self._seen("mix"), uGlow=self._seen("g1"), uGlow2=self._seen("g2"), uOld=self._seen("old" if self.old else "mix"),
                  uMixin=float(self.mixin), uShow=float(show), uGlowing=self._glowing())
        self._quad()
        if self.old and self.mixin >= 1:
            self.old = False
        gl["UseProgram"](0)
        gl["ActiveTexture"](0x84C0)
        gl["BindVertexArray"](0)

    def _glowing(self):
        return .75 if self.scene in ("glass", "lava", "fluid") else 1.0

    def _plain(self, args, _now):
        self._to("mix")
        self._use("full", self.scene, *args)
        self._quad()

    def _add(self, on):
        self.gl["Enable" if on else "Disable"](0x0BE2)
        self.gl["BlendFunc"](1, 1)

    def _points(self):
        if not self.es:
            self.gl["Enable"](0x8642)  # размер точки задаёт шейдер

    def _kaleido(self, args, now):
        self._to(now)
        self._use("full", "kaleido", *args)
        self._quad()
        self._copy(args, now, 2.0)

    def _copy(self, args, now, kind):
        self._to("mix")
        self._use("full", "sky", *args, uLayer=self._seen(now), uKind=kind)
        self._quad()

    def _galaxy(self, args, now):
        self._to(now)
        self._use("full", "night", *args, uKeep=.35)
        self._quad()
        self._points()
        self._add(True)
        count = 26000
        self._use("galaxy", "dot", *args, uCount=float(count))
        self.gl["DrawArrays"](0, 0, count)
        self._add(False)
        self._copy(args, now, 0.0)

    def _fluid(self, args, now):
        """Настоящее течение: скорость и давление считаются на мелкой сетке, краска - в полной чёткости."""
        size, _ear, dt, _tones = args
        if "v" not in self.layers:
            tall = 120
            for name in ("v", "v2", "p", "p2", "d"):
                self._layer(name, max(2, round(size[0] / size[1] * tall)), tall)
        cell = tuple(1 / n for n in self.layers["v"][3:])

        def run(goal, frag, **more):
            self._to(goal)
            self._use("full", frag, *args, uCell=cell, **more)
            self._quad()
        layers = self.layers
        run("v2", "flow", uVel=self._seen("v"))
        run("d", "div", uVel=self._seen("v2"))
        for _i in range(14):
            run("p2", "press", uVel=self._seen("p"), uDiv=self._seen("d"))
            layers["p"], layers["p2"] = layers["p2"], layers["p"]
        run("v", "grad", uVel=self._seen("v2"), uDiv=self._seen("p"))
        run(now, "dye", uVel=self._seen("v"))
        self._to("mix")
        self._use("full", "fluid", *args, uLayer=self._seen(now))
        self._quad()

    def _field(self, args, _now):
        self._to("mix")
        self.gl["ClearColor"](.002, .002, .006, 1)
        self.gl["Clear"](0x4000)
        self._points()
        self._add(True)
        side, deep = 230, 150
        self._use("field", "bokeh", *args, uSide=float(side), uDeep=float(deep))
        self.gl["DrawArrays"](0, 0, side * deep)
        self._add(False)

    def _silk(self, args, now):
        self._to(now)
        self._use("full", "night", *args, uKeep=.80)
        self._quad()
        self._add(True)
        lines, steps = 84, 150
        self._use("silk", "silk", *args, uLines=float(lines), uSteps=float(steps))
        self.gl["DrawArrays"](4, 0, lines * steps * 6)
        self._add(False)
        self._copy(args, now, 2.0)

    def _drop(self):
        for f, t, d, _w, _h in self.layers.values():
            self._free("DeleteFramebuffers", f)
            self._free("DeleteTextures", t)
            d and self._free("DeleteRenderbuffers", d)
        self.layers = {}

    def free(self):
        self._drop()
        for p in self.programs.values():
            self.gl["DeleteProgram"](p)
        self.programs = {}
        self._free("DeleteTextures", self.spec)
        self._free("DeleteVertexArrays", self.vao)


def linear(color):
    """Цвет обложки -> яркий цвет сцены: серое и тёмное на чёрном экране не видно."""
    import colorsys
    h, s, v = colorsys.rgb_to_hsv(*color)
    r, g, b = colorsys.hsv_to_rgb(h, min(1, max(s * 1.15, .55)), max(v, .92))
    return tuple(c ** 2.2 for c in (r, g, b))
