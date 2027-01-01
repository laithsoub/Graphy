//! Resolves a frozen Graph node's upstream data table, summary statistics, Gaussian KDE violins,
//! Tukey box whiskers, fitted curves, DAG scalar hooks, and significance brackets.
use crate::scheduler::{Scheduler, Status};
use document::*;
use serde_json::{json, Value as Json};
use std::collections::BTreeMap;
use store::{RowIndex, Store, Value};

fn status_name(s: Status) -> &'static str {
    match s {
        Status::Clean => "clean",
        Status::Dirty => "dirty",
        Status::Running => "running",
        Status::Failed => "failed",
        Status::Blocked => "blocked",
    }
}

/// Student's t critical value approximation (95% two-tailed, df >= 1) for error bars without
/// external math crates (accurate to <0.002 across all df >= 1, exact at df=1..30 & inf).
fn t_crit_95(df: usize) -> f64 {
    const TABLE: &[f64] = &[
        12.7062, 4.3027, 3.1824, 2.7764, 2.5706, 2.4469, 2.3646, 2.3060, 2.2622, 2.2281, 2.2010,
        2.1788, 2.1604, 2.1448, 2.1314, 2.1199, 2.1098, 2.1009, 2.0930, 2.0860, 2.0796, 2.0739,
        2.0687, 2.0639, 2.0595, 2.0555, 2.0518, 2.0484, 2.0452, 2.0423,
    ];
    if df == 0 {
        return 1.96;
    }
    if df <= TABLE.len() {
        TABLE[df - 1]
    } else {
        // Cornish-Fisher expansion for large df
        let d = df as f64;
        1.959964 + 2.37227 / d + 2.8225 / (d * d)
    }
}

fn percentile_weibull(sorted: &[f64], p: f64) -> f64 {
    let n = sorted.len();
    if n == 0 {
        return 0.0;
    }
    if n == 1 {
        return sorted[0];
    }
    let pos = p * (n as f64 + 1.0);
    if pos <= 1.0 {
        return sorted[0];
    }
    if pos >= n as f64 {
        return sorted[n - 1];
    }
    let lo = pos.floor() as usize - 1;
    let hi = (lo + 1).min(n - 1);
    let frac = pos - pos.floor();
    sorted[lo] + frac * (sorted[hi] - sorted[lo])
}

/// Gaussian KDE using Silverman's rule-of-thumb bandwidth, normalized to max density = 1.0.
fn gaussian_kde(sorted: &[f64], grid_n: usize) -> Vec<[f64; 2]> {
    let n = sorted.len();
    if n < 2 {
        return Vec::new();
    }
    let min_v = sorted[0];
    let max_v = sorted[n - 1];
    let span = max_v - min_v;
    if span <= 0.0 {
        return Vec::new();
    }
    let mean = sorted.iter().sum::<f64>() / n as f64;
    let var = sorted.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (n - 1) as f64;
    let sd = var.sqrt();
    let iqr = percentile_weibull(sorted, 0.75) - percentile_weibull(sorted, 0.25);
    let sigma = if iqr > 0.0 {
        sd.min(iqr / 1.34)
    } else {
        sd
    };
    let bw = (0.9 * sigma * (n as f64).powf(-0.2)).max(span * 0.05);
    let pad = (bw * 1.2).min(span * 0.15);
    let lo = min_v - pad;
    let hi = max_v + pad;
    let step = (hi - lo) / (grid_n - 1) as f64;

    let mut pts = Vec::with_capacity(grid_n);
    let mut max_d = 0.0f64;
    for i in 0..grid_n {
        let y = lo + i as f64 * step;
        let density: f64 = sorted
            .iter()
            .map(|&v| {
                let z = (y - v) / bw;
                (-0.5 * z * z).exp()
            })
            .sum();
        if density > max_d {
            max_d = density;
        }
        pts.push([y, density]);
    }
    if max_d > 0.0 {
        for p in &mut pts {
            p[1] /= max_d;
        }
    }
    pts
}

