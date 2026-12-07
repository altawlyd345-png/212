"""Resumable HTTP upload client (no Kivy). Continues from the byte the Receiver already holds."""
import hashlib, http.client, json, os, time
from urllib.parse import quote

class Cancelled(Exception):
    """Raised by the progress callback to stop an upload on purpose (never retried)."""


def _get(ip, port, path, timeout=20):
    c = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        c.request("GET", path); r = c.getresponse(); return r.status, json.loads(r.read() or b"{}")
    finally:
        c.close()

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def upload_resumable(ip, port, token, path, progress=None, retries=3, chunk=262144, sleep=time.sleep):
    size = os.path.getsize(path); name = os.path.basename(path)
    digest = sha256_file(path)
    q = "t=%s&name=%s&size=%d&sha256=%s" % (token, quote(name), size, digest)
    last_err = None
    for attempt in range(retries + 1):
        try:
            status, d = _get(ip, port, "/has?" + q)
            if status != 200: raise RuntimeError("receiver /has HTTP %s: %s" % (status, d))
            if d.get("has") and d.get("sha256", digest) == digest: return d["name"]
            offset = int(d.get("partial", 0) or 0)
            c = http.client.HTTPConnection(ip, port, timeout=30)
            try:
                c.putrequest("POST", "/upload?%s&offset=%d" % (q, offset))
                c.putheader("Content-Length", str(size - offset)); c.endheaders()
                sent = offset
                with open(path, "rb") as f:
                    f.seek(offset)
                    while True:
                        b = f.read(chunk)
                        if not b: break
                        c.send(b); sent += len(b)
                        if progress: progress(sent, size)
                r = c.getresponse(); raw = r.read()
                try: body = json.loads(raw or b"{}")
                except ValueError: body = {"error": "invalid receiver response"}
                if r.status not in (200, 202): body.setdefault("error", "HTTP %d" % r.status)
            finally:
                c.close()
            if body.get("done") and "name" in body: return body["name"]
            last_err = body.get("error", "incomplete")
        except Cancelled:
            raise
        except (OSError, http.client.HTTPException, ValueError) as e:
            last_err = e
        sleep(min(8, 1 + attempt * 2))
    raise RuntimeError("upload failed: %s" % last_err)


def upload_pyproject(ip, port, token, proj, path, rel=None, progress=None, timeout=60):
    """Send one .py file (kept at `rel`) or a .zip (replaces the whole project) to the Receiver. -> response dict. Raises on failure."""
    size = os.path.getsize(path); digest = sha256_file(path)
    is_zip = path.lower().endswith(".zip")
    q = "t=%s&proj=%s&sha256=%s" % (token, quote(proj), digest)
    if not is_zip: q += "&rel=" + quote(rel or os.path.basename(path))
    c = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        c.putrequest("POST", ("/pyzip?" if is_zip else "/pyfile?") + q)
        c.putheader("Content-Length", str(size)); c.endheaders()
        sent = 0
        with open(path, "rb") as f:
            while True:
                b = f.read(65536)
                if not b: break
                c.send(b); sent += len(b)
                if progress: progress(sent, size)
        r = c.getresponse(); raw = r.read()
        try: body = json.loads(raw or b"{}")
        except ValueError: body = {"error": "invalid receiver response"}
        if r.status != 200 or not body.get("ok"):
            raise RuntimeError(str(body.get("result") or body.get("error") or "HTTP %d" % r.status))
        return body
    finally:
        c.close()
