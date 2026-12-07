"""V8 layer renderer (Kivy). One implementation for the Receiver screen and the Sender live preview.
Layers come from studio.normalize_scene(); text, ticker (3 modes) and box layers are independent:
each has its own timers, so pausing/hiding one never touches another."""
import colorsys, os, re
from kivy.animation import Animation
from kivy.clock import Clock
from kivy.graphics import Color, Rectangle, PushMatrix, PopMatrix, Translate, Rotate, Scale
from kivy.properties import NumericProperty
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.stencilview import StencilView
from kivy.utils import get_color_from_hex as H
import studio as S
from protocol import shape
import textreveal as TR


EMOJI_FONT = "Noto Emoji"            # a monochrome emoji font (download it from Google Fonts); Kivy cannot fall back by itself
EMOJI_RE = re.compile("([\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u200D\uFE0F]+)")


_TR = [None]
_TXT_N = [0]


def _text_renderer():
    """Java helper that draws text with Android's engine (colour emoji); False when not on Android."""
    if _TR[0] is None:
        try:
            from jnius import autoclass
            _TR[0] = autoclass("org.bleremote.TextRender")
        except Exception:
            _TR[0] = False
    return _TR[0]


def cache_dir():
    p = os.path.join(os.environ.get("ANDROID_PRIVATE") or os.path.expanduser("~"), "emoji_cache")
    os.makedirs(p, exist_ok=True)
    return p


class AnimBox(FloatLayout):
    """Container whose transform (translate px, scale, static rotation) can be animated."""
    tx = NumericProperty(0)
    ty = NumericProperty(0)
    sc = NumericProperty(1)

    def __init__(self, rotation=0.0, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            PushMatrix()
            self._tr = Translate(0, 0)
            self._rt = Rotate(angle=float(rotation), axis=(0, 0, 1), origin=(0, 0))
            self._sc = Scale(1, 1, 1, origin=(0, 0))
        with self.canvas.after:
            PopMatrix()
        self.bind(tx=self._u, ty=self._u, sc=self._u, pos=self._u, size=self._u)

    def _u(self, *a):
        c = self.center
        self._tr.xy = (self.tx, self.ty)
        self._rt.origin = c
        self._sc.origin = c
        self._sc.xyz = (self.sc, self.sc, 1)

    def set_bg(self, hex_color, alpha):
        rgb = list(H(hex_color))[:3]
        with self.canvas.before:
            Color(rgb[0], rgb[1], rgb[2], max(0.0, min(1.0, alpha)))
            r = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=lambda i, v: setattr(r, "pos", v), size=lambda i, v: setattr(r, "size", v))


class RT:
    """Runtime state of one layer."""
    def __init__(self, view, d):
        self.view, self.d = view, d
        self.box = None
        self.lbl = None
        self.st = None
        self.evs = []
        self.paused = bool(d.get("paused"))
        self.hidden = bool(d.get("hidden"))
        self.started = False
        self.seq_i = 0

    def sched(self, fn, dt, once=False):
        ev = (Clock.schedule_once if once else Clock.schedule_interval)(fn, dt)
        self.evs.append(ev)
        return ev

    def stop(self):
        for e in self.evs:
            e.cancel()
        self.evs = []
        if self.box is not None:
            Animation.cancel_all(self.box)
        if self.lbl is not None:
            Animation.cancel_all(self.lbl)

    @property
    def idle(self):
        return self.paused or self.hidden