fn summarize_values(vals: &[f64]) -> Json {
    if vals.is_empty() {
        return Json::Null;
    }
    let n = vals.len();
    let mut sorted = vals.to_vec();
    sorted.sort_by(|a, b| a.total_cmp(b));
    let mean = sorted.iter().sum::<f64>() / n as f64;
    let sd = if n >= 2 {
        (sorted.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (n - 1) as f64).sqrt()
    } else {
        0.0
    };
    let sem = sd / (n as f64).sqrt();
    let ci95 = if n >= 2 {
        t_crit_95(n - 1) * sem
    } else {
        0.0
    };
    let min_v = sorted[0];
    let max_v = sorted[n - 1];
    let q25 = percentile_weibull(&sorted, 0.25);
    let median = percentile_weibull(&sorted, 0.50);
    let q75 = percentile_weibull(&sorted, 0.75);
    let iqr = q75 - q25;
    let fence_lo = q25 - 1.5 * iqr;
    let fence_hi = q75 + 1.5 * iqr;
    let whisker_lo = sorted
        .iter()
        .copied()
        .find(|&v| v >= fence_lo)
        .unwrap_or(min_v);
    let whisker_hi = sorted
        .iter()
        .rev()
        .copied()
        .find(|&v| v <= fence_hi)
        .unwrap_or(max_v);
    let kde = gaussian_kde(&sorted, 36);

    json!({
        "n": n,
        "mean": mean,
        "sd": sd,
        "sem": sem,
        "ci95": ci95,
        "min": min_v,
        "q25": q25,
        "median": median,
        "q75": q75,
        "max": max_v,
        "whiskerLow": whisker_lo,
        "whiskerHigh": whisker_hi,
        "kde": kde,
    })
}

fn summarize_preaggregated(
    layout: &ValueLayout,
    mean: f64,
    err1: Option<f64>,
    err2: Option<f64>,
) -> Json {
    match layout {
        ValueLayout::MeanSdN => {
            let sd = err1.unwrap_or(0.0).max(0.0);
            let n = err2.unwrap_or(1.0).round().max(1.0) as usize;
            let sem = sd / (n as f64).sqrt();
            let ci95 = if n >= 2 { t_crit_95(n - 1) * sem } else { 0.0 };
            json!({
                "n": n,
                "mean": mean,
                "sd": sd,
                "sem": sem,
                "ci95": ci95,
                "min": mean - sd,
                "q25": mean - 0.6745 * sd,
                "median": mean,
                "q75": mean + 0.6745 * sd,
                "max": mean + sd,
                "whiskerLow": mean - sd,
                "whiskerHigh": mean + sd,
                "kde": [],
            })
        }
        ValueLayout::MeanSemN => {
            let sem = err1.unwrap_or(0.0).max(0.0);
            let n = err2.unwrap_or(1.0).round().max(1.0) as usize;
            let sd = sem * (n as f64).sqrt();
            let ci95 = if n >= 2 { t_crit_95(n - 1) * sem } else { 0.0 };
            json!({
                "n": n,
                "mean": mean,
                "sd": sd,
                "sem": sem,
                "ci95": ci95,
                "min": mean - sd,
                "q25": mean - 0.6745 * sd,
                "median": mean,
                "q75": mean + 0.6745 * sd,
                "max": mean + sd,
                "whiskerLow": mean - sd,
                "whiskerHigh": mean + sd,
                "kde": [],
            })
        }
        ValueLayout::MeanUpperLower => {
            let hi = err1.unwrap_or(0.0).max(0.0);
            let lo = err2.unwrap_or(0.0).max(0.0);
            let sym = hi.max(lo);
            json!({
                "n": 1,
                "mean": mean,
                "sd": sym,
                "sem": sym,
                "ci95": sym,
                "errorLow": lo,
                "errorHigh": hi,
                "min": mean - lo,
                "q25": mean - lo * 0.5,
                "median": mean,
                "q75": mean + hi * 0.5,
                "max": mean + hi,
                "whiskerLow": mean - lo,
                "whiskerHigh": mean + hi,
                "kde": [],
            })
        }
        _ => Json::Null,
    }
}

fn collect_scalar_paths(prefix: &mut Vec<String>, val: &Json, out: &mut Vec<(Vec<String>, String)>) {
    match val {
        Json::Object(map) => {
            for (k, v) in map {
                prefix.push(k.clone());
                collect_scalar_paths(prefix, v, out);
                prefix.pop();
            }
        }
        Json::Number(n) => {
            if let Some(f) = n.as_f64().filter(|x| x.is_finite()) {
                out.push((prefix.clone(), format!("{f}")));
            }
        }
        Json::String(s) if !s.is_empty() && s.len() <= 40 => {
            out.push((prefix.clone(), s.clone()));
        }
        _ => {}
    }
}

