//! Sparse, chunked column store. Clones share Arrow buffers until a patch replaces a block.
use arrow_array::{Array, BooleanArray, Date32Array, Float64Array, StringArray};
use document::Field;
use std::{collections::BTreeMap, sync::Arc};

const SIZE: usize = 512;
#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Number(f64),
    Text(String),
    Date(i32),
}
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Cell {
    pub value: Option<Value>,
    pub excluded: bool,
}
#[derive(Clone)]
enum Values {
    Numbers(Float64Array),
    Text(StringArray),
    Dates(Date32Array),
}
#[derive(Clone)]
struct Block {
    values: Values,
    excluded: BooleanArray,
}
impl Block {
    fn read(&self, i: usize) -> Cell {
        let value = match &self.values {
            Values::Numbers(a) if a.is_valid(i) => Some(Value::Number(a.value(i))),
            Values::Dates(a) if a.is_valid(i) => Some(Value::Date(a.value(i))),
            Values::Text(a) if a.is_valid(i) => Some(Value::Text(a.value(i).to_owned())),
            _ => None,
        };
        Cell {
            value,
            excluded: self.excluded.value(i),
        }
    }
    fn from_cells(kind: Field, cells: &[Cell]) -> Self {
        let values = match kind {
            Field::Number | Field::Count | Field::Nonnegative | Field::Status => Values::Numbers(
                cells
                    .iter()
                    .map(|c| match c.value {
                        Some(Value::Number(v)) => Some(v),
                        _ => None,
                    })
                    .collect(),
            ),
            Field::Date => Values::Dates(
                cells
                    .iter()
                    .map(|c| match c.value {
                        Some(Value::Date(v)) => Some(v),
                        _ => None,
                    })
                    .collect(),
            ),
            Field::Label | Field::Category => Values::Text(
                cells
                    .iter()
                    .map(|c| match &c.value {
                        Some(Value::Text(v)) => Some(v.as_str()),
                        _ => None,
                    })
                    .collect(),
            ),
        };
        Self {
            values,
            excluded: BooleanArray::from_iter(cells.iter().map(|c| Some(c.excluded))),
        }
    }
}
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

/// Run-length encoded immutable row identifiers (`r1`, `r2`, ...), keeping O(1) memory even
/// for 16,777,216-row sparse tables while preserving stable row identity across extensions.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RowRun {
    pub start_id: u64,
    pub len: usize,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RowIndex {
    pub runs: Vec<RowRun>,
    pub next_id: u64,
}

impl Default for RowIndex {
    fn default() -> Self {
        Self {
            runs: Vec::new(),
            next_id: 1,
        }
    }
}

impl RowIndex {
    pub fn new(row_count: usize) -> Self {
        if row_count == 0 {
            return Self::default();
        }
        Self {
            runs: vec![RowRun {
                start_id: 1,
                len: row_count,
            }],
            next_id: row_count as u64 + 1,
        }
    }

    pub fn len(&self) -> usize {
        self.runs.iter().map(|r| r.len).sum()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }

    pub fn is_default_contiguous(&self) -> bool {
        match self.runs.as_slice() {
            [] => self.next_id == 1,
            [run] => run.start_id == 1 && self.next_id == run.len as u64 + 1,
            _ => false,
        }
    }

    pub fn extend_to(&mut self, new_row_count: usize) {
        let current = self.len();
        if new_row_count <= current {
            return;
        }
        let delta = new_row_count - current;
        let start = self.next_id;
        self.next_id += delta as u64;
        if let Some(last) = self.runs.last_mut() {
            if last.start_id + last.len as u64 == start {
                last.len += delta;
                return;
            }
        }
        self.runs.push(RowRun {
            start_id: start,
            len: delta,
        });
    }

