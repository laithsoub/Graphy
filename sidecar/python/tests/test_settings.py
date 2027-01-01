"""No analysis may compute with a missing or invalid setting, or crash on awkward data."""

from __future__ import annotations

import threading

import numpy as np
import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError, WorkerRpcError
from graphy_worker.stats import OPERATIONS
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.validate import SPEC, defaults, prepare, validate


def sample(kind, grid, reps=1):
    """An attachment of any table kind. `grid` is rows x columns with NaN for blanks."""
    grid = np.asarray(grid, float)
    n, width = grid.shape
    numbers = lambda c: pa.array([None if np.isnan(v) else float(v) for v in c], pa.float64())
    off = [False] * n
    fields = {"rowId": [f"r{i}" for i in range(n)]}
    desc = {"id": "a1", "role": f"{kind}.v1", "rows": n}
    if kind in ("column", "variables"):
        ids = [f"c{i}" for i in range(width)]
        for i in range(width):
            fields[f"v{i}"], fields[f"excluded{i}"] = numbers(grid[:, i]), off
        desc |= {"columns": ids, "titles": ids} if kind == "column" else {
            "variables": [dict(id=c, title=c, role="continuous") for c in ids]
        }
    else:
        axis = kind in ("xy", "survival")
        if axis:
            fields |= {"x": numbers(grid[:, 0]), "xExcluded": off}
            grid = grid[:, 1:]
            desc["x"] = dict(id="x", title="X", scale="elapsed" if kind == "survival" else "number")
        elif kind != "nested":
            fields["rowLabel"] = [f"Row {i}" for i in range(n)]
            desc["rowFactor"] = dict(id="row", title="Row")
        count = grid.shape[1] // reps
        desc["series" if axis else "groups"] = [
            dict(id=f"c{i}", title=f"c{i}", replicates=reps, layout="single" if reps == 1 else "replicates")
            for i in range(count)
        ]
        for i in range(count):
            for j in range(reps):
                key = f"{'y' if axis else 'g'}{i}_{'s' if kind == 'nested' else 'r'}{j}"
                fields[key], fields[key + "_excluded"] = numbers(grid[:, i * reps + j]), off
    return desc, pa.table(fields)


rng = np.random.default_rng(4)
KIND = {
    "column": "column", "xy": "xy", "grouped": "grouped", "nested": "nested", "variables": "variables",
    "contingency": "contingency", "survival": "survival", "partsOfWhole": "partsOfWhole",
}


def good(operation):
    """A table this analysis can handle, and one complete set of settings."""
    kind = operation.split(".")[0]
    options = defaults(operation)
    x = np.arange(1.0, 13.0)
    if kind == "column":
        grid = np.abs(rng.normal(10, 2, (12, 3))) + np.arange(3)
        if operation == "column.stack":
            grid = rng.uniform(0.001, 1, (12, 2))
        if operation == "column.goodness":
            grid = np.array([[12.0, 10], [8, 10], [15, 10], [5, 10]])
        for f in SPEC[operation]:
            if f["type"] == "columns":
                options["columns"] = ["c0", "c1"]
        if operation == "column.roc":
            options |= {"controlColumn": 0, "patientColumn": 1}
        return sample("column", grid), options
    if kind == "xy":
        y = 100 * x / (4 + x)
        grid = np.column_stack([x, y + rng.normal(0, 1, 12), 1.1 * y + rng.normal(0, 1, 12)])
        if operation in ("xy.nonlinear_regression", "xy.interpolate"):
            options["model"] = "michaelisMenten"
        if operation == "xy.interpolate":
            grid = np.vstack([grid, [np.nan, 50, 60], [np.nan, 40, 30]])
        if operation == "xy.logistic":
            chance = 1 / (1 + np.exp(6 - x))
            grid = np.column_stack([x, chance > 0.4, np.where(x == 9, 0, chance > 0.6)]).astype(float)
            grid[2, 1:], grid[8, 1] = 1, 0
        if operation == "xy.compare_models":
            options |= {"modelA": {"model": "michaelisMenten"}, "modelB": {"model": "fourPL", "xScale": "linear"}}
        return sample("xy", grid), options
    if kind in ("grouped", "nested"):
        width = 3
        if operation == "grouped.screen":
            options["columns"] = ["c0", "c2"]
        return sample(kind, rng.normal(5, 1, (5, 3 * width)) + np.repeat(np.arange(width), 3), 3), options
    if kind == "contingency":
        return sample(kind, [[12, 5], [7, 14]]), options
    if kind == "partsOfWhole":
        return sample(kind, [[2], [3], [5]]), options
    if kind == "survival":
        event = np.array([[1, np.nan], [np.nan, 1]] * 6, float)
        return sample(kind, np.column_stack([x, event])), options
    a, b, c = rng.normal(size=(3, 40))
    outcome = (a + b + rng.normal(size=40) > 0).astype(float)
    grid = np.column_stack([a, b, a - b + c, outcome, rng.poisson(3, 40), np.abs(c) + 0.1])
    needs = {f["key"]: f for f in SPEC[operation]}
    options["columns"] = ["c0", "c1"]
    if operation == "variables.factorial":
        cells = np.array([[i, j, i + 2 * j + rng.normal()] for i in range(2) for j in range(3) for _ in range(3)])
        desc, table = sample("variables", cells)
        for i in (0, 1):
            desc["variables"][i]["role"] = "categorical"
            table = table.set_column(
                table.column_names.index(f"v{i}"), f"v{i}", pa.array([f"L{int(v)}" for v in cells[:, i]])
            )
        return (desc, table), options | {"response": "c2"}
    if "response" in needs:
        options["response"] = {"variables.logistic": "c3", "variables.poisson": "c4"}.get(operation, "c2")
    if operation == "variables.cox":
        options |= {"time": "c5", "event": "c3"}
    if operation == "variables.parallel":
        options["iterations"] = 20
    return sample("variables", grid), options


