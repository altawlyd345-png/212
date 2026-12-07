"""WALIBRA design system (UI refresh 0.8.0).

One place for colours and for the styled widgets. The app files import the widgets from here instead of from
kivy.uix, so every screen picks the new look up without its logic being touched. Every class keeps the same
public API as the Kivy widget it replaces. All drawing is wrapped so a graphics problem can never crash a screen.
"""
import os
from kivy.graphics import Color, Line, Rectangle, RoundedRectangle, Triangle
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.popup import Popup as _Popup
from kivy.uix.slider import Slider as _Slider
from kivy.uix.spinner import Spinner as _Spinner, SpinnerOption as _SpinnerOption
from kivy.uix.textinput import TextInput as _TextInput
from kivy.uix.togglebutton import ToggleButton as _ToggleButton
from kivy.utils import get_color_from_hex as H

# ---------- saved UI preferences (mode, font): a tiny json next to the role file, readable before the App exists ----------
import json


def _pref_file():
    return os.path.join(os.environ.get("ANDROID_PRIVATE") or os.path.expanduser("~"), "walibra_ui.json")


def get_pref(key, default=None):
    try:
        with open(_pref_file(), encoding="utf-8") as f:
            return json.load(f).get(key, default)
    except Exception:
        return default


def set_pref(key, value):
    try:
        try:
            with open(_pref_file(), encoding="utf-8") as f: d = json.load(f)
        except Exception:
            d = {}
        d[key] = value
        with open(_pref_file(), "w", encoding="utf-8") as f: json.dump(d, f)
    except Exception:
        pass


def pick_font(default):
    """Interface font: the one chosen in Settings if the file still exists, else `default`."""
    p = get_pref("ui_font")
    return p if p and os.path.isfile(p) else default


# White "luxury" look is the default. One-time migration: phones that still hold the old dark default switch to light once;
# after that the choice made in Settings is respected.
if get_pref("luxe_applied") is None:
    set_pref("mode", "light"); set_pref("luxe_applied", True)
MODE = "dark" if get_pref("mode") == "dark" else "light"

# ---------- palette ----------
if MODE == "light":
    BG = "#FFFFFF"; SURFACE = "#FFFFFF"; SURFACE2 = "#F5F3EE"; BORDER = "#E3DECF"      # pure white, warm ivory fields, soft hairlines
    TEXT = "#111827"; MUTED = "#6B6F7B"; ACCENT = "#1F2A44"; ACCENT_DEEP = "#121A2E"; ACCENT_SOFT = "#9C7A2E"   # deep navy + antique gold
    GREEN = "#1B7F5C"; RED = "#B83A3A"
    OPTION_BG = "#FBFAF7"; FIELD_FOCUS = "#FFFFFF"
else:
    BG = "#0B1020"          # window (same as the splash screen colour)
    SURFACE = "#121A30"     # cards, panels, dialogs
    SURFACE2 = "#1A2340"    # neutral buttons, fields
    BORDER = "#2A3558"      # hairlines
    TEXT = "#EEF2FF"
    MUTED = "#94A3C4"
    ACCENT = "#3B73F2"
    ACCENT_DEEP = "#1E40AF"
    ACCENT_SOFT = "#9DB8FF"  # section titles on dark
    GREEN = "#0E9F6E"
    RED = "#DC4A4F"
    OPTION_BG = "#18213D"; FIELD_FOCUS = "#0F1730"
GREY = SURFACE2          # "neutral" button colour used all over the app: drawn as an outlined (ghost) button

TEXT_RGBA = H(TEXT)
MUTED_RGBA = H(MUTED)
ACCENT_SOFT_RGBA = H(ACCENT_SOFT)

TRANSP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transparent.png")   # 1px transparent texture
_HAS_T = os.path.exists(TRANSP)


def _rgb(c):
    return tuple(round(x, 3) for x in list(c)[:3])


def _lift(c, k=1.25, add=.05):
    c = list(c)
    return [min(1, v * k + add) for v in c[:3]] + [c[3] if len(c) > 3 else 1]


