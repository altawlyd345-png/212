"""BLE Remote - SENDER v3.
Edit / save / preview are local. The Receiver changes only via an explicit, confirmed send."""
import copy, glob, hashlib, http.client, json, math, os, shutil, threading, time
from urllib.parse import quote
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle, RoundedRectangle, Line, Ellipse, PushMatrix, PopMatrix, Rotate
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.colorpicker import ColorPicker
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import AsyncImage, Image
from kivy.uix.label import Label
from kivy.uix.screenmanager import ScreenManager, Screen, NoTransition, FadeTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex as H
import theme as TH
from theme import Popup, Slider, Spinner, SpinnerOption, TextInput, ToggleButton, RoundBtn, TRANSP
from protocol import Reassembler, encode, fragment, shape, to_bytes, dyn_text
from store import Store
import transfer
import studio as S
import secure_flow as SF
from layers_view import LayersView, EMOJI_RE, EMOJI_FONT
import mediaplan
import workspace_model as WM
import zones as ZN

HERE = os.path.dirname(os.path.abspath(__file__))
def _fp(n): return os.path.join(HERE, "fonts", n)
# DejaVu first: it has Arabic joined forms AND Latin letters / brackets / dashes (Noto Naskh has Arabic only -> boxes).
APP_FONT = TH.pick_font(next((p for p in (_fp("DejaVuSans.ttf"), _fp("Amiri-Regular.ttf"), _fp("NotoNaskhArabic-Regular.ttf")) if os.path.exists(p)), _fp("DejaVuSans.ttf")))
BLUE, DARK, GREY, RED, GREEN = TH.ACCENT, TH.BG, TH.GREY, TH.RED, TH.GREEN
BASE_BLUE = BLUE
LOCATION = "android.permission.ACCESS_FINE_LOCATION"
PERMS = ["android.permission.BLUETOOTH_CONNECT", "android.permission.BLUETOOTH_SCAN", LOCATION]   # Android 12+ (API 31+)
PERMS_LEGACY = [LOCATION]       # Android 10/11 (e.g. Galaxy A11): BLUETOOTH_SCAN/CONNECT do not exist, scanning needs Location
COLORS = {"أسود": "#000000", "أبيض": "#FFFFFF", "أزرق": "#1565C0", "أحمر": "#D32F2F",
          "أخضر": "#2E7D32", "أصفر": "#FDD835", "برتقالي": "#EF6C00"}
STATES = {"idle": "غير متصل", "scanning": "جاري البحث...", "connecting": "جاري الاتصال...",
          "ready": "متصل ✔", "disconnected": "انقطع الاتصال", "bt_off": "فعّل البلوتوث",
          "no_service": "الجهاز لا يحتوي الخدمة", "scan_failed": "فشل البحث",
          "perm_denied": "امنح صلاحية الموقع / الأجهزة القريبة للتطبيق", "location_off": "فعّل خدمة الموقع (GPS) ثم أعد الاتصال",
          "error": "خطأ بلوتوث - أعد الاتصال"}
F = {"font_name": APP_FONT} if os.path.exists(APP_FONT) else {}
ALIGN = {"يمين": "right", "وسط": "center", "يسار": "left"}
MODES = {"ثابت": "static", "شريط أخبار أفقي": "ticker_h", "شريط عمودي": "ticker_v", "وميض": "blink",
         "كتابة تدريجية": "typewriter", "ظهور تدريجي": "fade", "ظهور واختفاء": "fade_loop",
         "تلوين تلقائي (قوس قزح)": "color_cycle"}
TDIRS = {"حركة من اليمين لليسار": "r2l", "حركة من اليسار لليمين": "l2r"}
KINDS = {"image": "صورة", "video": "فيديو", "audio": "صوت"}
TYPES = {"run_py": "تنفيذ بايثون", "set_bg": "خلفية المستقبل الثابتة", "layers": "تحديث النصوص والصور", "layer": "التحكم بطبقة", "apply_scene": "عرض مشهد", "apply_design": "عرض تصميم", "apply_playlist": "قائمة تشغيل", "clear": "مسح الشاشة",
         "hide": "إخفاء", "restore": "استعادة العرض", "ping": "اختبار اتصال", "reload": "إعادة تحميل",
         "next": "التالي", "prev": "السابق", "emergency": "رسالة طوارئ", "emergency_off": "إيقاف الطوارئ",
         "hello": "اتصال", "pair_begin": "اقتران", "pair_confirm": "تأكيد الاقتران", "status": "حالة جهاز العرض", "unpair": "إلغاء الاقتران", "brightness": "السطوع", "media": "تحكم بالتشغيل", "transition": "انتقال المشاهد", "store_project": "تجهيز مشروع", "play_project": "تشغيل مشروع", "command": "أمر نصي للمستقبل"}
TRANS = {"بدون": "none", "تلاشي": "fade", "انزلاق لليسار": "slide_left",
         "انزلاق لليمين": "slide_right", "انزلاق للأعلى": "slide_up",
         "انزلاق للأسفل": "slide_down", "تكبير": "zoom"}
ZONE_SETS = [
    ("عمودان متساويان", [(0, 0, .5, 1), (.5, 0, .5, 1)]),
    ("صفان متساويان", [(0, 0, 1, .5), (0, .5, 1, .5)]),
    ("أربع مناطق", [(0, 0, .5, .5), (.5, 0, .5, .5), (0, .5, .5, .5), (.5, .5, .5, .5)]),
    ("ست مناطق", [(0, 0, 1/3, .5), (1/3, 0, 1/3, .5), (2/3, 0, 1/3, .5),
                   (0, .5, 1/3, .5), (1/3, .5, 1/3, .5), (2/3, .5, 1/3, .5)]),
    ("ثلاثة أعمدة", [(0, 0, 1/3, 1), (1/3, 0, 1/3, 1), (2/3, 0, 1/3, 1)]),
    ("رئيسية مع شريط جانبي", [(0, 0, .68, 1), (.68, 2/3, .32, 1/3), (.68, 1/3, .32, 1/3), (.68, 0, .32, 1/3)]),
    ("رأس ووسط وتذييل", [(0, .86, 1, .14), (0, .14, 1, .72), (0, 0, 1, .14)]),
]
PICK_REQ = 7711

def human(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB": return ("%d %s" % (n, u)) if u == "B" else ("%.1f %s" % (n, u))
        n /= 1024

def T(s): return shape(s)
def pick(d, text, default):
    return next((v for k, v in d.items() if T(k) == text), default)

def L(text, h=None, **kw):
    kw = {**F, "color": TH.TEXT_RGBA, "halign": "center", "valign": "middle", **kw}
    l = Label(text=T(text), **kw)
    l.bind(size=lambda i, v: setattr(i, "text_size", v))
    if h: l.size_hint_y = None; l.height = dp(h)
    return l

def fit_label_width(w, pad=8):
    """Shrink a Label/Button font until its single-line text fits the widget width (never grows past the size it had before
    shrinking). Fixes words piling up on top of each other when many buttons share one row."""
    st = {"orig": None}; busy = [False]
    def fix(*a):
        if busy[0]: return
        avail = w.width - dp(pad); tw = w.texture_size[0]
        if avail < dp(12) or tw <= 0: return
        busy[0] = True
        try:
            if tw > avail:
                if st["orig"] is None: st["orig"] = float(w.font_size)
                w.font_size = max(dp(8), w.font_size * avail / tw * 0.97)
            elif st["orig"] is not None and tw < avail * 0.85:
                nf = min(st["orig"], w.font_size * 1.06)
                w.font_size = nf
                if nf >= st["orig"] - 0.01: st["orig"] = None
        finally: busy[0] = False
    w.bind(texture_size=fix, width=fix)
    return w

def B(text, cb, color=None, h=48, wx=None):
    color = color or BLUE
    b = RoundBtn(text=T(text), background_normal="", background_color=H(color), size_hint_y=None, height=dp(h), **F)
    b.halign = "center"; b.valign = "middle"
    fit_label_width(b)
    if wx: b.size_hint_x = wx
    b.bind(on_release=lambda *_: cb()); return b

def _vis(text):
    """Visual (joined, right-to-left) form of typed text; the field itself keeps the raw text."""
    try:
        if not isinstance(text, str) or not any("\u0600" <= c <= "\u06FF" for c in text): return text
        if any("\uFB50" <= c <= "\uFEFF" for c in text): return text   # already shaped
        return "\n".join(shape(line) for line in text.split("\n"))
    except Exception:
        return text

try: Window.softinput_mode = "below_target"      # keep the focused field visible above the keyboard
except Exception: pass

def _has_ar(t):
    return isinstance(t, str) and any("\u0600" <= c <= "\u06FF" for c in t)

class ArTextInput(TextInput):
    """TextInput that joins Arabic letters when drawing (Kivy does no shaping by itself).
    Joined + right-to-left drawing breaks Kivy's pixel<->character mapping, so for Arabic lines the caret position
    and the tap position are computed here (logical prefix i sits at the right end: x = lineWidth - width(prefix))."""
    def __init__(self, **kw):
        kw.setdefault("write_tab", False)
        if hasattr(TextInput, "keyboard_suggestions"): kw.setdefault("keyboard_suggestions", False)   # keyboard autocorrect breaks Backspace
        super().__init__(**kw)
    def _to_end(self, *a):
        try:
            self.cancel_selection()
            self.cursor = self.get_cursor_from_index(len(self.text))
        except Exception: pass
    def on_touch_down(self, touch):
        was = self.focus
        r = super().on_touch_down(touch)
        if r and not was and self.focus and self.collide_point(*touch.pos):
            Clock.schedule_once(self._to_end, 0)          # first tap: caret at the end; later taps place it where you tap
        return r
    def _ar_line(self, row):
        try:
            line = self._lines[int(row)]
            return line if _has_ar(line) and len(line) <= 300 else None
        except Exception: return None
    def _w(self, s): return self._get_text_width(s, self.tab_width, self._label_cached)
    def cursor_offset(self):
        line = self._ar_line(self.cursor_row)
        if line is None: return super().cursor_offset()
        try: return self._w(line) - (self._w(line[:int(self.cursor_col)]) if self.cursor_col else 0)
        except Exception: return super().cursor_offset()
    def get_cursor_from_xy(self, x, y):
        col, row = super().get_cursor_from_xy(x, y)
        line = self._ar_line(row)
        if line is None: return col, row
        try:
            W = self._w(line); pad = self.padding
            inner = self.width - pad[0] - pad[2]; ha = getattr(self, "halign", "left")
            shift = (inner - W) if ha == "right" else ((inner - W) / 2.0 if ha == "center" else 0.0)
            rel = x - self.x - pad[0] + self.scroll_x - shift
            best, bd = len(line), None
            for i in range(len(line) + 1):
                d = abs(rel - (W - (self._w(line[:i]) if i else 0)))
                if bd is None or d < bd: best, bd = i, d
            return best, row
        except Exception: return col, row
    if hasattr(TextInput, "_create_line_label"):
        def _create_line_label(self, text, hint=False):
            return super()._create_line_label(text if (hint or self.password) else _vis(text), hint)
    if hasattr(TextInput, "_get_text_width"):
        def _get_text_width(self, text, *a, **k):
            return super()._get_text_width(text if self.password else _vis(text), *a, **k)

def _patch_core_label():
    """Safety net: every Kivy text render goes through core Label.text, so join Arabic there too
    (covers TextInput on any Kivy version). Already-shaped text is left untouched by _vis()."""
    try:
        from kivy.core.text import LabelBase
        if getattr(LabelBase, "_ar_patched", False): return
        prop = LabelBase.__dict__.get("text")
        if not isinstance(prop, property) or prop.fget is None: return
        fget, fset, doc = prop.fget, prop.fset, prop.__doc__
        def _get(self):
            t = fget(self)
            return _vis(t) if isinstance(t, str) else t
        LabelBase.text = property(_get, fset, None, doc)
        if isinstance(LabelBase.__dict__.get("label"), property): LabelBase.label = LabelBase.text
        LabelBase._ar_patched = True
    except Exception:
        pass
_patch_core_label()

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")

class NumInput(TextInput):
    """Single-line number field: accepts Arabic-Indic digits, minus and a decimal point; selects all on focus."""
    def __init__(self, **kw):
        kw.setdefault("multiline", False); kw.setdefault("write_tab", False); kw.setdefault("size_hint_y", None)
        kw.setdefault("height", dp(44)); kw.setdefault("halign", "center")
        if hasattr(TextInput, "keyboard_suggestions"): kw.setdefault("keyboard_suggestions", False)
        super().__init__(**{**F, **kw})
        self.bind(focus=lambda i, f: Clock.schedule_once(lambda dt: self.select_all(), 0.05) if f else None)
    def insert_text(self, substring, from_undo=False):
        sub = substring.translate(_DIGITS).replace(",", ".")
        sub = "".join(c for c in sub if c in "0123456789.-")
        return super().insert_text(sub, from_undo=from_undo)

def fmt_num(v):
    t = ("%.2f" % float(v)).rstrip("0").rstrip(".")
    return t if t not in ("", "-0") else "0"

def TI(text="", hint="", ml=False, h=44, **kw):
    if hasattr(TextInput, "halign"): kw.setdefault("halign", "right")
    return ArTextInput(text=text, hint_text=T(hint) if hint else "", multiline=ml, size_hint_y=None,
                     height=dp(h), **{**F, **kw})

def popup(title, content, size=(0.94, 0.8)):
    p = Popup(title=T(title), content=content, size_hint=size, title_font=APP_FONT if F else "Roboto")
    p.open(); return p

def confirm(msg, yes):
    box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
    box.add_widget(L(msg))
    row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
    p = popup("تأكيد", box, (0.9, 0.4))
    row.add_widget(B("إلغاء", p.dismiss, GREY))
    row.add_widget(B("تأكيد", lambda: (p.dismiss(), yes()), GREEN))
    box.add_widget(row)

class SpOpt(SpinnerOption):
    def __init__(self, **kw):
        kw.setdefault("font_name", APP_FONT); super().__init__(**kw)

def SP(text, values, **kw):
    return Spinner(text=text, values=values, option_cls=SpOpt, size_hint_y=None, height=dp(44), **{**F, **kw})

SWATCH = ["#000000", "#FFFFFF", "#1565C0", "#D32F2F", "#2E7D32", "#FDD835", "#EF6C00"]

def pick_color(title, current, cb):
    box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
    p = popup(title, box, (0.96, 0.92))
    cp = ColorPicker(color=H(current))
    sw = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
    for c in SWATCH:
        sw.add_widget(RoundBtn(background_color=H(c),
                             on_release=lambda x, c=c: setattr(cp, "color", H(c))))
    hx = TI(hint="أو اكتب رمز اللون مثل #FF0000", h=40)
    def ok():
        t = hx.text.strip(); val = None
        if len(t) == 7 and t[0] == "#":
            try: int(t[1:], 16); val = t.upper()
            except ValueError: val = None
        if not val: val = "#%02X%02X%02X" % tuple(int(round(x * 255)) for x in cp.color[:3])
        p.dismiss(); cb(val)
    row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
    row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("اعتماد اللون", ok, GREEN))
    for w in (cp, sw, hx, row): box.add_widget(w)

V8_IN = {"بدون": "none", "تلاشي": "fade", "انزلاق لليمين": "slide_right", "انزلاق لليسار": "slide_left",
         "انزلاق من الأسفل": "slide_up", "انزلاق من الأعلى": "slide_down",
         "تكبير": "zoom_in", "تصغير": "zoom_out", "كتابة حرف بحرف": "typewriter", "ظهور كلمة بكلمة": "word", "ارتداد": "bounce"}
V8_OUT = {"بدون": "none", "تلاشي": "fade", "انزلاق لليمين": "slide_right", "انزلاق لليسار": "slide_left",
          "انزلاق للأعلى": "slide_up", "انزلاق للأسفل": "slide_down", "تصغير": "zoom_out"}
IMG_IN = {k: v for k, v in V8_IN.items() if v not in ("typewriter", "word")}
V8_MODE = {"مستمر": "continuous", "متتابع": "sequential", "ثابت": "static"}
V8_DIR = {"من اليمين لليسار": "rtl", "من اليسار لليمين": "ltr"}
V8_ALIGN = {"يمين": "right", "وسط": "center", "يسار": "left"}
V8_SEP = {"✦": "  ✦  ", "|": "  |  ", "●": "  ●  ", "◆": "  ◆  ", "★": "  ★  ", "—": "  —  ", "مسافة": "      "}
import fontlib
BUNDLED = fontlib.bundled()
V8_FONT = dict([("الافتراضي", "")] + [(n, n) for n in BUNDLED])

def scroll_grid(parent):
    sv = ScrollView(bar_width=dp(3), bar_color=(.6, .7, 1, .45), bar_inactive_color=(.6, .7, 1, .15)); g = GridLayout(cols=1, size_hint_y=None, spacing=dp(6))
    g.bind(minimum_height=g.setter("height")); sv.add_widget(g); parent.add_widget(sv); return g

ICONS = {"content": "▤", "text_manager": "✎", "design_hub": "✦", "emergency": "⚠", "zones": "▦", "designer": "◈", "text": "✍",
         "fonts": "Aa", "memos": "☰", "media": "▶", "commands": "⌨", "pyrun": "🐍", "remote": "⇄", "templates": "❖", "playlists": "♪",
         "sched": "☑", "news": "✉", "tplv8": "◉", "scenes_v8": "★", "devices": "☎", "rbrowser": "☁", "files": "▣",
         "pad": "✪", "projects": "⚑", "backup": "⬇", "settings": "⚙", "pages": "☷"}
PAGE_GROUPS = (("المحتوى", ("content", "text_manager", "memos", "media", "pages", "projects", "playlists", "sched", "scenes_v8")),
               ("التصميم", ("design_hub", "designer", "text", "news", "tplv8", "templates", "zones", "fonts")),
               ("التحكم والعرض", ("remote", "commands", "pyrun", "emergency", "pad")),
               ("الأجهزة", ("devices", "rbrowser", "files")),
               ("النظام", ("backup", "settings")))
HIDDEN_PAGES = ("touch", "live", "voice")          # placeholders that are not implemented yet: kept registered, not shown

def SEC(text):
    """Small accent-coloured section heading."""
    return L(text, 32, color=TH.ACCENT_SOFT_RGBA, font_size="14sp", halign="right")

def summary(sc):
    msgs = [m for m in (sc.get("text") or {}).get("msgs", []) if str(m).strip()]
    s = (str(msgs[0])[:24] if msgs else "بدون نص")
    extra = [KINDS[sc[k]["kind"]] for k in ("visual", "audio") if sc.get(k) and sc[k].get("kind") in KINDS]
    return s + ("  +" + " + ".join(extra) if extra else "")

class Page(Screen):
    def __init__(self, app, key, title):
        super().__init__(name=key)
        self.app = app
        root = BoxLayout(orientation="vertical", padding=[dp(12), dp(10), dp(12), dp(10)], spacing=dp(8))
        hdr = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(8))
        hdr.add_widget(B("‹  رجوع", lambda: app.go("home"), GREY, 44, 0.3))
        hdr.add_widget(L(title, font_size="19sp"))
        root.add_widget(hdr)
        rule = Widget(size_hint_y=None, height=dp(1))
        with rule.canvas:
            Color(*H(TH.BORDER)); _rr = Rectangle(pos=rule.pos, size=rule.size)
        rule.bind(pos=lambda i, v: setattr(_rr, "pos", v), size=lambda i, v: setattr(_rr, "size", v))
        root.add_widget(rule)
        self.body = BoxLayout(orientation="vertical", spacing=dp(8))
        root.add_widget(self.body)
        self.add_widget(root)
    def on_pre_enter(self, *a): self.refresh()
    def refresh(self): pass

# ---------- generic list pages ----------
class ListPage(Page):
    def __init__(self, app, key, title, col, fields, send=None, extra=None):
        super().__init__(app, key, title)
        self.col, self.fields, self.send, self.extra = col, fields, send, extra
        self.q = TI(hint="بحث بالاسم أو المحتوى")
        self.q.bind(text=lambda *_: self.refresh())
        self.body.add_widget(self.q)
        self.lst = scroll_grid(self.body)
        self.body.add_widget(B("+ جديد", lambda: self.edit({})))

    def refresh(self):
        self.lst.clear_widgets()
        for it in self.app.store.items(self.col, self.q.text):
            row = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(4), padding=dp(7))
            TH.paint(row, TH.SURFACE, 14, TH.BORDER)
            row.add_widget(L(("★ " if it.get("fav") else "") + it.get("name", "؟"), halign="right"))
            row.add_widget(B("★", lambda i=it: self.fav(i), GREY, 44, 0.12))
            row.add_widget(B("تعديل", lambda i=it: self.edit(i), GREY, 44, 0.25))
            row.add_widget(B("نسخ", lambda i=it: self.dup(i), GREY, 44, 0.2))
            row.add_widget(B("حذف", lambda i=it: self.rm(i), RED, 44, 0.2))
            if self.extra: row.add_widget(B(self.extra[0], lambda i=it: self.extra[1](i), BLUE, 44, 0.25))
            if self.send: row.add_widget(B("إرسال", lambda i=it: self.send(i), GREEN, 44, 0.25))
            self.lst.add_widget(row)

    def fav(self, it): it["fav"] = not it.get("fav"); self.app.store.put(self.col, it); self.refresh()
    def dup(self, it):
        c = copy.deepcopy(it); c.pop("id", None); c["name"] = it.get("name", "") + " (نسخة)"
        self.app.store.put(self.col, c); self.refresh()
    def rm(self, it): confirm("حذف نهائي؟", lambda: (self.app.store.delete(self.col, it["id"]), self.refresh()))

    def edit(self, it):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        ins = {}
        for key, label, ml in self.fields:
            box.add_widget(L(label, 22))
            ins[key] = TI(it.get(key, ""), ml=ml, h=150 if ml else 44)
            box.add_widget(ins[key])
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        p = popup("تحرير", box)
        def save():
            n = dict(it); n.update({k: v.text for k, v in ins.items()})
            if not n.get("name", "").strip(): n["name"] = "بدون اسم"
            self.app.store.put(self.col, n); p.dismiss(); self.refresh()
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("حفظ (لا يرسل)", save, BLUE))
        box.add_widget(row)

