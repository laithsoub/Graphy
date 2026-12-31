"""Reads and writes data tables. Returned tables enter the same transactional grid importer."""

import csv
import datetime as dt
import io
import math
import re
import zipfile
from itertools import islice

LIMIT = 1048576
TEXT = {".csv", ".tsv", ".txt", ".dat", ".asc", ".prn", ""}
BOOKS = {".xlsx", ".xlsm", ".xltx", ".xltm"}
KINDS = {
    "column": 0, "multipleVariables": 0, "nested": 0,
    "xy": 1, "grouped": 1, "contingency": 1, "survival": 1, "partsOfWhole": 1,
}  # Leading X or label columns.
SPREAD = {"xy", "grouped", "nested"}  # Table types that hold replicates side by side.
BLANK = {"", "na", "n/a", "nan", "null", "none", "#n/a", "-", "--", ".", "?"}
DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|", "space": " "}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def decode(raw):
    """Text with the encoding its first bytes or its content reveal."""
    for mark, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(mark):
            return raw.decode(name, "replace")
    require(b"\0" not in raw[:4096], "This is not a text or Excel file that Graphy can read.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def guess_delimiter(text):
    lines = [line for line in islice(io.StringIO(text), 200) if line.strip()]

    def score(name):
        rows = list(csv.reader(lines, delimiter=DELIMITERS[name], skipinitialspace=name == "space"))
        widths = [len(r) for r in rows]
        width = max(set(widths), key=widths.count)
        if width < 2:
            return (0, 0)
        # A comma that splits every number in two is a decimal comma, not a delimiter.
        return (widths.count(width) / len(widths), width)

    order = ["tab", "semicolon", "comma", "pipe", "space"]
    scores = {n: score(n) for n in order} if lines else {}
    for name in order:
        if scores.get(name, (0, 0))[0] >= 0.8:
            return name
    best = max(order, key=lambda n: scores.get(n, (0, 0)), default="comma")
    return best if scores.get(best, (0, 0))[0] > 0 else "comma"


def trim(rows):
    """Drops empty rows at the end and empty columns on the right, then squares the grid."""
    empty = lambda v: v is None or (isinstance(v, str) and not v.strip())
    while rows and all(map(empty, rows[-1])):
        rows.pop()
    width = max((max((i + 1 for i, v in enumerate(r) if not empty(v)), default=0) for r in rows), default=0)
    require(width <= 2048 and len(rows) * max(width, 1) <= LIMIT, "This file is larger than the 1,048,576 cells Graphy can import.")
    return [(list(r[:width]) + [None] * (width - len(r))) for r in rows]


def capped(source):
    out = []
    for row in source:
        out.append(list(row))
        require(len(out) * max(1, len(out[0])) <= 4 * LIMIT, "This file is larger than the 1,048,576 cells Graphy can import.")
    return out


def load(path, q):
    """Rows of raw values, plus what was found out about the file."""
    require(path.stat().st_size <= 64 * 1024**2, "Import files can be up to 64 MB.")
    suffix = path.suffix.lower()
    if suffix in BOOKS or suffix == ".xls":
        names, rows, sheet = (read_xls if suffix == ".xls" else read_xlsx)(path, q.get("sheet"))
        return trim(rows), dict(sheets=names, sheet=sheet)
    require(suffix in TEXT, f"Graphy cannot import {suffix} files. Save the data as Excel or CSV first.")
    text = decode(path.read_bytes())
    require(text.strip(), "This file is empty.")
    name = q.get("delimiter") or guess_delimiter(text)
    require(name in DELIMITERS, "Choose how the columns are separated.")
    csv.field_size_limit(1_000_000)
    rows = capped(csv.reader(io.StringIO(text), delimiter=DELIMITERS[name], skipinitialspace=name == "space"))
    return trim(rows), dict(delimiter=name)


def pick(names, wanted):
    require(names, "This workbook has no worksheets.")
    require(wanted in (None, "") or wanted in names, "That worksheet is not in this file.")
    return wanted or names[0]


def read_xlsx(path, wanted):
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(path) as z:
            require(sum(f.file_size for f in z.infolist()) <= 256 * 1024**2, "This workbook is too large to open safely.")
        book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("This workbook is damaged, encrypted, or not really an Excel file.") from exc
    try:
        names = [s.title for s in book.worksheets]
        name = pick(names, wanted)
        # The first sheet with data, unless one was chosen.
        for candidate in [name] if wanted else names:
            rows = capped(book[candidate].iter_rows(values_only=True))
            if any(v is not None for row in rows for v in row):
                return names, rows, candidate
        return names, [], name
    finally:
        book.close()


def read_xls(path, wanted):
    import xlrd

    try:
        book = xlrd.open_workbook(path, on_demand=True)
    except Exception as exc:
        raise ValueError("This workbook is damaged, encrypted, or not really an Excel file.") from exc
    names = book.sheet_names()

    def value(cell):
        if cell.ctype == xlrd.XL_CELL_DATE:
            return xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
        return None if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR) else cell.value

    for candidate in [pick(names, wanted)] if wanted else names:
        sheet = book.sheet_by_name(candidate)
        if sheet.nrows:
            return names, capped([value(c) for c in sheet.row(r)] for r in range(sheet.nrows)), candidate
    return names, [], pick(names, wanted)