pub(crate) fn format_scalar_value(val: &Json, precision: u8) -> String {
    match val {
        Json::Number(n) => {
            if let Some(i) = n.as_i64() {
                return i.to_string();
            }
            if let Some(f) = n.as_f64() {
                if !f.is_finite() {
                    return "—".into();
                }
                let p = (precision as usize).clamp(1, 8);
                if f != 0.0 && (f.abs() < 1e-4 || f.abs() >= 1e6) {
                    return format!("{f:.p$e}");
                }
                let s = format!("{f:.p$}");
                if s.contains('.') {
                    return s.trim_end_matches('0').trim_end_matches('.').to_owned();
                }
                return s;
            }
            n.to_string()
        }
        Json::String(s) => s.clone(),
        Json::Bool(b) => if *b { "Yes" } else { "No" }.into(),
        Json::Null => "—".into(),
        _ => val.to_string(),
    }
}

#[allow(clippy::too_many_arguments)]
pub fn resolve_graph_payload(
    graph_node: &DagNode,
    def: &GraphDefinition,
    nodes: &[DagNode],
    stores: &BTreeMap<String, Store>,
    row_indices: &BTreeMap<String, RowIndex>,
    definitions: &BTreeMap<String, AnalysisDefinition>,
    caches: &BTreeMap<String, AnalysisCache>,
    scheduler: &Scheduler,
) -> Fallible<Json> {
    let points_input = graph_node
        .inputs
        .iter()
        .find(|i| i.slot == "points")
        .ok_or("Graph node is missing its 'points' data table input.")?;
    let src_node = nodes
        .iter()
        .find(|n| n.id == points_input.source)
        .ok_or("Graph source table not found.")?;
    // A result has no table of its own. Its figure takes the place of these at the end.
    let figure = match &src_node.payload {
        Payload::Result { tab } => Some(result_figure(src_node, tab, def, nodes, definitions, caches, scheduler)?),
        _ => None,
    };
    let (no_table, no_store);
    let (table, store) = if figure.is_some() {
        no_store = Store::default();
        no_table = DataTable {
            storage_id: String::new(),
            row_count: 0,
            schema: TableSchema::Column { columns: vec![] },
            derivation: None,
        };
        (&no_table, &no_store)
    } else {
        (src_node.table()?, stores.get(&src_node.id).ok_or("Graph source table storage missing.")?)
    };
    let row_index = row_indices
        .get(&src_node.id)
        .cloned()
        .unwrap_or_else(|| RowIndex::new(table.row_count));

    let active_rows: Vec<usize> = store
        .populated_rows()
        .into_iter()
        .filter(|&r| r < table.row_count)
        .collect();

    let mut categories: Vec<String> = Vec::new();
    let mut category_rows: Vec<usize> = Vec::new();
    let mut series_json: Vec<Json> = Vec::new();

    let mut variables = Vec::new();
    match &table.schema {
        TableSchema::MultipleVariables { columns } => {
            def.validate_axes_for(&table.schema)?;
            let axes = def.variable_axes.as_ref().ok_or("Missing variable axes.")?;
            let [x, y] = axes
                .each_ref()
                .map(|id| columns.iter().position(|v| &v.id == id).unwrap());
            variables.extend(
                columns
                    .iter()
                    .filter(|v| v.role == VariableRole::Continuous),
            );
            let label = columns.iter().position(|v| v.role == VariableRole::Label);
            let mut points = Vec::new();
            for &r in &active_rows {
                let (xc, yc) = (store.get(r, x), store.get(r, y));
                if let (Some(Value::Number(a)), Some(Value::Number(b))) = (xc.value, yc.value) {
                    let rid = row_index.row_id(r).ok_or("Missing case ID")?;
                    let name = label
                        .and_then(|c| match store.get(r, c).value {
                            Some(Value::Text(text)) => Some(text),
                            _ => None,
                        })
                        .unwrap_or_else(|| rid.clone());
                    points.push(json!({"row":r,"col":y,"rowId":rid,"x":a,"y":b,
                        "excluded":xc.excluded||yc.excluded,"categoryIndex":0,"replicateIndex":0,"label":name}));
                }
            }
            series_json.push(
                json!({"id":columns[y].id,"title":columns[y].title,"points":points,"groups":[]}),
            );
        }
        TableSchema::Column { columns } => {
            for (c_idx, col) in columns.iter().enumerate() {
                categories.push(col.title.clone());
                let mut points = Vec::new();
                let mut included_vals = Vec::new();
                for &r in &active_rows {
                    let cell = store.get(r, c_idx);
                    if let Some(Value::Number(y)) = cell.value {
                        if y.is_finite() {
                            let rid = row_index.row_id(r).unwrap_or_else(|| format!("r{}", r + 1));
                            if !cell.excluded {
                                included_vals.push(y);
                            }
                            points.push(json!({
                                "row": r,
                                "col": c_idx,
                                "rowId": rid,
                                "x": c_idx as f64,
                                "y": y,
                                "excluded": cell.excluded,
                                "categoryIndex": c_idx,
                                "replicateIndex": 0,
                                "label": col.title,
                            }));
                        }
                    }
                }
                let summary = summarize_values(&included_vals);
                series_json.push(json!({
                    "id": col.id,
                    "title": col.title,
                    "points": points,
                    "groups": [{
                        "categoryIndex": c_idx,
                        "x": c_idx as f64,
                        "label": col.title,
                        "summary": summary,
                    }],
                }));
            }
        }
        TableSchema::Grouped { groups, .. }
        | TableSchema::Contingency { groups, .. }
        | TableSchema::PartsOfWhole { groups, .. } => {
            for &r in &active_rows {
                let lbl = match store.get(r, 0).value {
                    Some(Value::Text(s)) if !s.trim().is_empty() => s,
                    _ => format!("Row {}", r + 1),
                };
                categories.push(lbl);
            }
            category_rows.clone_from(&active_rows);
            let mut phys_col = 1usize;
            for g in groups {
                let reps = g.width();
                let mut points = Vec::new();
                let mut cat_groups = Vec::new();
                for (cat_idx, &r) in active_rows.iter().enumerate() {
                    let rid = row_index.row_id(r).unwrap_or_else(|| format!("r{}", r + 1));
                    if g.values.is_summary() {
                        let m_cell = store.get(r, phys_col);
                        let e1_cell = store.get(r, phys_col + 1);
                        let e2_cell = store.get(r, phys_col + 2);
                        let summary = if let Some(Value::Number(mean)) = m_cell.value {
                            if mean.is_finite() {
                                points.push(json!({
                                    "row": r,
                                    "col": phys_col,
                                    "rowId": rid,
                                    "x": cat_idx as f64,
                                    "y": mean,
                                    "excluded": m_cell.excluded,
                                    "categoryIndex": cat_idx,
                                    "replicateIndex": 0,
                                    "label": categories[cat_idx],
                                }));
                                if !m_cell.excluded {
                                    summarize_preaggregated(
                                        &g.values,
                                        mean,
                                        if e1_cell.excluded { None } else { e1_cell.value.as_ref().and_then(|v| match v { Value::Number(x) if x.is_finite() => Some(*x), _ => None }) },
                                        if e2_cell.excluded { None } else { e2_cell.value.as_ref().and_then(|v| match v { Value::Number(x) if x.is_finite() => Some(*x), _ => None }) },
                                    )
                                } else {
                                    Json::Null
                                }
                            } else {
                                Json::Null
                            }
                        } else {
                            Json::Null
                        };
                        cat_groups.push(json!({
                            "categoryIndex": cat_idx,
                            "x": cat_idx as f64,
                            "label": categories[cat_idx],
                            "summary": summary,
                        }));
                    } else {
                        let mut included_vals = Vec::new();
                        for rep in 0..reps {
                            let c = phys_col + rep;
                            let cell = store.get(r, c);
                            if let Some(Value::Number(y)) = cell.value {
                                if y.is_finite() {
                                    if !cell.excluded {
                                        included_vals.push(y);
                                    }
                                    points.push(json!({
                                        "row": r,
                                        "col": c,
                                        "rowId": rid,
                                        "x": cat_idx as f64,
                                        "y": y,
                                        "excluded": cell.excluded,
                                        "categoryIndex": cat_idx,
                                        "replicateIndex": rep,
                                        "label": categories[cat_idx],
                                    }));
                                }
                            }
                        }
                        cat_groups.push(json!({
                            "categoryIndex": cat_idx,
                            "x": cat_idx as f64,
                            "label": categories[cat_idx],
                            "summary": summarize_values(&included_vals),
                        }));
                    }
                }
                phys_col += reps;
                series_json.push(json!({
                    "id": g.id,
                    "title": g.title,
                    "points": points,
                    "groups": cat_groups,
                }));
            }
        }
        TableSchema::Xy { y: y_series, .. } | TableSchema::Survival { y: y_series, .. } => {
            let mut phys_col = 1usize;
            for s in y_series {
                let reps = s.width();
                let mut points = Vec::new();
                let mut x_groups = Vec::new();
                for &r in &active_rows {
                    let x_cell = store.get(r, 0);
                    let x_val = match x_cell.value {
                        Some(Value::Number(v)) if v.is_finite() => v,
                        Some(Value::Date(d)) => d as f64,
                        _ if matches!(table.schema, TableSchema::Survival { .. }) => {
                            let status = store.get(r, phys_col);
                            if status.value.is_some() && !status.excluded {
                                return Err(format!(
                                    "Enter an elapsed time in row {} before plotting.",
                                    r + 1
                                ));
                            }
                            continue;
                        }
                        _ => continue,
                    };
                    let rid = row_index.row_id(r).unwrap_or_else(|| format!("r{}", r + 1));
                    if s.values.is_summary() {
                        let m_cell = store.get(r, phys_col);
                        let e1_cell = store.get(r, phys_col + 1);
                        let e2_cell = store.get(r, phys_col + 2);
                        if let Some(Value::Number(mean)) = m_cell.value {
                            if mean.is_finite() {
                                let excl = m_cell.excluded || x_cell.excluded;
                                points.push(json!({
                                    "row": r,
                                    "col": phys_col,
                                    "rowId": rid,
                                    "x": x_val,
                                    "y": mean,
                                    "excluded": excl,
                                    "categoryIndex": 0,
                                    "replicateIndex": 0,
                                    "label": s.title,
                                }));
                                if !excl {
                                    let summary = summarize_preaggregated(
                                        &s.values,
                                        mean,
                                        if e1_cell.excluded { None } else { e1_cell.value.as_ref().and_then(|v| match v { Value::Number(x) if x.is_finite() => Some(*x), _ => None }) },
                                        if e2_cell.excluded { None } else { e2_cell.value.as_ref().and_then(|v| match v { Value::Number(x) if x.is_finite() => Some(*x), _ => None }) },
                                    );
                                    x_groups.push(json!({
                                        "categoryIndex": 0,
                                        "x": x_val,
                                        "label": s.title,
                                        "summary": summary,
                                    }));
                                }
                            }
                        }
                    } else {
                        let mut included_vals = Vec::new();
                        for rep in 0..reps {
                            let c = phys_col + rep;
                            let cell = store.get(r, c);
                            if let Some(Value::Number(yv)) = cell.value {
                                if yv.is_finite() {
                                    let excl = cell.excluded || x_cell.excluded;
                                    if !excl {
                                        included_vals.push(yv);
                                    }
                                    points.push(json!({
                                        "row": r,
                                        "col": c,
                                        "rowId": rid,
                                        "x": x_val,
                                        "y": yv,
                                        "excluded": excl,
                                        "categoryIndex": 0,
                                        "replicateIndex": rep,
                                        "label": s.title,
                                    }));
                                }
                            }
                        }
                        if !included_vals.is_empty()
                            && !matches!(table.schema, TableSchema::Survival { .. })
                        {
                            x_groups.push(json!({
                                "categoryIndex": 0,
                                "x": x_val,
                                "label": s.title,
                                "summary": summarize_values(&included_vals),
                            }));
                        }
                    }
                }
                phys_col += reps;
                series_json.push(json!({
                    "id": s.id,
                    "title": s.title,
                    "points": points,
                    "groups": x_groups,
                }));
            }
        }
        TableSchema::Nested { groups } => {
            let mut phys = 0usize;
            for (g_idx, g) in groups.iter().enumerate() {
                categories.push(g.title.clone());
                let mut points = Vec::new();
                let mut included = Vec::new();
                for sub in 0..g.width() {
                    let c = phys + sub;
                    for &r in &active_rows {
                        let cell = store.get(r, c);
                        if let Some(Value::Number(y)) = cell.value {
                            if y.is_finite() {
                                if !cell.excluded {
                                    included.push(y);
                                }
                                let rid =
                                    row_index.row_id(r).unwrap_or_else(|| format!("r{}", r + 1));
                                points.push(json!({
                                    "row": r,
                                    "col": c,
                                    "rowId": rid,
                                    "x": g_idx as f64,
                                    "y": y,
                                    "excluded": cell.excluded,
                                    "categoryIndex": g_idx,
                                    "replicateIndex": sub,
                                    "label": format!("{}:{}", g.title, sub + 1),
                                }));
                            }
                        }
                    }
                }
                phys += g.width();
                series_json.push(json!({
                    "id": g.id,
                    "title": g.title,
                    "points": points,
                    "groups": [{
                        "categoryIndex": g_idx,
                        "x": g_idx as f64,
                        "label": g.title,
                        "summary": summarize_values(&included),
                    }],
                }));
            }
        }
    }

    // Helper: look up (analysis_id, tab_id, status, stale, cache) for any Result node ID
    let resolve_result_node = |res_id: &str| {
        let rnode = nodes.iter().find(|n| n.id == res_id)?;
        let Payload::Result { tab } = &rnode.payload else {
            return None;
        };
        let aid = rnode
            .inputs
            .iter()
            .find(|i| i.slot == "analysis")
            .map(|i| i.source.as_str())?;
        let st = scheduler.status(aid).unwrap_or(Status::Dirty);
        let cache = caches.get(aid);
        let stale = cache.is_some() && st != Status::Clean;
        Some((rnode, aid, tab.as_str(), st, stale, cache))
    };

    // Resolve fitted curves from any linked Result inputs (or any regression analysis on the same source)
    let mut curves: Vec<Json> = Vec::new();
    let mut curve_sources: Vec<String> = graph_node
        .inputs
        .iter()
        .filter(|i| i.slot == "curve" || i.slot == "result")
        .map(|i| i.source.clone())
        .collect();
    if curve_sources.is_empty() && matches!(table.schema, TableSchema::Xy { .. }) {
        // Also discover compatible regression Result nodes on this same source table for convenience
        for n in nodes {
            if let Payload::Result { tab } = &n.payload {
                if tab == "curve" {
                    if let Some(aid) = n
                        .inputs
                        .iter()
                        .find(|i| i.slot == "analysis")
                        .map(|i| i.source.as_str())
                    {
                        if nodes.iter().any(|an| {
                            an.id == aid && an.inputs.iter().any(|i| i.source == src_node.id)
                        }) {
                            curve_sources.push(n.id.clone());
                        }
                    }
                }
            }
        }
    }
    for rid in curve_sources {
        if let Some((rnode, _aid, _tab, st, stale, Some(cache))) = resolve_result_node(&rid) {
            if let Some(ctab) = cache.tabs.iter().find(|t| t.id == "curve") {
                if let Some(ctbl) = ctab.tables.first() {
                    let mut by_series: BTreeMap<String, Vec<Json>> = BTreeMap::new();
                    for row in &ctbl.rows {
                        let sname = row.first().and_then(Json::as_str).unwrap_or("Series");
                        let x = row.get(1).and_then(Json::as_f64);
                        let y = row.get(2).and_then(Json::as_f64);
                        if let (Some(xv), Some(yv)) = (x, y) {
                            let ci_lo = row.get(3).and_then(Json::as_f64);
                            let ci_hi = row.get(4).and_then(Json::as_f64);
                            by_series.entry(sname.to_owned()).or_default().push(json!({
                                "x": xv,
                                "y": yv,
                                "ciLower": ci_lo,
                                "ciUpper": ci_hi,
                            }));
                        }
                    }
                    for (sname, pts) in by_series {
                        curves.push(json!({
                            "resultNodeId": rnode.id,
                            "seriesTitle": sname,
                            "status": status_name(st),
                            "stale": stale,
                            "points": pts,
                        }));
                    }
                }
            }
        }
    }

    // Resolve DAG-bound scalar hooks (exact output path traversal, e.g. ["scalars", "control", "mean"])
    let mut resolved_hooks = Vec::new();
    for hook in &def.scalar_hooks {
        let inp = graph_node.inputs.iter().find(|i| i.slot == hook.slot);
        let mut entry = json!({
            "id": hook.id,
            "slot": hook.slot,
            "labelPrefix": hook.label_prefix,
            "xFrac": hook.x_frac,
            "yFrac": hook.y_frac,
            "status": "missing",
            "stale": false,
            "formattedValue": "—",
            "rawValue": Json::Null,
            "sourceTitle": "",
            "path": [],
        });
        if let Some(inp) = inp {
            if let Some((rnode, _aid, tab_id, st, stale, cache)) = resolve_result_node(&inp.source)
            {
                let val = cache
                    .and_then(|c| c.tabs.iter().find(|t| t.id == tab_id))
                    .and_then(|t| t.resolve_output(&inp.output));
                let formatted = val
                    .map(|v| format_scalar_value(v, hook.precision))
                    .unwrap_or_else(|| "—".into());
                entry = json!({
                    "id": hook.id,
                    "slot": hook.slot,
                    "labelPrefix": hook.label_prefix,
                    "xFrac": hook.x_frac,
                    "yFrac": hook.y_frac,
                    "status": status_name(st),
                    "stale": stale,
                    "formattedValue": formatted,
                    "rawValue": val.cloned().unwrap_or(Json::Null),
                    "sourceTitle": rnode.title,
                    "sourceId": rnode.id,
                    "path": inp.output,
                });
            }
        }
        resolved_hooks.push(entry);
    }

    // Resolve significance brackets (manual OR dynamically bound to a linked Result node)
    let mut resolved_brackets = Vec::new();
    // Linked brackets follow their rows when rows are added or removed above them.
    let category_of = |rec: &Json, key: &str| {
        let row = rec.get(key)?.as_u64()? as usize;
        category_rows.iter().position(|&r| r == row)
    };
    for br in &def.brackets {
        let (mut group_a, mut group_b) = (br.group_a, br.group_b);
        let mut label = br.label.clone();
        let mut p_val: Option<f64> = None;
        let mut stale = false;
        let mut status = "clean";
        if let (Some(slot), Some(key)) = (br.result_slot.as_deref(), br.comparison_key.as_deref()) {
            if let Some(inp) = graph_node.inputs.iter().find(|i| i.slot == slot) {
                if let Some((_rnode, _aid, tab_id, st, is_stale, cache)) =
                    resolve_result_node(&inp.source)
                {
                    stale = is_stale;
                    status = status_name(st);
                    if let Some(tab) = cache.and_then(|c| c.tabs.iter().find(|t| t.id == tab_id)) {
                        // Look up comparison in multipleComparisons.comparisons[key] or ttest.test
                        let rec = tab
                            .scalars
                            .get("comparisons")
                            .and_then(|c| c.as_object())
                            .and_then(|m| m.get(key))
                            .or_else(|| tab.scalars.get(key));
                        if let Some((a, b)) =
                            rec.and_then(|r| Some((category_of(r, "rowA")?, category_of(r, "rowB")?)))
                        {
                            (group_a, group_b) = (a, b);
                        }
                        if let Some(obj) = rec.and_then(Json::as_object) {
                            if let Some(stars) = obj.get("stars").and_then(Json::as_str) {
                                label = stars.to_owned();
                            }
                            p_val = obj
                                .get("adjustedP")
                                .or_else(|| obj.get("pValue"))
                                .and_then(Json::as_f64);
                        }
                    }
                }
            }
        }
        resolved_brackets.push(json!({
            "id": br.id,
            "groupA": group_a,
            "groupB": group_b,
            "seriesA": br.series_a,
            "seriesB": br.series_b,
            "label": label,
            "pValue": p_val,
            "yOffsetPt": br.y_offset_pt,
            "resultSlot": br.result_slot,
            "comparisonKey": br.comparison_key,
            "stale": stale,
            "status": status,
        }));
    }

    // List available Result nodes & their scalar/comparison bindings for the Inspector UI
    let mut available_results = Vec::new();
    for n in nodes {
        if let Some((rnode, aid, tab_id, st, stale, cache)) = resolve_result_node(&n.id) {
            let op_name = nodes
                .iter()
                .find(|a| a.id == aid)
                .and_then(|a| match &a.payload {
                    Payload::Analysis { definition } => definitions.get(definition),
                    _ => None,
                })
                .map(|d| d.operation.as_str())
                .unwrap_or("");
            let mut scalar_paths = Vec::new();
            let mut comparisons = Vec::new();
            if let Some(tab) = cache.and_then(|c| c.tabs.iter().find(|t| t.id == tab_id)) {
                let mut prefix = vec!["scalars".to_owned()];
                for (k, v) in &tab.scalars {
                    if k == "comparisons" {
                        if let Some(map) = v.as_object() {
                            for (ck, cv) in map {
                                comparisons.push(json!({
                                    "key": ck,
                                    "label": cv.get("label").and_then(Json::as_str).unwrap_or(ck),
                                    "stars": cv.get("stars").and_then(Json::as_str).unwrap_or("ns"),
                                    "pValue": cv.get("adjustedP").or_else(|| cv.get("pValue")),
                                    "groupA": cv.get("groupA"),
                                    "groupB": cv.get("groupB"),
                                    "rowA": cv.get("rowA"),
                                    "rowB": cv.get("rowB"),
                                    "dataSetA": cv.get("dataSetA"),
                                    "dataSetB": cv.get("dataSetB"),
                                }));
                            }
                        }
                    } else if k == "test" && v.get("stars").is_some() {
                        comparisons.push(json!({
                            "key": "test",
                            "label": format!("{} vs. {}", v.get("columnA").and_then(Json::as_str).unwrap_or("A"), v.get("columnB").and_then(Json::as_str).unwrap_or("B")),
                            "stars": v.get("stars").and_then(Json::as_str).unwrap_or("ns"),
                            "pValue": v.get("pValue"),
                            "groupA": v.get("columnA"),
                            "groupB": v.get("columnB"),
                        }));
                    }
                    prefix.push(k.clone());
                    collect_scalar_paths(&mut prefix, v, &mut scalar_paths);
                    prefix.pop();
                }
            }
            available_results.push(json!({
                "id": rnode.id,
                "title": rnode.title,
                "tab": tab_id,
                "operation": op_name,
                "sourceId": nodes.iter().find(|a| a.id == aid).and_then(|a| {
                    a.inputs.iter().find(|i| i.slot == "source").or(a.inputs.first()).map(|i| i.source.clone())
                }),
                "status": status_name(st),
                "stale": stale,
                "scalarPaths": scalar_paths.into_iter().take(60).map(|(p, preview)| json!({"path": p, "preview": preview})).collect::<Vec<_>>(),
                "comparisons": comparisons,
            }));
        }
    }

    let x_scale_kind = match &table.schema {
        TableSchema::Xy { x, .. } | TableSchema::Survival { x, .. } => Some(x.scale),
        _ => None,
    };
    let graph_status = scheduler.status(&graph_node.id).unwrap_or(Status::Clean);

    let mut payload = json!({
        "graphId": graph_node.id,
        "title": graph_node.title,
        "status": status_name(graph_status),
        "definition": def,
        "inputs": graph_node.inputs,
        "sourceId": src_node.id,
        "sourceTitle": src_node.title,
        "schemaKind": table.schema.kind(),
        "variables": variables,
        "xScaleKind": x_scale_kind,
        "categories": categories,
        "categoryRows": category_rows,
        "series": series_json,
        "curves": curves,
        "resolvedHooks": resolved_hooks,
        "resolvedBrackets": resolved_brackets,
        "availableResults": available_results,
    });
    if let (Some(payload), Some(Json::Object(figure))) = (payload.as_object_mut(), figure) {
        payload.extend(figure);
    }
    Ok(payload)
}