# ---------- draggable text placement preview ----------
class TextPositionPreview(FloatLayout):
    """A normalized preview canvas; drag the text block to choose its screen position."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.position = {"x": 0.10, "y": 0.25, "w": 0.80, "h": 0.50}
        self.label = Label(text="", size_hint=(self.position["w"], self.position["h"]),
                           pos_hint={"x": self.position["x"], "y": self.position["y"]},
                           halign="center", valign="middle", **F)
        self.label.bind(size=lambda i, v: setattr(i, "text_size", v))
        with self.canvas.before:
            self.bg_color = Color(*H("#FFFFFF")); self.bg_rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)
        self.add_widget(self.label)

    def _update_bg(self, *args):
        self.bg_rect.pos, self.bg_rect.size = self.pos, self.size

    def set_position(self, x, y):
        self.position["x"] = max(0.0, min(1.0 - self.position["w"], float(x)))
        self.position["y"] = max(0.0, min(1.0 - self.position["h"], float(y)))
        self.label.pos_hint = {"x": self.position["x"], "y": self.position["y"]}

    def on_touch_down(self, touch):
        if self.label.collide_point(*touch.pos) and self.collide_point(*touch.pos):
            touch.grab(self)
            self._move_to(touch)
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self:
            self._move_to(touch)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            return True
        return super().on_touch_up(touch)

    def _move_to(self, touch):
        if self.width <= 0 or self.height <= 0: return
        x = (touch.x - self.x) / self.width - self.position["w"] / 2
        y = (touch.y - self.y) / self.height - self.position["h"] / 2
        self.set_position(x, y)

# ---------- Text Studio (text + display mode + image/video/audio) ----------
class TextStudio(Page):
    def __init__(self, app):
        super().__init__(app, "text", "استوديو النصوص")
        self.fgc, self.bgc_ = "#000000", "#FFFFFF"
        self.media = {"visual": None, "audio": None}
        sv = ScrollView(); g = GridLayout(cols=1, size_hint_y=None, spacing=dp(6))
        g.bind(minimum_height=g.setter("height")); sv.add_widget(g); self.body.add_widget(sv)
        def row(h=44):
            r = BoxLayout(size_hint_y=None, height=dp(h), spacing=dp(4)); g.add_widget(r); return r
        self.inp = TI(hint="اكتب النص هنا (عربي وإنجليزي)", ml=True, h=110); g.add_widget(self.inp)
        self.inp.bind(text=lambda *_: self.preview())
        self.multi = ToggleButton(text=T("كل سطر رسالة مستقلة (تتبدل تلقائياً)"), size_hint_y=None, height=dp(40), **F)
        g.add_widget(self.multi)
        r = row()
        self.size_in = TI("48", input_filter="int", h=44, size_hint_x=.2); self.size_in.bind(text=lambda *_: self.preview())
        self.fgb = B("لون النص", lambda: pick_color("لون النص", self.fgc, self.set_fg), GREY, 44)
        self.bgb = B("لون الخلفية", lambda: pick_color("لون الخلفية", self.bgc_, self.set_bg), BLUE, 44)
        self.align = SP(T("وسط"), [T(k) for k in ALIGN], size_hint_x=.25); self.align.bind(text=lambda *_: self.preview())
        for w in (self.size_in, self.fgb, self.bgb, self.align): r.add_widget(w)
        r = row()                                  # font size (+/-) and font style: both are sent to the Receiver
        r.add_widget(B("A−", lambda: self.bump_size(-6), GREY, 44, .18)); r.add_widget(B("A+", lambda: self.bump_size(6), GREY, 44, .18))
        self.font_sp = SP(T("الافتراضي"), [T(k) for k in V8_FONT])
        self.font_sp.bind(text=lambda *_: self.preview()); r.add_widget(self.font_sp)
        r = row()
        self.mode = SP(T("ثابت"), [T(k) for k in MODES])
        self.tdir = SP(T("حركة من اليمين لليسار"), [T(k) for k in TDIRS])
        r.add_widget(self.mode); r.add_widget(self.tdir)
        r = row()
        self.speed = Slider(min=1, max=10, value=5, step=1)
        self.hold = TI("5", input_filter="int", h=44, size_hint_x=.2)
        r.add_widget(L("المدة بالثواني", size_hint_x=.3)); r.add_widget(self.hold)
        r.add_widget(L("السرعة", size_hint_x=.2)); r.add_widget(self.speed)
        r = row()
        for k in ("image", "video", "audio"):
            r.add_widget(B("+ " + KINDS[k], lambda k=k: self.app.choose_media(k, lambda item, k=k: self.set_media(k, item)), BLUE, 44))
        self.mlabel = L("", 30); g.add_widget(self.mlabel)
        self.mprev = Image(size_hint_y=None, height=0); g.add_widget(self.mprev)
        r = row(40)                                 # remove only the picture/video, only the sound, or everything
        r.add_widget(B("إزالة المرئي", lambda: self.drop_media("visual"), GREY, 40))
        r.add_widget(B("إزالة الصوت", lambda: self.drop_media("audio"), GREY, 40))
        r.add_widget(B("إزالة الكل", self.clear_media, GREY, 40))
        g.add_widget(L("معاينة موضع النص: اسحب النص بإصبعك إلى المكان المطلوب", 28))
        self.prev = TextPositionPreview(size_hint_y=None, height=dp(220))
        self.pc = self.prev.bg_color
        g.add_widget(self.prev)
        g.add_widget(B("إعادة النص إلى وسط الشاشة", self.center_text, GREY, 40))
        g.add_widget(B("حفظ كمذكرة", self.save_memo, GREY))
        g.add_widget(B("إرسال واعتماد وعرض", self.do_send, GREEN))
        self.preview()
    def center_text(self): self.prev.set_position(0.10, 0.25); self.preview()
    def bump_size(self, n):
        try: v = int(self.size_in.text or 48)
        except ValueError: v = 48
        self.size_in.text = str(max(10, min(400, v + n)))          # the text field's own handler refreshes the preview
    def font_name(self):
        """Selected font as the name shared with the Receiver ('' = default)."""
        return next((m for k, m in V8_FONT.items() if T(k) == self.font_sp.text), "")
    def set_fg(self, v): self.fgc = v; self.fgb.background_color = H(v); self.preview()
    def set_bg(self, v): self.bgc_ = v; self.bgb.background_color = H(v); self.preview()
    def set_media(self, kind, item):
        self.media["audio" if kind == "audio" else "visual"] = item; self.update_media()
    def clear_media(self): self.media = {"visual": None, "audio": None}; self.update_media()
    def drop_media(self, k): self.media[k] = None; self.update_media()
    def update_media(self):
        parts = []
        for k, lab in (("visual", "المرئي"), ("audio", "الصوت")):
            m = self.media[k]
            if m: parts.append("%s: %s (%s)" % (lab, m.get("name", "")[:18], KINDS.get(m["kind"], "")))
        self.mlabel.text = T("  |  ".join(parts) or "بدون وسائط")
        v = self.media["visual"]
        if v and v["kind"] == "image" and v.get("src") == "local":
            self.mprev.source = v["path"]; self.mprev.height = dp(90)
        else: self.mprev.source = ""; self.mprev.height = 0
    def scene(self):
        try: size = int(self.size_in.text or 48)
        except ValueError: size = 48
        try: hold = int(self.hold.text or 5)
        except ValueError: hold = 5
        raw = self.inp.text
        msgs = [l for l in raw.splitlines() if l.strip()] if self.multi.state == "down" else [raw]
        sc = {"bg": self.bgc_, "text": {"msgs": msgs, "color": self.fgc, "size": size,
              "align": pick(ALIGN, self.align.text, "center"), "mode": pick(MODES, self.mode.text, "static"),
              "tdir": pick(TDIRS, self.tdir.text, "r2l"), "speed": int(self.speed.value), "hold": hold,
              "x": self.prev.position["x"], "y": self.prev.position["y"],
              "w": self.prev.position["w"], "h": self.prev.position["h"]}}
        fn = self.font_name()
        if fn: sc["text"]["font"] = fn
        for k in ("visual", "audio"):
            if self.media[k]: sc[k] = dict(self.media[k])
        return sc
    def preview(self):          # local only, never transmitted
        s = self.scene(); t = s["text"]
        self.pc.rgba = H(s["bg"]); self.prev.label.color = H(t["color"])
        self.prev.label.font_size = "%dsp" % max(12, t["size"] // 2)
        fp = BUNDLED.get(t.get("font", ""))
        self.prev.label.font_name = fp if fp else APP_FONT
        self.prev.label.halign = t["align"]
        self.prev.label.text = T(t["msgs"][0] if t["msgs"] else "اكتب النص ثم اسحبه")
    def save_memo(self):
        sc = self.scene(); body = self.inp.text
        self.app.store.put("memos", {"name": (body.strip()[:20] or "مذكرة"), "body": body, "scene": sc})
        self.app.toast("تم الحفظ (لم يُرسل)")
    def do_send(self): self.app.send_scene(self.scene())

# ---------- Media library ----------
class MediaPage(Page):
    def __init__(self, app):
        super().__init__(app, "media", "استوديو الوسائط")
        r = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(4))
        for k in ("image", "video", "audio"):
            r.add_widget(B("+ " + KINDS[k] + " من الجوال", lambda k=k: app.pick_local(k, lambda p, k=k: (app.add_to_library(p, k), self.refresh())), BLUE))
        self.body.add_widget(r)
        self.lst = scroll_grid(self.body)
    def refresh(self):
        self.lst.clear_widgets()
        for it in self.app.store.items("media", ""):
            row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
            row.add_widget(L("%s (%s)" % (it["name"][:26], KINDS.get(it["kind"], "")), halign="right"))
            row.add_widget(B("معاينة", lambda i=it: self.preview(i), GREY, 44, 0.3))
            row.add_widget(B("حذف", lambda i=it: self.rm(i), RED, 44, 0.22))
            if it["kind"] != "audio": row.add_widget(B("مع نص", lambda i=it: self.send_with_text(i), BLUE, 44, 0.25))
            row.add_widget(B("إرسال", lambda i=it: self.send(i), GREEN, 44, 0.25))
            self.lst.add_widget(row)
    def preview(self, it):
        if it["kind"] == "image":
            popup("معاينة", Image(source=it["path"]), (0.95, 0.8))
        elif it["kind"] == "audio" and self.app.mh:
            self.app.mh.playAudio(it["path"], False); self.app.toast("جاري تشغيل الصوت محلياً")
        else: self.app.toast("معاينة الفيديو تتم بعد الإرسال إلى جهاز العرض")
    def rm(self, it):
        def go():
            try: os.remove(it["path"])
            except OSError: pass
            self.app.store.delete("media", it["id"]); self.refresh()
        confirm("حذف الملف من التطبيق؟", go)
    def send_with_text(self, it):
        """Image/video with a text on top of it (the text is a normal text layer; over a video it is drawn by the Receiver)."""
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8))
        ti = TI(hint="النص الذي يظهر فوق " + KINDS[it["kind"]], ml=True, h=110); box.add_widget(ti)
        pos, size = ["bottom"], [0.09]
        def group(name, items, store, cast):
            row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
            for key, label in items:
                tb = ToggleButton(text=T(label), group=name, size_hint_y=None, height=dp(44), **F,
                                  state="down" if cast(key) == store[0] else "normal")
                tb.bind(state=lambda i, st, key=key: store.__setitem__(0, cast(key)) if st == "down" else None)
                row.add_widget(tb)
            box.add_widget(row)
        box.add_widget(L("مكان النص", 28, font_size="13sp"))
        group("mt_pos", (("top", "أعلى"), ("center", "وسط"), ("bottom", "أسفل")), pos, str)
        box.add_widget(L("حجم النص", 28, font_size="13sp"))
        group("mt_size", (("0.06", "صغير"), ("0.09", "متوسط"), ("0.13", "كبير")), size, float)
        r = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8)); p = [None]
        def go():
            txt = ti.text.strip()
            if not txt: return self.app.toast("اكتب النص أولاً")
            y = {"top": 0.78, "center": 0.4, "bottom": 0.06}[pos[0]]
            layer = {"id": "main", "kind": "text", "text": txt, "x": 0.04, "y": y, "w": 0.92, "h": 0.18, "size": size[0],
                     "color": "#FFFFFF", "bg": "#000000", "bg_opacity": 0.55, "align": "center", "anim_in": "fade"}
            sc = {"bg": "#000000", "visual": {"kind": it["kind"], "src": "local", "path": it["path"], "name": it["name"]},
                  "layers": S.normalize_scene({"layers": [layer]})["layers"]}
            p[0].dismiss(); self.app.send_scene(sc, "إرسال «%s» مع النص إلى جهاز العرض؟" % it["name"])
        r.add_widget(B("إرسال", go, GREEN)); r.add_widget(B("إلغاء", lambda: p[0].dismiss(), RED)); box.add_widget(r)
        p[0] = popup("إرسال مع نص", box, (0.94, 0.8))
    def send(self, it):
        k = "audio" if it["kind"] == "audio" else "visual"
        sc = {"bg": "#000000", k: {"kind": it["kind"], "src": "local", "path": it["path"], "name": it["name"]}}
        self.app.send_scene(sc, "إرسال «%s» إلى جهاز العرض؟" % it["name"])

# ---------- Screen Designer ----------
def el_font_path(name):
    """Font file for a designer element ('' -> app font)."""
    return BUNDLED.get(str(name or "")) or APP_FONT

def _lum(hex_color):
    r, g, b = H(hex_color)[:3]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

DESIGN_PRESETS = (
    # name, size as a fraction of the screen height, fg, bg, bg_opacity, outline, extra (geometry in screen fractions)
    ("عنوان رئيسي", 0.07, "#FFFFFF", "#1F2A44", 0.92, 0, {"x": 0.04, "y": 0.80, "w": 0.92, "h": 0.12}),
    ("نص عادي", 0.045, "#111827", None, 1.0, 0, {}),
    ("شريط سفلي", 0.04, "#FFFFFF", "#000000", 0.75, 0, {"x": 0.0, "y": 0.0, "w": 1.0, "h": 0.09}),
    ("لافتة تنبيه", 0.05, "#FFFFFF", "#D32F2F", 0.95, 0, {"x": 0.06, "y": 0.42, "w": 0.88, "h": 0.14}),
    ("ذهبي أنيق", 0.06, "#FDD835", "#161616", 0.92, 0, {"x": 0.08, "y": 0.42, "w": 0.84, "h": 0.14}),
    ("نص بحد", 0.08, "#FFFFFF", None, 1.0, 4, {}),
    ("بطاقة", 0.045, "#111827", "#FFFFFF", 0.95, 0, {"x": 0.1, "y": 0.35, "w": 0.8, "h": 0.3}),
)
QUICK_SYMBOLS = ("✔", "★", "❤", "➜", "⚠", "☎", "✦", "●", "◆", "—", "،", "؟", "!", "٪", "°", "→")
QUICK_PHRASES = ("أهلاً وسهلاً", "مرحباً بكم", "شكراً لكم", "الرجاء الانتظار", "مغلق", "مفتوح", "قريباً", "تنبيه هام")
GUIDE_PX = 6

class El(Label):
    """Canvas element: drag (magnetic guides), two-finger scale + rotate, corner handle resize, lock."""
    def __init__(self, d, **kw):
        super().__init__(**{**F, **kw}); self.d = d; self.sel = False
        self._touches = {}; self._pinch_base = None; self._angle_base = None; self._rs = None
        self.valign = "middle"
        with self.canvas.before:
            PushMatrix()
            self.rot = Rotate(angle=float(d.get("rotation", 0)), origin=self.center)
            self.bgc = Color(0, 0, 0, 0); self.bgr = Rectangle()
            self.selc = Color(0.23, 0.45, 0.95, 0); self.sell = Line(rectangle=(0, 0, 0, 0), width=1.6)
        with self.canvas.after:
            self.hc = Color(0.23, 0.45, 0.95, 0); self.hr = Rectangle()
            PopMatrix()
        self.bind(pos=self._u, size=self._u); self.apply()
    def _u(self, *a):
        self.bgr.pos, self.bgr.size = self.pos, self.size
        self.sell.rectangle = (self.x, self.y, self.width, self.height)
        hs = dp(22); self.hr.size = (hs, hs); self.hr.pos = (self.right - hs, self.y)
        self.text_size = self.size
        self.rot.origin = self.center
    def apply(self):
        d = self.d; live = dyn_text(d); self.text = T(live if live is not None else d.get("text", ""))
        self.font_size = d.get("size", 32); self.font_name = el_font_path(d.get("font"))
        self.halign = d.get("align", "center") if d.get("align") in ("left", "center", "right") else "center"
        try:
            self.outline_width = int(d.get("outline", 0) or 0); self.outline_color = list(H(d.get("outline_color", "#000000")))
        except Exception: pass
        fg = list(H(d.get("fg", "#FFFFFF"))); fg[3] = max(0.05, min(1.0, float(d.get("opacity", 1.0))))
        self.color = fg
        self.rot.angle = float(d.get("rotation", 0))
        if d.get("bg"):
            c = list(H(d["bg"])); c[3] = max(0.05, min(1.0, float(d.get("bg_opacity", 1.0)))); self.bgc.rgba = c
        else: self.bgc.rgba = (0, 0, 0, 0.10 if self.sel else 0)
        self.selc.a = 1 if self.sel else 0
        self.hc.a = 0.95 if (self.sel and not d.get("locked")) else 0
        self.opacity = 0.25 if d.get("hidden") else 1
    def _in_handle(self, pos):
        if float(self.d.get("rotation", 0)) % 360: return False
        hs = dp(30)
        return self.right - hs <= pos[0] <= self.right + dp(6) and self.y - dp(6) <= pos[1] <= self.y + hs
    def on_touch_down(self, t):
        if self.d.get("hidden"): return False
        if self.collide_point(*t.pos) or (self.sel and self._in_handle(t.pos)):
            owner = self.parent.owner
            was_sel = owner.cur is self
            owner.select(self)
            self._touches[t.uid] = t
            t.grab(self)
            if len(self._touches) == 1:
                owner.snap()
                self._rs = t.uid if (was_sel and not self.d.get("locked") and self._in_handle(t.pos)) else None
            elif len(self._touches) == 2:
                self._rs = None
                a, b = list(self._touches.values())
                dist = max(1.0, math.hypot(a.x - b.x, a.y - b.y))
                angle = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                self._pinch_base = (dist, self.width, self.height, float(self.d.get("size", 32)))
                self._angle_base = (angle, float(self.d.get("rotation", 0)))
            return True
        return super().on_touch_down(t)
    def on_touch_move(self, t):
        if t.grab_current is self:
            if t.uid in self._touches: self._touches[t.uid] = t
            if self.d.get("locked"): return True
            owner = self.parent.owner
            if len(self._touches) >= 2 and self._pinch_base:
                a, b = list(self._touches.values())[:2]
                dist = max(1.0, math.hypot(a.x - b.x, a.y - b.y))
                base, w, h, font_size = self._pinch_base
                scale = max(0.35, min(4.0, dist / base))
                if self._angle_base:
                    angle = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                    self.d["rotation"] = (self._angle_base[1] + angle - self._angle_base[0]) % 360
                    self.rot.angle = self.d["rotation"]
                cx, cy = self.center
                self.size = (max(dp(36), w * scale), max(dp(28), h * scale))
                self.center = (cx, cy)
                self.d["size"] = max(10, font_size * scale)
                self.font_size = self.d["size"]
                return True
            if len(self._touches) == 1:
                if self._rs == t.uid:                       # one-finger resize from the corner handle (top-left stays fixed)
                    top = self.top
                    self.width = max(dp(36), self.width + t.dx); self.height = max(dp(28), self.height - t.dy)
                    self.top = top
                    owner.clamp(self)
                    return True
                self.x += t.dx; self.y += t.dy
                owner.clamp(self); owner.magnet(self)
                return True
        return super().on_touch_move(t)
    def on_touch_up(self, t):
        if t.grab_current is self:
            t.ungrab(self); self._touches.pop(t.uid, None)
            if len(self._touches) < 2:
                self._pinch_base = None; self._angle_base = None
            if not self._touches:
                self._rs = None
                owner = self.parent.owner if self.parent else None
                if owner:
                    owner.guides(False, False)
                    if owner.grid_on and not self.d.get("locked"): owner.snap_grid(self)
                    owner.sync_panel()
            return True
        return super().on_touch_up(t)

class Area(FloatLayout):
    def on_touch_down(self, t):
        if super().on_touch_down(t): return True
        if self.collide_point(*t.pos):
            self.owner.select(None); return True
        return False

class Holder(FloatLayout):
    """Keeps the design area in the Receiver's real screen shape (so what you see is what the Receiver shows)."""
    def __init__(self, owner, **kw):
        super().__init__(**kw); self.owner = owner
        self.bind(pos=self.fit, size=self.fit)
    def fit(self, *a):
        W, H_ = self.size
        if W < 20 or H_ < 20: return
        ratio = self.owner.ratio()
        w = W if W / H_ < ratio else H_ * ratio
        h = w / ratio
        ar = self.owner.area
        ar.size = (w, h); ar.pos = (self.x + (W - w) / 2, self.y + (H_ - h) / 2)

class Designer(Page):
    TABS = (("add", "إضافة"), ("style", "تنسيق"), ("arrange", "ترتيب"), ("place", "الموضع والحجم"), ("tools", "أدوات"))
    def __init__(self, app):
        super().__init__(app, "designer", "مصمم الشاشة")
        self.cur = None; self.hist = []; self.redo = []
        self.bgcol = "#FFFFFF"; self.pal = list(COLORS.values()); self._zi = 0
        self.grid_on = False; self.guides_on = True; self.flip = False; self.tab = "add"; self._geo = None
        self.area = Area(size_hint=(None, None)); self.area.owner = self
        with self.area.canvas.before:
            self.ac = Color(*H(self.bgcol)); self.ar = Rectangle()
        with self.area.canvas.after:
            self.gc = Color(0.95, 0.2, 0.55, 0); self.gv = Line(points=[0, 0, 0, 0], width=1.2); self.gh = Line(points=[0, 0, 0, 0], width=1.2)
            self.grc = Color(0.5, 0.5, 0.5, 0); self.grl = Line(points=[], width=0.7)
        self.area.bind(pos=self._u, size=self._u)
        self.holder = Holder(self); self.holder.add_widget(self.area)
        # quick bar: undo / redo + selected text + full editor
        qb = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(4))
        qb.add_widget(B("↶", self.undo, GREY, 44, 0.11)); qb.add_widget(B("↷", self.redo_, GREY, 44, 0.11))
        self.txt = TI(hint="اكتب نص العنصر المحدد هنا", h=44); self.txt.bind(text=self.on_txt)
        self.txt.size_hint_x = 0.56; qb.add_widget(self.txt)
        qb.add_widget(B("✎ محرر", self.text_editor, BLUE, 44, 0.22))
        # tabs + panel
        self.tabbar = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(3)); self._tabbtns = {}
        for k, name in self.TABS:
            b = B(name, lambda k=k: self.show_tab(k), GREY, 36); self._tabbtns[k] = b; self.tabbar.add_widget(b)
        self.panel = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(64), spacing=dp(3))
        r4 = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(4))
        r4.add_widget(B("حفظ كصفحة", self.save, BLUE)); r4.add_widget(B("حفظ كقالب", lambda: self.save("templates"), BLUE))
        r4.add_widget(B("إرسال واعتماد", self.do_send, GREEN))
        for w in (self.holder, qb, self.tabbar, self.panel, r4): self.body.add_widget(w)
        self.body.spacing = dp(5)
        self.show_tab("add")
        Clock.schedule_interval(self.tick_live, 1)

    # ---------- geometry ----------
    def ratio(self):
        r = getattr(self.app, "screen_ratio", None) or (9 / 16.0)
        r = max(0.25, min(4.0, float(r)))
        return (1.0 / r) if self.flip else r
    def on_pre_enter(self, *a):
        super().on_pre_enter(*a); self.holder.fit()
    def _u(self, *a):
        self.ar.pos, self.ar.size = self.area.pos, self.area.size
        x, y = self.area.pos; w, h = self.area.size
        old = self._geo; self._geo = (x, y, w, h)
        if old and old[2] > 1 and old[3] > 1 and w > 1 and h > 1 and (abs(old[2] - w) > .5 or abs(old[3] - h) > .5 or abs(old[0] - x) > .5 or abs(old[1] - y) > .5):
            ox, oy, ow, oh = old                                  # keep every element at the same relative place / size
            for e in self.area.children:
                if isinstance(e, El):
                    fx, fy = (e.x - ox) / ow, (e.y - oy) / oh
                    e.size = (e.width / ow * w, e.height / oh * h); e.pos = (x + fx * w, y + fy * h)
                    e.d["size"] = float(e.d.get("size", 32)) * h / oh; e.apply()
        cx, cy = x + w / 2, y + h / 2
        self.gv.points = [cx, y, cx, y + h]; self.gh.points = [x, cy, x + w, cy]
        self.redraw_grid()
    def redraw_grid(self):
        x, y = self.area.pos; w, h = self.area.size
        self._grid_lines = []
        for i in range(1, 10):
            self._grid_lines.append((x + w * i / 10, y, x + w * i / 10, y + h))
            self._grid_lines.append((x, y + h * i / 10, x + w, y + h * i / 10))
        self._draw_grid()
    def _draw_grid(self):
        for ins in getattr(self, "_grid_ins", []):
            try: self.area.canvas.after.remove(ins)
            except Exception: pass
        self._grid_ins = []
        if not self.grid_on: return
        with self.area.canvas.after:
            self._grid_ins.append(Color(0.5, 0.5, 0.5, 0.4))
            for ln in self._grid_lines: self._grid_ins.append(Line(points=list(ln), width=0.6))
    def clamp(self, e):
        x0, y0 = self.area.pos; w, h = self.area.size
        e.x = min(max(e.x, x0 - e.width * 0.5), x0 + w - e.width * 0.5); e.y = min(max(e.y, y0 - e.height * 0.5), y0 + h - e.height * 0.5)
    def guides(self, v, hz):
        self.gc.a = 0.9 if (self.guides_on and (v or hz)) else 0
        x, y = self.area.pos; w, h = self.area.size
        self.gv.points = [x + w / 2, y, x + w / 2, y + h] if v else [0, 0, 0, 0]
        self.gh.points = [x, y + h / 2, x + w, y + h / 2] if hz else [0, 0, 0, 0]
    def magnet(self, e):
        """Pull the element to the centre lines / edges of the screen when it gets close; show a guide line."""
        if not self.guides_on or e.d.get("locked"): return
        x0, y0 = self.area.pos; w, h = self.area.size; tol = dp(GUIDE_PX)
        v = hz = False
        if abs(e.center_x - (x0 + w / 2)) < tol: e.center_x = x0 + w / 2; v = True
        elif abs(e.x - x0) < tol: e.x = x0
        elif abs(e.right - (x0 + w)) < tol: e.right = x0 + w
        if abs(e.center_y - (y0 + h / 2)) < tol: e.center_y = y0 + h / 2; hz = True
        elif abs(e.y - y0) < tol: e.y = y0
        elif abs(e.top - (y0 + h)) < tol: e.top = y0 + h
        self.guides(v, hz)
    def snap_grid(self, e):
        x0, y0 = self.area.pos; w, h = self.area.size; gx, gy = w / 20.0, h / 20.0
        e.x = x0 + round((e.x - x0) / gx) * gx; e.y = y0 + round((e.y - y0) / gy) * gy

    # ---------- history / io ----------
    def snap(self): self.hist.append(self.dump()); self.redo = []; self.hist = self.hist[-40:]
    def dump(self):
        w, h = self.area.size; x0, y0 = self.area.pos
        w = max(w, 1); h = max(h, 1)
        return {"bg": self.bgcol, "els": [{**e.d, "x": (e.x - x0) / w, "y": (e.y - y0) / h, "w": e.width / w,
                                          "h": e.height / h, "size": e.d.get("size", 32) / h,
                                          "rotation": float(e.d.get("rotation", 0)), "locked": bool(e.d.get("locked", False))}
                                         for e in self.area.children[::-1] if isinstance(e, El)]}
    def load(self, design):
        self.area.clear_widgets(); self.cur = None
        self.bgcol = design.get("bg", "#FFFFFF"); self.ac.rgba = H(self.bgcol)
        w, h = self.area.size; x0, y0 = self.area.pos
        for d in design.get("els", []):
            d = dict(d); d["size"] = d.get("size", 0.05) * h
            e = El(d, size_hint=(None, None), size=(d["w"] * w, d["h"] * h), pos=(x0 + d["x"] * w, y0 + d["y"] * h))
            self.area.add_widget(e)
        self.sync_panel()
    def open_design(self, design):
        """Called when a saved page / template is opened in the designer (aspect fit first so fractions land correctly)."""
        self.holder.fit(); self.hist = []; self.redo = []; self.load(design)
    def add(self, d):
        self.snap(); w, h = self.area.size
        e = El(d, size_hint=(None, None), size=(w * 0.6, h * 0.12), pos=(self.area.x + w * .2, self.area.y + h * .4))
        self.area.add_widget(e); self.select(e); return e
    def tick_live(self, dt):
        for e in self.area.children:
            if isinstance(e, El) and dyn_text(e.d) is not None: e.apply()

    # ---------- add ----------
    def add_text(self): self.add({"text": "نص جديد", "size": self.area.height * 0.05, "fg": "#111827"})
    def add_title(self):
        e = self.add({"text": "عنوان", "size": self.area.height * 0.07, "fg": "#FFFFFF", "bg": "#1F2A44", "bg_opacity": 0.92})
        w, h = self.area.size; e.size = (w * 0.92, h * 0.12); e.pos = (self.area.x + w * 0.04, self.area.y + h * 0.80)
    def add_box(self): self.add({"text": "", "size": self.area.height * 0.03, "fg": "#FFFFFF", "bg": "#000000"})
    def add_clock(self): self.add({"text": "", "k": "clock", "size": self.area.height * 0.08, "fg": "#111827"})
    def add_date(self): self.add({"text": "", "k": "date", "size": self.area.height * 0.06, "fg": "#111827"})
    def add_countdown(self):
        target = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 3600))
        self.add({"text": target, "k": "countdown", "size": self.area.height * 0.07, "fg": "#111827"})
        self.app.toast("عدّل نص العنصر ليكون موعد النهاية: سنة-شهر-يوم ساعة:دقيقة")
    def dup(self):
        if self.cur:
            d = dict(self.cur.d); old = self.cur; e = self.add(d); e.size = old.size; e.pos = (old.x + dp(14), old.y - dp(14))
    def presets(self):
        box = BoxLayout(orientation="vertical", spacing=dp(5), padding=dp(6))
        p = popup("أنماط جاهزة للنص", box, (0.92, 0.8)); g = scroll_grid(box)
        for pr in DESIGN_PRESETS:
            g.add_widget(B(pr[0], lambda pr=pr: (p.dismiss(), self.apply_preset(pr)), BLUE, 48))
        box.add_widget(B("إغلاق", p.dismiss, GREY))
    def apply_preset(self, pr):
        name, frac, fg, bg, bgo, outline, geo = pr
        e = self.cur or self.add({"text": "نص جديد"})
        if self.cur is e and e.d.get("text") != "نص جديد": self.snap()
        w, h = self.area.size; x0, y0 = self.area.pos
        e.d.update({"size": frac * h, "fg": fg, "bg": bg, "bg_opacity": bgo, "outline": outline})
        if not bg: e.d.pop("bg", None)
        if outline: e.d["outline_color"] = "#000000"
        if geo:
            e.size = (geo["w"] * w, geo["h"] * h); e.pos = (x0 + geo["x"] * w, y0 + geo["y"] * h)
        e.apply(); self.select(e)

    # ---------- selection ----------
    def select(self, e):
        if self.cur is not None:
            self.cur.sel = False; self.cur.apply()
        self.cur = e
        self.txt.unbind(text=self.on_txt)
        if e is not None:
            e.sel = True; e.apply(); self.txt.text = e.d.get("text", "")
        else: self.txt.text = ""
        self.txt.bind(text=self.on_txt)
        self.sync_panel()
    def on_txt(self, i, v):
        if self.cur: self.cur.d["text"] = v; self.cur.apply()
    def need(self):
        if not self.cur: self.app.toast("اختر عنصراً أولاً بلمسه"); return None
        return self.cur

    # ---------- text editor popup (easy writing) ----------
    def text_editor(self):
        e = self.need()
        if not e: return
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        p = popup("محرر النص", box, (0.96, 0.92))
        ti = TI(text=e.d.get("text", ""), hint="اكتب هنا — اضغط Enter لسطر جديد", ml=True, h=120); box.add_widget(ti)
        def ins(s): ti.insert_text(s)
        row_a = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        for lab, al in (("يمين", "right"), ("وسط", "center"), ("يسار", "left")):
            row_a.add_widget(B(lab, lambda al=al: (self._set_align(al)), GREY, 42))
        box.add_widget(row_a)
        box.add_widget(SEC("رموز سريعة"))
        sv = ScrollView(size_hint_y=None, height=dp(52), do_scroll_y=False, bar_width=0)
        r = BoxLayout(size_hint_x=None, spacing=dp(4), size_hint_y=None, height=dp(48)); r.bind(minimum_width=r.setter("width"))
        for s in QUICK_SYMBOLS:
            b = B(s, lambda s=s: ins(s), GREY, 44); b.size_hint_x = None; b.width = dp(52); r.add_widget(b)
        sv.add_widget(r); box.add_widget(sv)
        box.add_widget(SEC("عبارات جاهزة وآخر ما كتبته"))
        recent = list(self.app.store.d["settings"].get("recent_texts", []))[:6]
        sv2 = ScrollView(size_hint_y=None, height=dp(52), do_scroll_y=False, bar_width=0)
        r2 = BoxLayout(size_hint_x=None, spacing=dp(4), size_hint_y=None, height=dp(48)); r2.bind(minimum_width=r2.setter("width"))
        for s in recent + list(QUICK_PHRASES):
            b = B(s[:22], lambda s=s: (setattr(ti, "text", s)), GREY, 44); b.size_hint_x = None; b.width = dp(max(84, min(200, 14 * len(s[:22]) + 24))); r2.add_widget(b)
        sv2.add_widget(r2); box.add_widget(sv2)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(6))
        def ok():
            self.snap(); txt = ti.text
            e.d["text"] = txt; e.apply(); self.txt.unbind(text=self.on_txt); self.txt.text = txt; self.txt.bind(text=self.on_txt)
            if txt.strip():
                s = self.app.store.d["settings"]; rec = [x for x in s.get("recent_texts", []) if x != txt.strip()]
                s["recent_texts"] = ([txt.strip()] + rec)[:12]; self.app.store.save()
            p.dismiss()
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("تطبيق", ok, GREEN)); box.add_widget(row)
        Clock.schedule_once(lambda dt: setattr(ti, "focus", True), 0.25)
    def _set_align(self, al):
        e = self.cur
        if e: self.snap(); e.d["align"] = al; e.apply()

    # ---------- style ----------
    def fs(self, n):
        e = self.need()
        if e: self.snap(); e.d["size"] = max(10, e.d.get("size", 32) + n); e.apply(); self.sync_panel()
    def cyc(self, k):
        e = self.need()
        if not e: return
        self.snap(); cur = e.d.get(k); i = self.pal.index(cur) if cur in self.pal else -1
        e.d[k] = self.pal[(i + 1) % len(self.pal)]; e.apply()
    def pick_el_color(self, k, title):
        e = self.need()
        if not e: return
        pick_color(title, e.d.get(k) or "#000000", lambda v: (self.snap(), e.d.__setitem__(k, v), e.apply()))
    def clear_bg(self):
        e = self.need()
        if e: self.snap(); e.d.pop("bg", None); e.apply()
    def cyc_screen(self):
        self.snap(); i = self.pal.index(self.bgcol) if self.bgcol in self.pal else -1
        self.bgcol = self.pal[(i + 1) % len(self.pal)]; self.ac.rgba = H(self.bgcol)
    def pick_screen_color(self):
        pick_color("لون خلفية الشاشة", self.bgcol, lambda v: (self.snap(), setattr(self, "bgcol", v), setattr(self.ac, "rgba", H(v))))
    def cycle_align(self):
        e = self.need()
        if not e: return
        order = ["right", "center", "left"]; cur = e.d.get("align", "center"); nxt = order[(order.index(cur) + 1) % 3 if cur in order else 0]
        self.snap(); e.d["align"] = nxt; e.apply(); self.app.toast({"right": "المحاذاة: يمين", "center": "المحاذاة: وسط", "left": "المحاذاة: يسار"}[nxt])
    def font_dialog(self):
        e = self.need()
        if not e: return
        box = BoxLayout(orientation="vertical", spacing=dp(5), padding=dp(6))
        p = popup("اختر الخط", box, (0.92, 0.85)); g = scroll_grid(box)
        def use(n): self.snap(); e.d["font"] = n; e.apply(); p.dismiss()
        for name in V8_FONT:
            b = B(name, lambda n=V8_FONT[name]: use(n), BLUE, 46)
            if V8_FONT[name] and BUNDLED.get(V8_FONT[name]): b.font_name = BUNDLED[V8_FONT[name]]
            g.add_widget(b)
        box.add_widget(B("إغلاق", p.dismiss, GREY))
    def toggle_shadow(self):
        e = self.need()
        if e:
            self.snap(); e.d["shadow"] = not bool(e.d.get("shadow")); e.apply()
            self.app.toast("الظل يظهر على جهاز العرض" if e.d["shadow"] else "تم إلغاء الظل")
    def cycle_outline(self):
        e = self.need()
        if e:
            self.snap(); w = int(e.d.get("outline", 0) or 0); e.d["outline"] = {0: 2, 2: 4, 4: 0}.get(w, 0)
            e.d.setdefault("outline_color", "#000000"); e.apply()
    def auto_contrast(self):
        e = self.need()
        if not e: return
        self.snap()
        if e.d.get("bg") and float(e.d.get("bg_opacity", 1.0)) > 0.4: bg = e.d["bg"]
        else: bg = self.bgcol
        e.d["fg"] = "#111111" if _lum(bg) > 0.55 else "#FFFFFF"; e.apply()
        self.app.toast("تم اختيار لون واضح فوق الخلفية")
    def fit_text(self):
        """Largest font that keeps the whole text inside the element box."""
        e = self.need()
        if not e or not e.d.get("text") and dyn_text(e.d) is None: return
        self.snap(); lo, hi = 8.0, max(self.area.height, 20.0)
        for _ in range(14):
            mid = (lo + hi) / 2; e.font_size = mid
            try: e.texture_update()
            except Exception: break
            tw, th = e.texture_size
            if th <= e.height * 0.94 and tw <= e.width * 0.94: lo = mid
            else: hi = mid
        e.d["size"] = lo; e.apply(); self.sync_panel()
    def change_opacity(self, delta):
        e = self.need()
        if e: self.snap(); e.d["opacity"] = max(0.05, min(1.0, float(e.d.get("opacity", 1.0)) + delta)); e.apply(); self.sync_panel()

    # ---------- arrange / place ----------
    def layer(self, front=True):
        e = self.need()
        if not e: return
        self.snap(); self.area.remove_widget(e)
        self.area.add_widget(e, index=0 if front else len(self.area.children)); self.select(e)
    def rm(self):
        e = self.need()
        if e: self.snap(); self.area.remove_widget(e); self.select(None)
    def toggle_hidden(self):
        e = self.need()
        if e:
            self.snap(); e.d["hidden"] = not bool(e.d.get("hidden", False)); e.apply()
            self.app.toast("تم إخفاء العنصر (يمكنك إظهاره من «العناصر»)" if e.d["hidden"] else "تم إظهار العنصر")
    def toggle_lock(self):
        e = self.need()
        if e:
            self.snap(); e.d["locked"] = not bool(e.d.get("locked")); e.apply()
            self.app.toast("تم قفل العنصر" if e.d["locked"] else "تم فتح العنصر")
    def layers_dialog(self):
        box = BoxLayout(orientation="vertical", spacing=dp(5), padding=dp(6))
        p = popup("عناصر التصميم", box, (0.94, 0.86)); g = scroll_grid(box)
        els = [e for e in self.area.children[::-1] if isinstance(e, El)]
        if not els: g.add_widget(L("لا توجد عناصر بعد", 44))
        for i, e in reversed(list(enumerate(els))):
            row = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(3))
            name = (e.d.get("text") or {"clock": "ساعة", "date": "تاريخ", "countdown": "عداد"}.get(e.d.get("k"), "مربع"))[:18]
            flags = ("[مقفل] " if e.d.get("locked") else "") + ("[مخفي]" if e.d.get("hidden") else "")
            row.add_widget(B("%d. %s %s" % (i + 1, name.replace("\n", " "), flags), lambda e=e: (p.dismiss(), self.select(e)), BLUE if e is self.cur else GREY, 46, 0.55))
            def vis(e=e): self.snap(); e.d["hidden"] = not e.d.get("hidden", False); e.apply(); p.dismiss(); self.layers_dialog()
            def lk(e=e): self.snap(); e.d["locked"] = not e.d.get("locked", False); e.apply(); p.dismiss(); self.layers_dialog()
            def dl(e=e): self.snap(); self.area.remove_widget(e); (self.select(None) if self.cur is e else None); p.dismiss(); self.layers_dialog()
            row.add_widget(B("إخفاء", vis, GREY, 46, 0.17)); row.add_widget(B("قفل", lk, GREY, 46, 0.15)); row.add_widget(B("حذف", dl, RED, 46, 0.15))
            g.add_widget(row)
        box.add_widget(B("إغلاق", p.dismiss, GREY))
    def nudge(self, fx, fy):
        e = self.cur
        if not e or e.d.get("locked"): return self.need() and None
        self.snap(); w, h = self.area.size; x0, y0 = self.area.pos
        e.x = min(max(e.x + fx * w, x0), x0 + w - e.width); e.y = min(max(e.y + fy * h, y0), y0 + h - e.height)
    def center(self, horizontal):
        e = self.need()
        if not e or e.d.get("locked"): return
        self.snap(); w, h = self.area.size; x0, y0 = self.area.pos
        if horizontal: e.x = x0 + (w - e.width) / 2
        else: e.y = y0 + (h - e.height) / 2
    def edge(self, side):
        e = self.need()
        if not e or e.d.get("locked"): return
        self.snap(); w, h = self.area.size; x0, y0 = self.area.pos
        if side == "left": e.x = x0
        elif side == "right": e.right = x0 + w
        elif side == "top": e.top = y0 + h
        else: e.y = y0
    def full_width(self):
        e = self.need()
        if not e or e.d.get("locked"): return
        self.snap(); w, h = self.area.size; e.width = w; e.x = self.area.x
    def resize(self, sx, sy):
        e = self.need()
        if e and not e.d.get("locked"):
            self.snap(); e.size = (max(dp(36), e.width * sx), max(dp(28), e.height * sy))
    def rotate(self, degrees):
        e = self.need()
        if e: self.snap(); e.d["rotation"] = (float(e.d.get("rotation", 0)) + degrees) % 360; e.apply()
    def reset_rotation(self):
        e = self.need()
        if e: self.snap(); e.d["rotation"] = 0; e.apply()
    def fs_slider(self, v):
        e = self.cur
        if e and not getattr(self, "_syncing", False):
            e.d["size"] = max(10.0, float(v)); e.apply()
    def op_slider(self, v):
        e = self.cur
        if e and not getattr(self, "_syncing", False):
            e.d["opacity"] = max(0.05, min(1.0, float(v))); e.apply()

    # ---------- tools ----------
    def toggle_grid(self):
        self.grid_on = not self.grid_on; self._draw_grid(); self.app.toast("الشبكة: " + ("تشغيل (يلتصق العنصر بها عند الإفلات)" if self.grid_on else "إيقاف"))
    def toggle_guides(self):
        self.guides_on = not self.guides_on; self.app.toast("خطوط المحاذاة المغناطيسية: " + ("تشغيل" if self.guides_on else "إيقاف"))
    def flip_shape(self):
        self.flip = not self.flip; self.holder.fit()
    def clear_all(self):
        confirm("حذف كل عناصر التصميم؟", lambda: (self.snap(), self.area.clear_widgets(), self.select(None)))
    def zones(self):
        box = BoxLayout(orientation="vertical", spacing=dp(5), padding=dp(6))
        p = popup("اختر تخطيط تقسيم الشاشة", box, (0.92, 0.82))
        g = scroll_grid(box)
        for name, cells in ZONE_SETS:
            g.add_widget(B("%s (%d مناطق)" % (name, len(cells)),
                           lambda name=name, cells=cells: (p.dismiss(), self._apply_zones(name, cells)), BLUE, 48))
        box.add_widget(B("إلغاء", p.dismiss, GREY))
    def _apply_zones(self, name, cells):
        def apply():
            self.snap()
            self.area.clear_widgets(); self.cur = None
            w, h = self.area.size; x0, y0 = self.area.pos
            for n, (cx, cy, cw, ch) in enumerate(cells):
                d = {"text": "منطقة %d" % (n + 1), "size": h * 0.035, "fg": "#FFFFFF",
                     "bg": self.pal[(n * 2 + 1) % len(self.pal)], "bg_opacity": 0.9}
                e = El(d, size_hint=(None, None),
                       size=(max(dp(36), cw * w * .98), max(dp(28), ch * h * .98)),
                       pos=(x0 + cx * w + cw * w * .01, y0 + cy * h + ch * h * .01))
                self.area.add_widget(e)
            self.select(None)
            self.app.toast("تم تطبيق تقسيم الشاشة: " + name + " — عدّل كل منطقة باللمس")
        if any(isinstance(x, El) for x in self.area.children):
            confirm("سيستبدل قالب التقسيم العناصر الحالية في مساحة التصميم. هل تريد المتابعة؟", apply)
        else:
            apply()
    def undo(self):
        if self.hist: self.redo.append(self.dump()); self.load(self.hist.pop())
    def redo_(self):
        if self.redo: self.hist.append(self.dump()); self.load(self.redo.pop())
    def save(self, col="pages"):
        d = self.dump(); item = {"name": "تصميم " + time.strftime("%H:%M:%S"), "body": json.dumps(d, ensure_ascii=False)}
        self.app.store.put(col, item); self.app.toast("تم الحفظ (لم يُرسل)")
    def do_send(self):
        d = self.dump()
        if not d["els"]: return self.app.toast("أضف عنصراً واحداً على الأقل قبل الإرسال")
        confirm("سيتم استبدال المعروض على جهاز العرض. متابعة؟", lambda: self.app.send("apply_design", d))

    # ---------- tab strip ----------
    def show_tab(self, k):
        self.tab = k
        for key, b in self._tabbtns.items(): b.background_color = H(BLUE if key == k else GREY)
        self.build_panel()
    def _strip(self, items, h=52, w=86):
        sv = ScrollView(size_hint_y=None, height=dp(h + 4), do_scroll_y=False, bar_width=dp(2), bar_color=(.6, .7, 1, .4))
        r = BoxLayout(size_hint_x=None, size_hint_y=None, height=dp(h), spacing=dp(4)); r.bind(minimum_width=r.setter("width"))
        for t, cb, *col in items:
            b = B(t, cb, col[0] if col else GREY, h); b.size_hint_x = None; b.width = dp(max(w, min(130, 10 * len(t) + 30))); r.add_widget(b)
        sv.add_widget(r); return sv
    def build_panel(self):
        self.panel.clear_widgets(); self._fs = self._op = None
        k = self.tab
        if k == "add":
            items = [("+ نص", self.add_text, BLUE), ("+ عنوان", self.add_title, BLUE), ("+ مربع", self.add_box), ("أنماط جاهزة", self.presets, GREEN),
                     ("+ ساعة", self.add_clock), ("+ تاريخ", self.add_date), ("+ عداد", self.add_countdown), ("نسخ", self.dup), ("تقسيم", self.zones)]
            self.panel.height = dp(60); self.panel.add_widget(self._strip(items))
        elif k == "style":
            self._fs = Slider(min=10, max=max(60, self.area.height * 0.4), value=32, size_hint_y=None, height=dp(30)); self._fs.bind(value=lambda i, v: self.fs_slider(v))
            self._op = Slider(min=0.05, max=1.0, value=1.0, size_hint_y=None, height=dp(30)); self._op.bind(value=lambda i, v: self.op_slider(v))
            r = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(6))
            r.add_widget(self._op); r.add_widget(L("شفافية", 30, size_hint_x=0.16, font_size="13sp")); r.add_widget(self._fs); r.add_widget(L("الحجم", 30, size_hint_x=0.14, font_size="13sp"))
            items = [("لون الخط", lambda: self.pick_el_color("fg", "لون الخط"), BLUE), ("لون الخلفية", lambda: self.pick_el_color("bg", "لون خلفية العنصر")), ("بلا خلفية", self.clear_bg),
                     ("الخط", self.font_dialog), ("محاذاة", self.cycle_align), ("ملاءمة النص", self.fit_text, GREEN), ("تباين تلقائي", self.auto_contrast), ("ظل", self.toggle_shadow), ("حد", self.cycle_outline)]
            self.panel.height = dp(30 + 3 + 56 + 3 + 2); self.panel.add_widget(r); self.panel.add_widget(self._strip(items, 50))
        elif k == "arrange":
            items = [("للأمام", lambda: self.layer(True)), ("للخلف", lambda: self.layer(False)), ("العناصر", self.layers_dialog, BLUE), ("قفل/فتح", self.toggle_lock),
                     ("إخفاء/إظهار", self.toggle_hidden), ("نسخ", self.dup), ("حذف", self.rm, RED)]
            self.panel.height = dp(60); self.panel.add_widget(self._strip(items))
        elif k == "place":
            items = [("⬆", lambda: self.nudge(0, 0.01)), ("⬇", lambda: self.nudge(0, -0.01)), ("⬅", lambda: self.nudge(-0.01, 0)), ("➡", lambda: self.nudge(0.01, 0)),
                     ("وسط أفقي", lambda: self.center(True), BLUE), ("وسط رأسي", lambda: self.center(False), BLUE),
                     ("لأعلى", lambda: self.edge("top")), ("لأسفل", lambda: self.edge("bottom")), ("لليمين", lambda: self.edge("right")), ("لليسار", lambda: self.edge("left")),
                     ("عرض كامل", self.full_width), ("عرض +", lambda: self.resize(1.1, 1.0)), ("عرض -", lambda: self.resize(0.9, 1.0)),
                     ("ارتفاع +", lambda: self.resize(1.0, 1.1)), ("ارتفاع -", lambda: self.resize(1.0, 0.9)),
                     ("تدوير ‏15°", lambda: self.rotate(15)), ("تدوير ‏-15°", lambda: self.rotate(-15)), ("إلغاء التدوير", self.reset_rotation)]
            self.panel.height = dp(60); self.panel.add_widget(self._strip(items, 52, 74))
        else:
            items = [("لون الشاشة", self.pick_screen_color, BLUE), ("لون سريع", self.cyc_screen), ("الشبكة", self.toggle_grid), ("خطوط المحاذاة", self.toggle_guides),
                     ("قلب الاتجاه", self.flip_shape), ("تقسيم", self.zones), ("مسح الكل", self.clear_all, RED)]
            self.panel.height = dp(60); self.panel.add_widget(self._strip(items))
        self.sync_panel()
    def sync_panel(self):
        e = self.cur
        if self._fs is None: return
        self._syncing = True
        try:
            if e is not None:
                self._fs.max = max(self._fs.max, float(e.d.get("size", 32)) + 1); self._fs.value = float(e.d.get("size", 32)); self._op.value = float(e.d.get("opacity", 1.0))
        finally: self._syncing = False

