"""Storage for Python projects uploaded over Wi-Fi (no Kivy). Everything lives under one directory (py_dir/<project>/...).
Path safety: no absolute paths, no "..", no symlinks, hard caps on sizes and counts (zip bombs)."""
import hashlib, os, re, shutil, stat, tempfile, zipfile

MAX_FILE = 20 * 1024 * 1024          # one uploaded .py / data file
MAX_ZIP = 100 * 1024 * 1024          # the uploaded archive itself
MAX_UNZIPPED = 150 * 1024 * 1024     # real bytes after extraction (counted while copying, not trusted from the header)
MAX_ENTRIES = 3000
MAX_RUN_SOURCE = 5 * 1024 * 1024     # biggest entry script the receiver will compile


def safe_proj(name):
    n = re.sub(r"[^\w\-]", "_", str(name or ""), flags=re.UNICODE).strip("_")[:40]
    return n or None


def safe_rel(rel):
    """'a\\b/../c.py' -> None; 'pkg/mod.py' -> 'pkg/mod.py'."""
    if not isinstance(rel, str) or not rel or "\x00" in rel: return None
    r = rel.replace("\\", "/")
    if r.startswith("/") or re.match(r"^[A-Za-z]:", r): return None
    parts = [p for p in r.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts): return None
    return "/".join(parts)


def proj_dir(py_dir, proj):
    p = safe_proj(proj)
    return os.path.join(py_dir, p) if p else None


def _inside(root, path):
    root = os.path.realpath(root); path = os.path.realpath(path)
    return path == root or path.startswith(root + os.sep)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def save_file(py_dir, proj, rel, tmp_path):
    """Move an already-received temp file to py_dir/proj/rel (overwrites). -> (ok, message)."""
    root = proj_dir(py_dir, proj); rel = safe_rel(rel)
    if not root or not rel: return False, "اسم المشروع أو الملف غير صالح"
    dest = os.path.join(root, *rel.split("/"))
    if not _inside(root, dest): return False, "مسار غير مسموح"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    os.replace(tmp_path, dest)
    return True, rel


def extract_zip(py_dir, proj, zip_path):
    """Replace py_dir/proj with the archive's content. -> (ok, message). Leaves the old project untouched on failure."""
    root = proj_dir(py_dir, proj)
    if not root: return False, "اسم المشروع غير صالح"
    os.makedirs(py_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".new_", dir=py_dir)
    try:
        total = 0; count = 0
        with zipfile.ZipFile(zip_path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ENTRIES: return False, "الأرشيف يحتوي ملفات كثيرة (الحد %d)" % MAX_ENTRIES
            for info in infos:
                if info.is_dir(): continue
                if stat.S_ISLNK(info.external_attr >> 16): continue          # never create symlinks
                rel = safe_rel(info.filename)
                if not rel: return False, "الأرشيف يحتوي مساراً غير آمن: " + info.filename[:60]
                dest = os.path.join(tmp, *rel.split("/"))
                if not _inside(tmp, dest): return False, "مسار غير مسموح في الأرشيف"
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(info) as src, open(dest, "wb") as out:
                    while True:
                        b = src.read(1 << 16)
                        if not b: break
                        total += len(b)
                        if total > MAX_UNZIPPED: return False, "حجم الأرشيف بعد الفك كبير جداً"
                        out.write(b)
                count += 1
        if count == 0: return False, "الأرشيف فارغ"
        if os.path.isdir(root): shutil.rmtree(root)
        os.replace(tmp, root); tmp = None
        return True, "%d ملف" % count
    except zipfile.BadZipFile:
        return False, "ملف zip تالف"
    finally:
        if tmp: shutil.rmtree(tmp, ignore_errors=True)


def resolve_entry(py_dir, proj, entry):
    """-> (path, error). Exact relative path first; else a unique file with that name anywhere in the project."""
    root = proj_dir(py_dir, proj)
    if not root or not os.path.isdir(root): return None, "المشروع غير موجود على جهاز العرض"
    rel = safe_rel(entry or "main.py")
    if not rel: return None, "اسم الملف الرئيسي غير صالح"
    p = os.path.join(root, *rel.split("/"))
    if _inside(root, p) and os.path.isfile(p): return p, None
    base = rel.split("/")[-1]; hits = []
    for dp, _, fs in os.walk(root):
        if base in fs: hits.append(os.path.join(dp, base))
    if len(hits) == 1: return hits[0], None
    return None, ("الملف الرئيسي غير موجود: " + rel) if not hits else "يوجد أكثر من ملف بهذا الاسم؛ اكتب المسار الكامل"


def list_projects(py_dir):
    try: return sorted(n for n in os.listdir(py_dir) if os.path.isdir(os.path.join(py_dir, n)) and not n.startswith("."))
    except OSError: return []
