//! Turns the analyses stored in a `.prism` file into Graphy analyses with the same settings.
//! Anything Graphy cannot reproduce exactly is left out and listed in the import notes.
use document::{SchemaKind, TableSchema};
use serde_json::{json, Map, Value as Json};

/// One analysis as Prism stored it.
pub(crate) struct Stored {
    pub title: String,
    pub class: String,
    pub params: Json,
    /// The test its results came from, where the parameters alone are ambiguous.
    pub ran: Option<String>,
    /// Position of its data sheet among the sheets read, when it has exactly one.
    pub sheet: Option<usize>,
    /// Uids of the data sets it uses, in order.
    pub inputs: Vec<String>,
}

/// One analysis ready to create.
pub(crate) struct Ready {
    pub source: String,
    pub title: String,
    pub operation: &'static str,
    pub options: Json,
}

/// Where a converted analysis finds its table.
pub(crate) struct Target<'a> {
    pub schema: &'a TableSchema,
    /// Uid of every data set in table order. Group `i` has the id `c{i}`.
    pub uids: &'a [String],
}
impl Target<'_> {
    fn position(&self, reference: &Json) -> Option<usize> {
        if let Some(i) = reference.as_u64() {
            return usize::try_from(i).ok().filter(|i| *i < self.uids.len());
        }
        let uid = reference["col"]["uid"].as_str()?;
        self.uids.iter().position(|u| u == uid)
    }
    fn id(&self, reference: &Json) -> Option<String> {
        self.position(reference).map(|i| format!("c{i}"))
    }
}

const UNSUPPORTED: &str = "Graphy has no exact match for these settings";

fn text<'a>(value: &'a Json, path: &str) -> &'a str {
    value.pointer(path).and_then(Json::as_str).unwrap_or("")
}

/// 1 − α without the stray digits of floating point.
fn confidence(alpha: Option<f64>) -> f64 {
    let level = 1.0 - alpha.filter(|a| *a > 0.0 && *a < 0.5).unwrap_or(0.05);
    (level * 1e9).round() / 1e9
}

fn two_tailed(params: &Json) -> Result<(), String> {
    match text(params, "/options/pValueTailType") {
        "" | "P_VALUE_TWO_TAILED" => Ok(()),
        _ => Err("Prism picks the direction of one-tailed tests after seeing the data. Choose it yourself in Graphy".into()),
    }
}

/// Multiple comparisons: the method, what is compared, and against what.
fn comparisons(
    stored: &Stored,
    target: &Target,
    options: &mut Map<String, Json>,
    ranks: bool,
) -> Result<(), String> {
    let params = &stored.params;
    let tests = &params["postTests"]["pairwiseTests"];
    let design = text(tests, "/pairwiseDesign/type");
    let method = &tests["multipleComparisons"];
    if params["postTests"]["type"] != "PAIRWISE_TESTS" || design == "NO_TESTS" {
        options.insert("multipleComparisons".into(), json!("none"));
        return Ok(());
    }
    let (name, alpha) = match text(method, "/type") {
        "STATISTICAL" => (
            match text(method, "/statistical/test") {
                "TUKEY" => "tukey",
                "DUNNET" | "DUNNETT" => "dunnett",
                "BONFERRONI_SIDAK" => "sidak",
                "BONFERRONI_DUNN" => "bonferroni",
                "HOLM_SIDAK" => "holmSidak",
                "DUNN" => "dunn",
                "GAMES_HOWELL" => "gamesHowell",
                "TAMHANE_T2" => "tamhaneT2",
                "DUNNETT_T3" | "DUNNET_T3" => "dunnettT3",
                // Prism chose the test. Its results say which.
                "NO_TEST" => match stored.ran.as_deref().unwrap_or("") {
                    "Tukey" => "tukey",
                    "Dunnett" => "dunnett",
                    "Bonferroni-Šídák" => "sidak",
                    "Bonferroni-Dunn" => "bonferroni",
                    "Holm-Šídák" => "holmSidak",
                    "Dunn" => "dunn",
                    "No correction" => "lsd",
                    "" => "none",
                    _ => return Err(UNSUPPORTED.into()),
                },
                _ => return Err(UNSUPPORTED.into()),
            },
            method["statistical"]["options"]["significanceLevel"].as_f64(),
        ),
        "NO_CORRECTION" if !ranks => (
            "lsd",
            method["noCorrection"]["options"]["significanceLevel"].as_f64(),
        ),
        "FDR" if !ranks => (
            match text(method, "/fdr/test") {
                "BENJAMINI_KRIEGER_YEKUTIELI" => "bky",
                "BENJAMINI_HOCHBERG" => "bh",
                "BENJAMINI_YEKUTIELI" => "by",
                _ => return Err(UNSUPPORTED.into()),
            },
            method["fdr"]["options"]["discoveryLevel"].as_f64(),
        ),
        _ => return Err(UNSUPPORTED.into()),
    };
    options.insert("multipleComparisons".into(), json!(name));
    if name == "none" {
        return Ok(());
    }
    options.insert("confidenceLevel".into(), json!(confidence(alpha)));
    let compare = match design {
        "ALL_VS_ALL" => "all",
        "CONTROL_VS_ALL" => {
            let control = &tests["pairwiseDesign"]["controlID"];
            if let Some(id) = target.id(control) {
                options.insert("controlColumn".into(), json!(id));
            }
            if let Some(row) = control["row"]["idx"].as_u64() {
                options.insert("controlRow".into(), json!(row + 1));
            }
            if !options.contains_key("controlColumn") && !options.contains_key("controlRow") {
                return Err("its control group could not be matched to this table".into());
            }
            "control"
        }
        "SELECTED_VS_SELECTED" => {
            let pairs: Option<Vec<_>> = tests["pairwiseDesign"]["selectedPairIDList"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|pair| Some(json!([target.id(&pair[0])?, target.id(&pair[1])?])))
                .collect();
            let pairs = pairs
                .filter(|p| !p.is_empty())
                .ok_or("its selected pairs could not be matched to this table")?;
            options.insert("pairs".into(), json!(pairs));
            "selected"
        }
        _ => return Err(UNSUPPORTED.into()),
    };
    options.insert("comparisons".into(), json!(compare));
    Ok(())
}

