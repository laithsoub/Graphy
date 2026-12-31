//! Live Green-Grid derived tables (Group A data processing & automatic DAG propagation).
//! All operations are pure-Rust, deterministic, and 100% wasm32-compatible.
use crate::expr::{eval_expr, parse_expr, probit};
use crate::{display, Snapshot};
use document::*;
use std::collections::{BTreeMap, BTreeSet};
use store::{Cell, Patch, RowIndex, Store, Value};

fn info_constants(snap: &Snapshot, info_id: Option<&str>) -> BTreeMap<String, String> {
    let Some(id) = info_id else {
        return BTreeMap::new();
    };
    snap.doc
        .nodes
        .iter()
        .find(|n| n.id == id)
        .and_then(|n| match &n.payload {
            Payload::Info { constants, .. } => Some(constants.clone()),
            _ => None,
        })
        .unwrap_or_default()
}

pub fn substitute_constants(raw: &str, constants: &BTreeMap<String, String>) -> Fallible<String> {
    let mut out = String::with_capacity(raw.len());
    let mut rest = raw;
    while let Some(start) = rest.find("{{") {
        out.push_str(&rest[..start]);
        let after = &rest[start + 2..];
        let Some(end) = after.find("}}") else {
            return Err("Unclosed '{{' constant reference in formula.".into());
        };
        let key = after[..end].trim();
        let val_str = constants
            .get(key)
            .ok_or_else(|| format!("Info sheet constant '{{{{{key}}}}}' was not found."))?;
        let num: f64 = val_str.trim().parse().map_err(|_| {
            format!("Info sheet constant '{{{{{key}}}}}' ('{val_str}') is not a valid number.")
        })?;
        if !num.is_finite() {
            return Err(format!("Info sheet constant '{{{{{key}}}}}' must be finite."));
        }
        out.push_str(&format!("({num})"));
        rest = &after[end + 2..];
    }
    out.push_str(rest);
    Ok(out)
}

fn resolve_constant_number(
    fallback: f64,
    const_key: Option<&str>,
    constants: &BTreeMap<String, String>,
) -> Fallible<f64> {
    let Some(key) = const_key.map(str::trim).filter(|k| !k.is_empty()) else {
        return Ok(fallback);
    };
    let clean = key.trim_start_matches("{{").trim_end_matches("}}").trim();
    let val_str = constants
        .get(clean)
        .ok_or_else(|| format!("Info sheet constant '{clean}' was not found."))?;
    let num: f64 = val_str
        .trim()
        .parse()
        .map_err(|_| format!("Info sheet constant '{clean}' ('{val_str}') is not numeric."))?;
    if !num.is_finite() {
        return Err(format!("Info sheet constant '{clean}' must be finite."));
    }
    Ok(num)
}

fn unit_to_molar_factor(unit: &str) -> Fallible<f64> {
    match unit {
        "M" => Ok(1.0),
        "mM" => Ok(1e-3),
        "uM" | "µM" => Ok(1e-6),
        "nM" => Ok(1e-9),
        "pM" => Ok(1e-12),
        other => Err(format!("Unsupported concentration unit '{other}'.")),
    }
}

fn strip_formulas(schema: &TableSchema) -> TableSchema {
    match schema {
        TableSchema::MultipleVariables { columns } => TableSchema::MultipleVariables {
            columns: columns
                .iter()
                .map(|c| Variable {
                    id: c.id.clone(),
                    title: c.title.clone(),
                    role: c.role,
                    formula: None,
                })
                .collect(),
        },
        other => other.clone(),
    }
}

fn numeric_cell(store: &Store, r: usize, c: usize) -> Option<f64> {
    let cell = store.get(r, c);
    if cell.excluded {
        return None;
    }
    match cell.value {
        Some(Value::Number(v)) if v.is_finite() => Some(v),
        _ => None,
    }
}