# ---------- Projects ----------
class ProjectEditor(Page):
    def __init__(self, app):
        super().__init__(app, "project_edit", "محرر المشروع")
        self.p = None
        self.name_l = L("", 30); self.body.add_widget(self.name_l)
        self.lst = scroll_grid(self.body)
        self.body.add_widget(B("+ إضافة المشهد الحالي من استوديو النصوص", self.add_scene, BLUE))
        r = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(4))
        r.add_widget(B("تجهيز على جهاز العرض (بدون عرض)", lambda: self.stage(), GREY))
        r.add_widget(B("تشغيل المشروع", self.play, GREEN))
        self.body.add_widget(r)
    def open(self, proj):
        self.p = copy.deepcopy(proj); self.p.setdefault("scenes", []); self.app.go("project_edit")
    def save(self): self.p = self.app.store.put("projects", self.p)
    def refresh(self):
        self.lst.clear_widgets()
        if not self.p: return
        self.name_l.text = T("المشروع: %s  (%d مشهد)" % (self.p.get("name", ""), len(self.p["scenes"])))
        for i, sc in enumerate(self.p["scenes"]):
            row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
            row.add_widget(L("%d. %s" % (i + 1, summary(sc)), halign="right"))
            row.add_widget(B("↑", lambda i=i: self.move(i, -1), GREY, 44, 0.12))
            row.add_widget(B("↓", lambda i=i: self.move(i, 1), GREY, 44, 0.12))
            row.add_widget(B("حذف", lambda i=i: self.rm(i), RED, 44, 0.2))
            self.lst.add_widget(row)
    def add_scene(self):
        sc = self.app.sm.get_screen("text").scene()
        has_text = any(str(m).strip() for m in sc["text"]["msgs"])
        if not has_text and not sc.get("visual") and not sc.get("audio"):
            return self.app.toast("اكتب نصاً أو أضف وسائط في الاستوديو أولاً")
        self.p["scenes"].append(sc); self.save(); self.refresh()
    def move(self, i, d):
        j = i + d; s = self.p["scenes"]
        if 0 <= j < len(s): s[i], s[j] = s[j], s[i]; self.save(); self.refresh()
    def rm(self, i): self.p["scenes"].pop(i); self.save(); self.refresh()
    def stage(self, then=None):
        if not self.app.is_ready(): return self.app.toast("اتصل بجهاز العرض أولاً")
        if not self.p["scenes"]: return self.app.toast("المشروع فارغ")
        self.app.toast("جاري التجهيز...")
        def go(res):
            self.app.send("store_project", {"id": self.p["id"], "name": self.p.get("name", ""), "scenes": res,
                                            "secs": int(self.p.get("secs") or 10)})
            if then: then()
        self.app.resolve_scenes(self.p["scenes"], go, self.app.toast)
    def play(self):
        confirm("سيتم عرض المشروع على جهاز العرض واستبدال المعروض. متابعة؟",
                lambda: self.stage(then=lambda: self.app.send("play_project", {"id": self.p["id"]})))

# ---------- text command center ----------
CMD_PAD = (("إيقاف مؤقت ⏸", "وقف مؤقت"), ("استمرار ▶", "استمرار"), ("من البداية ↻", "اعد التشغيل"),
           ("إيقاف الوسائط ■", "اوقف الوسائط"), ("السابق ◀", "السابق"), ("التالي ▶", "التالي"),
           ("رفع الصوت +", "ارفع الصوت"), ("خفض الصوت -", "اخفض الصوت"), ("كتم الصوت", "اوقف الصوت"),
           ("إخفاء العرض", "اوقف العرض"), ("استعادة العرض", "استعد العرض"), ("إحصائيات المكتبة", "احصائيات المكتبة"))
CMD_SUGGEST = ("شغل آخر فيديو", "شغل آخر صوت", "اعرض آخر صورة", "شغل فيديو ", "شغل صوت ", "اعرض صورة ", "ابحث عن ",
               "وقف مؤقت", "استمرار", "اعد التشغيل", "التالي", "السابق", "ارفع الصوت", "اخفض الصوت", "صوت 50", "صوت 80",
               "اوقف الصوت", "اوقف الوسائط", "اوقف العرض", "استعد العرض", "احصائيات المكتبة", "تحديث المكتبة")

class CommandCenter(Page):
    def __init__(self, app):
        super().__init__(app, "commands", "مركز أوامر جهاز العرض")
        g = scroll_grid(self.body)
        g.add_widget(L("اكتب أمراً أو اضغط زراً: يُنفَّذ داخل جهاز العرض ويبحث في مكتبته دون نسخ الملفات.", 44, font_size="14sp"))
        self.input = TI(hint="مثال: شغل فيديو الترحيب  (Enter للتنفيذ)", h=48)
        self.input.bind(on_text_validate=lambda *_: self.execute(), text=lambda *_: self.suggest())
        g.add_widget(self.input)
        self.sug = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(4)); g.add_widget(self.sug)
        g.add_widget(B("تنفيذ الأمر", self.execute, GREEN))
        self.result = L("النتيجة ستظهر هنا بعد رد جهاز العرض", 60, font_size="14sp"); g.add_widget(self.result)
        g.add_widget(SEC("لوحة تحكم سريعة"))
        grid = GridLayout(cols=2, size_hint_y=None, spacing=dp(5)); grid.bind(minimum_height=grid.setter("height"))
        for lab, cmd in CMD_PAD:
            grid.add_widget(B(lab, lambda cmd=cmd: self.send_text(cmd), GREY, 46))
        g.add_widget(grid)
        g.add_widget(SEC("مستوى الصوت"))
        self.vol = Slider(min=0, max=100, value=60, size_hint_y=None, height=dp(44)); self._vev = None
        def vol_changed(i, v):
            if self._vev: self._vev.cancel()
            self._vev = Clock.schedule_once(lambda dt: self.send_text("صوت %d" % int(v)), 0.6)
        self.vol.bind(value=vol_changed); g.add_widget(self.vol)
        g.add_widget(SEC("آخر الأوامر"))
        self.hist = GridLayout(cols=1, size_hint_y=None, spacing=dp(4)); self.hist.bind(minimum_height=self.hist.setter("height")); g.add_widget(self.hist)
        g.add_widget(B("تحديث فهرس مكتبة المستقبل", lambda: self.send_text("تحديث المكتبة"), BLUE))

    def refresh(self): self.draw_history(); self.suggest()
    def history(self): return list(self.app.store.d["settings"].get("cmd_hist", []))
    def draw_history(self):
        self.hist.clear_widgets()
        h = self.history()
        if not h: self.hist.add_widget(L("لا توجد أوامر سابقة بعد", 36, font_size="13sp"))
        for c in h[:8]:
            self.hist.add_widget(B(c, lambda c=c: self.send_text(c), GREY, 42))
    def remember(self, text):
        s = self.app.store.d["settings"]; h = [x for x in s.get("cmd_hist", []) if x != text]
        s["cmd_hist"] = ([text] + h)[:12]; self.app.store.save(); self.draw_history()
    def suggest(self):
        self.sug.clear_widgets(); q = self.input.text.strip()
        if not q: pool = self.history()[:3] or list(CMD_SUGGEST[:3])
        else: pool = [x for x in CMD_SUGGEST if x.startswith(q) and x != q]
        for x in pool[:3]:
            b = B(x.strip(), lambda x=x: (setattr(self.input, "text", x), setattr(self.input, "focus", True)), GREY, 36)
            self.sug.add_widget(b)

    def execute(self):
        text = self.input.text.strip()
        if not text: return self.app.toast("اكتب الأمر أولاً")
        if self.send_text(text): self.input.text = ""

    def send_text(self, text):
        if self.app.send("command", {"text": text}):
            self.result.text = T("تم إرسال الأمر: " + text + " … بانتظار رد جهاز العرض")
            self.remember(text); return True
        return False


class PyRunner(Page):
    """Write or load a .py file and run it on the Receiver; the output shows on the Receiver screen and comes back here."""
    SAMPLE = "import sys, time\nprint('Python', sys.version.split()[0])\nprint(time.strftime('%H:%M:%S'))\n"
    def __init__(self, app):
        super().__init__(app, "pyrun", "تنفيذ بايثون على جهاز العرض")
        g = scroll_grid(self.body)
        g.add_widget(L("يُنفَّذ الكود داخل جهاز العرض تلقائياً (بعد الاقتران وتفعيل «بايثون» على جهاز العرض) وتظهر النتيجة على شاشته وهنا.", 56, font_size="13sp"))
        self.name = TI("script.py", "اسم الملف", h=44); g.add_widget(self.name)
        self.code = TextInput(text=self.SAMPLE, multiline=True, size_hint_y=None, height=dp(260), write_tab=False, **F)
        g.add_widget(self.code)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(6))
        self.secs = TI("15", "المهلة (ثانية)", h=48, input_filter="int"); row.add_widget(self.secs)
        self.show = TI("30", "مدة العرض (0 = حتى الإغلاق)", h=48, input_filter="int"); row.add_widget(self.show)
        g.add_widget(row)
        g.add_widget(B("تشغيل على جهاز العرض", self.run, GREEN))
        g.add_widget(B("اختيار ملف .py من هذا الجوال", self.load, BLUE))
        g.add_widget(B("مسح الكود", lambda: setattr(self.code, "text", ""), GREY))
        g.add_widget(SEC("ملف أو مشروع كبير (عبر الواي فاي)"))
        g.add_widget(L("لا حد عملي للحجم. اختر ملف .py كبيراً، أو ملف .zip لمجلد كامل (يحفظ الهيكل وتعمل الاستيرادات). يحتاج جهازان على نفس الواي فاي.", 56, font_size="13sp"))
        row2 = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(6))
        self.proj = TI("proj", "اسم المشروع", h=48); row2.add_widget(self.proj)
        self.entry = TI("main.py", "الملف الرئيسي", h=48); row2.add_widget(self.entry)
        g.add_widget(row2)
        g.add_widget(B("اختيار .py أو .zip ← رفع ← تشغيل", self.upload_and_run, GREEN))
        g.add_widget(B("تشغيل المشروع المحفوظ على جهاز العرض", self.run_saved, BLUE))
        self.upl = L("", 30, font_size="13sp"); g.add_widget(self.upl)
        g.add_widget(SEC("النتيجة"))
        self.out = Label(text="", size_hint_y=None, height=dp(160), halign="left", valign="top", color=TH.TEXT_RGBA, font_size="14sp", **F)
        self.out.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        self.out.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(160), v[1] + dp(12))))
        g.add_widget(self.out)

    def _int(self, ti, default, lo, hi):
        try: return max(lo, min(hi, int(ti.text)))
        except (TypeError, ValueError): return default

    def run(self):
        code = self.code.text
        if not code.strip(): return self.app.toast("اكتب الكود أو اختر ملفاً أولاً")
        if len(code.encode("utf-8")) > 40000: return self.app.toast("الكود أكبر من 40 كيلوبايت")
        name = os.path.basename(self.name.text.strip() or "script.py")
        if self.app.send("run_py", {"name": name, "code": code, "timeout": self._int(self.secs, 15, 1, 120),
                                    "show": self._int(self.show, 30, 0, 600), "display": True}):
            self.out.text = T("تم الإرسال … بانتظار النتيجة")

    def load(self):
        def got(path):
            try:
                with open(path, encoding="utf-8") as f: src = f.read()
            except Exception as e: return self.app.toast("تعذر قراءة الملف: %s" % e)
            self.code.text = src; self.name.text = os.path.basename(path)
            self.app.toast("تم تحميل الملف — اضغط تشغيل")
        self.app.pick_local("*", got)

    def _proj_name(self): return (self.proj.text.strip() or "proj")

    def run_saved(self):
        if self.app.send("run_py", {"project": self._proj_name(), "entry": self.entry.text.strip() or "main.py",
                                    "timeout": self._int(self.secs, 15, 1, 120), "show": self._int(self.show, 30, 0, 600), "display": True}):
            self.out.text = T("تم الإرسال … بانتظار النتيجة")

    def upload_and_run(self):
        if not self.app.is_ready(): return self.app.toast("اتصل بجهاز العرض أولاً")
        def got(path):
            low = path.lower()
            if not (low.endswith(".py") or low.endswith(".zip")): return self.app.toast("اختر ملف .py أو .zip")
            if low.endswith(".py") and self.entry.text.strip() in ("", "main.py"): self.entry.text = os.path.basename(path)
            self.app.wifi_bind(force=True)
            r = self.app.rinfo
            if not r: return self.app.toast("لم يُعرف عنوان الواي فاي لجهاز العرض بعد؛ أعد الاتصال وتأكد أنهما على نفس الشبكة")
            proj = self._proj_name(); rel = os.path.basename(path) if low.endswith(".py") else None
            last = [0.0]
            def progress(sent, total):
                now = time.time()
                if now - last[0] > 0.4 or sent >= total:
                    last[0] = now
                    Clock.schedule_once(lambda dt, m="رفع: %d%%" % (100 * sent // max(total, 1)): setattr(self.upl, "text", T(m)), 0)
            def work():
                try:
                    res = transfer.upload_pyproject(r["ip"], r["port"], r["token"], proj, path, rel, progress)
                except Exception as e:
                    msg = "فشل الرفع: %s" % e
                    return Clock.schedule_once(lambda dt: (setattr(self.upl, "text", T(msg)), self.app.toast(msg)), 0)
                Clock.schedule_once(lambda dt: (setattr(self.upl, "text", T("تم الرفع (%s) ✔" % res.get("result", ""))), self.run_saved()), 0)
            threading.Thread(target=work, daemon=True).start()
        self.app.pick_local("*", got)

    def show_result(self, ok, text):
        self.out.text = ("✔ " if ok else "✘ ") + "\n".join(T(l) for l in (text or "").split("\n"))
        self.out.color = (0.5, 1, 0.7, 1) if ok else (1, 0.55, 0.5, 1)


# ---------- other pages ----------
class Remote(Page):
    def __init__(self, app):
        super().__init__(app, "remote", "التحكم عن بعد")
        cmds = [("إخفاء المحتوى", "hide"), ("استعادة آخر عرض", "restore"), ("مسح الشاشة", "clear"),
                ("اختبار اتصال", "ping"), ("إعادة تحميل المعتمد", "reload"),
                ("التالي", "next"), ("السابق", "prev"), ("إيقاف الطوارئ", "emergency_off")]
        g = scroll_grid(self.body)
        for t, ty in cmds:
            g.add_widget(B(t, lambda ty=ty, t=t: confirm(t + "؟", lambda: app.send(ty, {})),
                           RED if ty == "clear" else GREY))
        g.add_widget(L("سطوع شاشة جهاز العرض", 24))
        self.br = Slider(min=0.05, max=1.0, value=1.0, size_hint_y=None, height=dp(44)); self._brev = None
        def br_changed(i, v):
            if self._brev: self._brev.cancel()
            self._brev = Clock.schedule_once(lambda dt: app.send("brightness", {"level": round(v, 2)}), 0.5)
        self.br.bind(value=br_changed); g.add_widget(self.br)
        g.add_widget(B("سطوع تلقائي (حسب النظام)", lambda: app.send("brightness", {"level": -1}), GREY))
        g.add_widget(L("انتقال المشاهد", 24))
        self.tr = SP(T("بدون"), [T(k) for k in TRANS])
        self.tr.bind(text=lambda i, v: app.send("transition", {"mode": next((m for k, m in TRANS.items() if T(k) == v), "none")}))
        g.add_widget(self.tr)
        self.em = TI(hint="نص رسالة الطوارئ"); g.add_widget(self.em)
        g.add_widget(B("إرسال رسالة طوارئ", lambda: confirm("استبدال العرض برسالة الطوارئ؟",
            lambda: app.send("emergency", {"text": self.em.text, "color": "#FFFFFF", "bg": "#B71C1C",
                                           "size": 64, "seconds": 0})), RED))

class Devices(Page):
    def __init__(self, app):
        super().__init__(app, "devices", "إدارة الأجهزة")
        self.info = L("", 60)
        self.body.add_widget(self.info)
        self.body.add_widget(B("بحث واتصال", self.search, BLUE)); self.body.add_widget(B("قطع الاتصال", app.disconnect, GREY))
        self.auto = B("", app.toggle_auto, GREY); self.body.add_widget(self.auto)
        self.body.add_widget(B("اقتران آمن (تشفير)", app.start_pairing, BLUE)); self.body.add_widget(B("إلغاء الاقتران", app.unpair, GREY))
        self.body.add_widget(B("حالة جهاز العرض (البطارية والمساحة)", lambda: app.send("status", {}), GREY))
        self.logv = Label(**F, color=TH.TEXT_RGBA, halign="right", valign="top", size_hint_y=None)
        self.logv.bind(texture_size=lambda i, v: setattr(i, "height", v[1]),
                       width=lambda i, v: setattr(i, "text_size", (v, None)))
        sv = ScrollView(); sv.add_widget(self.logv); self.body.add_widget(sv)
        self._status_event = None

    def search(self):
        self.app.connect()
        self.refresh()

    def on_pre_enter(self, *a):
        self.refresh()
        if self._status_event is None:
            self._status_event = Clock.schedule_interval(lambda dt: self.refresh(), 0.5)

    def on_leave(self, *a):
        if self._status_event is not None:
            self._status_event.cancel()
            self._status_event = None

    def refresh(self):
        wifi = ("واي فاي جهاز العرض: " + self.app.rinfo["ip"]) if self.app.rinfo else "واي فاي: غير معروف بعد"
        link = "مشفّر ✔" if self.app.sec.sess else "غير مقترن — يلزم الاقتران قبل إرسال المحتوى"
        age = ("  |  آخر رد: منذ %d ث" % int(time.time() - self.app.last_ack)) if self.app.last_ack else ""
        self.info.text = T("الحالة: " + self.app.status_text() + "  |  الاقتران: " + link + age + "\n" + wifi)
        self.auto.text = T("اتصال تلقائي عند الفتح: " + ("تشغيل" if self.app.store.d["settings"].get("auto_connect") else "إيقاف"))
        self.logv.text = "\n".join(T(x["t"][11:] + " " + x["m"]) for x in self.app.store.d["log"][-40:][::-1])

class Fonts(Page):
    def __init__(self, app):
        super().__init__(app, "fonts", "مكتبة الخطوط")
        self.v = L("", halign="right"); self.body.add_widget(self.v)
        self.path = TI(hint="مسار ملف الخط (ttf أو otf)"); self.body.add_widget(self.path)
        self.body.add_widget(B("تنزيل خط من Google Fonts", lambda: app.google_font_dialog(self.refresh), GREEN))
        self.body.add_widget(B("استيراد خط", self.imp, BLUE))
        self.body.add_widget(B("حذف الخطوط المستوردة", self.clear, RED))
    def refresh(self): self.v.text = T("الخطوط: " + "، ".join(sorted(self.app.fonts)) or "لا يوجد")
    def imp(self):
        p = self.path.text.strip()
        try:
            shutil.copy(p, self.app.fdir); self.app.scan_fonts(); self.refresh(); self.app.toast("تم الاستيراد")
        except Exception as e: self.app.toast("فشل: %s" % e)
    def clear(self):
        for f in glob.glob(os.path.join(self.app.fdir, "*")): os.remove(f)
        self.app.scan_fonts(); self.refresh()

class Backup(Page):
    def __init__(self, app):
        super().__init__(app, "backup", "النسخ الاحتياطي")
        self.v = L(""); self.body.add_widget(self.v)
        self.body.add_widget(B("نسخ احتياطي الآن", self.backup, BLUE))
        self.path = TI(hint="مسار ملف نسخة للاستعادة"); self.body.add_widget(self.path)
        self.body.add_widget(B("استعادة", self.restore, GREY))
    def backup(self):
        name = "ble-remote-%s.json" % time.strftime("%Y%m%d-%H%M%S")
        p = os.path.join(self.app.bdir, name); self.app.store.export_to(p); msg = p
        try: d = "/sdcard/Download/" + name; shutil.copy(p, d); msg = d
        except Exception: pass
        self.v.text = T("تم: " + msg); self.path.text = msg
    def restore(self):
        try: self.app.store.import_from(self.path.text.strip()); self.v.text = T("تمت الاستعادة")
        except Exception as e: self.v.text = T("فشل: %s" % e)

class ContentHub(Page):
    """One entry point for the local and Receiver-side content libraries."""
    def __init__(self, app):
        super().__init__(app, "content", "مدير المحتوى المتقدم")
        self.stats = L("", 54, halign="right")
        self.body.add_widget(self.stats)
        g = scroll_grid(self.body)
        entries = [
            ("مكتبة وسائط الهاتف", "media", BLUE), ("مكتبة جهاز العرض", "rbrowser", BLUE),
            ("مدير ملفات المستقبل", "files", GREY), ("المشاريع", "projects", GREY),
            ("قوائم التشغيل", "playlists", GREY), ("المشاهد المحفوظة", "scenes_v8", GREY),
            ("الصفحات والتصاميم", "pages", GREY), ("القوالب", "tplv8", GREY),
            ("الجدولة", "sched", GREY), ("النسخ الاحتياطي", "backup", GREY),
        ]
        for title, target, color in entries:
            g.add_widget(B(title, lambda target=target: app.go(target), color, 48))
    def refresh(self):
        d = self.app.store.d
        self.stats.text = T("مكتبة الهاتف: %d وسائط  |  مشاهد: %d  |  مشاريع: %d  |  قوائم تشغيل: %d" %
                            (len(d.get("media", [])), len(d.get("scenes", [])),
                             len(d.get("projects", [])), len(d.get("playlists", []))))


class TextHub(Page):
    """Text editing, reusable snippets, news tickers and font management."""
    def __init__(self, app):
        super().__init__(app, "text_manager", "إدارة النصوص")
        self.body.add_widget(L("إدارة النصوص الثابتة والمتحركة والرسائل المحفوظة والخطوط العربية.", 58))
        for title, target, color in (("محرر النصوص", "text", BLUE), ("استوديو النصوص والأخبار", "news", BLUE),
                                     ("المذكرات والنصوص المحفوظة", "memos", GREY), ("مكتبة الخطوط", "fonts", GREY)):
            self.body.add_widget(B(title, lambda target=target: app.go(target), color, 50))


class DesignHub(Page):
    """Entry point for design canvas, layered studio, layouts and templates."""
    def __init__(self, app):
        super().__init__(app, "design_hub", "استديو التصميم")
        self.body.add_widget(L("أنشئ تصميماً بالسحب والإفلات، أو استخدم الطبقات والقوالب الجاهزة.", 58))
        self.body.add_widget(B("تقسيم الشاشة — محتوى مستقل لكل منطقة", lambda: app.go("zones"), GREEN, 50))
        for title, target, color in (("مصمم الشاشة بالسحب والإفلات", "designer", BLUE),
                                     ("استوديو الطبقات والنصوص المتحركة", "news", BLUE),
                                     ("قوالب التصميم والأخبار", "tplv8", GREY),
                                     ("المشاهد المحفوظة", "scenes_v8", GREY),
                                     ("المشاريع", "projects", GREY)):
            self.body.add_widget(B(title, lambda target=target: app.go(target), color, 50))
        self.body.add_widget(L("داخل مصمم الشاشة ستجد أداة «تقسيم» مع قوالب متعددة للمناطق.", 48))
    def open_split(self):
        self.app.go("designer")
        Clock.schedule_once(lambda *_: self.app.designer.zones(), 0.25)


class EmergencyPage(Page):
    """Emergency overlay controls, with local presets and explicit confirmation before send."""
    PRESETS = {
        "إخلاء فوري": ("يرجى إخلاء المكان بهدوء واتباع تعليمات المسؤولين", "#FFFFFF", "#B71C1C"),
        "تنبيه عام": ("تنبيه مهم — يرجى الانتباه للتعليمات", "#FFFFFF", "#8E0000"),
        "انتهاء الحالة": ("انتهت حالة الطوارئ — يمكن استئناف العرض", "#FFFFFF", "#1B5E20"),
    }
    def __init__(self, app):
        super().__init__(app, "emergency", "وضع الطوارئ")
        self.msg = TI(hint="اكتب رسالة الطوارئ", ml=True, h=100)
        self.fg = "#FFFFFF"; self.bg = "#B71C1C"
        self.seconds = SP(T("حتى الإيقاف اليدوي"), [T(x) for x in ("حتى الإيقاف اليدوي", "10 ثوانٍ", "30 ثانية", "60 ثانية", "5 دقائق")])
        self.preview = L("معاينة رسالة الطوارئ", 76, font_size="22sp")
        with self.preview.canvas.before:
            self.preview_bg_color = Color(*H(self.bg))
            self.preview_bg_rect = Rectangle(pos=self.preview.pos, size=self.preview.size)
        self.preview.bind(pos=self._sync_preview_rect, size=self._sync_preview_rect)
        self.body.add_widget(L("تظهر رسالة الطوارئ فوق العرض الحالي على جهاز المستقبل. الإرسال يتطلب تأكيداً.", 58))
        self.body.add_widget(self.msg); self.msg.bind(text=lambda *_: self.update_preview())
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(4))
        self.fgb = B("لون النص", lambda: pick_color("لون نص الطوارئ", self.fg, self.set_fg), GREY)
        self.bgb = B("خلفية الطوارئ", lambda: pick_color("خلفية الطوارئ", self.bg, self.set_bg), RED)
        row.add_widget(self.fgb); row.add_widget(self.bgb); self.body.add_widget(row)
        self.body.add_widget(self.seconds); self.body.add_widget(self.preview)
        for title in self.PRESETS:
            self.body.add_widget(B(title, lambda title=title: self.use_preset(title), GREY, 42))
        self.body.add_widget(B("إرسال وضع الطوارئ", self.send_alert, RED, 54))
        self.body.add_widget(B("إيقاف الطوارئ واستعادة التحكم", self.stop_alert, GREEN, 50))
        self.body.add_widget(B("حفظ الرسالة ضمن القوالب", self.save_alert, BLUE, 46))
        self.saved = scroll_grid(self.body)
        self.body.add_widget(L("رسائل محفوظة", 30))
    def set_fg(self, value): self.fg = value; self.fgb.background_color = H(value); self.update_preview()
    def set_bg(self, value): self.bg = value; self.bgb.background_color = H(value); self.update_preview()
    def update_preview(self):
        self.preview.text = T(self.msg.text.strip() or "معاينة رسالة الطوارئ")
        self.preview.color = H(self.fg)
        self.preview_bg_color.rgba = H(self.bg)
    def _sync_preview_rect(self, widget, *_):
        self.preview_bg_rect.pos = widget.pos
        self.preview_bg_rect.size = widget.size
    def use_preset(self, title):
        text, fg, bg = self.PRESETS[title]
        self.msg.text = text; self.fg = fg; self.bg = bg
        self.fgb.background_color = H(fg); self.bgb.background_color = H(bg); self.update_preview()
    def _seconds(self):
        value = self.seconds.text
        return next((secs for label, secs in (("حتى الإيقاف اليدوي", 0), ("10 ثوانٍ", 10),
                     ("30 ثانية", 30), ("60 ثانية", 60), ("5 دقائق", 300)) if T(label) == value), 0)
    def send_alert(self):
        text = self.msg.text.strip()
        if not text: return self.app.toast("اكتب رسالة الطوارئ أولاً")
        payload = {"text": text, "color": self.fg, "bg": self.bg, "size": 64, "seconds": self._seconds()}
        confirm("سيتم استبدال العرض الحالي برسالة الطوارئ. هل تريد الإرسال؟",
                lambda: self.app.send("emergency", payload))
    def stop_alert(self):
        confirm("إيقاف رسالة الطوارئ على جهاز المستقبل؟",
                lambda: self.app.send("emergency_off", {}))
    def save_alert(self):
        text = self.msg.text.strip()
        if not text: return self.app.toast("اكتب رسالة قبل الحفظ")
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        name = TI("رسالة طوارئ " + time.strftime("%H:%M"), h=44); box.add_widget(name)
        p = popup("حفظ قالب الطوارئ", box, (0.9, 0.42))
        def save():
            self.app.store.put("alerts", {"name": name.text.strip() or "رسالة طوارئ", "text": text,
                "color": self.fg, "bg": self.bg, "seconds": self._seconds()})
            p.dismiss(); self.refresh(); self.app.toast("تم حفظ قالب الطوارئ")
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("حفظ", save, GREEN)); box.add_widget(row)
    def refresh(self):
        self.saved.clear_widgets()
        for item in self.app.store.items("alerts"):
            row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(3))
            row.add_widget(L(item.get("name", "رسالة")[:24], halign="right"))
            row.add_widget(B("تحميل", lambda item=item: self.load_alert(item), BLUE, 42, .24))
            row.add_widget(B("حذف", lambda item=item: self.delete_alert(item), RED, 42, .2))
            self.saved.add_widget(row)
    def load_alert(self, item):
        self.msg.text = item.get("text", ""); self.fg = item.get("color", "#FFFFFF"); self.bg = item.get("bg", "#B71C1C")
        self.fgb.background_color = H(self.fg); self.bgb.background_color = H(self.bg)
        secs = int(item.get("seconds", 0) or 0)
        self.seconds.text = T({0: "حتى الإيقاف اليدوي", 10: "10 ثوانٍ", 30: "30 ثانية", 60: "60 ثانية", 300: "5 دقائق"}.get(secs, "حتى الإيقاف اليدوي"))
        self.update_preview()
    def delete_alert(self, item):
        confirm("حذف قالب الطوارئ؟", lambda: (self.app.store.delete("alerts", item["id"]), self.refresh()))