fn need(target: &Target, kind: SchemaKind) -> Result<(), String> {
    need_for(target, kind, false)
}

fn need_for(target: &Target, kind: SchemaKind, two_way: bool) -> Result<(), String> {
    let actual = target.schema.kind();
    // Column analyses follow Prism's rule for the replicates of XY and Grouped tables.
    let similar = match kind {
        SchemaKind::Column => matches!(actual, SchemaKind::Grouped | SchemaKind::Xy),
        SchemaKind::Grouped => two_way && matches!(actual, SchemaKind::Column | SchemaKind::Xy),
        _ => false,
    };
    if actual == kind || similar {
        return Ok(());
    }
    Err(format!(
        "Graphy runs it on {} tables only",
        match kind {
            SchemaKind::Column => "Column, XY or Grouped",
            SchemaKind::Xy => "XY",
            SchemaKind::Grouped => "Grouped",
            SchemaKind::Contingency => "Contingency",
            SchemaKind::Survival => "Survival",
            SchemaKind::PartsOfWhole => "Parts of whole",
            SchemaKind::Nested => "Nested",
            SchemaKind::MultipleVariables => "Multiple variables",
        }
    ))
}

/// The Graphy analysis equal to a stored one, or why there is none.
pub(crate) fn convert(stored: &Stored, target: &Target) -> Result<(&'static str, Json), String> {
    let p = &stored.params;
    let mut o = Map::new();
    let alpha = p["options"]["significanceLevel"].as_f64();
    let level = p["options"]["confidenceLevel"]
        .as_f64()
        .map_or_else(|| confidence(alpha), |c| (c * 1e7).round() / 1e9);
    let chosen: Option<Vec<usize>> = stored
        .inputs
        .iter()
        .map(|u| target.uids.iter().position(|v| v == u))
        .collect();
    let chosen = chosen
        .filter(|c| !c.is_empty())
        .ok_or("its data sets could not be matched to this table")?;
    let ids: Vec<String> = chosen.iter().map(|i| format!("c{i}")).collect();
    let whole = chosen.iter().copied().eq(0..target.uids.len());
    let mut limit_sets = !whole;
    let mut set = |key: &str, value: Json| {
        o.insert(key.to_owned(), value);
    };
    let operation = match stored.class.as_str() {
        "T_TESTS_AND_NONPARAMETRIC" => {
            need(target, SchemaKind::Column)?;
            two_tailed(p)?;
            if ids.len() != 2 {
                return Err("it does not name two data sets".into());
            }
            limit_sets = false;
            set("columns", json!(ids));
            match text(p, "/experimentalDesign") {
                "RATIO_PAIRED_T_TEST" | "PAIRED_RATIO_T_TEST" => "column.ratio",
                "KOLMOGOROV_SMIRNOV_TEST" => "column.ks",
                design => {
                    let test = match design {
                        "UNPAIRED_T_TEST" => "unpaired",
                        "WELCH_T_TEST" => "welch",
                        "PAIRED_T_TEST" => "paired",
                        "MANN_WHITNEY_TEST" => "mannWhitney",
                        "WILCOXON_TEST" => "wilcoxon",
                        _ => return Err(UNSUPPORTED.into()),
                    };
                    set("testType", json!(test));
                    set("tail", json!("twoSided"));
                    set("confidenceLevel", json!(level));
                    "column.ttest"
                }
            }
        }
        "ONE_SAMPLE_TESTS" => {
            need(target, SchemaKind::Column)?;
            two_tailed(p)?;
            let value = p["calc"]["hypotheticalValue"]
                .as_f64()
                .ok_or("its hypothetical value is missing")?;
            set(
                "testType",
                json!(match text(p, "/experimentalDesign") {
                    "ONE_SAMPLE_T_TEST" => "oneSample",
                    "WILCOXON_SIGNED_RANK_TEST" => "oneSampleWilcoxon",
                    _ => return Err(UNSUPPORTED.into()),
                }),
            );
            set("hypotheticalMean", json!(value));
            set("tail", json!("twoSided"));
            set("confidenceLevel", json!(level));
            "column.ttest"
        }
        "ONE_WAY_ANOVA" => {
            need(target, SchemaKind::Column)?;
            let model = match text(p, "/experimentalDesign") {
                "ORDINARY_ANOVA" => "ordinary",
                "REPEATED_MEASURES_ANOVA" => "repeatedMeasures",
                "KRUSKAL_WALLIS_TEST" => "kruskalWallis",
                "FRIEDMAN_TEST" => "friedman",
                "WELCH_ANOVA" => "welch",
                "BROWN_FORSYTHE_ANOVA" => "brownForsythe",
                _ => return Err(UNSUPPORTED.into()),
            };
            set("model", json!(model));
            set("confidenceLevel", json!(level));
            if model == "repeatedMeasures" {
                set(
                    "assumeSphericity",
                    json!(p["repeatedMeasures"]["assumeSphericity"] == true),
                );
            }
            comparisons(stored, target, &mut o, matches!(model, "kruskalWallis" | "friedman"))?;
            "column.one_way_anova"
        }
        "TWO_WAY_ANOVA" => {
            need_for(target, SchemaKind::Grouped, true)?;
            let design = text(p, "/experimentalDesign");
            let factor = match design {
                "ORDINARY_ANOVA" => None,
                "REPEATED_MEASURES_BY_ROWS" => Some("rows"),
                "REPEATED_MEASURES_BY_COLS" => Some("columns"),
                "REPEATED_MEASURES_BY_BOTH_FACTORS" => Some("both"),
                _ => return Err(UNSUPPORTED.into()),
            };
            set(
                "model",
                json!(match factor {
                    None => "ordinary",
                    Some(_) if p["repeatedMeasures"]["method"] == "REML" => "reml",
                    Some(_) => "repeatedMeasures",
                }),
            );
            if let Some(factor) = factor {
                set("repeatedFactor", json!(factor));
                set(
                    "assumeSphericity",
                    json!(p["repeatedMeasures"]["assumeSphericity"] == true),
                );
            }
            set(
                "includeInteraction",
                json!(p["options"]["includeInteractionTerm"] != false),
            );
            set("confidenceLevel", json!(level));
            comparisons(stored, target, &mut o, false)?;
            if o["multipleComparisons"] != "none" {
                let family = match text(p, "/postTests/pairwiseTests/meansDesignType") {
                    "COMPARE_CELLS_BY_COLUMNS_WITHIN_ROWS_SEPARATE_FAMILIES" => "withinRows",
                    "COMPARE_CELLS_BY_COLUMNS_WITHIN_ROWS_SINGLE_FAMILY" => "withinRowsSingle",
                    "COMPARE_CELLS_BY_ROWS_WITHIN_COLUMNS_SEPARATE_FAMILIES" => "withinColumns",
                    "COMPARE_CELLS_BY_ROWS_WITHIN_COLUMNS_SINGLE_FAMILY" => "withinColumnsSingle",
                    "COMPARE_CELLS" => "allCells",
                    "COMPARE_COLUMNS" => "columnMeans",
                    "COMPARE_ROWS" => "rowMeans",
                    "COMPARE_CELLS_DIFFER_BY_ONE_FACTOR_SEPARATE_FAMILIES" => "oneFactor",
                    "COMPARE_CELLS_DIFFER_BY_ONE_FACTOR_TWO_ROW_AND_COLUMN_FAMILIES" => {
                        "oneFactorTwoFamilies"
                    }
                    "COMPARE_CELLS_DIFFER_BY_ONE_FACTOR_SINGLE_FAMILY" => "oneFactorSingle",
                    _ => return Err(UNSUPPORTED.into()),
                };
                if o["comparisons"] == "selected" {
                    return Err("Graphy cannot compare hand-picked cells in a two-way ANOVA".into());
                }
                o.insert("compareFamily".into(), json!(family));
            }
            "grouped.two_way_anova"
        }
        "NORMALITY_TESTS" => {
            need(target, SchemaKind::Column)?;
            set("alpha", json!(alpha.unwrap_or(0.05)));
            set("testLognormal", json!(p["calc"]["testforLognormality"] == true));
            "column.normality"
        }
        "DESCRIPTIVE_STATISTICS" | "COLUMN_STATISTICS" => {
            need(target, SchemaKind::Column)?;
            set("confidenceLevel", json!(level));
            set("quartileMethod", json!("weibull"));
            "column.describe"
        }
        "SIMPLE_LINEAR_REGRESSION" => {
            need(target, SchemaKind::Xy)?;
            let fixed = p["model"]["constrainLineToFixedPoint"] == true;
            let origin = p["model"]["fixedPoint"]["x"] == 0.0 && p["model"]["fixedPoint"]["y"] == 0.0;
            if fixed && !origin {
                return Err("Graphy can force a line through the origin only".into());
            }
            set("forceOrigin", json!(fixed));
            set(
                "replicatesMode",
                json!(if p["data"]["handleReplicatesAs"] == "AVERAGE" { "means" } else { "individual" }),
            );
            set("confidenceLevel", json!(level));
            "xy.linear_regression"
        }
        "MULTIPLE_TWO_SAMPLE_TESTS" => {
            need(target, SchemaKind::Grouped)?;
            two_tailed(p)?;
            if ids.len() != 2 {
                return Err("it does not name two data sets".into());
            }
            limit_sets = false;
            set("columns", json!(ids));
            let test = match stored.ran.as_deref() {
                Some("unpairedEqualSDTTestModel") => "unpaired",
                Some("unpairedUnequalSDTTestModel") => "welch",
                Some("pairedTTestModel") => "paired",
                Some("ratioPairedTTestModel" | "pairedRatioTTestModel") => "ratioPaired",
                Some("mannWhitneyTestModel") => "mannWhitney",
                Some("wilcoxonTestModel") => "wilcoxon",
                _ => return Err("the file does not say which test it ran".into()),
            };
            set("screenMethod", json!(test));
            let method = &p["multipleComparisons"];
            let (name, rate) = match text(method, "/type") {
                "FDR" => (
                    match text(method, "/fdr/test") {
                        "BENJAMINI_KRIEGER_YEKUTIELI" => "bky",
                        "BENJAMINI_HOCHBERG" => "bh",
                        "BENJAMINI_YEKUTIELI" => "by",
                        _ => return Err(UNSUPPORTED.into()),
                    },
                    method["fdr"]["options"]["discoveryLevel"].as_f64().map(|q| q / 100.0),
                ),
                "STATISTICAL" => (
                    match text(method, "/statistical/test") {
                        "HOLM_SIDAK" => "holmSidak",
                        "BONFERRONI_SIDAK" => "sidak",
                        "BONFERRONI_DUNN" => "bonferroni",
                        _ => return Err(UNSUPPORTED.into()),
                    },
                    method["statistical"]["options"]["significanceLevel"].as_f64(),
                ),
                "NO_CORRECTION" => (
                    "none",
                    method["noCorrection"]["options"]["significanceLevel"].as_f64(),
                ),
                _ => return Err(UNSUPPORTED.into()),
            };
            set("correction", json!(name));
            set("alpha", json!(rate.unwrap_or(0.05)));
            "grouped.screen"
        }
        "CONTINGENCY_TABLE" => {
            need(target, SchemaKind::Contingency)?;
            two_tailed(p)?;
            if !whole {
                return Err("it uses only some columns of the table".into());
            }
            set("confidenceLevel", json!(level));
            "contingency.independence"
        }
        "IDENTIFY_OUTLIERS" => {
            need(target, SchemaKind::Column)?;
            match text(p, "/calc/method") {
                "ROUT" => {
                    set("method", json!("rout"));
                    set("qPercent", json!(p["calc"]["q"].as_f64().ok_or(UNSUPPORTED)?));
                }
                "GRUBBS_SINGLE" => {
                    set("method", json!("grubbs"));
                    set("alpha", json!(p["calc"]["alpha"].as_f64().ok_or(UNSUPPORTED)?));
                }
                _ => return Err(UNSUPPORTED.into()),
            }
            "column.rout"
        }
        "SURVIVAL" => {
            need(target, SchemaKind::Survival)?;
            let code = |key: &str, want: f64| p["data"][key].as_f64().is_none_or(|c| c == want);
            if !code("eventCode", 1.0) || !code("censorCode", 0.0) {
                return Err("it uses other codes than 1 for an event and 0 for censored".into());
            }
            "survival.kaplan_meier"
        }
        "AREA_UNDER_CURVE" => {
            need(target, SchemaKind::Xy)?;
            let calc = &p["calc"];
            if calc["baseline"]["useSpecificValue"] == false
                || calc["peak"]["height"]["definePeakByAmplitudePercentage"] == false
                || calc["peak"]["width"]["ignoreNarrowPeak"] == true
            {
                return Err(UNSUPPORTED.into());
            }
            set("baseline", json!(calc["baseline"]["value"].as_f64().ok_or(UNSUPPORTED)?));
            let percent = calc["peak"]["height"]["minimumAmplitudePercentage"]
                .as_f64()
                .ok_or(UNSUPPORTED)?;
            set("ignorePeaksBelow", json!(percent / 100.0));
            "xy.area_under_curve"
        }
        "CORRELATION" => {
            need(target, SchemaKind::MultipleVariables)?;
            two_tailed(p)?;
            let design = &p["pairwiseDesign"];
            let picked: Option<Vec<String>> = match text(design, "/type") {
                "SELECTED_VS_SELECTED" => design["selectedPairID"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|v| target.id(v))
                    .collect(),
                _ => Some(ids.clone()),
            };
            let TableSchema::MultipleVariables { columns } = target.schema else {
                return Err(UNSUPPORTED.into());
            };
            let picked: Vec<String> = picked
                .ok_or("its variables could not be matched to this table")?
                .into_iter()
                .filter(|id| {
                    columns.iter().any(|c| c.id == *id && c.role == document::VariableRole::Continuous)
                })
                .collect();
            if picked.len() < 2 {
                return Err("it needs two number variables".into());
            }
            limit_sets = false;
            set("columns", json!(picked));
            set(
                "method",
                json!(match text(p, "/experimentalDesign") {
                    "PARAMETRIC" => "pearson",
                    "NONPARAMETRIC" => "spearman",
                    _ => return Err(UNSUPPORTED.into()),
                }),
            );
            set("tail", json!("twoSided"));
            set("confidenceLevel", json!(level));
            set("excludeIncompleteRows", json!(p["options"]["excludeIncompleteRows"] == true));
            "variables.correlation"
        }
        "NESTED_T_TEST" | "ONE_WAY_NESTED_ANOVA" => {
            need(target, SchemaKind::Nested)?;
            set("confidenceLevel", json!(level));
            if stored.class == "NESTED_T_TEST" {
                set("multipleComparisons", json!("none"));
            } else {
                comparisons(stored, target, &mut o, false)?;
            }
            "nested.analyze"
        }
        _ => return Err("Graphy cannot recreate this kind of analysis automatically".into()),
    };
    if limit_sets {
        o.insert("dataSets".into(), json!(ids));
    }
    Ok((operation, Json::Object(o)))
}