    /// Splits a run so that a run starts at `row`. Returns its position in `runs`.
    fn split_at(&mut self, row: usize) -> usize {
        let mut offset = 0;
        for i in 0..self.runs.len() {
            let len = self.runs[i].len;
            if row == offset {
                return i;
            }
            if row < offset + len {
                let head = row - offset;
                let tail = RowRun {
                    start_id: self.runs[i].start_id + head as u64,
                    len: len - head,
                };
                self.runs[i].len = head;
                self.runs.insert(i + 1, tail);
                return i + 1;
            }
            offset += len;
        }
        self.runs.len()
    }
    /// New rows get new IDs. Existing rows keep theirs.
    pub fn insert(&mut self, row: usize, count: usize) {
        if count == 0 {
            return;
        }
        let at = self.split_at(row);
        self.runs.insert(at, RowRun { start_id: self.next_id, len: count });
        self.next_id += count as u64;
    }
    pub fn remove(&mut self, row: usize, count: usize) {
        let from = self.split_at(row);
        let to = self.split_at(row + count);
        self.runs.drain(from..to);
    }

    pub fn id_number(&self, row: usize) -> Option<u64> {
        let mut offset = 0usize;
        for run in &self.runs {
            if row < offset + run.len {
                return Some(run.start_id + (row - offset) as u64);
            }
            offset += run.len;
        }
        None
    }

    pub fn row_id(&self, row: usize) -> Option<String> {
        self.id_number(row).map(|id| format!("r{id}"))
    }

    pub fn validate(&self, expected_rows: usize) -> Result<(), String> {
        let mut total = 0usize;
        let mut seen_ranges: Vec<(u64, u64)> = Vec::with_capacity(self.runs.len());
        for run in &self.runs {
            if run.start_id == 0 || run.len == 0 {
                return Err("Invalid row ID run.".into());
            }
            let end = run
                .start_id
                .checked_add(run.len as u64)
                .ok_or("Row ID overflow.")?;
            if end > self.next_id {
                return Err("Row ID exceeds next_id.".into());
            }
            seen_ranges.push((run.start_id, end));
            total = total.checked_add(run.len).ok_or("Row count overflow.")?;
        }
        if total != expected_rows {
            return Err("Row index length does not match rowCount.".into());
        }
        seen_ranges.sort_unstable();
        for pair in seen_ranges.windows(2) {
            if pair[0].1 > pair[1].0 {
                return Err("Duplicate row ID in row index.".into());
            }
        }
        Ok(())
    }
}

impl Block {
    fn byte_size(&self) -> usize {
        let val_bytes = match &self.values {
            Values::Numbers(a) => a.get_array_memory_size(),
            Values::Text(a) => a.get_array_memory_size(),
            Values::Dates(a) => a.get_array_memory_size(),
        };
        val_bytes + self.excluded.get_array_memory_size()
    }
}