fn eval_filter_rule(cell: &Cell, rule: &FilterRuleSpec) -> bool {
    let raw = display(cell);
    let num = match cell.value {
        Some(Value::Number(v)) if v.is_finite() => Some(v),
        _ => None,
    };
    let target_num = rule.value.trim().parse::<f64>().ok();
    match rule.op.as_str() {
        "notEmpty" => cell.value.is_some() && !raw.trim().is_empty(),
        "empty" => cell.value.is_none() || raw.trim().is_empty(),
        "notExcluded" => !cell.excluded,
        "excluded" => cell.excluded,
        "eq" => match (num, target_num) {
            (Some(a), Some(b)) => (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1.0),
            _ => raw.eq_ignore_ascii_case(rule.value.trim()),
        },
        "neq" => match (num, target_num) {
            (Some(a), Some(b)) => (a - b).abs() > 1e-12 * a.abs().max(b.abs()).max(1.0),
            _ => !raw.eq_ignore_ascii_case(rule.value.trim()),
        },
        "gt" => matches!((num, target_num), (Some(a), Some(b)) if a > b),
        "gte" => matches!((num, target_num), (Some(a), Some(b)) if a >= b),
        "lt" => matches!((num, target_num), (Some(a), Some(b)) if a < b),
        "lte" => matches!((num, target_num), (Some(a), Some(b)) if a <= b),
        "contains" => raw
            .to_ascii_lowercase()
            .contains(&rule.value.trim().to_ascii_lowercase()),
        _ => false,
    }
}