def compute(operation, table, options):
    ctx = AnalysisContext("t", threading.Event(), lambda _: None)
    options, inputs = prepare(operation, options, {"sample": table})
    return OPERATIONS[operation][1](inputs, options, ctx)


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
def test_runs_with_complete_settings_and_refuses_each_missing_one(operation):
    table, options = good(operation)
    assert compute(operation, table, options)[0]["tables"][0]["rows"]
    required = validate(operation, options)
    for key in required:
        with pytest.raises(InvalidInputError) as caught:
            validate(operation, {k: v for k, v in required.items() if k != key})
        assert caught.value.data["field"] == key and "is not set" in caught.value.message
    with pytest.raises(InvalidInputError):
        validate(operation, options | {"typo": 1})


@pytest.mark.parametrize("operation", sorted(op for op in OPERATIONS if SPEC[op]))
def test_refuses_invalid_values(operation):
    _, options = good(operation)
    fields = {f["key"]: f for f in SPEC[operation]}
    for key in validate(operation, options):
        field = fields[key]
        bad = [None, "", [], {"a": 1}, "nonsense" if field["type"] not in ("text", "column", "variable", "equation") else 5]
        if field["type"] in ("number", "integer"):
            bad += [float("nan"), float("inf"), True, "5"]
            bad += [field["min"] - 1] if "min" in field else []
            bad += [field["max"] + 1] if "max" in field else []
        if field["type"] == "object":
            bad.pop(3)
        for value in bad:
            with pytest.raises(InvalidInputError):
                validate(operation, options | {key: value})


WITH_SETS = sorted(op for op in OPERATIONS if any(f["key"] == "dataSets" for f in SPEC[op]))


@pytest.mark.parametrize("operation", WITH_SETS)
def test_only_the_chosen_data_sets_are_used(operation):
    (desc, table), options = good(operation)
    key = "columns" if "columns" in desc else "series" if "series" in desc else "groups"
    ids = [e if isinstance(e, str) else e["id"] for e in desc[key]]
    chosen = ids[1:] if len(ids) > 2 and operation != "column.friedman" else ids
    if operation == "column.ttest":
        options |= {"testType": "oneSample", "hypotheticalMean": 9.0}
    # Blank out the rest. The answer must be the one the full table gives without them.
    result = compute(operation, (desc, table), options | {"dataSets": chosen})
    text = str([[t["title"], [t2["rows"] for t2 in t["tables"]]] for t in result])
    assert not any(f"'{name}'" in text for name in ids if name not in chosen)
    with pytest.raises(InvalidInputError):
        compute(operation, (desc, table), options | {"dataSets": [*chosen, "gone"]})


def test_chosen_data_sets_equal_a_table_with_only_those():
    grid = np.abs(rng.normal(10, 2, (9, 4)))
    whole, part = sample("column", grid), sample("column", grid[:, [3, 1]])
    options = defaults("column.one_way_anova")
    rows = lambda tabs: [t["rows"] for tab in tabs for t in tab["tables"]]
    some = rows(compute("column.one_way_anova", whole, options | {"dataSets": ["c3", "c1"]}))
    assert some[0] == rows(compute("column.one_way_anova", part, options))[0]
    whole, part = sample("grouped", np.hstack([grid, grid + 1]), 2), sample("grouped", (grid + 1)[:, :], 2)
    options = defaults("grouped.two_way_anova")
    some = rows(compute("grouped.two_way_anova", whole, options | {"dataSets": ["c2", "c3"]}))
    assert some[0] == rows(compute("grouped.two_way_anova", part, options))[0]


