"""Registry of versioned scientific operations implemented in the Python worker."""

from __future__ import annotations

from typing import Any, Callable

import pyarrow as pa

from . import comparisons, curves, design, explore
from .common import AnalysisContext
from .correlation import correlation
from .variables import pca, linear, logistic, poisson, cox
from .frequencies import run_contingency, run_shares
from .survival import run_survival
from .nested import run_nested_analyze
from .roc_and_auc import run_column_roc, run_xy_area_under_curve
from .compare_models import run_xy_compare_models
from .describe import run_column_describe
from .linear_regression import run_xy_linear_regression
from .nonlinear_regression import run_xy_nonlinear_regression
from .normality import run_column_normality
from .one_way_anova import run_column_one_way_anova
from .rout import run_column_rout
from .ttest import run_column_ttest
from .two_way_anova import run_grouped_two_way_anova

OperationFn = Callable[
    [dict[str, tuple[dict[str, Any], pa.Table]], dict[str, Any], AnalysisContext],
    list[dict[str, Any]],
]

OPERATIONS: dict[str, tuple[int, OperationFn]] = {
    "contingency.independence": (1, run_contingency),
    "partsOfWhole.shares": (1, run_shares),
    "survival.kaplan_meier": (1, run_survival),
    "variables.correlation": (1, correlation),
    "variables.pca": (1, pca),
    "variables.linear": (1, linear),
    "variables.logistic": (1, logistic),
    "variables.poisson": (1, poisson),
    "variables.cox": (1, cox),
    "nested.analyze": (1, run_nested_analyze),
    "column.describe": (1, run_column_describe),
    "column.ttest": (1, run_column_ttest),
    "column.one_way_anova": (1, run_column_one_way_anova),
    "column.normality": (1, run_column_normality),
    "column.rout": (1, run_column_rout),
    "column.roc": (1, run_column_roc),
    "grouped.two_way_anova": (1, run_grouped_two_way_anova),
    "xy.linear_regression": (1, run_xy_linear_regression),
    "xy.nonlinear_regression": (1, run_xy_nonlinear_regression),
    "xy.compare_models": (1, run_xy_compare_models),
    "xy.area_under_curve": (1, run_xy_area_under_curve),
    "column.frequency": (1, explore.frequency),
    "column.qq": (1, explore.qq),
    "column.goodness": (1, explore.goodness),
    "column.stack": (1, explore.stack),
    "xy.calculus": (1, explore.calculus),
    "variables.parallel": (1, explore.parallel),
    "variables.hierarchical": (1, explore.hierarchical),
    "variables.kmeans": (1, explore.clustering),
    "column.ratio": (1, comparisons.ratio),
    "column.agreement": (1, comparisons.agreement),
    "column.ks": (1, comparisons.ks),
    "column.friedman": (1, comparisons.friedman),
    "column.pairwise": (1, comparisons.pairwise),
    "grouped.screen": (1, comparisons.screen),
    "contingency.trend": (1, comparisons.trend),
    "survival.comparison": (1, design.survival_comparison),
    "variables.factorial": (1, design.factorial),
    "column.power": (1, design.power),
    "column.monte_carlo": (1, design.monte_carlo),
    "contingency.simulate": (1, design.simulate),
    "xy.interpolate": (1, curves.interpolate_unknowns),
    "xy.deming": (1, curves.deming),
    "xy.correlation": (1, curves.xy_correlation),
    "xy.smoother": (1, curves.smooth_curve),
    "xy.logistic": (1, curves.simple_logistic),
    "contingency.mcnemar": (1, curves.mcnemar),
}


def operation_versions() -> dict[str, int]:
    return {name: version for name, (version, _) in OPERATIONS.items()}
