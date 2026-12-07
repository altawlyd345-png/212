"""Letter-by-letter and word-by-word text reveal, shared by the Sender preview and the Receiver.

Why this exists
---------------
The reveal used to shape the PREFIX of the text on every step (shape(text[:n])). python-bidi picks the
paragraph direction from the first strong character of that prefix. While the first characters were neutral
(digits, spaces, punctuation, a leading quote) the direction flipped, the whole line re-ordered, and joined
Arabic letters changed their shape. The text appeared "out of order".

The fix: lay out the FULL text once, and draw the part that is not revealed yet fully transparent.
Layout never moves, Arabic keeps its final joined forms, and the order is the final order from frame one.
"""
import re
from protocol import shape

HIDE_OPEN = "[color=00000000]"
HIDE_CLOSE = "[/color]"
_AR = re.compile("[\u0600-\u06FF]")
_HIDDEN_TAGS = re.compile(r"\[/?color[^\]]*\]")


def esc(s):
    """Kivy markup escape (same rules as kivy.utils.escape_markup)."""
    return s.replace("&", "&amp;").replace("[", "&bl;").replace("]", "&br;")


def has_arabic(s):
    return bool(_AR.search(s))


def reveal_steps(text, kind):
    """How many reveal steps the text needs: non-newline characters (typewriter) or words (word)."""
    if kind == "typewriter":
        return len(str(text).replace("\n", ""))
    return len(str(text).split())


def reveal_markup(full, kind, n, mk=esc):
    """The WHOLE text as Kivy markup, with everything after the first n characters/words fully transparent.

    Arabic words are shaped one token at a time (joining never crosses a space) and each line is put in
    visual order, so the first logical letter sits at the right end of an Arabic word.
    `mk` escapes a run of text for markup (the Sender passes its emoji-aware escaper).
    """
    left = n
    lines = []
    for line in str(full).split("\n"):
        rtl = has_arabic(line)
        toks = []
        for t in re.split(r"( +)", line):
            if t == "":
                continue
            if t.strip() == "":
                if kind == "typewriter":              # spaces are steps too: hidden until the reveal reaches them
                    r = min(len(t), max(left, 0))
                    left -= r
                    toks.append(mk(t[:r]) + ((HIDE_OPEN + mk(t[r:]) + HIDE_CLOSE) if r < len(t) else ""))
                else:                                 # word mode: spaces appear with the words around them
                    toks.append(mk(t))
                continue
            c = len(t)
            if kind == "typewriter":
                r = min(c, max(left, 0))
                left -= r
            else:
                r = c if left > 0 else 0
                left -= 1
            sh = shape(t)
            m = len(sh) if r >= c else (-(-r * len(sh) // c) if r > 0 else 0)
            word_rtl = has_arabic(t)
            if word_rtl:                              # logical start sits at the right end of the shaped word
                hid, vis = sh[:len(sh) - m], sh[len(sh) - m:]
            else:
                vis, hid = sh[:m], sh[m:]
            hid_m = (HIDE_OPEN + mk(hid) + HIDE_CLOSE) if hid else ""
            toks.append(hid_m + mk(vis) if word_rtl else mk(vis) + hid_m)
        lines.append("".join(reversed(toks) if rtl else toks))
    return "\n".join(lines)


def visible_text(markup):
    """Test helper: what the viewer sees (hidden spans removed, escapes undone), in draw order."""
    if markup is None:
        return ""
    s = re.sub(r"\[color=00000000\].*?\[/color\]", "", markup)
    return s.replace("&bl;", "[").replace("&br;", "]").replace("&amp;", "&")
