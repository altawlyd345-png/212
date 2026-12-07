"""Run a Python script inside the app (no Kivy, no subprocess: Android has no `python` executable).

- stdout/stderr are captured per thread (the app's own prints are untouched).
- A timeout stops the script by injecting an exception into its thread (works for ordinary Python loops).
- Output is capped so it always fits an acknowledgement.
Callers MUST only reach this after the pairing gate and the receiver's own "allow python" switch.
"""
import ctypes, io, sys, threading, time, traceback

MAX_CODE = 40000          # bytes of source (the encrypted BLE frame is capped at 60000 bytes in total)
MAX_OUT = 3500            # characters of output returned / displayed
DEFAULT_TIMEOUT = 15.0
MAX_TIMEOUT = 120.0


class _Timeout(BaseException):
    """Raised inside the script thread when the time limit is reached."""


class _Proxy(io.TextIOBase):
    """Routes writes to the buffer of the thread that is running a script; everything else goes to the real stream."""
    def __init__(self, real):
        self.real = real; self.bufs = {}
    def write(self, s):
        b = self.bufs.get(threading.get_ident())
        if b is None:
            return self.real.write(s) if self.real else len(s)
        room = MAX_OUT * 4 - b["n"]
        if room > 0:
            b["parts"].append(s[:room]); b["n"] += min(len(s), room)
        return len(s)
    def flush(self):
        try:
            if self.real: self.real.flush()
        except Exception: pass


_lock = threading.Lock()
_installed = [False]


def _install():
    if _installed[0]: return
    sys.stdout = _Proxy(sys.stdout); sys.stderr = _Proxy(sys.stderr); _installed[0] = True


def _kill(tid):
    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(tid), ctypes.py_object(_Timeout))


def _clip(text, limit=MAX_OUT):
    text = text.replace("\x00", "")
    return text if len(text) <= limit else text[:limit - 20] + "\n… (اقتُطع الناتج)"


def _purge(roots):
    """Forget modules loaded from the project folders so a re-uploaded file is really re-imported."""
    for k, m in list(sys.modules.items()):
        f = getattr(m, "__file__", None)
        if f and any(str(f).startswith(r + "/") or str(f).startswith(r + "\\") for r in roots): sys.modules.pop(k, None)


def run(code, name="script.py", timeout=DEFAULT_TIMEOUT, workdir=None, paths=(), limit=MAX_CODE):
    """-> {"ok": bool, "out": str, "secs": float, "timeout": bool}. Never raises."""
    if not isinstance(code, str) or not code.strip():
        return {"ok": False, "out": "لا يوجد كود للتنفيذ", "secs": 0.0, "timeout": False}
    if len(code.encode("utf-8")) > limit:
        return {"ok": False, "out": "الكود أكبر من الحد المسموح (%d بايت)" % limit, "secs": 0.0, "timeout": False}
    try: timeout = max(1.0, min(MAX_TIMEOUT, float(timeout)))
    except (TypeError, ValueError): timeout = DEFAULT_TIMEOUT
    paths = [p for p in paths if p]
    if not _lock.acquire(blocking=False):
        return {"ok": False, "out": "يوجد برنامج بايثون يعمل الآن، انتظر انتهاءه", "secs": 0.0, "timeout": False}
    try:
        _install()
        for p in reversed(paths):
            if p not in sys.path: sys.path.insert(0, p)
        _purge(paths)
        box = {"ok": True, "tid": None}
        buf = {"parts": [], "n": 0}

        def target():
            tid = threading.get_ident(); box["tid"] = tid
            sys.stdout.bufs[tid] = buf; sys.stderr.bufs[tid] = buf
            g = {"__name__": "__main__", "__file__": name}
            old_cwd = None
            try:
                if workdir:
                    import os; old_cwd = os.getcwd(); os.makedirs(workdir, exist_ok=True); os.chdir(workdir)
                exec(compile(code, name, "exec"), g)
            except _Timeout:
                box["ok"] = False; box["to"] = True
            except SystemExit as e:
                box["ok"] = e.code in (None, 0)
            except BaseException:
                box["ok"] = False
                buf["parts"].append(traceback.format_exc(limit=6)); buf["n"] += 1
            finally:
                if old_cwd:
                    import os
                    try: os.chdir(old_cwd)
                    except Exception: pass
                sys.stdout.bufs.pop(tid, None); sys.stderr.bufs.pop(tid, None)

        t0 = time.time()
        th = threading.Thread(target=target, daemon=True); th.start()
        th.join(timeout)
        timed_out = False
        if th.is_alive():
            timed_out = True
            for _ in range(20):                       # keep injecting until the thread really ends
                if box["tid"]: _kill(box["tid"])
                th.join(0.25)
                if not th.is_alive(): break
        out = _clip("".join(buf["parts"]))
        if timed_out:
            out = (out + "\n" if out else "") + "⏱ أُوقف البرنامج بعد %d ثانية" % int(timeout)
            box["ok"] = False
        return {"ok": bool(box["ok"]), "out": out, "secs": round(time.time() - t0, 2), "timeout": timed_out}
    finally:
        for p in paths:
            try: sys.path.remove(p)
            except ValueError: pass
        _purge(paths)
        _lock.release()