class Settings(Page):
    BG_CHOICES = {"كحلي داكن": "#0B1020", "رمادي فحمي": "#12141C", "أزرق ليلي": "#0C1A2E", "أخضر داكن": "#0B1B17"}
    ACCENT_CHOICES = {"كحلي ملكي": "#1F2A44", "ذهبي": "#9C7A2E", "أزرق": "#3B73F2", "فيروزي": "#0D9488", "بنفسجي": "#7C5CFA", "برتقالي": "#EA6A12"}
    UI_SCALES = {"صغير جداً": 0.8, "صغير": 0.9, "عادي": 1.0, "كبير": 1.15, "كبير جداً": 1.3}
    def __init__(self, app):
        super().__init__(app, "settings", "الإعدادات وتخصيص الواجهة")
        s = app.store.d["settings"]
        self.body.add_widget(SEC("المظهر"))
        self.bg_sp = SP(T(next((k for k, v in self.BG_CHOICES.items() if v == s.get("ui_bg")), "كحلي داكن")),
                        [T(k) for k in self.BG_CHOICES])
        self.accent_sp = SP(T(next((k for k, v in self.ACCENT_CHOICES.items() if v == s.get("ui_accent")), "كحلي ملكي")),
                            [T(k) for k in self.ACCENT_CHOICES])
        self.mode_sp = SP(T("فاتح" if TH.MODE == "light" else "داكن"), [T("داكن"), T("فاتح")])
        self.body.add_widget(L("نمط التطبيق (يُعاد تشغيل التطبيق)", 24)); self.body.add_widget(self.mode_sp)
        self.mode_sp.bind(text=lambda i, v: self.change_mode(v))
        fonts = {"الافتراضي": ""}; fonts.update(app.fonts)
        cur = next((n for n, pth in fonts.items() if pth and pth == APP_FONT and pth != _fp("DejaVuSans.ttf")), "الافتراضي")
        self.font_sp = SP(T(cur), [T(n) for n in fonts]); self._ui_fonts = fonts
        self.body.add_widget(L("خط الواجهة (اختر خطاً يدعم العربية، ويُعاد تشغيل التطبيق)", 24)); self.body.add_widget(self.font_sp)
        self.font_sp.bind(text=lambda i, v: self.change_font(v))
        cur_sc = TH.get_pref("ui_scale", 1.0)
        self.scale_sp = SP(T(next((k for k, v in self.UI_SCALES.items() if abs(v - float(cur_sc or 1.0)) < .01), "عادي")), [T(k) for k in self.UI_SCALES])
        self.body.add_widget(L("حجم خط الواجهة (يُعاد تشغيل التطبيق)", 24)); self.body.add_widget(self.scale_sp)
        self.scale_sp.bind(text=lambda i, v: self.change_scale(v))
        self.body.add_widget(L("لون خلفية التطبيق (للنمط الداكن)", 24)); self.body.add_widget(self.bg_sp)
        self.body.add_widget(L("اللون الرئيسي للأزرار", 24)); self.body.add_widget(self.accent_sp)
        self.body.add_widget(B("تطبيق المظهر وحفظه", self.apply_theme, BLUE))
        self.body.add_widget(B("تغيير خلفية التطبيق من معرض الجوال", lambda: app.pick_local("image", app.set_bg), BLUE))
        self.body.add_widget(B("إزالة خلفية التطبيق", lambda: app.set_bg(""), GREY))
        self.body.add_widget(SEC("السلوك"))
        tb = ToggleButton(text=T("مسح النصوص تلقائياً بعد كل إرسال (متوقف افتراضياً)"), size_hint_y=None, height=dp(44), **F,
                          state="down" if s.get("clear_after_send", False) else "normal")
        def _cas(i, st): s["clear_after_send"] = (st == "down"); app.store.save()
        tb.bind(state=_cas); self.body.add_widget(tb)
        td = ToggleButton(text=T("استعادة آخر مسودة عند فتح التطبيق"), size_hint_y=None, height=dp(44), **F,
                          state="down" if s.get("restore_draft", True) else "normal")
        def _rd(i, st): s["restore_draft"] = (st == "down"); app.store.save()
        td.bind(state=_rd); self.body.add_widget(td)
        tc = ToggleButton(text=T("ضبط العناصر تلقائياً داخل حدود الشاشة"), size_hint_y=None, height=dp(44), **F,
                          state="down" if s.get("clamp_screen", True) else "normal")
        def _clp(i, st): s["clamp_screen"] = (st == "down"); app.store.save()
        tc.bind(state=_clp); self.body.add_widget(tc)
        try:
            import role
            self.body.add_widget(B("تبديل دور هذا الجهاز إلى «مستقبل»", lambda: confirm("سيُعاد تشغيل التطبيق كمستقبل. متابعة؟", lambda: (role.clear_role(), role.restart_app())), GREY))
        except ImportError: pass
        self.body.add_widget(SEC("الأمان والجهاز"))
        self.pin = TI(hint="رمز سري جديد (اتركه فارغاً للإلغاء)", password=True); self.body.add_widget(self.pin)
        self.body.add_widget(B("حفظ الرمز السري", self.save_pin, BLUE))
        self.body.add_widget(L("الواجهة عربية من اليمين إلى اليسار. تغيير الخلفية والصورة واللون الرئيسي يُحفظ على الجهاز.", 54))
    def _restart_ask(self, msg):
        try:
            import role
            confirm(msg, lambda: role.restart_app())
        except ImportError: pass
    def change_mode(self, v):
        want = "light" if v == T("فاتح") else "dark"
        if want == TH.MODE: return
        TH.set_pref("mode", want); self.app.store.d["settings"].pop("ui_bg", None); self.app.store.save()
        self._restart_ask("سيُعاد تشغيل التطبيق لتطبيق النمط الجديد. متابعة؟")
    def change_font(self, v):
        name = next((n for n in self._ui_fonts if T(n) == v), "الافتراضي")
        path = self._ui_fonts.get(name, "") or ""
        TH.set_pref("ui_font", path)
        self.app.apply_ui_font(path or _fp("DejaVuSans.ttf"))          # applied at once, no restart needed
        self.app.toast("تم تغيير خط الواجهة. إن ظهرت الحروف مقطّعة فاختر «الافتراضي»")
    def change_scale(self, v):
        val = next((x for k, x in self.UI_SCALES.items() if T(k) == v), 1.0)
        if abs(val - float(TH.get_pref("ui_scale", 1.0) or 1.0)) < .01: return
        TH.set_pref("ui_scale", val)
        self._restart_ask("سيُعاد تشغيل التطبيق لتطبيق حجم الخط الجديد. متابعة؟")
    def apply_theme(self):
        bg = next((v for k, v in self.BG_CHOICES.items() if T(k) == self.bg_sp.text), self.BG_CHOICES["كحلي داكن"])
        accent = next((v for k, v in self.ACCENT_CHOICES.items() if T(k) == self.accent_sp.text), self.ACCENT_CHOICES["كحلي ملكي"])
        self.app.store.d["settings"].update({"ui_bg": bg, "ui_accent": accent}); self.app.store.save()
        self.app.apply_appearance(); self.app.toast("تم حفظ مظهر الواجهة")
    def save_pin(self):
        p = self.pin.text; s = self.app.store.d["settings"]
        s["pin"] = hashlib.sha256(p.encode()).hexdigest() if p else ""
        self.app.store.save(); self.app.toast("تم حفظ إعداد الرمز السري")

class FileManager(Page):
    """Browse, rename and delete files stored on the Receiver; shows free space."""
    def __init__(self, app):
        super().__init__(app, "files", "مدير ملفات جهاز العرض")
        self.info = L("", 44); self.body.add_widget(self.info)
        self.lst = scroll_grid(self.body)
        self.body.add_widget(B("تحديث القائمة", self.refresh, BLUE))
    def refresh(self):
        if not self.app.rinfo:
            self.info.text = T("اتصل بجهاز العرض أولاً (وعلى نفس شبكة الواي فاي)"); return
        def run():
            try: st, d = self.app.rcall("GET", "/files")
            except Exception as e:
                Clock.schedule_once(lambda dt: setattr(self.info, "text", T("تعذر الاتصال: %s" % e)), 0); return
            Clock.schedule_once(lambda dt: self.show(d), 0)
        threading.Thread(target=run, daemon=True).start()
    def show(self, d):
        files = d.get("files", [])
        used = sum(f["size"] for f in files)
        self.info.text = T("الملفات: %d | المستخدم: %s | المتاح: %s" % (len(files), human(used), human(d.get("free", 0))))
        self.lst.clear_widgets()
        for f in files:
            row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
            row.add_widget(L("%s  (%s)%s" % (f["name"][:28], human(f["size"]), "  ناقص" if f.get("partial") else ""), halign="right"))
            row.add_widget(B("تسمية", lambda n=f["name"]: self.rename(n), GREY, 44, 0.3))
            row.add_widget(B("حذف", lambda n=f["name"]: confirm("حذف «%s» من جهاز العرض نهائياً؟" % n, lambda: self.act("/delete?name=" + quote(n))), RED, 44, 0.25))
            self.lst.add_widget(row)
    def act(self, path):
        def run():
            try: st, d = self.app.rcall("POST", path); msg = "تم" if st == 200 else "فشل: %s" % d.get("error", st)
            except Exception as e: msg = "فشل: %s" % e
            Clock.schedule_once(lambda dt: (self.app.toast(msg), self.refresh()), 0)
        threading.Thread(target=run, daemon=True).start()
    def rename(self, old):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        ti = TI(old); box.add_widget(ti)
        p = popup("اسم جديد", box, (0.9, 0.4))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(B("إلغاء", p.dismiss, GREY))
        row.add_widget(B("حفظ", lambda: (p.dismiss(), self.act("/rename?old=%s&new=%s" % (quote(old), quote(ti.text.strip() or old)))), GREEN))
        box.add_widget(row)

class Pad(Widget):
    """Touch pad: swipe = next/previous or brightness, double tap = hide/restore."""
    def __init__(self, app, **kw):
        super().__init__(**kw); self.app = app; self.start = None; self.last_tap = 0.0
        with self.canvas:
            Color(0.08, 0.14, 0.25, 1); self.r = Rectangle()
        self.bind(pos=lambda i, v: setattr(self.r, "pos", v), size=lambda i, v: setattr(self.r, "size", v))
    def on_touch_down(self, t):
        if self.collide_point(*t.pos): t.grab(self); self.start = (t.x, t.y, time.time()); return True
    def on_touch_up(self, t):
        if t.grab_current is not self or not self.start: return False
        t.ungrab(self); x0, y0, t0 = self.start; self.start = None
        dx, dy, dt = t.x - x0, t.y - y0, time.time() - t0
        a = self.app
        if abs(dx) > dp(70) and abs(dx) > abs(dy) * 1.5: a.send("next" if dx < 0 else "prev", {})
        elif abs(dy) > dp(70) and abs(dy) > abs(dx) * 1.5:
            a.level = max(0.05, min(1.0, a.level + (0.15 if dy > 0 else -0.15)))
            a.send("brightness", {"level": round(a.level, 2)})
        elif abs(dx) < dp(15) and abs(dy) < dp(15) and dt < 0.35:
            now = time.time()
            if now - self.last_tap < 0.45:
                a.pad_hidden = not a.pad_hidden; self.last_tap = 0.0
                a.send("hide" if a.pad_hidden else "restore", {})
            else: self.last_tap = now
        return True

class GesturePad(Page):
    def __init__(self, app):
        super().__init__(app, "pad", "لوحة الإيماءات")
        self.body.add_widget(L("اسحب لليسار: التالي  |  لليمين: السابق\nلأعلى/لأسفل: السطوع  |  نقرتان: إخفاء/إظهار", 60))
        self.body.add_widget(Pad(app, size_hint=(1, 1)))

class ReceiverBrowser(Page):
    """Browse the Receiver's own photos/videos/audio (original files, nothing copied), play them,
    control playback, and build playlists from them."""
    def __init__(self, app):
        super().__init__(app, "rbrowser", "متصفح جهاز العرض")
        self.items = []; self.kind = "image"; self.sel = {}; self.repeat = False; self.cover = False
        r0 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        self.kinds = {"صور": "image", "فيديو": "video", "صوت": "audio"}
        self.ks = SP(T("صور"), [T(k) for k in self.kinds], size_hint_x=.28)
        self.ks.bind(text=lambda i, v: self.set_kind(v))
        self.q = TI(hint="بحث بالاسم"); self.q.bind(text=lambda *_: self.show())
        r0.add_widget(self.ks); r0.add_widget(self.q); r0.add_widget(B("تحديث", self.load, BLUE, 44, 0.22))
        self.cnt = L("", 24); self.lst = scroll_grid(self.body)
        self.body.add_widget(r0); self.body.add_widget(self.cnt)
        # playback panel
        self.state = L("لا يوجد تشغيل", 28)
        r1 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for t, cb in (("السابق", lambda: app.send("prev", {})), ("-10ث", lambda: self.ctl("seek", -10000)),
                      ("تشغيل/إيقاف مؤقت", lambda: self.ctl("toggle")), ("+10ث", lambda: self.ctl("seek", 10000)),
                      ("التالي", lambda: app.send("next", {}))):
            r1.add_widget(B(t, cb, GREY, 44))
        r2 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        self.vol = Slider(min=0, max=100, value=50); self._vev = None
        def vol_changed(i, v):
            if self._vev: self._vev.cancel()
            self._vev = Clock.schedule_once(lambda dt: self.ctl("volume", int(v)), 0.4)
        self.vol.bind(value=vol_changed)
        r2.add_widget(L("الصوت")); r2.add_widget(self.vol)
        r2.add_widget(B("إيقاف الوسائط", lambda: app.send("command", {"text": "اوقف الوسائط"}), RED, 44, 0.35))
        # selection / playlist row
        r3 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        self.secs = TI("10", hint="ثواني للصور", input_filter="int", h=44, size_hint_x=.22)
        self.rep = ToggleButton(text=T("تكرار"), size_hint_x=.2, **F); self.rep.bind(state=lambda i, v: setattr(self, "repeat", v == "down"))
        self.fit = ToggleButton(text=T("ملء الشاشة"), size_hint_x=.3, **F); self.fit.bind(state=lambda i, v: setattr(self, "cover", v == "down"))
        r3.add_widget(self.secs); r3.add_widget(self.rep); r3.add_widget(self.fit)
        r4 = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
        r4.add_widget(B("تشغيل المحدد كقائمة", self.play_selected, GREEN)); r4.add_widget(B("حفظ كمشروع", self.save_selected, BLUE))
        for w in (self.state, r1, r2, r3, r4): self.body.add_widget(w)
        Clock.schedule_interval(self.poll_state, 2.0)
    def on_pre_enter(self, *a): self.load()
    def set_kind(self, v):
        self.kind = next((m for k, m in self.kinds.items() if T(k) == v), "image"); self.show()
    def load(self):
        if not self.app.rinfo:
            self.cnt.text = T("اتصل بجهاز العرض أولاً (وعلى نفس شبكة الواي فاي)"); return
        def run():
            try: st, d = self.app.rcall("GET", "/list"); items = d if isinstance(d, list) else []
            except Exception as e:
                Clock.schedule_once(lambda dt: setattr(self.cnt, "text", T("تعذر الاتصال: %s" % e)), 0); return
            Clock.schedule_once(lambda dt: (setattr(self, "items", items), self.show()), 0)
        threading.Thread(target=run, daemon=True).start()
    def show(self):
        rows, total = mediaplan.filter_items(self.items, self.kind, self.q.text)
        self.cnt.text = T("%d ملف  |  المحدد: %d" % (total, len(self.sel)))
        self.lst.clear_widgets(); r = self.app.rinfo or {}
        for it in rows:
            row = BoxLayout(size_hint_y=None, height=dp(64), spacing=dp(3))
            cb = ToggleButton(text="✓", size_hint_x=.12, state="down" if it["uri"] in self.sel else "normal")
            cb.bind(state=lambda i, v, it=it: self.toggle(it, v == "down"))
            row.add_widget(cb)
            if self.kind != "audio" and r:
                row.add_widget(AsyncImage(source="http://%s:%d/thumb?t=%s&uri=%s" % (r["ip"], r["port"], r["token"], quote(it["uri"], safe="")), size_hint_x=.22))
            row.add_widget(L(it.get("name", "")[:30], halign="right"))
            row.add_widget(B("تشغيل", lambda it=it: self.play_one(it), GREEN, 44, 0.25))
            self.lst.add_widget(row)
    def toggle(self, it, on):
        if on: self.sel[it["uri"]] = it
        else: self.sel.pop(it["uri"], None)
        self.cnt.text = T("المحدد: %d" % len(self.sel))
    def play_one(self, it):
        sc = mediaplan.scene_for(it, self.repeat, self.cover)
        confirm("عرض «%s» على جهاز العرض؟" % it.get("name", ""), lambda: self.app.send("apply_scene", sc))
    def chosen(self): return [i for i in self.items if i["uri"] in self.sel]
    def play_selected(self):
        its = self.chosen()
        if not its: return self.app.toast("حدد ملفاً واحداً على الأقل")
        pl = mediaplan.playlist_payload(its, self.secs.text, self.repeat, self.cover)
        confirm("عرض %d ملف كقائمة تشغيل؟" % len(its), lambda: self.app.send("apply_playlist", pl))
    def save_selected(self):
        its = self.chosen()
        if not its: return self.app.toast("حدد ملفاً واحداً على الأقل")
        pl = mediaplan.playlist_payload(its, self.secs.text, self.repeat, self.cover)
        self.app.store.put("projects", {"name": "قائمة " + time.strftime("%m-%d %H:%M"), "scenes": pl["scenes"], "secs": pl["secs"]})
        self.app.toast("تم الحفظ في المشاريع (لم يُرسل)")
    def ctl(self, action, value=0): self.app.send("media", {"action": action, "value": value})
    def poll_state(self, dt):
        if self.app.sm.current == "rbrowser" and self.app.is_ready(): self.ctl("status")
    def show_state(self):
        st = self.app.media_state or {}
        if st.get("kind") in ("video", "audio"):
            self.state.text = T("%s | %s / %s | %s" % ("فيديو" if st["kind"] == "video" else "صوت", mediaplan.fmt_time(st.get("pos")),
                                                    mediaplan.fmt_time(st.get("dur")), "يعمل" if st.get("playing") else "متوقف مؤقتاً"))
        else: self.state.text = T("لا يوجد تشغيل")

class NewsStudio(Page):
    """V8 text & news studio: an independent main-text layer + an independent news ticker, live preview."""
    def __init__(self, app):
        super().__init__(app, "news", "استوديو النصوص والأخبار")
        self.tab = "main"; self._ev = None; self.ratio = 16 / 9
        self.new_scene()
        self.pvbox = FloatLayout(size_hint_y=None, height=dp(200))
        self.pv = FloatLayout(size_hint=(None, None))
        with self.pv.canvas.before:
            self.pc = Color(*H(self.bg)); self.pr = Rectangle()
        self.pv.bind(pos=lambda i, v: setattr(self.pr, "pos", v), size=lambda i, v: setattr(self.pr, "size", v))
        self.lv = LayersView(font=APP_FONT, fonts=BUNDLED, size_hint=(1, 1)); self.pv.add_widget(self.lv)
        self.pvbox.add_widget(self.pv); self.pvbox.bind(pos=self.fit, size=self.fit)
        self.body.add_widget(self.pvbox)
        tabs = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for key, name in (("main", "النص الرئيسي"), ("news", "شريط الأخبار"), ("scene", "المشهد")):
            tabs.add_widget(B(name, lambda k=key: self.show_tab(k), BLUE, 44))
        self.body.add_widget(tabs)
        self.panel = scroll_grid(self.body)
        r1 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for name, cb, col in (("مشهد جديد", lambda: (self.new_scene(), self.refresh()), GREY), ("قوالب", lambda: app.go("tplv8"), GREY),
                              ("اتجاه المعاينة", self.flip, GREY), ("إعادة تشغيل", self.replay, GREY)):
            r1.add_widget(B(name, cb, col, 44))
        r2 = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
        r2.add_widget(B("حفظ كمشهد", self.save_dialog, BLUE)); r2.add_widget(B("إرسال واعتماد وعرض", self.send_now, GREEN))
        self.body.add_widget(r1); self.body.add_widget(r2)
        Clock.schedule_once(lambda dt: self.refresh(), 0.3)

    # ---- scene state
    def new_scene(self):
        self.bg = "#FFFFFF"; self.extra = {}; self.tpl = ""
        self.layers = [S.normalize_layer({"id": "main", "kind": "text", "name": "النص الرئيسي", "x": .08, "y": .32, "w": .84, "h": .4,
                                          "text": "اكتب النص الرئيسي هنا", "size": .09, "anim_in": "fade"}),
                       S.normalize_layer({"id": "news", "kind": "ticker", "name": "شريط الأخبار", "x": 0, "y": .03, "w": 1, "h": .1,
                                          "items": ["الخبر الأول", "الخبر الثاني", "الخبر الثالث"], "bg": "#B71C1C", "size": .05})]

    def load_scene(self, scene):
        if isinstance(scene, dict) and scene.get("zones"):
            self.app.sm.get_screen("zones").load_scene(scene); return self.app.go("zones")
        sc = S.normalize_scene(scene)
        self.bg = sc.get("bg", "#FFFFFF"); self.tpl = sc.get("tpl", "")
        self.layers = sc.get("layers", [])
        self.extra = {k: v for k, v in sc.items() if k not in ("layers", "bg", "tpl")}
        for lid, kind, extra in (("main", "text", {"text": "", "hidden": True}), ("news", "ticker", {"hidden": True})):
            if not S.find(self.layers, lid): S.add_layer(self.layers, dict(extra, id=lid, kind=kind, name=lid))
        self.panel.clear_widgets(); self.build_panel(); self.refresh()

    def payload(self):
        self.layers[:] = S.normalize_scene({"layers": self.layers})["layers"]
        sc = dict(self.extra); sc["bg"] = self.bg; sc["layers"] = copy.deepcopy(self.layers)
        if self.tpl: sc["tpl"] = self.tpl
        return sc

    def get(self, lid, key): return S.find(self.layers, lid).get(key)
    def set(self, lid, key, val):
        l = S.find(self.layers, lid)
        if l is not None: l[key] = val; self.touch()

    # ---- preview
    def on_pre_enter(self, *a): self.build_panel(); self.refresh()
    def fit(self, *a):
        W, Hh = self.pvbox.size; w = min(W, Hh * self.ratio); h = w / self.ratio
        self.pv.size = (w, h); self.pv.pos = (self.pvbox.x + (W - w) / 2, self.pvbox.y + (Hh - h) / 2)
    def flip(self): self.ratio = 9 / 16 if self.ratio > 1 else 16 / 9; self.fit(); self.touch()
    def touch(self):
        if self._ev: self._ev.cancel()
        self._ev = Clock.schedule_once(lambda dt: self.refresh(), 0.35)
    def refresh(self):
        self.fit(); self.pc.rgba = H(self.bg)
        self.lv.set_layers(S.normalize_scene({"layers": self.layers})["layers"])
    def replay(self):
        for lid in list(self.lv.rt): self.lv.control(lid, "restart")

    # ---- panel builders
    def show_tab(self, k): self.tab = k; self.build_panel()
    def _row(self, label, widget, h=44):
        row = BoxLayout(size_hint_y=None, height=dp(h), spacing=dp(4))
        row.add_widget(L(label, size_hint_x=.32, halign="right")); row.add_widget(widget); self.panel.add_widget(row)
    def slider(self, lid, key, label, lo, hi):
        sl = Slider(min=lo, max=hi, value=float(self.get(lid, key) or 0))
        sl.bind(value=lambda i, v: self.set(lid, key, v)); self._row(label, sl)
    def choice(self, lid, key, label, mapping):
        cur = self.get(lid, key); name = next((k for k, v in mapping.items() if v == cur), next(iter(mapping)))
        sp = SP(T(name), [T(k) for k in mapping])
        sp.bind(text=lambda i, v: self.set(lid, key, next((m for k, m in mapping.items() if T(k) == v), cur)))
        self._row(label, sp)
    def color(self, lid, key, label):
        cur = self.get(lid, key) or "#000000"
        b = RoundBtn(background_color=H(cur))
        def done(v): self.set(lid, key, v); b.background_color = H(v)
        b.bind(on_release=lambda *_: pick_color(label, self.get(lid, key) or "#000000", done)); self._row(label, b)
    def entry(self, lid, key, label, as_lines=False):
        v = self.get(lid, key); ti = TI("\n".join(v) if as_lines else v, ml=True, h=110)
        ti.bind(text=lambda i, t: self.set(lid, key, t.splitlines() if as_lines else t)); self._row(label, ti, 110)
    def geometry(self, lid):
        for key, label, lo, hi in (("x", "الموضع أفقياً", 0, 1), ("y", "الموضع عمودياً", 0, 1), ("w", "العرض", .1, 1),
                                   ("h", "الارتفاع", .04, 1), ("opacity", "الشفافية", 0, 1), ("rotation", "التدوير", -180, 180)):
            self.slider(lid, key, label, lo, hi)
    def style(self, lid):
        self.slider(lid, "size", "حجم الخط", .02, .6); self.color(lid, "color", "لون النص"); self.choice(lid, "font", "نوع الخط", V8_FONT)
        self.choice(lid, "autofit", "ملاءمة النص للإطار", {"لا (الحجم كما اخترته)": False, "نعم (يصغّر ليدخل الإطار)": True})
        self.choice(lid, "autocolor", "تلوين تلقائي (قوس قزح، يتجاهل لون النص)", {"لا": False, "نعم": True})
        self.color(lid, "bg", "لون الخلفية"); self.slider(lid, "bg_opacity", "شفافية الخلفية", 0, 1); self.choice(lid, "align", "المحاذاة", V8_ALIGN)
    def anims(self, lid):
        self.choice(lid, "anim_in", "تأثير الظهور", V8_IN); self.slider(lid, "dur", "مدة التأثير (ث)", .1, 5)
        self.choice(lid, "anim_out", "تأثير الاختفاء", V8_OUT); self.slider(lid, "hold", "الاختفاء بعد (ث، 0=لا)", 0, 120)
    def cmd_row(self, lid, pairs):
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for name, act in pairs: row.add_widget(B(name, lambda a=act: self.live(lid, a), GREY, 44))
        self.panel.add_widget(row)
    def live(self, lid, action):                      # applies to the preview and, if connected, to the Receiver
        self.lv.control(lid, action)
        if self.app.is_ready(): self.app.send("layer", {"id": lid, "action": action})
        else: self.app.toast("تم على المعاينة فقط (غير متصل)")

    def build_panel(self):
        self.panel.clear_widgets()
        if self.tab == "main":
            self.cmd_row("main", (("إخفاء", "hide"), ("إظهار", "show"), ("إعادة الحركة", "restart")))
            self.entry("main", "text", "النص"); self.style("main"); self.anims("main"); self.geometry("main")
        elif self.tab == "news":
            self.cmd_row("news", (("إيقاف الحركة", "pause"), ("استئناف", "resume"), ("إخفاء", "hide"), ("إظهار", "show")))
            self.entry("news", "items", "الأخبار (سطر لكل خبر)", as_lines=True)
            self.choice("news", "mode", "نمط العرض", V8_MODE); self.choice("news", "dir", "اتجاه الحركة", V8_DIR)
            self.slider("news", "speed", "السرعة", 1, 10); self.slider("news", "seq_hold", "مدة كل خبر (متتابع)", 1, 30)
            sep = SP(T("✦"), list(V8_SEP)); sep.bind(text=lambda i, v: self.set("news", "sep", V8_SEP.get(v, "  ✦  "))); self._row("الفاصل بين الأخبار", sep)
            self.style("news"); self.choice("news", "anim_in", "تأثير الظهور", V8_IN); self.geometry("news")
        else:
            bgb = RoundBtn(background_color=H(self.bg))
            def done(v): self.bg = v; bgb.background_color = H(v); self.touch()
            bgb.bind(on_release=lambda *_: pick_color("خلفية المشهد", self.bg, done)); self._row("خلفية المشهد", bgb)
            others = [l for l in self.layers if l["id"] not in ("main", "news")]
            self.panel.add_widget(L("طبقات إضافية من القالب: %d%s" % (len(others), "  (" + "، ".join((l.get("name") or l["id"]) for l in others[:6]) + ")" if others else ""), 60))
            self.panel.add_widget(L("لتعديل نصوص القالب الإضافية افتح القالب من «قوالب» وغيّر الحقول.", 40))

    # ---- actions
    def send_now(self):
        sc = self.payload()
        self.app.send_scene(sc)
    def save_dialog(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); ti = TI("مشهد " + time.strftime("%H:%M")); box.add_widget(ti)
        p = popup("اسم المشهد", box, (0.9, 0.4)); row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        def save():
            p.dismiss(); self.app.store.put("scenes", {"name": ti.text.strip() or "مشهد", "scene": self.payload()}); self.app.toast("تم حفظ المشهد")
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("حفظ", save, GREEN)); box.add_widget(row)

