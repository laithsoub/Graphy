"""Comparison and screening procedures with explicit matching and multiplicity."""

from itertools import combinations
import numpy as np
from scipy import stats, special
from .explore import F, I, S, B, columns, two_columns, output, require, adjust
from . import exact
from .common import sample, significance_stars


def ratio(inputs, opts, ctx):
    a, b, ids = two_columns(inputs, opts)
    require(
        min(a.min(), b.min()) > 0, "Ratio testing requires strictly positive pairs."
    )
    diff = np.log(a) - np.log(b)
    se = stats.sem(diff)
    require(se > 1e-14, "Log ratios have no measurable variance.")
    t = diff.mean() / se
    p = 2 * stats.t.sf(abs(t), len(ids) - 1)
    estimate, low, high = np.exp(
        diff.mean() + se * np.array([0, *stats.t.interval(0.95, len(ids) - 1)])
    )
    require(np.isfinite(high), "Rescale very large ratios.")
    return [
        output(
            ctx,
            "ratio",
            "Paired ratio t test",
            [
                ("n", "Pairs", I),
                ("ratio", "Geometric A/B", F),
                ("low", "Lower 95%", F),
                ("high", "Upper 95%", F),
                ("t", "t", F),
                ("df", "df", I),
                ("p", "Two-sided P", F),
            ],
            [[len(ids), estimate, low, high, t, len(ids) - 1, p]],
            ratio=float(estimate),
            p=float(p),
        )
    ]


def agreement(inputs, opts, ctx):
    a, b, ids = two_columns(inputs, opts)
    diff = a - b
    bias = float(diff.mean())
    sd = float(diff.std(ddof=1))
    low, high = bias - 1.96 * sd, bias + 1.96 * sd
    return [
        output(
            ctx,
            "agreement",
            "Bland–Altman agreement",
            [
                ("id", "Row ID", S),
                ("mean", "Pair mean", F),
                ("diff", "A − B", F),
                ("bias", "Bias", F),
                ("lower", "Lower limit", F),
                ("upper", "Upper limit", F),
            ],
            [[r, m, d, bias, low, high] for r, m, d in zip(ids, (a + b) / 2, diff)],
            bias=bias,
            lower=low,
            upper=high,
            n=len(ids),
        )
    ]


def ks(inputs, opts, ctx):
    a, b, _ = two_columns(inputs, opts, False)
    if len(np.unique(np.r_[a, b])) != len(a) + len(b):
        ctx.warn(
            "ties",
            "Ties violate the continuous-distribution assumption. Interpret the P value with caution.",
        )
    result = stats.ks_2samp(a, b)
    return [
        output(
            ctx,
            "ks",
            "Two-sample Kolmogorov–Smirnov",
            [
                ("n1", "N A", I),
                ("n2", "N B", I),
                ("d", "D", F),
                ("x", "Location", F),
                ("p", "Two-sided P", F),
            ],
            [
                [
                    len(a),
                    len(b),
                    result.statistic,
                    result.statistic_location,
                    result.pvalue,
                ]
            ],
            d=float(result.statistic),
            p=float(result.pvalue),
        )
    ]


def friedman(inputs, opts, ctx):
    cols = [c for c in columns(inputs) if c.values.size]
    require(len(cols) >= 3, "Use at least three populated matched columns.")
    matched = set(cols[0].included_row_ids)
    for c in cols[1:]:
        matched.intersection_update(c.included_row_ids)
    n = len(matched)
    k = len(cols)
    require(n >= 3, "Include at least three complete, matched rows.")
    arrays = [
        [y for r, y in zip(c.included_row_ids, c.values) if r in matched] for c in cols
    ]
    require(
        np.any(np.ptp(arrays, axis=0) > 0), "All conditions are tied within each block."
    )
    chi, p = stats.friedmanchisquare(*arrays)
    found = exact.friedman_exact(np.apply_along_axis(stats.rankdata, 0, np.array(arrays)).T)
    if found is not None:
        p = found
    elif n <= 10:
        ctx.warn("approximation", "The P value is approximate and can be inaccurate for so few rows.")
    w = chi / (n * (k - 1))
    return [
        output(
            ctx,
            "friedman",
            "Friedman test",
            [
                ("n", "Complete blocks", I),
                ("k", "Conditions", I),
                ("chi2", "χ²", F),
                ("df", "df", I),
                ("p", "Exact P" if found is not None else "Approximate P", F),
                ("w", "Kendall W", F),
            ],
            [[n, k, chi, k - 1, p, w]],
            p=float(p),
            w=float(w),
        )
    ]


