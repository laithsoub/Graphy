"""Right-censored, independent samples. Ties use risk sets just before each time."""

import numpy as np
from scipy.stats import chi2
from statsmodels.duration.survfunc import survdiff

from ..errors import InvalidInputError
from .common import clean_scalars, make_table, sample, detail_tab


def life_table(time, status):
    times, inverse, counts = np.unique(time, return_inverse=True, return_counts=True)
    events = np.bincount(inverse, weights=status).astype(int)
    risk = counts[::-1].cumsum()[::-1]
    survival = np.cumprod((risk - events) / risk)
    reached = np.flatnonzero(survival <= 0.5 + 1e-14)
    median = None
    if reached.size:
        at = reached[0]
        median = float(times[at])
        # A curve that is flat at exactly 50% has its median midway to the next event.
        if abs(survival[at] - 0.5) <= 1e-12:
            later = np.flatnonzero(events[at + 1 :])
            if later.size:
                median = (median + float(times[at + 1 + later[0]])) / 2.0
    return median, zip(times, risk, events, counts - events, survival)


def run_survival(inputs, options, ctx):
    desc, t = sample(inputs, "survival.v1")
    x = t["x"].to_numpy()
    excluded = t["xExcluded"].to_numpy()
    if np.any((x < 0) | np.isinf(x)):
        raise InvalidInputError("Use finite, nonnegative elapsed times.")
    scalars, summaries, curves, samples = {}, [], [], []
    for j, g in enumerate(desc["series"]):
        ctx.check_cancelled()
        key, title = g["id"], g["title"]
        status = t[f"y{j}_r0"].to_numpy()
        if not np.all(np.isnan(status) | (status == 0) | (status == 1)):
            raise InvalidInputError("Use 1 for events and 0 for censoring.")
        mask = ~np.isnan(status)
        omitted = mask & (excluded | t[f"y{j}_r0_excluded"].to_numpy())
        mask &= ~omitted
        if (mask & np.isnan(x)).any():
            raise InvalidInputError(
                f"Enter a time for every included status in {title}."
            )
        if not mask.any():
            ctx.warn("emptyGroup", f"{title} has no included observations.", column=key)
            continue
        time, event = x[mask], status[mask].astype(int)
        samples.append((time, event))
        median, rows = life_table(time, event)
        n, events = len(time), int(event.sum())
        scalars[key] = dict(
            n=n,
            events=events,
            censored=n - events,
            excluded=int(omitted.sum()),
            median=median,
        )
        summaries.append([title, n, events, n - events, int(omitted.sum()), median])
        for i, row in enumerate(rows):
            if i % 1024 == 0:
                ctx.check_cancelled()
            curves.append([title, *row])
        ctx.report_progress(0.7 * (j + 1) / len(desc["series"]))
    if not samples:
        raise InvalidInputError("Include at least one time and status pair.")
    tables = [
        make_table(
            "summary",
            "Kaplan–Meier · Blank median means 50% survival was not reached",
            [
                ("group", "Group", "string"),
                ("n", "N", "int64"),
                ("events", "Events", "int64"),
                ("censored", "Censored", "int64"),
                ("excluded", "Excluded", "int64"),
                ("median", "Median time", "float64"),
            ],
            summaries,
        )
    ]
    if len(samples) > 1:
        time = np.concatenate([t for t, _ in samples])
        status = np.concatenate([s for _, s in samples])
        groups = np.repeat(np.arange(len(samples)), [len(t) for t, _ in samples])
        tests = []
        df = len(samples) - 1
        # survdiff constructs per-group arrays over pooled times and a dense covariance.
        if not status.any():
            ctx.warn("noEvents", "No group has any events, so the curves are identical and P is 1.")
            for name, key in [("Log-rank (Mantel–Cox)", "logRank"), ("Gehan–Breslow–Wilcoxon", "breslow")]:
                scalars[key] = dict(chiSquare=0.0, df=df, pValue=1.0)
                tests.append([name, 0.0, df, 1.0])
        elif len(samples) * len(time) > 1_000_000 or len(samples) > 128:
            ctx.warn(
                "comparisonSize",
                "Group comparisons exceed the worker memory budget. Analyze fewer groups at once.",
            )
        else:
            for name, key, weight in [
                ("Log-rank (Mantel–Cox)", "logRank", None),
                ("Gehan–Breslow–Wilcoxon", "breslow", "gb"),
            ]:
                ctx.check_cancelled()
                try:
                    stat, _ = survdiff(time, status, groups, weight_type=weight)
                except np.linalg.LinAlgError:
                    stat = np.nan
                if not np.isfinite(stat) or stat < 0:
                    ctx.warn(
                        "singular", f"{name} cannot be estimated from these risk sets."
                    )
                    continue
                p = chi2.sf(stat, df)
                scalars[key] = dict(chiSquare=stat, df=df, pValue=p)
                tests.append([name, stat, df, p])
        if tests:
            tables.append(
                make_table(
                    "tests",
                    "Overall group comparisons",
                    [
                        ("test", "Test", "string"),
                        ("statistic", "χ²", "float64"),
                        ("df", "df", "int64"),
                        ("pValue", "P value", "float64"),
                    ],
                    tests,
                )
            )
    return [
        {
            "id": "summary",
            "title": "Survival summary",
            "scalars": clean_scalars(scalars),
            "tables": tables,
        },
        detail_tab(
            ctx,
            "curve",
            "Life table",
            [
                ("group", "Group", "string"),
                ("time", "Time", "float64"),
                ("risk", "At risk", "int64"),
                ("events", "Events", "int64"),
                ("censored", "Censored", "int64"),
                ("survival", "Survival", "float64"),
            ],
            curves,
        ),
    ]