class SceneThumb(FloatLayout):
    """Tiny read-only drawing of a scene (background, bars, first line of each text) for galleries."""
    def __init__(self, scene, **kw):
        super().__init__(**kw)
        bg = (scene or {}).get("bg", "#1B2540")
        with self.canvas.before:
            Color(*H(bg)); self._r = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=lambda i, v: setattr(self._r, "pos", v), size=lambda i, v: setattr(self._r, "size", v))
        for l in (scene or {}).get("layers", []):
            try:
                if l.get("hidden"): continue
                hint = {"x": float(l["x"]), "y": float(l["y"])}; sh = (float(l["w"]), float(l["h"]))
                if l.get("kind") == "box":
                    w = Widget(size_hint=sh, pos_hint=hint)
                    with w.canvas:
                        Color(*H(l.get("bg") or "#000000")[:3], float(l.get("bg_opacity", 1) or 1)); rr = Rectangle(pos=w.pos, size=w.size)
                    w.bind(pos=lambda i, v, rr=rr: setattr(rr, "pos", v), size=lambda i, v, rr=rr: setattr(rr, "size", v))
                    self.add_widget(w)
                elif l.get("kind") in ("text", "ticker"):
                    txt = l.get("text") or ((l.get("items") or [""])[0] if l.get("kind") == "ticker" else "")
                    if not str(txt).strip(): continue
                    lab = Label(text=T(str(txt).split("\n")[0][:40]), size_hint=sh, pos_hint=hint, color=H(l.get("color") or "#FFFFFF"), **F)
                    lab.bind(size=lambda i, v: setattr(i, "text_size", v))
                    lab.bind(height=lambda i, v, k=float(l.get("size", .06) or .06): setattr(i, "font_size", max(6, min(dp(16), v * .5))))
                    lab.halign = "center"; lab.valign = "middle"
                    self.add_widget(lab)
            except Exception:
                continue

class TemplateCard(ButtonBehavior, BoxLayout):
    def __init__(self, name, scene, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(150), padding=dp(6), spacing=dp(6), **kw)
        TH.paint(self, TH.SURFACE, 16, TH.BORDER)
        self.add_widget(SceneThumb(scene, size_hint=(1, 1)))
        self.add_widget(L(name, 26, font_size="14sp"))

class TemplatesV8(Page):
    """Ready-made, editable templates: pick one, fill the fields, open it in the studio."""
    def __init__(self, app):
        super().__init__(app, "tplv8", "قوالب الأخبار والإعلانات")
        sv = ScrollView(bar_width=dp(3)); g = GridLayout(cols=2, size_hint_y=None, spacing=dp(10), padding=[0, 0, 0, dp(10)])
        g.bind(minimum_height=g.setter("height")); sv.add_widget(g); self.body.add_widget(sv)
        for t in S.TEMPLATES:
            try: sc = S.build_template(t["id"])
            except Exception: sc = None
            card = TemplateCard(t["name"], sc); card.bind(on_release=lambda i, t=t: self.edit(t)); g.add_widget(card)
    def edit(self, t):
        d = t["defaults"]; box = BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(6)); ins = {}
        for key, label, ml in (("title", "العنوان", False), ("main", "النص الرئيسي", False), ("sub", "نص إضافي", False), ("ticker", "الأخبار (سطر لكل خبر)", True)):
            box.add_widget(L(label, 22)); v = d.get(key, ""); ins[key] = TI("\n".join(v) if isinstance(v, list) else v, ml=ml, h=90 if ml else 44); box.add_widget(ins[key])
        p = popup(t["name"], box, (0.94, 0.9)); row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        def build(): return S.build_template(t["id"], {k: w.text for k, w in ins.items()})
        def open_():
            p.dismiss(); st = self.app.sm.get_screen("news"); st.load_scene(build()); self.app.go("news")
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("فتح في الاستوديو", open_, BLUE))
        row.add_widget(B("إرسال", lambda: (p.dismiss(), self.app.send_scene(build())), GREEN)); box.add_widget(row)

class Soon(Page):
    def __init__(self, app, key, title, why):
        super().__init__(app, key, title)
        self.body.add_widget(L(why))

# ---------- Workspace: live preview + a customizable bar of named cells ----------
FIT_MODES = {"احتواء": "contain", "تغطية": "cover", "تمديد": "fill", "تصغير فقط": "scale-down"}

class DragFloat(FloatLayout):
    """Preview surface. While `on_drag` is set, touching/dragging inside it reports the finger as (fx, fy) fractions."""
    on_drag = None
    on_drop = None
    on_pinch = None                                   # callback(phase "start"|"move"|"end", scale) for two-finger zoom
    _tp = None; _pinching = False; _d0 = 1.0
    def _frac(self, t): return (t.x - self.x) / max(self.width, 1), (t.y - self.y) / max(self.height, 1)
    def _dist(self):
        a, b = list(self._tp.values())[:2]; return math.hypot(a.x - b.x, a.y - b.y)
    def on_touch_down(self, t):
        if (self.on_drag or self.on_pinch) and self.collide_point(*t.pos):
            if self._tp is None: self._tp = {}
            self._tp[t.uid] = t; t.grab(self)
            if self.on_pinch and len(self._tp) == 2:
                self._d0 = max(1.0, self._dist()); self._pinching = True; self.on_pinch("start", 1.0)
            elif self.on_drag and len(self._tp) == 1: self.on_drag(*self._frac(t))
            return True
        return super().on_touch_down(t)
    def on_touch_move(self, t):
        if t.grab_current is self:
            if self._pinching and self._tp and len(self._tp) >= 2: self.on_pinch("move", self._dist() / self._d0)
            elif self.on_drag and not self._pinching: self.on_drag(*self._frac(t))
            return True
        return super().on_touch_move(t)
    def on_touch_up(self, t):
        if t.grab_current is self:
            t.ungrab(self)
            if self._tp: self._tp.pop(t.uid, None)
            if self._pinching:
                if len(self._tp or {}) < 2: self._pinching = False; self.on_pinch("end", 1.0)
            elif self.on_drag and self.on_drop: self.on_drop()          # only after a real drag, not after every tap
            return True
        return super().on_touch_up(t)

class PlaceMock(Widget):
    """Little screen mock-up: grey = the Receiver screen, green = where the picture will appear."""
    def __init__(self, get, ratio, **kw):
        super().__init__(**kw); self.get, self.ratio = get, ratio
        self.bind(pos=self.redraw, size=self.redraw)
    def redraw(self, *a):
        self.canvas.clear()
        W, Hh = self.size; w = max(1.0, min(W, Hh * self.ratio)); h = w / self.ratio
        x0, y0 = self.x + (W - w) / 2, self.y + (Hh - h) / 2
        x, y, ww, hh = self.get()
        with self.canvas:
            Color(.12, .14, .2, 1); Rectangle(pos=(x0, y0), size=(w, h))
            Color(.2, .8, .5, .6); Rectangle(pos=(x0 + x * w, y0 + y * h), size=(ww * w, hh * h))
            Color(1, 1, 1, 1); Line(rectangle=(x0, y0, w, h), width=1.2)


class StatusDot(Widget):
    """Small round connection light: green = connected, amber = working, red = problem, grey = not connected."""
    COL = {"ready": "#22C55E", "scanning": "#F59E0B", "connecting": "#F59E0B", "idle": "#64748B", "disconnected": "#EF4444"}
    def __init__(self, **kw):
        super().__init__(size_hint=(None, 1), width=dp(18), **kw)
        with self.canvas:
            self._c = Color(*H("#64748B")); self._e = Ellipse(pos=self.pos, size=(dp(11), dp(11)))
        self.bind(pos=self._upd, size=self._upd)
    def _upd(self, *a):
        d = dp(11); self._e.size = (d, d); self._e.pos = (self.center_x - d / 2, self.center_y - d / 2)
    def show(self, state):
        self._c.rgba = H(self.COL.get(state, "#EF4444"))

