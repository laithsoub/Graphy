//! Graphs of an analysis result: volcano, forest, residuals, histograms, Q–Q, Bland–Altman, ROC.
//! Each figure reads the stored result tables by column key, never by position.
use document::*;
use serde_json::{json, Value as Json};

pub struct Figure {
    pub name: &'static str,
    pub plot_type: PlotType,
    pub x_title: String,
    pub y_title: String,
    pub x_scale: AxisScale,
    pub categories: Vec<String>,
    pub series: Vec<Json>,
    pub curves: Vec<Line>,
    pub guides: Vec<Json>,
    pub bin_width: Option<f64>,
    /// Other ways to look at the same table.
    pub views: Vec<(&'static str, &'static str)>,
    /// A number written on the graph: the text before it, its results tab and its name there.
    pub value: Option<(&'static str, &'static str, &'static str)>,
    /// Color of each data set by its ID, also of one that is empty for now.
    colors: Vec<(&'static str, &'static str)>,
    size: f64,
    show_points: bool,
    point_labels: u32,
    y_from_zero: bool,
}

pub struct Line {
    pub title: String,
    pub points: Vec<Json>,
    pub dashed: bool,
}
/// Adds one point to the line of a data set.
fn trace(lines: &mut Vec<Line>, title: &str, x: f64, y: f64) {
    let point = json!({"x": x, "y": y, "ciLower": null, "ciUpper": null});
    match lines.iter_mut().find(|l| l.title == title) {
        Some(l) => l.points.push(point),
        None => lines.push(Line { title: title.to_owned(), points: vec![point], dashed: false }),
    }
}

struct Rows<'a> {
    table: &'a ResultTable,
}
impl<'a> Rows<'a> {
    fn of(tab: &'a ResultTabData) -> Option<Self> {
        tab.tables.first().filter(|t| !t.rows.is_empty()).map(|table| Self { table })
    }
    fn at(&self, key: &str) -> Option<usize> {
        self.table.columns.iter().position(|c| c.key == key)
    }
    fn title(&self, key: &str) -> String {
        self.at(key).map_or(String::new(), |i| self.table.columns[i].title.clone())
    }
    fn number(&self, row: &[Json], key: &str) -> Option<f64> {
        row.get(self.at(key)?)?.as_f64().filter(|v| v.is_finite())
    }
    fn text(&self, row: &[Json], key: &str) -> String {
        match self.at(key).and_then(|i| row.get(i)) {
            Some(Json::String(s)) => s.clone(),
            Some(Json::Null) | None => String::new(),
            Some(v) => v.to_string(),
        }
    }
}

struct Set {
    id: String,
    title: String,
    points: Vec<Json>,
    groups: Vec<Json>,
}
impl Set {
    fn new(id: impl Into<String>, title: impl Into<String>) -> Self {
        Self { id: id.into(), title: title.into(), points: vec![], groups: vec![] }
    }
    fn point(&mut self, row: usize, x: f64, y: f64, label: String) {
        self.points.push(json!({
            "row": row, "col": 0, "rowId": format!("r{}", row + 1), "x": x, "y": y,
            "excluded": false, "categoryIndex": 0, "replicateIndex": 0, "label": label,
        }));
    }
    fn group(&mut self, index: usize, x: f64, mean: f64, low: f64, high: f64, label: &str) {
        self.groups.push(json!({
            "x": x, "categoryIndex": index, "label": label,
            "summary": {
                "n": 1, "mean": mean, "sd": 0, "sem": 0, "ci95": 0,
                "errorLow": mean - low, "errorHigh": high - mean,
                "min": low, "q25": mean, "median": mean, "q75": mean, "max": high,
                "whiskerLow": low, "whiskerHigh": high, "kde": [],
            },
        }));
    }
    fn json(self) -> Json {
        json!({"id": self.id, "title": self.title, "points": self.points, "groups": self.groups})
    }
}
/// Finds the set of one sample, or starts it.
fn set<'a>(sets: &'a mut Vec<Set>, id: &str, title: &str) -> &'a mut Set {
    let at = sets.iter().position(|s| s.id == id).unwrap_or_else(|| {
        sets.push(Set::new(id, title));
        sets.len() - 1
    });
    &mut sets[at]
}
fn guide(axis: &str, value: f64, label: &str) -> Json {
    json!({"axis": axis, "value": value, "label": label, "dashed": true, "color": "#64748b"})
}

