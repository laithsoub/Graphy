//! Changing the shape of a table: rows, data sets, and find and replace.
use crate::wrangle::col_letters;
use crate::{display, formulas, name, read_value, Snapshot, MAX_ROWS};
use document::*;
use std::collections::BTreeSet;
use store::{Cell, Patch, RowIndex, Store};

fn editable<'a>(snap: &'a Snapshot, id: &str) -> Fallible<&'a DataTable> {
    let table = snap.table(id)?;
    if table.derivation.is_some() {
        return Err("This table is calculated from another one. Change the source table instead.".into());
    }
    Ok(table)
}

/// Moves every cell. `place` gives the new position, or None to drop the cell.
fn remap(
    snap: &mut Snapshot,
    id: &str,
    schema: TableSchema,
    row_count: usize,
    place: impl Fn(usize, usize) -> Option<(usize, usize)>,
) -> Fallible<()> {
    let mut patch = Patch::default();
    for (r, c, cell) in snap.stores.get(id).ok_or("Missing table storage.")?.populated() {
        if let Some((nr, nc)) = place(r, c) {
            patch.put(nr, nc, schema.field(nc), cell);
        }
    }
    let mut store = Store::default();
    store.patch(patch);
    if schema.has_formulas() {
        formulas::refresh(&schema, &mut store, None)?;
    }
    snap.stores.insert(id.to_owned(), store);
    let node = snap.doc.nodes.iter_mut().find(|n| n.id == id).ok_or("Unknown table")?;
    let Payload::Data { table } = &mut node.payload else {
        return Err("Select a data table.".into());
    };
    table.schema = schema;
    table.row_count = row_count;
    Ok(())
}

fn index(snap: &Snapshot, id: &str, rows: usize) -> RowIndex {
    snap.row_indices.get(id).cloned().unwrap_or_else(|| RowIndex::new(rows))
}

pub fn insert_rows(snap: &mut Snapshot, id: &str, at: usize, count: usize) -> Fallible<()> {
    let table = editable(snap, id)?;
    let (schema, rows) = (table.schema.clone(), table.row_count);
    if at > rows || count == 0 {
        return Err("Choose where to insert the rows.".into());
    }
    let total = rows.saturating_add(count);
    if total > MAX_ROWS {
        return Err(format!("A table holds up to {MAX_ROWS} rows."));
    }
    let mut ids = index(snap, id, rows);
    ids.insert(at, count);
    remap(snap, id, schema, total, |r, c| Some((if r < at { r } else { r + count }, c)))?;
    snap.row_indices.insert(id.to_owned(), ids);
    Ok(())
}

pub fn delete_rows(snap: &mut Snapshot, id: &str, at: usize, count: usize) -> Fallible<()> {
    let table = editable(snap, id)?;
    let (schema, rows) = (table.schema.clone(), table.row_count);
    let end = at.saturating_add(count).min(rows);
    if at >= end {
        return Err("Select the rows to delete.".into());
    }
    if end - at == rows {
        return Err("A table needs at least one row. Clear the cells instead.".into());
    }
    let mut ids = index(snap, id, rows);
    ids.remove(at, end - at);
    remap(snap, id, schema, rows - (end - at), |r, c| match r {
        r if r < at => Some((r, c)),
        r if r < end => None,
        r => Some((r - (end - at), c)),
    })?;
    snap.row_indices.insert(id.to_owned(), ids);
    Ok(())
}

/// First column and width of every data set, after any X or label column.
fn spans(schema: &TableSchema) -> Vec<(usize, usize)> {
    let of = |series: &[Series], mut at: usize| {
        series
            .iter()
            .map(|s| {
                at += s.width();
                (at - s.width(), s.width())
            })
            .collect()
    };
    match schema {
        TableSchema::Column { columns } => (0..columns.len()).map(|i| (i, 1)).collect(),
        TableSchema::MultipleVariables { columns } => (0..columns.len()).map(|i| (i, 1)).collect(),
        TableSchema::Nested { groups } => of(groups, 0),
        TableSchema::Xy { y, .. } | TableSchema::Survival { y, .. } => of(y, 1),
        TableSchema::Grouped { groups, .. }
        | TableSchema::Contingency { groups, .. }
        | TableSchema::PartsOfWhole { groups, .. } => of(groups, 1),
    }
}

/// Adds an empty data set before position `at`, laid out like its neighbour.
pub fn insert_series(snap: &mut Snapshot, id: &str, at: usize, title: Option<String>) -> Fallible<()> {
    let table = editable(snap, id)?;
    let (mut schema, rows) = (table.schema.clone(), table.row_count);
    let places = spans(&schema);
    let at = at.min(places.len());
    let mut n = places.len();
    let letters = col_letters(places.len());
    let kind = match schema {
        TableSchema::Column { .. } | TableSchema::Nested { .. } => "Group",
        TableSchema::MultipleVariables { .. } => "Variable",
        _ => "Data set",
    };
    let title = match title {
        Some(t) if !t.trim().is_empty() => name(t)?,
        _ => format!("{kind} {letters}"),
    };
    let mut fresh = |used: &dyn Fn(&str) -> bool| loop {
        let id = format!("c{n}");
        if !used(&id) {
            break id;
        }
        n += 1;
    };
    let width = match &mut schema {
        TableSchema::Column { columns } => {
            let id = fresh(&|k| columns.iter().any(|c| c.id == k));
            columns.insert(at, NamedColumn { id, title });
            1
        }
        TableSchema::MultipleVariables { columns } => {
            let id = fresh(&|k| columns.iter().any(|c| c.id == k));
            columns.insert(at, Variable { id, title, role: VariableRole::Continuous, formula: None });
            1
        }
        TableSchema::PartsOfWhole { .. } => {
            return Err("A Parts of whole table holds one set of values.".into())
        }
        TableSchema::Nested { groups: y }
        | TableSchema::Xy { y, .. }
        | TableSchema::Survival { y, .. }
        | TableSchema::Grouped { groups: y, .. }
        | TableSchema::Contingency { groups: y, .. } => {
            let id = fresh(&|k| y.iter().any(|c| c.id == k));
            let values = y[at.min(y.len() - 1)].values.clone();
            let series = Series { id, title, values };
            let width = series.width();
            y.insert(at, series);
            width
        }
    };
    schema.validate()?;
    let start = places.get(at).map_or_else(|| places.last().map_or(0, |(a, w)| a + w), |p| p.0);
    remap(snap, id, schema, rows, |r, c| Some((r, if c < start { c } else { c + width })))
}

