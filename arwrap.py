"""Arabic line wrapping that keeps the reading order.
Shaping + bidi reverses a whole line visually; if Kivy then wraps that already-reversed line, the FIRST row shows the
END of the sentence (the text seems to run from bottom to top). So: wrap the logical text first, shape each row after."""
from protocol import shape

_CL = [None]

def _measure(s, font_name, font_size):
    try:
        from kivy.core.text import Label as CoreLabel
        c = _CL[0]
        if c is None: c = _CL[0] = CoreLabel()
        c.options["font_name"] = font_name or "Roboto"; c.options["font_size"] = float(font_size)
        return c.get_extents(s)[0]
    except Exception:
        return len(s) * font_size * 0.55

def wrap_shape(text, width, font_name, font_size):
    out = []
    for para in str(text).split("\n"):
        cur = ""
        for w in para.split(" "):
            t = (cur + " " + w) if cur else w
            if cur and _measure(shape(t), font_name, font_size) > width:
                out.append(cur); cur = w
            else:
                cur = t
        out.append(cur)
    return "\n".join(shape(r) for r in out)