def paint(widget, fill, radius=12, border=None, corners=None):
    """Draw a rounded card behind `widget` (canvas.before), kept in sync with its pos/size.
    Returns (fill_colour, border_colour) instructions so callers can recolour them later."""
    r = corners if corners else [dp(radius)]
    try:
        with widget.canvas.before:
            fc = Color(*(H(fill) if isinstance(fill, str) else fill))
            rect = RoundedRectangle(pos=widget.pos, size=widget.size, radius=r)
            bc = Color(*(H(border) if isinstance(border, str) else (border or (0, 0, 0, 0))))
            ln = Line(rounded_rectangle=(widget.x, widget.y, widget.width, widget.height, r[0]), width=1)
    except Exception:
        return None, None

    def upd(*a):
        try:
            rect.pos = widget.pos; rect.size = widget.size
            ln.rounded_rectangle = (widget.x + .5, widget.y + .5, max(0, widget.width - 1), max(0, widget.height - 1), r[0])
        except Exception:
            pass
    widget.bind(pos=upd, size=upd)
    return fc, bc


# ---------- buttons ----------
class RoundBtn(Button):
    """Flat rounded button. The colour is the normal `background_color` (theme code keeps working).
    A button whose colour is GREY is drawn as a quiet outlined button; everything else is a solid pill."""
    RADIUS = 13

    def __init__(self, **kw):
        if _HAS_T: kw["background_normal"] = TRANSP; kw["background_down"] = TRANSP
        else: kw.setdefault("background_normal", ""); kw.setdefault("background_down", "")
        super().__init__(**kw)
        with self.canvas.before:
            self._c = Color(*self.background_color)
            self._r = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(self.RADIUS)])
            self._bc = Color(0, 0, 0, 0)
            self._ln = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(self.RADIUS)), width=1)
        self.bind(pos=self._upd, size=self._upd, state=self._upd, background_color=self._upd, disabled=self._upd)
        self._upd()

    def _upd(self, *a):
        try:
            self._r.pos = self.pos; self._r.size = self.size
            rad = dp(self.RADIUS)
            self._ln.rounded_rectangle = (self.x + .5, self.y + .5, max(0, self.width - 1), max(0, self.height - 1), rad)
            c = list(self.background_color)
            ghost = _rgb(c) == _rgb(H(GREY))
            down = self.state == "down"
            if ghost:
                self._bc.rgba = H(ACCENT) if down else H(BORDER)
                self.color = TEXT_RGBA
                if down: c = _lift(c, 1.25, .04)
            else:
                self._bc.rgba = (0, 0, 0, 0)
                if down: c = _lift(c, 1.18, .07)
            if self.disabled: c = c[:3] + [c[3] * .45]
            self._c.rgba = c
        except Exception:
            pass


class ToggleButton(_ToggleButton):
    """Chip-style toggle: quiet when off, accent when on."""
    def __init__(self, **kw):
        if _HAS_T: kw["background_normal"] = TRANSP; kw["background_down"] = TRANSP
        super().__init__(**kw)
        with self.canvas.before:
            self._c = Color(*H(SURFACE2)); self._r = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(13)])
            self._bc = Color(*H(BORDER)); self._ln = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(13)), width=1)
        self.bind(pos=self._upd, size=self._upd, state=self._upd, disabled=self._upd); self._upd()

    def _upd(self, *a):
        try:
            self._r.pos = self.pos; self._r.size = self.size
            self._ln.rounded_rectangle = (self.x + .5, self.y + .5, max(0, self.width - 1), max(0, self.height - 1), dp(13))
            on = self.state == "down"
            self._c.rgba = H(ACCENT) if on else H(SURFACE2)
            self._bc.rgba = H(ACCENT_SOFT) if on else H(BORDER)
            self.color = (1, 1, 1, 1) if on else TEXT_RGBA
            if self.disabled: self._c.a = .4
        except Exception:
            pass


