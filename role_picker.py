"""First start: choose what this phone is (runs on import, like the two apps)."""
import os
from kivy.app import App
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex as H
import role
import theme as TH
from theme import RoundBtn
from protocol import shape

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "DejaVuSans.ttf")
FONT = TH.pick_font(FONT)
F = {"font_name": FONT} if os.path.exists(FONT) else {}


def _lab(text, size, color, h=None, **kw):
    l = Label(text=shape(text), font_size=size, color=color, halign="center", valign="middle", **F, **kw)
    l.bind(size=lambda i, v: setattr(i, "text_size", v))
    if h: l.size_hint_y = None; l.height = dp(h)
    return l


class BigBtn(RoundBtn):
    RADIUS = 20


class Picker(App):
    title = "WALIBRA"

    def build(self):
        Window.clearcolor = H(TH.BG)
        root = BoxLayout(orientation="vertical", padding=[dp(24), dp(40), dp(24), dp(28)], spacing=dp(14))
        root.add_widget(Widget(size_hint_y=.25))
        root.add_widget(_lab("WALIBRA", "34sp", TH.ACCENT_SOFT_RGBA, 56))
        root.add_widget(_lab("ماذا يكون هذا الجهاز؟", "18sp", TH.TEXT_RGBA, 34))
        root.add_widget(Widget(size_hint_y=None, height=dp(14)))
        for key, name, sub, col in (("sender", "المرسل", "جهاز التحكم: صمّم المحتوى وأرسله", TH.ACCENT),
                                    ("receiver", "المستقبل", "شاشة العرض: تستقبل المحتوى وتعرضه", TH.GREEN)):
            b = BigBtn(text=shape(name) + "\n[size=13sp]" + shape(sub) + "[/size]", markup=True, font_size="21sp",
                         background_color=H(col), size_hint_y=None, height=dp(96), halign="center", valign="middle", **F)
            b.bind(on_release=lambda i, k=key: self.choose(k))
            root.add_widget(b)
        root.add_widget(Widget())
        root.add_widget(_lab("يمكنك تغيير الدور لاحقاً من الإعدادات", "13sp", TH.MUTED_RGBA, 30))
        return root

    def choose(self, key):
        role.set_role(key)
        role.restart_app()


Picker().run()
