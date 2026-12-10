"""
The aircraft's documents (Spec 16 D11, §4.4): the Operators Manual (the
owner's own copy, never shipped: Spec 06 §1), service bulletins, a
propeller manual, earlier write-ups — read **in place** from the folders
the owner named in the aircraft record (`documents_dirs`), subfolders
walked. Nothing is copied. The investigator reads them a page at a time,
never whole.

The pager (§9 Q1):
- **PDF** — one page per PDF page, text as extracted by pypdf (optional
  dependency; without it a PDF lists but doesn't read). Page numbers are
  the PDF's own, 1-based, so a citation says "p. 47" of the file.
- **Markdown** — one page per heading section (`#`…`######`).
- **Plain text** — pages of about `TEXT_PAGE_CHARS` characters.

The index cache (`<data root>/cache/documents/`): `<file hash>/pages.json`
holds a file's extracted pages, so a manual is parsed once; a changed
file has a new hash and is indexed again; a hash no listed file has any
more is dropped. `index.json` remembers each path's size, mtime and hash
so an unchanged file isn't hashed again. Derived data, local, never
exported (and under the repo's never-commit rule).

`find` is case-insensitive with diacritics folded (F5): "hunt" finds
"Hunting", "regle" finds "règle".

Records (D20, Spec 16 v1.15): a CSV or XLSX file is read too, one record
per sheet (a CSV has one). The first row is reported as the sheet's
`columns`, exactly as found (blank and repeated headers kept, nothing
renamed); the rows below it are handed over as found, cell by cell as
text, paged at most `ROWS_PER_PAGE` rows and `MAX_CHARS_PER_READ`
characters (the columns included) at a time — a wide sheet's pages hold
fewer rows — each page saying which sheet rows it holds. EIS never decides which column is a date or what a row means —
that is the investigator's (D15). XLSX needs openpyxl (optional, as pypdf
is: without it a workbook lists but doesn't read); values are the cells'
stored values (a formula's last computed result; a date as ISO 8601),
not their display formatting. A sheet has no `find`.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import unicodedata
from pathlib import Path
from typing import Optional

TEXT_PAGE_CHARS = 3000
MAX_PAGES_PER_READ = 3
MAX_CHARS_PER_READ = 12000
MAX_FIND_MATCHES = 20
SNIPPET_CHARS = 240
SUFFIXES = {".pdf": "pdf", ".md": "markdown", ".markdown": "markdown", ".txt": "text", ".text": "text",
            ".csv": "csv", ".xlsx": "xlsx"}
SHEET_KINDS = ("csv", "xlsx")
ROWS_PER_PAGE = 50          # Spec 16 Q9: the pages-of-50 convention, at most
SAMPLE_ROWS = 3             # documents_list: a sheet's first rows, for discovery
MAX_SHEETS = 50             # sheets listed per workbook; the rest named in a note
MAX_CELL_CHARS = 2000       # a single cell longer than this is cut, and says so
NO_FOLDER = "no documents folder set for this aircraft — Settings → Aircraft → Documents folders"
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


class DocumentError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# The bench (eis.document) reads the cache but never writes it: its writes
# are confined to the study's files/ (Spec 16 §4.5).
READ_ONLY = False


def cache_root(data_root: Path) -> Path:
    return Path(data_root) / "cache" / "documents"


# ── The files ──────────────────────────────────────────────────────────────

def _labels(dirs: list[str]) -> list[str]:
    """A short, unique label per folder: its name (with a number if two share one)."""
    out: list[str] = []
    for d in dirs:
        base = Path(d).name or d
        label, k = base, 2
        while label in out:
            label, k = f"{base} ({k})", k + 1
        out.append(label)
    return out


def _walk(dirs: list[str], remote: Optional[dict] = None) -> tuple[list[dict], list[dict]]:
    """(files, folders): every PDF, Markdown, text, CSV and XLSX file under the
    folders, hidden ones skipped; a file's name is its path within its
    folder, prefixed by the folder's label when there are several.

    `remote` (Spec 17 §15.2): {folder path: [{rel, size, hash, fetch}]} —
    documents in the pilot's Google Drive not fetched to that folder yet.
    They list like the others (`in_drive: true`); opening one fetches it."""
    files, folders = [], []
    remote = remote or {}
    labels = _labels(dirs)
    for d, label in zip(dirs, labels):
        base = Path(d)
        ok = base.is_dir()
        folders.append({"path": str(base), "label": label, "reachable": ok})
        if not ok:
            continue
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(base)
            if not p.is_file() or any(part.startswith(".") for part in rel.parts):
                continue
            kind = SUFFIXES.get(p.suffix.lower())
            if kind is None:
                continue
            name = rel.as_posix() if len(dirs) == 1 else f"{label}/{rel.as_posix()}"
            files.append({"name": name, "path": p, "folder": str(base), "kind": kind})
        for v in remote.get(str(base), ()):
            p = base / v["rel"]
            kind = SUFFIXES.get(p.suffix.lower())
            if kind is None or p.is_file():
                continue
            name = v["rel"] if len(dirs) == 1 else f"{label}/{v['rel']}"
            files.append({"name": name, "path": p, "folder": str(base), "kind": kind, "in_drive": True,
                          "hash": v["hash"], "size": v.get("size"), "fetch": v["fetch"]})
    if remote:
        # Where a fetched copy would list: in its folder, in path order.
        order = {str(Path(d)): i for i, d in enumerate(dirs)}
        files.sort(key=lambda f: (order.get(f["folder"], 0), f["path"]))
    return files, folders


def _hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:32]


class _Index:
    """index.json: path → {size, mtime_ns, hash}."""

    def __init__(self, root: Path):
        self.root = root
        self.path = root / "index.json"
        try:
            self.paths = json.loads(self.path.read_text()).get("paths", {}) if self.path.is_file() else {}
        except ValueError:
            self.paths = {}
        self.dirty = False

    def hash_of(self, p: Path) -> str:
        st = p.stat()
        key = str(p)
        got = self.paths.get(key)
        if got and got.get("size") == st.st_size and got.get("mtime_ns") == st.st_mtime_ns:
            return got["hash"]
        h = _hash(p)
        self.paths[key] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "hash": h}
        self.dirty = True
        return h

    def prune(self, keep: frozenset = frozenset()) -> int:
        """Forget paths that are gone; drop the cache of every hash no
        remaining path has (nor `keep`: documents in Drive not fetched
        yet, whose pages came with them). Returns how many cache entries
        were dropped."""
        if READ_ONLY:
            return 0
        for key in [k for k in self.paths if not Path(k).is_file()]:
            del self.paths[key]
            self.dirty = True
        live = {v["hash"] for v in self.paths.values()} | set(keep)
        dropped = 0
        if self.root.is_dir():
            for d in self.root.iterdir():
                if d.is_dir() and d.name not in live:
                    shutil.rmtree(d, ignore_errors=True)
                    dropped += 1
        return dropped

    def save(self) -> None:
        if self.dirty and not READ_ONLY:
            self.root.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"version": 1, "paths": self.paths}))
            self.dirty = False


# ── Pages ──────────────────────────────────────────────────────────────────

def _text_pages(text: str) -> list[dict]:
    pages, buf, size = [], [], 0
    for line in text.splitlines(keepends=True):
        if size + len(line) > TEXT_PAGE_CHARS and buf:
            pages.append("".join(buf))
            buf, size = [], 0
        buf.append(line)
        size += len(line)
    if buf or not pages:
        pages.append("".join(buf))
    return [{"page": i + 1, "title": None, "text": t} for i, t in enumerate(pages)]


def _markdown_pages(text: str) -> list[dict]:
    sections: list[dict] = []
    path: list[str] = []
    cur = {"title": None, "lines": []}
    for line in text.splitlines(keepends=True):
        m = _HEADING.match(line.rstrip("\n"))
        if m:
            if cur["lines"] and "".join(cur["lines"]).strip():
                sections.append(cur)
            level = len(m.group(1))
            path = path[:level - 1] + [m.group(2)]
            cur = {"title": " › ".join(path), "lines": [line]}
        else:
            cur["lines"].append(line)
    if cur["lines"] and ("".join(cur["lines"]).strip() or not sections):
        sections.append(cur)
    return [{"page": i + 1, "title": s["title"], "text": "".join(s["lines"])} for i, s in enumerate(sections)]


def _cell(v) -> str:
    """A cell's stored value as text, as found: no column is interpreted."""
    import datetime as _dt
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, _dt.datetime):
        return v.date().isoformat() if v.time() == _dt.time(0) else v.isoformat(sep=" ")
    if isinstance(v, (_dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    t = str(v)
    return t if len(t) <= MAX_CELL_CHARS else t[:MAX_CELL_CHARS] + " …[cut]"


def _trim(rows: list[list[str]]) -> list[list[str]]:
    """Trailing empty cells off each row and trailing empty rows off the
    sheet (a workbook's formatted-but-empty tail); empty rows inside kept."""
    out = []
    for r in rows:
        while r and r[-1] == "":
            r = r[:-1]
        out.append(r)
    while out and not out[-1]:
        out.pop()
    return out


def _csv_sheets(p: Path) -> list[dict]:
    import csv
    import io
    data = p.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [[_cell(c) for c in r] for r in csv.reader(io.StringIO(text, newline=""), dialect)]
    return [{"sheet": None, "rows": _trim(rows)}]


def _xlsx_sheets(p: Path) -> list[dict]:
    try:
        import openpyxl
    except ImportError:
        raise DocumentError("NOT_SUPPORTED", "reading XLSX workbooks needs the openpyxl package "
                                             "(pip install 'slingology-eis[investigations]')")
    try:
        wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001 — a broken workbook says so, it doesn't crash the host
        raise DocumentError("BAD_PARAMS", f"{p.name} couldn't be read as an XLSX workbook ({type(e).__name__}: {e})")
    try:
        return [{"sheet": ws.title, "rows": _trim([[_cell(c) for c in r] for r in ws.iter_rows(values_only=True)])}
                for ws in wb.worksheets]
    finally:
        wb.close()


def _extract(p: Path, kind: str) -> list[dict]:
    if kind == "csv":
        return _csv_sheets(p)
    if kind == "xlsx":
        return _xlsx_sheets(p)
    if kind == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise DocumentError("NOT_SUPPORTED", "reading PDFs needs the pypdf package "
                                                 "(pip install 'slingology-eis[investigations]')")
        try:
            reader = PdfReader(str(p))
            return [{"page": i + 1, "title": None, "text": (pg.extract_text() or "")}
                    for i, pg in enumerate(reader.pages)]
        except Exception as e:  # noqa: BLE001 — a broken PDF says so, it doesn't crash the host
            raise DocumentError("BAD_PARAMS", f"{p.name} couldn't be read as a PDF ({type(e).__name__}: {e})")
    data = p.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return _markdown_pages(text) if kind == "markdown" else _text_pages(text)


def pages_of(index: _Index, f: dict) -> list[dict]:
    """A file's pages (a spreadsheet's sheets), from the cache when its
    hash has been indexed."""
    h = f["hash"] if f.get("in_drive") else index.hash_of(f["path"])
    cached = index.root / h / "pages.json"
    if cached.is_file():
        try:
            return json.loads(cached.read_text())["pages"]
        except (ValueError, KeyError):
            pass
    if f.get("in_drive"):
        raise DocumentError("NOT_FETCHED", "in Google Drive, not on this computer yet; reading it fetches it")
    pages = _extract(f["path"], f["kind"])
    if READ_ONLY:
        return pages
    try:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"kind": f["kind"], "pages": pages}))
    except OSError:
        pass
    return pages


