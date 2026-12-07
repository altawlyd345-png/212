"""Receiver v3: pure white until Sender sends an explicit command. Approved content persists.
Understands: hello, apply_scene, apply_design, apply_playlist, store_project, play_project,
clear, hide, restore, reload, next, prev, emergency, emergency_off, ping.
Media arrives over Wi-Fi (mediaserver.py); BLE carries the commands."""
import colorsys, json, os, threading, uuid
from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle, RoundedRectangle, Line, PushMatrix, PopMatrix, Rotate
from kivy.metrics import dp
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.button import Button
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.utils import get_color_from_hex as H
import theme as TH
from theme import RoundBtn
from protocol import Reassembler, encode, fragment, shape, to_bytes, dyn_text, BoundedSet
from textreveal import reveal_markup, reveal_steps
import mediaserver
import studio as S
import secure_flow as SF
from devinfo import battery_from, status_line
from layers_view import LayersView
try:
    from library import LibraryIndex
except Exception as _e:                      # sqlite3 not packaged -> run without the media index
    print("library unavailable:", _e)
    class LibraryIndex:
        def __init__(self, *a, **k): pass
        def refresh(self, items): return 0
        def stats(self): return {"total": 0, "image": 0, "video": 0, "audio": 0}
        def set_alias(self, q, a): return False
        def search(self, *a, **k): return []
from commands import parse as parse_command, help_text as command_help
from playback import scene_media, media_ended, clamp_volume
import templates as TPL
import pyrun, pyfiles
import zones as Z
from zones_view import ZonesView

PORT = 8765

HERE = os.path.dirname(os.path.abspath(__file__))
def _fp(n): return os.path.join(HERE, "fonts", n)
# DejaVu first: joined Arabic forms AND Latin letters, digits, brackets (Noto Naskh is Arabic-only -> boxes for Latin).
FONT = next((p for p in (_fp("DejaVuSans.ttf"), _fp("Amiri-Regular.ttf"), _fp("NotoNaskhArabic-Regular.ttf")) if os.path.exists(p)), _fp("DejaVuSans.ttf"))
F = {"font_name": FONT} if os.path.exists(FONT) else {}
import fontlib
BUNDLED = fontlib.bundled()
PICK_BG_REQ = 7312
PERMS = ["android.permission.BLUETOOTH_CONNECT", "android.permission.BLUETOOTH_ADVERTISE",
         "android.permission.BLUETOOTH_SCAN", "android.permission.ACCESS_FINE_LOCATION",
         "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_VIDEO",
         "android.permission.READ_MEDIA_AUDIO", "android.permission.READ_EXTERNAL_STORAGE"]

def lab(text, size, color, font=None, **kw):
    ff = dict(F)
    if font: ff["font_name"] = font                   # font chosen on the Sender (bundled / downloaded)
    return Label(text=shape(text), font_size=size, color=H(color), **ff, **kw)

def clamp_speed(v):
    try: return max(1, min(10, int(v)))
    except (TypeError, ValueError): return 5

def set_brightness(level):
    """level 0.0-1.0 sets the app window brightness; a negative value restores the system setting."""
    try:
        from android.runnable import run_on_ui_thread
        from jnius import autoclass
        @run_on_ui_thread
        def go():
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            lp = act.getWindow().getAttributes()
            lp.screenBrightness = float(level) if level >= 0 else -1.0
            act.getWindow().setAttributes(lp)
        go()
    except Exception as e:
        print("brightness:", e)

TRANSITIONS = TPL.TRANSITIONS

def keep_awake(enabled=True):
    """Immersive presentation via Java helper, with legacy-flag fallback."""
    try:
        from android.runnable import run_on_ui_thread
        from jnius import autoclass
        @run_on_ui_thread
        def go():
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            try:
                autoclass("org.bleremote.KioskHelper").setImmersive(act, bool(enabled))
            except Exception:
                w = act.getWindow()
                if enabled:
                    w.addFlags(128); w.getDecorView().setSystemUiVisibility(5894)
                else:
                    w.clearFlags(128); w.getDecorView().setSystemUiVisibility(0)
        go()
    except Exception as e:
        print("keep_awake:", e)