class Workspace(Screen):
    """Main screen. Top: live preview. Bottom: N cells (4..10). A cell opens a settings panel, runs an action,
    or opens one of the older screens. Cells can hold a whole group or a single setting (see workspace_model)."""
    def __init__(self, app):
        super().__init__(name="home")
        self.app = app; self._ev = None; self.ratio = 16 / 9; self.open_i = None; self.sel = None; self.sel_img = None; self.drag_target = None; self._vol = None
        self.screens = dict(app.page_titles)
        self.cfg = WM.normalize(app.store.d["settings"].get("ws"), self.screens)
        self.hist = []; self.hidx = -1; self._rev = None
        self.new_scene(); self._restore_draft()
        root = BoxLayout(orientation="vertical", padding=dp(6), spacing=dp(4)); self.add_widget(root)
        top = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        top.add_widget(B("تخصيص", self.customize, GREY, 44, 0.2))
        top.add_widget(B("↶", self.undo, GREY, 44, 0.1)); top.add_widget(B("↷", self.redo, GREY, 44, 0.1))
        self.dot = StatusDot(); top.add_widget(self.dot); top.add_widget(app.status)
        top.add_widget(B("معاينة", self.preview, BLUE, 44, 0.2))
        top.add_widget(B("إرسال واعتماد وعرض", self.send_now, GREEN, 44, 0.4)); root.add_widget(top)
        self.pvbox = FloatLayout()
        self.pv = DragFloat(size_hint=(None, None)); self.pv.on_drop = self.drop; self.pv.on_pinch = self.pinch; self._pz = None
        with self.pv.canvas.before:
            self.pc = Color(*H(self.bg)); self.pr = Rectangle()
        self.pv.bind(pos=lambda i, v: setattr(self.pr, "pos", v), size=lambda i, v: setattr(self.pr, "size", v))
        self.pimg = Image(size_hint=(1, 1), allow_stretch=True, keep_ratio=True, opacity=0)
        self.pnote = L("", 30, font_size="13sp", pos_hint={"x": 0, "y": 0})
        self.lv = LayersView(font=APP_FONT, fonts=BUNDLED, resolver=lambda d: self.app.thumb_path(d.get("path")) if d.get("path") else None, size_hint=(1, 1))
        for w in (self.pimg, self.lv, self.pnote): self.pv.add_widget(w)
        self.pvbox.add_widget(self.pv); self.pvbox.bind(pos=self.fit, size=self.fit); root.add_widget(self.pvbox)
        # settings panel (closed = zero height)
        self.panel = BoxLayout(orientation="vertical", size_hint_y=None, height=0, opacity=0, padding=[dp(10), dp(8), dp(10), dp(6)], spacing=dp(4))
        with self.panel.canvas.before:
            Color(*H(TH.SURFACE)[:3], .98); self.panel_r = RoundedRectangle(radius=[dp(22), dp(22), 0, 0])
        self.panel.bind(pos=lambda i, v: setattr(self.panel_r, "pos", v), size=lambda i, v: setattr(self.panel_r, "size", v))
        hdr = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(4))
        hdr.add_widget(B("إغلاق", self.close_panel, GREY, 38, 0.28)); self.ptitle = L("", 38, font_size="17sp"); hdr.add_widget(self.ptitle)
        self.panel.add_widget(hdr)
        sv = ScrollView(); self.pg = GridLayout(cols=1, size_hint_y=None, spacing=dp(4))
        self.pg.bind(minimum_height=self.pg.setter("height")); sv.add_widget(self.pg); self.panel.add_widget(sv)
        root.add_widget(self.panel)
        self.bar = GridLayout(cols=3, size_hint_y=None, spacing=dp(4)); root.add_widget(self.bar)
        self.build_bar()
        Clock.schedule_once(lambda dt: self.refresh(), 0.3)
        Clock.schedule_once(lambda dt: self._record(), 0.8)
        Clock.schedule_interval(lambda dt: self.dot.show(self.app.ble_state()), 1.0)

    # ---- undo / redo + autosaved draft
    def _snap(self):
        return {"bg": self.bg, "layers": copy.deepcopy(self.layers), "visual": copy.deepcopy(self.visual), "audio": copy.deepcopy(self.audio)}
    def _sched_rec(self):
        if self._rev: self._rev.cancel()
        self._rev = Clock.schedule_once(lambda dt: self._record(), 0.8)
    def _record(self):
        try:
            sn = self._snap()
            if self.hist and 0 <= self.hidx < len(self.hist) and self.hist[self.hidx] == sn: return
            del self.hist[self.hidx + 1:]; self.hist.append(sn)
            if len(self.hist) > 50: self.hist.pop(0)
            self.hidx = len(self.hist) - 1
            self.app.store.d["settings"]["draft"] = sn; self.app.store.save()
        except Exception:
            pass
    def _restore(self, sn):
        self.bg = sn["bg"]; self.layers = copy.deepcopy(sn["layers"]); self.visual = copy.deepcopy(sn["visual"]); self.audio = copy.deepcopy(sn["audio"])
        self.sel = next((l["id"] for l in self.extras()), None); self.sel_img = next((l["id"] for l in self.imgs()), None)
        self.refresh(); self.reopen()
    def undo(self):
        self._record()                                   # keep any change made in the last moments
        if self.hidx <= 0: return self.app.toast("لا يوجد ما يُتراجع عنه")
        self.hidx -= 1; self._restore(self.hist[self.hidx]); self.app.toast("تم التراجع")
    def redo(self):
        if self.hidx >= len(self.hist) - 1: return self.app.toast("لا يوجد ما يُعاد")
        self.hidx += 1; self._restore(self.hist[self.hidx]); self.app.toast("تمت الإعادة")
    def _restore_draft(self):
        s = self.app.store.d["settings"]
        if not s.get("restore_draft", True): return
        try:
            d = s.get("draft")
            if not (isinstance(d, dict) and d.get("layers")): return
            sc = S.normalize_scene({"bg": d.get("bg"), "layers": d.get("layers")})
            layers = sc.get("layers") or []
            if not layers: return
            if not S.find(layers, "main"): S.add_layer(layers, {"id": "main", "kind": "text", "name": "النص الرئيسي", "text": "", "hidden": True})
            self.bg = sc.get("bg") or self.bg; self.layers = layers
            self.visual = d.get("visual") or None; self.audio = d.get("audio") or None
            self.sel = next((l["id"] for l in self.extras()), None); self.sel_img = next((l["id"] for l in self.imgs()), None)
        except Exception:
            self.new_scene()

    # ---- scene state
    def new_scene(self):
        self.bg = "#FFFFFF"; self.visual = None; self.audio = None; self.sel = None; self.sel_img = None
        self.layers = [S.normalize_layer({"id": "main", "kind": "text", "name": "النص الرئيسي", "x": .08, "y": .32, "w": .84,
                                          "h": .4, "text": "اكتب النص هنا", "size": .09, "anim_in": "fade"})]
    def load_scene(self, scene):
        if isinstance(scene, dict) and scene.get("zones"):                 # a split-screen layout opens in its own studio
            self.app.sm.get_screen("zones").load_scene(scene); return self.app.go("zones")
        sc = S.normalize_scene(scene)
        self.bg = sc.get("bg", "#FFFFFF"); self.layers = sc.get("layers", [])
        if not S.find(self.layers, "main"): S.add_layer(self.layers, {"id": "main", "kind": "text", "name": "النص الرئيسي", "text": "", "hidden": True})
        self.visual = sc.get("visual") or None; self.audio = sc.get("audio") or None
        self.sel = next((l["id"] for l in self.extras()), None); self.sel_img = next((l["id"] for l in self.imgs()), None)
        self.refresh(); self.reopen()
    def payload(self):
        self.layers[:] = S.normalize_scene({"layers": self.layers})["layers"]
        if self.clamp():
            for l in self.layers: S.fit_layer(l)
        sc = {"bg": self.bg, "layers": copy.deepcopy(self.layers)}
        if self.visual: sc["visual"] = dict(self.visual)
        if self.audio: sc["audio"] = dict(self.audio)
        return sc
    def get(self, lid, key):
        l = S.find(self.layers, lid); return l.get(key) if l else None
    def set(self, lid, key, val):
        l = S.find(self.layers, lid)
        if l is not None:
            l[key] = val
            if key in ("x", "y", "w", "h") and self.clamp(): S.fit_layer(l)          # nothing leaves the screen
            self.touch()
    def clamp(self): return bool(self.app.store.d["settings"].get("clamp_screen", True))
    def extras(self): return [l for l in self.layers if l["kind"] == "text" and l["id"] not in ("main", "news", "title")]
    def imgs(self): return [l for l in self.layers if l["kind"] == "image"]

    # ---- preview
    def on_pre_enter(self, *a):
        if getattr(self.app, "screen_ratio", None): self.ratio = self.app.screen_ratio       # same shape as the Receiver screen
        self.refresh()
    def fit(self, *a):
        W, Hh = self.pvbox.size
        if W <= 0 or Hh <= 0: return
        w = min(W, Hh * self.ratio); h = w / self.ratio
        self.pv.size = (w, h); self.pv.pos = (self.pvbox.x + (W - w) / 2, self.pvbox.y + (Hh - h) / 2)
    def touch(self):
        if self._ev: self._ev.cancel()
        self._ev = Clock.schedule_once(lambda dt: self.refresh(), 0.35)
    def refresh(self):
        self._sched_rec()
        self.fit(); self.pc.rgba = H(self.bg)
        v = self.visual; note = ""
        if v and v.get("kind") == "image" and v.get("src") == "local" and v.get("path") and os.path.isfile(v["path"]):
            self.pimg.source = self.app.thumb_path(v["path"]); self.pimg.opacity = 1
            z = max(0.2, min(8.0, float(v.get("zoom", 1.0) or 1.0))); self.pimg.size_hint = (z, z); self.pimg.pos_hint = {"center_x": .5, "center_y": .5}
            try: self.pimg.fit_mode = v.get("fit") if v.get("fit") in FIT_MODES.values() else "contain"
            except Exception: pass
        else:
            self.pimg.source = ""; self.pimg.opacity = 0
            if v: note = "%s: %s" % (KINDS.get(v.get("kind"), ""), str(v.get("name", ""))[:24])
        if self.audio: note = (note + "  |  " if note else "") + "صوت: " + str(self.audio.get("name", ""))[:24]
        self.pnote.text = T(note)
        self.lv.set_layers(S.normalize_scene({"layers": self.layers})["layers"])

    # ---- bottom bar
    def build_bar(self):
        self.bar.clear_widgets()
        cells = WM.visible(self.cfg); cols, rows = WM.layout(len(cells))
        self.bar.cols = cols; self.bar.height = dp(54) * rows + dp(4) * (rows - 1)
        order = []                                   # right-to-left: cell 1 sits at the right edge
        for r in range(rows):
            chunk = list(range(r * cols, min(len(cells), (r + 1) * cols)))
            order += [None] * (cols - len(chunk)) + chunk[::-1]
        for i in order:
            if i is None: self.bar.add_widget(Widget()); continue
            c = cells[i]; kind = c["type"].split(":", 1)[0]
            col = TH.ACCENT_DEEP if i == self.open_i else (BLUE if kind in ("group", "setting") else (RED if c["type"] == "action:clear" else (GREEN if c["type"] == "action:send" else GREY)))
            btn = B(c["name"], lambda i=i: self.tap(i), col, 54)
            btn.font_size = "13sp"; btn.halign = "center"; btn.valign = "middle"
            btn.bind(size=lambda inst, v: setattr(inst, "text_size", (v[0] - dp(6), v[1])))
            self.bar.add_widget(btn)
    def tap(self, i):
        c = WM.visible(self.cfg)[i]; t = c["type"]; kind, key = t.split(":", 1)
        if kind in ("group", "setting"):
            if self.open_i == i: return self.close_panel()
            self.open_panel(i)
        elif kind == "action": self.close_panel(); self.run_action(key)
        elif kind == "screen": self.close_panel(); self.app.go(key)
    def persist(self):
        self.app.store.d["settings"]["ws"] = copy.deepcopy(self.cfg); self.app.store.save()

    # ---- panel
    def open_panel(self, i):
        self.open_i = i; c = WM.visible(self.cfg)[i]; items = WM.panel_items(c["type"])
        self.ptitle.text = T(c["name"]); self.pg.clear_widgets(); self.drag_target = None
        for k in items:
            if len(items) > 1: self.pg.add_widget(L(WM.SETTINGS[k], 26, color=TH.ACCENT_SOFT_RGBA, font_size="14sp"))
            fn = getattr(self, "s_" + k.replace(".", "_"), None)
            try:
                if fn is None: raise ValueError("no builder " + k)
                fn(self.pg)
            except Exception as e:
                self.pg.add_widget(L("تعذر عرض هذا الإعداد: %s" % e, 40))
        self.pv.on_drag = self.drag_to if self.drag_target else None
        self.panel.height = max(dp(220), min(dp(400), Window.height * 0.46)); self.panel.opacity = 1
        self.build_bar(); Clock.schedule_once(lambda dt: self.fit(), 0.05)
    def reopen(self):
        if self.open_i is not None and self.open_i < len(WM.visible(self.cfg)): self.open_panel(self.open_i)
    def close_panel(self):
        self.open_i = None; self.drag_target = None; self.pv.on_drag = None
        self.panel.height = 0; self.panel.opacity = 0; self.pg.clear_widgets(); self.build_bar()
        Clock.schedule_once(lambda dt: self.fit(), 0.05)

    # ---- drag a layer inside the preview
    def drag_to(self, fx, fy):
        lid = self.drag_target; l = S.find(self.layers, lid) if lid else None
        if l is None: return
        l["x"] = max(-0.5, min(1.0, fx - l["w"] / 2)); l["y"] = max(-0.5, min(1.0, fy - l["h"] / 2))
        rt = self.lv.rt.get(lid)                      # move the live box directly: no rebuild, no animation restart
        if rt is not None:
            rt.d["x"], rt.d["y"] = l["x"], l["y"]; rt.box.pos_hint = {"x": l["x"], "y": l["y"]}
    def drop(self): self.reopen()                     # refresh the sliders to the new position
    def _drag_note(self, box, lid):
        if lid and S.find(self.layers, lid):
            self.drag_target = lid; box.add_widget(L("اسحب بإصبعك داخل المعاينة لتحريك العنصر", 30, font_size="13sp"))

    # ---- setting widgets (all take the container; text.* edit the main layer, extra.* the selected extra layer)
    def _row(self, box, label, widget, h=44):
        row = BoxLayout(size_hint_y=None, height=dp(h), spacing=dp(4))
        row.add_widget(L(label, size_hint_x=.32, halign="right")); row.add_widget(widget); box.add_widget(row)
    NOTE_PCT = "الأرقام نسبة مئوية من الشاشة (100 = كامل الشاشة). اكتب أي رقم تريده، حتى أكبر من 100 أو سالباً."
    FRAC_KEYS = ("x", "y", "w", "h", "size", "opacity", "bg_opacity")
    def _pair(self, value, lo, hi, k, on_change):
        """Slider + number box, always in sync. The number box has no limits (the slider only shows its own range)."""
        sl = Slider(min=lo, max=hi, value=max(lo, min(hi, float(value))))
        num = NumInput(text=fmt_num(float(value) * k), size_hint_x=.34); busy = [False]
        def from_slider(i, v):
            if busy[0]: return
            busy[0] = True
            try: on_change(v); num.text = fmt_num(v * k)
            finally: busy[0] = False
        def from_num(i, t):
            if busy[0]: return
            try: v = float(t) / k
            except ValueError: return                  # "", "-", "." while typing
            busy[0] = True
            try: on_change(v); sl.value = max(lo, min(hi, v))
            finally: busy[0] = False
        sl.bind(value=from_slider); num.bind(text=from_num)
        row = BoxLayout(spacing=dp(3)); row.add_widget(sl); row.add_widget(num)
        return row, sl
    def _slider(self, box, lid, key, label, lo, hi):
        k = 100.0 if key in self.FRAC_KEYS else 1.0
        row, sl = self._pair(self.get(lid, key) or 0, lo, hi, k, lambda v: self.set(lid, key, v))
        self._row(box, label, row); return sl
    def _note(self, box): box.add_widget(L(self.NOTE_PCT, 44, font_size="13sp"))
    def _choice(self, box, lid, key, label, mapping):
        cur = self.get(lid, key); name = next((k for k, v in mapping.items() if v == cur), next(iter(mapping)))
        sp = SP(T(name), [T(k) for k in mapping])
        sp.bind(text=lambda i, v: self.set(lid, key, next((m for k, m in mapping.items() if T(k) == v), cur)))
        self._row(box, label, sp)
    def _color(self, box, lid, key, label):
        cur = self.get(lid, key) or "#000000"; b = RoundBtn(background_color=H(cur))
        def done(v): self.set(lid, key, v); b.background_color = H(v)
        b.bind(on_release=lambda *_: pick_color(label, self.get(lid, key) or "#000000", done)); self._row(box, label, b)
    def _entry(self, box, lid, key, label):
        ti = TI(self.get(lid, key) or "", ml=True, h=110); ti.bind(text=lambda i, t: self.set(lid, key, t)); self._row(box, label, ti, 110)
    def _need(self, box, lid):
        if lid and S.find(self.layers, lid): return True
        box.add_widget(L("أضف نصاً إضافياً أولاً من خانة «نص إضافي»", 40)); return False
    EMOJIS = ("😀", "😂", "😍", "🥰", "😎", "🤩", "😢", "😡", "👍", "👏", "🙏", "💪", "🔥", "✨", "⭐", "🎉", "🎁", "❤️", "💙", "💚",
              "💛", "🧡", "💜", "🖤", "💯", "✅", "❌", "⚠️", "📢", "📣", "🔔", "⏰", "💰", "🏆", "🚀", "🌹", "🌟", "☀️", "🌙", "🍔",
              "🍕", "☕", "🎶", "🇸🇦", "🇦🇪", "🇰🇼", "🇶🇦", "🇪🇬", "🇯🇴", "🇮🇶")
    def emoji_picker(self, lid):
        """Grid of emoji pictures (drawn by Android); a tap adds the emoji to the text of layer `lid`."""
        from layers_view import _text_renderer, cache_dir
        tr = _text_renderer()
        if not tr: return self.app.toast("الإيموجي متاح على الأندرويد فقط")
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8)); g = scroll_grid(box); p = [None]
        class EmojiBtn(ButtonBehavior, Image): pass
        def add(e):
            l = S.find(self.layers, lid)
            if l is None: return
            l["text"] = S.clean_text(l.get("text", "") + e); self.refresh(); self.reopen(); self.app.toast("أُضيف")
        row = None
        for i, e in enumerate(self.EMOJIS):
            if i % 6 == 0:
                row = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(2)); g.add_widget(row)
            path = os.path.join(cache_dir(), "em_%s.png" % "_".join("%x" % ord(c) for c in e))
            if not os.path.isfile(path): tr.render(e, 96, 96, 70.0, "#FFFFFF", "center", "", path)
            b = EmojiBtn(source=path, size_hint=(1, 1), nocache=True); b.bind(on_release=lambda i, e=e: add(e)); row.add_widget(b)
        box.add_widget(B("إغلاق", lambda: p[0].dismiss(), RED))
        p[0] = popup("اختر إيموجي", box, (0.96, 0.8))
    def _text_entry(self, box, lid):
        if self._need(box, lid):
            self._entry(box, lid, "text", "النص")
            box.add_widget(B("إضافة إيموجي", lambda: self.emoji_picker(lid), GREY, 40))
    def _text_color(self, box, lid):
        if self._need(box, lid): self._color(box, lid, "color", "لون النص")
    def _text_size(self, box, lid):
        if self._need(box, lid):
            self._note(box); self._slider(box, lid, "size", "حجم النص", .02, .6)
            self._choice(box, lid, "autofit", "ملاءمة النص للإطار", {"لا (الحجم كما اخترته)": False, "نعم (يصغّر ليدخل الإطار)": True})
            self._choice(box, lid, "autocolor", "تلوين تلقائي (قوس قزح)", {"لا": False, "نعم": True})
    def _text_pos(self, box, lid):
        if self._need(box, lid):
            self._drag_note(box, lid); self._note(box)
            for key, label, lo, hi in (("x", "الموضع أفقياً", 0, 1), ("y", "الموضع عمودياً", 0, 1), ("w", "العرض", .1, 1), ("h", "الارتفاع", .04, 1),
                                       ("opacity", "الشفافية", 0, 1), ("rotation", "التدوير", -180, 180)):
                self._slider(box, lid, key, label, lo, hi)
    def live(self, lid, action):
        self.lv.control(lid, action)
        if self.app.is_ready(): self.app.send("layer", {"id": lid, "action": action})
        else: self.app.toast("تم على المعاينة فقط (غير متصل)")

    # title: a centred text at the top of the screen
    def add_title(self):
        S.add_layer(self.layers, {"id": "title", "kind": "text", "name": "عنوان", "text": "العنوان", "x": .05, "y": .84, "w": .9, "h": .13,
                                  "size": .08, "align": "center", "anim_in": "fade"})
        self.sel = "title"; self.refresh(); self.reopen()
    def del_title(self):
        if S.remove_layer(self.layers, "title"): self.refresh(); self.reopen()
    def s_text_title(self, box):
        if S.find(self.layers, "title") is None:
            return box.add_widget(B("إضافة عنوان (أعلى الشاشة من الوسط)", self.add_title, GREEN))
        self._text_entry(box, "title"); self._text_color(box, "title"); self._text_size(box, "title"); self._timing(box, "title")
        box.add_widget(B("حذف العنوان", self.del_title, RED))
    STYLES = (("عاجل", {"color": "#FFFFFF", "bg": "#B71C1C", "bg_opacity": 1.0, "size": .09, "anim_in": "zoom_in"}),
              ("عرض ذهبي", {"color": "#1A1A1A", "bg": "#FDD835", "bg_opacity": 1.0, "size": .09, "anim_in": "bounce"}),
              ("أنيق", {"color": "#FFFFFF", "bg": "#000000", "bg_opacity": .55, "size": .08, "anim_in": "fade"}),
              ("هادئ", {"color": "#E0F2F1", "bg": "#004D40", "bg_opacity": .85, "size": .08, "anim_in": "slide_up"}),
              ("نيون", {"color": "#00E5FF", "bg": "#000000", "bg_opacity": .7, "size": .09, "anim_in": "zoom_out"}))
    def s_text_style(self, box):
        """One tap = colour + background + size + effect together, applied to the selected text (or the main text)."""
        box.add_widget(L("ستايلات جاهزة للنص المحدد:", 30, font_size="13sp"))
        tgt = self.sel if (self.sel and S.find(self.layers, self.sel) and S.find(self.layers, self.sel)["kind"] == "text") else "main"
        def apply(st):
            for k, v in st.items(): self.set(tgt, k, v)
            self.refresh(); self.reopen()
        for i in range(0, len(self.STYLES), 2):
            row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
            for n, st in self.STYLES[i:i + 2]: row.add_widget(B(n, lambda st=st: apply(st), BLUE, 44))
            box.add_widget(row)
    # text group
    def s_text_entry(self, box):
        self._text_entry(box, "main")
        box.add_widget(L("نصيحة: اكتب {time} داخل النص ليظهر الوقت الحي.", 28, font_size="12sp"))
    def s_text_color(self, box): self._text_color(box, "main")
    def s_text_bg(self, box): self._color(box, "main", "bg", "لون الخلفية"); self._slider(box, "main", "bg_opacity", "شفافية الخلفية", 0, 1)
    def s_text_size(self, box): self._text_size(box, "main")
    def s_text_align(self, box): self._choice(box, "main", "align", "المحاذاة", V8_ALIGN)
    def s_text_font(self, box):
        self._choice(box, "main", "font", "نوع الخط", V8_FONT)
        box.add_widget(B("+ تنزيل خط من Google Fonts", lambda: self.app.google_font_dialog(self.reopen), GREEN))
    def _timing(self, box, lid):
        """Appear / disappear: effect, speed, start timer and auto-hide timer."""
        self._choice(box, lid, "anim_in", "تأثير الظهور", V8_IN); self._slider(box, lid, "dur", "سرعة الظهور: المدة (ث)", .1, 10)
        self._slider(box, lid, "delay", "يظهر بعد (ث)", 0, 120)
        self._choice(box, lid, "anim_out", "تأثير الاختفاء", V8_OUT); self._slider(box, lid, "dur_out", "سرعة الاختفاء: المدة (ث)", 0, 10)
        self._slider(box, lid, "hold", "يختفي بعد (ث، 0=لا)", 0, 120)
        box.add_widget(B("معاينة الحركة", lambda: self.lv.control(lid, "restart"), GREY, 40))
    def s_text_anim(self, box): self._timing(box, "main")
    def s_extra_anim(self, box):
        if self._need(box, self.sel): self._timing(box, self.sel)
    def s_text_pos(self, box): self._text_pos(box, "main")
    def s_text_live(self, box):
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for name, act in (("إخفاء", "hide"), ("إظهار", "show"), ("إعادة الحركة", "restart")):
            row.add_widget(B(name, lambda a=act: self.live("main", a), GREY, 44))
        box.add_widget(row)

    # extra text group
    def s_extra_manage(self, box):
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        row.add_widget(B("+ نص جديد", self.add_extra, GREEN, 44)); row.add_widget(B("حذف المحدد", self.del_extra, RED, 44)); box.add_widget(row)
        ex = self.extras()
        if not ex: return box.add_widget(L("لا توجد نصوص إضافية", 36))
        names = {"نص %d" % (n + 1): l["id"] for n, l in enumerate(ex)}
        cur = next((k for k, v in names.items() if v == self.sel), None) or next(iter(names)); self.sel = names[cur]
        sp = SP(T(cur), [T(k) for k in names])
        def chosen(i, v):
            self.sel = next((lid for k, lid in names.items() if T(k) == v), self.sel); self.reopen()
        sp.bind(text=chosen); self._row(box, "المحدد", sp)
    def add_extra(self):
        n = len(self.extras()) + 1
        l = S.add_layer(self.layers, {"kind": "text", "name": "نص %d" % n, "text": "نص إضافي %d" % n, "x": .1, "y": max(.05, .78 - .12 * n),
                                      "w": .8, "h": .12, "size": .06, "anim_in": "fade"})
        self.sel = l["id"]; self.refresh(); self.reopen()
    def del_extra(self):
        if self.sel and S.remove_layer(self.layers, self.sel): self.sel = None; self.refresh(); self.reopen()
    def s_extra_entry(self, box): self._text_entry(box, self.sel)
    def s_extra_color(self, box): self._text_color(box, self.sel)
    def s_extra_size(self, box): self._text_size(box, self.sel)
    def s_extra_pos(self, box): self._text_pos(box, self.sel)

    # media group
    def set_visual(self, item):
        self.visual = dict(item, loop=True, fit="contain") if item else None; self.refresh()
        self.app.toast("تم اختيار: %s" % item["name"] if item else "تمت إزالة الصورة/الفيديو")
    def set_audio(self, item):
        self.audio = dict(item, loop=True) if item else None; self.refresh(); self.app.toast("تم اختيار الصوت: %s" % item["name"])
    def media_cmd(self, action, value=0):
        self.app.send("media", {"action": action, "value": value})
    def s_media_video(self, box): box.add_widget(B("اختيار فيديو", lambda: self.app.choose_media("video", self.set_visual), BLUE))
    def _vbox(self, key, val):
        v = self.visual
        if not v: return
        for kk, d in (("x", 0.0), ("y", 0.0), ("w", 1.0), ("h", 1.0)): v.setdefault(kk, d)
        v[key] = val
    def s_media_box(self, box):
        v = self.visual
        if not v or v.get("kind") != "video": return box.add_widget(L("اختر فيديو أولاً من «اختيار فيديو»", 40))
        self._note(box)
        box.add_widget(L("بعد التغيير أرسل المشهد (الفيديو يُعاد تشغيله). الصور والنصوص تظهر فوق الفيديو.", 40, font_size="13sp"))
        for key, label, d in (("x", "الموضع أفقياً", 0.0), ("y", "الموضع عمودياً", 0.0), ("w", "العرض", 1.0), ("h", "الارتفاع", 1.0)):
            row, _sl = self._pair(v.get(key, d), -.5 if key in "xy" else .1, 1.5, 100.0, lambda val, key=key: self._vbox(key, val))
            self._row(box, label, row)
        def full():
            for kk in ("x", "y", "w", "h"): v.pop(kk, None)
            self.reopen()
        box.add_widget(B("ملء الشاشة (إلغاء الموضع)", full, GREY))
    def s_media_audio(self, box): box.add_widget(B("اختيار صوت", lambda: self.app.choose_media("audio", self.set_audio), BLUE))
    def s_media_control(self, box):
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
        for name, cb in (("تشغيل الآن", self.send_now), ("استئناف", lambda: self.media_cmd("resume")), ("إيقاف مؤقت", lambda: self.media_cmd("pause")),
                         ("من البداية", lambda: self.media_cmd("seek", 0))):
            row.add_widget(B(name, cb, GREEN if name == "تشغيل الآن" else GREY, 48))
        box.add_widget(row)
    def s_media_volume(self, box):
        sl = Slider(min=0, max=100, value=70, step=5)
        def ch(i, v):
            if self._vol: self._vol.cancel()
            self._vol = Clock.schedule_once(lambda dt: self.media_cmd("volume", int(v)), 0.5)
        sl.bind(value=ch); self._row(box, "مستوى الصوت", sl)
    def s_media_loop(self, box):
        m = self.visual or self.audio
        tb = ToggleButton(text=T("تكرار الفيديو والصوت"), state="down" if (m.get("loop", True) if m else True) else "normal",
                          size_hint_y=None, height=dp(44), **F)
        def ch(i, st):
            for x in (self.visual, self.audio):
                if x: x["loop"] = (st == "down")
        tb.bind(state=ch); box.add_widget(tb)
    def s_media_sender_list(self, box):
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
        row.add_widget(B("فيديوهات الجوال", lambda: self.app.library_chooser("video", self.set_visual), BLUE, 48))
        row.add_widget(B("أصوات الجوال", lambda: self.app.library_chooser("audio", self.set_audio), BLUE, 48)); box.add_widget(row)
    def s_media_receiver_list(self, box):
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
        row.add_widget(B("فيديوهات جهاز العرض", lambda: self.app.remote_gallery("video", self.set_visual), BLUE, 48))
        row.add_widget(B("أصوات جهاز العرض", lambda: self.app.remote_gallery("audio", self.set_audio), BLUE, 48)); box.add_widget(row)

    # image group (images are layers: any place, any size, own entrance effect)
    def add_image(self, item):
        if not item or item.get("kind") != "image": return
        n = len(self.imgs()) + 1
        l = S.add_layer(self.layers, {"kind": "image", "name": "صورة %d" % n, "src": item.get("src", "local"), "file": item.get("name", ""),
                                      "path": item.get("path", ""), "uri": item.get("uri", ""), "fit": "contain", "anim_in": "fade"})
        if not S.find(self.layers, l["id"]): return self.app.toast("وصلت إلى الحد الأقصى للطبقات")
        self.sel_img = l["id"]; self.refresh(); self.reopen(); self.app.toast("تم إدراج الصورة: %s" % item.get("name", ""))
        self.place_dialog(l["id"], new=True)
    def place_dialog(self, lid, new=False):
        """Asks where the picture should appear and shows that place before anything is sent."""
        l = S.find(self.layers, lid)
        if l is None: return
        m = 0.03
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8))
        mock = PlaceMock(lambda: (l["x"], l["y"], l["w"], l["h"]), self.ratio, size_hint_y=1); box.add_widget(mock)
        def put(ax, ay):                                          # ax: 0 left..2 right, ay: 0 top..2 bottom
            l["x"] = (m, (1 - l["w"]) / 2, 1 - l["w"] - m)[ax]; l["y"] = (1 - l["h"] - m, (1 - l["h"]) / 2, m)[ay]
            S.fit_layer(l); mock.redraw(); self.touch()
        def size(w):
            if w >= 1: l["w"], l["h"] = 1.0, 1.0
            else: l["w"], l["h"] = w, min(1.0, w * self.ratio)       # roughly square on screen
            S.fit_layer(l); mock.redraw(); self.touch()
        grid = GridLayout(cols=3, size_hint_y=None, height=dp(3 * 40 + 8), spacing=dp(3))
        names = ("أعلى اليسار", "أعلى", "أعلى اليمين", "يسار", "الوسط", "يمين", "أسفل اليسار", "أسفل", "أسفل اليمين")
        for i, n in enumerate(names): grid.add_widget(B(n, lambda i=i: put(i % 3, i // 3), GREY, 40))
        box.add_widget(grid)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        for n, w in (("صغيرة", 0.3), ("متوسطة", 0.5), ("كبيرة", 0.8), ("كامل الشاشة", 1.0)): row.add_widget(B(n, lambda w=w: size(w), BLUE, 44))
        box.add_widget(row)
        r = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8)); p = [None]
        def ok(): p[0].dismiss(); self.refresh(); self.reopen()
        def cancel():
            p[0].dismiss()
            if new: S.remove_layer(self.layers, lid); self.sel_img = None
            self.refresh(); self.reopen()
        r.add_widget(B("تم", ok, GREEN)); r.add_widget(B("إلغاء الصورة" if new else "إغلاق", cancel, RED)); box.add_widget(r)
        p[0] = popup("أين تريد ظهور الصورة؟", box, (0.96, 0.92))
    def s_image_place(self, box):
        lid = self._img(box)
        if lid: box.add_widget(B("تحديد المكان على خريطة الشاشة", lambda: self.place_dialog(lid), GREEN))
    def _img(self, box):
        """Selected image layer id, or None (with a hint shown)."""
        if self.sel_img and S.find(self.layers, self.sel_img): return self.sel_img
        self.sel_img = next((l["id"] for l in self.imgs()), None)
        if self.sel_img: return self.sel_img
        box.add_widget(L("أدرج صورة أولاً من «إدراج صورة»", 40)); return None
    def s_image_pick(self, box): box.add_widget(B("إدراج صورة", lambda: self.app.choose_media("image", self.add_image), BLUE))
    def s_image_manage(self, box):
        ims = self.imgs()
        if not ims: return box.add_widget(L("لا توجد صور مدرجة", 36))
        names = {"صورة %d" % (n + 1): l["id"] for n, l in enumerate(ims)}
        cur = next((k for k, v in names.items() if v == self.sel_img), None) or next(iter(names)); self.sel_img = names[cur]
        sp = SP(T(cur), [T(k) for k in names])
        def chosen(i, v):
            self.sel_img = next((lid for k, lid in names.items() if T(k) == v), self.sel_img); self.reopen()
        sp.bind(text=chosen); self._row(box, "المحددة", sp)
    def s_image_size(self, box):
        lid = self._img(box)
        if not lid: return
        self._note(box)
        w0, h0 = float(self.get(lid, "w") or .5), float(self.get(lid, "h") or .5)
        sw = self._slider(box, lid, "w", "العرض", .02, 1); sh = self._slider(box, lid, "h", "الارتفاع", .02, 1)
        def scale(v): sw.value = max(.02, min(1.0, w0 * v)); sh.value = max(.02, min(1.0, h0 * v))     # moves both sliders -> both sizes
        def scale_all(v):                                  # typed numbers may go beyond the slider range
            self.set(lid, "w", w0 * v); self.set(lid, "h", h0 * v)
        row, su = self._pair(1.0, .2, 2.5, 100.0, scale_all)
        self._row(box, "الحجم (تكبير/تصغير)", row)
    def s_image_pos(self, box):
        lid = self._img(box)
        if not lid: return
        self._drag_note(box, lid); self._note(box)
        self._slider(box, lid, "x", "الموضع أفقياً", -.5, 1); self._slider(box, lid, "y", "الموضع عمودياً", -.5, 1)
        def put(fx, fy):                               # fx, fy = where the image CENTER should be (0..1)
            self.set(lid, "x", fx - (self.get(lid, "w") or .5) / 2); self.set(lid, "y", fy - (self.get(lid, "h") or .5) / 2)
            self.refresh(); self.reopen()
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for name, fx, fy in (("أعلى يمين", .8, .8), ("أعلى يسار", .2, .8), ("وسط", .5, .5), ("أسفل يمين", .8, .2), ("أسفل يسار", .2, .2)):
            row.add_widget(B(name, lambda fx=fx, fy=fy: put(fx, fy), GREY, 44))
        box.add_widget(row)
    def s_image_anim(self, box):
        lid = self._img(box)
        if not lid: return
        self._choice(box, lid, "anim_in", "كيف تظهر", IMG_IN); self._slider(box, lid, "dur", "سرعة الظهور: المدة (ث)", .1, 10)
        self._slider(box, lid, "delay", "تظهر بعد (ث)", 0, 120)
        self._choice(box, lid, "anim_out", "كيف تختفي", V8_OUT); self._slider(box, lid, "dur_out", "سرعة الاختفاء: المدة (ث)", 0, 10)
        self._slider(box, lid, "hold", "تختفي بعد (ث، 0 = تبقى)", 0, 120)
        box.add_widget(B("معاينة الحركة", lambda: self.lv.control(lid, "restart"), GREY, 40))
    def s_image_fit(self, box):
        lid = self._img(box)
        if lid: self._choice(box, lid, "fit", "طريقة العرض", FIT_MODES)
    def s_image_style(self, box):
        lid = self._img(box)
        if lid: self._slider(box, lid, "opacity", "الشفافية", 0, 1); self._slider(box, lid, "rotation", "التدوير", -180, 180)
    def s_image_live(self, box):
        lid = self._img(box)
        if not lid: return
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for name, act in (("إخفاء", "hide"), ("إظهار", "show"), ("إعادة الحركة", "restart")):
            row.add_widget(B(name, lambda a=act: self.live(lid, a), GREY, 44))
        box.add_widget(row)
    def del_image(self):
        if self.sel_img and S.remove_layer(self.layers, self.sel_img): self.sel_img = None; self.refresh(); self.reopen()
        elif self.visual and self.visual.get("kind") == "image": self.set_visual(None)
    def s_image_remove(self, box): box.add_widget(B("حذف الصورة المحددة", self.del_image, RED))

    # project group
    def s_project_open(self, box):
        box.add_widget(B("اختيار مشهد محفوظ", self.pick_scene, BLUE))
    def pick_scene(self):
        b = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); p = popup("المشاهد المحفوظة", b, (0.94, 0.8)); g = scroll_grid(b)
        items = self.app.store.items("scenes", "")
        if not items: g.add_widget(L("لا توجد مشاهد محفوظة بعد", 40))
        for it in items:
            g.add_widget(B(it.get("name", "مشهد")[:34], lambda it=it: (p.dismiss(), self.load_scene(it["scene"])), BLUE, 48))
        b.add_widget(B("إغلاق", p.dismiss, GREY))
    def s_project_save(self, box): box.add_widget(B("حفظ المشهد الحالي", self.save_dialog, GREEN))
    def s_project_rbg(self, box):
        a = self.app
        box.add_widget(L("خلفية ثابتة لشاشة المستقبل: تبقى خلف كل ما ترسله حتى تغيّرها أو تزيلها.", 44, font_size="13sp"))
        box.add_widget(B("لون الخلفية", lambda: pick_color("لون خلفية المستقبل", "#000000", lambda c: a.set_receiver_bg({"kind": "color", "color": c})), BLUE))
        box.add_widget(B("صورة الخلفية", lambda: a.choose_media("image", a.set_receiver_bg_image), BLUE))
        box.add_widget(L("ملاءمة الصورة مع الشاشة (يقيس الجهاز شاشته تلقائياً):", 30, font_size="13sp"))
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        for n, f in (("تغطية الشاشة", "cover"), ("الصورة كاملة", "contain"), ("تمديد", "fill")):
            row.add_widget(B(n, lambda f=f, n=n: (a.store.d["settings"].__setitem__("bg_fit", f), a.set_receiver_bg({"kind": "fit", "fit": f}), a.toast(n)), BLUE, 44))
        box.add_widget(row)
        box.add_widget(B("إزالة الخلفية الثابتة", lambda: a.set_receiver_bg({"kind": "none"}), GREY))
    def s_project_new(self, box): box.add_widget(B("مشهد جديد", lambda: confirm("بدء مشهد جديد؟ ستفقد التعديلات غير المحفوظة.", lambda: (self.new_scene(), self.refresh(), self.reopen())), GREY))
    def s_project_templates(self, box): box.add_widget(B("القوالب الجاهزة", lambda: self.app.go("tplv8"), GREY))
    def s_project_projects(self, box): box.add_widget(B("المشاريع", lambda: self.app.go("projects"), GREY))
    def save_dialog(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); ti = TI("مشهد " + time.strftime("%H:%M")); box.add_widget(ti)
        p = popup("اسم المشهد", box, (0.9, 0.4)); row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        def save():
            p.dismiss(); self.app.store.put("scenes", {"name": ti.text.strip() or "مشهد", "scene": self.payload()}); self.app.toast("تم حفظ المشهد")
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("حفظ", save, GREEN)); box.add_widget(row)

    # more group
    def s_more_content(self, box): box.add_widget(B("فتح مدير المحتوى المتقدم", lambda: self.app.go("content"), BLUE))
    def s_more_texts(self, box): box.add_widget(B("فتح إدارة النصوص", lambda: self.app.go("text_manager"), BLUE))
    def s_more_design(self, box): box.add_widget(B("فتح استديو التصميم", lambda: self.app.go("design_hub"), BLUE))
    def s_more_emergency(self, box): box.add_widget(B("فتح وضع الطوارئ", lambda: self.app.go("emergency"), RED))
    def s_more_split(self, box):
        box.add_widget(B("تقسيم الشاشة (محتوى مستقل لكل منطقة)", lambda: self.app.go("zones"), GREEN))
    def s_more_customize(self, box): box.add_widget(B("تخصيص الخانات (العدد والأسماء والمحتوى)", self.customize, BLUE))
    def s_more_all(self, box): box.add_widget(B("كل الميزات (القائمة الكاملة)", lambda: self.app.go("all"), GREY))

    # ---- actions
    def send_now(self): self.app.send_scene(self.payload(), after=self.after_send)
    def after_send(self):
        """After a send the typed texts are removed from the Sender so the next text starts empty (image/video choice stays)."""
        if not self.app.store.d["settings"].get("clear_after_send", False): return
        m = S.find(self.layers, "main")
        if m is not None: m["text"] = ""
        t = S.find(self.layers, "title")
        if t is not None: t["text"] = ""
        for l in list(self.extras()): S.remove_layer(self.layers, l["id"])
        self.sel = None; self.refresh(); self.reopen()
    def pinch(self, phase, s):
        """Two fingers on the preview: zoom the selected picture (or, with no inserted picture, the background picture)."""
        l = S.find(self.layers, self.sel_img) if self.sel_img else None
        v = self.visual if (self.visual and self.visual.get("kind") == "image") else None
        if phase == "start":
            self._pz = ("layer", l["id"], l["x"], l["y"], l["w"], l["h"]) if l is not None else (("visual", float(v.get("zoom", 1.0))) if v else None)
        elif phase == "move" and self._pz:
            if self._pz[0] == "layer":
                _, lid, x, y, w, h = self._pz; ly = S.find(self.layers, lid)
                if ly is None: return
                nw, nh = max(0.03, w * s), max(0.03, h * s)
                ly["w"], ly["h"] = nw, nh; ly["x"], ly["y"] = x + w / 2 - nw / 2, y + h / 2 - nh / 2
                if self.clamp(): S.fit_layer(ly)
            else: self.visual["zoom"] = max(0.2, min(8.0, self._pz[1] * s))
            self.refresh()
        elif phase == "end" and self._pz: self._pz = None; self.refresh(); self.reopen()
    def preview(self):
        """Shows the result as it will look (video: a placeholder) with Send / Back."""
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        holder = FloatLayout(); stage = FloatLayout(size_hint=(None, None)); holder.add_widget(stage)
        with stage.canvas.before:
            Color(*H(self.bg)); pr = Rectangle()
        stage.bind(pos=lambda i, v: setattr(pr, "pos", v), size=lambda i, v: setattr(pr, "size", v))
        def fit(*a):
            W, Hh = holder.size; w = max(1.0, min(W, Hh * self.ratio)); stage.size = (w, w / self.ratio)
            stage.pos = (holder.x + (W - w) / 2, holder.y + (Hh - w / self.ratio) / 2)
        holder.bind(pos=fit, size=fit)
        v = self.visual
        if v and v.get("kind") == "image" and v.get("src") == "local" and os.path.isfile(v.get("path", "")):
            z = max(0.2, min(8.0, float(v.get("zoom", 1.0) or 1.0)))
            im = Image(source=self.app.thumb_path(v["path"]), size_hint=(z, z), pos_hint={"center_x": .5, "center_y": .5}, allow_stretch=True, keep_ratio=True)
            try: im.fit_mode = v.get("fit") if v.get("fit") in FIT_MODES.values() else "contain"
            except Exception: pass
            stage.add_widget(im)
        elif v:
            stage.add_widget(L("%s: %s" % (KINDS.get(v.get("kind"), ""), str(v.get("name", ""))[:30]), 30, font_size="13sp", pos_hint={"x": 0, "y": 0}))
        lv = LayersView(font=APP_FONT, fonts=BUNDLED, resolver=lambda d: self.app.thumb_path(d.get("path")) if d.get("path") else None, size_hint=(1, 1))
        stage.add_widget(lv)
        layers = copy.deepcopy(self.layers)
        if self.clamp():
            for l in layers: S.fit_layer(l)
        lv.set_layers(S.normalize_scene({"layers": layers})["layers"])
        box.add_widget(holder)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8)); p = [None]
        def go(): p[0].dismiss(); self.send_now()
        row.add_widget(B("إرسال الآن", go, GREEN)); row.add_widget(B("رجوع", lambda: p[0].dismiss(), GREY)); box.add_widget(row)
        p[0] = popup("معاينة النتيجة", box, (0.97, 0.92))
        Clock.schedule_once(fit, 0.1)
    def clear_all_text(self):
        """Button: empties every text of the editor (main text, title and the extra texts)."""
        def go():
            for lid in ("main", "title"):
                t = S.find(self.layers, lid)
                if t is not None: t["text"] = ""
            for l in list(self.extras()): S.remove_layer(self.layers, l["id"])
            self.sel = None; self.refresh(); self.reopen(); self.app.toast("تم مسح كل النص")
        confirm("مسح كل النص من المرسل؟", go)
    def s_text_clear(self, box): box.add_widget(B("مسح كل النص", self.clear_all_text, RED))
    def send_layers_only(self):
        """Update only the texts/images/boxes on the Receiver (a playing video is not restarted)."""
        a = self.app
        if not a.is_ready(): return a.toast("غير متصل بجهاز العرض")
        a.toast("جاري التجهيز...")
        a.resolve_scenes([self.payload()], lambda r: (a.send("layers", {"layers": r[0].get("layers", []), "fonts": r[0].get("fonts", {})}), self.after_send()), a.toast)
    def s_text_sendonly(self, box):
        box.add_widget(B("إرسال النصوص والصور فقط (دون إعادة الفيديو)", self.send_layers_only, GREEN))
    def run_action(self, key):
        a = self.app
        if key == "send": self.send_now()
        elif key == "send_layers": self.send_layers_only()
        elif key == "clear_text": self.clear_all_text()
        elif key == "hide": a.send("hide", {})
        elif key == "restore": a.send("restore", {})
        elif key == "clear": confirm("مسح الشاشة؟", lambda: a.send("clear", {}))
        elif key == "media_pause": self.media_cmd("pause")
        elif key == "media_resume": self.media_cmd("resume")
        elif key == "media_restart": self.media_cmd("seek", 0)
        elif key == "replay":
            for lid in list(self.lv.rt): self.lv.control(lid, "restart")

    # ---- customize cells
    def customize(self):
        self.close_panel()
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); p = popup("تخصيص الخانات", box, (0.97, 0.92))
        cnt = L("", 36); row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        row.add_widget(B("−", lambda: count(-1), GREY, 44, 0.2)); row.add_widget(cnt); row.add_widget(B("+", lambda: count(1), GREY, 44, 0.2))
        box.add_widget(row)
        lst = scroll_grid(box)
        def redraw():
            cnt.text = T("عدد الخانات: %d" % self.cfg["n"]); lst.clear_widgets()
            for i, c in enumerate(WM.visible(self.cfg)):
                r = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
                r.add_widget(B("▲", lambda i=i: change(lambda: WM.move_cell(self.cfg, i, -1)), GREY, 44, 0.12))
                r.add_widget(B("▼", lambda i=i: change(lambda: WM.move_cell(self.cfg, i, 1)), GREY, 44, 0.12))
                ti = TI(c["name"], h=44); ti.bind(text=lambda inst, t, i=i: (WM.rename_cell(self.cfg, i, t), self.persist()))
                r.add_widget(ti)
                r.add_widget(B(WM.type_label(c["type"], self.screens)[:14] or "نوع", lambda i=i: choose_type(i), BLUE, 44, 0.42))
                lst.add_widget(r)
            self.build_bar()
        def change(fn): fn(); self.persist(); redraw()
        def count(d): change(lambda: WM.set_count(self.cfg, self.cfg["n"] + d))
        def choose_type(i):
            b = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); q = popup("اختر محتوى الخانة %d" % (i + 1), b, (0.94, 0.85)); g = scroll_grid(b)
            def add(title, pairs):
                g.add_widget(L(title, 30, color=(0.6, 0.8, 1, 1)))
                for t, label in pairs:
                    g.add_widget(B(label, lambda t=t: (q.dismiss(), change(lambda: WM.set_cell(self.cfg, i, t, screens=self.screens))), BLUE, 44))
            add("لوحات إعدادات", [("group:" + k, v[0]) for k, v in WM.GROUPS.items()])
            add("إعداد واحد في خانة", [("setting:" + k, v) for k, v in WM.SETTINGS.items()])
            add("أوامر سريعة", [("action:" + k, v) for k, v in WM.ACTIONS.items()])
            add("شاشات التطبيق", [("screen:" + k, v) for k, v in self.screens.items()])
            b.add_widget(B("إلغاء", q.dismiss, GREY))
        box.add_widget(B("تم", p.dismiss, GREEN))
        redraw()

# ---------- Split screen studio: independent zones, each with its own content ----------
def TL(text):
    """Arabic shaping line by line (a multi-line string must not be reordered as one paragraph)."""
    return "\n".join(T(x) for x in str(text).split("\n"))

ZONE_COLORS = {"empty": "#37474F", "image": "#1B5E20", "video": "#0D47A1", "text": "#4A148C", "slideshow": "#E65100", "ticker": "#00695C"}
ZONE_FIT = {"احتواء": "contain", "تغطية": "cover", "تمديد": "fill", "تصغير فقط": "scale-down"}
ZONE_ALIGN = {"يمين": "right", "وسط": "center", "يسار": "left"}
ZONE_TRANS = {"بدون": "none", "تلاشي": "fade", "انزلاق لليسار": "slide_left", "انزلاق لليمين": "slide_right"}
ZONE_TDIR = {"من اليمين لليسار": "r2l", "من اليسار لليمين": "l2r"}
ZONE_GRID = {"1": 1, "2": 2, "3": 3}
CONTENT_KEYS = ZN.CONTENT_KEYS

class ZoneTile(FloatLayout):
    """One zone in the preview. Tap = select it."""
    def __init__(self, z, selected, on_tap, thumbfn=None, **kw):
        super().__init__(size_hint=(z["w"], z["h"]), pos_hint={"x": z["x"], "y": z["y"]}, **kw)
        self.zid = z["id"]; self.on_tap = on_tap
        with self.canvas.before:
            Color(*H(ZONE_COLORS[z["kind"]])); self._r = Rectangle(pos=self.pos, size=self.size)
        with self.canvas.after:
            Color(*(H("#FFEB3B") if selected else H("#90A4AE"))); self._l = Line(rectangle=(0, 0, 1, 1), width=dp(3) if selected else dp(1))
        self.bind(pos=self._u, size=self._u)
        thumb = z.get("path") if z["kind"] == "image" and z.get("src") == "local" else None
        if z["kind"] == "slideshow":
            thumb = next((i["path"] for i in z["items"] if i.get("src") == "local" and i.get("path")), None)
        if thumb and os.path.isfile(thumb):
            self.add_widget(Image(source=(thumbfn(thumb) if thumbfn else thumb), size_hint=(1, 1)))
        lbl = Label(text=TL("%s\n%s" % (ZN.zone_label(z), ZN.summary(z))), color=(1, 1, 1, 1), font_size="12sp",
                    halign="center", valign="middle", size_hint=(1, 1), **F)
        lbl.bind(size=lambda i, v: setattr(i, "text_size", (v[0] * 0.9, v[1])))
        self.add_widget(lbl)
    def _u(self, *a):
        self._r.pos, self._r.size = self.pos, self.size
        self._l.rectangle = (self.x, self.y, self.width, self.height)
    def on_touch_down(self, t):
        if self.collide_point(*t.pos):
            self.on_tap(self.zid); return True
        return super().on_touch_down(t)