# ── Folding (F5) ───────────────────────────────────────────────────────────

def fold(text: str) -> tuple[str, list[int]]:
    """Case-folded text without diacritics, and for each folded character
    the index of the original character it came from."""
    out, where = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKD", ch):
            if unicodedata.combining(c):
                continue
            for f in c.casefold():
                out.append(f)
                where.append(i)
    return "".join(out), where


# ── Operations ─────────────────────────────────────────────────────────────

def pager() -> dict:
    return {"pdf": "one page per PDF page", "markdown": "one page per heading section",
            "text": f"pages of about {TEXT_PAGE_CHARS} characters",
            "csv": f"one record; pages of up to {ROWS_PER_PAGE} rows below the first (the columns), "
                   f"fewer on a wide sheet: a page with its columns stays under {MAX_CHARS_PER_READ} characters",
            "xlsx": f"one record per sheet; pages as for csv",
            "max_pages_per_read": MAX_PAGES_PER_READ,
            "max_chars_per_read": MAX_CHARS_PER_READ}


def list_documents(dirs: list[str], data_root: Path, remote: Optional[dict] = None) -> dict:
    if not dirs:
        return {"documents": [], "folders": [], "message": NO_FOLDER, "pager": pager()}
    files, folders = _walk(dirs, remote)
    index = _Index(cache_root(data_root))
    out = []
    for f in files:
        size = f["size"] if f.get("in_drive") else f["path"].stat().st_size
        entry = {"name": f["name"], "folder": f["folder"], "kind": f["kind"], "size": size}
        if f.get("in_drive"):
            entry["in_drive"] = True
        if f["kind"] in SHEET_KINDS:
            out.extend(_sheet_entries(index, f, entry))
            continue
        try:
            pages = pages_of(index, f)
            entry["pages"] = len(pages)
            first = next((pg["text"].strip().splitlines()[0] for pg in pages if pg["text"].strip()), "")
            entry["first_line"] = first[:120]
        except DocumentError as e:
            entry["pages"] = None
            entry["note"] = e.message
        out.append(entry)
    index.prune(frozenset(f["hash"] for f in files if f.get("in_drive")))
    index.save()
    res = {"documents": out, "folders": folders, "pager": pager()}
    missing = [f["path"] for f in folders if not f["reachable"]]
    if missing:
        res["message"] = "can't reach " + ", ".join(missing) + " — check Settings → Aircraft → Documents folders"
    return res


