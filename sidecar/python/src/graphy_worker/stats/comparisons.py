"""Comparison and screening procedures with explicit matching and multiplicity."""

from itertools import combinations
import numpy as np
from scipy import stats, special, integrate
from .explore import F, I, S, B, columns, two_columns, output, require, adjust
from .common import sample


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
    if n <= 10 or k <= 6:
        ctx.warn(
            "approximation",
            "The chi-square approximation can be inaccurate for small samples or few conditions.",
        )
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
                ("p", "Asymptotic P", F),
                ("w", "Kendall W", F),
            ],
            [[n, k, chi, k - 1, p, w]],
            p=float(p),
            w=float(w),
        )
    ]


def dunnett_t3(x, y, m):
    """Studentized maximum modulus tail with m contrasts and Welch df."""
    a = x.var(ddof=1) / len(x)
    b = y.var(ddof=1) / len(y)
    df = (a + b) ** 2 / (a * a / (len(x) - 1) + b * b / (len(y) - 1))
    t = abs(x.mean() - y.mean()) / np.sqrt(a + b)
    if t == 0:
        return 1.0
    # Integrate over the common chi-square denominator in log scale.
    shape = df / 2
    mode = np.log(shape)

    def density(u):
        z = np.exp(u)
        tail = special.erfc(t * np.sqrt(z / df))
        conditional = 1.0 if tail >= 1 else -np.expm1(m * np.log1p(-tail))
        return conditional * np.exp(shape * u - z - special.gammaln(shape))

    # Split near the mode so sharply concentrated chi-square densities resolve.
    width = 1 / np.sqrt(shape)
    knots = [mode + i * width for i in [-60, -10, -2, 0, 2, 10, 60]]
    value = sum(
        integrate.quad(density, l, r, epsabs=1e-14)[0] for l, r in zip(knots, knots[1:])
    )
    return min(1.0, value)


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


def screen(inputs, opts, ctx):
    d, t = sample(inputs, "grouped.v1")
    groups = d["groups"]
    require(
        len(groups) == 2
        and all(
            g.get("layout") not in ("meanSdN", "meanSemN", "meanUpperLower")
            and g["replicates"] >= 2
            for g in groups
        ),
        "Use exactly two groups with raw replicates.",
    )
    method = opts.get("screenMethod", "welch")
    require(
        method in ("welch", "paired", "mannWhitney", "wilcoxon"),
        "Unknown screening method.",
    )
    alpha = opts.get("alpha", 0.05)
    require(
        type(alpha) in (float, int) and 0 < alpha < 1,
        "Threshold must be between zero and one.",
    )
    paired = method in ("paired", "wilcoxon")
    require(
        not paired or groups[0]["replicates"] == groups[1]["replicates"],
        "Use matching replicate counts for paired analyses.",
    )
    require(t.num_rows <= 25000, "Use at most 25,000 rows per screen.")
    arrays = []
    for i, g in enumerate(groups):
        fields = [f"g{i}_r{j}" for j in range(g["replicates"])]
        arrays.append(
            np.column_stack(
                [
                    np.where(t[f + "_excluded"].to_numpy(), np.nan, t[f].to_numpy())
                    for f in fields
                ]
            )
        )
    rows = []
    effects = []
    skipped = 0
    for i, (a, b) in enumerate(zip(*arrays)):
        if i % 64 == 0:
            ctx.check_cancelled()
            ctx.report_progress(0.9 * i / t.num_rows)
        ma = np.isfinite(a)
        mb = np.isfinite(b)
        if paired:
            ma = mb = ma & mb
        a, b = a[ma], b[mb]
        if min(len(a), len(b)) < 2:
            skipped += 1
            continue
        if method == "welch" and (a.var() + b.var()) > 0:
            p = stats.ttest_ind(a, b, equal_var=False).pvalue
        elif method == "paired" and np.ptp(a - b) > 0:
            p = stats.ttest_rel(a, b).pvalue
        elif method == "mannWhitney":
            p = stats.mannwhitneyu(a, b, method="asymptotic").pvalue
        elif method == "wilcoxon":
            p = (
                stats.wilcoxon(a - b, method="asymptotic").pvalue
                if np.any(a != b)
                else 1.0
            )
        else:
            skipped += 1
            continue
        if not np.isfinite(p):
            skipped += 1
            continue
        x, y = a.mean(), b.mean()
        logfc = np.log2(y) - np.log2(x) if min(x, y) > 0 else None
        df = len(a) - 1 if paired else len(a) + len(b) - 2
        scale = (
            np.std(b - a, ddof=1)
            if paired
            else np.sqrt(
                ((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / df
            )
        )
        standardized = (y - x) / scale if scale > 0 else None
        correction = (
            np.exp(special.gammaln(df / 2) - special.gammaln((df - 1) / 2))
            / np.sqrt(df / 2)
            if df > 1
            else None
        )
        effects.append(
            [
                standardized,
                (
                    standardized * correction
                    if standardized is not None and correction is not None
                    else None
                ),
            ]
        )
        rows.append(
            [
                t["rowLabel"][i].as_py() or f"Row {i+1}",
                len(a),
                len(b),
                x,
                y,
                y - x,
                logfc,
                p,
            ]
        )
    require(rows, "No estimable rows. Check replication, pairing and variance.")
    if skipped:
        ctx.warn(
            "skipped",
            f"Omitted {skipped} rows without enough observations or variation. Adjusted only the estimable tests.",
        )
    if any(row[6] is None for row in rows):
        ctx.warn(
            "logFold",
            "Log₂ fold changes require two positive means. Other rows remain in the table and correction.",
        )
    q = adjust(np.array([r[-1] for r in rows]), opts.get("correction", "bh"))
    for row, p, effect in zip(rows, q, effects):
        row.extend([p, bool(p <= alpha), *effect])
    return [
        output(
            ctx,
            "screen",
            "Multiple comparisons by row",
            [
                ("row", "Row", S),
                ("n1", "N A", I),
                ("n2", "N B", I),
                ("a", "Mean A", F),
                ("b", "Mean B", F),
                ("effect", "B − A", F),
                ("fold", "Log₂ B/A", F),
                ("p", "Raw P", F),
                ("adj", "Adjusted P", F),
                ("reject", "Reject", B),
                ("d", "Cohen dz" if paired else "Cohen d", F),
                ("g", "Hedges gz" if paired else "Hedges g", F),
            ],
            rows,
            n=len(rows),
            rejected=int((q <= alpha).sum()),
            alpha=alpha,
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