class ZoneStudio(Page):
    """Pick a layout (full / 2 columns / 2 rows / 3 columns / main+sidebar / 4 zones / custom grid), resize it, give every
    zone its own image, video, text, slideshow or news ticker, and control each zone separately from the Sender."""
    def __init__(self, app):
        super().__init__(app, "zones", "تقسيم الشاشة")
        st = app.store.d["settings"].get("zones") or {}
        ids = ZN.template_ids()
        self.tid = st.get("tid") if st.get("tid") in ids else "split-vertical"
        self.cols = int(ZN._num(st.get("cols"), 1, 3, 3)); self.rows = int(ZN._num(st.get("rows"), 1, 3, 2))
        self.ratios = ZN.clamp_ratios(self.tid, st.get("ratios") if isinstance(st.get("ratios"), dict) else ZN.default_ratios(self.tid))
        base = ZN.layout_zones(self.tid, self.ratios, self.cols, self.rows); zs = ZN.normalize_zones(st.get("zones"))
        self.zones = ZN.regeometry(zs, base) if {z["id"] for z in zs} == {z["id"] for z in base} else base
        self.sel = self.zones[0]["id"]; self.portrait = bool(st.get("portrait", True)); self._vol = None; self.sent_sig = None
        sv = ScrollView(); self.col = GridLayout(cols=1, size_hint_y=None, spacing=dp(6), padding=dp(2))
        self.col.bind(minimum_height=self.col.setter("height")); sv.add_widget(self.col); self.body.add_widget(sv)
        self.tbox = GridLayout(cols=3, size_hint_y=None, spacing=dp(4)); self.col.add_widget(self.tbox)
        self.lbox = GridLayout(cols=1, size_hint_y=None, spacing=dp(4)); self.lbox.bind(minimum_height=self.lbox.setter("height")); self.col.add_widget(self.lbox)
        self.pvbox = FloatLayout(size_hint_y=None, height=dp(270)); self.col.add_widget(self.pvbox)
        self.pv = FloatLayout(size_hint=(None, None))
        with self.pv.canvas.before:
            Color(0, 0, 0, 1); self._pr = Rectangle()
        self.pv.bind(pos=lambda i, v: setattr(self._pr, "pos", v), size=lambda i, v: setattr(self._pr, "size", v))
        self.pvbox.add_widget(self.pv); self.pvbox.bind(pos=self.fit, size=self.fit)
        self.ebox = GridLayout(cols=1, size_hint_y=None, spacing=dp(6)); self.ebox.bind(minimum_height=self.ebox.setter("height"))
        self.col.add_widget(self.ebox)
        act = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(4))
        act.add_widget(B("إرسال التقسيم كاملاً", self.send_all, GREEN, 50)); act.add_widget(B("تحديث المنطقة المحددة فقط", self.send_zone, BLUE, 50))
        self.body.add_widget(act)
        act2 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
        act2.add_widget(B("حفظ التقسيم", self.save_dialog, GREY, 44)); act2.add_widget(B("فتح تقسيم محفوظ", self.open_dialog, GREY, 44))
        self.body.add_widget(act2)
        self.redraw()

    # ---- state
    def zone(self): return ZN.find(self.zones, self.sel)
    def layout(self): return {"ratios": self.ratios, "cols": self.cols, "rows": self.rows}
    def persist(self):
        self.app.store.d["settings"]["zones"] = {"tid": self.tid, "zones": copy.deepcopy(self.zones), "portrait": self.portrait,
                                                 "ratios": self.ratios, "cols": self.cols, "rows": self.rows}
        self.app.store.save()
    def payload(self): return ZN.zone_scene(self.tid, self.zones, "#000000", self.layout())
    def upd(self, redraw=False, **kw):
        z = self.zone()
        if z is None: return
        self.zones = ZN.set_content(self.zones, self.sel, **{**{k: z[k] for k in CONTENT_KEYS}, **kw})
        self.persist(); self.draw_preview()
        if redraw: self.draw_editor()
    def select(self, zid):
        self.sel = zid; self.draw_preview(); self.draw_editor()
    def set_template(self, tid):
        if tid == self.tid: return
        self.tid = tid; self.ratios = ZN.default_ratios(tid)
        new = ZN.layout_zones(tid, self.ratios, self.cols, self.rows)
        self.zones = ZN.regeometry(self.zones, new, by="index")     # contents keep their order in the new layout
        self.sel = self.zones[0]["id"]; self.persist(); self.redraw()
    def resize(self, **kw):
        """Change the layout parameters (ratios / grid size) keeping every zone's content."""
        if "cols" in kw: self.cols = kw["cols"]
        if "rows" in kw: self.rows = kw["rows"]
        if any(k in kw for k in ("a", "b")): self.ratios = ZN.clamp_ratios(self.tid, {**self.ratios, **{k: v for k, v in kw.items() if k in ("a", "b")}})
        new = ZN.layout_zones(self.tid, self.ratios, self.cols, self.rows)
        self.zones = ZN.regeometry(self.zones, new, by="id")
        if self.sel not in {z["id"] for z in self.zones}: self.sel = self.zones[0]["id"]
        self.persist(); self.draw_preview()
        if "cols" in kw or "rows" in kw: self.draw_editor()
    def set_media(self, kind, item):
        mute = False
        if kind == "video":                                           # only one video should make sound
            mute = any(z["kind"] == "video" and not z["mute"] and z["id"] != self.sel for z in self.zones)
        self.upd(redraw=True, kind=kind, src=item.get("src", ""), name=item.get("name", ""), path=item.get("path", ""),
                 uri=item.get("uri", ""), loop=True, mute=mute, volume=100)
        self.app.toast("تم اختيار: %s" % item.get("name", ""))
    def pick(self, kind): self.app.choose_media(kind, lambda it: self.set_media(kind, it))
    def make_text(self):
        z = self.zone(); self.upd(redraw=True, kind="text", src="", name="", path="", uri="", text=z["text"] or "اكتب النص هنا")
    def make_ticker(self):
        z = self.zone()
        self.upd(redraw=True, kind="ticker", src="", name="", path="", uri="", text=z["text"] or "أخبار عاجلة: اكتب الخبر هنا",
                 size=0.3 if z["kind"] != "ticker" else z["size"])
    def add_slide(self, item):
        z = self.zone()
        if len(z["items"]) >= ZN.MAX_SLIDES: return self.app.toast("وصلت إلى الحد الأقصى للصور (%d)" % ZN.MAX_SLIDES)
        it = {"src": item.get("src", ""), "name": item.get("name", ""), "path": item.get("path", ""), "uri": item.get("uri", ""), "kind": "image"}
        self.upd(redraw=True, kind="slideshow", src="", name="", path="", uri="", items=z["items"] + [it])
        self.app.toast("تمت إضافة: %s" % item.get("name", ""))
    def del_slide(self, i):
        z = self.zone(); items = [x for n, x in enumerate(z["items"]) if n != i]
        self.upd(redraw=True, items=items, kind="slideshow" if items else "empty")
    def clear(self): self.upd(redraw=True, kind="empty", src="", name="", path="", uri="", text="", items=[])

    # ---- live control of a video zone
    def ctl(self, action, value=0):
        z = self.zone()
        if z and z["kind"] == "video": self.app.send("zone_ctl", {"zone": z["id"], "action": action, "value": int(value)})
    def set_mute(self, on):
        self.upd(mute=on); self.ctl("mute" if on else "unmute")
    def set_volume(self, v):
        self.upd(volume=int(v), mute=False)
        if self._vol: self._vol.cancel()
        self._vol = Clock.schedule_once(lambda dt: self.ctl("volume", v), 0.5)

    # ---- drawing
    def refresh(self): self.redraw()
    def redraw(self): self.draw_templates(); self.draw_layout(); self.draw_preview(); self.draw_editor()
    def draw_templates(self):
        self.tbox.clear_widgets()
        names = {t["id"]: t["name"] for t in ZN.TPL.load_templates()}; names[ZN.CUSTOM] = "شبكة مخصصة"
        ids = ZN.template_ids(); rows = (len(ids) + 2) // 3
        self.tbox.height = dp(46) * rows + dp(4) * (rows - 1)
        for tid in ids:
            b = B(names[tid], lambda tid=tid: self.set_template(tid), GREEN if tid == self.tid else GREY, 46)
            b.font_size = "13sp"; b.halign = "center"; b.valign = "middle"
            b.bind(size=lambda i, v: setattr(i, "text_size", (v[0] - dp(6), v[1]))); self.tbox.add_widget(b)
    def draw_layout(self):
        """Resizing controls: sliders for the layout's ratios, or columns/rows for the custom grid."""
        self.lbox.clear_widgets()
        if self.tid == ZN.CUSTOM:
            for label, key, cur in (("عدد الأعمدة", "cols", self.cols), ("عدد الصفوف", "rows", self.rows)):
                sp = SP(T(str(cur)), [T(k) for k in ZONE_GRID])
                sp.bind(text=lambda i, v, key=key: self.resize(**{key: ZN._num(v, 1, 3, 2) and int(ZN._num(v, 1, 3, 2))}))
                self.lbox.add_widget(self._row(label, sp))
            return
        for key, label, lo, hi, d in ZN.params_for(self.tid):
            sl = Slider(min=lo, max=hi, value=float(self.ratios.get(key, d)))
            sl.bind(value=lambda i, v, key=key: self.resize(**{key: v})); self.lbox.add_widget(self._row(label, sl))
        if self.lbox.children: self.lbox.add_widget(L("بعد تغيير المقاسات يُرسَل التقسيم كاملاً مرة أخرى", 26, font_size="12sp"))
    def fit(self, *a):
        W, Hh = self.pvbox.size
        if W <= 0 or Hh <= 0: return
        ratio = 9 / 16 if self.portrait else 16 / 9
        w = min(W, Hh * ratio); h = w / ratio
        self.pv.size = (w, h); self.pv.pos = (self.pvbox.x + (W - w) / 2, self.pvbox.y + (Hh - h) / 2)
    def draw_preview(self):
        self.pv.clear_widgets()
        for z in self.zones: self.pv.add_widget(ZoneTile(z, z["id"] == self.sel, self.select, thumbfn=self.app.thumb_path))
        self.fit()
    def flip(self): self.portrait = not self.portrait; self.persist(); self.fit()
    def draw_editor(self):
        e = self.ebox; e.clear_widgets(); z = self.zone()
        if z is None: return
        e.add_widget(L("المنطقة المحددة: %s" % ZN.zone_label(z), 34, font_size="17sp", color=(1, 0.92, 0.23, 1)))
        for names in ((("صورة", lambda: self.pick("image"), BLUE), ("فيديو", lambda: self.pick("video"), BLUE), ("نص", self.make_text, BLUE)),
                      (("عرض صور", lambda: self.app.choose_media("image", self.add_slide), BLUE), ("شريط أخبار", self.make_ticker, BLUE),
                       ("تفريغ", self.clear, RED))):
            row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(3))
            for name, cb, col in names: row.add_widget(B(name, cb, col, 48))
            e.add_widget(row)
        k = z["kind"]
        if k == "image":
            e.add_widget(self._row("طريقة العرض", self._spinner(z, "fit", ZONE_FIT, "contain")))
        elif k == "video":
            self._video_editor(e, z)
        elif k == "text":
            self._text_editor(e, z)
        elif k == "ticker":
            self._ticker_editor(e, z)
        elif k == "slideshow":
            self._slides_editor(e, z)
        else:
            e.add_widget(L("المنطقة فارغة. اختر صورة أو فيديو أو نصاً أو عرض صور أو شريط أخبار.", 40))
        e.add_widget(B("شكل المعاينة: " + ("رأسي" if self.portrait else "أفقي") + " (اضغط للتبديل)", self.flip, GREY, 40))
    def _video_editor(self, e, z):
        tl = ToggleButton(text=T("تكرار الفيديو"), state="down" if z["loop"] else "normal", size_hint_y=None, height=dp(44), **F)
        tm = ToggleButton(text=T("كتم الصوت"), state="down" if z["mute"] else "normal", size_hint_y=None, height=dp(44), **F)
        tl.bind(state=lambda i, s: self.upd(loop=(s == "down"))); tm.bind(state=lambda i, s: self.set_mute(s == "down"))
        r2 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3)); r2.add_widget(tl); r2.add_widget(tm); e.add_widget(r2)
        sl = Slider(min=0, max=100, value=float(z["volume"]), step=5); sl.bind(value=lambda i, v: self.set_volume(v)); e.add_widget(self._row("مستوى الصوت", sl))
        r3 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(3))
        for name, act in (("إيقاف مؤقت", "pause"), ("استئناف", "resume"), ("من البداية", "restart")):
            r3.add_widget(B(name, lambda a=act: self.ctl(a), GREY, 44))
        e.add_widget(r3); e.add_widget(L("أزرار الإيقاف والاستئناف تعمل فوراً على جهاز العرض دون إرسال جديد", 26, font_size="12sp"))
    def _text_editor(self, e, z):
        ti = TI(z["text"], "نص المنطقة", ml=True, h=100); ti.bind(text=lambda i, t: self.upd(text=t)); e.add_widget(ti)
        e.add_widget(self._color_row("لون النص", "color")); e.add_widget(self._color_row("لون الخلفية", "bg"))
        sl = Slider(min=.04, max=.4, value=float(z["size"])); sl.bind(value=lambda i, v: self.upd(size=v)); e.add_widget(self._row("حجم الخط", sl))
        e.add_widget(self._row("المحاذاة", self._spinner(z, "align", ZONE_ALIGN, "center")))
    def _ticker_editor(self, e, z):
        ti = TI(z["text"], "نص الشريط (كل سطر خبر)", ml=True, h=100); ti.bind(text=lambda i, t: self.upd(text=t)); e.add_widget(ti)
        e.add_widget(self._color_row("لون النص", "color")); e.add_widget(self._color_row("لون الخلفية", "bg"))
        sz = Slider(min=.05, max=.5, value=float(z["size"])); sz.bind(value=lambda i, v: self.upd(size=v)); e.add_widget(self._row("حجم الخط", sz))
        sp = Slider(min=1, max=10, value=float(z["speed"]), step=1); sp.bind(value=lambda i, v: self.upd(speed=int(v))); e.add_widget(self._row("السرعة", sp))
        e.add_widget(self._row("الاتجاه", self._spinner(z, "tdir", ZONE_TDIR, "r2l")))
    def _slides_editor(self, e, z):
        e.add_widget(L("الصور (%d): تتبدل تلقائياً بالترتيب" % len(z["items"]), 30))
        for n, it in enumerate(z["items"]):
            r = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(3))
            r.add_widget(B("×", lambda n=n: self.del_slide(n), RED, 40, 0.15)); r.add_widget(L("%d. %s" % (n + 1, it["name"][:30]), halign="right")); e.add_widget(r)
        sl = Slider(min=2, max=60, value=float(z["secs"]), step=1); sl.bind(value=lambda i, v: self.upd(secs=int(v))); e.add_widget(self._row("الثواني لكل صورة", sl))
        e.add_widget(self._row("الانتقال", self._spinner(z, "trans", ZONE_TRANS, "fade")))
        e.add_widget(self._row("طريقة العرض", self._spinner(z, "fit", ZONE_FIT, "contain")))
    def _row(self, label, widget, h=44):
        row = BoxLayout(size_hint_y=None, height=dp(h), spacing=dp(4)); row.add_widget(L(label, size_hint_x=.32, halign="right")); row.add_widget(widget); return row
    def _spinner(self, z, key, mapping, default):
        nm = next((n for n, v in mapping.items() if v == z[key]), next(iter(mapping))); sp = SP(T(nm), [T(n) for n in mapping])
        sp.bind(text=lambda i, v: self.upd(**{key: pick(mapping, v, default)})); return sp
    def _color_row(self, label, key):
        z = self.zone(); b = RoundBtn(background_color=H(z[key]))
        def done(v): self.upd(**{key: v}); b.background_color = H(v)
        b.bind(on_release=lambda *_: pick_color(label, self.zone()[key], done)); return self._row(label, b)

    # ---- sending
    def send_all(self):
        self.sent_sig = ZN.geometry_sig(self.zones)
        self.app.send_scene(self.payload(), "سيتم استبدال المعروض على جهاز العرض بالتقسيم الجديد. متابعة؟")
    def send_zone(self):
        z = self.zone()
        if z is None: return
        if not self.app.is_ready(): return self.app.toast("غير متصل بجهاز العرض")
        if self.sent_sig is not None and self.sent_sig != ZN.geometry_sig(self.zones):
            self.app.toast("تغيّرت المقاسات: يلزم إرسال التقسيم كاملاً"); return self.send_all()
        self.app.toast("جاري التجهيز...")
        self.app.resolve_scenes([{"zones": [z]}], lambda out: self.app.send("zone_set", {"zone": out[0]["zones"][0]}), self.app.toast)

    # ---- saved layouts (stored with the other saved scenes, so they also work in playlists and projects)
    def save_dialog(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); ti = TI("تقسيم " + time.strftime("%H:%M")); box.add_widget(ti)
        p = popup("اسم التقسيم", box, (0.9, 0.4)); row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        def save():
            p.dismiss(); self.app.store.put("scenes", {"name": ti.text.strip() or "تقسيم", "scene": self.payload()}); self.app.toast("تم حفظ التقسيم")
        row.add_widget(B("إلغاء", p.dismiss, GREY)); row.add_widget(B("حفظ", save, GREEN)); box.add_widget(row)
    def open_dialog(self):
        b = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6)); p = popup("التقسيمات المحفوظة", b, (0.94, 0.8)); g = scroll_grid(b)
        items = [it for it in self.app.store.items("scenes", "") if isinstance(it.get("scene"), dict) and it["scene"].get("zones")]
        if not items: g.add_widget(L("لا توجد تقسيمات محفوظة بعد", 40))
        for it in items:
            g.add_widget(B(it.get("name", "تقسيم")[:34], lambda it=it: (p.dismiss(), self.load_scene(it["scene"])), BLUE, 48))
        b.add_widget(B("إغلاق", p.dismiss, GREY))
    def load_scene(self, sc):
        zs = ZN.normalize_zones(sc.get("zones"))
        if not zs: return self.app.toast("لا يوجد تقسيم في هذا المشهد")
        tid = sc.get("template_id") if sc.get("template_id") in ZN.template_ids() else None
        if tid is None: tid = ZN.CUSTOM if ZN.infer_grid(zs) != (1, 1) and zs[0]["id"].startswith("r") else "full"
        lay = sc.get("layout") if isinstance(sc.get("layout"), dict) else {}
        self.tid = tid; self.zones = zs
        self.ratios = ZN.clamp_ratios(tid, lay.get("ratios") or ZN.infer_ratios(tid, zs))
        self.cols, self.rows = ZN.infer_grid(zs) if tid == ZN.CUSTOM else (int(ZN._num(lay.get("cols"), 1, 3, self.cols)), int(ZN._num(lay.get("rows"), 1, 3, self.rows)))
        self.sel = zs[0]["id"]; self.sent_sig = None; self.persist(); self.redraw(); self.app.toast("تم فتح التقسيم")

