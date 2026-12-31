"""Model comparison via Extra sum-of-squares F test and AICc (xy.compare_models v1)."""

from __future__ import annotations

import math
from typing import Any

import pyarrow as pa
from scipy import stats as sp_stats

from ..errors import InvalidInputError
from ..protocol import sanitize_float
from .common import AnalysisContext, clean_scalars, make_table, significance_stars
from .linear_regression import extract_xy_table
from .nonlinear_regression import (
    build_model_definition,
    compute_aicc,
    fit_global_shared,
    fit_single_series,
    is_robust,
)


def _compare_ss_and_aicc(
    name_a: str,
    n_a: int,
    k_a: int,
    df_a: int,
    ss_a: float,
    name_b: str,
    n_b: int,
    k_b: int,
    df_b: int,
    ss_b: float,
    alpha: float,
) -> dict[str, Any]:
    # Ensure A is the simpler model (higher df) for the extra sum-of-squares F test
    aicc_a = compute_aicc(n_a, ss_a, k_a)
    aicc_b = compute_aicc(n_b, ss_b, k_b)

    if aicc_a is not None and aicc_b is not None:
        delta_aicc = aicc_b - aicc_a  # negative favors B, positive favors A
        # Akaike weight of B vs A: exp(-delta/2) / (1 + exp(-delta/2))
        clamped = max(-500.0, min(500.0, delta_aicc / 2.0))
        prob_a = 1.0 / (1.0 + math.exp(-clamped))
        prob_b = 1.0 - prob_a
        evidence_ratio = math.exp(min(500.0, abs(delta_aicc) / 2.0))
        aicc_preferred = name_b if delta_aicc < 0.0 else name_a
    else:
        delta_aicc = prob_a = prob_b = evidence_ratio = None
        aicc_preferred = None

    # Extra sum-of-squares F test applies when nested models have df_a > df_b
    if df_a != df_b:
        if df_a > df_b:
            ss_null, df_null, ss_alt, df_alt = ss_a, df_a, ss_b, df_b
            null_name, alt_name = name_a, name_b
        else:
            ss_null, df_null, ss_alt, df_alt = ss_b, df_b, ss_a, df_a
            null_name, alt_name = name_b, name_a
        dfn = df_null - df_alt
        dfd = df_alt
        if dfd > 0 and ss_alt > 0.0 and ss_null > ss_alt:
            f_val = ((ss_null - ss_alt) / dfn) / (ss_alt / dfd)
            p_val = float(sp_stats.f.sf(f_val, dfn, dfd))
        elif dfd > 0 and ss_null <= ss_alt:
            f_val = 0.0
            p_val = 1.0
        else:
            f_val = p_val = None
        f_preferred = alt_name if (p_val is not None and p_val < alpha) else null_name
    else:
        f_val = p_val = dfn = dfd = f_preferred = None

    return {
        "modelA": name_a,
        "modelB": name_b,
        "ssA": ss_a,
        "dfA": df_a,
        "kA": k_a,
        "aiccA": aicc_a,
        "ssB": ss_b,
        "dfB": df_b,
        "kB": k_b,
        "aiccB": aicc_b,
        "fTest": {
            "f": sanitize_float(f_val),
            "dfn": dfn,
            "dfd": dfd,
            "pValue": sanitize_float(p_val),
            "stars": significance_stars(p_val) if p_val is not None else None,
            "preferred": f_preferred,
        },
        "aicc": {
            "deltaAicc": sanitize_float(delta_aicc),
            "probA": sanitize_float(prob_a),
            "probB": sanitize_float(prob_b),
            "evidenceRatio": sanitize_float(evidence_ratio),
            "preferred": aicc_preferred,
        },
    }