def test_column_analyses_follow_prisms_rule_for_replicates():
    options = defaults("column.ttest") | {"columns": ["c0", "c1"]}
    t = lambda table, **o: compute("column.ttest", table, options | o)[0]["scalars"]["test"]
    # Several rows: each row's average counts once.
    grid = np.array([[1.0, 3, 6, 8], [2, 4, 9, 9], [5, np.nan, 7, 12]])
    means = np.array([[2.0, 7], [3, 9], [5, 9.5]])
    assert t(sample("grouped", grid, 2))["t"] == pytest.approx(t(sample("column", means))["t"])
    xy = np.column_stack([[1, 2, 3], grid])
    assert t(sample("xy", xy, 2), testType="paired")["t"] == pytest.approx(t(sample("column", means), testType="paired")["t"])
    # One row: the replicates are the values.
    one = np.array([[1.0, 3, 5, 6, 8, 11]])
    split = np.array([[1.0, 6], [3, 8], [5, 11]])
    assert t(sample("grouped", one, 3))["t"] == pytest.approx(t(sample("column", split))["t"])
    # One row of mean, SD and N gives the same test as the values behind it.
    desc, table = sample("grouped", [[3.0, 2, 3, 25 / 3, split[:, 1].std(ddof=1), 3]], 3)
    for g in desc["groups"]:
        g["layout"] = "meanSdN"
    assert t((desc, table))["t"] == pytest.approx(t(sample("column", split))["t"])
    with pytest.raises(InvalidInputError):
        t((desc, table), testType="paired")
    with pytest.raises(InvalidInputError):
        compute("column.normality", (desc, table), defaults("column.normality"))


TWO_WAY = "grouped.two_way_anova"


def every_value(tabs):
    return [t["rows"] for tab in tabs for t in tab["tables"]]


def test_two_way_anova_reads_xy_tables_as_rows():
    grid = np.abs(rng.normal(10, 2, (4, 6)))
    options = defaults(TWO_WAY)
    xy = every_value(compute(TWO_WAY, sample("xy", np.column_stack([[0, 1, 2, 5], grid]), 3), options))
    assert xy[0] == every_value(compute(TWO_WAY, sample("grouped", grid, 3), options))[0]
    # Dates label their rows.
    import datetime as dt

    desc, table = sample("xy", np.column_stack([[0, 1, 2, 5], grid]), 3)
    days = pa.array([dt.date(2024, 5, d) for d in (1, 2, 3, 6)], pa.date32())
    table = table.set_column(table.column_names.index("x"), "x", days)
    desc["x"]["scale"] = "date"
    by_row = options | {"multipleComparisons": "sidak", "compareFamily": "withinRows"}
    assert "2024-05-06" in str(compute(TWO_WAY, (desc, table), by_row))


def test_the_control_row_is_the_row_number_in_the_table():
    grid = np.abs(rng.normal(10, 2, (3, 6)))
    gaps = np.vstack([grid[:1], np.full((1, 6), np.nan), grid[1:]])
    options = defaults(TWO_WAY) | {
        "multipleComparisons": "dunnett", "comparisons": "control", "compareFamily": "withinColumns",
    }
    given = str(compute(TWO_WAY, sample("grouped", gaps, 3), options | {"controlRow": 3}))
    assert "Row 0 vs. Row 2" in given or "Row 2 vs. Row 0" in given
    assert "Row 0 vs. Row 3" not in given and "Row 3 vs. Row 0" not in given
    for bad in ({"controlRow": 2}, {"controlRow": 9}, {}):
        with pytest.raises((InvalidInputError, WorkerRpcError)):
            compute(TWO_WAY, sample("grouped", gaps, 3), {k: v for k, v in options.items() if k != "controlRow"} | bad)


def test_comparing_every_cell_needs_both_controls():
    table = sample("grouped", np.abs(rng.normal(10, 2, (3, 6))), 3)
    options = defaults(TWO_WAY) | {"multipleComparisons": "sidak", "comparisons": "control", "compareFamily": "allCells"}
    options = {k: v for k, v in options.items() if k not in ("controlRow", "controlColumn")}
    compute(TWO_WAY, table, options | {"controlRow": 1, "controlColumn": "c0"})
    for part in ({}, {"controlRow": 1}, {"controlColumn": "c0"}):
        with pytest.raises((InvalidInputError, WorkerRpcError)):
            compute(TWO_WAY, table, options | part)


@pytest.mark.parametrize("method", ["tukey", "dunnett", "sidak", "bonferroni", "holmSidak"])
def test_an_adjusted_p_is_never_below_the_plain_one(method):
    from graphy_worker.stats.multiple import Pair, evaluate

    pairs = [Pair("0", str(k), f"{k}", float(d), 1.0, 40.0, n_a=10, n_b=10) for k, d in ((1, 0.01), (2, 3), (3, 60))]
    plain = [r["adjustedP"] for r in evaluate(pairs, "lsd", 0.05, 4)]
    assert all(a["adjustedP"] >= p for a, p in zip(evaluate(pairs, method, 0.05, 4), plain))