fn compute_derived_output(
    src_schema: &TableSchema,
    src_row_count: usize,
    src_store: &Store,
    derivation: &TableDerivation,
    constants: &BTreeMap<String, String>,
) -> Fallible<(TableSchema, usize, Store)> {
    let active_rows: Vec<usize> = src_store
        .populated_rows()
        .into_iter()
        .filter(|&r| r < src_row_count)
        .collect();
    let width = src_schema.width();

    match derivation {
        TableDerivation::Transform {
            transform_kind,
            target,
            custom_formula,
            baseline_value,
            ..
        } => {
            let out_schema = strip_formulas(src_schema);
            let custom_ast = if transform_kind == "custom" {
                let f = custom_formula
                    .as_deref()
                    .filter(|s| !s.trim().is_empty())
                    .ok_or("Provide a custom transform formula (e.g. log10(y + 1)).")?;
                let resolved = substitute_constants(f, constants)?;
                Some(parse_expr(&resolved)?)
            } else {
                None
            };
            let target_cols: Vec<usize> = (0..width)
                .filter(|&c| {
                    let f = out_schema.field(c);
                    if !matches!(f, Field::Number | Field::Nonnegative) {
                        return false;
                    }
                    match (&out_schema, target.as_str()) {
                        (TableSchema::Xy { .. } | TableSchema::Survival { .. }, "x") => c == 0,
                        (TableSchema::Xy { .. } | TableSchema::Survival { .. }, "y") => c > 0,
                        _ => true,
                    }
                })
                .collect();
            if target_cols.is_empty() {
                return Err("No transformable numeric columns match the selected target.".into());
            }
            let mut col_stats: BTreeMap<usize, (f64, f64, f64, f64)> = BTreeMap::new();
            for &c in &target_cols {
                let vals: Vec<f64> = active_rows
                    .iter()
                    .filter_map(|&r| numeric_cell(src_store, r, c))
                    .collect();
                if vals.is_empty() {
                    continue;
                }
                let mn = vals.iter().copied().fold(f64::INFINITY, f64::min);
                let mx = vals.iter().copied().fold(f64::NEG_INFINITY, f64::max);
                let mean = vals.iter().sum::<f64>() / vals.len() as f64;
                let sd = if vals.len() >= 2 {
                    (vals.iter().map(|v| (v - mean).powi(2)).sum::<f64>()
                        / (vals.len() - 1) as f64)
                        .sqrt()
                } else {
                    0.0
                };
                col_stats.insert(c, (mn, mx, mean, sd));
            }
            let target_set: BTreeSet<usize> = target_cols.iter().copied().collect();
            let mut patch = Patch::default();
            for &r in &active_rows {
                for c in 0..width {
                    if !target_set.contains(&c) {
                        let cell = src_store.get(r, c);
                        if cell.value.is_some() {
                            patch.put(r, c, out_schema.field(c), cell);
                        }
                    }
                }
            }
            let base = baseline_value.unwrap_or(0.0);
            for &r in &active_rows {
                let x_val = numeric_cell(src_store, r, 0).unwrap_or(r as f64);
                for &c in &target_cols {
                    let cell = src_store.get(r, c);
                    let Some(Value::Number(v)) = cell.value else {
                        continue;
                    };
                    let transformed: Option<f64> = match transform_kind.as_str() {
                        "log10" => (v > 0.0).then(|| v.log10()),
                        "ln" => (v > 0.0).then(|| v.ln()),
                        "log2" => (v > 0.0).then(|| v.log2()),
                        "pow10" => Some(10.0_f64.powf(v)),
                        "exp" => Some(v.exp()),
                        "sqrt" => (v >= 0.0).then(|| v.sqrt()),
                        "reciprocal" => (v != 0.0).then(|| 1.0 / v),
                        "logit" => {
                            let p = if v > 1.0 && v < 100.0 { v / 100.0 } else { v };
                            (p > 0.0 && p < 1.0).then(|| (p / (1.0 - p)).ln())
                        }
                        "probit" => {
                            let p = if v > 1.0 && v < 100.0 { v / 100.0 } else { v };
                            probit(p)
                        }
                        "normalize0100" => col_stats.get(&c).and_then(|&(mn, mx, _, _)| {
                            ((mx - mn).abs() > 1e-15).then(|| ((v - mn) / (mx - mn)) * 100.0)
                        }),
                        "zscore" => col_stats.get(&c).and_then(|&(_, _, mean, sd)| {
                            (sd > 1e-15).then(|| (v - mean) / sd)
                        }),
                        "baselineSubtract" => Some(v - base),
                        "baselinePercent" => (base.abs() > 1e-15).then(|| (v / base) * 100.0),
                        "abs" => Some(v.abs()),
                        "custom" => {
                            let mut vars = BTreeMap::new();
                            vars.insert("y".into(), v);
                            vars.insert("x".into(), x_val);
                            vars.insert("row".into(), (r + 1) as f64);
                            eval_expr(custom_ast.as_ref().unwrap(), &vars)
                        }
                        other => return Err(format!("Unknown transform kind '{other}'.")),
                    };
                    if let Some(nv) = transformed.filter(|val| val.is_finite()) {
                        let fld = out_schema.field(c);
                        if !(fld == Field::Nonnegative && nv < 0.0) {
                            patch.put(
                                r,
                                c,
                                fld,
                                Cell {
                                    value: Some(Value::Number(nv)),
                                    excluded: cell.excluded,
                                },
                            );
                        }
                    }
                }
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((out_schema, src_row_count.max(32), out_store))
        }

        TableDerivation::TransformConcentrations { from_unit, to_unit } => {
            let TableSchema::Xy { x, y } = src_schema else {
                return Err("Transform Concentrations requires an XY table with numeric X.".into());
            };
            if x.scale != XScale::Number {
                return Err("Transform Concentrations requires a numeric X column.".into());
            }
            let from_m = unit_to_molar_factor(from_unit)?;
            let to_log = to_unit == "log10M";
            let to_m = if to_log {
                1.0
            } else {
                unit_to_molar_factor(to_unit)?
            };
            let mut out_x = x.clone();
            out_x.title = if to_log {
                "Log₁₀[M]".into()
            } else {
                format!("Conc ({to_unit})")
            };
            let out_schema = TableSchema::Xy {
                x: out_x,
                y: y.clone(),
            };
            let mut patch = Patch::default();
            for &r in &active_rows {
                let x_cell = src_store.get(r, 0);
                if let Some(Value::Number(xv)) = x_cell.value {
                    let molar = xv * from_m;
                    let converted = if to_log {
                        (molar > 0.0).then(|| molar.log10())
                    } else {
                        Some(molar / to_m)
                    };
                    if let Some(nx) = converted.filter(|v| v.is_finite()) {
                        patch.put(
                            r,
                            0,
                            Field::Number,
                            Cell {
                                value: Some(Value::Number(nx)),
                                excluded: x_cell.excluded,
                            },
                        );
                    }
                }
                for c in 1..width {
                    let cell = src_store.get(r, c);
                    if cell.value.is_some() {
                        patch.put(r, c, out_schema.field(c), cell);
                    }
                }
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((out_schema, src_row_count.max(32), out_store))
        }

        TableDerivation::Normalize {
            scale,
            zero_mode,
            hundred_mode,
            zero_value,
            hundred_value,
            zero_constant,
            hundred_constant,
            ..
        } => {
            let out_schema = strip_formulas(src_schema);
            let mult = if scale == "fraction" { 1.0 } else { 100.0 };
            let custom_lo =
                resolve_constant_number(*zero_value, zero_constant.as_deref(), constants)?;
            let custom_hi =
                resolve_constant_number(*hundred_value, hundred_constant.as_deref(), constants)?;

            let y_cols: Vec<usize> = (0..width)
                .filter(|&c| {
                    let f = out_schema.field(c);
                    if !matches!(f, Field::Number | Field::Nonnegative) {
                        return false;
                    }
                    !matches!(
                        (&out_schema, c),
                        (TableSchema::Xy { .. } | TableSchema::Survival { .. }, 0)
                    )
                })
                .collect();
            if y_cols.is_empty() {
                return Err("No numeric columns available to normalize.".into());
            }
            let y_set: BTreeSet<usize> = y_cols.iter().copied().collect();
            let mut patch = Patch::default();
            for &r in &active_rows {
                for c in 0..width {
                    if !y_set.contains(&c) {
                        let cell = src_store.get(r, c);
                        if cell.value.is_some() {
                            patch.put(r, c, out_schema.field(c), cell);
                        }
                    }
                }
            }
            for &c in &y_cols {
                let vals: Vec<(usize, f64)> = active_rows
                    .iter()
                    .filter_map(|&r| numeric_cell(src_store, r, c).map(|v| (r, v)))
                    .collect();
                if vals.is_empty() {
                    continue;
                }
                let lo = match zero_mode.as_str() {
                    "min" => vals.iter().map(|(_, v)| *v).fold(f64::INFINITY, f64::min),
                    "firstRow" => vals.first().unwrap().1,
                    _ => custom_lo,
                };
                let hi = match hundred_mode.as_str() {
                    "max" => vals
                        .iter()
                        .map(|(_, v)| *v)
                        .fold(f64::NEG_INFINITY, f64::max),
                    "lastRow" => vals.last().unwrap().1,
                    _ => custom_hi,
                };
                let span = hi - lo;
                if span.abs() <= 1e-15 {
                    continue;
                }
                for &r in &active_rows {
                    let cell = src_store.get(r, c);
                    if let Some(Value::Number(v)) = cell.value {
                        let nv = ((v - lo) / span) * mult;
                        let fld = out_schema.field(c);
                        if nv.is_finite() && !(fld == Field::Nonnegative && nv < 0.0) {
                            patch.put(
                                r,
                                c,
                                fld,
                                Cell {
                                    value: Some(Value::Number(nv)),
                                    excluded: cell.excluded,
                                },
                            );
                        }
                    }
                }
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((out_schema, src_row_count.max(32), out_store))
        }

        TableDerivation::PruneRows { step, mode } => {
            let step = (*step).max(2);
            let out_schema = strip_formulas(src_schema);
            let mut patch = Patch::default();
            let mut out_r = 0usize;
            if mode == "averageBlocks" {
                for chunk in active_rows.chunks(step) {
                    if chunk.is_empty() {
                        continue;
                    }
                    for c in 0..width {
                        let fld = out_schema.field(c);
                        if matches!(fld, Field::Number | Field::Nonnegative) {
                            let nums: Vec<f64> = chunk
                                .iter()
                                .filter_map(|&r| numeric_cell(src_store, r, c))
                                .collect();
                            if !nums.is_empty() {
                                let avg = nums.iter().sum::<f64>() / nums.len() as f64;
                                patch.put(
                                    out_r,
                                    c,
                                    fld,
                                    Cell {
                                        value: Some(Value::Number(avg)),
                                        excluded: false,
                                    },
                                );
                            }
                        } else {
                            let cell = src_store.get(chunk[0], c);
                            if cell.value.is_some() {
                                patch.put(out_r, c, fld, cell);
                            }
                        }
                    }
                    out_r += 1;
                }
            } else {
                for (idx, &r) in active_rows.iter().enumerate() {
                    if idx % step != 0 {
                        continue;
                    }
                    for c in 0..width {
                        let cell = src_store.get(r, c);
                        if cell.value.is_some() {
                            patch.put(out_r, c, out_schema.field(c), cell);
                        }
                    }
                    out_r += 1;
                }
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((out_schema, out_r.max(32), out_store))
        }

        TableDerivation::Transpose => {
            if active_rows.is_empty() {
                return Err("Source table has no populated rows to transpose.".into());
            }
            if active_rows.len() > MAX_GROUPS {
                return Err("Transposing more than 2,048 rows exceeds the column limit.".into());
            }
            // Collect source column names & data columns (skipping row-label col 0 on Grouped/XY)
            let (has_row_col, src_col_specs): (bool, Vec<(usize, String)>) = match src_schema {
                TableSchema::Column { columns } => (
                    false,
                    columns
                        .iter()
                        .enumerate()
                        .map(|(i, c)| (i, c.title.clone()))
                        .collect(),
                ),
                TableSchema::MultipleVariables { columns } => (
                    false,
                    columns
                        .iter()
                        .enumerate()
                        .filter(|(_, c)| c.role == VariableRole::Continuous)
                        .map(|(i, c)| (i, c.title.clone()))
                        .collect(),
                ),
                TableSchema::Xy { y, .. } | TableSchema::Survival { y, .. } => {
                    let mut v = Vec::new();
                    let mut c = 1usize;
                    for s in y {
                        let w = s.width();
                        for rep in 0..w {
                            let name = if w == 1 {
                                s.title.clone()
                            } else {
                                format!("{}:{}", s.title, rep + 1)
                            };
                            v.push((c + rep, name));
                        }
                        c += w;
                    }
                    (true, v)
                }
                TableSchema::Grouped { groups, .. }
                | TableSchema::Contingency { groups, .. }
                | TableSchema::PartsOfWhole { groups, .. } => {
                    let mut v = Vec::new();
                    let mut c = 1usize;
                    for g in groups {
                        let w = g.width();
                        for rep in 0..w {
                            let name = if w == 1 {
                                g.title.clone()
                            } else {
                                format!("{}:{}", g.title, rep + 1)
                            };
                            v.push((c + rep, name));
                        }
                        c += w;
                    }
                    (true, v)
                }
                TableSchema::Nested { groups } => {
                    let mut v = Vec::new();
                    let mut c = 0usize;
                    for g in groups {
                        let w = g.width();
                        for rep in 0..w {
                            v.push((c + rep, format!("{}:{}", g.title, rep + 1)));
                        }
                        c += w;
                    }
                    (false, v)
                }
            };
            if src_col_specs.is_empty() {
                return Err("No numeric columns available to transpose.".into());
            }
            let out_groups: Vec<Series> = active_rows
                .iter()
                .enumerate()
                .map(|(i, &r)| {
                    let title = if has_row_col {
                        let lbl = display(&src_store.get(r, 0));
                        if lbl.trim().is_empty() {
                            format!("Row {}", r + 1)
                        } else {
                            lbl
                        }
                    } else {
                        format!("Row {}", r + 1)
                    };
                    Series {
                        id: format!("c{i}"),
                        title,
                        values: ValueLayout::Single,
                    }
                })
                .collect();
            let out_schema = TableSchema::Grouped {
                row_factor: NamedColumn {
                    id: "row".into(),
                    title: "Series".into(),
                },
                groups: out_groups,
            };
            let mut patch = Patch::default();
            for (out_r, (src_c, col_title)) in src_col_specs.iter().enumerate() {
                patch.put(
                    out_r,
                    0,
                    Field::Label,
                    Cell {
                        value: Some(Value::Text(col_title.clone())),
                        excluded: false,
                    },
                );
                for (out_c_idx, &src_r) in active_rows.iter().enumerate() {
                    let cell = src_store.get(src_r, *src_c);
                    if let Some(Value::Number(v)) = cell.value {
                        if v.is_finite() {
                            patch.put(
                                out_r,
                                out_c_idx + 1,
                                Field::Number,
                                Cell {
                                    value: Some(Value::Number(v)),
                                    excluded: cell.excluded,
                                },
                            );
                        }
                    }
                }
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((out_schema, src_col_specs.len().max(32), out_store))
        }

        TableDerivation::FractionOfTotal { basis, percent } => {
            let out_schema = strip_formulas(src_schema);
            let mult = if *percent { 100.0 } else { 1.0 };
            let num_cols: Vec<usize> = (0..width)
                .filter(|&c| {
                    let f = out_schema.field(c);
                    if !matches!(f, Field::Number | Field::Nonnegative | Field::Count) {
                        return false;
                    }
                    !matches!(
                        (&out_schema, c),
                        (TableSchema::Xy { .. } | TableSchema::Survival { .. }, 0)
                    )
                })
                .collect();
            if num_cols.is_empty() {
                return Err("No numeric columns available for Fraction of Total.".into());
            }
            let num_set: BTreeSet<usize> = num_cols.iter().copied().collect();
            let mut row_sums: BTreeMap<usize, f64> = BTreeMap::new();
            let mut col_sums: BTreeMap<usize, f64> = BTreeMap::new();
            let mut grand = 0.0;
            for &r in &active_rows {
                for &c in &num_cols {
                    if let Some(v) = numeric_cell(src_store, r, c) {
                        *row_sums.entry(r).or_insert(0.0) += v;
                        *col_sums.entry(c).or_insert(0.0) += v;
                        grand += v;
                    }
                }
            }
            // Output schema needs float fields if source was Contingency (Field::Count)
            let float_schema = match &out_schema {
                TableSchema::Contingency { row_factor, groups } => TableSchema::Grouped {
                    row_factor: row_factor.clone(),
                    groups: groups.clone(),
                },
                other => other.clone(),
            };
            let mut patch = Patch::default();
            for &r in &active_rows {
                for c in 0..width {
                    if !num_set.contains(&c) {
                        let cell = src_store.get(r, c);
                        if cell.value.is_some() {
                            patch.put(r, c, float_schema.field(c), cell);
                        }
                    } else {
                        let cell = src_store.get(r, c);
                        if let Some(Value::Number(v)) = cell.value {
                            let denom = match basis.as_str() {
                                "row" => row_sums.get(&r).copied().unwrap_or(0.0),
                                "column" => col_sums.get(&c).copied().unwrap_or(0.0),
                                _ => grand,
                            };
                            if denom.abs() > 1e-15 {
                                let frac = (v / denom) * mult;
                                if frac.is_finite() {
                                    let fld = float_schema.field(c);
                                    if !(fld == Field::Nonnegative && frac < 0.0) {
                                        patch.put(
                                            r,
                                            c,
                                            fld,
                                            Cell {
                                                value: Some(Value::Number(frac)),
                                                excluded: cell.excluded,
                                            },
                                        );
                                    }
                                }
                            }
                        }
                    }
                }
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((float_schema, src_row_count.max(32), out_store))
        }

        TableDerivation::RowStatistics { metric } => {
            let summarize_slice = |vals: &[f64]| -> (f64, f64, f64, f64, f64, usize) {
                let n = vals.len();
                let total: f64 = vals.iter().sum();
                let mean = total / n as f64;
                let sd = if n >= 2 {
                    (vals.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (n - 1) as f64).sqrt()
                } else {
                    0.0
                };
                let sem = sd / (n as f64).sqrt();
                let mut sorted = vals.to_vec();
                sorted.sort_by(|a, b| a.total_cmp(b));
                let median = if n % 2 == 1 {
                    sorted[n / 2]
                } else {
                    0.5 * (sorted[n / 2 - 1] + sorted[n / 2])
                };
                (mean, sd, sem, median, total, n)
            };
            let pick_scalar = |s: (f64, f64, f64, f64, f64, usize)| -> f64 {
                match metric.as_str() {
                    "sd" => s.1,
                    "sem" => s.2,
                    "median" => s.3,
                    "total" => s.4,
                    _ => s.0,
                }
            };
            let is_summary_out = metric == "meanSdN" || metric == "meanSemN";
            let out_layout = if metric == "meanSdN" {
                ValueLayout::MeanSdN
            } else if metric == "meanSemN" {
                ValueLayout::MeanSemN
            } else {
                ValueLayout::Single
            };

            match src_schema {
                TableSchema::Xy { x, y } => {
                    let out_y: Vec<Series> = y
                        .iter()
                        .map(|s| Series {
                            id: s.id.clone(),
                            title: s.title.clone(),
                            values: out_layout.clone(),
                        })
                        .collect();
                    let out_schema = TableSchema::Xy {
                        x: x.clone(),
                        y: out_y,
                    };
                    let mut patch = Patch::default();
                    for (out_r, &r) in active_rows.iter().enumerate() {
                        let x_cell = src_store.get(r, 0);
                        if x_cell.value.is_some() {
                            patch.put(out_r, 0, out_schema.field(0), x_cell);
                        }
                        let mut src_c = 1usize;
                        let mut dst_c = 1usize;
                        for s in y {
                            let w = s.width();
                            let vals: Vec<f64> = if s.values.is_summary() {
                                numeric_cell(src_store, r, src_c).into_iter().collect()
                            } else {
                                (0..w)
                                    .filter_map(|rep| numeric_cell(src_store, r, src_c + rep))
                                    .collect()
                            };
                            if !vals.is_empty() {
                                let stats = summarize_slice(&vals);
                                if is_summary_out {
                                    patch.put(out_r, dst_c, Field::Number, Cell { value: Some(Value::Number(stats.0)), excluded: false });
                                    patch.put(out_r, dst_c + 1, Field::Nonnegative, Cell { value: Some(Value::Number(if metric == "meanSdN" { stats.1 } else { stats.2 })), excluded: false });
                                    patch.put(out_r, dst_c + 2, Field::Count, Cell { value: Some(Value::Number(stats.5 as f64)), excluded: false });
                                } else {
                                    patch.put(out_r, dst_c, Field::Number, Cell { value: Some(Value::Number(pick_scalar(stats))), excluded: false });
                                }
                            }
                            src_c += w;
                            dst_c += if is_summary_out { 3 } else { 1 };
                        }
                    }
                    let mut out_store = Store::default();
                    out_store.patch(patch);
                    Ok((out_schema, active_rows.len().max(32), out_store))
                }
                TableSchema::Grouped { row_factor, groups } => {
                    let out_groups: Vec<Series> = groups
                        .iter()
                        .map(|g| Series {
                            id: g.id.clone(),
                            title: g.title.clone(),
                            values: out_layout.clone(),
                        })
                        .collect();
                    let out_schema = TableSchema::Grouped {
                        row_factor: row_factor.clone(),
                        groups: out_groups,
                    };
                    let mut patch = Patch::default();
                    for (out_r, &r) in active_rows.iter().enumerate() {
                        let lbl = src_store.get(r, 0);
                        if lbl.value.is_some() {
                            patch.put(out_r, 0, Field::Label, lbl);
                        }
                        let mut src_c = 1usize;
                        let mut dst_c = 1usize;
                        for g in groups {
                            let w = g.width();
                            let vals: Vec<f64> = if g.values.is_summary() {
                                numeric_cell(src_store, r, src_c).into_iter().collect()
                            } else {
                                (0..w)
                                    .filter_map(|rep| numeric_cell(src_store, r, src_c + rep))
                                    .collect()
                            };
                            if !vals.is_empty() {
                                let stats = summarize_slice(&vals);
                                if is_summary_out {
                                    patch.put(out_r, dst_c, Field::Number, Cell { value: Some(Value::Number(stats.0)), excluded: false });
                                    patch.put(out_r, dst_c + 1, Field::Nonnegative, Cell { value: Some(Value::Number(if metric == "meanSdN" { stats.1 } else { stats.2 })), excluded: false });
                                    patch.put(out_r, dst_c + 2, Field::Count, Cell { value: Some(Value::Number(stats.5 as f64)), excluded: false });
                                } else {
                                    patch.put(out_r, dst_c, Field::Number, Cell { value: Some(Value::Number(pick_scalar(stats))), excluded: false });
                                }
                            }
                            src_c += w;
                            dst_c += if is_summary_out { 3 } else { 1 };
                        }
                    }
                    let mut out_store = Store::default();
                    out_store.patch(patch);
                    Ok((out_schema, active_rows.len().max(32), out_store))
                }
                _ => {
                    // For Column / Nested / MultipleVariables, summarize across numeric columns per row
                    let out_schema = TableSchema::Column {
                        columns: vec![
                            NamedColumn { id: "mean".into(), title: "Mean".into() },
                            NamedColumn { id: "sd".into(), title: "SD".into() },
                            NamedColumn { id: "sem".into(), title: "SEM".into() },
                            NamedColumn { id: "median".into(), title: "Median".into() },
                            NamedColumn { id: "total".into(), title: "Total".into() },
                            NamedColumn { id: "n".into(), title: "N".into() },
                        ],
                    };
                    let mut patch = Patch::default();
                    for (out_r, &r) in active_rows.iter().enumerate() {
                        let vals: Vec<f64> = (0..width)
                            .filter(|&c| matches!(src_schema.field(c), Field::Number | Field::Nonnegative | Field::Count))
                            .filter_map(|c| numeric_cell(src_store, r, c))
                            .collect();
                        if !vals.is_empty() {
                            let s = summarize_slice(&vals);
                            for (ci, v) in [s.0, s.1, s.2, s.3, s.4, s.5 as f64].into_iter().enumerate() {
                                patch.put(out_r, ci, Field::Number, Cell { value: Some(Value::Number(v)), excluded: false });
                            }
                        }
                    }
                    let mut out_store = Store::default();
                    out_store.patch(patch);
                    Ok((out_schema, active_rows.len().max(32), out_store))
                }
            }
        }

        TableDerivation::Filter { match_all, rules } => {
            if rules.is_empty() {
                return Err("Add at least one filter rule.".into());
            }
            for rule in rules {
                if rule.column >= width {
                    return Err(format!("Filter column {} is out of range.", rule.column + 1));
                }
            }
            let out_schema = strip_formulas(src_schema);
            let mut patch = Patch::default();
            let mut out_r = 0usize;
            for &r in &active_rows {
                let keep = if *match_all {
                    rules
                        .iter()
                        .all(|rule| eval_filter_rule(&src_store.get(r, rule.column), rule))
                } else {
                    rules
                        .iter()
                        .any(|rule| eval_filter_rule(&src_store.get(r, rule.column), rule))
                };
                if !keep {
                    continue;
                }
                for c in 0..width {
                    let cell = src_store.get(r, c);
                    if cell.value.is_some() {
                        patch.put(out_r, c, out_schema.field(c), cell);
                    }
                }
                out_r += 1;
            }
            let mut out_store = Store::default();
            out_store.patch(patch);
            Ok((out_schema, out_r.max(32), out_store))
        }
    }
}

pub fn create_derived_table(
    snap: &mut Snapshot,
    source_id: &str,
    new_id: String,
    title: String,
    derivation: TableDerivation,
) -> Fallible<String> {
    let info_id = match &derivation {
        TableDerivation::Transform { info_id, .. }
        | TableDerivation::Normalize { info_id, .. } => info_id.clone(),
        _ => None,
    };
    let src_table = snap.table(source_id)?.clone();
    let src_store = snap
        .stores
        .get(source_id)
        .ok_or("Missing source table storage.")?
        .clone();
    let constants = info_constants(snap, info_id.as_deref());
    let (out_schema, out_rows, out_store) = compute_derived_output(
        &src_table.schema,
        src_table.row_count,
        &src_store,
        &derivation,
        &constants,
    )?;
    out_schema.validate()?;
    let mut inputs = vec![Input {
        slot: "source".into(),
        source: source_id.to_owned(),
        output: vec![],
    }];
    if let Some(iid) = info_id {
        inputs.push(Input {
            slot: "info".into(),
            source: iid,
            output: vec![],
        });
    }
    snap.doc.nodes.push(DagNode {
        id: new_id.clone(),
        title,
        inputs,
        payload: Payload::Data {
            table: DataTable {
                storage_id: new_id.clone(),
                row_count: out_rows,
                schema: out_schema,
                derivation: Some(derivation),
            },
        },
    });
    snap.stores.insert(new_id.clone(), out_store);
    snap.row_indices
        .insert(new_id.clone(), RowIndex::new(out_rows));
    Ok(new_id)
}

pub fn recompute_derived_nodes(snap: &mut Snapshot, dag: &Dag, changed: Option<&[String]>) {
    let filter_set: Option<BTreeSet<&str>> = changed.map(|ids| ids.iter().map(String::as_str).collect());
    for node_id in dag.order() {
        if let Some(ref set) = filter_set {
            if !set.contains(node_id.as_str()) {
                continue;
            }
        }
        let info = snap.doc.nodes.iter().find(|n| n.id == *node_id).and_then(|n| {
            let Payload::Data { table } = &n.payload else {
                return None;
            };
            let deriv = table.derivation.as_ref()?.clone();
            let src_id = n.inputs.iter().find(|i| i.slot == "source")?.source.clone();
            let info_id = n.inputs.iter().find(|i| i.slot == "info").map(|i| i.source.clone());
            Some((src_id, info_id, deriv))
        });
        let Some((src_id, info_id, deriv)) = info else {
            continue;
        };
        let Ok(src_table) = snap.table(&src_id).cloned() else {
            continue;
        };
        let Some(src_store) = snap.stores.get(&src_id).cloned() else {
            continue;
        };
        let constants = info_constants(snap, info_id.as_deref());
        if let Ok((out_schema, out_rows, out_store)) = compute_derived_output(
            &src_table.schema,
            src_table.row_count,
            &src_store,
            &deriv,
            &constants,
        ) {
            if let Some(node) = snap.doc.nodes.iter_mut().find(|n| n.id == *node_id) {
                if let Payload::Data { table } = &mut node.payload {
                    table.schema = out_schema;
                    table.row_count = out_rows;
                }
            }
            snap.stores.insert(node_id.clone(), out_store);
            snap.row_indices
                .insert(node_id.clone(), RowIndex::new(out_rows));
        }
    }
}
