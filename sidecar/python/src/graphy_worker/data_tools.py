"""One-shot data preparation. Returned tables enter the same transactional grid importer."""

import csv
import math
import zipfile
from xml.etree import ElementTree as ET

LIMIT = 1048576


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def text(v):
    if v is None:
        return ""
    s = str(v)
    require(
        not any(c in s for c in "\t\r\n"),
        "Remove embedded tabs or line breaks in imported cells.",
    )
    return s


def create(title, kind, names, rows, reps=1, roles=None):
    rows = list(rows)
    require(
        rows and names and len(rows) * len(rows[0]) <= LIMIT,
        "Use 1 to 1,048,576 cells.",
    )
    cols = [
        dict(id=f"c{i}", title=str(n if n not in ("", None) else f"Field {i+1}"))
        for i, n in enumerate(names)
    ]
    schema = dict(kind=kind)
    if kind in ("multipleVariables", "column"):
        if roles:
            for c, role in zip(cols, roles, strict=True):
                c["role"] = role
        schema["columns"] = cols
    else:
        first, *groups = cols
        for g in groups:
            g["values"] = (
                dict(mode="replicates", count=reps) if reps > 1 else dict(mode="single")
            )
        if kind == "xy":
            schema.update(x=dict(**first, scale="number"), y=groups)
        else:
            schema.update(rowFactor=first, groups=groups)
    # Rust paste uses literal tabs and newlines, without TSV quoting.
    return dict(
        op="create",
        schema=schema,
        title=title,
        rows=len(rows),
        text="".join("\t".join(map(text, row)) + "\n" for row in rows),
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
        n = g["values"].get("count", 1)
        result.extend([g["title"] + (f" [{i+1}]" if n > 1 else "") for i in range(n)])
    return result


def included(sheet):
    rows = [row[:] for row in sheet["values"]]
    for i, j in sheet["excluded"]:
        rows[i][j] = None
    return rows


def read_sheet(q, path):
    require(path.stat().st_size <= 64 * 1024**2, "Limit import files to 64 MiB.")

    def collect(it):
        out = []
        width = 0
        for row in it:
            width = max(width, len(row))
            require(
                width <= 2048 and (len(out) + 1) * max(width, 1) <= LIMIT,
                "The import exceeds the table limit.",
            )
            out.append(list(row))
        return [r + [None] * (width - len(r)) for r in out]

    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        with zipfile.ZipFile(path) as z:
            require(
                sum(f.file_size for f in z.infolist()) <= 128 * 1024**2,
                "Workbook expands beyond 128 MiB.",
            )
        book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book.worksheets[0]
            require(
                (sheet.max_column or 1) * (sheet.max_row or 1) <= LIMIT,
                "The first worksheet is too large.",
            )
            rows = collect(sheet.values)
        finally:
            book.close()
    else:
        with path.open(encoding="utf-8-sig", newline="") as src:
            rows = collect(
                csv.reader(
                    src, delimiter="," if path.suffix.lower() == ".csv" else "\t"
                )
            )
    require(len(rows) >= 2 and rows[0], "Include column headings and measurements.")
    names = rows.pop(0)

    def isnum(x):
        try:
            return math.isfinite(float(x))
        except (ValueError, TypeError):
            return False

    roles = [
        (
            "continuous"
            if all(isnum(x) for x in col if x not in ("", None))
            else "categorical"
        )
        for col in zip(*rows)
    ]
    return create(
        q["title"],
        q["kind"],
        names,
        rows,
        roles=roles if q["kind"] == "multipleVariables" else None,
    )


def pzfx(sheet):
    s = sheet["schema"]
    kind = s["kind"]
    require(
        kind in ("column", "xy", "grouped"),
        "Prism XML data export supports Column, XY and Grouped.",
    )
    require(
        s.get("x", {}).get("scale") != "date",
        "Convert date X values to elapsed time first.",
    )
    root = ET.Element(
        "GraphPadPrismFile",
        {"xmlns": "http://graphpad.com/prism/Prism.htm", "PrismXMLVersion": "5.00"},
    )
    ET.SubElement(
        ET.SubElement(root, "TableSequence", Selected="1"), "Ref", ID="Table0"
    )
    groups = s.get("columns", s.get("groups", s.get("y")))
    reps = [g.get("values", {}).get("count", 1) for g in groups]
    require(len(set(reps)) == 1, "Use equal replicate widths for Prism XML.")
    tab = ET.SubElement(
        root,
        "Table",
        ID="Table0",
        XFormat="numbers" if kind == "xy" else "none",
        YFormat="replicates" if reps[0] > 1 else "single",
        Replicates=str(reps[0]),
        TableType={"xy": "XY", "column": "OneWay", "grouped": "TwoWay"}[kind],
        EVFormat="AsteriskAfterNumber",
    )
    ET.SubElement(tab, "Title").text = sheet["title"]
    excluded = set(map(tuple, sheet["excluded"]))

    def column(tag, title, index, count):
        col = ET.SubElement(tab, tag, Width="100")
        if title:
            ET.SubElement(col, "Title").text = title
        for j in range(index, index + count):
            sc = ET.SubElement(col, "Subcolumn")
            for i, row in enumerate(sheet["values"]):
                cell = ET.SubElement(sc, "d")
                if row[j] is not None:
                    cell.text = text(row[j]) + ("*" if (i, j) in excluded else "")

    if kind == "xy":
        column("XColumn", s["x"]["title"], 0, 1)
    if kind == "grouped":
        column("RowTitlesColumn", "", 0, 1)
    idx = int(kind != "column")
    for group, n in zip(groups, reps):
        column("YColumn", group["title"], idx, n)
        idx += n
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_sheet(sheet, path, fmt):
    if fmt == "pzfx":
        path.write_bytes(pzfx(sheet))
        return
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