/// The figure for one results tab, or None where a table says it best.
pub fn figure(operation: &str, cache: &AnalysisCache, tab: &str, view: Option<&str>) -> Option<Figure> {
    let find = |id: &str| cache.tabs.iter().find(|t| t.id == id);
    let tab = find(tab)?;
    let rows = Rows::of(tab)?;
    let data = &rows.table.rows;
    let mut f = Figure {
        name: "",
        plot_type: PlotType::Scatter,
        x_title: String::new(),
        y_title: String::new(),
        x_scale: AxisScale::Linear,
        categories: vec![],
        series: vec![],
        curves: vec![],
        guides: vec![],
        bin_width: None,
        views: vec![],
        value: None,
        colors: vec![],
        size: 3.5,
        show_points: true,
        point_labels: 0,
        y_from_zero: false,
    };
    let mut sets: Vec<Set> = vec![];
    match (operation, tab.id.as_str()) {
        ("grouped.screen", "screen") => {
            f.name = "Volcano plot";
            let folds = data.iter().any(|r| rows.number(r, "fold").is_some());
            let across = if folds { "fold" } else { "effect" };
            let [a, b] = ["a", "b"].map(|k| rows.title(k).trim_start_matches("Mean ").to_owned());
            f.x_title = if folds { format!("Log₂ fold change ({b} / {a})") } else { rows.title("effect") };
            f.y_title = format!("−log₁₀ {}", rows.title("adj"));
            f.colors = vec![("none", "#94a3b8"), ("up", "#dc2626"), ("down", "#2563eb")];
            f.point_labels = 10;
            f.y_from_zero = true;
            sets = vec![
                Set::new("none", "Not significant"),
                Set::new("up", format!("Higher in {b}")),
                Set::new("down", format!("Lower in {b}")),
            ];
            for (i, r) in data.iter().enumerate() {
                let (Some(x), Some(p)) = (rows.number(r, across), rows.number(r, "adj")) else {
                    continue;
                };
                let hit = rows.at("reject").and_then(|c| r.get(c)).and_then(Json::as_bool) == Some(true);
                let at = if !hit { 0 } else if x >= 0.0 { 1 } else { 2 };
                sets[at].point(i, x, -p.max(1e-300).log10(), rows.text(r, "row"));
            }
            if data.len() > 500 {
                f.size = 2.0;
            }
            if let Some(alpha) = tab.scalars.get("alpha").and_then(Json::as_f64).filter(|a| *a > 0.0) {
                f.guides.push(guide("y", -alpha.log10(), &format!("{} = {alpha}", rows.title("adj"))));
            }
        }
        (_, "multipleComparisons" | "comparisons") if rows.at("ciLower").is_some() => {
            f.name = "Forest plot";
            f.x_title = format!("Difference between means, {}", rows.title("ciLower").replace(" lower", ""));
            forest(&mut f, &mut sets, &rows, "comparison", ["meanDiff", "ciLower", "ciUpper"], 0.0);
        }
        ("variables.linear", "coefficients") => {
            f.name = "Forest plot";
            f.x_title = "Coefficient, 95% CI".into();
            forest(&mut f, &mut sets, &rows, "term", ["estimate", "lower", "upper"], 0.0);
        }
        ("variables.logistic", "coefficients") => {
            f.name = "Forest plot";
            f.x_title = "Odds ratio, 95% CI".into();
            f.x_scale = AxisScale::Log10;
            forest(&mut f, &mut sets, &rows, "term", ["oddsRatio", "orLower", "orUpper"], 1.0);
        }
        ("variables.cox", "coefficients") => {
            f.name = "Forest plot";
            f.x_title = "Hazard ratio, 95% CI".into();
            f.x_scale = AxisScale::Log10;
            forest(&mut f, &mut sets, &rows, "term", ["hazardRatio", "hrLower", "hrUpper"], 1.0);
        }
        ("variables.poisson", "coefficients") => {
            f.name = "Forest plot";
            f.x_title = "Incidence rate ratio, 95% CI".into();
            f.x_scale = AxisScale::Log10;
            forest(&mut f, &mut sets, &rows, "term", ["irr", "irrLower", "irrUpper"], 1.0);
        }
        ("xy.nonlinear_regression" | "xy.linear_regression", "residuals") => {
            f.name = "Residual plot";
            f.views = vec![("x", "Against X"), ("fitted", "Against fitted Y")];
            let across = if view == Some("fitted") { "yPred" } else { "x" };
            f.x_title = if view == Some("fitted") { "Fitted Y".into() } else { "X".into() };
            f.y_title = "Residual".into();
            f.guides.push(guide("y", 0.0, ""));
            for (i, r) in data.iter().enumerate() {
                if let (Some(x), Some(y)) = (rows.number(r, across), rows.number(r, "residual")) {
                    let name = rows.text(r, "series");
                    set(&mut sets, &name, &name).point(i, x, y, format!("Row {}", rows.text(r, "rowId")));
                }
            }
        }
        ("variables.linear" | "variables.poisson", "residuals" | "predictions") => {
            f.name = "Residual plot";
            f.x_title = "Fitted value".into();
            f.y_title = "Residual".into();
            f.guides.push(guide("y", 0.0, ""));
            let mut one = Set::new("residuals", "Residuals");
            for (i, r) in data.iter().enumerate() {
                if let (Some(x), Some(y)) = (rows.number(r, "fitted"), rows.number(r, "residual")) {
                    one.point(i, x, y, rows.text(r, "label"));
                }
            }
            sets.push(one);
        }
        ("variables.correlation", "pairs") => {
            f.name = "Forest plot";
            f.x_title = format!("Correlation, {}", rows.title("low").replace(" lower", ""));
            forest(&mut f, &mut sets, &rows, "pair", ["r", "low", "high"], 0.0);
        }
        ("variables.pca", "variance") => {
            f.name = "Scree plot";
            f.x_title = "Principal component".into();
            f.y_title = "Variance explained (%)".into();
            f.y_from_zero = true;
            let mut one = Set::new("variance", "Variance");
            for (i, r) in data.iter().enumerate() {
                if let Some(y) = rows.number(r, "percent") {
                    one.point(i, i as f64 + 1.0, y, rows.text(r, "component"));
                    trace(&mut f.curves, "Variance", i as f64 + 1.0, y);
                }
            }
            sets.push(one);
        }
        ("variables.pca", "scores" | "loadings") => {
            let scores = tab.id == "scores";
            f.name = if scores { "Score plot" } else { "Loading plot" };
            f.point_labels = if scores { 10 } else { 50 };
            let pairs = [("12", "PC1 and PC2"), ("13", "PC1 and PC3"), ("23", "PC2 and PC3")];
            let known = |n: &str| rows.at(&format!("pc{n}")).is_some();
            f.views = pairs.into_iter().filter(|(id, _)| known(&id[..1]) && known(&id[1..])).collect();
            let pair = f.views.iter().find(|(id, _)| view == Some(id)).or(f.views.first())?.0;
            let [a, b] = [&pair[..1], &pair[1..]].map(|n| format!("pc{n}"));
            let share = |key: &str| {
                let name = key.to_uppercase();
                let table = Rows::of(find("variance")?)?;
                let row = table.table.rows.iter().find(|r| table.text(r, "component") == name)?;
                Some(format!("{name} ({:.1}%)", table.number(row, "percent")?))
            };
            f.x_title = share(&a).unwrap_or_else(|| a.to_uppercase());
            f.y_title = share(&b).unwrap_or_else(|| b.to_uppercase());
            f.guides = vec![guide("x", 0.0, ""), guide("y", 0.0, "")];
            f.colors = vec![("cases", "#0f766e"), ("variables", "#d97706")];
            let mut cases = Set::new("cases", "Cases");
            let mut reach: f64 = 0.0;
            if scores {
                for (i, r) in data.iter().enumerate() {
                    if let (Some(x), Some(y)) = (rows.number(r, &a), rows.number(r, &b)) {
                        let name = rows.text(r, "label");
                        cases.point(i, x, y, if name.is_empty() { format!("Row {}", i + 1) } else { name });
                        reach = reach.max(x.hypot(y));
                    }
                }
            }
            // Variables as lines from the middle, stretched to the size of the cases.
            let weights = Rows::of(find("loadings")?)?;
            let tips: Vec<(f64, f64, String)> = weights
                .table
                .rows
                .iter()
                .filter_map(|r| Some((weights.number(r, &a)?, weights.number(r, &b)?, weights.text(r, "name"))))
                .collect();
            let longest = tips.iter().map(|t| t.0.hypot(t.1)).fold(0.0, f64::max);
            let stretch = if scores && longest > 0.0 { 0.85 * reach / longest } else { 1.0 };
            let mut variables = Set::new("variables", "Variables");
            for (i, (x, y, name)) in tips.into_iter().enumerate() {
                variables.point(i, x * stretch, y * stretch, name);
                trace(&mut f.curves, "Variables", 0.0, 0.0);
                trace(&mut f.curves, "Variables", x * stretch, y * stretch);
            }
            sets.extend([cases, variables]);
        }
        ("column.frequency", _) => {
            f.name = "Histogram";
            f.plot_type = PlotType::Bar;
            f.views = vec![("count", "Count"), ("percent", "Percent"), ("cumulative", "Cumulative percent")];
            let up = match view {
                Some("percent") => "percent",
                Some("cumulative") => "cumulative",
                _ => "count",
            };
            f.x_title = "Value".into();
            f.y_title = match up {
                "percent" => "Percent of values".into(),
                "cumulative" => "Cumulative percent".into(),
                _ => "Number of values".into(),
            };
            f.show_points = false;
            for (i, r) in data.iter().enumerate() {
                let (Some(low), Some(high), Some(y)) =
                    (rows.number(r, "low"), rows.number(r, "high"), rows.number(r, up))
                else {
                    continue;
                };
                f.bin_width = Some(f.bin_width.map_or(high - low, |w: f64| w.min(high - low)));
                let middle = low + (high - low) / 2.0;
                set(&mut sets, &rows.text(r, "id"), &rows.text(r, "series")).group(i, middle, y, y, y, "");
            }
        }
        ("column.qq", _) => {
            f.name = "Normal Q–Q plot";
            f.x_title = "Normal quantile".into();
            f.y_title = "Observed value".into();
            for (i, r) in data.iter().enumerate() {
                let (Some(x), Some(y)) = (rows.number(r, "z"), rows.number(r, "value")) else {
                    continue;
                };
                let name = rows.text(r, "series");
                set(&mut sets, &rows.text(r, "id"), &name).point(i, x, y, name.clone());
                if let Some(line) = rows.number(r, "expected") {
                    trace(&mut f.curves, &name, x, line);
                }
            }
        }
        ("column.agreement", _) => {
            f.name = "Bland–Altman plot";
            f.x_title = "Mean of the two methods".into();
            f.y_title = "Difference (A − B)".into();
            let mut one = Set::new("difference", "Difference");
            for (i, r) in data.iter().enumerate() {
                if let (Some(x), Some(y)) = (rows.number(r, "mean"), rows.number(r, "diff")) {
                    one.point(i, x, y, rows.text(r, "id"));
                }
            }
            sets.push(one);
            for (key, label) in [("bias", "Bias"), ("upper", "Upper limit"), ("lower", "Lower limit")] {
                if let Some(v) = rows.number(&data[0], key) {
                    f.guides.push(guide("y", v, label));
                }
            }
        }
        ("variables.parallel", _) => {
            f.name = "Parallel analysis";
            f.x_title = "Principal component".into();
            f.y_title = "Eigenvalue".into();
            f.y_from_zero = true;
            for (key, title) in [("eigenvalue", "Your data"), ("threshold", "95% of random data")] {
                let mut one = Set::new(key, title);
                for (i, r) in data.iter().enumerate() {
                    if let (Some(x), Some(y)) = (rows.number(r, "pc"), rows.number(r, key)) {
                        one.point(i, x, y, format!("PC{x}"));
                        trace(&mut f.curves, title, x, y);
                    }
                }
                sets.push(one);
            }
        }
        ("xy.calculus", _) => {
            f.name = "Smoothed curve";
            f.views = vec![("smooth", "Smoothed"), ("derivative", "Derivative"), ("area", "Integral")];
            let up = match view {
                Some("derivative") => "derivative",
                Some("area") => "area",
                _ => "smooth",
            };
            f.x_title = "X".into();
            f.y_title = match up {
                "derivative" => "dY/dX".into(),
                "area" => "Area so far".into(),
                _ => "Y".into(),
            };
            for (i, r) in data.iter().enumerate() {
                let Some(x) = rows.number(r, "x") else { continue };
                let name = rows.text(r, "series");
                let one = set(&mut sets, &rows.text(r, "id"), &name);
                if let Some(y) = rows.number(r, if up == "smooth" { "y" } else { up }) {
                    one.point(i, x, y, name.clone());
                }
                if let Some(y) = rows.number(r, up) {
                    trace(&mut f.curves, &name, x, y);
                }
            }
            f.show_points = up == "smooth";
        }
        ("column.roc", "curve") | ("variables.logistic", "roc") => {
            f.name = "ROC curve";
            f.x_title = "100% − Specificity%".into();
            f.y_title = "Sensitivity%".into();
            f.size = 2.0;
            f.value = Some(("AUC = ", if operation == "column.roc" { "summary" } else { "roc" }, "auc"));
            let x = if rows.at("fpr").is_some() { "fpr" } else { "x" };
            let y = if rows.at("tpr").is_some() { "tpr" } else { "y" };
            let mut one = Set::new("roc", "ROC curve");
            for (i, r) in data.iter().enumerate() {
                if let (Some(x), Some(y)) = (rows.number(r, x), rows.number(r, y)) {
                    let cutoff = rows.number(r, "cutoff").map(|c| format!("Cutoff {c:.4}"));
                    one.point(i, x, y, cutoff.unwrap_or_else(|| format!("Row {}", i + 1)));
                    trace(&mut f.curves, "ROC curve", x, y);
                }
            }
            let chance = Set::new("chance", "No better than chance");
            f.colors = vec![("roc", "#0f766e"), ("chance", "#94a3b8")];
            for v in [0.0, 100.0] {
                trace(&mut f.curves, "No better than chance", v, v);
            }
            if let Some(line) = f.curves.last_mut() {
                line.dashed = true;
            }
            sets.extend([one, chance]);
        }
        _ => return None,
    }
    // A legend names only what is there.
    sets.retain(|s| !s.points.is_empty() || !s.groups.is_empty() || s.id == "chance");
    let drawn = sets.iter().any(|s| !s.points.is_empty() || !s.groups.is_empty());
    f.series = sets.into_iter().map(Set::json).collect();
    drawn.then_some(f)
}

