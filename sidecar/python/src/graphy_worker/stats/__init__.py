"""Registry of versioned scientific operations implemented in the Python worker."""

from __future__ import annotations

from typing import Any, Callable

import pyarrow as pa

from .common import AnalysisContext
from .variables import correlation, pca, linear
from .frequencies import run_contingency, run_shares
from .survival import run_survival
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
    "column.describe": (1, run_column_describe),
    "column.ttest": (1, run_column_ttest),
    "column.one_way_anova": (1, run_column_one_way_anova),
    "column.normality": (1, run_column_normality),
    "column.rout": (1, run_column_rout),
    "grouped.two_way_anova": (1, run_grouped_two_way_anova),
    "xy.linear_regression": (1, run_xy_linear_regression),
    "xy.nonlinear_regression": (1, run_xy_nonlinear_regression),
    "xy.compare_models": (1, run_xy_compare_models),
}


def operation_versions() -> dict[str, int]:
    return {name: version for name, (version, _) in OPERATIONS.items()}