pub fn delete_series(snap: &mut Snapshot, id: &str, ids: &[String]) -> Fallible<()> {
    let table = editable(snap, id)?;
    let (mut schema, rows) = (table.schema.clone(), table.row_count);
    let places = spans(&schema);
    let gone: BTreeSet<&str> = ids.iter().map(String::as_str).collect();
    let mut dropped = Vec::new();
    let mut keep = |i: usize, key: &str| {
        let stays = !gone.contains(key);
        if !stays {
            dropped.push(i);
        }
        stays
    };
    let mut at = 0;
    let mut test = |key: &str| {
        at += 1;
        keep(at - 1, key)
    };
    let left = match &mut schema {
        TableSchema::Column { columns } => {
            columns.retain(|c| test(&c.id));
            columns.len()
        }
        TableSchema::MultipleVariables { columns } => {
            columns.retain(|c| test(&c.id));
            columns.len()
        }
        TableSchema::Nested { groups: y }
        | TableSchema::Xy { y, .. }
        | TableSchema::Survival { y, .. }
        | TableSchema::Grouped { groups: y, .. }
        | TableSchema::Contingency { groups: y, .. }
        | TableSchema::PartsOfWhole { groups: y, .. } => {
            y.retain(|c| test(&c.id));
            y.len()
        }
    };
    if dropped.is_empty() {
        return Err("Select the data sets to delete.".into());
    }
    if left == 0 {
        return Err("A table needs at least one data set. Delete the table instead.".into());
    }
    schema.validate()?;
    for node in &snap.doc.nodes {
        let uses = node.inputs.iter().any(|i| i.source == id);
        if let (true, Payload::Graph { definition }) = (uses, &node.payload) {
            let axes = snap.graph_definitions.get(definition).and_then(|d| d.variable_axes.as_ref());
            if axes.is_some_and(|a| a.iter().any(|v| gone.contains(v.as_str()))) {
                return Err(format!("“{}” plots this variable. Change that graph first.", node.title));
            }
        }
    }
    let cut: Vec<(usize, usize)> = dropped.iter().map(|&i| places[i]).collect();
    remap(snap, id, schema, rows, |r, c| {
        if cut.iter().any(|&(a, w)| c >= a && c < a + w) {
            return None;
        }
        Some((r, c - cut.iter().filter(|&&(a, _)| a < c).map(|&(_, w)| w).sum::<usize>()))
    })
}

fn matches(cell: &Cell, text: &str, whole: bool) -> bool {
    let shown = display(cell).to_lowercase();
    if whole {
        shown == text
    } else {
        shown.contains(text)
    }
}

/// Cells whose shown text matches, in reading order.
pub fn find(snap: &Snapshot, id: &str, text: &str, whole: bool) -> Fallible<Vec<(usize, usize)>> {
    snap.table(id)?;
    let text = text.trim().to_lowercase();
    if text.is_empty() {
        return Ok(vec![]);
    }
    let store = snap.stores.get(id).ok_or("Missing table storage.")?;
    let mut found: Vec<_> = store
        .populated()
        .filter(|(_, _, cell)| matches(cell, &text, whole))
        .map(|(r, c, _)| (r, c))
        .collect();
    found.sort_unstable();
    Ok(found)
}

pub fn replace(snap: &mut Snapshot, id: &str, text: &str, with: &str, whole: bool) -> Fallible<usize> {
    let schema = editable(snap, id)?.schema.clone();
    let found = find(snap, id, text, whole)?;
    let needle = text.trim().to_lowercase();
    let store = snap.stores.get(id).ok_or("Missing table storage.")?;
    let mut patch = Patch::default();
    let mut count = 0;
    for (r, c) in found {
        if schema.calculated(c) {
            continue;
        }
        let cell = store.get(r, c);
        let next = if whole {
            with.trim().to_owned()
        } else {
            replace_ignoring_case(&display(&cell), &needle, with.trim())
        };
        let field = schema.field(c);
        let value = read_value(&next, field)
            .map_err(|e| format!("Row {}, column {}: “{next}” does not fit there. {e}", r + 1, c + 1))?;
        let excluded = value.is_some() && cell.excluded;
        patch.put(r, c, field, Cell { value, excluded });
        count += 1;
    }
    let store = snap.stores.get_mut(id).ok_or("Missing table storage.")?;
    store.patch(patch);
    if schema.has_formulas() {
        formulas::refresh(&schema, store, None)?;
    }
    Ok(count)
}

fn replace_ignoring_case(shown: &str, needle: &str, with: &str) -> String {
    let lower: Vec<char> = shown.chars().map(|c| c.to_lowercase().next().unwrap_or(c)).collect();
    let (chars, needle): (Vec<char>, Vec<char>) = (shown.chars().collect(), needle.chars().collect());
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        if lower[i..].starts_with(&needle) {
            out.push_str(with);
            i += needle.len();
        } else {
            out.push(chars[i]);
            i += 1;
        }
    }
    out
}