/// One row for each estimate with its interval, and a line at no effect.
fn forest(f: &mut Figure, sets: &mut Vec<Set>, rows: &Rows, label: &str, keys: [&str; 3], none: f64) {
    f.plot_type = PlotType::Forest;
    f.guides.push(guide("x", none, ""));
    let mut one = Set::new("estimate", "Estimate");
    for (i, r) in rows.table.rows.iter().enumerate() {
        let name = rows.text(r, label);
        if name.trim_matches(|c| "()".contains(c)).eq_ignore_ascii_case("intercept") {
            continue;
        }
        let [Some(mean), Some(low), Some(high)] = keys.map(|k| rows.number(r, k)) else {
            continue;
        };
        if f.x_scale != AxisScale::Linear && low <= 0.0 {
            continue;
        }
        let at = f.categories.len();
        one.point(i, mean, at as f64, name.clone());
        one.group(at, mean, mean, low, high, &name);
        f.categories.push(name);
    }
    sets.push(one);
}

impl Figure {
    /// A graph that shows this figure before anyone has formatted it.
    pub fn definition(&self, id: String, title: String, view: Option<&str>) -> GraphDefinition {
        let axis = |title: &str, scale, grid| AxisSpec {
            title: title.to_owned(),
            scale,
            show_grid: grid,
            ..AxisSpec::default()
        };
        let schema = TableSchema::Column { columns: vec![] };
        let mut def = GraphDefinition::default_for_schema(id, title, &schema, Some(self.plot_type));
        def.x_axis = axis(&self.x_title, self.x_scale, false);
        def.y_axis = axis(&self.y_title, AxisScale::Linear, false);
        if self.y_from_zero {
            def.y_axis.min = Some(0.0);
        }
        if self.name == "ROC curve" {
            for a in [&mut def.x_axis, &mut def.y_axis] {
                (a.min, a.max) = (Some(0.0), Some(100.0));
            }
            (def.width_pt, def.height_pt) = (480.0, 380.0);
        }
        if self.plot_type == PlotType::Forest {
            def.height_pt = (110.0 + 26.0 * self.categories.len() as f64).clamp(200.0, 900.0);
        }
        def.error_bars = match self.plot_type {
            PlotType::Forest => ErrorBarMode::Ci95,
            _ => ErrorBarMode::None,
        };
        def.show_points = self.show_points;
        def.show_legend = self.series.len() > 1;
        def.show_guides = true;
        def.point_labels = self.point_labels;
        def.result_view = view.filter(|v| self.views.iter().any(|(k, _)| k == v)).map(str::to_owned);
        if let Some((prefix, _, _)) = self.value {
            def.scalar_hooks.push(ScalarHookSpec {
                id: "value".into(),
                slot: "hook_value".into(),
                label_prefix: prefix.into(),
                precision: 4,
                x_frac: 0.78,
                y_frac: 0.86,
            });
        }
        for (id, color) in &self.colors {
            if let Ok(style) = serde_json::from_value(json!({"color": color, "sizePt": self.size})) {
                def.series_styles.insert((*id).to_owned(), style);
            }
        }
        def
    }
}