# ---------- text fields ----------
class TextInput(_TextInput):
    """Dark rounded field with an accent outline while it has focus."""
    def __init__(self, **kw):
        if _HAS_T: kw.setdefault("background_normal", TRANSP); kw.setdefault("background_active", TRANSP)
        kw.setdefault("background_color", (0, 0, 0, 0))
        kw.setdefault("foreground_color", TEXT_RGBA)
        kw.setdefault("hint_text_color", (.58, .64, .77, .75) if MODE == "dark" else (.45, .47, .53, .8))
        kw.setdefault("cursor_color", H(ACCENT_SOFT))
        kw.setdefault("selection_color", (.23, .45, .95, .38) if MODE == "dark" else (.61, .48, .18, .30))
        kw.setdefault("disabled_foreground_color", (.58, .64, .77, .6))
        if "padding" not in kw and "padding_x" not in kw: kw["padding_x"] = [dp(12), dp(12)]
        super().__init__(**kw)
        with self.canvas.before:
            self._fc = Color(*H(SURFACE2)); self._fr = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(12)])
            self._bc = Color(*H(BORDER)); self._ln = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(12)), width=1)
        self.bind(pos=self._upd, size=self._upd, focus=self._upd, disabled=self._upd); self._upd()

    def _upd(self, *a):
        try:
            self._fr.pos = self.pos; self._fr.size = self.size
            self._ln.rounded_rectangle = (self.x + .5, self.y + .5, max(0, self.width - 1), max(0, self.height - 1), dp(12))
            self._bc.rgba = H(ACCENT) if self.focus else H(BORDER)
            self._ln.width = 1.6 if self.focus else 1
            self._fc.rgba = H(FIELD_FOCUS) if self.focus else H(SURFACE2)
        except Exception:
            pass


# ---------- drop-downs ----------
class SpinnerOption(_SpinnerOption):
    def __init__(self, **kw):
        if _HAS_T: kw["background_normal"] = TRANSP; kw["background_down"] = TRANSP
        kw.setdefault("background_color", H(OPTION_BG))
        kw.setdefault("color", TEXT_RGBA)
        super().__init__(**kw)
        with self.canvas.before:
            self._c = Color(*H(OPTION_BG)); self._r = Rectangle(pos=self.pos, size=self.size)
            self._hc = Color(*H(BORDER)); self._h = Rectangle(pos=self.pos, size=(self.width, 1))
        self.bind(pos=self._upd, size=self._upd, state=self._upd); self._upd()

    def _upd(self, *a):
        try:
            self._r.pos = self.pos; self._r.size = self.size
            self._h.pos = self.pos; self._h.size = (self.width, 1)
            self._c.rgba = H(ACCENT_DEEP) if self.state == "down" else H(OPTION_BG)
        except Exception:
            pass


class Spinner(_Spinner):
    """Closed drop-down looks like a field with a small arrow (drawn on the left, the app is right-to-left)."""
    def __init__(self, **kw):
        if _HAS_T: kw["background_normal"] = TRANSP; kw["background_down"] = TRANSP
        kw.setdefault("color", TEXT_RGBA)
        super().__init__(**kw)
        with self.canvas.before:
            self._c = Color(*H(SURFACE2)); self._r = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(12)])
            self._bc = Color(*H(BORDER)); self._ln = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(12)), width=1)
        with self.canvas.after:
            self._ac = Color(*H(MUTED)); self._tri = Triangle(points=[0, 0, 0, 0, 0, 0])
        self.bind(pos=self._upd, size=self._upd, state=self._upd); self._upd()

    def _upd(self, *a):
        try:
            self._r.pos = self.pos; self._r.size = self.size
            self._ln.rounded_rectangle = (self.x + .5, self.y + .5, max(0, self.width - 1), max(0, self.height - 1), dp(12))
            self._bc.rgba = H(ACCENT) if self.state == "down" else H(BORDER)
            cx, cy, s = self.x + dp(18), self.center_y, dp(5)
            self._tri.points = [cx - s, cy + s * .5, cx + s, cy + s * .5, cx, cy - s * .6]
        except Exception:
            pass


# ---------- slider / dialogs ----------
class Slider(_Slider):
    def __init__(self, **kw):
        kw.setdefault("value_track", True)
        kw.setdefault("value_track_color", H(ACCENT))
        kw.setdefault("value_track_width", dp(3))
        kw.setdefault("cursor_size", (dp(26), dp(26)))
        super().__init__(**kw)


class Popup(_Popup):
    """Rounded dark dialog with an accent title rule and a dimmed backdrop."""
    def __init__(self, **kw):
        if _HAS_T: kw["background"] = TRANSP
        kw.setdefault("background_color", (0, 0, 0, 0))
        kw.setdefault("title_color", TEXT_RGBA)
        kw.setdefault("title_size", "17sp")
        kw.setdefault("separator_color", H(ACCENT))
        kw.setdefault("separator_height", dp(2))
        kw.setdefault("overlay_color", (0.02, 0.03, 0.08, .78 if MODE == "dark" else .45))
        super().__init__(**kw)
        paint(self, SURFACE, 22, BORDER)
