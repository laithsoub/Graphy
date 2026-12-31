//! Pure-Rust deterministic data wrangling & simulation:
//! Mathematical transforms, row filtering, Wide↔Long reshape, and seeded Monte Carlo simulation.
use crate::expr::{eval_expr, parse_expr, probit};
use crate::{display, Snapshot};
use document::*;
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};
use store::{Cell, Patch, RowIndex, Store, Value};

pub(crate) fn col_letters(mut idx: usize) -> String {
    let mut s = String::new();
    loop {
        s.push((b'A' + (idx % 26) as u8) as char);
        if idx < 26 {
            break;
        }
        idx = idx / 26 - 1;
    }
    s.chars().rev().collect()
}

/// Deterministic SplitMix64 PRNG (100% reproducible across Windows, Linux, and WASM).
struct Rng {
    state: u64,
}

impl Rng {
    fn new(seed: u64) -> Self {
        Self {
            state: if seed == 0 {
                0x9E37_79B9_7F4A_7C15
            } else {
                seed
            },
        }
    }

    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn uniform(&mut self) -> f64 {
        // Strictly in (0, 1)
        let u = ((self.next_u64() >> 11) as f64) * (1.0 / ((1u64 << 53) as f64));
        u.clamp(1e-12, 1.0 - 1e-12)
    }

    fn normal(&mut self, mean: f64, sd: f64) -> f64 {
        let u1 = self.uniform();
        let u2 = self.uniform();
        let z = (-2.0 * u1.ln()).sqrt() * (2.0 * std::f64::consts::PI * u2).cos();
        mean + sd * z
    }

    fn exponential(&mut self, rate: f64) -> f64 {
        -self.uniform().ln() / rate.max(1e-12)
    }