# ---------- app ----------
class SenderApp(App):
    def build(self):
        Window.clearcolor = H(DARK)
        self.store = Store(os.path.join(self.user_data_dir, "data.json"))
        self.fdir = os.path.join(self.user_data_dir, "fonts"); os.makedirs(self.fdir, exist_ok=True)
        self.bdir = os.path.join(self.user_data_dir, "backups"); os.makedirs(self.bdir, exist_ok=True)
        self.mdir = os.path.join(self.user_data_dir, "media"); os.makedirs(self.mdir, exist_ok=True)
        self._font_up = {}; self.fonts = {}; self.scan_fonts()
        self.screen_ratio = None; self.ble = None; self.act = None; self.mh = None; self.rinfo = None; self.said_hello = False; self.loc_ok = None; self._wifi_t = 0.0
        self.sec = SF.SenderSecurity(os.path.join(self.user_data_dir, "secure.json")); self.waiters = {}
        self.want = False; self.rc_next = 0.0; self.rc_wait = 2.0; self._st = None; self._st_t = time.time()
        self.level = 1.0; self.pad_hidden = False; self.media_state = {}
        self.ra = Reassembler(); self.pending = {}; self.fired = set(); self.msg = ""
        self.pend_t = {}; self.lat = None; self.last_ack = 0.0; self.hb_t = 0.0; self.hb_miss = 0; self.link_notes = 0
        root = FloatLayout()
        self.bgimg = Image(allow_stretch=True, keep_ratio=False, size_hint=(1, 1), opacity=0)
        self.dim = Widget(size_hint=(1, 1), opacity=0)
        with self.dim.canvas:
            Color(*((1, 1, 1, 0.82) if TH.MODE == "light" else (0, 0, 0, 0.55))); self.dr = Rectangle()
        self.dim.bind(pos=lambda i, v: setattr(self.dr, "pos", v), size=lambda i, v: setattr(self.dr, "size", v))
        root.add_widget(self.bgimg); root.add_widget(self.dim)
        self.sm = ScreenManager(transition=FadeTransition(duration=.15)); root.add_widget(self.sm)
        # tablets / wide screens: keep the content in a phone-width column in the middle instead of stretching it
        self.sm.size_hint = (None, 1); self.sm.pos_hint = {"center_x": .5}
        def _fit_w(*a): self.sm.width = min(Window.width, dp(640))
        Window.bind(width=_fit_w); _fit_w()
        self.status = L("غير متصل", 30)
        self.status2 = L("غير متصل", 30); self.status.bind(text=lambda i, v: setattr(self.status2, "text", v))
        home = Screen(name="all"); hb = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        hb.add_widget(L("WALIBRA — كل الميزات", 44, font_size="22sp")); hb.add_widget(self.status2)
        hb.add_widget(B("رجوع للشاشة الرئيسية", lambda: self.go("home"), GREY, 44))
        self._all_q = TI(hint="ابحث عن ميزة...", h=42); hb.add_widget(self._all_q)
        g = GridLayout(cols=1, spacing=dp(8), size_hint_y=None); g.bind(minimum_height=g.setter("height"))
        hsv = ScrollView(bar_width=dp(3)); hsv.add_widget(g); hb.add_widget(hsv); home.add_widget(hb); self.sm.add_widget(home)
        memo_f = [("name", "الاسم", False), ("folder", "المجلد/التصنيف", False), ("body", "النص", True)]
        self.proj_edit = ProjectEditor(self)
        pages = [
            ("content", "مدير المحتوى المتقدم", ContentHub(self)),
            ("text_manager", "إدارة النصوص", TextHub(self)),
            ("design_hub", "استديو التصميم", DesignHub(self)),
            ("emergency", "وضع الطوارئ", EmergencyPage(self)),
            ("zones", "تقسيم الشاشة", ZoneStudio(self)),
            ("designer", "مصمم الشاشة", Designer(self)), ("text", "استوديو النصوص", TextStudio(self)),
            ("fonts", "مكتبة الخطوط", Fonts(self)),
            ("memos", "إدارة المذكرات", ListPage(self, "memos", "إدارة المذكرات", "memos", memo_f, send=self.send_memo)),
            ("media", "استوديو الوسائط", MediaPage(self)),
            ("commands", "مركز الأوامر النصية", CommandCenter(self)),
            ("pyrun", "تنفيذ بايثون", PyRunner(self)),
            ("remote", "التحكم عن بعد", Remote(self)),
            ("touch", "التحكم باللمس", Soon(self, "touch", "التحكم باللمس", "يتطلب تفعيل خدمة إمكانية الوصول على جهاز العرض — مرحلة لاحقة")),
            ("live", "البث المباشر", Soon(self, "live", "البث المباشر", "يتطلب إذن تسجيل الشاشة واتصال الواي فاي — مرحلة لاحقة")),
            ("voice", "التحكم الصوتي", Soon(self, "voice", "التحكم الصوتي", "الأوامر الصوتية: مرحلة لاحقة")),
            ("templates", "القوالب", ListPage(self, "templates", "القوالب", "templates",
                [("name", "الاسم", False), ("body", "بيانات التصميم", True)], extra=("فتح", self.open_design))),
            ("playlists", "قوائم التشغيل", ListPage(self, "playlists", "قوائم التشغيل", "playlists",
                [("name", "الاسم", False), ("items", "أسماء المذكرات (سطر لكل عنصر)", True), ("secs", "ثواني لكل عنصر", False)],
                send=self.send_playlist)),
            ("sched", "الجدولة", ListPage(self, "sched", "الجدولة", "schedules",
                [("name", "الاسم", False), ("memo", "اسم المذكرة", False), ("when", "الموعد (سنة-شهر-يوم ساعة:دقيقة) مثل 2026-11-05 14:30", False)])),
            ("news", "استوديو النصوص والأخبار", NewsStudio(self)),
            ("tplv8", "قوالب الأخبار والإعلانات", TemplatesV8(self)),
            ("scenes_v8", "المشاهد المحفوظة", ListPage(self, "scenes_v8", "المشاهد المحفوظة", "scenes", [("name", "الاسم", False)],
                send=lambda it: self.send_scene(it["scene"]), extra=("فتح", lambda it: (self.sm.get_screen("news").load_scene(it["scene"]), self.go("news"))))),
            ("devices", "إدارة الأجهزة", Devices(self)),
            ("rbrowser", "متصفح جهاز العرض", ReceiverBrowser(self)),
            ("files", "مدير ملفات جهاز العرض", FileManager(self)),
            ("pad", "لوحة الإيماءات", GesturePad(self)),
            ("projects", "المشاريع", ListPage(self, "projects", "المشاريع", "projects",
                [("name", "الاسم", False), ("secs", "مدة كل مشهد بالثواني", False)],
                extra=("فتح", lambda it: self.proj_edit.open(it)))),
            ("backup", "النسخ الاحتياطي", Backup(self)), ("settings", "الإعدادات", Settings(self)),
            ("pages", "الصفحات", ListPage(self, "pages", "الصفحات", "pages",
                [("name", "الاسم", False), ("body", "بيانات التصميم", True)], extra=("فتح", self.open_design),
                send=self.send_page)),
        ]
        self.sm.add_widget(self.proj_edit)
        for key, title, scr in pages:
            self.sm.add_widget(scr)
        self._all_pages = [(k, t) for k, t, _ in pages]; self._all_grid = g
        self._all_q.bind(text=lambda i, v: self.fill_all(v)); self.fill_all("")
        self.designer = self.sm.get_screen("designer")
        self.page_titles = {key: title for key, title, _ in pages}
        self.ws = None
        try:
            self.ws = Workspace(self); self.sm.add_widget(self.ws); self.sm.current = "home"
        except Exception as e:                      # never lose the app because of the new screen: fall back to the full list
            self.ws = None; self.sm.current = "all"; self.status.text = T("تعذر فتح الشاشة الرئيسية الجديدة: %s" % e)
        self.apply_appearance()
        self.apply_bg(self.store.d["settings"].get("bg", ""))
        return root

    def fill_all(self, q=""):
        """(Re)build the grouped feature cards, filtered by the search box."""
        g = self._all_grid; g.clear_widgets(); q = (q or "").strip().lower()
        titles = dict(self._all_pages); seen = set()
        groups = list(PAGE_GROUPS)
        rest = tuple(k for k, _ in self._all_pages if k not in HIDDEN_PAGES and not any(k in ks for _, ks in PAGE_GROUPS))
        if rest: groups.append(("أخرى", rest))
        for gname, keys in groups:
            keys = [k for k in keys if k in titles and k not in HIDDEN_PAGES and (not q or q in titles[k].lower())]
            if not keys: continue
            g.add_widget(SEC(gname))
            grid = GridLayout(cols=2, spacing=dp(8), size_hint_y=None); grid.bind(minimum_height=grid.setter("height"))
            for k in keys:
                grid.add_widget(B(ICONS.get(k, "•") + "  " + titles[k], lambda k=k: self.go(k), GREY, 60))
            g.add_widget(grid)

    # navigation / helpers
    def go(self, k): self.sm.current = ("all" if k == "home" and not self.ws else k)
    def toast(self, m): self.msg = m; self.status.text = T(m)
    def toast_later(self, m): Clock.schedule_once(lambda dt: self.toast(m), 0)
    def scan_fonts(self):
        self.fonts = {}
        for d in ("fonts", self.fdir):
            for f in glob.glob(os.path.join(d, "*.[to]tf")):
                self.fonts[os.path.splitext(os.path.basename(f))[0]] = f
        # imported / downloaded fonts become choices for text layers (BUNDLED + V8_FONT are shared dicts: update in place)
        for n in list(getattr(self, "_user_fonts", {})): BUNDLED.pop(n, None)
        self._user_fonts = {os.path.splitext(os.path.basename(f))[0]: f for f in glob.glob(os.path.join(self.fdir, "*.[to]tf"))}
        BUNDLED.update(self._user_fonts)
        V8_FONT.clear(); V8_FONT["الافتراضي"] = ""
        for n in BUNDLED: V8_FONT[n] = n

    GOOGLE_FONTS = ("Cairo", "Tajawal", "Almarai", "Changa", "El Messiri", "Lalezar", "Reem Kufi", "Harmattan", "Markazi Text",
                    "Lateef", "Scheherazade New", "Rakkas", "Mada", "Kufam", "Noto Emoji")
    def download_google_font(self, spec, cb):
        """spec = 'Cairo' or 'Cairo:700' (name:weight). Saves the TTF in the fonts folder. cb(ok, text) runs on the UI thread."""
        import re
        UA = "Mozilla/5.0 (Linux; U; Android 2.2; en-us; Nexus One Build/FRF91) AppleWebKit/533.1 (KHTML, like Gecko) Version/4.0 Mobile Safari/533.1"
        def fail(msg): Clock.schedule_once(lambda dt: cb(False, msg), 0)
        def run():
            tmp = os.path.join(self.fdir, ".download")
            try:
                if not self.act: return fail("متاح على الأندرويد فقط")
                fam, _, wt = spec.strip().partition(":")
                fam = " ".join(fam.split()); wt = wt.strip() or "400"
                if not re.fullmatch(r"[A-Za-z0-9 ]{2,40}", fam) or not wt.isdigit():
                    return fail("اكتب الاسم بالإنجليزية كما في Google Fonts، مثل Cairo أو Cairo:700")
                from jnius import autoclass
                fd = autoclass("org.bleremote.FontDownloader")
                err = str(fd.download(self.act, "https://fonts.googleapis.com/css?family=%s:%s" % (fam.replace(" ", "+"), wt), tmp, UA))
                if err: return fail("تعذر الاتصال بجوجل (%s). تأكد من وجود إنترنت." % err[:60])
                with open(tmp, encoding="utf-8", errors="ignore") as f: css = f.read()
                urls = re.findall(r"url\((https://[^)]+?\.(?:ttf|otf))\)", css)
                if not urls: return fail("لم أجد الخط «%s» في Google Fonts" % fam)
                err = str(fd.download(self.act, urls[0], tmp, UA))
                if err: return fail("فشل تنزيل ملف الخط (%s)" % err[:60])
                with open(tmp, "rb") as f: head = f.read(4)
                if os.path.getsize(tmp) < 5000 or head not in (b"\x00\x01\x00\x00", b"OTTO", b"true"): return fail("الملف المُنزَّل ليس خطاً صالحاً")
                name = fam if wt == "400" else "%s %s" % (fam, wt)
                os.replace(tmp, os.path.join(self.fdir, name + (".otf" if urls[0].endswith(".otf") else ".ttf")))
                self._wifi_t = 0.0                                    # re-pin to the Receiver's Wi-Fi on the next upload
                Clock.schedule_once(lambda dt: (self.scan_fonts(), cb(True, name)), 0)
            except Exception as e: fail("فشل التنزيل: %s" % e)
            finally:
                try: os.remove(tmp)
                except OSError: pass
        threading.Thread(target=run, daemon=True).start()

    def google_font_dialog(self, on_done=None):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8))
        box.add_widget(L("اختر خطاً أو اكتب اسمه كما في Google Fonts (مثل Cairo، وللخط العريض Cairo:700). يحتاج هذا الجوال إلى إنترنت. اختر خطاً يدعم العربية. لإظهار الإيموجي نزّل «Noto Emoji».", 90, font_size="13sp"))
        ti = TI(hint="اسم الخط بالإنجليزية، مثال: Cairo"); box.add_widget(ti)
        st = L("", 34, font_size="13sp"); p = [None]
        def start(spec):
            if not spec.strip(): return self.toast("اكتب اسم الخط")
            st.text = T("جاري التنزيل..."); 
            def fin(ok, msg):
                if ok:
                    self.toast("تمت إضافة الخط «%s»، اختره من «نوع الخط»" % msg)
                    if p[0]: p[0].dismiss()
                    if on_done: on_done()
                else: st.text = T(msg)
            self.download_google_font(spec, fin)
        box.add_widget(B("تنزيل", lambda: start(ti.text), GREEN)); box.add_widget(st)
        g = scroll_grid(box)
        names = list(self.GOOGLE_FONTS)
        for i in range(0, len(names), 2):
            row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(4))
            for n in names[i:i + 2]: row.add_widget(B(n, lambda n=n: (setattr(ti, "text", n), start(n)), GREY))
            g.add_widget(row)
        box.add_widget(B("إغلاق", lambda: p[0].dismiss(), RED))
        p[0] = popup("خط من Google Fonts", box, (0.94, 0.9))
    def sdk(self):
        """Android API level of this phone (99 when unknown, e.g. on a computer)."""
        if not hasattr(self, "_sdk"):
            try:
                from jnius import autoclass
                self._sdk = int(autoclass("android.os.Build$VERSION").SDK_INT)
            except Exception: self._sdk = 99
        return self._sdk
    def on_resume(self):
        """Back from the system settings: re-check the Location permission (Android 10/11 cannot scan without it)."""
        if self.sdk() < 31 and self.loc_ok is False:
            try:
                from android.permissions import check_permission
                self.loc_ok = bool(check_permission(LOCATION))
            except Exception: pass
        return True
    def ble_state(self):
        try: st = str(self.ble.getState()) if self.ble else "idle"
        except Exception: return "error"
        if self.loc_ok is False and st in ("idle", "scanning", "scan_failed"): return "perm_denied"   # Android 10 scans silently return nothing
        return st
    def wifi_bind(self, force=False):
        """Android may send local-network traffic over mobile data when the Wi-Fi has no internet; pin this app to the Wi-Fi."""
        now = time.time()
        if not self.mh or (not force and now - self._wifi_t < 20): return
        self._wifi_t = now
        try: self.mh.bindWifi(self.act)
        except Exception: pass
    def thumb_path(self, path, px=360):
        """Small JPEG copy of a photo for previews: decoding a 12 MP photo for every preview can exhaust a 2-3 GB phone."""
        try:
            if not path or not os.path.isfile(path) or not self.mh: return path
            d = os.path.join(self.mdir, ".thumbs"); os.makedirs(d, exist_ok=True)
            out = os.path.join(d, hashlib.md5(("%s|%s|%d" % (path, os.path.getmtime(path), px)).encode()).hexdigest() + ".jpg")
            if os.path.isfile(out): return out
            r = str(self.mh.makeThumb(path, out, int(px)))
            return r if r and os.path.isfile(r) else path
        except Exception: return path
    def status_text(self):
        if not self.ble: return "غير جاهز"
        st = self.ble_state(); base = STATES.get(st, "")
        if st == "ready" and self.lat is not None: base += "  ·  %d ms" % self.lat
        return base
    def chunk(self):
        try: return int(self.ble.chunkSize()) if self.ble else 0
        except Exception: return 0
    def is_ready(self): return bool(self.ble) and self.ble_state() == "ready"

    def apply_ui_font(self, path):
        """Switch the interface font immediately: new widgets read F/APP_FONT, existing ones are walked and updated."""
        global APP_FONT
        if not path or not os.path.isfile(path) or path == APP_FONT: return
        old = APP_FONT; APP_FONT = path; F.clear(); F["font_name"] = path
        seen = set()
        def visit(w):
            if id(w) in seen: return
            seen.add(id(w))
            try:
                if getattr(w, "font_name", None) == old: w.font_name = path
            except Exception: pass
            for c in list(getattr(w, "children", [])): visit(c)
        for root in list(Window.children) + list(getattr(getattr(self, "sm", None), "screens", [])): visit(root)

    def apply_appearance(self):
        """Apply saved background/accent colors without rebuilding active editors."""
        settings = self.store.d.get("settings", {})
        if TH.get_pref("luxe_store") is None:        # one-time: drop the old dark-theme colours so the new white look shows
            settings.pop("ui_accent", None); settings.pop("ui_bg", None); TH.set_pref("luxe_store", True)
            try: self.store.save()
            except Exception: pass
        bg = settings.get("ui_bg", DARK) if TH.MODE == "dark" else TH.BG; accent = settings.get("ui_accent", BASE_BLUE)
        try:
            Window.clearcolor = H(bg)
        except Exception:
            Window.clearcolor = H(DARK)
        old = getattr(self, "_last_accent", BASE_BLUE)
        old_rgb = tuple(round(x, 3) for x in H(old)[:3])
        base_rgb = tuple(round(x, 3) for x in H(BASE_BLUE)[:3])
        new_color = H(accent)
        globals()["BLUE"] = accent
        def visit(widget):
            if isinstance(widget, Button):
                try:
                    rgb = tuple(round(x, 3) for x in widget.background_color[:3])
                    if rgb in (old_rgb, base_rgb): widget.background_color = new_color
                except Exception:
                    pass
            for child in getattr(widget, "children", []): visit(child)
        if getattr(self, "sm", None): visit(self.sm)
        self._last_accent = accent

    def apply_bg(self, path):
        ok = bool(path) and os.path.isfile(path)
        self.bgimg.source = path if ok else ""; self.bgimg.opacity = 1 if ok else 0; self.dim.opacity = 1 if ok else 0
    def set_bg(self, path):
        if path:
            ext = os.path.splitext(path)[1] or ".jpg"
            dest = os.path.join(self.user_data_dir, "app_bg_%d%s" % (int(time.time()), ext)); shutil.copy(path, dest); path = dest
        self.store.d["settings"]["bg"] = path; self.store.save(); self.apply_bg(path)
        self.toast("تم تغيير خلفية التطبيق" if path else "تمت إزالة الخلفية")

    # ---- lifecycle
    def on_start(self):
        try:
            from jnius import autoclass
            self.act = autoclass("org.kivy.android.PythonActivity").mActivity
            self.mh = autoclass("org.bleremote.SenderMedia")
            try: autoclass("org.bleremote.TextRender").cutout(self.act)
            except Exception: pass
        except Exception: pass
        pin = self.store.d["settings"].get("pin")
        if pin: self.ask_pin(pin)
        elif not self.store.d["settings"].get("onboarded"): Clock.schedule_once(lambda dt: self.first_run_guide(), 1.5)
        try:
            from android.permissions import request_permissions
            def granted(perms, grants):
                if self.sdk() < 31: self.loc_ok = any(str(p).endswith("ACCESS_FINE_LOCATION") and bool(ok) for p, ok in zip(perms, grants))
                Clock.schedule_once(self.init_ble, 0)
            request_permissions(PERMS if self.sdk() >= 31 else PERMS_LEGACY, granted)
        except Exception: self.init_ble()
        Clock.schedule_interval(self.check_schedule, 15)

    def first_run_guide(self):
        box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(10))
        box.add_widget(L("لربط هذا الجهاز بشاشة العرض:\n\n١) على الجهاز الآخر افتح WALIBRA واختر «المستقبل».\n٢) اضغط «تشغيل الاتصال» هناك.\n٣) هنا افتح «إدارة الأجهزة» واضغط «بحث واتصال».\n٤) استخدم «اقتران آمن» لتشفير الاتصال.", font_size="15sp", halign="right"))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8)); p = popup("البداية السريعة", box, (0.92, 0.6))
        def done(go=None):
            self.store.d["settings"]["onboarded"] = True; self.store.save(); p.dismiss()
            if go: self.go(go)
        row.add_widget(B("لاحقاً", done, GREY)); row.add_widget(B("افتح إدارة الأجهزة", lambda: done("devices"), BLUE))
        box.add_widget(row)
    def ask_pin(self, h):
        box = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(8))
        ti = TI(hint="الرمز السري", password=True); box.add_widget(L("أدخل الرمز السري")); box.add_widget(ti)
        p = Popup(title=T("الرمز السري"), title_font=APP_FONT if F else "Roboto", content=box, size_hint=(.9, .4), auto_dismiss=False)
        def ok():
            if hashlib.sha256(ti.text.encode()).hexdigest() == h: p.dismiss()
            else: ti.text = ""
        box.add_widget(B("دخول", ok, GREEN)); p.open()

    def init_ble(self, *a):
        try:
            from jnius import autoclass
            self.ble = autoclass("org.bleremote.BleClient")(self.act)
            Clock.schedule_interval(self.tick, 0.1)
            if self.store.d["settings"].get("auto_connect"): self.connect()
        except Exception as e: self.status.text = T("خطأ البلوتوث: %s" % e)

    def connect(self):
        self.want = True; self.rc_wait = 2.0
        if self.ble:
            try:
                self.ble.connect()
                self.toast("جارٍ البحث عن جهاز Receiver عبر البلوتوث...")
            except Exception as e:
                self.toast("تعذر بدء البحث: %s" % e)
        else:
            self.toast("خدمة البلوتوث لم تجهز بعد؛ أغلق التطبيق وافتحه مجدداً")
    def disconnect(self):
        self.want = False
        if self.ble:
            try: self.ble.close()
            except Exception as e: print("close:", e)
    def toggle_auto(self):
        s = self.store.d["settings"]; s["auto_connect"] = not s.get("auto_connect"); self.store.save()
        self.toast("الاتصال التلقائي: " + ("تشغيل" if s["auto_connect"] else "إيقاف"))
    def rcall(self, method, path):
        r = self.rinfo
        if not r: raise RuntimeError("اتصل أولاً")
        self.wifi_bind()
        c = http.client.HTTPConnection(r["ip"], r["port"], timeout=15)
        try:
            c.request(method, path + ("&" if "?" in path else "?") + "t=" + r["token"])
            resp = c.getresponse(); return resp.status, json.loads(resp.read() or b"{}")
        finally: c.close()
    def auto_reconnect(self):
        st = self.ble_state(); now = time.time()
        if st != self._st: self._st, self._st_t = st, now
        if st == "ready": self.rc_wait = 2.0; return
        stuck = st in ("scanning", "connecting") and now - self._st_t > 25
        if self.want and (stuck or st in ("disconnected", "scan_failed", "no_service", "idle", "error", "location_off", "perm_denied", "bt_off")) and now >= self.rc_next:
            self.rc_next = now + self.rc_wait; self.rc_wait = min(30.0, self.rc_wait * 2)
            self._st_t = now
            try: self.ble.connect()                      # a Java exception here used to close the whole app
            except Exception as e: print("reconnect:", e)

    def tick(self, dt):
        try: self._tick(dt)
        except Exception:
            import crashguard, traceback; crashguard.record("tick failed:\n" + traceback.format_exc())

    def _tick(self, dt):
        if not self.pending: self.status.text = T(self.msg or self.status_text())
        self.auto_reconnect()
        now_t = time.time(); self.check_pending(now_t); self.heartbeat(now_t)
        ready = self.is_ready()
        if ready and not self.said_hello:
            self.said_hello = True; self.send("hello", {})
        if not ready: self.said_hello = False
        for _ in range(20):
            raw = self.ble.poll()
            if raw is None: break
            m = self.sec.open_frame(self.ra.feed(to_bytes(raw)))        # V9: decrypts frames, ignores forged/replayed ones
            if m and m.get("t") == "ack":
                d = m["d"]; self.last_ack = time.time(); self.pend_t.pop(d.get("id"), None)
                waiter = self.waiters.pop(d.get("id"), None)
                if waiter: self.pending.pop(d.get("id"), None); waiter(d); continue
                what = self.pending.pop(d.get("id"), None)
                act = self.sec.note_hello(d)
                if act == "secure_hello" and not d.get("ip"): self.send("hello", {}, secure=True)
                elif act == "foreign": self.toast("الجهاز مقترن بمرسل آخر: ألغِ الاقتران منه أولاً")
                if d.get("media"):
                    try: self.media_state = json.loads(d["media"]); self.sm.get_screen("rbrowser").show_state()
                    except Exception: pass
                if what == TYPES["media"]: continue
                if d.get("ip"):
                    self.rinfo = {"ip": d["ip"], "port": d.get("port", 8765), "token": d.get("token", "")}; self.wifi_bind()
                try:
                    sw, sh = d.get("screen", [0, 0])
                    if sw > 0 and sh > 0: self.screen_ratio = sw / float(sh)          # preview has the Receiver's real shape
                except (TypeError, ValueError): pass
                result_text = str(d.get("result", ""))
                if what == TYPES["run_py"]:
                    try: self.sm.get_screen("pyrun").show_result(bool(d.get("ok")), result_text)
                    except Exception: pass
                if result_text and what != TYPES["run_py"]:
                    try:
                        page = self.sm.get_screen("commands")
                        page.result.text = T(result_text)
                    except Exception: pass
                if what:
                    ok = d.get("ok"); self.store.log(("✔ " if ok else "✘ ") + what)
                    if what == TYPES["hello"]: self.msg = "متصل ✔" + ("  |  " + self.rinfo["ip"] if self.rinfo else "")
                    elif what == TYPES["run_py"]: self.msg = "انتهى التنفيذ ✔" if ok else "انتهى التنفيذ بخطأ"
                    elif result_text: self.msg = result_text
                    else: self.msg = "تم الاستلام والاعتماد ✔" if ok else "رفض جهاز العرض الأمر"
                    self.status.text = T(self.msg)

    # ---- sending (always explicit)
    SLOW_TYPES = ("run_py", "apply_scene", "apply_design", "apply_playlist", "store_project", "play_project", "zone_set", "layers", "set_bg")
    def send(self, type_, data, secure=None, waiter=None):
        if not self.is_ready():
            st = self.ble_state()
            if self.ble and st in ("idle", "disconnected", "scan_failed", "error", "no_service"):
                self.connect()
                self.toast("غير متصل — جارٍ إعادة الاتصال تلقائياً، أعد المحاولة بعد ثوانٍ")
            else:
                self.toast("غير متصل بجهاز العرض (" + self.status_text() + ")")
            return False
        try: mid, env = self.sec.build(type_, data, secure)
        except SF.X.SecureError: self.toast("الرسالة كبيرة جداً للإرسال المشفر"); return False
        if waiter: self.waiters[mid] = waiter
        self.pending[mid] = TYPES.get(type_, type_)
        try:
            for p in fragment(env, int(self.ble.chunkSize())): self.ble.send(p)
        except Exception as e:
            self.pending.pop(mid, None); self.waiters.pop(mid, None)
            self.toast("فشل الإرسال: %s" % e); return False
        if type_ != "media": self.pend_t[mid] = {"t": time.time(), "t0": time.time(), "env": env, "tries": 0, "type": type_, "hb": type_ == "ping"}
        if type_ != "media": self.store.log("→ " + TYPES.get(type_, type_))
        if type_ not in ("hello", "media", "ping"): self.status.text = T("جاري الإرسال...")
        return True

    def check_pending(self, now):
        """Every tracked message must be acknowledged: re-send once when the ack is late (the Receiver ignores duplicates),
        then report a clear failure instead of staying on 'sending...' forever."""
        for mid, info in list(self.pend_t.items()):
            if mid not in self.pending: self.pend_t.pop(mid, None); continue
            limit = 20.0 if info["type"] in self.SLOW_TYPES else 6.0
            if now - info["t"] <= limit: continue
            if info["tries"] < 1 and not info["hb"] and self.is_ready():
                info["tries"] += 1; info["t"] = now
                try:
                    for p in fragment(info["env"], int(self.ble.chunkSize())): self.ble.send(p)
                except Exception: pass
                self.msg = "تأخر الرد… أعدت إرسال الأمر مرة أخرى"
                continue
            self.pending.pop(mid, None); self.waiters.pop(mid, None); self.pend_t.pop(mid, None)
            if info["hb"]:
                self.hb_miss += 1; self.lat = None
            else:
                self.msg = "لم يؤكد جهاز العرض الاستلام — تحقق من الاتصال ثم أعد الإرسال"
                self.store.log("✘ بلا رد: " + TYPES.get(info["type"], info["type"]))

    def heartbeat(self, now):
        """Silent ping every ~10 s while idle: measures latency and detects a link that is 'connected' but dead."""
        if not self.is_ready() or self.pending or now - self.hb_t < 10: return
        self.hb_t = now; t0 = now
        def got(d):
            self.lat = int((time.time() - t0) * 1000); self.last_ack = time.time(); self.hb_miss = 0
        self.send("ping", {}, waiter=got)
        if self.hb_miss >= 3:                              # three silent pings in a row -> the link is frozen: reconnect
            self.hb_miss = 0; self.toast("الاتصال متجمد — جارٍ إعادة الاتصال")
            try: self.ble.close()
            except Exception: pass
            self.want = True; self.rc_next = 0.0; self.rc_wait = 2.0

    def link_text(self):
        if not self.is_ready(): return self.status_text()
        s = "متصل ✔"
        if self.lat is not None: s += "  ·  %d ms" % self.lat
        if self.hb_miss: s += "  ·  الإشارة ضعيفة"
        return s

    # ---- V9: secure pairing (numbers must match on both screens)
    def start_pairing(self):
        if not self.is_ready(): return self.toast("اتصل بجهاز العرض أولاً")
        if self.sec.sess: return self.toast("مقترن بالفعل. ألغِ الاقتران أولاً")
        try: body = self.sec.start_pairing()
        except SF.X.SecureError: return self.toast("انتظر حتى يتعرف التطبيق على جهاز العرض ثم أعد المحاولة")
        self.send("pair_begin", body, secure=False, waiter=self._pair_reply)

    def _pair_reply(self, d):
        if not d.get("ok"): self.sec.cancel_pairing(); return self.toast(str(d.get("result", "رفض جهاز العرض الاقتران")))
        try: sas = self.sec.on_pair_reply(d)
        except SF.X.SecureError as e: self.sec.cancel_pairing(); return self.toast("فشل الاقتران: %s" % e)
        box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        box.add_widget(L("الرمز على هذا الجهاز", 28)); box.add_widget(L(sas, 90, font_size="48sp"))
        box.add_widget(L("هل يطابق الرمز الظاهر على جهاز العرض تماماً؟ إن لم يتطابق اضغط لا.", 70))
        p = popup("تأكيد الاقتران", box, (0.92, 0.6)); row = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        row.add_widget(B("لا", lambda: (p.dismiss(), self.sec.cancel_pairing()), RED))
        row.add_widget(B("نعم، يتطابق", lambda: (p.dismiss(), self._pair_confirm(time.time() + SF.X.PAIR_WINDOW)), GREEN)); box.add_widget(row)
        self.toast("اضغط «قبول» على جهاز العرض بعد مطابقة الرمز")

    def _pair_confirm(self, until):
        if self.sec.sess or not self.sec.pairing or time.time() > until: return
        self.send("pair_confirm", self.sec.confirm_body(), secure=False, waiter=lambda d: self._pair_wait(d, until))

    def _pair_wait(self, d, until):
        if d.get("ok"): return self.toast("تم الاقتران الآمن ✔ — الاتصال مشفّر الآن")
        if str(d.get("result")) == "pending": return Clock.schedule_once(lambda dt: self._pair_confirm(until), 2)
        self.sec.cancel_pairing(); self.toast(str(d.get("result", "فشل الاقتران")))

    def unpair(self):
        if self.sec.sess and self.is_ready():
            confirm("إلغاء الاقتران وإعادة جهاز العرض للوضع المفتوح؟",
                    lambda: self.send("unpair", {}, waiter=lambda d: (self.sec.forget(), self.toast("تم إلغاء الاقتران")) if d.get("ok") else self.toast(str(d.get("result", "فشل")))))
        else:
            confirm("حذف مفتاح الاقتران من هذا الجهاز فقط؟ (إن بقي جهاز العرض مقترناً فاحذف بياناته من الإعدادات)",
                    lambda: (self.sec.forget(), self.toast("تم حذف المفتاح محلياً")))

    # ---- picking media from this phone's gallery
    def pick_local(self, kind, cb):
        if not self.act or not self.mh: return self.toast("متاح على الأندرويد فقط")
        from jnius import autoclass
        from android import activity
        Intent = autoclass("android.content.Intent")
        i = Intent(Intent.ACTION_OPEN_DOCUMENT); i.addCategory(Intent.CATEGORY_OPENABLE); i.setType(kind + "/*")
        def on_result(req, res, intent):
            if req != PICK_REQ: return
            activity.unbind(on_activity_result=on_result)
            if res != -1 or intent is None or intent.getData() is None: return
            uri = intent.getData().toString()
            self.toast("جاري نسخ الملف...")
            def work():
                name = str(self.mh.copyUri(self.act, uri, self.mdir))
                if name: Clock.schedule_once(lambda dt: cb(os.path.join(self.mdir, name)), 0)
                else: self.toast_later("تعذر قراءة الملف")
            threading.Thread(target=work, daemon=True).start()
        activity.bind(on_activity_result=on_result)
        self.act.startActivityForResult(i, PICK_REQ)

    def add_to_library(self, path, kind):
        if not any(m["path"] == path for m in self.store.d["media"]):
            self.store.put("media", {"name": os.path.basename(path), "path": path, "kind": kind,
                                     "size": os.path.getsize(path)})

    def item_local(self, path, kind): return {"kind": kind, "src": "local", "path": path, "name": os.path.basename(path)}

    def choose_media(self, kind, cb):
        box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        p = popup("اختر مصدر " + KINDS[kind], box, (0.9, 0.55))
        def local(path): self.add_to_library(path, kind); cb(self.item_local(path, kind))
        box.add_widget(B("من معرض هذا الجوال", lambda: (p.dismiss(), self.pick_local(kind, local))))
        box.add_widget(B("من مكتبة التطبيق", lambda: (p.dismiss(), self.library_chooser(kind, cb)), GREY))
        box.add_widget(B("من معرض جهاز العرض", lambda: (p.dismiss(), self.remote_gallery(kind, cb)), GREY))
        box.add_widget(B("إلغاء", p.dismiss, RED))

    def library_chooser(self, kind, cb):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        p = popup("مكتبة التطبيق", box, (0.94, 0.8)); g = scroll_grid(box)
        items = [m for m in self.store.d["media"] if m["kind"] == kind]
        if not items: g.add_widget(L("لا توجد ملفات. أضف من استوديو الوسائط.", 40))
        for m in items:
            g.add_widget(B(m["name"][:34], lambda m=m: (p.dismiss(), cb(self.item_local(m["path"], kind))), BLUE, 48))
        box.add_widget(B("إغلاق", p.dismiss, GREY))

    def remote_gallery(self, kind, cb):
        if not self.rinfo: return self.toast("اتصل بجهاز العرض أولاً (ويجب أن يكونا على نفس الواي فاي)")
        ip, port, tok = self.rinfo["ip"], self.rinfo["port"], self.rinfo["token"]
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        p = popup("معرض جهاز العرض", box, (0.94, 0.85)); g = scroll_grid(box)
        g.add_widget(L("جاري التحميل...", 40)); box.add_widget(B("إغلاق", p.dismiss, GREY))
        def work():
            try:
                c = http.client.HTTPConnection(ip, port, timeout=15)
                c.request("GET", "/list?t=" + tok); items = json.loads(c.getresponse().read())
                items = sorted([i for i in items if i.get("kind") == kind], key=lambda i: -i.get("date", 0))
                Clock.schedule_once(lambda dt: show(items), 0)
            except Exception as e:
                msg = "تعذر الوصول لجهاز العرض عبر الواي فاي: %s" % e
                Clock.schedule_once(lambda dt: (g.clear_widgets(), g.add_widget(L(msg, 60))), 0)
        def show(items):
            g.clear_widgets()
            if not items: g.add_widget(L("لا توجد ملفات من هذا النوع", 40))
            for it in items:
                row = BoxLayout(size_hint_y=None, height=dp(72), spacing=dp(4))
                if kind != "audio":
                    row.add_widget(AsyncImage(source="http://%s:%d/thumb?t=%s&uri=%s" % (ip, port, tok, quote(it["uri"], safe="")),
                                              size_hint_x=.3))
                row.add_widget(L(it.get("name", "")[:30], halign="right"))
                row.add_widget(B("اختيار", lambda it=it: (p.dismiss(), cb({"kind": kind, "src": "gallery", "uri": it["uri"],
                                                                          "name": it.get("name", "")})), GREEN, 48, 0.3))
                g.add_widget(row)
        threading.Thread(target=work, daemon=True).start()

    # ---- uploading local media to the Receiver over Wi-Fi
    def upload_file(self, path):
        self.wifi_bind(force=True)
        r = self.rinfo; name = os.path.basename(path)
        self._up_cancel = False; last = [0.0, -1]
        def progress(sent, total):
            if self._up_cancel: raise transfer.Cancelled("تم إلغاء الرفع")
            pct = 100 * sent // max(total, 1); now = time.time()
            if pct != last[1] and (now - last[0] > 0.4 or pct >= 100):       # at most ~2 UI updates per second
                last[0], last[1] = now, pct
                msg = "رفع %s: %d%%" % (name[:24], pct)
                def show(dt, msg=msg):
                    self.toast(msg)
                    try: self._up_lab.text = T(msg)
                    except Exception: pass
                Clock.schedule_once(show, 0)
        return transfer.upload_resumable(r["ip"], r["port"], r["token"], path, progress=progress)
    def cancel_upload(self):
        self._up_cancel = True; self.toast("جاري إلغاء الرفع...")
    def upload_dialog(self):
        """Small modal shown while files are being uploaded: it shows progress and always offers a way out."""
        box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        lab = L("جاري رفع الملفات إلى جهاز العرض...", 60); box.add_widget(lab)
        box.add_widget(B("إلغاء الرفع", self.cancel_upload, RED, 48))
        p = popup("رفع الوسائط", box, (0.9, 0.34)); p.auto_dismiss = False
        self._up_lab = lab
        return p

    def resolve_scenes(self, scenes, done, fail):
        out = json.loads(json.dumps(scenes)); cache = {}
        def local(sc):                       # everything in a scene that still has to be uploaded from this phone
            return ([(sc[k], k) for k in ("visual", "audio") if (sc.get(k) or {}).get("src") == "local"]
                    + [(z, "zone") for z in ZN.local_refs(sc)]
                    + [(l, "layer") for l in (sc.get("layers") or []) if isinstance(l, dict) and l.get("kind") == "image" and l.get("src") == "local"])
        def font_files(sc):                  # downloaded/imported fonts used by text layers (the Receiver does not have them)
            fam = {l.get("font") for l in (sc.get("layers") or []) if isinstance(l, dict) and l.get("font")}
            if (sc.get("text") or {}).get("font"): fam.add(sc["text"]["font"])
            if any(isinstance(l, dict) and EMOJI_RE.search(str(l.get("text", ""))) for l in (sc.get("layers") or [])): fam.add(EMOJI_FONT)
            return {n: self._user_fonts[n] for n in fam if n in getattr(self, "_user_fonts", {})} if self.rinfo else {}
        if not any(local(sc) for sc in out) and not any(font_files(sc) for sc in out): return done(out)
        if not self.rinfo:
            return fail("لرفع الوسائط: اتصل أولاً، وتأكد أن الجهازين على نفس شبكة الواي فاي")
        dlg = self.upload_dialog()
        def run():
            try:
                for sc in out:
                    ff = font_files(sc)
                    if ff:
                        sc["fonts"] = {}
                        for n, fp in ff.items():
                            key = ("font", fp, os.path.getmtime(fp))
                            if key not in self._font_up: self._font_up[key] = self.upload_file(fp)
                            sc["fonts"][n] = self._font_up[key]
                    for m, k in local(sc):
                        if m["path"] not in cache: cache[m["path"]] = self.upload_file(m["path"])
                        if k == "zone":
                            m["src"] = "upload"; m["name"] = cache[m["path"]]; m["path"] = ""
                        elif k == "layer":
                            m["src"] = "upload"; m["file"] = cache[m["path"]]; m["path"] = ""
                        else:
                            sc[k] = {"kind": m["kind"], "src": "upload", "name": cache[m["path"]], "loop": bool(m.get("loop", True)), "fit": m.get("fit", "contain")}
                            for bk in ("x", "y", "w", "h", "zoom"):
                                if bk in m: sc[k][bk] = m[bk]
                Clock.schedule_once(lambda dt: (dlg.dismiss(), done(out)), 0)
            except Exception as e:
                msg = str(e) if isinstance(e, transfer.Cancelled) else "فشل الرفع: %s" % e
                Clock.schedule_once(lambda dt: (dlg.dismiss(), fail(msg)), 0)
        threading.Thread(target=run, daemon=True).start()

    def set_receiver_bg(self, d):
        if not self.is_ready(): return self.toast("غير متصل بجهاز العرض")
        self.send("set_bg", d)

    def set_receiver_bg_image(self, item):
        if not item or item.get("kind") != "image": return
        if item.get("src") == "gallery":
            return self.set_receiver_bg({"kind": "image", "src": "gallery", "uri": item.get("uri", ""), "name": item.get("name", ""),
                                         "fit": self.store.d["settings"].get("bg_fit", "cover")})
        if not self.rinfo: return self.toast("لرفع الصورة: اتصل أولاً، وتأكد أن الجهازين على نفس شبكة الواي فاي")
        self.toast("جاري التجهيز..."); dlg = self.upload_dialog()
        def run():
            try: name = self.upload_file(item["path"])
            except Exception as e:
                msg = str(e) if isinstance(e, transfer.Cancelled) else "فشل الرفع: %s" % e
                Clock.schedule_once(lambda dt: (dlg.dismiss(), self.toast(msg)), 0); return
            Clock.schedule_once(lambda dt: dlg.dismiss(), 0)
            Clock.schedule_once(lambda dt: self.set_receiver_bg({"kind": "image", "src": "upload", "name": name,
                                                                          "fit": self.store.d["settings"].get("bg_fit", "cover")}), 0)
        threading.Thread(target=run, daemon=True).start()

    def run_scene(self, scene, after=None):
        if not self.is_ready(): return self.toast("غير متصل بجهاز العرض")
        self.toast("جاري التجهيز...")
        self.resolve_scenes([scene], lambda r: (self.send("apply_scene", r[0]), after() if after else None), self.toast)

    def send_scene(self, scene, msg="سيتم استبدال المعروض على جهاز العرض. متابعة؟", after=None):
        confirm(msg, lambda: self.run_scene(scene, after))

    # ---- scenes from saved items
    def scene_of(self, memo):
        if memo.get("scene"):
            sc = copy.deepcopy(memo["scene"])
        else:
            sc = self.sm.get_screen("text").scene()
            sc.pop("visual", None); sc.pop("audio", None)
        body = memo.get("body", "")
        old = sc["text"].get("msgs", [])
        sc["text"]["msgs"] = [l for l in body.splitlines() if l.strip()] if len(old) > 1 else [body]
        return sc

    def send_memo(self, it):
        self.send_scene(self.scene_of(it), "إرسال «%s» واعتماده؟" % it.get("name", ""))
    def send_page(self, it):
        confirm("إرسال «%s» واعتماده؟" % it.get("name", ""),
                lambda: self.send("apply_design", json.loads(it.get("body") or "{}")))
    def send_playlist(self, it):
        names = [n.strip() for n in it.get("items", "").splitlines() if n.strip()]
        memos = {m["name"]: m for m in self.store.d["memos"]}
        scenes = [self.scene_of(memos[n]) for n in names if n in memos]
        if not scenes: return self.toast("لا توجد مذكرات بهذه الأسماء")
        def go():
            if not self.is_ready(): return self.toast("غير متصل بجهاز العرض")
            self.toast("جاري التجهيز...")
            self.resolve_scenes(scenes, lambda r: self.send("apply_playlist",
                {"scenes": r, "secs": int(it.get("secs") or 10), "loop": True}), self.toast)
        confirm("إرسال قائمة التشغيل كاملة؟", go)
    def open_design(self, it):
        try: d = json.loads(it.get("body") or "{}")
        except Exception: self.toast("تصميم غير صالح"); return
        self.go("designer"); Clock.schedule_once(lambda *_: self.designer.open_design(d), 0.3)

    def check_schedule(self, dt):
        now = time.strftime("%Y-%m-%d %H:%M")
        for s in self.store.d["schedules"]:
            if s.get("when", "").strip() == now and s["id"] + now not in self.fired:
                self.fired.add(s["id"] + now)
                m = next((x for x in self.store.d["memos"] if x["name"] == s.get("memo")), None)
                if m: self.run_scene(self.scene_of(m)); self.store.log("جدولة: " + s["name"])

SenderApp().run()