COMMA = re.compile(r"[-+]?\d+,\d+([eE][-+]?\d+)?")
GROUPED = re.compile(r"[-+]?\d{1,3}(,\d{3})+")


def guess_decimal(rows):
    """'.' or ',', or None when "1,234" could mean either."""
    texts = [v.strip() for row in rows[:5000] for v in row if isinstance(v, str) and "," in v]
    commas = [t for t in texts if COMMA.fullmatch(t)]
    if not commas:
        return "."
    if any(not GROUPED.fullmatch(t) for t in commas):
        return ","
    return None


def number(v, decimal):
    """The value as a number, None for a blank, or the text itself when it is neither."""
    if v is None or isinstance(v, bool):
        return None if v is None else float(v)
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, (dt.date, dt.time, dt.timedelta)):
        return v
    t = str(v).strip().replace("\u2212", "-").replace("\u00a0", "")
    if t.lower() in BLANK:
        return None
    plain = t.replace(".", "").replace(",", ".") if decimal == "," else re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", t)
    scale = 1.0
    if plain.endswith("%"):
        plain, scale = plain[:-1].strip(), 0.01
    try:
        out = float(plain) * scale if re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", plain) else None
    except ValueError:
        out = None
    return str(v) if out is None or not math.isfinite(out) else out


def is_text(v, decimal):
    return isinstance(number(v, decimal), str)


def has_header(rows, decimal):
    """A first row of text above a column that holds numbers is a heading."""
    if len(rows) < 2:
        return False
    for i, top in enumerate(rows[0]):
        below = [number(r[i], decimal) for r in rows[1:200]]
        if is_text(top, decimal) and any(isinstance(b, float) for b in below):
            return True
    return False