    fn weibull(&mut self, scale: f64, shape: f64) -> f64 {
        scale * (-self.uniform().ln()).powf(1.0 / shape.max(1e-6))
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TransformOptions {
    pub kind: String,
    #[serde(default = "default_target")]
    pub target: String, // "y" | "x" | "all"
    #[serde(default)]
    pub custom_formula: Option<String>,
    #[serde(default)]
    pub baseline_value: Option<f64>,
    #[serde(default)]
    pub in_place: bool,
}

fn default_target() -> String {
    "y".into()
}

pub fn transform_table(
    snap: &mut Snapshot,
    source_id: &str,
    new_node_id: Option<String>,
    new_title: String,
    opts: &TransformOptions,
) -> Fallible<String> {
    let src_node = snap
        .doc
        .nodes
        .iter()
        .find(|n| n.id == source_id)
        .ok_or("Unknown source data table.")?
        .clone();
    let table = src_node.table()?.clone();
    let store = snap
        .stores
        .get(source_id)
        .ok_or("Missing source table storage.")?
        .clone();

    let custom_ast = if opts.kind == "custom" {
        let f = opts
            .custom_formula
            .as_deref()
            .filter(|s| !s.trim().is_empty())
            .ok_or("Provide a custom transform formula (e.g. log10(y + 1)).")?;
        Some(parse_expr(f)?)
    } else {
        None
    };

    let width = table.schema.width();
    let active_rows: Vec<usize> = store
        .populated_rows()
        .into_iter()
        .filter(|&r| r < table.row_count)
        .collect();

    let is_formula_col = |c: usize| -> bool {
        matches!(
            &table.schema,
            TableSchema::MultipleVariables { columns }
                if columns.get(c).and_then(|v| v.formula.as_ref()).is_some()
        )
    };

    let target_cols: Vec<usize> = (0..width)
        .filter(|&c| {
            let f = table.schema.field(c);
            if !matches!(f, Field::Number | Field::Nonnegative) {
                return false;
            }
            if opts.in_place && is_formula_col(c) {
                return false;
            }
            match (&table.schema, opts.target.as_str()) {
                (TableSchema::Xy { .. } | TableSchema::Survival { .. }, "x") => c == 0,
                (TableSchema::Xy { .. } | TableSchema::Survival { .. }, "y") => c > 0,
                _ => true,
            }
        })
        .collect();

    if target_cols.is_empty() {
        return Err("No transformable numeric columns match the selected target.".into());
    }

    // Precompute per-column statistics for normalize / z-score transforms.
    let mut col_stats: BTreeMap<usize, (f64, f64, f64, f64)> = BTreeMap::new(); // (min, max, mean, sd)
    for &c in &target_cols {
        let vals: Vec<f64> = active_rows
            .iter()
            .filter_map(|&r| {
                let cell = store.get(r, c);
                if !cell.excluded {
                    if let Some(Value::Number(v)) = cell.value {
                        return Some(v);
                    }
                }
                None
            })
            .collect();
        if vals.is_empty() {
            continue;
        }
        let mn = vals.iter().copied().fold(f64::INFINITY, f64::min);
        let mx = vals.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        let mean = vals.iter().sum::<f64>() / vals.len() as f64;
        let sd = if vals.len() >= 2 {
            (vals.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (vals.len() - 1) as f64).sqrt()
        } else {
            0.0
        };
        col_stats.insert(c, (mn, mx, mean, sd));
    }

    let mut new_store = if opts.in_place {
        store.clone()
    } else {
        Store::default()
    };
    let mut patch = Patch::default();

    // Copy non-target columns into new table when creating a derived table.
    if !opts.in_place {
        let target_set: BTreeSet<usize> = target_cols.iter().copied().collect();
        for &r in &active_rows {
            for c in 0..width {
                if !target_set.contains(&c) {
                    let cell = store.get(r, c);
                    if cell.value.is_some() {
                        patch.put(r, c, table.schema.field(c), cell);
                    }
                }
            }
        }
    }

    let baseline = opts.baseline_value.unwrap_or(0.0);
    for &r in &active_rows {
        let x_val = if matches!(table.schema, TableSchema::Xy { .. } | TableSchema::Survival { .. })
        {
            match store.get(r, 0).value {
                Some(Value::Number(v)) => Some(v),
                _ => None,
            }
        } else {
            None
        };
        for &c in &target_cols {
            let cell = store.get(r, c);
            let Some(Value::Number(y)) = cell.value else {
                continue;
            };
            let transformed = match opts.kind.as_str() {
                "log10" => (y > 0.0).then(|| y.log10()),
                "ln" => (y > 0.0).then(|| y.ln()),
                "log2" => (y > 0.0).then(|| y.log2()),
                "pow10" => {
                    let v = 10.0f64.powf(y);
                    v.is_finite().then_some(v)
                }
                "exp" => {
                    let v = y.exp();
                    v.is_finite().then_some(v)
                }
                "sqrt" => (y >= 0.0).then(|| y.sqrt()),
                "reciprocal" => (y != 0.0).then(|| 1.0 / y),
                "logit" => (y > 0.0 && y < 1.0).then(|| (y / (1.0 - y)).ln()),
                "probit" => probit(y),
                "normalize0_100" => col_stats.get(&c).and_then(|&(mn, mx, _, _)| {
                    if (mx - mn).abs() > 1e-15 {
                        Some(((y - mn) / (mx - mn)) * 100.0)
                    } else {
                        None
                    }
                }),
                "baselineSubtract" => Some(y - baseline),
                "percentOfBaseline" => (baseline != 0.0).then(|| (y / baseline) * 100.0),
                "zScore" => col_stats.get(&c).and_then(|&(_, _, mean, sd)| {
                    if sd > 1e-15 {
                        Some((y - mean) / sd)
                    } else {
                        None
                    }
                }),
                "custom" => {
                    let mut vars = BTreeMap::new();
                    vars.insert("y".into(), y);
                    vars.insert("row".into(), (r + 1) as f64);
                    if let Some(xv) = x_val {
                        vars.insert("x".into(), xv);
                    }
                    custom_ast.as_ref().and_then(|ast| eval_expr(ast, &vars))
                }
                other => return Err(format!("Unsupported transform '{other}'.")),
            };
            let field = table.schema.field(c);
            let valid = transformed.filter(|v| {
                v.is_finite() && (field != Field::Nonnegative || *v >= 0.0)
            });
            match valid {
                Some(v) => patch.put(
                    r,
                    c,
                    field,
                    Cell {
                        value: Some(Value::Number(v)),
                        excluded: cell.excluded,
                    },
                ),
                None => patch.put(r, c, field, Cell::default()),
            }
        }
    }

    new_store.patch(patch);

    if opts.in_place {
        snap.stores.insert(source_id.to_owned(), new_store);
        snap.recalculate(source_id, 0..table.row_count, 0..width)?;
        Ok(source_id.to_owned())
    } else {
        let nid = new_node_id.ok_or("Missing destination table ID.")?;
        let mut new_table = table;
        // Materialize transformed values in derived MultipleVariables tables without stale formulas.
        if let TableSchema::MultipleVariables { columns } = &mut new_table.schema {
            for col in columns.iter_mut() {
                col.formula = None;
            }
        }
        new_table.storage_id = nid.clone();
        let rc = new_table.row_count;
        snap.doc.nodes.push(DagNode {
            id: nid.clone(),
            title: new_title,
            inputs: vec![],
            payload: Payload::Data { table: new_table },
        });
        snap.stores.insert(nid.clone(), new_store);
        snap.row_indices.insert(nid.clone(), RowIndex::new(rc));
        Ok(nid)
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FilterRule {
    pub column: usize,
    pub op: String, // "eq" | "neq" | "gt" | "gte" | "lt" | "lte" | "contains" | "notEmpty" | "notExcluded"
    #[serde(default)]
    pub value: String,
}

pub fn filter_table(
    snap: &mut Snapshot,
    source_id: &str,
    new_node_id: String,
    new_title: String,
    match_all: bool,
    rules: &[FilterRule],
) -> Fallible<String> {
    if rules.is_empty() {
        return Err("Add at least one filter condition.".into());
    }
    let src_node = snap
        .doc
        .nodes
        .iter()
        .find(|n| n.id == source_id)
        .ok_or("Unknown source data table.")?
        .clone();
    let table = src_node.table()?.clone();
    let store = snap
        .stores
        .get(source_id)
        .ok_or("Missing source table storage.")?;
    let width = table.schema.width();
    for rule in rules {
        if rule.column >= width {
            return Err("Filter column index is out of bounds.".into());
        }
    }

    let active_rows: Vec<usize> = store
        .populated_rows()
        .into_iter()
        .filter(|&r| r < table.row_count)
        .collect();

    let eval_rule = |r: usize, rule: &FilterRule| -> bool {
        let cell = store.get(r, rule.column);
        match rule.op.as_str() {
            "notEmpty" => cell.value.is_some(),
            "notExcluded" => cell.value.is_some() && !cell.excluded,
            "contains" => {
                let s = display(&cell);
                s.to_ascii_lowercase()
                    .contains(&rule.value.trim().to_ascii_lowercase())
            }
            "eq" | "neq" => {
                let eq = match &cell.value {
                    Some(Value::Number(n)) => rule
                        .value
                        .trim()
                        .parse::<f64>()
                        .is_ok_and(|target| (*n - target).abs() <= 1e-12),
                    _ => display(&cell).eq_ignore_ascii_case(rule.value.trim()),
                };
                if rule.op == "eq" {
                    eq
                } else {
                    !eq
                }
            }
            "gt" | "gte" | "lt" | "lte" => {
                let Ok(target) = rule.value.trim().parse::<f64>() else {
                    return false;
                };
                let Some(Value::Number(n)) = cell.value else {
                    return false;
                };
                match rule.op.as_str() {
                    "gt" => n > target,
                    "gte" => n >= target,
                    "lt" => n < target,
                    "lte" => n <= target,
                    _ => false,
                }
            }
            _ => false,
        }
    };

    let kept_rows: Vec<usize> = active_rows
        .into_iter()
        .filter(|&r| {
            if match_all {
                rules.iter().all(|rule| eval_rule(r, rule))
            } else {
                rules.iter().any(|rule| eval_rule(r, rule))
            }
        })
        .collect();

    let mut new_store = Store::default();
    let mut patch = Patch::default();
    for (out_r, &src_r) in kept_rows.iter().enumerate() {
        for c in 0..width {
            let cell = store.get(src_r, c);
            if cell.value.is_some() {
                patch.put(out_r, c, table.schema.field(c), cell);
            }
        }
    }
    new_store.patch(patch);

    let row_count = kept_rows.len().max(32).min(MAX_ROWS);
    let new_table = DataTable {
        storage_id: new_node_id.clone(),
        row_count,
        schema: table.schema,
        derivation: None,
    };
    snap.doc.nodes.push(DagNode {
        id: new_node_id.clone(),
        title: new_title,
        inputs: vec![],
        payload: Payload::Data { table: new_table },
    });
    snap.stores.insert(new_node_id.clone(), new_store);
    snap.row_indices
        .insert(new_node_id.clone(), RowIndex::new(row_count));
    Ok(new_node_id)
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReshapeOptions {
    pub mode: String, // "wideToLong" | "longToWide"
    #[serde(default)]
    pub group_col: Option<usize>,
    #[serde(default)]
    pub value_col: Option<usize>,
}

fn unique_var_title(existing: &[Variable], desired: &str, fallback: &str) -> String {
    let base = if desired.trim().is_empty() {
        fallback.to_owned()
    } else {
        desired.trim().chars().take(240).collect()
    };
    if !existing.iter().any(|v| v.title.trim() == base) {
        return base;
    }
    for n in 2..=999 {
        let cand = format!("{base} ({n})");
        if !existing.iter().any(|v| v.title.trim() == cand) {
            return cand;
        }
    }
    fallback.to_owned()
}

pub fn reshape_table(
    snap: &mut Snapshot,
    source_id: &str,
    new_node_id: String,
    new_title: String,
    opts: &ReshapeOptions,
) -> Fallible<String> {
    let src_node = snap
        .doc
        .nodes
        .iter()
        .find(|n| n.id == source_id)
        .ok_or("Unknown source data table.")?
        .clone();
    let table = src_node.table()?.clone();
    let store = snap
        .stores
        .get(source_id)
        .ok_or("Missing source table storage.")?;
    let active_rows: Vec<usize> = store
        .populated_rows()
        .into_iter()
        .filter(|&r| r < table.row_count)
        .collect();

    match opts.mode.as_str() {
        "wideToLong" => {
            let mut patch = Patch::default();
            let mut out_r = 0usize;
            let cols = match &table.schema {
                TableSchema::Column { columns } => {
                    for (c_idx, col) in columns.iter().enumerate() {
                        for &r in &active_rows {
                            let cell = store.get(r, c_idx);
                            if cell.value.is_some() {
                                patch.put(
                                    out_r,
                                    0,
                                    Field::Category,
                                    Cell {
                                        value: Some(Value::Text(col.title.clone())),
                                        excluded: false,
                                    },
                                );
                                patch.put(out_r, 1, Field::Number, cell);
                                out_r += 1;
                            }
                        }
                    }
                    vec![
                        Variable {
                            id: "v0".into(),
                            title: "Group".into(),
                            role: VariableRole::Categorical,
                            formula: None,
                        },
                        Variable {
                            id: "v1".into(),
                            title: "Value".into(),
                            role: VariableRole::Continuous,
                            formula: None,
                        },
                    ]
                }
                TableSchema::Grouped { row_factor, groups } => {
                    let mut phys = 1usize;
                    for g in groups {
                        for rep in 0..g.width() {
                            for &r in &active_rows {
                                let cell = store.get(r, phys + rep);
                                if cell.value.is_some() {
                                    let row_lbl = match store.get(r, 0).value {
                                        Some(Value::Text(s)) if !s.trim().is_empty() => s,
                                        _ => format!("Row {}", r + 1),
                                    };
                                    patch.put(
                                        out_r,
                                        0,
                                        Field::Category,
                                        Cell {
                                            value: Some(Value::Text(g.title.clone())),
                                            excluded: false,
                                        },
                                    );
                                    patch.put(
                                        out_r,
                                        1,
                                        Field::Category,
                                        Cell {
                                            value: Some(Value::Text(row_lbl)),
                                            excluded: false,
                                        },
                                    );
                                    patch.put(out_r, 2, Field::Number, cell);
                                    out_r += 1;
                                }
                            }
                        }
                        phys += g.width();
                    }
                    let mut v = vec![Variable {
                        id: "v0".into(),
                        title: "Group".into(),
                        role: VariableRole::Categorical,
                        formula: None,
                    }];
                    let rf_title = unique_var_title(&v, &row_factor.title, "Row factor");
                    v.push(Variable {
                        id: "v1".into(),
                        title: rf_title,
                        role: VariableRole::Categorical,
                        formula: None,
                    });
                    let val_title = unique_var_title(&v, "Value", "Measurement");
                    v.push(Variable {
                        id: "v2".into(),
                        title: val_title,
                        role: VariableRole::Continuous,
                        formula: None,
                    });
                    v
                }
                TableSchema::Xy { x, y } => {
                    let mut phys = 1usize;
                    let is_date = x.scale == XScale::Date;
                    for s in y {
                        for rep in 0..s.width() {
                            for &r in &active_rows {
                                let x_cell = store.get(r, 0);
                                let y_cell = store.get(r, phys + rep);
                                if x_cell.value.is_some() && y_cell.value.is_some() {
                                    patch.put(
                                        out_r,
                                        0,
                                        Field::Category,
                                        Cell {
                                            value: Some(Value::Text(s.title.clone())),
                                            excluded: false,
                                        },
                                    );
                                    if is_date {
                                        patch.put(
                                            out_r,
                                            1,
                                            Field::Label,
                                            Cell {
                                                value: Some(Value::Text(display(&x_cell))),
                                                excluded: false,
                                            },
                                        );
                                    } else {
                                        patch.put(out_r, 1, Field::Number, x_cell);
                                    }
                                    patch.put(out_r, 2, Field::Number, y_cell);
                                    out_r += 1;
                                }
                            }
                        }
                        phys += s.width();
                    }
                    let mut v = vec![Variable {
                        id: "v0".into(),
                        title: "Series".into(),
                        role: VariableRole::Categorical,
                        formula: None,
                    }];
                    let x_title = unique_var_title(&v, &x.title, "X");
                    v.push(Variable {
                        id: "v1".into(),
                        title: x_title,
                        role: if is_date {
                            VariableRole::Label
                        } else {
                            VariableRole::Continuous
                        },
                        formula: None,
                    });
                    let val_title = unique_var_title(&v, "Value", "Y");
                    v.push(Variable {
                        id: "v2".into(),
                        title: val_title,
                        role: VariableRole::Continuous,
                        formula: None,
                    });
                    v
                }
                TableSchema::Nested { groups } => {
                    let mut phys = 0usize;
                    for g in groups {
                        for sub in 0..g.width() {
                            let sub_lbl = format!("{}:{}", g.title, sub + 1);
                            for &r in &active_rows {
                                let cell = store.get(r, phys + sub);
                                if cell.value.is_some() {
                                    patch.put(
                                        out_r,
                                        0,
                                        Field::Category,
                                        Cell {
                                            value: Some(Value::Text(g.title.clone())),
                                            excluded: false,
                                        },
                                    );
                                    patch.put(
                                        out_r,
                                        1,
                                        Field::Category,
                                        Cell {
                                            value: Some(Value::Text(sub_lbl.clone())),
                                            excluded: false,
                                        },
                                    );
                                    patch.put(out_r, 2, Field::Number, cell);
                                    out_r += 1;
                                }
                            }
                        }
                        phys += g.width();
                    }
                    vec![
                        Variable {
                            id: "v0".into(),
                            title: "Group".into(),
                            role: VariableRole::Categorical,
                            formula: None,
                        },
                        Variable {
                            id: "v1".into(),
                            title: "Subcolumn".into(),
                            role: VariableRole::Categorical,
                            formula: None,
                        },
                        Variable {
                            id: "v2".into(),
                            title: "Value".into(),
                            role: VariableRole::Continuous,
                            formula: None,
                        },
                    ]
                }
                TableSchema::Contingency { row_factor, groups }
                | TableSchema::PartsOfWhole { row_factor, groups } => {
                    for (c_idx, col) in groups.iter().enumerate() {
                        for &r in &active_rows {
                            let cell = store.get(r, 1 + c_idx);
                            if cell.value.is_some() {
                                let row_lbl = match store.get(r, 0).value {
                                    Some(Value::Text(s)) if !s.trim().is_empty() => s,
                                    _ => format!("Row {}", r + 1),
                                };
                                patch.put(
                                    out_r,
                                    0,
                                    Field::Category,
                                    Cell {
                                        value: Some(Value::Text(row_lbl)),
                                        excluded: false,
                                    },
                                );
                                patch.put(
                                    out_r,
                                    1,
                                    Field::Category,
                                    Cell {
                                        value: Some(Value::Text(col.title.clone())),
                                        excluded: false,
                                    },
                                );
                                patch.put(out_r, 2, Field::Number, cell);
                                out_r += 1;
                            }
                        }
                    }
                    let mut v = vec![Variable {
                        id: "v0".into(),
                        title: if row_factor.title.trim().is_empty() {
                            "Category".into()
                        } else {
                            row_factor.title.clone()
                        },
                        role: VariableRole::Categorical,
                        formula: None,
                    }];
                    let col_title = unique_var_title(&v, "Outcome", "Column");
                    v.push(Variable {
                        id: "v1".into(),
                        title: col_title,
                        role: VariableRole::Categorical,
                        formula: None,
                    });
                    let cnt_title = unique_var_title(&v, "Count", "Value");
                    v.push(Variable {
                        id: "v2".into(),
                        title: cnt_title,
                        role: VariableRole::Continuous,
                        formula: None,
                    });
                    v
                }
                _ => {
                    return Err(
                        "Wide-to-long stack supports Column, Grouped, XY, Nested, Contingency, and Parts of Whole tables."
                            .into(),
                    )
                }
            };

            let mut new_store = Store::default();
            new_store.patch(patch);
            let row_count = out_r.max(32).min(MAX_ROWS);
            let schema = TableSchema::MultipleVariables { columns: cols };
            schema.validate()?;
            snap.doc.nodes.push(DagNode {
                id: new_node_id.clone(),
                title: new_title,
                inputs: vec![],
                payload: Payload::Data {
                    table: DataTable {
                        storage_id: new_node_id.clone(),
                        row_count,
                        schema,
                        derivation: None,
                    },
                },
            });
            snap.stores.insert(new_node_id.clone(), new_store);
            snap.row_indices
                .insert(new_node_id.clone(), RowIndex::new(row_count));
            Ok(new_node_id)
        }
        "longToWide" => {
            let TableSchema::MultipleVariables { columns } = &table.schema else {
                return Err("Long-to-wide unstack requires a Multiple Variables table.".into());
            };
            let g_col = opts.group_col.ok_or("Select a grouping variable.")?;
            let v_col = opts.value_col.ok_or("Select a numeric value variable.")?;
            if g_col >= columns.len() || v_col >= columns.len() || g_col == v_col {
                return Err("Choose two distinct valid columns for unstacking.".into());
            }
            if columns[v_col].role != VariableRole::Continuous {
                return Err("Value column must be a continuous numeric variable.".into());
            }

            let mut groups_order: Vec<String> = Vec::new();
            let mut buckets: BTreeMap<String, Vec<Cell>> = BTreeMap::new();
            for &r in &active_rows {
                let g_cell = store.get(r, g_col);
                let v_cell = store.get(r, v_col);
                if g_cell.value.is_none() || v_cell.value.is_none() {
                    continue;
                }
                let g_key = display(&g_cell);
                if !buckets.contains_key(&g_key) {
                    groups_order.push(g_key.clone());
                }
                buckets.entry(g_key).or_default().push(v_cell);
            }
            if groups_order.is_empty() {
                return Err("No populated group/value rows to unstack.".into());
            }
            if groups_order.len() > MAX_GROUPS {
                return Err("Too many distinct groups (> 2,048) to unstack.".into());
            }

            let mut out_cols = Vec::with_capacity(groups_order.len());
            let mut patch = Patch::default();
            let mut max_r = 0usize;
            for (c_idx, g_name) in groups_order.iter().enumerate() {
                out_cols.push(NamedColumn {
                    id: format!("c{c_idx}"),
                    title: if g_name.trim().is_empty() {
                        format!("Group {}", c_idx + 1)
                    } else {
                        g_name.chars().take(256).collect()
                    },
                });
                let cells = &buckets[g_name];
                max_r = max_r.max(cells.len());
                for (r_idx, cell) in cells.iter().enumerate() {
                    patch.put(r_idx, c_idx, Field::Number, cell.clone());
                }
            }
            let row_count = max_r.max(32).min(MAX_ROWS);
            let schema = TableSchema::Column { columns: out_cols };
            schema.validate()?;
            let mut new_store = Store::default();
            new_store.patch(patch);
            snap.doc.nodes.push(DagNode {
                id: new_node_id.clone(),
                title: new_title,
                inputs: vec![],
                payload: Payload::Data {
                    table: DataTable {
                        storage_id: new_node_id.clone(),
                        row_count,
                        schema,
                        derivation: None,
                    },
                },
            });
            snap.stores.insert(new_node_id.clone(), new_store);
            snap.row_indices
                .insert(new_node_id.clone(), RowIndex::new(row_count));
            Ok(new_node_id)
        }
        other => Err(format!("Unsupported reshape mode '{other}'.")),
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SimulateSpec {
    pub kind: String, // "xyCurve" | "columnSamples" | "nestedSamples" | "survivalCohort"
    #[serde(default = "default_seed")]
    pub seed: u64,
    #[serde(default = "default_points")]
    pub n_points: usize,
    #[serde(default = "default_reps")]
    pub replicates: usize,
    #[serde(default = "default_groups")]
    pub groups: usize,
    #[serde(default = "default_noise")]
    pub noise_sd: f64,
    #[serde(default)]
    pub model: Option<String>, // "linear" | "fourPL" | "michaelisMenten" | "expDecay" | "custom"
    #[serde(default)]
    pub custom_formula: Option<String>,
    #[serde(default)]
    pub x_min: Option<f64>,
    #[serde(default)]
    pub x_max: Option<f64>,
    #[serde(default)]
    pub effect_size: Option<f64>,
    #[serde(default)]
    pub cluster_sd: Option<f64>,
    #[serde(default)]
    pub hazard_ratio: Option<f64>,
    #[serde(default)]
    pub censor_rate: Option<f64>,
}

fn default_seed() -> u64 {
    42
}
fn default_points() -> usize {
    12
}
fn default_reps() -> usize {
    3
}
fn default_groups() -> usize {
    3
}
fn default_noise() -> f64 {
    2.5
}

pub fn simulate_data(
    snap: &mut Snapshot,
    new_node_id: String,
    title: String,
    spec: &SimulateSpec,
) -> Fallible<String> {
    let mut rng = Rng::new(spec.seed);
    let n = spec.n_points.clamp(3, 5000);
    let reps = spec.replicates.clamp(1, 64);
    let groups = spec.groups.clamp(1, 32);
    let noise = spec.noise_sd.abs().min(1e6);

    let mut patch = Patch::default();
    let (schema, row_count) = match spec.kind.as_str() {
        "xyCurve" => {
            let model = spec.model.as_deref().unwrap_or("fourPL");
            let x_lo = spec
                .x_min
                .unwrap_or(if model == "fourPL" { -3.0 } else { 0.0 });
            let x_hi = spec
                .x_max
                .unwrap_or(if model == "fourPL" { 2.0 } else { 10.0 });
            if !x_lo.is_finite() || !x_hi.is_finite() || x_hi <= x_lo {
                return Err("Simulation X min must be less than X max.".into());
            }
            let custom_ast = if model == "custom" {
                let f = spec
                    .custom_formula
                    .as_deref()
                    .filter(|s| !s.trim().is_empty())
                    .ok_or(
                        "Provide a custom simulation formula in X (e.g. 100 / (1 + exp(-x))).",
                    )?;
                Some(parse_expr(f)?)
            } else {
                None
            };
            let series: Vec<Series> = (0..groups)
                .map(|g| Series {
                    id: format!("c{g}"),
                    title: format!("Curve {}", col_letters(g)),
                    values: if reps == 1 {
                        ValueLayout::Single
                    } else {
                        ValueLayout::Replicates { count: reps }
                    },
                })
                .collect();
            for i in 0..n {
                let frac = i as f64 / (n - 1) as f64;
                let x = x_lo + frac * (x_hi - x_lo);
                patch.put(
                    i,
                    0,
                    Field::Number,
                    Cell {
                        value: Some(Value::Number(if x_hi - x_lo < 1e-2 { x } else { (x * 1e6).round() / 1e6 })),
                        excluded: false,
                    },
                );
                for g in 0..groups {
                    let shift = g as f64 * 0.6;
                    let y_true = match model {
                        "linear" => 5.0 + (2.5 + g as f64 * 1.2) * x,
                        "michaelisMenten" => {
                            let vmax = 100.0 - g as f64 * 15.0;
                            let km = 2.0 + g as f64 * 1.0;
                            vmax * x.max(0.0) / (km + x.max(0.0))
                        }
                        "expDecay" => {
                            (100.0 - g as f64 * 10.0)
                                * (-(0.3 + g as f64 * 0.15) * x.max(0.0)).exp()
                                + 5.0
                        }
                        "custom" => {
                            let mut vars = BTreeMap::new();
                            vars.insert("x".into(), x);
                            vars.insert("group".into(), (g + 1) as f64);
                            custom_ast
                                .as_ref()
                                .and_then(|ast| eval_expr(ast, &vars))
                                .unwrap_or(f64::NAN)
                        }
                        _ => {
                            // 4PL in log10(X) space
                            let bottom = 5.0;
                            let top = 98.0;
                            let log_ec50 = -0.5 + shift;
                            let hill = 1.2;
                            bottom + (top - bottom) / (1.0 + 10.0f64.powf((log_ec50 - x) * hill))
                        }
                    };
                    // The formula has no value here, as log(x) has none below zero.
                    if !y_true.is_finite() {
                        continue;
                    }
                    for r_idx in 0..reps {
                        let y_obs = rng.normal(y_true, noise);
                        let col = 1 + g * reps + r_idx;
                        patch.put(
                            i,
                            col,
                            Field::Number,
                            Cell {
                                value: Some(Value::Number((y_obs * 1e4).round() / 1e4)),
                                excluded: false,
                            },
                        );
                    }
                }
            }
            (
                TableSchema::Xy {
                    x: XColumn {
                        id: "x".into(),
                        title: if model == "fourPL" {
                            "Log(Dose)".into()
                        } else {
                            "X".into()
                        },
                        scale: XScale::Number,
                    },
                    y: series,
                },
                n.max(32),
            )
        }
        "columnSamples" => {
            let eff = spec.effect_size.unwrap_or(4.0);
            let cols: Vec<NamedColumn> = (0..groups)
                .map(|g| NamedColumn {
                    id: format!("c{g}"),
                    title: if g == 0 {
                        "Control".into()
                    } else {
                        format!("Group {}", col_letters(g))
                    },
                })
                .collect();
            for g in 0..groups {
                let mu = 20.0 + g as f64 * eff;
                for i in 0..n {
                    let y = rng.normal(mu, noise.max(0.1));
                    patch.put(
                        i,
                        g,
                        Field::Number,
                        Cell {
                            value: Some(Value::Number((y * 1e4).round() / 1e4)),
                            excluded: false,
                        },
                    );
                }
            }
            (TableSchema::Column { columns: cols }, n.max(32))
        }
        "nestedSamples" => {
            let eff = spec.effect_size.unwrap_or(5.0);
            let cluster_sd = spec.cluster_sd.unwrap_or(3.0).abs();
            let sub_count = reps.max(2);
            let grps: Vec<Series> = (0..groups)
                .map(|g| Series {
                    id: format!("c{g}"),
                    title: if g == 0 {
                        "Control".into()
                    } else {
                        format!("Treatment {}", col_letters(g))
                    },
                    values: ValueLayout::Replicates { count: sub_count },
                })
                .collect();
            let mut phys = 0usize;
            for g in 0..groups {
                let g_mean = 25.0 + g as f64 * eff;
                for _sub in 0..sub_count {
                    let subj_effect = rng.normal(0.0, cluster_sd);
                    for i in 0..n {
                        let y = rng.normal(g_mean + subj_effect, noise.max(0.1));
                        patch.put(
                            i,
                            phys,
                            Field::Number,
                            Cell {
                                value: Some(Value::Number((y * 1e4).round() / 1e4)),
                                excluded: false,
                            },
                        );
                    }
                    phys += 1;
                }
            }
            (TableSchema::Nested { groups: grps }, n.max(32))
        }
        "survivalCohort" => {
            let hr = spec.hazard_ratio.unwrap_or(0.45).clamp(0.05, 20.0);
            let censor_rate = spec.censor_rate.unwrap_or(0.2).clamp(0.0, 0.8);
            let g_count = groups.clamp(2, 8);
            let grps: Vec<Series> = (0..g_count)
                .map(|g| Series {
                    id: format!("g{g}"),
                    title: if g == 0 {
                        "Control".into()
                    } else {
                        format!("Arm {}", col_letters(g))
                    },
                    values: ValueLayout::Single,
                })
                .collect();
            let mut entries: Vec<(f64, usize, f64)> = Vec::new();
            for g in 0..g_count {
                let rate = 0.05 * hr.powi(g as i32);
                for _ in 0..n {
                    let event_t = rng.weibull(1.0 / rate, 1.2);
                    let cens_t = if censor_rate > 0.0 {
                        rng.exponential(rate * censor_rate / (1.0 - censor_rate).max(0.05))
                    } else {
                        f64::INFINITY
                    };
                    let (obs_t, status) = if event_t <= cens_t {
                        (event_t, 1.0)
                    } else {
                        (cens_t, 0.0)
                    };
                    entries.push(((obs_t * 100.0).round() / 100.0, g, status));
                }
            }
            entries.sort_by(|a, b| a.0.total_cmp(&b.0));
            for (r_idx, (t, g, status)) in entries.iter().enumerate() {
                patch.put(
                    r_idx,
                    0,
                    Field::Nonnegative,
                    Cell {
                        value: Some(Value::Number(*t)),
                        excluded: false,
                    },
                );
                patch.put(
                    r_idx,
                    1 + g,
                    Field::Status,
                    Cell {
                        value: Some(Value::Number(*status)),
                        excluded: false,
                    },
                );
            }
            (
                TableSchema::Survival {
                    x: XColumn {
                        id: "x".into(),
                        title: "Time (days)".into(),
                        scale: XScale::Elapsed,
                    },
                    y: grps,
                },
                entries.len().max(32),
            )
        }
        other => return Err(format!("Unsupported simulation kind '{other}'.")),
    };

    schema.validate()?;
    let mut store = Store::default();
    store.patch(patch);
    snap.doc.nodes.push(DagNode {
        id: new_node_id.clone(),
        title,
        inputs: vec![],
        payload: Payload::Data {
            table: DataTable {
                storage_id: new_node_id.clone(),
                row_count,
                schema,
                derivation: None,
            },
        },
    });
    snap.stores.insert(new_node_id.clone(), store);
    snap.row_indices
        .insert(new_node_id.clone(), RowIndex::new(row_count));
    Ok(new_node_id)
}

pub fn sort_table(
    snap: &mut Snapshot,
    table_id: &str,
    column: usize,
    descending: bool,
) -> Fallible<()> {
    let table = snap.table(table_id)?.clone();
    if table.derivation.is_some() {
        return Err(
            "Derived Green-Grid tables update automatically from their source sheet and cannot be sorted directly."
                .into(),
        );
    }
    let width = table.schema.width();
    if column >= width {
        return Err("Sort column out of range.".into());
    }
    let store = snap
        .stores
        .get(table_id)
        .ok_or("Missing table storage.")?
        .clone();
    let mut rows: Vec<usize> = store
        .populated_rows()
        .into_iter()
        .filter(|&r| r < table.row_count)
        .collect();
    if rows.len() <= 1 {
        return Ok(());
    }
    rows.sort_by(|&a, &b| {
        let ca = store.get(a, column);
        let cb = store.get(b, column);
        match (&ca.value, &cb.value) {
            (None, None) => a.cmp(&b),
            (None, Some(_)) => std::cmp::Ordering::Greater,
            (Some(_), None) => std::cmp::Ordering::Less,
            (Some(va), Some(vb)) => {
                let ord = match (va, vb) {
                    (Value::Number(x), Value::Number(y)) => x.total_cmp(y),
                    (Value::Date(x), Value::Date(y)) => x.cmp(y),
                    _ => display(&ca)
                        .to_ascii_lowercase()
                        .cmp(&display(&cb).to_ascii_lowercase()),
                };
                if descending {
                    ord.reverse()
                } else {
                    ord
                }
            }
        }
    });
    let mut patch = Patch::default();
    for (new_r, &old_r) in rows.iter().enumerate() {
        for c in 0..width {
            let cell = store.get(old_r, c);
            if cell.value.is_some() {
                patch.put(new_r, c, table.schema.field(c), cell);
            }
        }
    }
    let mut new_store = Store::default();
    new_store.patch(patch);
    if matches!(table.schema, TableSchema::MultipleVariables { .. }) {
        crate::formulas::refresh(&table.schema, &mut new_store, None)?;
    }
    snap.stores.insert(table_id.to_owned(), new_store);
    Ok(())
}


/// A table with one curve calculated from a formula in x.
pub fn function_table(
    snap: &mut Snapshot,
    id: String,
    title: String,
    formula: &str,
    x_min: f64,
    x_max: f64,
) -> Fallible<()> {
    if !x_min.is_finite() || !x_max.is_finite() || x_min >= x_max {
        return Err("The first X must be below the last X.".into());
    }
    let ast = parse_expr(formula)?;
    let count = 301;
    let mut patch = Patch::default();
    let mut drawn = 0;
    for i in 0..count {
        let x = x_min + (x_max - x_min) * i as f64 / (count - 1) as f64;
        // Keep the digits that tell neighboring points apart, and drop rounding noise.
        let digits = (6 - (x_max - x_min).log10().floor() as i32).clamp(0, 300);
        let x = format!("{x:.*}", digits as usize).parse().unwrap_or(x);
        patch.put(i, 0, Field::Number, Cell { value: Some(Value::Number(x)), excluded: false });
        let vars = BTreeMap::from([("x".to_owned(), x)]);
        if let Some(y) = eval_expr(&ast, &vars).filter(|y| y.is_finite()) {
            patch.put(i, 1, Field::Number, Cell { value: Some(Value::Number(y)), excluded: false });
            drawn += 1;
        }
    }
    if drawn < 2 {
        return Err("This formula gives no values here. Use x, numbers and functions such as sin(x), exp(x) or sqrt(x).".into());
    }
    let schema = TableSchema::Xy {
        x: XColumn { id: "x".into(), title: "X".into(), scale: XScale::Number },
        y: vec![Series { id: "c0".into(), title: title.clone(), values: ValueLayout::Single }],
    };
    schema.validate()?;
    let mut store = Store::default();
    store.patch(patch);
    snap.stores.insert(id.clone(), store);
    snap.row_indices.insert(id.clone(), RowIndex::new(count));
    snap.doc.nodes.push(DagNode {
        id: id.clone(),
        title,
        inputs: vec![],
        payload: Payload::Data {
            table: DataTable { schema, storage_id: id, row_count: count, derivation: None },
        },
    });
    Ok(())
}
