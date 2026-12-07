import re
import unittest

import textreveal as TR
from protocol import shape

try:
    import arabic_reshaper  # noqa: F401
    import bidi  # noqa: F401
    HAS_SHAPING = True
except Exception:
    HAS_SHAPING = False


def layout_length(markup):
    """Total characters laid out, hidden or not, ignoring tags. Must not change while the text reveals."""
    return len(re.sub(r"\[/?color[^\]]*\]", "", markup))


class TypewriterTests(unittest.TestCase):
    def test_reveals_in_order_latin(self):
        full = "Hello world"
        self.assertEqual(TR.visible_text(TR.reveal_markup(full, "typewriter", 0)), "")
        self.assertEqual(TR.visible_text(TR.reveal_markup(full, "typewriter", 3)), "Hel")
        self.assertEqual(TR.visible_text(TR.reveal_markup(full, "typewriter", 11)), full)

    def test_each_step_extends_previous(self):
        full = "abc def"
        prev = ""
        for n in range(TR.reveal_steps(full, "typewriter") + 1):
            cur = TR.visible_text(TR.reveal_markup(full, "typewriter", n))
            self.assertTrue(cur.startswith(prev))
            prev = cur
        self.assertEqual(prev, full)

    def test_layout_never_changes_while_revealing(self):
        full = "مرحبا بكم, Hello 123\nسطر ثان"
        lengths = {layout_length(TR.reveal_markup(full, "typewriter", n))
                   for n in range(TR.reveal_steps(full, "typewriter") + 3)}
        self.assertEqual(len(lengths), 1)

    def test_steps_ignore_newlines(self):
        self.assertEqual(TR.reveal_steps("ab\ncd", "typewriter"), 4)
        self.assertEqual(TR.visible_text(TR.reveal_markup("ab\ncd", "typewriter", 3)), "ab\nc")

    def test_markup_characters_are_escaped(self):
        full = "a[b]&c"
        self.assertEqual(TR.visible_text(TR.reveal_markup(full, "typewriter", 6)), full)

    def test_neutral_start_does_not_change_later_layout(self):
        # Digits and spaces at the start used to flip the direction of the whole prefix.
        full = "123 مرحبا"
        steps = TR.reveal_steps(full, "typewriter")
        first = TR.reveal_markup(full, "typewriter", 3)
        last = TR.reveal_markup(full, "typewriter", steps)
        self.assertEqual(layout_length(first), layout_length(last))

    @unittest.skipUnless(HAS_SHAPING, "arabic-reshaper / python-bidi not installed here")
    def test_arabic_first_letter_is_rightmost_glyph(self):
        word = "سلام"
        sh = shape(word)
        self.assertEqual(TR.visible_text(TR.reveal_markup(word, "typewriter", 1)), sh[-1])


class WordTests(unittest.TestCase):
    def test_words_reveal_in_order(self):
        full = "one two three"
        self.assertEqual(TR.reveal_steps(full, "word"), 3)
        self.assertEqual(TR.visible_text(TR.reveal_markup(full, "word", 2)).split(), ["one", "two"])
        self.assertEqual(TR.visible_text(TR.reveal_markup(full, "word", 3)).split(), ["one", "two", "three"])

    def test_word_layout_stable(self):
        full = "one two three"
        lengths = {layout_length(TR.reveal_markup(full, "word", n)) for n in range(4)}
        self.assertEqual(len(lengths), 1)


if __name__ == "__main__":
    unittest.main()
