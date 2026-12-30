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
            Field::Number => Values::Numbers(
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
            Field::Label => Values::Text(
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