def split_replicates(names):
    """Replicates per data set when the headings are numbered, as in "Drug [1]", "Drug [2]"."""
    parts = [re.fullmatch(r"(.*?)[\s_]*[\[(]?(?:rep(?:licate)?\s*)?(\d+)[\])]?", str(n or ""), re.I) for n in names]
    if len(names) < 2 or not all(parts):
        return 1
    numbers = [int(m[2]) for m in parts]
    reps = max(numbers)
    whole = reps > 1 and len(names) % reps == 0 and numbers == list(range(1, reps + 1)) * (len(names) // reps)
    same = all(len({m[1].strip() for m in parts[i : i + reps]}) == 1 for i in range(0, len(names), reps)) if whole else False
    return reps if whole and same and parts[0][1].strip() else 1


def understand(rows, q):
    decimal = q.get("decimal") or guess_decimal(rows)
    known = decimal or "."
    header = q["header"] if isinstance(q.get("header"), bool) else has_header(rows, known)
    body = rows[1:] if header else rows
    names = [str(n).strip() if n not in (None, "") else "" for n in rows[0]] if header and rows else [""] * len(rows[0] if rows else [])
    return decimal, header, names, body


def guess_kind(names, body, decimal):
    share = []
    for column in zip(*body[:2000]) if body else []:
        seen = [n for n in (number(v, decimal) for v in column) if n is not None]
        share.append(all(isinstance(n, float) for n in seen))
    if not share or len(share) == 1:
        return "column"
    if all(share[1:]) and not share[0]:
        first = [number(r[0], decimal) for r in body]
        return "xy" if all(isinstance(v, dt.date) for v in first if v is not None) else "grouped"
    if all(share):
        first = [number(r[0], decimal) for r in body]
        rising = None not in first and len(first) > 2 and all(b > a for a, b in zip(first, first[1:]))
        return "xy" if rising else "column"
    return "multipleVariables"


def shown(v):
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return re.sub(r"\s+", " ", str(v)).strip()[:80]


def inspect(q, path):
    """What the import dialog shows before anything is created."""
    rows, found = load(path, q)
    require(rows, "This sheet is empty. Choose another one." if len(found.get("sheets", [])) > 1 else "This file has no data.")
    decimal, header, names, body = understand(rows, q)
    kind = guess_kind(names, body, decimal or ".")
    return dict(
        **found,
        name=path.name,
        title=re.sub(r"[\r\n\t]+", " ", path.stem)[:120],
        decimal=decimal,
        header=header,
        kind=kind,
        replicates=split_replicates(names[KINDS[kind]:]) if kind in SPREAD else 1,
        rows=len(body),
        columns=len(names),
        names=names[:24],
        preview=[[shown(v) for v in row[:12]] for row in body[:6]],
    )


def cell(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)
    if isinstance(v, dt.datetime) and v.time() == dt.time():
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return re.sub(r"[\t\r\n]+", " ", str(v)).strip()


def read_sheet(q, path):
    kind = q.get("kind")
    require(kind in KINDS, "Choose a table type.")
    rows, _ = load(path, q)
    decimal, header, names, body = understand(rows, q)
    require(decimal, "Choose whether the comma in numbers such as 1,234 marks decimals or thousands.")
    body = [r for r in body if any(v is not None and str(v).strip() for v in r)]
    require(body, "This file has headings but no data below them.")
    lead = KINDS[kind]
    width = len(names)
    require(width > lead, "This table type needs a first column of labels or X values, then at least one data column.")
    require(kind != "partsOfWhole" or width == 2, "Parts of whole needs one column of labels and one of values.")
    reps = int(q.get("replicates") or 1)
    if kind not in SPREAD:
        reps = 1
    require(1 <= reps <= 512, "Replicates must be from 1 to 512.")
    require(kind != "nested" or reps >= 2, "A Nested table needs at least two subgroups in each group.")
    require(
        (width - lead) % reps == 0,
        f"{width - lead} data columns cannot be split into sets of {reps}. Change the number of replicates.",
    )
    numeric = [i >= lead or kind in ("xy", "survival") for i in range(width)]
    columns = [[number(r[i], decimal) if numeric[i] else r[i] for r in body] for i in range(width)]
    roles = None
    if kind == "multipleVariables":
        roles = []
        for i, column in enumerate(columns):
            words = any(isinstance(v, (str, dt.date, dt.time)) for v in column)
            roles.append("categorical" if words else "continuous")
            if words:
                columns[i] = [r[i] if number(r[i], decimal) is not None else None for r in body]
    whole_day = lambda v: isinstance(v, dt.date) and (not isinstance(v, dt.datetime) or v.time() == dt.time())
    dates = kind == "xy" and any(columns[0]) and all(whole_day(v) for v in columns[0] if v is not None)
    problems = []
    for i, column in enumerate(columns):
        if not numeric[i] or (roles and roles[i] == "categorical") or (dates and i == 0):
            continue
        for r, v in enumerate(column):
            if isinstance(v, (str, dt.date, dt.time, dt.timedelta)):
                problems.append(f"row {r + 1 + header}, {names[i] or 'column ' + str(i + 1)}: “{shown(v)}”")
    require(
        not problems,
        ("1 cell is not a number: " if len(problems) == 1 else f"{len(problems)} cells are not numbers, starting with ") + "; ".join(problems[:3])
        + ". Fix them in the file, or import it as Multiple variables.",
    )

    def heading(i, fallback):
        return (names[i] or fallback)[:120]

    data = [dict(id=f"c{i}", title=heading(i, f"Column {i + 1}")) for i in range(width)]
    schema = dict(kind=kind)
    if kind in ("column", "multipleVariables"):
        if roles:
            used = set()
            for c, role in zip(data, roles, strict=True):
                base, n = c["title"], 2
                while c["title"] in used:
                    c["title"], n = f"{base[:112]} ({n})", n + 1
                used.add(c["title"])
                c["role"] = role
        schema["columns"] = data
    else:
        groups = []
        for i in range(lead, width, reps):
            title = heading(i, f"Data set {len(groups) + 1}")
            if reps > 1:
                title = re.sub(r"[\s_]*[\[(]?(?:rep(?:licate)?\s*)?1[\])]?$", "", title, flags=re.I) or title
            groups.append(
                dict(id=f"c{len(groups)}", title=title, values=dict(mode="replicates", count=reps) if reps > 1 else dict(mode="single"))
            )
        if kind in ("xy", "survival"):
            scale = "elapsed" if kind == "survival" else "date" if dates else "number"
            schema.update(x=dict(id="x", title=heading(0, "X"), scale=scale), y=groups)
        elif kind == "nested":
            schema.update(groups=groups)
        else:
            schema.update(rowFactor=dict(id="row", title=heading(0, "Row")), groups=groups)
    # Rust paste uses literal tabs and newlines, without TSV quoting.
    return dict(
        op="create",
        schema=schema,
        title=str(q.get("title") or path.stem)[:120],
        rows=len(body),
        text="".join("\t".join(map(cell, row)) + "\n" for row in zip(*columns)),
    )


def headers(schema):
    if "columns" in schema:
        return [v["title"] for v in schema["columns"]]
    result = (
        []
        if schema["kind"] == "nested"
        else [schema.get("rowFactor", schema.get("x"))["title"]]
    )
    for g in schema.get("groups", schema.get("y")):
        layout = g.get("values", {"mode": "single"})
        parts = {
            "meanSdN": ["Mean", "SD", "N"],
            "meanSemN": ["Mean", "SEM", "N"],
            "meanUpperLower": ["Mean", "+Error", "-Error"],
        }.get(layout["mode"], range(1, layout.get("count", 1) + 1))
        result.extend([g["title"] + (f" [{part}]" if len(parts) > 1 else "") for part in parts])
    return result


def included(sheet):
    rows = [row[:] for row in sheet["values"]]
    for i, j in sheet["excluded"]:
        rows[i][j] = None
    return rows


def write_sheet(sheet, path, fmt):
    rows = [headers(sheet["schema"]), *included(sheet)]
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell

        book = Workbook(write_only=True)
        ws = book.create_sheet("Data")

        def safe(v):
            cell = WriteOnlyCell(ws, value=v)
            if isinstance(v, str):
                cell.data_type = "s"
            return cell

        for row in rows:
            ws.append([safe(v) for v in row])
        book.save(path)
    else:

        def safe(v):
            return (
                "'" + v
                if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v
            )

        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, delimiter="," if fmt == "csv" else "\t")
            for row in rows:
                writer.writerow(map(safe, row))
