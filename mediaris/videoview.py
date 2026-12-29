"""Картинка libmpv прямо в окне GTK: без копирования кадров через процессор."""
import ctypes

from gi.repository import Gdk, GLib, Gtk

from .art import thrift

from .engine import mpv

_egl = None


def _address(_ctx, name):
    global _egl
    if _egl is None:
        _egl = ctypes.CDLL("libEGL.so.1")
        _egl.eglGetProcAddress.restype = ctypes.c_void_p
        _egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]
    return _egl.eglGetProcAddress(name) or 0


_proc = mpv.MpvGlGetProcAddressFn(_address)


def _native(display):
    """Указатель на дисплей Wayland или X11: нужен для аппаратного декодера."""
    kind = type(display).__name__
    try:
        lib = ctypes.CDLL("libgtk-4.so.1")
        name, key = (("gdk_wayland_display_get_wl_display", "wl_display") if "Wayland" in kind
                     else ("gdk_x11_display_get_xdisplay", "x11_display"))
        call = getattr(lib, name)
        call.restype, call.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        return {key: ctypes.c_void_p(call(hash(display)))}
    except (OSError, AttributeError):
        return {}


class VideoView(Gtk.GLArea):
    __gtype_name__ = "MxVideoView"

    def __init__(self, player):
        super().__init__(hexpand=True, vexpand=True, auto_render=False, has_depth_buffer=False)
        self.set_allowed_apis(Gdk.GLAPI.GL | Gdk.GLAPI.GLES)
        self.mpv, self.context, self.problem, self.renderer = player, None, "", ""
        self.soft = False
        self._binding = None
        self._queued = False
        self.connect("realize", self._realize)
        self.connect("unrealize", lambda *_a: self.release())
        self.connect("render", self._render)

    def _realize(self, _area):
        self.make_current()
        if self.get_error():
            self.problem = self.get_error().message
            return
        try:
            self.context = mpv.MpvRenderContext(self.mpv, "opengl", opengl_init_params={
                "get_proc_address": _proc}, **_native(self.get_display()))
        except Exception as error:
            self.problem = str(error)
            return
        address = _address(None, b"glGetIntegerv")
        self._binding = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))(address)
        self.renderer = self._name()
        if any(w in self.renderer.lower() for w in ("llvmpipe", "softpipe", "swrast", "software")):
            self.soft = True
            thrift(soft=True)
            self.mpv["gpu-dumb-mode"] = "yes"  # без видеокарты: простое масштабирование, иначе медленно и бывают чёрные кадры
        self.context.update_cb = self._update

    @staticmethod
    def _name():
        try:
            call = ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_uint)(_address(None, b"glGetString"))
            return (call(0x1F01) or b"").decode("utf-8", "replace")
        except (ValueError, TypeError):
            return ""

    def _update(self):  # поток libmpv: здесь только просим GTK о кадре
        if not self._queued:
            self._queued = True
            GLib.idle_add(self._ask, priority=GLib.PRIORITY_HIGH)

    def _ask(self):
        self._queued = False
        if self.context:
            self.make_current()
            if self.context.update() and self.get_mapped():
                self.queue_render()
        return False

    def _render(self, _area, _gl):
        if not self.context:
            return False
        target = ctypes.c_int()
        self._binding(0x8CA6, ctypes.byref(target))  # GL_DRAW_FRAMEBUFFER_BINDING
        scale = self.get_scale_factor()
        self.context.render(flip_y=True, block_for_target_time=False, opengl_fbo={
            "w": self.get_width() * scale, "h": self.get_height() * scale, "fbo": target.value})
        return True

    def release(self):
        if self.context:
            # python-mpv при замене обработчика сразу освобождает прежний, а поток libmpv может как раз его вызывать:
            # программа падала при листании трейлеров. Держим прежний, пока движок не отпустит картинку совсем
            context, self.context = self.context, None
            keep = getattr(context, "_update_fn_wrapper", None)
            self.make_current()
            context.update_cb = None
            context.free()
            del keep
