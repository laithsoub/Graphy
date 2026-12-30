//! Derived columns use the same immutable numeric blocks as measured values.
//! Errors are grid annotations only. IPC and TSV expose nulls in those positions.
use super::*;
use std::ops::Range;

fn numeric(store: &Store, row: usize, col: usize) -> Option<(f64, bool)> {
    let cell = store.get(row, col);
    match cell.value {
        Some(Value::Number(x)) => Some((x, cell.excluded)),
        _ => None,
    }
}

#[derive(Default)]
struct Summary {
    min: f64,
    max: f64,
    mean: f64,
    sd: f64,
    scale: f64,
}

impl Summary {
    fn from_rows(store: &Store, rows: &[usize], col: usize) -> Self {
        let values = rows.iter().filter_map(|&r| {
            numeric(store, r, col)
                .filter(|(_, excluded)| !excluded)
                .map(|(x, _)| x)
        });
        let (min, max) = values
            .clone()
            .fold((f64::INFINITY, f64::NEG_INFINITY), |(lo, hi), x| {
                (lo.min(x), hi.max(x))
            });
        if min >= max {
            return Self::default();
        }
        // Scale first so large finite values don't overflow the range or variance.
        // Exact power-of-two scaling preserves midpoints used by threshold rules.
        let magnitude = min.abs().max(max.abs());
        let scale = f64::from_bits(magnitude.to_bits() & (0x7ff << 52)).max(f64::MIN_POSITIVE);
        let (mut n, mut mean, mut m2) = (0., 0., 0.);
        for x in values {
            n += 1.;
            let y = x / scale - min / scale;
            let delta = y - mean;
            mean += delta / n;
            m2 += delta * (y - mean);
        }
        Self {
            min: min / scale,
            max: max / scale,
            mean,
            sd: (m2 / (n - 1.)).sqrt(),
            scale,
        }
    }
}

fn evaluate(step: &FormulaStep, stats: &Summary, store: &Store, row: usize) -> Option<Cell> {
    use Formula::*;
    let (a, excluded) = numeric(store, row, step.source)?;
    let (b, second_excluded) = match step.other {
        Some(i) => numeric(store, row, i)?,
        None => (0., false),
    };
    let x = match step.formula {
        Ratio { .. } => a / b,
        Sum { .. } => a + b,
        Difference { .. } => a - b,
        Product { .. } => a * b,
        Log10 { .. } => a.log10(),
        Ln { .. } => a.ln(),
        Normalize { .. } => 100. * ((a / stats.scale - stats.min) / (stats.max - stats.min)),
        Standardize { .. } => (a / stats.scale - stats.min - stats.mean) / stats.sd,
        Threshold {
            cutoff,
            below,
            otherwise,
            ..
        } => {
            if a < *cutoff {
                *below
            } else {
                *otherwise
            }
        }
    };
    x.is_finite().then_some(Cell {
        value: Some(Value::Number(x)),
        excluded: excluded || second_excluded,
    })
}

pub fn warning(step: &FormulaStep, store: &Store, row: usize) -> Option<&'static str> {
    use Formula::*;
    let (a, _) = numeric(store, row, step.source)?;
    if let Some(i) = step.other {
        let (b, _) = numeric(store, row, i)?;
        if matches!(step.formula, Ratio { .. }) && b == 0. {
            return Some("#DIV/0!");
        }
    }
    Some(match step.formula {
        Ln { .. } | Log10 { .. } if a <= 0. => "#DOMAIN!",
        Normalize { .. } | Standardize { .. } => "#SCALE!",
        _ => "#NUM!",
    })
}

pub fn refresh(
    schema: &TableSchema,
    store: &mut Store,
    edit: Option<(Range<usize>, Range<usize>)>,
) -> Fallible<()> {
    let plan = schema.formula_plan()?;
    if plan.is_empty() {
        return Ok(());
    }
    let mut dirty = vec![edit.is_none(); schema.width()];
    let mut full = vec![edit.is_none(); schema.width()];
    let mut local = Vec::new();
    if let Some((rows, cols)) = edit {
        dirty[cols].fill(true);
        local.extend(rows);
    }
    let mut all = None;
    for step in plan {
        let touches = |flags: &[bool]| flags[step.source] || step.other.is_some_and(|i| flags[i]);
        if !touches(&dirty) {
            continue;
        }
        dirty[step.output] = true;
        let aggregate = matches!(
            step.formula,
            Formula::Normalize { .. } | Formula::Standardize { .. }
        );
        full[step.output] = aggregate || touches(&full);
        let rows = if full[step.output] {
            &*all.get_or_insert_with(|| store.populated_rows())
        } else {
            &local
        };
        let stats = if aggregate {
            Summary::from_rows(store, rows, step.source)
        } else {
            Summary::default()
        };
        for chunk in rows.chunks(8192) {
            let mut patch = Patch::default();
            for &r in chunk {
                let cell = evaluate(&step, &stats, store, r).unwrap_or_default();
                if cell != store.get(r, step.output) {
                    patch.put(r, step.output, Field::Number, cell)
                }
            }
            store.patch(patch);
        }
    }
    Ok(())
}

pub fn check_raw(schema: &TableSchema, cols: Range<usize>) -> Fallible<()> {
    if cols.into_iter().any(|c| schema.calculated(c)) {
        return Err(
            "Calculated columns are read-only. Edit the formula or its source cells.".into(),
        );
    }
    Ok(())
}

impl Snapshot {
    pub(super) fn remove_formula(&mut self, id: &str, key: &str) -> Fallible<()> {
        for node in self
            .doc
            .nodes
            .iter()
            .filter(|n| n.inputs.iter().any(|i| i.source == id))
        {
            let in_use = match &node.payload {
                Payload::Graph { definition } => self.graph_definitions[definition]
                    .variable_axes
                    .as_ref()
                    .is_some_and(|axes| axes.iter().any(|v| v == key)),
                Payload::Analysis { definition } => {
                    let opts = &self.definitions[definition].options;
                    opts["response"] == key
                        || opts["time"] == key
                        || opts["event"] == key
                        || opts["columns"]
                            .as_array()
                            .is_none_or(|cols| cols.iter().any(|v| v == key))
                }
                _ => false,
            };
            if in_use {
                return Err(format!(
                    "Change the variables used by “{}” before removing this column.",
                    node.title
                ));
            }
        }
        let node = self
            .doc
            .nodes
            .iter_mut()
            .find(|n| n.id == id)
            .ok_or("Unknown table")?;
        let Payload::Data { table } = &mut node.payload else {
            return Err("Select a data table.".into());
        };
        let TableSchema::MultipleVariables { columns } = &mut table.schema else {
            return Err("Select a Multiple Variables table.".into());
        };
        let index = columns
            .iter()
            .position(|v| v.id == key && v.formula.is_some())
            .ok_or("Select a calculated column.")?;
        columns.remove(index);
        table
            .schema
            .validate()
            .map_err(|_| "Another formula uses this column. Change that formula first.")?;
        self.stores.get_mut(id).unwrap().remove_column(index);
        Ok(())
    }
}
