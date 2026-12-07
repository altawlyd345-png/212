import unittest
import pyrun

class PyRunTests(unittest.TestCase):
    def test_prints_output(self):
        r = pyrun.run("print('hi'); print(2+3)")
        self.assertTrue(r["ok"]); self.assertEqual(r["out"].split(), ["hi", "5"])

    def test_exception_returns_traceback(self):
        r = pyrun.run("1/0")
        self.assertFalse(r["ok"]); self.assertIn("ZeroDivisionError", r["out"])

    def test_syntax_error(self):
        r = pyrun.run("def (")
        self.assertFalse(r["ok"]); self.assertIn("SyntaxError", r["out"])

    def test_timeout_stops_infinite_loop(self):
        r = pyrun.run("while True: pass", timeout=1)
        self.assertTrue(r["timeout"]); self.assertFalse(r["ok"]); self.assertLess(r["secs"], 6)

    def test_output_is_capped(self):
        r = pyrun.run("print('x' * 100000)")
        self.assertLessEqual(len(r["out"]), pyrun.MAX_OUT + 5)

    def test_empty_and_oversized_code(self):
        self.assertFalse(pyrun.run("  ")["ok"])
        self.assertFalse(pyrun.run("#" * (pyrun.MAX_CODE + 1))["ok"])

    def test_sys_exit_zero_is_ok(self):
        self.assertTrue(pyrun.run("import sys; sys.exit(0)")["ok"])

    def test_arabic_output(self):
        self.assertIn("مرحبا", pyrun.run("print('مرحبا')")["out"])

    def test_stdout_restored_for_other_threads(self):
        import sys
        pyrun.run("print(1)")
        sys.stdout.write("")   # must not raise

class PyRunTransportTests(unittest.TestCase):
    def test_max_size_code_fits_secure_frame_and_ble_fragments(self):
        import json
        from protocol import encode, fragment, Reassembler
        code = ("print('مرحبا \"x\"')\n" * 3000)[:pyrun.MAX_CODE]
        msg = json.dumps({"id": "a" * 12, "t": "run_py", "d": {"name": "t.py", "code": code, "timeout": 15, "show": 30, "display": True}},
                         ensure_ascii=False)
        import secure
        self.assertLessEqual(len(msg.encode("utf-8")), secure.MAX_PLAIN)
        env = encode("run_py", {"name": "t.py", "code": code})
        ra, got = Reassembler(), None
        for p in fragment(env, 185): got = ra.feed(p) or got
        self.assertEqual(got["d"]["code"], code)

if __name__ == "__main__":
    unittest.main()