class Stage(FloatLayout):
    def __init__(self, app, **kw):
        super().__init__(**kw)
        self.app = app
        with self.canvas.before:
            self.c = Color(1, 1, 1, 1)
            self.r = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._u, size=self._u)
        self._evs = []; self._fx = []; self.lbl = None; self.lv = None; self.zv = None

    def _u(self, *a): self.r.pos, self.r.size = self.pos, self.size

    def _sched(self, fn, dt, once=False, fx=False):
        ev = (Clock.schedule_once if once else Clock.schedule_interval)(fn, dt)
        (self._fx if fx else self._evs).append(ev); return ev

    def _clear_fx(self):
        for e in self._fx: e.cancel()
        self._fx = []
        if self.lbl: Animation.cancel_all(self.lbl); self.lbl.opacity = 1

    def stop(self):
        if self.lv: self.lv.stop()
        if self.zv: self.zv.stop()
        self._clear_fx()
        for e in self._evs: e.cancel()
        self._evs = []
        self.has_video = False
        self.app.stop_media()

    def apply_fixed_bg(self):
        """Fixed Receiver background (set from the Sender): stays behind every scene until it is changed or removed."""
        try:
            fb = self.app.settings.get("fixed_bg") or {}
            if fb.get("kind") == "color":
                self.c.rgba = H(str(fb.get("color", "#000000")))
            elif fb.get("kind") == "image":
                p = self.app.media_path({"name": fb.get("name", "")})
                if p:
                    self.c.rgba = (0, 0, 0, 1)
                    fit = fb.get("fit") if fb.get("fit") in ("cover", "contain", "fill") else "cover"      # measured against the real screen
                    try: img = Image(source=p, fit_mode=fit, size_hint=(1, 1))
                    except TypeError: img = Image(source=p, allow_stretch=True, keep_ratio=False, size_hint=(1, 1))
                    self.add_widget(img, index=len(self.children))          # bottom of the stack
        except Exception as e: print("fixed bg:", e)

    def render(self, c, animate=True):
        self.stop(); self.clear_widgets(); self.lbl = None; self.lv = None; self.zv = None
        Animation.cancel_all(self); self.opacity = 1; self.pos = (0, 0)
        if not c:
            self.c.rgba = (1, 1, 1, 1); self.apply_fixed_bg(); return
        try:
            (self.scene if c["kind"] == "scene" else self.design)(c["d"])
            self.apply_fixed_bg()
        except Exception:
            import traceback
            tb = traceback.format_exc()
            import crashguard; crashguard.record(tb)
            self.stop(); self.clear_widgets(); self.lbl = None; self.lv = None; self.zv = None
            self.c.rgba = (1, 1, 1, 1)
            self.add_widget(Label(text="Render error:\n" + tb[-700:], color=(0.8, 0, 0, 1), font_size="13sp",
                                  halign="left", valign="top", size_hint=(1, 1)))
            return
        if animate: self.transition_in(self.app.settings.get("transition", "none"))

    def transition_in(self, mode):
        mode = TPL.normalize_transition(mode)
        duration = 0.5
        if mode == "fade":
            self.opacity = 0
            Animation(opacity=1, duration=duration).start(self)
        elif mode in ("slide", "slide_left", "slide_right"):
            self.x = self.width if mode != "slide_right" else -self.width
            Animation(x=0, duration=duration, t="out_quad").start(self)
        elif mode in ("slide_up", "slide_down"):
            self.y = -self.height if mode == "slide_up" else self.height
            Animation(y=0, duration=duration, t="out_quad").start(self)
        elif mode == "zoom":
            # Safe cross-version fallback: fade entrance; no layout mutation.
            self.opacity = 0
            Animation(opacity=1, duration=duration, t="out_quad").start(self)

    # ---------- scene: background + image/video + audio + animated text ----------
    def scene(self, sc):
        self.c.rgba = H(sc.get("bg", "#FFFFFF"))
        if sc.get("zones"): self.zones_scene(sc)           # split screen: independent zones
        t = sc.get("text") or {}
        msgs = [m for m in t.get("msgs", []) if str(m).strip()]
        v, a = sc.get("visual"), sc.get("audio")
        vpath = self.app.media_path(v) if v else None
        # Videos selected from the Receiver gallery are played from their original
        # content:// URI. Images are cached locally because Kivy Image needs a file path.
        video = bool(v) and v.get("kind") == "video" and (v.get("src") == "gallery" or bool(vpath))
        if vpath and v.get("kind") == "image":
            fit = v.get("fit") if v.get("fit") in ("contain", "cover", "fill", "scale-down") else "contain"
            try: z = max(0.2, min(8.0, float(v.get("zoom", 1.0) or 1.0)))
            except (TypeError, ValueError): z = 1.0
            self.add_widget(Image(source=vpath, fit_mode=fit, size_hint=(z, z), pos_hint={"center_x": .5, "center_y": .5}))
        self.has_video = bool(video)
        if video:
            if any(k in v for k in ("x", "y", "w", "h")):      # video with its own position/size (numbers set on the Sender)
                self.app.play_video_box(v)
            else:
                self.app.play_video_media(v, bool(v.get("loop", True)), str(msgs[0]) if msgs else "",
                                          t.get("color", "#FFFFFF"), int(t.get("size", 48)))
        if a:
            self.app.play_audio_media(a, bool(a.get("loop", True)))
        if msgs and not video: self.text_layer(t, msgs)
        if sc.get("layers"):                       # V8: independent text / ticker / box layers on top
            self.show_layers(S.normalize_scene(sc)["layers"])

    def show_layers(self, layers):
        """Layers go into a Kivy view, except over a video: the native player covers Kivy, so native overlay views are used."""
        if getattr(self, "has_video", False):
            self.app.video_overlay(layers); return
        if self.lv is None:
            self.lv = LayersView(font=FONT, fonts=BUNDLED, resolver=self.app.layer_media_path)
            self.add_widget(self.lv)
        self.lv.set_layers(layers)

    def zones_scene(self, sc):
        self.zv = ZonesView(self.app, font=FONT if os.path.exists(FONT) else "", size_hint=(1, 1))
        self.add_widget(self.zv)
        self.zv.build(sc["zones"])

    def text_layer(self, t, msgs):
        mode = t.get("mode", "static"); speed = clamp_speed(t.get("speed", 5))
        try: size = str(max(8, min(600, int(t.get("size", 48))))) + "sp"
        except (TypeError, ValueError): size = "48sp"
        color = t.get("color", "#000000")
        align = t.get("align", "center")
        fnt = BUNDLED.get(str(t.get("font", ""))) or None; self._tfont = fnt
        if mode in ("ticker_h", "ticker_v"):
            txt = ("     ".join(map(str, msgs))) if mode == "ticker_h" else "\n\n".join(map(str, msgs))
            self._sched(lambda dt: self.ticker(txt, size, color, align, mode, t.get("tdir", "r2l"), speed), 0.2, once=True)
            return
        # Optional normalized placement sent by Sender's touch-drag preview.
        # Defaults preserve the original centered full-screen layout for old scenes.
        x = max(0.0, min(1.0, float(t.get("x", 0.0))))
        y = max(0.0, min(1.0, float(t.get("y", 0.0))))
        w = max(0.10, min(1.0 - x, float(t.get("w", 1.0))))
        h = max(0.10, min(1.0 - y, float(t.get("h", 1.0))))
        l = lab("", size, color, font=fnt, size_hint=(w, h), pos_hint={"x": x, "y": y},
                halign=align, valign="middle")
        l.bind(size=lambda i, v: setattr(i, "text_size", (v[0] * 0.92, v[1] * 0.92)))
        self.add_widget(l); self.lbl = l
        st = {"i": 0}
        def show(dt=0):
            self._clear_fx()
            self.effect(l, str(msgs[st["i"] % len(msgs)]), mode, speed)
        show()
        if len(msgs) > 1:
            hold = max(2, int(t.get("hold", 5) or 5))
            def nxt(dt): st["i"] += 1; show()
            self._sched(nxt, hold)

    def _typewriter(self, l, txt, speed):
        """Letter by letter. The whole text is laid out from the first frame and the unrevealed part is hidden
        (see textreveal.py), so letters never re-order, jump, or change shape while they appear."""
        total = reveal_steps(txt, "typewriter")
        l.markup = True
        l.text = reveal_markup(txt, "typewriter", 0)
        if total <= 0:
            return
        st = {"n": 0}
        def step(dt):
            st["n"] += 1
            l.text = reveal_markup(txt, "typewriter", st["n"])
            return False if st["n"] >= total else None
        self._sched(step, 0.6 / max(1, speed), fx=True)

    def effect(self, l, txt, mode, speed):
        if mode == "typewriter":
            return self._typewriter(l, txt, speed)
        l.markup = False                                   # plain text: user characters are never parsed as markup
        l.text = shape(txt)
        if mode == "blink":
            self._sched(lambda dt: setattr(l, "opacity", 0 if l.opacity > 0.5 else 1), 1.1 - speed * 0.1, fx=True)
        elif mode == "fade":
            l.opacity = 0; Animation(opacity=1.0, duration=3.0 / speed).start(l)
        elif mode == "fade_loop":
            d = 3.0 / speed
            a = Animation(opacity=0.0, duration=d) + Animation(opacity=1.0, duration=d); a.repeat = True; a.start(l)
        elif mode == "color_cycle":                     # auto-changing text colour (rainbow cycle), text itself stays still
            st = {"h": 0.0}
            def step(dt):
                st["h"] = (st["h"] + dt * speed * 0.05) % 1.0
                l.color = (*colorsys.hsv_to_rgb(st["h"], 0.85, 1.0), 1)
            self._sched(step, 1 / 30.0, fx=True)

    def ticker(self, txt, size, color, align, mode, tdir, speed):
        v = 40.0 * speed
        if mode == "ticker_h":
            l = lab(txt, size, color, font=getattr(self, "_tfont", None), size_hint=(None, None)); l.texture_update(); l.size = l.texture_size
            self.add_widget(l)
            left = tdir == "r2l"
            l.x = self.right if left else self.x - l.width
            def step(dt):
                l.center_y = self.center_y
                if left:
                    l.x -= v * dt
                    if l.right < self.x: l.x = self.right
                else:
                    l.x += v * dt
                    if l.x > self.right: l.x = self.x - l.width
            self._sched(step, 1 / 60.0)
        else:
            l = lab(txt, size, color, font=getattr(self, "_tfont", None), size_hint=(None, None), halign=align)
            l.text_size = (self.width * 0.92, None); l.texture_update(); l.size = l.texture_size
            self.add_widget(l); l.center_x = self.center_x; l.y = self.y - l.height
            def step(dt):
                l.center_x = self.center_x; l.y += v * dt
                if l.y > self.top: l.y = self.y - l.height
            self._sched(step, 1 / 60.0)

    # ---------- designed screen ----------
    def _el_label(self, e, frac, shadow=False):
        op = max(0.05, min(1.0, float(e.get("opacity", 1.0))))
        fg = list(H(e.get("fg", "#000000"))); fg[3] = op
        pos = {"x": e["x"], "y": e["y"]}
        if shadow:
            fg = [0, 0, 0, 0.55 * op]; pos = {"x": e["x"] + 0.004, "y": e["y"] - 0.004}
        kw = {}
        if not shadow and int(e.get("outline", 0) or 0) > 0:
            kw = {"outline_width": int(e["outline"]), "outline_color": list(H(e.get("outline_color", "#000000")))}
        fp = BUNDLED.get(str(e.get("font", "")))                      # per-element font chosen in the Sender designer
        al = e.get("align") if e.get("align") in ("left", "center", "right") else "center"
        l = Label(text=shape(e.get("text", "")), font_size=20, color=fg, **({"font_name": fp} if fp else F), **kw,
                  size_hint=(e["w"], e["h"]), pos_hint=pos, halign=al, valign="middle")
        l.font_size = frac * max(self.height, 1)
        self.bind(height=lambda i, v, l=l, frac=frac: setattr(l, "font_size", frac * v))
        l.bind(size=lambda i, v: setattr(i, "text_size", v))
        with l.canvas.before:
            PushMatrix()
            rot = Rotate(angle=float(e.get("rotation", 0)), origin=l.center)
        l.bind(center=lambda i, v, rot=rot: setattr(rot, "origin", v))
        with l.canvas.after:
            PopMatrix()
        if e.get("bg") and not shadow:
            with l.canvas.before:
                bgc = list(H(e["bg"])); bgc[3] = max(0.05, min(1.0, float(e.get("bg_opacity", 1.0))))
                Color(*bgc); rr = Rectangle(pos=l.pos, size=l.size)
            l.bind(pos=lambda i, v, rr=rr: setattr(rr, "pos", v), size=lambda i, v, rr=rr: setattr(rr, "size", v))
        return l

    def design(self, d):
        self.c.rgba = H(d.get("bg", "#FFFFFF")); dyn = []
        for e in d.get("els", []):
            if e.get("hidden"):
                continue
            frac = float(e.get("size", 0.05))
            for shadow in ((True, False) if e.get("shadow") else (False,)):
                l = self._el_label(e, frac, shadow)
                if dyn_text(e) is not None: dyn.append((l, e))
                self.add_widget(l)
        def tick(dt):
            for l, e in dyn: l.text = shape(dyn_text(e))
        if dyn: tick(0); self._sched(tick, 1.0)