def test_leftover_settings_are_ignored():
    clean = validate(
        "column.one_way_anova",
        {"model": "ordinary", "multipleComparisons": "none", "comparisons": "control", "assumeSphericity": True, "confidenceLevel": 0.95},
    )
    assert clean == {"model": "ordinary", "multipleComparisons": "none", "confidenceLevel": 0.95}
    with pytest.raises(InvalidInputError):
        validate("column.one_way_anova", defaults("column.one_way_anova") | {"model": "welch"})


AWKWARD = {
    "blank": lambda g: np.full_like(g, np.nan),
    "constant": lambda g: np.full_like(g, 7.0),
    "zeros": np.zeros_like,
    "one row": lambda g: np.where(np.arange(len(g))[:, None] == 0, g, np.nan),
    "two rows": lambda g: np.where(np.arange(len(g))[:, None] < 2, g, np.nan),
    "tiny": lambda g: g * 1e-50,
    "huge": lambda g: g * 1e50,
    "too tiny": lambda g: g * 1e-200,
    "too huge": lambda g: g * 1e200,
    "negative": lambda g: -g,
    "gaps": lambda g: np.where((np.arange(g.size).reshape(g.shape) % 3) == 0, np.nan, g),
    "outlier": lambda g: np.where(np.arange(g.size).reshape(g.shape) == 1, 1e12, g),
    "ties": lambda g: np.round(g / 5),
}


def choices(operation):
    """The complete settings, then each alternative of each choice in turn."""
    _, options = good(operation)
    yield options
    for field in SPEC[operation]:
        for choice in field.get("choices", []):
            changed = options | {field["key"]: choice["value"]}
            for key, value in (("controlColumn", "c0"), ("controlRow", 1), ("hypotheticalMean", 3.0), ("pairs", [["c0", "c1"]]), ("columns", ["c0", "c1"])):
                if key not in changed and any(f["key"] == key for f in SPEC[operation]):
                    changed[key] = value
            if changed.get("multipleComparisons") == "dunnett":
                changed["comparisons"] = "control"
            try:
                yield validate(operation, changed)
            except InvalidInputError:
                continue


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("operation", sorted(OPERATIONS))
def test_awkward_data_gives_a_result_or_a_clear_message(operation):
    (desc, table), _ = good(operation)
    names = [c for c in table.column_names if pa.types.is_floating(table.schema.field(c).type)]
    grid = np.column_stack([table[c].to_numpy(zero_copy_only=False).astype(float) for c in names])
    problems = []
    for options in choices(operation):
        for label, change in AWKWARD.items():
            with np.errstate(all="ignore"):
                values = change(grid)
            damaged = table
            for i, name in enumerate(names):
                cells = [None if np.isnan(v) else float(v) for v in values[:, i]]
                damaged = damaged.set_column(damaged.column_names.index(name), name, pa.array(cells, pa.float64()))
            try:
                with np.errstate(all="ignore"):
                    compute(operation, (desc, damaged), options)
            except WorkerRpcError as error:
                if not error.message.strip():
                    problems.append((label, options, "empty message"))
            except Exception as error:  # noqa: BLE001 - every other failure is a bug
                problems.append((label, {k: v for k, v in options.items() if k in ("model", "testType", "multipleComparisons", "method", "screenMethod", "postHoc")}, f"{type(error).__name__}: {error}"[:110]))
    assert not problems, "\n".join(map(str, problems[:12]))


def test_grouped_comparisons_say_which_cells_they_compare():
    """Graphs place brackets by table row and data set, also when rows are blank or sets left out."""
    grid = np.array([[1, 2, 1, 5, 6, 5, 9, 9, 8], [np.nan] * 9, [3, 4, 3, 9, 8, 9, 1, 2, 2], [5, 5, 4, 7, 6, 6, 3, 3, 1]], float)
    table = sample("grouped", grid, 3)
    options = defaults(TWO_WAY) | {"dataSets": ["c0", "c2"]}
    found = compute(TWO_WAY, table, options)[1]["scalars"]["comparisons"].values()
    assert [(r["rowA"], r["rowB"], r["dataSetA"], r["dataSetB"]) for r in found] == [(i, i, "c0", "c2") for i in (0, 2, 3)]
    found = compute(TWO_WAY, table, options | {"compareFamily": "rowMeans"})[1]["scalars"]["comparisons"].values()
    assert all(r["dataSetA"] is None for r in found)
    rows = compute("grouped.screen", table, good("grouped.screen")[1] | {"columns": ["c0", "c2"]})[0]["scalars"]["comparisons"]
    assert [(r["rowA"], r["dataSetB"]) for r in rows.values()] == [(i, "c2") for i in (0, 2, 3)]
