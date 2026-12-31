//! Versioned statistical operation registry and schema compatibility rules.
use crate::{Fallible, TableSchema};
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum SchemaKind {
    MultipleVariables,
    Xy,
    Column,
    Grouped,
    Contingency,
    Survival,
    PartsOfWhole,
    Nested,
}

impl TableSchema {
    pub fn kind(&self) -> SchemaKind {
        match self {
            TableSchema::MultipleVariables { .. } => SchemaKind::MultipleVariables,
            TableSchema::Contingency { .. } => SchemaKind::Contingency,
            TableSchema::Survival { .. } => SchemaKind::Survival,
            TableSchema::PartsOfWhole { .. } => SchemaKind::PartsOfWhole,

            TableSchema::Xy { .. } => SchemaKind::Xy,
            TableSchema::Column { .. } => SchemaKind::Column,
            TableSchema::Grouped { .. } => SchemaKind::Grouped,
            TableSchema::Nested { .. } => SchemaKind::Nested,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ResultTabSpec {
    pub id: String,
    pub title: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OperationSpec {
    pub id: &'static str,
    pub version: u32,
    pub title: &'static str,
    pub schema: SchemaKind,
    pub input_slot: &'static str,
    pub attachment_role: &'static str,
    pub tabs: &'static [(&'static str, &'static str)],
}

/// Column analyses that also run on the data sets of an XY or Grouped table. A single row uses
/// its replicates as the values. Several rows use the average of each row's replicates.
const ALSO_BY_DATA_SET: &[&str] = &[
    "column.agreement",
    "column.describe",
    "column.frequency",
    "column.friedman",
    "column.ks",
    "column.normality",
    "column.one_way_anova",
    "column.pairwise",
    "column.qq",
    "column.ratio",
    "column.rout",
    "column.ttest",
];

impl OperationSpec {
    pub fn accepts(&self, kind: SchemaKind) -> bool {
        kind == self.schema
            || (matches!(kind, SchemaKind::Grouped | SchemaKind::Xy)
                && ALSO_BY_DATA_SET.contains(&self.id))
            // Rows are the first factor, whether they carry a label, an X value or neither.
            || (matches!(kind, SchemaKind::Xy | SchemaKind::Column)
                && self.id == "grouped.two_way_anova")
    }
}

pub const OPERATIONS: &[OperationSpec] = &[
    OperationSpec {
        id: "variables.correlation",
        version: 1,
        title: "Correlation matrix",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("matrix", "Correlations"),
            ("pValues", "P values"),
            ("pairs", "Pairs"),
        ],
    },
    OperationSpec {
        id: "variables.pca",
        version: 1,
        title: "Principal component analysis",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("variance", "Explained variance"),
            ("loadings", "Loadings"),
            ("scores", "Scores"),
        ],
    },
    OperationSpec {
        id: "variables.linear",
        version: 1,
        title: "Multiple linear regression",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("model", "Model fit"),
            ("coefficients", "Coefficients"),
            ("residuals", "Residuals"),
        ],
    },
    OperationSpec {
        id: "variables.logistic",
        version: 1,
        title: "Multiple logistic regression",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("model", "Model fit"),
            ("coefficients", "Odds ratios"),
            ("classification", "Classification"),
            ("roc", "ROC curve"),
            ("predictions", "Predictions"),
        ],
    },
    OperationSpec {
        id: "variables.poisson",
        version: 1,
        title: "Poisson regression",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("model", "Model fit"),
            ("coefficients", "Rate ratios (IRR)"),
            ("predictions", "Fitted counts"),
        ],
    },
    OperationSpec {
        id: "variables.cox",
        version: 1,
        title: "Cox proportional hazards regression",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("model", "Model fit"),
            ("coefficients", "Hazard ratios"),
            ("predictions", "Relative hazard"),
        ],
    },
    OperationSpec {
        id: "contingency.independence",
        version: 1,
        title: "Contingency analysis",
        schema: SchemaKind::Contingency,
        input_slot: "sample",
        attachment_role: "contingency.v1",
        tabs: &[
            ("summary", "Tests & estimates"),
            ("cells", "Observed & expected"),
        ],
    },
    OperationSpec {
        id: "survival.kaplan_meier",
        version: 1,
        title: "Kaplan–Meier survival",
        schema: SchemaKind::Survival,
        input_slot: "sample",
        attachment_role: "survival.v1",
        tabs: &[("summary", "Survival summary"), ("curve", "Life table")],
    },
    OperationSpec {
        id: "partsOfWhole.shares",
        version: 1,
        title: "Parts of whole",
        schema: SchemaKind::PartsOfWhole,
        input_slot: "sample",
        attachment_role: "partsOfWhole.v1",
        tabs: &[("summary", "Shares")],
    },
    OperationSpec {
        id: "nested.analyze",
        version: 1,
        title: "Nested t test / Nested ANOVA (REML)",
        schema: SchemaKind::Nested,
        input_slot: "sample",
        attachment_role: "nested.v1",
        tabs: &[
            ("summary", "Hierarchical REML summary"),
            ("comparisons", "Multiple comparisons"),
            ("varianceComponents", "Variance components & clusters"),
        ],
    },
    OperationSpec {
        id: "column.describe",
        version: 1,
        title: "Descriptive statistics",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("summary", "Summary")],
    },
    OperationSpec {
        id: "column.ttest",
        version: 1,
        title: "t tests",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("summary", "Test summary"), ("details", "Group statistics")],
    },
    OperationSpec {
        id: "column.one_way_anova",
        version: 1,
        title: "One-way ANOVA",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[
            ("anova", "ANOVA table"),
            ("multipleComparisons", "Multiple comparisons"),
            ("variances", "Variance & diagnostics"),
        ],
    },
    OperationSpec {
        id: "column.normality",
        version: 1,
        title: "Normality & lognormality",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("summary", "Normality tests")],
    },
    OperationSpec {
        id: "column.rout",
        version: 1,
        title: "Identify outliers (ROUT)",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[
            ("summary", "Outlier summary"),
            ("outliers", "Detected outliers"),
            ("cleaned", "Cleaned data"),
        ],
    },
    OperationSpec {
        id: "column.roc",
        version: 1,
        title: "ROC curve",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[
            ("summary", "AUC & test"),
            ("thresholds", "Sensitivity & specificity"),
            ("curve", "ROC curve"),
        ],
    },
    OperationSpec {
        id: "grouped.two_way_anova",
        version: 1,
        title: "Two-way ANOVA / Mixed-effects (REML)",
        schema: SchemaKind::Grouped,
        input_slot: "sample",
        attachment_role: "grouped.v1",
        tabs: &[
            ("anova", "ANOVA / Fixed effects"),
            ("multipleComparisons", "Multiple comparisons"),
            ("cellMeans", "Cell summaries"),
        ],
    },
    OperationSpec {
        id: "xy.linear_regression",
        version: 1,
        title: "Simple linear regression",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[
            ("summary", "Best-fit & tests"),
            ("comparison", "Slope & intercept comparison"),
            ("curve", "Fitted curve"),
            ("residuals", "Residuals"),
        ],
    },
    OperationSpec {
        id: "xy.nonlinear_regression",
        version: 1,
        title: "Nonlinear regression",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[
            ("summary", "Best-fit parameters"),
            ("diagnostics", "Goodness of fit & covariance"),
            ("curve", "Fitted curve"),
            ("residuals", "Residuals"),
        ],
    },
    OperationSpec {
        id: "xy.compare_models",
        version: 1,
        title: "Compare models (F test & AICc)",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[
            ("comparison", "Model comparison"),
            ("modelA", "Null / Model A"),
            ("modelB", "Alternative / Model B"),
        ],
    },
    OperationSpec {
        id: "xy.area_under_curve",
        version: 1,
        title: "Area under curve (AUC)",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("summary", "Total & net area"), ("peaks", "Peak summary")],
    },
    OperationSpec {
        id: "column.frequency",
        version: 1,
        title: "Frequency distribution",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("frequency", "Frequency distribution")],
    },
    OperationSpec {
        id: "column.qq",
        version: 1,
        title: "Normal Q–Q plot",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("quantiles", "Normal Q–Q plot")],
    },
    OperationSpec {
        id: "column.goodness",
        version: 1,
        title: "Observed vs. expected",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[
            ("fit", "Observed vs. expected"),
            ("contributions", "Category contributions"),
        ],
    },
    OperationSpec {
        id: "column.stack",
        version: 1,
        title: "Stack of P values",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("adjusted", "Stack of P values")],
    },
    OperationSpec {
        id: "xy.interpolate",
        version: 1,
        title: "Interpolate a standard curve",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("summary", "Interpolated X values"), ("parameters", "Standard curve"), ("curve", "Fitted curve")],
    },
    OperationSpec {
        id: "xy.deming",
        version: 1,
        title: "Deming (Model II) regression",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("summary", "Best-fit line"), ("curve", "Fitted line")],
    },
    OperationSpec {
        id: "xy.correlation",
        version: 1,
        title: "Correlation",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("summary", "Correlation with X")],
    },
    OperationSpec {
        id: "xy.smoother",
        version: 1,
        title: "LOWESS and spline curves",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("summary", "Summary"), ("curve", "Smooth curve")],
    },
    OperationSpec {
        id: "xy.logistic",
        version: 1,
        title: "Simple logistic regression",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("summary", "Best-fit & tests"), ("curve", "Fitted probability")],
    },
    OperationSpec {
        id: "contingency.mcnemar",
        version: 1,
        title: "McNemar's test (paired)",
        schema: SchemaKind::Contingency,
        input_slot: "sample",
        attachment_role: "contingency.v1",
        tabs: &[("summary", "McNemar's test")],
    },
    OperationSpec {
        id: "xy.calculus",
        version: 1,
        title: "Smooth, differentiate and integrate",
        schema: SchemaKind::Xy,
        input_slot: "sample",
        attachment_role: "xy.v1",
        tabs: &[("calculus", "Smooth, differentiate and integrate")],
    },
    OperationSpec {
        id: "variables.parallel",
        version: 1,
        title: "PCA parallel analysis",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[("parallel", "PCA parallel analysis")],
    },
    OperationSpec {
        id: "variables.hierarchical",
        version: 1,
        title: "Hierarchical clustering",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[
            ("clusters", "Cluster membership"),
            ("merges", "Linkage tree"),
        ],
    },
    OperationSpec {
        id: "variables.kmeans",
        version: 1,
        title: "K-means clustering",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[("clusters", "Cluster membership"), ("centers", "Centers")],
    },
    OperationSpec {
        id: "column.ratio",
        version: 1,
        title: "Ratio paired t test",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("ratio", "Ratio paired t test")],
    },
    OperationSpec {
        id: "column.agreement",
        version: 1,
        title: "Bland–Altman plot",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("agreement", "Bland–Altman plot")],
    },
    OperationSpec {
        id: "column.ks",
        version: 1,
        title: "Two-sample Kolmogorov–Smirnov",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("ks", "Two-sample Kolmogorov–Smirnov")],
    },
    OperationSpec {
        id: "column.friedman",
        version: 1,
        title: "Friedman test",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("friedman", "Friedman test")],
    },
    OperationSpec {
        id: "column.pairwise",
        version: 1,
        title: "Pairwise comparisons",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("pairs", "Pairwise comparisons")],
    },
    OperationSpec {
        id: "grouped.screen",
        version: 1,
        title: "Multiple tests by row",
        schema: SchemaKind::Grouped,
        input_slot: "sample",
        attachment_role: "grouped.v1",
        tabs: &[("screen", "Multiple tests by row")],
    },
    OperationSpec {
        id: "contingency.trend",
        version: 1,
        title: "Chi-square for trend",
        schema: SchemaKind::Contingency,
        input_slot: "sample",
        attachment_role: "contingency.v1",
        tabs: &[("trend", "Chi-square for trend")],
    },
    OperationSpec {
        id: "survival.comparison",
        version: 1,
        title: "Survival trend and risk sets",
        schema: SchemaKind::Survival,
        input_slot: "sample",
        attachment_role: "survival.v1",
        tabs: &[
            ("trend", "Survival trend and risk sets"),
            ("risk", "Number at risk"),
        ],
    },
    OperationSpec {
        id: "variables.factorial",
        version: 1,
        title: "Three-way and multifactor ANOVA",
        schema: SchemaKind::MultipleVariables,
        input_slot: "sample",
        attachment_role: "variables.v1",
        tabs: &[("factorial", "Three-way and multifactor ANOVA")],
    },
    OperationSpec {
        id: "column.power",
        version: 1,
        title: "Sample size and power",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[("power", "Sample size and power")],
    },
    OperationSpec {
        id: "column.monte_carlo",
        version: 1,
        title: "Monte Carlo simulation",
        schema: SchemaKind::Column,
        input_slot: "sample",
        attachment_role: "column.v1",
        tabs: &[
            ("simulation", "Monte Carlo simulation"),
            ("runs", "Simulation runs"),
        ],
    },
    OperationSpec {
        id: "contingency.simulate",
        version: 1,
        title: "Simulate 2 × 2 table",
        schema: SchemaKind::Contingency,
        input_slot: "sample",
        attachment_role: "contingency.v1",
        tabs: &[("simulated", "Simulate 2 × 2 table")],
    },
];

pub fn lookup_operation(id: &str, version: u32) -> Fallible<&'static OperationSpec> {
    match OPERATIONS.iter().find(|op| op.id == id) {
        Some(spec) if spec.version == version => Ok(spec),
        Some(spec) => Err(format!(
            "Unsupported version {version} for operation '{id}' (expected {}).",
            spec.version
        )),
        None => Err(format!("Unsupported analysis operation '{id}'.")),
    }
}

impl OperationSpec {
    pub fn tab_specs(&self) -> Vec<ResultTabSpec> {
        self.tabs
            .iter()
            .map(|(id, title)| ResultTabSpec {
                id: (*id).to_owned(),
                title: (*title).to_owned(),
            })
            .collect()
    }
}
