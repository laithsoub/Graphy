"""Importing and exporting tables in the formats people actually have."""

import datetime as dt

import pytest

from graphy_worker.data_tools import inspect, read_sheet, write_sheet


def put(tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


def grid(result):
    return [line.split("\t") for line in result["text"].splitlines()]


@pytest.mark.parametrize(
    "name, content, delimiter, decimal",
    [
        ("a.csv", "Dose,A,B\n1,2.5,3\n2,4.5,5\n", "comma", "."),
        ("a.csv", "Dose;A;B\n1;2,5;3\n2;4,5;5\n", "semicolon", ","),
        ("a.txt", "Dose\tA\tB\n1\t2,5\t3\n2\t4,5\t5\n", "tab", ","),
        ("a.dat", "Dose|A|B\n1|2.5|3\n2|4.5|5\n", "pipe", "."),
        ("a.txt", "Dose  A  B\n1  2.5  3\n2  4.5  5\n", "space", "."),
        ("a.tsv", "Dose\tA\tB\n1\t2.5\t3\n2\t4.5\t5\n".encode("utf-16"), "tab", "."),
    ],
)
def test_text_files_are_recognised(tmp_path, name, content, delimiter, decimal):
    path = put(tmp_path, name, content)
    seen = inspect({}, path)
    assert (seen["delimiter"], seen["decimal"], seen["header"], seen["rows"]) == (delimiter, decimal, True, 2)
    out = read_sheet({"kind": "xy", "title": "T"}, path)
    assert grid(out) == [["1", "2.5", "3"], ["2", "4.5", "5"]]
    assert out["schema"]["x"]["title"] == "Dose" and [g["title"] for g in out["schema"]["y"]] == ["A", "B"]


def test_ambiguous_commas_must_be_settled(tmp_path):
    path = put(tmp_path, "a.csv", "A;B\n1,234;2,345\n5,678;6,789\n")
    assert inspect({}, path)["decimal"] is None
    with pytest.raises(ValueError, match="decimals or thousands"):
        read_sheet({"kind": "column"}, path)
    assert grid(read_sheet({"kind": "column", "decimal": ","}, path))[0] == ["1.234", "2.345"]
    assert grid(read_sheet({"kind": "column", "decimal": "."}, path))[0] == ["1234", "2345"]


def test_blanks_headings_and_text_in_numbers(tmp_path):
    path = put(tmp_path, "a.csv", "A,B\n1,NA\n,3\n5,-\n")
    assert grid(read_sheet({"kind": "column"}, path)) == [["1", ""], ["", "3"], ["5", ""]]
    bare = put(tmp_path, "b.csv", "1,2\n3,4\n")
    assert not inspect({}, bare)["header"] and len(grid(read_sheet({"kind": "column"}, bare))) == 2
    bad = put(tmp_path, "c.csv", "A,B\n1,2\n3,high\n")
    with pytest.raises(ValueError, match="row 3, B: “high”"):
        read_sheet({"kind": "column"}, bad)
    roles = [c["role"] for c in read_sheet({"kind": "multipleVariables"}, bad)["schema"]["columns"]]
    assert roles == ["continuous", "categorical"]


def test_replicates_and_every_table_type(tmp_path):
    path = put(tmp_path, "a.csv", "Time,Drug [1],Drug [2],Vehicle [1],Vehicle [2]\n1,2,3,4,5\n2,3,4,5,6\n3,4,5,6,7\n")
    seen = inspect({}, path)
    assert (seen["kind"], seen["replicates"]) == ("xy", 2)
    y = read_sheet({"kind": "xy", "replicates": 2}, path)["schema"]["y"]
    assert [(g["title"], g["values"]["count"]) for g in y] == [("Drug", 2), ("Vehicle", 2)]
    with pytest.raises(ValueError, match="sets of 3"):
        read_sheet({"kind": "xy", "replicates": 3}, path)
    labels = put(tmp_path, "b.csv", "Cut,Yes,No\nTop,1,2\nLow,3,4\n")
    assert inspect({}, labels)["kind"] == "grouped"
    for kind in ("grouped", "contingency"):
        assert read_sheet({"kind": kind}, labels)["schema"]["rowFactor"]["title"] == "Cut"
    survival = put(tmp_path, "c.csv", "Days,A,B\n5,1,\n7,,0\n")
    assert read_sheet({"kind": "survival"}, survival)["schema"]["x"]["scale"] == "elapsed"
    nested = put(tmp_path, "d.csv", "A1,A2,B1,B2\n1,2,3,4\n2,3,4,5\n")
    assert len(read_sheet({"kind": "nested", "replicates": 2}, nested)["schema"]["groups"]) == 2
    with pytest.raises(ValueError):
        read_sheet({"kind": "partsOfWhole"}, labels)


def test_workbooks_sheets_and_dates(tmp_path):
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = "Empty"
    data = book.create_sheet("Data")
    for row in (["Day", "Weight"], [dt.date(2024, 5, 1), 12.5], [dt.date(2024, 5, 8), 13]):
        data.append(row)
    path = tmp_path / "a.xlsx"
    book.save(path)
    seen = inspect({}, path)
    assert seen["sheets"] == ["Empty", "Data"] and seen["sheet"] == "Data" and seen["kind"] == "xy"
    out = read_sheet({"kind": "xy", "sheet": "Data"}, path)
    assert out["schema"]["x"]["scale"] == "date" and grid(out)[0] == ["2024-05-01", "12.5"]
    with pytest.raises(ValueError, match="empty"):
        inspect({"sheet": "Empty"}, path)
    for name in ("b.xlsx", "b.xls"):
        with pytest.raises(ValueError, match="damaged"):
            inspect({}, put(tmp_path, name, b"PK not a workbook"))
    with pytest.raises(ValueError, match="cannot import .docx"):
        inspect({}, put(tmp_path, "a.docx", b"x"))
    with pytest.raises(ValueError, match="empty"):
        inspect({}, put(tmp_path, "a.csv", "  \n"))


def test_old_excel_files(tmp_path):
    xlwt = pytest.importorskip("xlwt")
    book = xlwt.Workbook()
    sheet = book.add_sheet("Data")
    for r, row in enumerate([["A", "B"], [1.5, 2], [3, None]]):
        for c, v in enumerate(row):
            if v is not None:
                sheet.write(r, c, v)
    path = tmp_path / "a.xls"
    book.save(str(path))
    assert grid(read_sheet({"kind": "column"}, path)) == [["1.5", "2"], ["3", ""]]


@pytest.mark.parametrize("fmt", ["xlsx", "csv", "tsv", "txt"])
def test_export_comes_back_unchanged(tmp_path, fmt):
    schema = dict(
        kind="grouped",
        rowFactor=dict(id="r", title="Dose"),
        groups=[dict(id=k, title=k, values=dict(mode="replicates", count=2)) for k in ("A", "B")],
    )
    sheet = dict(schema=schema, title="T", values=[["=low", 1.5, 2.0, None, -4.0], ["high", 5.0, 6.0, 7.0, 1e-9]], excluded=[[1, 1]])
    path = tmp_path / f"t.{fmt}"
    write_sheet(sheet, path, fmt)
    back = read_sheet({"kind": "grouped", "replicates": inspect({}, path)["replicates"]}, path)
    assert [g["title"] for g in back["schema"]["groups"]] == ["A", "B"]
    assert [[float(v) if v else None for v in row[1:]] for row in grid(back)] == [[1.5, 2, None, -4], [None, 6, 7, 1e-9]]


def test_summary_tables_export_named_columns(tmp_path):
    schema = dict(kind="xy", x=dict(id="x", title="X", scale="number"), y=[dict(id="a", title="A", values=dict(mode="meanSdN"))])
    path = tmp_path / "t.csv"
    write_sheet(dict(schema=schema, title="T", values=[[1.0, 2.0, 0.5, 3.0]], excluded=[]), path, "csv")
    assert path.read_text("utf-8-sig").splitlines()[0] == "X,A [Mean],A [SD],A [N]"