def dunnett_t3(x, y, m):
    """Studentized maximum modulus tail with m contrasts and Welch df."""
    a, b = x.var(ddof=1) / len(x), y.var(ddof=1) / len(y)
    df = (a + b) ** 2 / (a * a / (len(x) - 1) + b * b / (len(y) - 1))
    return exact.max_modulus_sf(abs(x.mean() - y.mean()) / np.sqrt(a + b), m, df)


def pairwise(inputs, opts, ctx):
    cols = [c for c in columns(inputs) if c.values.size]
    require(2 <= len(cols) <= 16, "Use 2–16 populated independent samples.")
    samples = [c.values for c in cols]
    n = np.array([len(x) for x in samples])
    method = opts.get("postHoc", "gamesHowell")
    require(
        method in ("gamesHowell", "dunn", "tamhane", "dunnettT3"),
        "Unknown pairwise procedure.",
    )
    if method == "dunn":
        joined = np.concatenate(samples)
        size = len(joined)
        ranks = stats.rankdata(joined)
        means = np.array([v.mean() for v in np.split(ranks, n.cumsum()[:-1])])
        tie = stats.tiecorrect(ranks)
        require(tie > 0, "All observations are tied.")
        variance = tie * size * (size + 1) / 12
    else:
        require(
            min(n) >= 2 and all(x.var() > 0 for x in samples),
            "Use at least two observations and positive variance in each group.",
        )
        means = np.array([v.mean() for v in samples])
        if method == "gamesHowell":
            p_matrix = stats.tukey_hsd(*samples, equal_var=False).pvalue
    rows = []
    for i, j in combinations(range(len(cols)), 2):
        ctx.check_cancelled()
        diff = means[i] - means[j]
        if method == "dunn":
            z = diff / np.sqrt(variance * (1 / n[i] + 1 / n[j]))
            p = 2 * stats.norm.sf(abs(z))
        elif method == "dunnettT3":
            p = dunnett_t3(samples[i], samples[j], len(cols) * (len(cols) - 1) // 2)
        elif method == "tamhane":
            raw = stats.ttest_ind(samples[i], samples[j], equal_var=False).pvalue
            p = (
                -np.expm1((len(cols) * (len(cols) - 1) // 2) * np.log1p(-raw))
                if raw < 1
                else 1.0
            )
        else:
            p = p_matrix[i, j]
        rows.append([cols[i].title, cols[j].title, diff, p])
    if method == "dunn":
        for row, q in zip(rows, adjust(np.array([r[-1] for r in rows]), "holm")):
            row[-1] = q
    return [
        output(
            ctx,
            "pairs",
            {
                "gamesHowell": "Games–Howell",
                "dunnettT3": "Dunnett T3",
                "tamhane": "Tamhane T2",
                "dunn": "Dunn with Holm adjustment",
            }[method],
            [
                ("a", "A", S),
                ("b", "B", S),
                (
                    "difference",
                    "Mean rank A − B" if method == "dunn" else "Mean A − B",
                    F,
                ),
                ("p", "Adjusted P", F),
            ],
            rows,
            comparisons=len(rows),
        )
    ]


SCREENS = {
    "unpaired": "Unpaired t tests",
    "welch": "Welch t tests",
    "paired": "Paired t tests",
    "ratioPaired": "Ratio paired t tests",
    "mannWhitney": "Mann–Whitney tests",
    "wilcoxon": "Wilcoxon matched-pairs tests",
}


def _summary(values):
    return len(values), float(values.mean()), float(values.var(ddof=1)) if len(values) > 1 else 0.0


def screen(inputs, opts, ctx):
    d, t = sample(inputs, "grouped.v1")
    groups = d["groups"]
    require(len(groups) == 2, "Multiple t tests compare two groups. Choose two data sets.")
    method = opts.get("screenMethod", "welch")
    require(method in SCREENS, "Choose which test to run on each row.")
    alpha = opts.get("alpha", 0.05)
    require(type(alpha) in (float, int) and 0 < alpha < 1, "Threshold must be between zero and one.")
    paired = method in ("paired", "ratioPaired", "wilcoxon")
    layouts = {g.get("layout") for g in groups}
    summary = bool(layouts & {"meanSdN", "meanSemN"})
    require("meanUpperLower" not in layouts, "This table has no N, so tests cannot be run on it.")
    require(
        not summary or method in ("unpaired", "welch"),
        "This table holds means with SD or SEM, so only unpaired t tests are possible.",
    )
    if not summary:
        require(all(g["replicates"] >= 2 for g in groups), "Each row needs at least two replicates per group.")
    require(
        not paired or groups[0]["replicates"] == groups[1]["replicates"],
        "Use matching replicate counts for paired analyses.",
    )
    require(t.num_rows <= 25000, "Use at most 25,000 rows per screen.")
    arrays = [
        np.column_stack(
            [
                np.where(t[f"g{i}_r{j}_excluded"].to_numpy(), np.nan, t[f"g{i}_r{j}"].to_numpy())
                for j in range(3 if summary else g["replicates"])
            ]
        )
        for i, g in enumerate(groups)
    ]
    rows, effects, skipped, places = [], [], [], []
    for i, (a, b) in enumerate(zip(*arrays)):
        if i % 64 == 0:
            ctx.check_cancelled()
            ctx.report_progress(0.9 * i / t.num_rows)
        label = t["rowLabel"][i].as_py() or f"Row {i+1}"
        if summary:
            if not (np.isfinite(a).all() and np.isfinite(b).all()) or min(a[2], b[2]) < 1 or min(a[1], b[1]) < 0:
                skipped.append(label)
                continue
            (na, x, va), (nb, y, vb) = (
                (float(v[2]), float(v[0]), float(v[1]) ** 2 * (float(v[2]) if g["layout"] == "meanSemN" else 1.0))
                for v, g in zip((a, b), groups)
            )
        else:
            ma, mb = np.isfinite(a), np.isfinite(b)
            if paired:
                ma = mb = ma & mb
            a, b = a[ma], b[mb]
            if min(len(a), len(b)) < 1:
                skipped.append(label)
                continue
            (na, x, va), (nb, y, vb) = _summary(a), _summary(b)
        stat = df = p = None
        if method == "unpaired":
            df = na + nb - 2
            pooled = ((na - 1) * va + (nb - 1) * vb) / df if df >= 1 else 0.0
            if pooled > 0:
                stat = (x - y) / np.sqrt(pooled * (1 / na + 1 / nb))
        elif method == "welch":
            if min(na, nb) >= 2 and va + vb > 0:
                sa, sb = va / na, vb / nb
                df = (sa + sb) ** 2 / (sa**2 / (na - 1) + sb**2 / (nb - 1))
                stat = (x - y) / np.sqrt(sa + sb)
        elif method in ("paired", "ratioPaired"):
            df = na - 1
            if method == "ratioPaired":
                gap = np.log(a) - np.log(b) if min(a.min(), b.min()) > 0 else np.zeros(1)
            else:
                gap = a - b
            if df >= 1 and np.ptp(gap) > 0:
                stat = gap.mean() / stats.sem(gap)
        elif method == "mannWhitney":
            if np.ptp(np.r_[a, b]) > 0:
                exactly = na * nb <= 2500
                u = stats.mannwhitneyu(a, b, method="asymptotic")
                stat = min(u.statistic, na * nb - u.statistic)
                p = exact.mann_whitney_exact(a, b) if exactly else u.pvalue
        else:
            gap = (a - b)[a != b]
            if gap.size >= 2:
                stat, p = exact.signed_rank_exact(gap)
        if stat is not None and df is not None:
            p = 2 * stats.t.sf(abs(stat), df)
        if p is None or not np.isfinite(p):
            skipped.append(label)
            continue
        logfc = np.log2(y) - np.log2(x) if min(x, y) > 0 else None
        spare = na - 1 if paired else na + nb - 2
        scale = np.std(b - a, ddof=1) if paired else np.sqrt(((na - 1) * va + (nb - 1) * vb) / spare) if spare else 0
        standardized = (y - x) / scale if scale > 0 else None
        correction = (
            np.exp(special.gammaln(spare / 2) - special.gammaln((spare - 1) / 2)) / np.sqrt(spare / 2) if spare > 1 else None
        )
        effects.append([standardized, standardized * correction if None not in (standardized, correction) else None])
        rows.append([label, na, nb, x, y, y - x, logfc, stat, df, p])
        places.append(i)
    require(rows, "No row could be tested. Check that each has enough values that are not all equal.")
    if skipped:
        shown = ", ".join(skipped[:5]) + ("…" if len(skipped) > 5 else "")
        ctx.warn(
            "skipped",
            f"{len(skipped)} row(s) could not be tested because they have too few or identical values: {shown}. "
            "The correction covers only the rows tested.",
        )
    if any(row[6] is None for row in rows):
        ctx.warn("logFold", "Log₂ fold change needs two positive means, so it is blank for some rows.")
    correction = opts.get("correction", "bh")
    q = adjust(np.array([r[-1] for r in rows]), correction, alpha)
    for row, p, effect in zip(rows, q, effects):
        row.extend([p, bool(p <= alpha), *effect])
    return [
        output(
            ctx,
            "screen",
            SCREENS[method],
            [
                ("row", "Row", S),
                *[(key, f"N {g['title']}", I) for key, g in zip(("n1", "n2"), groups)],
                *[(key, f"Mean {g['title']}", F) for key, g in zip("ab", groups)],
                ("effect", f"{groups[1]['title']} − {groups[0]['title']}", F),
                ("fold", "Log₂ fold change", F),
                ("stat", {"mannWhitney": "U", "wilcoxon": "W"}.get(method, "t"), F),
                ("df", "df", F),
                ("p", "P value", F),
                ("adj", "q value" if correction in ("bh", "by", "bky") else "Adjusted P", F),
                ("reject", "Significant", B),
                ("d", "Cohen dz" if paired else "Cohen d", F),
                ("g", "Hedges gz" if paired else "Hedges g", F),
            ],
            rows,
            n=len(rows),
            rejected=int((q <= alpha).sum()),
            alpha=alpha,
            # Long screens belong on a volcano plot, not on brackets.
            comparisons={
                f"row{i}": {
                    "label": f"{row[0]}: {groups[0]['title']} vs. {groups[1]['title']}",
                    "rowA": i,
                    "rowB": i,
                    "dataSetA": groups[0]["id"],
                    "dataSetB": groups[1]["id"],
                    "adjustedP": float(p),
                    "stars": significance_stars(float(p)) if p <= alpha else "ns",
                }
                for i, row, p in zip(places, rows, q)
            }
            if len(rows) <= 60
            else {},
        )
    ]


def trend(inputs, opts, ctx):
    desc, t = sample(inputs, "contingency.v1")
    require(
        len(desc["groups"]) == 2 and t.num_rows >= 2,
        "Use two outcome columns and at least two ordered rows.",
    )
    a, b = [t[f"g{i}_r0"].to_numpy() for i in range(2)]
    for i, x in enumerate((a, b)):
        require(
            not t[f"g{i}_r0_excluded"].to_numpy().any()
            and np.all((x >= 0) & (x <= 2147483647) & (x == np.floor(x))),
            "Enter included, nonnegative integer counts in every cell.",
        )
    n = a + b
    require(
        min(n) > 0 and min(a.sum(), b.sum()) > 0,
        "Every row and outcome must have observations.",
    )
    scores = np.arange(len(n))
    scores = scores - np.average(scores, weights=n)
    prop = a.sum() / n.sum()
    z = a @ scores / np.sqrt(prop * (1 - prop) * (n @ scores**2))
    p = stats.chi2.sf(z * z, 1)
    return [
        output(
            ctx,
            "trend",
            "Cochran–Armitage trend",
            [
                ("z", "Z (first outcome)", F),
                ("chi2", "χ²", F),
                ("df", "df", I),
                ("p", "Two-sided P", F),
            ],
            [[z, z * z, 1, p]],
            p=float(p),
            z=float(z),
        )
    ]