class ReceiverApp(App):
    def build(self):
        Window.clearcolor = (1, 1, 1, 1)
        # The Receiver is normally a clean presentation surface. While it has no
        # content, show a small connection panel so the operator can explicitly
        # enable/retry BLE advertising from the Receiver itself.
        self.root = FloatLayout()
        self.stage = Stage(self)
        self.root.add_widget(self.stage)
        self._build_connection_panel()
        self.rdir = os.path.join(self.user_data_dir, "received"); os.makedirs(self.rdir, exist_ok=True)
        self.pydir = os.path.join(self.user_data_dir, "pyprojects"); os.makedirs(self.pydir, exist_ok=True)
        self.fdir = os.path.join(self.user_data_dir, "fonts"); os.makedirs(self.fdir, exist_ok=True)
        import glob
        for f in glob.glob(os.path.join(self.fdir, "*.[to]tf")): BUNDLED[os.path.splitext(os.path.basename(f))[0]] = f
        self.store = os.path.join(self.user_data_dir, "approved.json")
        self.pstore = os.path.join(self.user_data_dir, "projects.json")
        self.tfile = os.path.join(self.user_data_dir, "token.txt")
        try: self.library = LibraryIndex(os.path.join(self.user_data_dir, "library.sqlite3"))
        except Exception as e:
            print("library:", e)
            class _NoLib:
                def refresh(self, items): return 0
                def stats(self): return {"total": 0, "image": 0, "video": 0, "audio": 0}
                def set_alias(self, q, a): return False
                def search(self, *a, **k): return []
            self.library = _NoLib()
        self.token = self._token()
        self.rid = self._rid()
        self.sec = SF.ReceiverSecurity(os.path.join(self.user_data_dir, "secure.json"), self.rid)
        self.overlay = None; self._pair_ev = None
        self.seen = BoundedSet(); self.ra = Reassembler(); self.ble = None; self.mh = None; self.act = None; self.zvh = None; self.ovh = None; self.box_video = False
        self.base = None; self.projects = {}; self.hidden = False; self.emerg = None
        self.idx = 0; self._pl = None; self._em = None; self._py_busy = set(); self.py_overlay = None; self._py_ev = None
        self.sfile = os.path.join(self.user_data_dir, "settings.json")
        try:
            with open(self.sfile, encoding="utf-8") as f: self.settings = json.load(f)
        except Exception: self.settings = {}
        self._sync_py_button()
        try:
            with open(self.store, encoding="utf-8") as f:
                data = json.load(f)
            self.base = data.get("content"); self.seen = set(data.get("seen", []))
        except Exception: pass
        try:
            with open(self.pstore, encoding="utf-8") as f: self.projects = json.load(f)
        except Exception: pass
        Clock.schedule_once(lambda dt: self.refresh(), 0.6)
        return self.root

    def _build_connection_panel(self):
        panel = FloatLayout(size_hint=(.90, .42), pos_hint={"center_x": .5, "center_y": .5})
        with panel.canvas.before:
            Color(*H(TH.SURFACE)[:3], .97)
            panel._bg = RoundedRectangle(pos=panel.pos, size=panel.size, radius=[dp(26)])
            Color(*H(TH.BORDER))
            panel._ln = Line(rounded_rectangle=(panel.x, panel.y, panel.width, panel.height, dp(26)), width=1)
        def _sync(w, v):
            w._bg.pos = w.pos; w._bg.size = w.size
            w._ln.rounded_rectangle = (w.x + .5, w.y + .5, max(0, w.width - 1), max(0, w.height - 1), dp(26))
        panel.bind(pos=_sync, size=_sync)
        panel.add_widget(lab("جهاز العرض WALIBRA", "25sp", TH.TEXT,
                             size_hint=(1, .20), pos_hint={"x": 0, "top": .98}, halign="center"))
        panel.add_widget(lab("اضغط الزر لتفعيل استقبال الاتصال، ثم افتح Sender واضغط «بحث واتصال»",
                             "15sp", TH.MUTED, size_hint=(.92, .28),
                             pos_hint={"center_x": .5, "y": .47}, halign="center", valign="middle"))
        self.connection_status = lab("جارٍ تجهيز استقبال الاتصال...", "16sp", "#1B7F5C",
                                      size_hint=(.94, .17), pos_hint={"center_x": .5, "y": .29},
                                      halign="center", valign="middle")
        self.connection_status.bind(size=lambda w, v: setattr(w, "text_size", v))
        panel.add_widget(self.connection_status)
        self.connection_button = RoundBtn(text=shape("تشغيل الاتصال"), font_name=FONT,
                                        font_size="17sp", color=(1, 1, 1, 1),
                                        background_normal="", background_color=H(TH.GREEN),
                                        size_hint=(.42, .22), pos_hint={"x": .03, "y": .045})
        self.connection_button.bind(on_release=self.activate_receiver_connection)
        panel.add_widget(self.connection_button)
        bg_button = RoundBtn(text=shape("تغيير الخلفية"), font_name=FONT, font_size="15sp", color=(1, 1, 1, 1),
                           background_normal="", background_color=H(TH.ACCENT),
                           size_hint=(.28, .22), pos_hint={"x": .47, "y": .045})
        bg_button.bind(on_release=lambda *a: self.pick_background())
        panel.add_widget(bg_button)
        sw_button = RoundBtn(text=shape("تبديل الدور"), font_name=FONT, font_size="12sp", color=(1, 1, 1, 1),
                           background_normal="", background_color=H(TH.GREY),
                           size_hint=(.24, .12), pos_hint={"x": .02, "top": .98})
        def _switch(*a):
            import role
            role.clear_role(); role.restart_app()
        sw_button.bind(on_release=_switch)
        panel.add_widget(sw_button)
        self.py_button = RoundBtn(text="", font_name=FONT, font_size="12sp", color=(1, 1, 1, 1), background_normal="",
                                  background_color=H(TH.GREY), size_hint=(.26, .12), pos_hint={"right": .98, "top": .98})
        self.py_button.bind(on_release=lambda *a: self.toggle_py())
        panel.add_widget(self.py_button); self._sync_py_button()
        rm_button = RoundBtn(text=shape("إزالة"), font_name=FONT, font_size="15sp", color=(1, 1, 1, 1),
                           background_normal="", background_color=H(TH.RED),
                           size_hint=(.20, .22), pos_hint={"x": .77, "y": .045})
        rm_button.bind(on_release=lambda *a: self.clear_background())
        panel.add_widget(rm_button)
        self.receiver_panel = panel

    def _show_connection_panel(self, visible):
        if not hasattr(self, "receiver_panel"):
            return
        if visible and self.receiver_panel.parent is None:
            self.root.add_widget(self.receiver_panel)
        elif not visible and self.receiver_panel.parent is not None:
            self.root.remove_widget(self.receiver_panel)

    def _set_connection_status(self, message, color="#1B7F5C"):
        if hasattr(self, "connection_status"):
            self.connection_status.text = shape(message)
            self.connection_status.color = H(color)

    def activate_receiver_connection(self, *args):
        """Enable/retry the Receiver's BLE GATT server and advertising.

        BLE role is intentionally peripheral/server here: Sender scans for this
        Receiver and initiates the GATT connection. This button makes the
        Receiver discoverable; it does not reverse the BLE roles.
        """
        self._set_connection_status("جارٍ تفعيل استقبال الاتصال...")
        try:
            if self.ble is None:
                self.start_ble()
            else:
                state = str(self.ble.getState())
                if state not in ("advertising", "connected"):
                    self.ble.start()
                self.ble_check(0)
            Clock.schedule_once(self.update_receiver_status, 0.8)
        except Exception as e:
            self._set_connection_status("تعذر تشغيل البلوتوث: " + str(e), "#B83A3A")

    def pick_background(self):
        """Choose the fixed background picture from this phone's gallery."""
        if not self.act or not self.mh: return self._set_connection_status("متاح على الأندرويد فقط", "#B83A3A")
        try:
            from jnius import autoclass
            from android import activity
            Intent = autoclass("android.content.Intent")
            i = Intent(Intent.ACTION_OPEN_DOCUMENT); i.addCategory(Intent.CATEGORY_OPENABLE); i.setType("image/*")
            def on_result(req, res, intent):
                if req != PICK_BG_REQ: return
                activity.unbind(on_activity_result=on_result)
                if res != -1 or intent is None or intent.getData() is None: return
                uri = intent.getData().toString()
                self._set_connection_status("جاري نسخ الصورة...")
                def work():
                    name = str(self.mh.copyUri(self.act, uri, self.rdir))
                    def fin(dt):
                        if name:
                            self.settings["fixed_bg"] = {"kind": "image", "name": name}; self.save_settings()
                            self._set_connection_status("تم تعيين الخلفية", "#8FE3C1"); self.refresh()
                        else: self._set_connection_status("تعذر قراءة الصورة", "#B83A3A")
                    Clock.schedule_once(fin, 0)
                threading.Thread(target=work, daemon=True).start()
            activity.bind(on_activity_result=on_result)
            self.act.startActivityForResult(i, PICK_BG_REQ)
        except Exception as e: self._set_connection_status("تعذر فتح المعرض: " + str(e), "#B83A3A")

    def clear_background(self):
        self.settings.pop("fixed_bg", None); self.save_settings(); self.refresh()
        self._set_connection_status("تمت إزالة الخلفية", "#8FE3C1")

    def update_receiver_status(self, dt=0):
        try:
            state = str(self.ble.getState()) if self.ble else "idle"
        except Exception:
            state = "error"
        messages = {
            "advertising": ("جاهز للاتصال — افتح Sender واضغط بحث واتصال", "#8FE3C1"),
            "connected": ("تم اتصال Sender بهذا المستقبل عبر Bluetooth", "#8FE3C1"),
            "bt_off": ("البلوتوث مغلق — فعّله في هذا الهاتف", "#B83A3A"),
            "perm_denied": ("صلاحية البلوتوث مرفوضة — امنح التطبيق صلاحية الأجهزة القريبة", "#B83A3A"),
            "starting": ("جارٍ تجهيز خدمة استقبال البلوتوث...", "#DCE8F5"),
            "no_advertiser": ("هذا الهاتف لا يدعم إعلان BLE", "#B83A3A"),
            "idle": ("اضغط تشغيل الاتصال", "#DCE8F5"),
            "error": ("تعذر تشغيل خدمة BLE — اضغط تشغيل الاتصال للمحاولة مجدداً", "#B83A3A"),
        }
        if state.startswith("adv_failed_"):
            msg, color = ("فشل إعلان BLE (" + state + ") — أعد المحاولة", "#B83A3A")
        else:
            msg, color = messages.get(state, ("حالة الاتصال: " + state, "#DCE8F5"))
        self._set_connection_status(msg, color)
        return True

    def _rid(self):
        f = os.path.join(self.user_data_dir, "rid.txt")
        try:
            with open(f) as fh:
                v = fh.read().strip()
                if v: return v
        except Exception: pass
        v = uuid.uuid4().hex[:8]
        try:
            with open(f, "w") as fh: fh.write(v)
        except Exception: pass
        return v

    def _token(self):
        try:
            with open(self.tfile) as f: return f.read().strip() or self._new_token()
        except Exception: return self._new_token()
    def _new_token(self):
        t = uuid.uuid4().hex[:10]
        try:
            with open(self.tfile, "w") as f: f.write(t)
        except Exception: pass
        return t

    # ---------- lifecycle ----------
    def on_start(self):
        try: Window.bind(on_keyboard=self._on_key)
        except Exception as e: print("key:", e)
        keep_awake()
        if self.settings.get("brightness") is not None: set_brightness(self.settings["brightness"])
        try:
            from jnius import autoclass
            self.act = autoclass("org.kivy.android.PythonActivity").mActivity
            self.mh = autoclass("org.bleremote.MediaHelper")
            try: autoclass("org.bleremote.TextRender").cutout(self.act)
            except Exception: pass
        except Exception as e: print("jnius:", e)
        try:
            mediaserver.start(PORT, self.token, self.rdir,
                              lambda: str(self.mh.listMedia(self.act)),
                              lambda uri: (lambda b: bytes((x & 0xFF) for x in b) if b else None)(self.mh.thumb(self.act, uri, 256)), py_dir=self.pydir)
        except Exception as e: print("http server:", e)
        try:
            from android.permissions import request_permissions
            request_permissions(PERMS, lambda p, g: Clock.schedule_once(self.start_ble, 0))
        except Exception: self.start_ble()
        Clock.schedule_interval(self.update_receiver_status, 1.0)

    def _on_key(self, win, key, *a):
        """Android Back: if a video/audio is on screen, stop it and return to the idle screen (so another file can be sent)."""
        if key != 27: return False
        busy = getattr(self.stage, "has_video", False) or self.box_video or getattr(self.stage, "zv", None) is not None
        if not busy: return False
        self.base = None; self.hidden = False; self.emerg = None
        try: self.save()
        except Exception: pass
        self.refresh(); return True

    def on_pause(self): return True
    def on_resume(self):
        keep_awake()
        if self.ble: self.ble_check(0)
        if self.settings.get("brightness") is not None: set_brightness(self.settings["brightness"])

    def save_settings(self):
        try:
            with open(self.sfile, "w", encoding="utf-8") as f: json.dump(self.settings, f)
        except Exception as e: print("settings:", e)

    def start_ble(self, *a):
        if self.ble:
            self.ble_check(0); return
        try:
            from jnius import autoclass
            self.ble = autoclass("org.bleremote.BleServer")(self.act)
            Clock.schedule_interval(self.poll, 0.05)
            Clock.schedule_interval(self.ble_check, 5.0)          # watchdog: restart advertising if it stopped
            self.ble_check(0)
            # Permissions have been requested before this callback; index on a worker thread.
            threading.Thread(target=self.refresh_library_index, daemon=True).start()
        except Exception as e:
            print("BLE start failed:", e)
            import crashguard, traceback; crashguard.record("BLE start failed:\n" + traceback.format_exc())

    def ble_check(self, dt):
        """(Re)start the GATT server + advertising whenever it is not running (BT turned on later, etc.)."""
        try:
            self.ble.ensureRunning()
        except Exception as e:
            print("ble_check:", e)

    # ---------- media helpers ----------
    def layer_media_path(self, d):
        """Local file of an image layer (uploaded, or copied from the Receiver gallery by prepare())."""
        return self.media_path({"name": d.get("file", "")}) if d.get("src") in ("upload", "gallery") else None

    def media_path(self, m):
        if not m: return None
        p = os.path.join(self.rdir, os.path.basename(str(m.get("name", ""))))
        return p if os.path.isfile(p) else None
    def play_video_media(self, media, loop, text, color, size):
        if not self.mh: return
        try:
            c = 0xFF000000 | int(color.lstrip("#")[:6], 16)
            if c > 0x7FFFFFFF: c -= 1 << 32
            sp = int(max(14, size * 0.6))
            if media.get("src") == "gallery" and media.get("uri"):
                self.mh.playVideoUri(self.act, media["uri"], loop, text, c, sp)
            else:
                path = self.media_path(media)
                if path: self.mh.playVideo(self.act, path, loop, text, c, sp)
        except Exception as e: print("video:", e)
    def install_fonts(self, fonts):
        """Fonts uploaded by the Sender (e.g. downloaded from Google Fonts): keep them and make them selectable by name."""
        if not isinstance(fonts, dict): return
        import re, shutil
        for fam, nm in fonts.items():
            try:
                fam = str(fam)[:60]; src = os.path.join(self.rdir, os.path.basename(str(nm)))
                if not fam or not os.path.isfile(src): continue
                dst = os.path.join(self.fdir, re.sub(r"[^\w\- ]", "_", fam) + (".otf" if src.lower().endswith(".otf") else ".ttf"))
                if not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(src): shutil.copy(src, dst)
                BUNDLED[fam] = dst
            except Exception as e: print("font:", e)

    def play_video_box(self, m):
        """Main video inside a rectangle (x, y, w, h = screen fractions, y from the bottom) using the zone player."""
        d = {"id": "main", "kind": "video", "src": m.get("src"), "name": m.get("name", ""), "uri": m.get("uri", ""),
             "x": float(m.get("x", 0.0)), "y": float(m.get("y", 0.0)), "w": float(m.get("w", 1.0)), "h": float(m.get("h", 1.0)),
             "loop": bool(m.get("loop", True)), "mute": False, "volume": 100}
        self.box_video = True
        self.zone_video(d, True)

    def video_overlay(self, layers):
        """Draw the layers as native views above the video player."""
        if not self.mh: return
        try:
            if self.ovh is None:
                from jnius import autoclass
                self.ovh = autoclass("org.bleremote.OverlayHelper")
            out = []
            for l in layers:
                if l.get("hidden"): continue
                k = l.get("kind")
                o = {kk: l.get(kk) for kk in ("kind", "x", "y", "w", "h", "rotation", "opacity", "anim_in", "dur", "hold",
                                              "align", "color", "bg", "bg_opacity", "size", "fit", "delay", "dur_out")}
                if k == "text": o["text"] = l.get("text", "")
                elif k == "ticker":
                    o["text"] = S.ticker_item(l, 0) if l.get("mode") == "sequential" else S.ticker_text(l)
                    o["scroll"] = l.get("mode") == "continuous"
                elif k == "image": o["path"] = self.layer_media_path(l) or ""
                out.append(o)
            self.ovh.show(self.act, json.dumps(out))
        except Exception as e: print("overlay:", e)

    def update_layers(self, layers):
        """New layers for the scene that is on screen; a playing video is not touched."""
        self.stage.show_layers(S.normalize_scene({"layers": layers})["layers"])

    def play_audio_media(self, media, loop):
        if not self.mh: return
        try:
            if media.get("src") == "gallery" and media.get("uri"):
                ok = self.mh.playAudioUri(self.act, media["uri"], loop)
                if not ok:
                    # Fallback for providers that do not support direct MediaPlayer access.
                    name = str(self.mh.copyUri(self.act, media["uri"], self.rdir))
                    if name: self.mh.playAudio(os.path.join(self.rdir, name), loop)
            else:
                path = self.media_path(media)
                if path: self.mh.playAudio(path, loop)
        except Exception as e: print("audio:", e)
    def stop_media(self):
        if self.mh:
            try: self.mh.stopAudio(); self.mh.stopVideo(self.act)
            except Exception: pass
        if self.zvh is not None:
            try: self.zvh.clear(self.act)
            except Exception: pass
        self.box_video = False
        if self.ovh is not None:
            try: self.ovh.clear(self.act)
            except Exception: pass

    def zone_video(self, z, on=True):
        """Play (or stop) the video of ONE zone with its own native player; the other zones are untouched."""
        if not self.mh: return                              # not on Android
        try:
            if self.zvh is None:
                from jnius import autoclass
                self.zvh = autoclass("org.bleremote.ZoneVideo")
            if not on or z.get("kind") != "video": return self.zvh.stop(self.act, str(z["id"]))
            path = self.media_path(z) or ""
            uri = str(z.get("uri", "")) if z.get("src") == "gallery" else ""
            if not path and not uri: return self.zvh.stop(self.act, str(z["id"]))
            self.zvh.play(self.act, str(z["id"]), path, uri, float(z["x"]), float(z["y"]), float(z["w"]), float(z["h"]),
                          bool(z.get("loop", True)), bool(z.get("mute", False)), float(z.get("volume", 100)) / 100.0)
        except Exception:
            import crashguard, traceback; crashguard.record("zone_video failed:\n" + traceback.format_exc())

    def control_zone(self, zid, action, value):
        """Pause / resume / restart / volume / mute of ONE video zone. Returns (ok, extra)."""
        b = self.base
        zone = Z.find(b["d"].get("zones") or [], zid) if (b and b.get("kind") == "scene") else None
        if zone is None or zone.get("kind") != "video": return False, {"result": "هذه المنطقة ليست منطقة فيديو"}
        if self.zvh is None or not self.mh: return False, {"result": "التحكم بالفيديو يعمل على أندرويد فقط"}
        try: self.zvh.control(self.act, zid, action, int(value))
        except Exception as e: return False, {"result": str(e)}
        if action in ("mute", "unmute"): zone["mute"] = (action == "mute")
        if action == "volume": zone["volume"] = int(value); zone["mute"] = False
        return True, {"result": "تم"}

    def set_zone(self, z):
        """Replace the content of one zone of the active split-screen scene. Returns (ok, extra)."""
        b = self.base
        if not (b and b.get("kind") == "scene" and isinstance(b["d"].get("zones"), list)):
            return False, {"result": "أرسل التقسيم أولاً"}
        if not Z.apply_zone(b["d"], z): return False, {"result": "المنطقة غير موجودة في التقسيم الحالي"}
        self.save()
        zone = Z.find(b["d"]["zones"], z["id"]); zv = getattr(self.stage, "zv", None)
        if zv and not self.hidden and not self.emerg: zv.update(zone)
        return True, {"result": "تم تحديث المنطقة"}

    def prepare(self, content, done):
        """Use Receiver gallery URIs directly for audio/video; cache images for Kivy."""
        d = content["d"]
        scenes = [d] if content["kind"] == "scene" else (d.get("scenes", []) if content["kind"] == "playlist" else [])
        for s_ in scenes: self.install_fonts(s_.get("fonts"))
        # Keep receiver-gallery audio/video as content URIs: no media upload and
        # no duplicate copy. Cache only images because Kivy's Image widget expects
        # a filesystem path rather than a content:// URI.
        need = [(m, "name") for s in scenes for k in ("visual", "audio") for m in [s.get(k)]
                if m and m.get("src") == "gallery" and m.get("kind") == "image"]
        need += [(z, "name") for s in scenes for z in Z.gallery_refs(s)]            # split-screen zones and slides: gallery images too
        need += [(l, "file") for s in scenes for l in (s.get("layers") or [])          # free image layers
                 if isinstance(l, dict) and l.get("kind") == "image" and l.get("src") == "gallery"]
        if not need or not self.mh: return done(content)
        def run():
            cache = {}
            try:
                for m, key in need:
                    u = m.get("uri", "")
                    if u not in cache: cache[u] = str(self.mh.copyUri(self.act, u, self.rdir))
                    if cache[u]:
                        m["src"] = "upload"; m[key] = cache[u]
            except Exception as e: print("prepare:", e)
            Clock.schedule_once(lambda dt: done(content), 0)
        threading.Thread(target=run, daemon=True).start()

    # ---------- state ----------
    def current(self):
        if self.emerg: return self.emerg
        if self.hidden: return None
        b = self.base
        if b and b["kind"] == "playlist":
            sc = b["d"].get("scenes", [])
            return {"kind": "scene", "d": sc[self.idx % len(sc)]} if sc else None
        return b

    def refresh(self):
        content = self.current()
        self.stage.render(content)
        # Show connection controls only while the Receiver is idle/cleared.
        # Real presentation content always has the full screen available.
        self._show_connection_panel(content is None)
        self.schedule_next()

    def schedule_next(self):
        if self._pl: self._pl.cancel(); self._pl = None
        b = self.base
        if not (b and b["kind"] == "playlist" and not self.emerg and not self.hidden): return
        scenes = b["d"].get("scenes", [])
        if len(scenes) < 2: return
        if scene_media(scenes[self.idx % len(scenes)]):
            self._pl = Clock.schedule_interval(self.check_media_end, 1.0)     # advance when the clip finishes
        else:
            self._pl = Clock.schedule_once(self.advance, max(2, int(b["d"].get("secs", 10) or 10)))

    def check_media_end(self, dt):
        try: st = json.loads(str(self.mh.status(self.act)))
        except Exception: return
        if media_ended(st): self.advance(0)

    def advance(self, dt):
        self.idx += 1; self.stage.render(self.current()); self.schedule_next()

    def set_base(self, c):
        self.base = c; self.idx = 0; self.hidden = False; self.emerg = None
        self.save(); self.refresh()

    def save(self):
        tmp = self.store + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"content": self.base, "seen": list(self.seen)[-50:]}, f, ensure_ascii=False)
        os.replace(tmp, self.store)

    def save_projects(self):
        with open(self.pstore, "w", encoding="utf-8") as f: json.dump(self.projects, f, ensure_ascii=False)

    # ---------- persistent media library + typed commands ----------
    def refresh_library_index(self):
        try:
            if not self.mh or not self.act: return 0
            raw = str(self.mh.listMedia(self.act))
            items = json.loads(raw or "[]")
            return self.library.refresh(items)
        except Exception as e:
            print("library index:", e)
            return 0

    def control_playback(self, action, value=None):
        """Pause/resume/restart/volume for whatever is currently playing (split-screen 'main' video, or the normal player)."""
        if not self.mh: return False, "التحكم بالوسائط متاح على أندرويد فقط"
        try:
            if action == "volume_delta":
                st = json.loads(str(self.mh.status(self.act)))
                value = max(0, min(100, int(st.get("vol", 50)) + int(value or 0)))
                action = "volume"
            if self.box_video and self.zvh is not None and action in ("pause", "resume", "volume", "restart"):
                if action == "restart": self.zvh.control(self.act, "main", "restart", 0)
                elif action == "volume": self.zvh.control(self.act, "main", "volume", int(value))
                else: self.zvh.control(self.act, "main", action, 0)
                return True, "تم"
            if action == "restart": self.mh.control(self.act, "seek", -1000000000)
            elif action == "volume": self.mh.control(self.act, "volume", int(value))
            else: self.mh.control(self.act, action, 0)
            return True, "تم"
        except Exception as e:
            return False, str(e)

    def run_text_command(self, text):
        cmd = parse_command(text)
        action = cmd.get("action")
        if action == "help": return True, command_help()
        if action == "hide": self.hidden = True; self.refresh(); return True, "تم إخفاء العرض"
        if action == "restore": self.hidden = False; self.refresh(); return True, "تمت استعادة العرض"
        if action == "stop_audio":
            if self.mh:
                try: self.mh.stopAudio()
                except Exception: pass
            return True, "تم إيقاف الصوت"
        if action == "stop_media": self.stop_media(); return True, "تم إيقاف الوسائط"
        if action == "refresh":
            n = self.refresh_library_index()
            return True, "تم تحديث فهرس المكتبة: %d ملف" % n
        if action == "stats":
            st = self.library.stats()
            return True, "المكتبة: %d ملف | صور: %d | فيديو: %d | صوت: %d" % (st['total'], st['image'], st['video'], st['audio'])
        if action == "alias":
            ok = self.library.set_alias(cmd.get('query', ''), cmd.get('alias', ''))
            return ok, ("تم حفظ الاسم البديل" if ok else "لم أجد ملفاً بهذا الاسم")
        if action == "pause":
            ok, msg = self.control_playback("pause"); return ok, ("تم الإيقاف المؤقت" if ok else msg)
        if action == "resume":
            ok, msg = self.control_playback("resume"); return ok, ("تم الاستئناف" if ok else msg)
        if action == "restart_media":
            ok, msg = self.control_playback("restart"); return ok, ("تمت إعادة التشغيل من البداية" if ok else msg)
        if action == "volume_up":
            ok, msg = self.control_playback("volume_delta", 15); return ok, ("تم رفع الصوت" if ok else msg)
        if action == "volume_down":
            ok, msg = self.control_playback("volume_delta", -15); return ok, ("تم خفض الصوت" if ok else msg)
        if action == "volume_set":
            ok, msg = self.control_playback("volume", cmd.get("value", 50)); return ok, ("تم ضبط الصوت" if ok else msg)
        if action == "next":
            b = self.base
            if not (b and b.get("kind") == "playlist"): return False, "لا توجد قائمة تشغيل نشطة"
            self.idx += 1; self.stage.render(self.current()); self.schedule_next(); return True, "التالي"
        if action == "prev":
            b = self.base
            if not (b and b.get("kind") == "playlist"): return False, "لا توجد قائمة تشغيل نشطة"
            self.idx -= 1; self.stage.render(self.current()); self.schedule_next(); return True, "السابق"
        rows = self.library.search(cmd.get('query', ''), cmd.get('kind'), newest=bool(cmd.get('newest')), limit=30)
        if action == "search":
            if not rows: return False, "لم يتم العثور على ملفات مطابقة"
            return True, "النتائج: " + "، ".join((r.get('alias') or r['name']) for r in rows[:8])
        if action == "play":
            if not rows: return False, "لم أجد الملف المطلوب. جرّب: تحديث المكتبة"
            item = rows[0]
            media = {"kind": item['kind'], "src": "gallery", "uri": item['uri'],
                     "name": item['name'], "loop": True}
            scene = {"bg": "#000000"}
            if item['kind'] == 'audio': scene['audio'] = media
            else: scene['visual'] = media
            self.prepare({"kind": "scene", "d": scene}, lambda c: self.set_base(c))
            return True, "جاري تشغيل: %s" % (item.get('alias') or item['name'])
        return False, command_help()

    # ---------- Python runner (paired sender only + local switch) ----------
    def _sync_py_button(self):
        on = bool(getattr(self, "settings", {}).get("allow_py"))
        self.py_button.text = shape("بايثون: مفتوح" if on else "بايثون: مغلق")
        self.py_button.background_color = H(TH.RED if on else TH.GREY)

    def toggle_py(self):
        self.settings["allow_py"] = not self.settings.get("allow_py"); self.save_settings(); self._sync_py_button()

    def show_py_output(self, name, res, secs):
        self.hide_py_output()
        mono = _fp("DejaVuSansMono.ttf")
        ov = FloatLayout()
        with ov.canvas.before:
            Color(0.04, 0.05, 0.07, 0.97); r = Rectangle(pos=ov.pos, size=ov.size)
        ov.bind(pos=lambda i, v: setattr(r, "pos", v), size=lambda i, v: setattr(r, "size", v))
        head = "%s  %s  (%.1fs)" % ("✔" if res["ok"] else "✘", name, res["secs"])
        ov.add_widget(lab(head, "18sp", "#7CFFB2" if res["ok"] else "#FF8A80", size_hint=(.9, .08),
                          pos_hint={"center_x": .5, "top": .99}, halign="left"))
        from kivy.uix.scrollview import ScrollView
        sv = ScrollView(size_hint=(.94, .78), pos_hint={"center_x": .5, "y": .1}, bar_width=dp(4))
        text = res["out"] or "(لا يوجد ناتج)"
        body = Label(text="\n".join(shape(l) for l in text.split("\n")), font_size="16sp", color=H("#E6EDF3"),
                     font_name=mono if os.path.exists(mono) else FONT, size_hint_y=None, halign="left", valign="top")
        body.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        body.bind(texture_size=lambda w, v: setattr(w, "height", v[1] + dp(12)))
        sv.add_widget(body); ov.add_widget(sv)
        close = Button(text=shape("إغلاق"), size_hint=(.3, .07), pos_hint={"center_x": .5, "y": .015},
                       background_normal="", background_color=(.25, .3, .38, 1), **F)
        close.bind(on_release=lambda *_: self.hide_py_output()); ov.add_widget(close)
        Window.add_widget(ov); self.py_overlay = ov
        if secs > 0: self._py_ev = Clock.schedule_once(lambda dt: self.hide_py_output(), secs)

    def hide_py_output(self):
        ev = getattr(self, "_py_ev", None)
        if ev: ev.cancel(); self._py_ev = None
        ov = getattr(self, "py_overlay", None)
        if ov is not None:
            try: Window.remove_widget(ov)
            except Exception: pass
            self.py_overlay = None

    def run_python(self, mid, d, finish):
        """Executes the script on a worker thread (the UI never blocks), shows the output, acknowledges with it."""
        if not self.settings.get("allow_py"):
            return finish(False, {"result": "تنفيذ بايثون مغلق: فعّله من شاشة جهاز العرض (زر بايثون)"})
        name = os.path.basename(str(d.get("name") or "script.py"))[:60] or "script.py"
        code = d.get("code"); proj = d.get("project")
        if mid in self._py_busy: return                    # the sender re-sent a late request: never run twice
        self._py_busy.add(mid)
        try: show = max(0, min(600, int(d.get("show", 30))))
        except (TypeError, ValueError): show = 30
        wd = os.path.join(self.user_data_dir, "pywork")
        def work():
            paths, limit, run_wd, run_name, src = (), pyrun.MAX_CODE, wd, name, code
            if proj:                                             # large script / project uploaded over Wi-Fi
                path, err = pyfiles.resolve_entry(self.pydir, proj, d.get("entry"))
                if err: res = {"ok": False, "out": err, "secs": 0.0, "timeout": False}
                else:
                    root = pyfiles.proj_dir(self.pydir, proj)
                    try:
                        with open(path, encoding="utf-8") as f: src = f.read()
                        run_name = os.path.relpath(path, root); paths = (root, os.path.dirname(path)); run_wd = root
                        limit = pyfiles.MAX_RUN_SOURCE
                        res = None
                    except (OSError, UnicodeDecodeError) as e:
                        res = {"ok": False, "out": "تعذر قراءة الملف: %s" % e, "secs": 0.0, "timeout": False}
            else: res = None
            if res is None: res = pyrun.run(src, run_name, d.get("timeout", pyrun.DEFAULT_TIMEOUT), run_wd, paths, limit)
            name_ = run_name
            def fin(dt):
                self._py_busy.discard(mid)
                if d.get("display", True): self.show_py_output(name_, res, show)
                finish(res["ok"], {"result": res["out"] or ("تم التنفيذ بنجاح (%.1fs)" % res["secs"])})
            Clock.schedule_once(fin, 0)
        threading.Thread(target=work, daemon=True).start()

    # ---------- BLE ----------
    def ack(self, mid, ok=True, extra=None, secure=False):
        try:
            env = self.sec.ack_envelope(mid, {"ok": ok, **(extra or {})}, secure)
            for p in fragment(env, self.ble.chunkSize()):
                self.ble.notifyData(p)
        except Exception as e:
            print("ack failed:", e)

    # ---------- V9: pairing screen + status ----------
    def show_pair(self, sas):
        from kivy.uix.button import Button
        self.hide_pair()
        ov = FloatLayout()
        with ov.canvas.before:
            Color(0, 0, 0, 0.93); r = Rectangle(pos=ov.pos, size=ov.size)
        ov.bind(pos=lambda i, v: setattr(r, "pos", v), size=lambda i, v: setattr(r, "size", v))
        ov.add_widget(lab("رمز الاقتران", "28sp", "#FFFFFF", size_hint=(1, .12), pos_hint={"x": 0, "y": .78}))
        ov.add_widget(lab(sas, "64sp", "#FFD54F", size_hint=(1, .22), pos_hint={"x": 0, "y": .5}))
        ov.add_widget(lab("قارن الرمز مع شاشة المرسل، وإن تطابقا اضغط قبول", "18sp", "#FFFFFF", size_hint=(1, .12), pos_hint={"x": 0, "y": .36}))
        for txt, col, hx, fn in (("قبول", (0, .6, .5, 1), .05, self.pair_accept), ("رفض", (.7, .1, .1, 1), .55, self.pair_decline)):
            b = Button(text=shape(txt), size_hint=(.4, .14), pos_hint={"x": hx, "y": .12}, background_normal="", background_color=col, **F)
            b.bind(on_release=lambda *_, fn=fn: fn()); ov.add_widget(b)
        Window.add_widget(ov); self.overlay = ov
        self._pair_ev = Clock.schedule_once(lambda dt: self.pair_decline(), SF.X.PAIR_WINDOW)

    def hide_pair(self):
        if self._pair_ev: self._pair_ev.cancel(); self._pair_ev = None
        if self.overlay is not None:
            try: Window.remove_widget(self.overlay)
            except Exception: pass
            self.overlay = None

    def pair_accept(self):
        if self.sec.accept():
            Clock.schedule_once(lambda dt: self.hide_pair(), 1.0)       # the sender will now confirm and finish

    def pair_decline(self): self.sec.decline(); self.hide_pair()

    def handle_pair(self, kind, mid, d):
        if kind == "pair_begin":
            ok, body, sas = self.sec.begin(d)
            if ok: self.show_pair(sas)
            return self.ack(mid, ok, body)
        st, body = self.sec.confirm(d)
        if st == "ok":
            self.hide_pair()
            return self.ack(mid, True, {"result": "تم الاقتران", "ip": self._ip(), "port": PORT, "token": self.token, "rid": self.rid}, secure=True)
        if st != "pending": self.hide_pair()
        self.ack(mid, False, body)

    def _ip(self):
        try: return str(self.mh.localIp())
        except Exception: return ""

    def battery(self):
        try:
            from jnius import autoclass
            i = self.act.registerReceiver(None, autoclass("android.content.IntentFilter")(autoclass("android.content.Intent").ACTION_BATTERY_CHANGED))
            return battery_from(i.getIntExtra("level", -1), i.getIntExtra("scale", 100), i.getIntExtra("status", -1))
        except Exception: return {"level": -1, "charging": False}

    def status_text(self):
        import shutil
        try: free = shutil.disk_usage(self.rdir).free
        except Exception: free = 0
        ble = ""
        try: ble = str(self.ble.getState())
        except Exception: pass
        return status_line({"battery": self.battery(), "free": free, "paired": self.sec.paired, "ble": ble})

    def poll(self, dt):
        for _ in range(20):
            raw = self.ble.poll()
            if raw is None: return
            try:
                msg = self.ra.feed(to_bytes(raw))
                if msg: self.handle(msg)
            except Exception:
                import crashguard, traceback; crashguard.record("handle failed:\n" + traceback.format_exc())

    def handle(self, m):
        kind, pl = self.sec.route(m)                     # V9: encryption / pairing gate (open mode = unchanged)
        if kind == "drop": return
        if kind == "plain": return self.ack(m["id"], pl.get("ok", False), {k: v for k, v in pl.items() if k not in ("id", "ok")})
        if kind in ("pair_begin", "pair_confirm"): return self.handle_pair(kind, *pl)
        m, secure = pl
        mid, t, d = m["id"], m["t"], m.get("d", {})
        if not isinstance(d, dict):
            self.ack(mid, False, {"result": "بنية الأمر غير صالحة"}, secure=secure); return
        if mid in self.seen: self.ack(mid, secure=secure); return
        def finish(ok=True, extra=None):
            if ok and t != "hello": self.seen.add(mid)
            self.ack(mid, ok, extra, secure=secure)
        if t == "hello":
            return finish(True, {"ip": self._ip(), "port": PORT, "token": self.token, "rid": self.rid, "paired": self.sec.paired,
                                 "screen": [int(Window.width), int(Window.height)]})
        if t == "status":
            return finish(True, {"result": self.status_text()})
        if t == "unpair":
            if not secure: return finish(False, {"result": "يتطلب اتصالاً مشفراً"})
            finish(True, {"result": "تم إلغاء الاقتران"}); self.sec.unpair(); return
        if t == "run_py":
            return self.run_python(mid, d, finish)
        if t == "command":
            ok, result = self.run_text_command(str(d.get("text", "")))
            return finish(ok, {"result": result})
        if t in ("apply_scene", "apply_design", "apply_playlist"):
            kind = {"apply_scene": "scene", "apply_design": "design", "apply_playlist": "playlist"}[t]
            return self.prepare({"kind": kind, "d": d}, lambda c: (self.set_base(c), finish()))
        if t == "zone_set":
            z = Z.valid_zone_command(d)
            if not z: return finish(False, {"result": "أمر المنطقة غير صالح"})
            def zone_ready(c):
                ok, extra = self.set_zone(c["d"]["zones"][0]); finish(ok, extra)
            return self.prepare({"kind": "scene", "d": {"zones": [z]}}, zone_ready)
        if t == "zone_ctl":
            c = Z.valid_zone_control(d)
            if not c: return finish(False, {"result": "أمر التحكم غير صالح"})
            ok, extra = self.control_zone(*c); return finish(ok, extra)
        if t == "store_project":
            def stored(c):
                self.projects[str(d.get("id"))] = {"name": d.get("name", ""), "scenes": c["d"].get("scenes", []),
                                                   "secs": d.get("secs", 10)}
                self.save_projects(); finish()
            return self.prepare({"kind": "playlist", "d": d}, stored)
        if t == "play_project":
            p = self.projects.get(str(d.get("id")))
            if not p: return finish(False)
            self.set_base({"kind": "playlist", "d": {"scenes": p["scenes"], "secs": p["secs"], "loop": True}})
            return finish()
        if t == "media":
            act = str(d.get("action", ""))
            if act not in ("toggle", "pause", "resume", "seek", "volume", "status") or not self.mh:
                return finish(False, {"result": "أمر تشغيل غير معروف"})
            if self.box_video and self.zvh is not None and act in ("pause", "resume", "seek", "volume"):
                try:
                    if act == "seek": self.zvh.control(self.act, "main", "restart", 0)
                    elif act == "volume":
                        v = clamp_volume(d.get("value"))
                        if v is None: return finish(False, {"result": "قيمة الصوت غير صالحة"})
                        self.zvh.control(self.act, "main", "volume", v)
                    else: self.zvh.control(self.act, "main", act, 0)
                except Exception as e: return finish(False, {"result": str(e)})
                return finish(True, {"media": "{}"})
            try:
                if act == "status": st = str(self.mh.status(self.act))
                elif act == "volume":
                    v = clamp_volume(d.get("value"))
                    if v is None: return finish(False, {"result": "قيمة الصوت غير صالحة"})
                    st = str(self.mh.control(self.act, act, v))
                else: st = str(self.mh.control(self.act, act, int(d.get("value", 0) or 0)))
            except Exception as e: return finish(False, {"result": str(e)})
            return finish(True, {"media": st})
        if t == "set_bg":
            kind = str(d.get("kind", "none"))
            if kind == "fit":
                fb = self.settings.get("fixed_bg")
                if fb and fb.get("kind") == "image" and d.get("fit") in ("cover", "contain", "fill"):
                    fb["fit"] = d["fit"]; self.save_settings(); self.refresh()
                return finish(True, {"result": "تم تحديث ملاءمة الخلفية"})
            if kind == "color":
                col = d.get("color")
                if not (isinstance(col, str) and len(col) == 7 and col[0] == "#"): return finish(False, {"result": "لون غير صالح"})
                self.settings["fixed_bg"] = {"kind": "color", "color": col.upper()}
            elif kind == "image":
                m = {"kind": "image", "src": "gallery" if d.get("src") == "gallery" else "upload",
                     "name": os.path.basename(str(d.get("name", ""))), "uri": str(d.get("uri", ""))}
                def done(c):
                    nm = c["d"]["visual"].get("name", "")
                    if self.media_path({"name": nm}):
                        self.settings["fixed_bg"] = {"kind": "image", "name": nm, "fit": d.get("fit") if d.get("fit") in ("cover", "contain", "fill") else "cover"}
                        self.save_settings(); self.refresh()
                self.prepare({"kind": "scene", "d": {"visual": m}}, done)
                return finish(True, {"result": "تم تعيين صورة الخلفية"})
            else:
                self.settings.pop("fixed_bg", None)
            self.save_settings(); self.refresh()
            return finish(True, {"result": "تم تحديث الخلفية الثابتة"})
        if t == "layers":
            b = self.base
            if not (b and b.get("kind") == "scene") or self.hidden or self.emerg:
                return finish(False, {"result": "أرسل المشهد أولاً"})
            layers = d.get("layers") if isinstance(d.get("layers"), list) else []
            self.install_fonts(d.get("fonts"))
            def apply(c):
                b["d"]["layers"] = c["d"]["layers"]; self.save(); self.update_layers(b["d"]["layers"])
            self.prepare({"kind": "scene", "d": {"layers": layers}}, apply)
            return finish(True, {"result": "تم تحديث النصوص والصور"})
        if t == "layer":
            cmd = S.valid_layer_command(d)
            lv = getattr(self.stage, "lv", None)
            ok = bool(cmd and lv and lv.control(*cmd))
            return finish(ok, {"result": "تم" if ok else "الطبقة غير موجودة أو الإجراء غير معروف"})
        if t == "brightness":
            try: lv = float(d.get("level", -1))
            except (TypeError, ValueError): return finish(False, {"result": "قيمة غير صالحة"})
            lv = -1.0 if lv < 0 else max(0.02, min(1.0, lv))
            self.settings["brightness"] = lv; self.save_settings(); set_brightness(lv)
            return finish(True, {"result": "السطوع: " + ("تلقائي" if lv < 0 else "%d%%" % round(lv * 100))})
        if t == "transition":
            raw_mode = str(d.get("mode", "none"))
            mode = TPL.normalize_transition(raw_mode)
            if raw_mode != mode: return finish(False, {"result": "انتقال غير معروف"})
            self.settings["transition"] = mode; self.save_settings()
            return finish(True, {"result": "الانتقال: " + mode})
        if t == "clear": self.base = None; self.hidden = False; self.emerg = None; self.save(); self.refresh()
        elif t == "hide": self.hidden = True; self.refresh()
        elif t == "restore": self.hidden = False; self.emerg = None; self.refresh()
        elif t == "reload": self.refresh()
        elif t in ("next", "prev"):
            self.idx += 1 if t == "next" else -1; self.stage.render(self.current()); self.schedule_next()
        elif t == "emergency":
            self.emerg = {"kind": "scene", "d": {"bg": d.get("bg", "#B71C1C"), "text": {
                "msgs": [d.get("text", "")], "color": d.get("color", "#FFFFFF"), "size": d.get("size", 64),
                "mode": "blink", "speed": 5}}}
            self.refresh()
            if self._em: self._em.cancel(); self._em = None
            try: secs = int(d.get("seconds", 0) or 0)
            except (TypeError, ValueError): secs = 0
            if secs > 0: self._em = Clock.schedule_once(lambda dt: self.end_emergency(), secs)
        elif t == "emergency_off": self.end_emergency()
        elif t != "ping": return finish(False)
        finish()

    def end_emergency(self): self.emerg = None; self.refresh()

ReceiverApp().run()
