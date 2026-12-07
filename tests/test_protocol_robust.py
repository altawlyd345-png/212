import unittest

import protocol as P


class FakeClock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t


def packets_for(type_, data, chunk=24):
    env = P.encode(type_, data)
    return P.fragment(env, chunk)


class ReassemblerTests(unittest.TestCase):
    def test_roundtrip_in_order(self):
        r = P.Reassembler()
        out = None
        for p in packets_for("apply_text", {"text": "x" * 500}):
            out = r.feed(p) or out
        self.assertEqual(out["t"], "apply_text")
        self.assertEqual(out["d"]["text"], "x" * 500)

    def test_out_of_order_fragments(self):
        r = P.Reassembler()
        pk = packets_for("apply_text", {"text": "مرحبا " * 60})
        out = None
        for p in reversed(pk):
            out = r.feed(p) or out
        self.assertIsNotNone(out)
        self.assertEqual(out["d"]["text"], "مرحبا " * 60)

    def test_duplicate_fragments_do_not_break_message(self):
        r = P.Reassembler()
        pk = packets_for("ping", {"n": 1})
        out = None
        for p in pk + pk:
            out = r.feed(p) or out
        self.assertEqual(out["t"], "ping")

    def test_incomplete_message_is_evicted_after_inactivity(self):
        clk = FakeClock()
        r = P.Reassembler(max_age=5.0, clock=clk)
        pk = packets_for("apply_text", {"text": "y" * 300})
        r.feed(pk[0])
        self.assertEqual(len(r.buf), 1)
        clk.t = 10.0
        r.feed(b"")                      # any feed runs the cleanup
        self.assertEqual(len(r.buf), 0)
        out = None
        for p in pk[1:]:
            out = r.feed(p) or out
        self.assertIsNone(out)           # the rest alone cannot complete the evicted message

    def test_slow_transfer_is_not_evicted_while_fragments_keep_coming(self):
        clk = FakeClock()
        r = P.Reassembler(max_age=2.5, clock=clk)
        pk = packets_for("apply_text", {"text": "z" * 400})
        out = None
        for p in pk:                     # 1 s between fragments: total time > max_age, but no gap > max_age
            out = r.feed(p) or out
            clk.t += 1.0
        self.assertIsNotNone(out)

    def test_total_mismatch_restarts_entry(self):
        r = P.Reassembler()
        a = packets_for("ping", {"n": 1})
        bogus = P.struct.pack(">HHH", int.from_bytes(a[0][:2], "big"), 0, 7) + b"junk"
        r.feed(bogus)
        out = None
        for p in a:
            out = r.feed(p) or out
        self.assertEqual(out["t"], "ping")

    def test_bad_indices_rejected(self):
        r = P.Reassembler()
        self.assertIsNone(r.feed(P.struct.pack(">HHH", 1, 5, 2) + b"x"))   # idx >= total
        self.assertIsNone(r.feed(P.struct.pack(">HHH", 1, 0, 0) + b"x"))   # total 0
        self.assertIsNone(r.feed(P.struct.pack(">HHH", 1, 0, 60000) + b"x"))  # absurd total
        self.assertEqual(len(r.buf), 0)

    def test_crc_failure_returns_none(self):
        r = P.Reassembler()
        pk = packets_for("ping", {"n": 1})
        corrupt = pk[0][:-1] + bytes([pk[0][-1] ^ 0xFF])
        self.assertIsNone(r.feed(corrupt))

    def test_pending_cap(self):
        r = P.Reassembler(max_pending=5)
        for i in range(40):
            r.feed(P.struct.pack(">HHH", i, 0, 2) + b"partial")
        self.assertLessEqual(len(r.buf), 5)


class BoundedSetTests(unittest.TestCase):
    def test_forgets_oldest(self):
        s = P.BoundedSet(limit=3)
        for x in ["a", "b", "c", "d"]:
            s.add(x)
        self.assertNotIn("a", s)
        self.assertIn("d", s)
        self.assertEqual(len(s), 3)

    def test_recent_reuse_keeps_entry(self):
        s = P.BoundedSet(limit=2)
        s.add("a"); s.add("b"); s.add("a"); s.add("c")
        self.assertIn("a", s)
        self.assertNotIn("b", s)


if __name__ == "__main__":
    unittest.main()