/// What a result draws. It follows the result when that is calculated again.
fn result_figure(
    source: &DagNode,
    tab: &str,
    def: &GraphDefinition,
    nodes: &[DagNode],
    definitions: &BTreeMap<String, AnalysisDefinition>,
    caches: &BTreeMap<String, AnalysisCache>,
    scheduler: &Scheduler,
) -> Fallible<Json> {
    let analysis = source
        .inputs
        .iter()
        .find(|i| i.slot == "analysis")
        .and_then(|i| nodes.iter().find(|n| n.id == i.source))
        .ok_or("This result has no analysis.")?;
    let operation = match &analysis.payload {
        Payload::Analysis { definition } => definitions.get(definition).map_or("", |d| d.operation.as_str()),
        _ => "",
    };
    let status = scheduler.status(&analysis.id).unwrap_or(Status::Dirty);
    let Some(figure) = caches
        .get(&analysis.id)
        .and_then(|c| crate::result_plots::figure(operation, c, tab, def.result_view.as_deref()))
    else {
        return Ok(json!({
            "schemaKind": "result",
            "notice": match status {
                Status::Failed | Status::Blocked => "The analysis could not finish. Open its results to see why.",
                Status::Clean => "These results hold nothing to draw.",
                _ => "Waiting for the results…",
            },
        }));
    };
    let mut payload = figure.payload();
    for c in payload["curves"].as_array_mut().into_iter().flatten() {
        c["stale"] = json!(status != Status::Clean);
        c["resultNodeId"] = json!(source.id);
    }
    Ok(payload)
}