class LayersView(FloatLayout):
    def __init__(self, font="", fonts=None, resolver=None, **kw):
        super().__init__(**kw)
        self.resolver = resolver          # layer dict -> local file path of an image layer (receiver cache); default: layer["path"]
        self.font = font
        self.fonts = fonts if fonts is not None else {}      # shared dict: fonts added later are seen
        self.rt = {}
        self._binds = []

    # ---------- lifecycle ----------
    def stop(self):
        for rt in self.rt.values():
            rt.stop()

    def set_layers(self, layers):
        self.stop()
        for fn in self._binds:
            self.unbind(height=fn)
        self._binds = []
        self.clear_widgets()
        self.rt = {}
        for d in layers:
            d = S.normalize_layer(d)
            rt = RT(self, d)
            self.rt[d["id"]] = rt
            self._build(rt)

    def control(self, lid, action):
        rt = self.rt.get(lid)
        if rt is None or action not in S.LAYER_ACTIONS:
            return False
        if action == "pause":
            rt.paused = True
        elif action == "resume":
            rt.paused = False
        elif action == "hide":
            rt.hidden = True
            rt.box.opacity = 0
        elif action == "show":
            rt.hidden = False
            self.play_in(rt, delay=False)
        elif action == "restart":
            rt.hidden = False
            rt.paused = False
            rt.started = False
            self.play_in(rt)
        return True

    def status(self):
        return {k: {"paused": r.paused, "hidden": r.hidden} for k, r in self.rt.items()}

    # ---------- building ----------
    def _font(self, d):
        path = self.fonts.get(d.get("font")) or self.font
        return {"font_name": path} if path else {}

    def _set_text(self, lbl, shaped):
        """Set label text; emoji runs are drawn with the emoji font when it is installed (markup font tag)."""
        ef = self.fonts.get(EMOJI_FONT)
        if ef and EMOJI_RE.search(shaped):
            from kivy.utils import escape_markup
            parts = EMOJI_RE.split(shaped)
            lbl.markup = True
            lbl.text = "".join(("[font=%s]%s[/font]" % (ef, p)) if i % 2 else escape_markup(p) for i, p in enumerate(parts))
        else:
            lbl.markup = False
            lbl.text = shaped

    def _auto_shrink(self, lbl):
        """Text never leaves its box: shrink the font until the text fits."""
        busy = [False]
        def fix(*a):
            if busy[0]: return
            w, h = lbl.size; tw, th = lbl.texture_size
            if w < 8 or h < 8 or not th: return
            if th > h * 1.01 or tw > w * 0.99:
                busy[0] = True
                try: lbl.font_size = max(6.0, lbl.font_size * min((h * 0.98) / th, (w * 0.96) / max(tw, 1)))
                finally: busy[0] = False
        lbl.bind(texture_size=fix)

    def _autocolor(self, rt, lbl):
        """Ignore the fixed colour and rotate through a rainbow instead; cancelled with the rest of the layer's timers."""
        st = {"h": 0.0}
        def step(dt):
            st["h"] = (st["h"] + dt * 0.05) % 1.0
            lbl.color = (*colorsys.hsv_to_rgb(st["h"], 0.85, 1.0), 1)
        rt.sched(step, 1 / 30.0)

    def _fit_font(self, lbl, frac):
        fn = lambda i, v: setattr(lbl, "font_size", max(6.0, frac * v))
        self.bind(height=fn)
        self._binds.append(fn)
        lbl.font_size = max(6.0, frac * max(self.height, 1))

    def _build(self, rt):
        d = rt.d
        box = AnimBox(rotation=d["rotation"], size_hint=(d["w"], d["h"]), pos_hint={"x": d["x"], "y": d["y"]})
        rt.box = box
        if d["kind"] == "box" or d.get("bg"):
            box.set_bg(d.get("bg") or "#000000", d["bg_opacity"])
        if d["kind"] == "text":
            self._text(rt)
        elif d["kind"] == "ticker":
            self._ticker(rt)
        elif d["kind"] == "image":
            self._image(rt)
        box.opacity = 0 if (rt.hidden or d["anim_in"] != "none") else d["opacity"]
        self.add_widget(box)
        if not rt.hidden:
            rt.sched(lambda dt: self.play_in(rt), 0.15, once=True)

    def _image(self, rt):
        d = rt.d
        try: path = self.resolver(d) if self.resolver else (d.get("path") or None)
        except Exception: path = None
        if path and not os.path.isfile(path): path = None
        if path:
            try: img = Image(source=path, fit_mode=d.get("fit", "contain"), size_hint=(1, 1))
            except TypeError: img = Image(source=path, allow_stretch=True, keep_ratio=d.get("fit") != "fill", size_hint=(1, 1))
            rt.box.add_widget(img)
        else:                              # file not available here (e.g. a Receiver-gallery image previewed on the Sender)
            rt.box.set_bg("#263238", 0.85)
            lbl = Label(text=shape(str(d.get("file") or "صورة")), color=H("#FFFFFF"), halign="center", valign="middle",
                        size_hint=(1, 1), **self._font(d))
            lbl.bind(size=lambda i, v: setattr(i, "text_size", (v[0] * 0.9, v[1])))
            rt.box.add_widget(lbl)

    def _native_text(self, rt, d, full):
        """Text that contains emoji: Android draws it (colour emoji, correct Arabic) into a picture shown in the layer box."""
        tr = _text_renderer()
        if not tr or not EMOJI_RE.search(full):
            return False
        img = Image(size_hint=(1, 1), nocache=True)
        try: img.fit_mode = "fill"
        except Exception: img.allow_stretch = True; img.keep_ratio = False
        box = rt.box
        last = [None]

        def draw(*a):
            w, h = int(box.width), int(box.height)
            if w < 8 or h < 8:
                return
            _TXT_N[0] += 1
            path = os.path.join(cache_dir(), "txt_%d.png" % _TXT_N[0])
            size = max(6.0, d["size"] * max(self.height, 1))
            err = str(tr.render(full, w, h, float(size), d["color"], d["align"], str(self._font(d).get("font_name") or ""), path))
            if err:
                return
            img.source = path
            if last[0]:
                try: os.remove(last[0])
                except OSError: pass
            last[0] = path
        box.bind(size=lambda *a: Clock.schedule_once(draw, 0))
        rt.lbl = None
        box.add_widget(img)
        Clock.schedule_once(draw, 0.05)
        return True

    def _text(self, rt):
        d = rt.d
        full = d["text"]
        if self._native_text(rt, d, full):
            return
        lbl = Label(text=shape(full), color=H(d["color"]), halign=d["align"], valign="middle",
                    size_hint=(1, 1), **self._font(d))
        lbl.bind(size=lambda i, v: setattr(i, "text_size", (v[0] * 0.96, v[1])))
        self._fit_font(lbl, d["size"])
        cur = [full]; last_s = [None]
        def refresh(*a):
            w = lbl.width * 0.96
            if w < 8: return
            from arwrap import wrap_shape
            s = wrap_shape(cur[0], w, lbl.font_name, lbl.font_size)
            if s != last_s[0]: last_s[0] = s; self._set_text(lbl, s)
        lbl.bind(size=refresh, font_size=refresh)
        self._set_text(lbl, shape(full))
        if d.get("autofit"): self._auto_shrink(lbl)
        if d.get("autocolor"): self._autocolor(rt, lbl)
        if "{time}" in full and d["anim_in"] not in ("typewriter", "word"):          # live clock: type {time} in the text
            import time
            def tick(dt):
                if not rt.hidden: cur[0] = full.replace("{time}", time.strftime("%H:%M:%S")); refresh()
            tick(0); rt.sched(tick, 1.0)
        rt.lbl = lbl
        rt.box.add_widget(lbl)

    def _ticker(self, rt):
        d = rt.d
        st = StencilView(size_hint=(1, 1))
        rt.st = st
        rt.box.add_widget(st)
        items = d["items"] or [""]
        common = dict(color=H(d["color"]), **self._font(d))
        if d["mode"] == "continuous":
            lbl = Label(text=shape(S.ticker_text(d) or " "), size_hint=(None, None), halign="center",
                        valign="middle", **common)
            lbl.bind(texture_size=lbl.setter("size"))
            self._fit_font(lbl, d["size"])
            self._set_text(lbl, shape(S.ticker_text(d) or " "))
            st.add_widget(lbl)
            rt.lbl = lbl
            if d.get("autocolor"): self._autocolor(rt, lbl)
            rt.sched(lambda dt: self._scroll(rt, dt), 1 / 60.0)
        else:
            text = shape(S.ticker_item(d, 0)) if d["mode"] == "sequential" else shape(S.ticker_text(d) or " ")
            lbl = Label(text=text, halign=d["align"], valign="middle", size_hint=(1, 1), **common)
            lbl.bind(size=lambda i, v: setattr(i, "text_size", (v[0] * 0.96, v[1])))
            self._fit_font(lbl, d["size"])
            self._set_text(lbl, text)
            st.add_widget(lbl)
            rt.lbl = lbl
            if d.get("autocolor"): self._autocolor(rt, lbl)
            if d["mode"] == "sequential" and len(items) > 1:
                rt.sched(lambda dt: self._next_item(rt), d["seq_hold"])

    # ---------- ticker motion ----------
    def _scroll(self, rt, dt):
        if rt.idle or rt.lbl is None:
            return
        d, st, lbl = rt.d, rt.st, rt.lbl
        lbl.center_y = st.center_y
        left = d["dir"] == "rtl"
        if not rt.started:
            lbl.x = st.right if left else st.x - lbl.width
            rt.started = True
            return
        v = S.ticker_speed_px(d["speed"], max(self.width, 1)) * dt
        if left:
            lbl.x -= v
            if lbl.right < st.x:
                lbl.x = st.right
        else:
            lbl.x += v
            if lbl.x > st.right:
                lbl.x = st.x - lbl.width

    def _next_item(self, rt):
        if rt.idle:
            return
        rt.seq_i += 1
        self._set_text(rt.lbl, shape(S.ticker_item(rt.d, rt.seq_i)))
        rt.lbl.opacity = 0
        Animation(opacity=1, duration=0.35).start(rt.lbl)

    # ---------- entrance / exit animations ----------
    def play_in(self, rt, delay=True):
        if rt.hidden:                      # hidden after the entrance was scheduled -> stay hidden
            return
        dl = rt.d.get("delay", 0.0) if delay else 0.0
        if dl > 0:                         # appears only after `delay` seconds (own timer per layer)
            Animation.cancel_all(rt.box)
            rt.box.opacity = 0
            rt.sched(lambda dt: self._play_in_now(rt), dl, once=True)
            return
        self._play_in_now(rt)

    def _play_in_now(self, rt):
        if rt.hidden:
            return
        d, b = rt.d, rt.box
        a, dur, op = d["anim_in"], d["dur"], d["opacity"]
        W, Hh = max(self.width, 1), max(self.height, 1)
        Animation.cancel_all(b)
        b.tx = b.ty = 0
        b.sc = 1
        b.opacity = op
        if a == "fade":
            b.opacity = 0
            Animation(opacity=op, duration=dur).start(b)
        elif a == "slide_right":
            b.tx = -W
            Animation(tx=0, duration=dur, t="out_quad").start(b)
        elif a == "slide_left":
            b.tx = W
            Animation(tx=0, duration=dur, t="out_quad").start(b)
        elif a == "slide_up":
            b.ty = -Hh
            Animation(ty=0, duration=dur, t="out_quad").start(b)
        elif a == "slide_down":
            b.ty = Hh
            Animation(ty=0, duration=dur, t="out_quad").start(b)
        elif a == "zoom_in":
            b.sc, b.opacity = 0.1, 0
            Animation(sc=1, opacity=op, duration=dur, t="out_back").start(b)
        elif a == "zoom_out":
            b.sc, b.opacity = 2.5, 0
            Animation(sc=1, opacity=op, duration=dur, t="out_quad").start(b)
        elif a == "bounce":
            b.ty = Hh * 0.6
            Animation(ty=0, duration=dur, t="out_bounce").start(b)
        elif a in ("typewriter", "word") and d["kind"] == "text":
            self._reveal(rt, a)
        if d["hold"] > 0:                  # disappear after `hold` seconds (animated when an exit effect is chosen)
            rt.sched(lambda dt: self.play_out(rt), d["hold"] + dur, once=True)

    def _mk(self, s):
        """Markup-safe text; emoji runs use the emoji font when it is installed."""
        from kivy.utils import escape_markup
        ef = self.fonts.get(EMOJI_FONT)
        if ef and EMOJI_RE.search(s):
            return "".join(("[font=%s]%s[/font]" % (ef, p)) if i % 2 else escape_markup(p) for i, p in enumerate(EMOJI_RE.split(s)))
        return escape_markup(s)

    def _reveal_markup(self, full, kind, n):
        """The whole text with the not-yet-revealed part transparent (shared logic: textreveal.py)."""
        return TR.reveal_markup(full, kind, n, mk=self._mk)

    def _reveal(self, rt, kind):
        if rt.lbl is None:
            return                         # text drawn natively (emoji): appears with the normal fade instead
        full = rt.d["text"]
        steps = TR.reveal_steps(full, kind)
        if steps <= 0:
            return
        rt.lbl.markup = True
        rt.lbl.text = self._reveal_markup(full, kind, 0)
        n = {"i": 0}
        interval = max(0.03, rt.d["dur"] / steps)

        def step(dt):
            if rt.hidden:
                return None
            if rt.paused:
                return None
            n["i"] += 1
            rt.lbl.text = self._reveal_markup(full, kind, n["i"])
            return False if n["i"] >= steps else None
        rt.sched(step, interval)

    def play_out(self, rt):
        d, b = rt.d, rt.box
        a, dur = d["anim_out"], (d.get("dur_out") or d["dur"])
        W, Hh = max(self.width, 1), max(self.height, 1)
        if a == "fade":
            anim = Animation(opacity=0, duration=dur)
        elif a == "slide_up":
            anim = Animation(ty=Hh, duration=dur, t="in_quad")
        elif a == "slide_down":
            anim = Animation(ty=-Hh, duration=dur, t="in_quad")
        elif a == "slide_left":
            anim = Animation(tx=-W, duration=dur, t="in_quad")
        elif a == "slide_right":
            anim = Animation(tx=W, duration=dur, t="in_quad")
        elif a == "zoom_out":
            anim = Animation(sc=0.05, opacity=0, duration=dur)
        else:
            b.opacity = 0
            return
        anim.bind(on_complete=lambda *_: setattr(b, "opacity", 0))
        anim.start(b)