#[derive(Default, Clone)]
pub struct Store {
    blocks: BTreeMap<(usize, usize), Arc<Block>>,
}
impl Store {
    pub fn get(&self, r: usize, c: usize) -> Cell {
        self.blocks
            .get(&(c, r / SIZE))
            .map(|b| b.read(r % SIZE))
            .unwrap_or_default()
    }
    pub fn populated(&self) -> impl Iterator<Item = (usize, usize, Cell)> + '_ {
        self.blocks.iter().flat_map(|(&(c, k), block)| {
            (0..SIZE).filter_map(move |i| {
                let cell = block.read(i);
                cell.value.as_ref()?;
                Some((k * SIZE + i, c, cell))
            })
        })
    }
    /// Returns sorted distinct row indices that have at least one non-empty cell across any column.
    pub fn populated_rows(&self) -> Vec<usize> {
        let mut rows = BTreeSet::new();
        for (&(_, k), block) in &self.blocks {
            for i in 0..SIZE {
                if block.read(i).value.is_some() {
                    rows.insert(k * SIZE + i);
                }
            }
        }
        rows.into_iter().collect()
    }
    /// Returns `(Arc pointer address, estimated bytes)` for every retained block so history
    /// retention can deduplicate shared immutable Arrow buffers accurately.
    pub fn block_usage(&self) -> impl Iterator<Item = (usize, usize)> + '_ {
        self.blocks
            .values()
            .map(|b| (Arc::as_ptr(b) as usize, b.byte_size()))
    }
    /// Drop a column and reindex later blocks without copying their Arrow buffers.
    pub fn remove_column(&mut self, index: usize) {
        let tail = self.blocks.split_off(&(index, 0));
        self.blocks.extend(
            tail.into_iter()
                .filter(|((c, _), _)| *c != index)
                .map(|((c, k), block)| ((c - 1, k), block)),
        );
    }
    pub fn patch(&mut self, mut patch: Patch) {
        for (key, (kind, changes)) in std::mem::take(&mut patch.0) {
            let mut cells = match self.blocks.get(&key) {
                Some(b) => (0..SIZE).map(|i| b.read(i)).collect::<Vec<_>>(),
                None => vec![Cell::default(); SIZE],
            };
            for (i, v) in changes {
                cells[i] = v
            }
            if cells.iter().all(|c| c.value.is_none()) {
                self.blocks.remove(&key);
            } else {
                self.blocks
                    .insert(key, Arc::new(Block::from_cells(kind, &cells)));
            }
        }
    }
}
#[derive(Default)]
pub struct Patch(BTreeMap<(usize, usize), (Field, Vec<(usize, Cell)>)>);
impl Patch {
    pub fn put(&mut self, r: usize, c: usize, kind: Field, cell: Cell) {
        self.0
            .entry((c, r / SIZE))
            .or_insert_with(|| (kind, Vec::new()))
            .1
            .push((r % SIZE, cell))
    }
}

#[test]
fn row_index_scales_and_validates() {
    let mut idx = RowIndex::new(16_777_216);
    assert_eq!(idx.runs.len(), 1);
    assert_eq!(idx.row_id(0).as_deref(), Some("r1"));
    assert_eq!(idx.row_id(16_777_215).as_deref(), Some("r16777216"));
    assert!(idx.validate(16_777_216).is_ok());
    idx.extend_to(16_777_220);
    assert_eq!(idx.runs.len(), 1);
    assert_eq!(idx.row_id(16_777_219).as_deref(), Some("r16777220"));
}

#[test]
#[ignore = "dense capacity benchmark"]
fn dense_capacity() {
    let mut s = Store::default();
    for c in 0..1024 {
        let mut patch = Patch::default();
        for r in 0..16384 {
            patch.put(
                r,
                c,
                Field::Number,
                Cell {
                    value: Some(Value::Number((c * 16384 + r) as f64)),
                    excluded: false,
                },
            );
        }
        s.patch(patch);
    }
    assert_eq!(s.blocks.len(), 32768);
    assert_eq!(s.get(16383, 1023).value, Some(Value::Number(16777215.)));
    let snap = s.clone();
    let mut patch = Patch::default();
    patch.put(0, 0, Field::Number, Cell::default());
    s.patch(patch);
    assert_eq!(snap.get(0, 0).value, Some(Value::Number(0.)));
    assert!(s.get(0, 0).value.is_none());
}

#[test]
fn row_ids_survive_inserting_and_removing_rows() {
    let ids = |x: &RowIndex| (0..x.len()).map(|r| x.id_number(r).unwrap()).collect::<Vec<_>>();
    let mut idx = RowIndex::new(5);
    idx.insert(2, 2);
    assert_eq!(ids(&idx), [1, 2, 6, 7, 3, 4, 5]);
    idx.remove(1, 2);
    assert_eq!(ids(&idx), [1, 7, 3, 4, 5]);
    idx.insert(5, 1);
    idx.insert(0, 1);
    assert_eq!(ids(&idx), [9, 1, 7, 3, 4, 5, 8]);
    assert!(idx.validate(7).is_ok());
}
