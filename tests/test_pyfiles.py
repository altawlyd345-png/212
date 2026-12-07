import hashlib, http.client, io, json, os, tempfile, unittest, zipfile
import pyfiles as PF, pyrun, mediaserver, transfer


def _w(path, data, mode="w"):
    with open(path, mode) as f: f.write(data)


def make_zip(path, entries, symlink=None):
    with zipfile.ZipFile(path, "w") as z:
        for n, data in entries.items(): z.writestr(n, data)
        if symlink:
            zi = zipfile.ZipInfo(symlink); zi.external_attr = (0o120777 << 16); z.writestr(zi, "/etc/passwd")


class PathSafety(unittest.TestCase):
    def test_safe_rel(self):
        self.assertEqual(PF.safe_rel("pkg\\mod.py"), "pkg/mod.py")
        for bad in ("../x.py", "a/../../x", "/etc/passwd", "C:\\x.py", "", None, "a\x00b"):
            self.assertIsNone(PF.safe_rel(bad), bad)

    def test_safe_proj(self):
        self.assertEqual(PF.safe_proj("my proj"), "my_proj")
        self.assertNotIn("/", PF.safe_proj("../../etc"))
        self.assertIsNone(PF.safe_proj("///"))


class Zip(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.d = self.t.name
    def tearDown(self): self.t.cleanup()

    def test_extract_and_replace(self):
        z = os.path.join(self.d, "a.zip"); make_zip(z, {"main.py": "print(1)", "pkg/util.py": "X=1"})
        self.assertTrue(PF.extract_zip(os.path.join(self.d, "p"), "demo", z)[0])
        self.assertTrue(os.path.isfile(os.path.join(self.d, "p", "demo", "pkg", "util.py")))
        make_zip(z, {"other.py": "1"}); PF.extract_zip(os.path.join(self.d, "p"), "demo", z)
        self.assertFalse(os.path.exists(os.path.join(self.d, "p", "demo", "main.py")))      # replaced, not merged

    def test_zip_slip_rejected_and_old_project_kept(self):
        py = os.path.join(self.d, "p"); z = os.path.join(self.d, "a.zip")
        make_zip(z, {"main.py": "1"}); PF.extract_zip(py, "demo", z)
        make_zip(z, {"ok.py": "1", "../evil.py": "x"})
        ok, msg = PF.extract_zip(py, "demo", z)
        self.assertFalse(ok); self.assertTrue(os.path.isfile(os.path.join(py, "demo", "main.py")))
        self.assertFalse(os.path.exists(os.path.join(self.d, "evil.py")))

    def test_symlink_entries_skipped(self):
        py = os.path.join(self.d, "p"); z = os.path.join(self.d, "a.zip")
        make_zip(z, {"main.py": "1"}, symlink="link.py"); PF.extract_zip(py, "demo", z)
        self.assertFalse(os.path.lexists(os.path.join(py, "demo", "link.py")))

    def test_bad_zip_and_empty(self):
        py = os.path.join(self.d, "p"); z = os.path.join(self.d, "a.zip")
        _w(z, b"not a zip", "wb"); self.assertFalse(PF.extract_zip(py, "demo", z)[0])
        make_zip(z, {}); self.assertFalse(PF.extract_zip(py, "demo", z)[0])

    def test_unzipped_size_cap_counts_real_bytes(self):
        old = PF.MAX_UNZIPPED; PF.MAX_UNZIPPED = 1000
        try:
            z = os.path.join(self.d, "a.zip"); make_zip(z, {"big.py": "a" * 5000})
            self.assertFalse(PF.extract_zip(os.path.join(self.d, "p"), "demo", z)[0])
        finally: PF.MAX_UNZIPPED = old

    def test_resolve_entry(self):
        py = os.path.join(self.d, "p"); z = os.path.join(self.d, "a.zip")
        make_zip(z, {"myproj/main.py": "1", "myproj/a/x.py": "1", "myproj/b/x.py": "1"}); PF.extract_zip(py, "demo", z)
        self.assertTrue(PF.resolve_entry(py, "demo", "main.py")[0].endswith("main.py"))      # found below the zipped folder
        self.assertIsNone(PF.resolve_entry(py, "demo", "x.py")[0])                          # ambiguous
        self.assertIsNone(PF.resolve_entry(py, "demo", "../../etc/passwd")[0])
        self.assertIsNone(PF.resolve_entry(py, "nope", "main.py")[0])


class ProjectRun(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.d = self.t.name
    def tearDown(self): self.t.cleanup()

    def test_imports_work_and_reupload_is_reimported(self):
        py = os.path.join(self.d, "p"); z = os.path.join(self.d, "a.zip")
        make_zip(z, {"main.py": "import helper\nprint(helper.V)", "helper.py": "V = 'one'"}); PF.extract_zip(py, "demo", z)
        root = PF.proj_dir(py, "demo"); path, _ = PF.resolve_entry(py, "demo", "main.py")
        with open(path, encoding="utf-8") as f: src = f.read()
        self.assertEqual(pyrun.run(src, "main.py", 5, root, (root,))["out"].strip(), "one")
        make_zip(z, {"main.py": "import helper\nprint(helper.V)", "helper.py": "V = 'two'"}); PF.extract_zip(py, "demo", z)
        self.assertEqual(pyrun.run(src, "main.py", 5, root, (root,))["out"].strip(), "two")
        import sys; self.assertNotIn(root, sys.path)


class Server(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.py = os.path.join(self.t.name, "py")
        self.srv = mediaserver.start(0, "tok", os.path.join(self.t.name, "m"), lambda: "[]", lambda u: None, py_dir=self.py)
        self.port = self.srv.server_address[1]
    def tearDown(self): self.srv.shutdown(); self.srv.server_close(); self.t.cleanup()

    def test_upload_py_then_zip_via_client(self):
        f = os.path.join(self.t.name, "big.py"); _w(f, "print('x')\n" * 200000)           # ~2.4 MB, over the BLE cap
        r = transfer.upload_pyproject("127.0.0.1", self.port, "tok", "demo", f, "big.py")
        self.assertTrue(r["ok"]); self.assertTrue(os.path.isfile(os.path.join(self.py, "demo", "big.py")))
        z = os.path.join(self.t.name, "p.zip"); make_zip(z, {"main.py": "print(1)", "pkg/__init__.py": ""})
        self.assertTrue(transfer.upload_pyproject("127.0.0.1", self.port, "tok", "demo", z)["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.py, "demo", "big.py")))                      # zip replaces the project
        self.assertTrue(os.path.isfile(os.path.join(self.py, "demo", "pkg", "__init__.py")))

    def test_wrong_token_and_traversal_and_bad_hash(self):
        f = os.path.join(self.t.name, "a.py"); _w(f, "1")
        with self.assertRaises(Exception): transfer.upload_pyproject("127.0.0.1", self.port, "WRONG", "demo", f)
        with self.assertRaises(RuntimeError): transfer.upload_pyproject("127.0.0.1", self.port, "tok", "demo", f, "../../evil.py")
        self.assertFalse(os.path.exists(os.path.join(self.t.name, "evil.py")))
        c = http.client.HTTPConnection("127.0.0.1", self.port); c.putrequest("POST", "/pyfile?t=tok&proj=demo&rel=a.py&sha256=" + "0" * 64)
        c.putheader("Content-Length", "1"); c.endheaders(); c.send(b"1"); self.assertEqual(c.getresponse().status, 422)

    def test_list_and_clear(self):
        f = os.path.join(self.t.name, "a.py"); _w(f, "1")
        transfer.upload_pyproject("127.0.0.1", self.port, "tok", "demo", f)
        def call(m, p):
            c = http.client.HTTPConnection("127.0.0.1", self.port); c.request(m, p, headers={"Content-Length": "0"}); r = c.getresponse(); return json.loads(r.read())
        self.assertEqual(call("GET", "/pylist?t=tok")["projects"], ["demo"])
        self.assertEqual(call("GET", "/pylist?t=WRONG").get("error"), "token")
        call("POST", "/pyclear?t=tok&proj=demo"); self.assertEqual(PF.list_projects(self.py), [])


if __name__ == "__main__":
    unittest.main()