def _row_chars(r: list) -> int:
    return sum(len(c) + 1 for c in r)


def _fit_row(r: list, room: int) -> list:
    """A row too wide for a page on its own: each cell cut to an equal
    share of the room, marked — so the page still stays under the budget."""
    cut = " …[cut]"
    share = max(1, room // max(1, len(r)) - 1 - len(cut))
    return [c if len(c) <= share else c[:share] + cut for c in r]


def _sheet_pages(rows: list) -> list[tuple[int, int, bool]]:
    """(lo, hi, cut) per page, as indexes into rows (rows[0] is the columns):
    at most ROWS_PER_PAGE rows, and the page with its columns at most
    MAX_CHARS_PER_READ characters. Fixed by the sheet alone, so a page
    number always means the same rows."""
    head = _row_chars(rows[0]) if rows else 0
    room = max(1, MAX_CHARS_PER_READ - head)
    out, lo, used = [], 1, 0
    for i in range(1, len(rows)):
        size = _row_chars(rows[i])
        if i > lo and (i - lo >= ROWS_PER_PAGE or used + size > room):
            out.append((lo, i, False))
            lo, used = i, 0
        if i == lo and size > room:          # one row wider than a page: alone, its cells cut
            out.append((i, i + 1, True))
            lo, used = i + 1, 0
            continue
        used += size
    if lo < len(rows) or not out:
        out.append((lo, len(rows), False))
    return out


def _sheet_page_count(rows: list) -> int:
    return len(_sheet_pages(rows))


def _sheet_entries(index: _Index, f: dict, base: dict) -> list[dict]:
    """documents_list: one entry per sheet — its columns (the first row, as
    found), how many rows below them, the first few, and its pages."""
    try:
        sheets = pages_of(index, f)
    except DocumentError as e:
        return [{**base, "pages": None, "note": e.message}]
    out = []
    for sh in sheets[:MAX_SHEETS]:
        rows = sh["rows"]
        e = dict(base)
        if f["kind"] == "xlsx":
            e["sheet"] = sh["sheet"]
        e.update({"columns": rows[0] if rows else [], "row_count": max(0, len(rows) - 1),
                  "sample_rows": rows[1:1 + SAMPLE_ROWS], "pages": _sheet_page_count(rows)})
        out.append(e)
    if len(sheets) > MAX_SHEETS:
        out[-1]["note"] = (f"{len(sheets)} sheets; the first {MAX_SHEETS} are listed — "
                           "document_read reads any of them by name")
    return out


def _find_file(dirs: list[str], name: str, remote: Optional[dict] = None) -> dict:
    if not isinstance(name, str) or not name.strip():
        raise DocumentError("BAD_PARAMS", "name a document (documents_list shows them)")
    if not dirs:
        raise DocumentError("NOT_FOUND", NO_FOLDER)
    files, _ = _walk(dirs, remote)
    f = next((f for f in files if f["name"] == name), None)
    if f is None:
        f = next((f for f in files if f["name"].lower() == name.strip().lower()), None)
    if f is None:
        raise DocumentError("NOT_FOUND", f"no document {name!r}; documents_list shows what is there")
    if f.get("in_drive"):
        f["fetch"]()                      # Spec 17 §15.2: fetched on first read, then kept
        f = {k: v for k, v in f.items() if k not in ("in_drive", "hash", "size", "fetch")}
    return f


def _snippet(text: str, at: int, n: int) -> str:
    a = max(0, at - SNIPPET_CHARS // 2)
    b = min(len(text), at + n + SNIPPET_CHARS // 2)
    s = re.sub(r"\s+", " ", text[a:b]).strip()
    return ("…" if a > 0 else "") + s + ("…" if b < len(text) else "")


def _read_sheet(f: dict, sheets: list[dict], sheet, page, pages, find) -> dict:
    """D20: a page of a sheet's rows, the columns with it; never the whole
    sheet, never a column interpreted."""
    if find is not None:
        raise DocumentError("BAD_PARAMS", "a sheet has no find; documents_list gives its columns and first rows — "
                                          "read its pages")
    names = [sh["sheet"] for sh in sheets]
    if f["kind"] == "csv":
        if sheet is not None:
            raise DocumentError("BAD_PARAMS", f"{f['name']} is a CSV file: one record, no sheets to name")
        sh = sheets[0]
    else:
        if sheet is None or not str(sheet).strip():
            if len(sheets) != 1:
                raise DocumentError("BAD_PARAMS", f"{f['name']} has {len(sheets)} sheets — name one: "
                                                  + ", ".join(repr(n) for n in names[:MAX_SHEETS]))
            sh = sheets[0]
        else:
            sh = next((x for x in sheets if x["sheet"] == sheet), None) \
                or next((x for x in sheets if x["sheet"].lower() == str(sheet).strip().lower()), None)
            if sh is None:
                raise DocumentError("NOT_FOUND", f"{f['name']} has no sheet {sheet!r}; its sheets: "
                                                 + ", ".join(repr(n) for n in names[:MAX_SHEETS]))
    rows = sh["rows"]
    spans = _sheet_pages(rows)
    count = len(spans)
    try:
        page, pages = int(page), int(pages)
    except (TypeError, ValueError):
        raise DocumentError("BAD_PARAMS", "page and pages are whole numbers")
    label = f["name"] + (f" › {sh['sheet']}" if f["kind"] == "xlsx" else "")
    if not 1 <= page <= count:
        raise DocumentError("BAD_PARAMS", f"{label} has pages 1–{count}")
    pages = max(1, min(pages, MAX_PAGES_PER_READ))
    out = {"name": f["name"], "folder": f["folder"], "kind": f["kind"]}
    if f["kind"] == "xlsx":
        out["sheet"] = sh["sheet"]
    out.update({"columns": rows[0] if rows else [], "row_count": max(0, len(rows) - 1), "page_count": count})
    # Every page fits the budget with the columns; a read of several pages
    # stops before the one that would take it past the budget.
    head = _row_chars(out["columns"])
    got, used = [], head
    for n in range(page, min(page + pages, count + 1)):
        lo, hi, cut = spans[n - 1]
        chunk = rows[lo:hi]
        if cut:
            chunk = [_fit_row(chunk[0], MAX_CHARS_PER_READ - head)]
        size = sum(_row_chars(r) for r in chunk)
        if got and used + size > MAX_CHARS_PER_READ:
            break
        used += size
        entry = {"page": n, "first_row": lo + 1, "last_row": hi, "rows": chunk}   # sheet rows; row 1 is the columns
        if cut:
            entry["cells_cut"] = True
        got.append(entry)
    last = got[-1]["page"]
    out.update({"pages": got, "next_page": last + 1 if last < count else None,
                "truncated": len(got) < min(pages, count - page + 1)})
    return out


def read_document(dirs: list[str], data_root: Path, name: str, page: int = 1, pages: int = 1,
                  find: Optional[str] = None, sheet: Optional[str] = None, remote: Optional[dict] = None) -> dict:
    f = _find_file(dirs, name, remote)
    index = _Index(cache_root(data_root))
    all_pages = pages_of(index, f)
    index.save()
    if f["kind"] in SHEET_KINDS:
        return _read_sheet(f, all_pages, sheet, page, pages, find)
    if sheet is not None:
        raise DocumentError("BAD_PARAMS", f"{f['name']} is a {f['kind']} document, not a spreadsheet; it has no sheets")
    out = {"name": f["name"], "folder": f["folder"], "kind": f["kind"], "page_count": len(all_pages)}
    if find is not None:
        q = str(find).strip()
        if not q:
            raise DocumentError("BAD_PARAMS", "find needs a word or phrase")
        fq, _ = fold(q)
        rx = re.compile(r"\s+".join(re.escape(w) for w in fq.split()))
        matches, total = [], 0
        for pg in all_pages:
            ft, where = fold(pg["text"])
            hits = list(rx.finditer(ft))
            if not hits:
                continue
            total += 1
            if len(matches) < MAX_FIND_MATCHES:
                h = hits[0]
                start = where[h.start()] if h.start() < len(where) else 0
                end = where[h.end() - 1] + 1 if h.end() - 1 < len(where) else start
                matches.append({"page": pg["page"], "title": pg["title"], "hits": len(hits),
                                "snippet": _snippet(pg["text"], start, end - start)})
        out.update({"find": q, "pages_matching": total, "matches": matches, "truncated": total > len(matches)})
        return out
    try:
        page, pages = int(page), int(pages)
    except (TypeError, ValueError):
        raise DocumentError("BAD_PARAMS", "page and pages are whole numbers")
    if not 1 <= page <= len(all_pages):
        raise DocumentError("BAD_PARAMS", f"{f['name']} has pages 1–{len(all_pages)}")
    pages = max(1, min(pages, MAX_PAGES_PER_READ))
    got, used, truncated = [], 0, False
    for pg in all_pages[page - 1: page - 1 + pages]:
        text = pg["text"]
        room = MAX_CHARS_PER_READ - used
        if room <= 0:
            truncated = True
            break
        if len(text) > room:
            text, truncated = text[:room], True
        used += len(text)
        got.append({"page": pg["page"], "title": pg["title"], "text": text})
    last = got[-1]["page"] if got else page
    out.update({"pages": got, "next_page": last + 1 if last < len(all_pages) else None, "truncated": truncated})
    return out


class Document:
    """`eis.document(name)` on the bench: .find(phrase), .page(n), .pages."""

    def __init__(self, dirs: list[str], data_root: Path, name: str, sheet: Optional[str] = None):
        self._dirs, self._root, self.name, self.sheet = dirs, data_root, name, sheet
        self.info = read_document(dirs, data_root, name, page=1, pages=1, sheet=sheet)

    @property
    def page_count(self) -> int:
        return self.info["page_count"]

    @property
    def columns(self) -> list:
        """A sheet's first row, as found (D20)."""
        return self.info.get("columns", [])

    def page(self, n: int):
        """A manual's page as text; a sheet's page as its rows (lists of cell text)."""
        got = read_document(self._dirs, self._root, self.name, page=n, pages=1, sheet=self.sheet)
        if not got["pages"]:
            return ""
        return got["pages"][0]["rows"] if "rows" in got["pages"][0] else got["pages"][0]["text"]

    def rows(self) -> list:
        """Every row of a sheet below its columns, page by page (D20)."""
        out = []
        for n in range(1, self.page_count + 1):
            out.extend(self.page(n))
        return out

    def find(self, phrase: str) -> list[dict]:
        return read_document(self._dirs, self._root, self.name, find=phrase)["matches"]

    def __repr__(self) -> str:
        if "row_count" in self.info:
            where = f"{self.name!r}" + (f", sheet {self.sheet!r}" if self.info.get("sheet") else "")
            return f"<sheet {where}, {self.info['row_count']} rows, {self.page_count} pages>"
        return f"<document {self.name!r}, {self.page_count} pages>"