/// Draws one results tab without a graph sheet, as the results page does.
pub fn preview(f: &Figure, source: &str, cache: &AnalysisCache, view: Option<&str>) -> Json {
    let def = f.definition("preview".into(), String::new(), view);
    let value = f.value.and_then(|(_, tab, key)| cache.tabs.iter().find(|t| t.id == tab)?.scalars.get(key));
    let hooks: Vec<Json> = def
        .scalar_hooks
        .iter()
        .filter_map(|h| {
            Some(json!({
                "id": h.id, "slot": h.slot, "labelPrefix": h.label_prefix, "xFrac": h.x_frac, "yFrac": h.y_frac,
                "status": "clean", "stale": false, "sourceTitle": "", "path": [], "rawValue": value?,
                "formattedValue": crate::graph_data::format_scalar_value(value?, h.precision),
            }))
        })
        .collect();
    let mut data = f.payload();
    let more = json!({
        "graphId": source, "title": f.name, "status": "clean", "definition": def, "inputs": [],
        "sourceId": source, "sourceTitle": "", "resolvedHooks": hooks, "resolvedBrackets": [],
        "availableResults": [],
    });
    if let (Some(data), Json::Object(more)) = (data.as_object_mut(), more) {
        data.extend(more);
    }
    data
}

impl Figure {
    /// The parts of a graph payload that come from the result itself.
    pub fn payload(&self) -> Json {
        json!({
            "schemaKind": "result",
            "figure": self.name,
            "views": self.views.iter().map(|(id, title)| json!({"id": id, "title": title})).collect::<Vec<_>>(),
            "variables": [],
            "xScaleKind": null,
            "categories": self.categories,
            "categoryRows": [],
            "series": self.series,
            "curves": self.curves.iter().map(|l| json!({
                "resultNodeId": "figure", "seriesTitle": l.title, "status": "clean", "stale": false,
                "points": l.points, "dashed": l.dashed,
            })).collect::<Vec<_>>(),
            "guides": self.guides,
            "binWidth": self.bin_width,
        })
    }
}
