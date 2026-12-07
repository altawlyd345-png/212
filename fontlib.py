"""Fonts bundled inside the app (all verified to contain joined Arabic forms + Latin). Shared by Sender and Receiver
so a font name chosen on the Sender always exists on the Receiver."""
import os
HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG = (("DejaVu Bold", "DejaVuSans-Bold.ttf"),
           ("DejaVu Condensed", "DejaVuSansCondensed.ttf"),
           ("DejaVu Condensed Bold", "DejaVuSansCondensed-Bold.ttf"),
           ("DejaVu Mono", "DejaVuSansMono.ttf"),
           ("DejaVu Mono Bold", "DejaVuSansMono-Bold.ttf"),
           # English (Latin) only: Arabic letters in these fonts show as boxes, so use them for English text layers
           ("EN Serif", "DejaVuSerif.ttf"),
           ("EN Serif Bold", "DejaVuSerif-Bold.ttf"),
           ("EN Serif Italic", "DejaVuSerif-Italic.ttf"),
           ("EN Sans Italic", "DejaVuSans-Oblique.ttf"),
           ("EN Arial", "LiberationSans-Regular.ttf"),
           ("EN Arial Bold", "LiberationSans-Bold.ttf"),
           ("EN Arial Narrow", "LiberationSansNarrow-Regular.ttf"),
           ("EN Times", "LiberationSerif-Regular.ttf"),
           ("EN Times Bold", "LiberationSerif-Bold.ttf"),
           ("EN Courier", "LiberationMono-Regular.ttf"),
           ("Amiri", "Amiri-Regular.ttf"),
           ("Noto Naskh", "NotoNaskhArabic-Regular.ttf"))

def bundled():
    out = {}
    for name, f in CATALOG:
        p = os.path.join(HERE, "fonts", f)
        if os.path.isfile(p): out[name] = p
    return out