def run_xy_compare_models(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    replicates_mode = str(options.get("replicatesMode", "individual"))
    alpha = float(options.get("alpha", 0.05))
    if not (0.0001 <= alpha <= 0.5):
        raise InvalidInputError("alpha must be between 0.0001 and 0.5.")

    for opts in (options, *(options.get(key) for key in ("modelOptions", "modelA", "modelB"))):
        if isinstance(opts, dict) and is_robust(opts):
            raise InvalidInputError("The F test and AICc need least-squares fits. Robust fits cannot be compared.")

    mode = str(options.get("mode", "twoModels"))
    series_list = extract_xy_table(descriptor, table, replicates_mode=replicates_mode)
    active = [s for s in series_list if s.x.size > 0]
    if not active:
        raise InvalidInputError("No valid (X, Y) pairs remain.", {"reason": "emptySample"})

    if mode == "sharedVsIndividual":
        if len(active) < 2:
            raise InvalidInputError("sharedVsIndividual comparison requires at least 2 populated Y series.")
        model_opts = options.get("modelOptions") or options
        model = build_model_definition(model_opts)
        shared_params = options.get("sharedParameters") or list(model.param_names)
        if not isinstance(shared_params, list) or not shared_params:
            raise InvalidInputError("sharedParameters must be a non-empty list of parameter names.")

        # Model A (null): shared parameter(s) across all series
        global_fit = fit_global_shared(active, model, shared_params, model_opts, alpha, ctx)
        ctx.report_progress(0.5)

        # Model B (alternative): separate independent fit per series
        indiv_fits = [fit_single_series(s, model, model_opts, alpha, ctx) for s in active]
        total_n = sum(f["n"] for f in indiv_fits)
        total_k = sum(f["k"] for f in indiv_fits)
        total_df = sum(f["df"] for f in indiv_fits)
        total_ss = sum(f["sse"] for f in indiv_fits)

        comp = _compare_ss_and_aicc(
            f"Shared ({', '.join(shared_params)})",
            global_fit["n"],
            global_fit["k"],
            global_fit["df"],
            global_fit["sse"],
            "Individual curve per series",
            total_n,
            total_k,
            total_df,
            total_ss,
            alpha,
        )
        ctx.report_progress(1.0)
        comp_tbl = make_table(
            "model_comparison",
            f"Model comparison · {model.name}",
            [("metric", "Metric", "string"), ("value", "Value", "float64"), ("note", "Interpretation", "string")],
            [
                ["Null model SS (shared)", comp["ssA"], f"DF = {comp['dfA']}"],
                ["Alternative model SS (individual)", comp["ssB"], f"DF = {comp['dfB']}"],
                ["Extra sum-of-squares F", comp["fTest"]["f"], f"DFn={comp['fTest']['dfn']}, DFd={comp['fTest']['dfd']}"],
                ["F test P value", comp["fTest"]["pValue"], f"{comp['fTest']['stars']} · Preferred: {comp['fTest']['preferred']}"],
                ["AICc (shared)", comp["aiccA"], None],
                ["AICc (individual)", comp["aiccB"], None],
                ["ΔAICc (individual − shared)", comp["aicc"]["deltaAicc"], f"Preferred: {comp['aicc']['preferred']}"],
                ["Probability shared model correct", comp["aicc"]["probA"], None],
                ["Probability individual fits correct", comp["aicc"]["probB"], None],
                ["Evidence ratio", comp["aicc"]["evidenceRatio"], None],
            ],
        )
        mod_a_rows = [
            [sid, pname, val]
            for sid, pm in global_fit["perSeriesParams"].items()
            for pname, val in pm.items()
        ]
        mod_b_rows = [
            [f["series"].title, pname, val]
            for f in indiv_fits
            for pname, val in f["params"].items()
        ]
        return [
            {"id": "comparison", "title": "Model comparison", "scalars": clean_scalars({"comparison": comp}), "tables": [comp_tbl]},
            {
                "id": "modelA",
                "title": "Null / Model A",
                "scalars": clean_scalars(global_fit["perSeriesParams"]),
                "tables": [
                    make_table(
                        "model_a_params",
                        "Shared model parameters",
                        [("series", "Series", "string"), ("param", "Parameter", "string"), ("value", "Best-fit", "float64")],
                        mod_a_rows,
                    )
                ],
            },
            {
                "id": "modelB",
                "title": "Alternative / Model B",
                "scalars": clean_scalars({f["series"].id: f["params"] for f in indiv_fits}),
                "tables": [
                    make_table(
                        "model_b_params",
                        "Individual model parameters",
                        [("series", "Series", "string"), ("param", "Parameter", "string"), ("value", "Best-fit", "float64")],
                        mod_b_rows,
                    )
                ],
            },
        ]

    if mode != "twoModels":
        raise InvalidInputError("options.mode must be 'twoModels' or 'sharedVsIndividual'.")

    opts_a = options.get("modelA")
    opts_b = options.get("modelB")
    if not isinstance(opts_a, dict) or not isinstance(opts_b, dict):
        raise InvalidInputError("twoModels comparison requires options.modelA and options.modelB objects.")
    model_a = build_model_definition(opts_a)
    model_b = build_model_definition(opts_b)

    selected_ids = options.get("series")
    if selected_ids is not None:
        id_set = set(selected_ids)
        active = [s for s in active if s.id in id_set]
        if not active:
            raise InvalidInputError("Selected series not found or empty.")

    comp_scalars: dict[str, Any] = {}
    comp_rows: list[list[Any]] = []
    mod_a_scalars: dict[str, Any] = {}
    mod_b_scalars: dict[str, Any] = {}
    mod_a_rows: list[list[Any]] = []
    mod_b_rows: list[list[Any]] = []

    for idx, s in enumerate(active):
        ctx.check_cancelled()
        fa = fit_single_series(s, model_a, opts_a, alpha, ctx)
        fb = fit_single_series(s, model_b, opts_b, alpha, ctx)
        comp = _compare_ss_and_aicc(
            model_a.name,
            fa["n"],
            fa["k"],
            fa["df"],
            fa["sse"],
            model_b.name,
            fb["n"],
            fb["k"],
            fb["df"],
            fb["sse"],
            alpha,
        )
        comp_scalars[s.id] = clean_scalars(comp)
        comp_rows.append(
            [
                s.title,
                comp["ssA"],
                comp["dfA"],
                comp["ssB"],
                comp["dfB"],
                comp["fTest"]["f"],
                comp["fTest"]["pValue"],
                comp["fTest"]["preferred"],
                comp["aiccA"],
                comp["aiccB"],
                comp["aicc"]["deltaAicc"],
                comp["aicc"]["probB"],
                comp["aicc"]["preferred"],
            ]
        )
        mod_a_scalars[s.id] = clean_scalars(fa["params"])
        mod_b_scalars[s.id] = clean_scalars(fb["params"])
        for pname, pinfo in fa["paramResults"].items():
            mod_a_rows.append([s.title, pname, pinfo["value"], pinfo["se"], pinfo["ciLower"], pinfo["ciUpper"]])
        for pname, pinfo in fb["paramResults"].items():
            mod_b_rows.append([s.title, pname, pinfo["value"], pinfo["se"], pinfo["ciLower"], pinfo["ciUpper"]])
        ctx.report_progress((idx + 1) / len(active))

    comp_tbl = make_table(
        "model_comparison",
        f"Model comparison · {model_a.name} vs. {model_b.name}",
        [
            ("series", "Series", "string"),
            ("ssA", "SS (A)", "float64"),
            ("dfA", "DF (A)", "int64"),
            ("ssB", "SS (B)", "float64"),
            ("dfB", "DF (B)", "int64"),
            ("f", "F", "float64"),
            ("pValue", "F test P", "float64"),
            ("fPref", "F preferred", "string"),
            ("aiccA", "AICc (A)", "float64"),
            ("aiccB", "AICc (B)", "float64"),
            ("deltaAicc", "ΔAICc (B−A)", "float64"),
            ("probB", "Prob. B", "float64"),
            ("aiccPref", "AICc preferred", "string"),
        ],
        comp_rows,
    )
    tbl_a = make_table(
        "model_a_params",
        f"Model A · {model_a.name}",
        [
            ("series", "Series", "string"),
            ("param", "Parameter", "string"),
            ("value", "Best-fit", "float64"),
            ("se", "SE", "float64"),
            ("ciLo", "95% CI lo", "float64"),
            ("ciHi", "95% CI hi", "float64"),
        ],
        mod_a_rows,
    )
    tbl_b = make_table(
        "model_b_params",
        f"Model B · {model_b.name}",
        [
            ("series", "Series", "string"),
            ("param", "Parameter", "string"),
            ("value", "Best-fit", "float64"),
            ("se", "SE", "float64"),
            ("ciLo", "95% CI lo", "float64"),
            ("ciHi", "95% CI hi", "float64"),
        ],
        mod_b_rows,
    )
    return [
        {"id": "comparison", "title": "Model comparison", "scalars": comp_scalars, "tables": [comp_tbl]},
        {"id": "modelA", "title": "Null / Model A", "scalars": mod_a_scalars, "tables": [tbl_a]},
        {"id": "modelB", "title": "Alternative / Model B", "scalars": mod_b_scalars, "tables": [tbl_b]},
    ]
