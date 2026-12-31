//! Arrow IPC stream encoding for table snapshots and decoding for large result tables.
use crate::protocol::{AttachmentDescriptor, AxisDescriptor, SeriesDescriptor};
use arrow_array::{
    Array, ArrayRef, BooleanArray, Date32Array, Float64Array, Int64Array, RecordBatch, StringArray,
};
use arrow_ipc::{reader::StreamReader, writer::StreamWriter};
use arrow_schema::{DataType, Field as ArrowField, Schema as ArrowSchema};
use document::{
    DataTable, Fallible, ResultTable, ResultTableColumn, TableColumnType, TableSchema, XScale,
};
use serde_json::{json, Value as Json};
use sha2::{Digest, Sha256};
use std::io::Cursor;
use std::sync::Arc;
use store::{RowIndex, Store, Value};

const BATCH_ROWS: usize = 16_384;

pub struct EncodedAttachment {
    pub descriptor: AttachmentDescriptor,
    pub ipc_bytes: Vec<u8>,
}

/// Encodes all active (non-completely-blank) rows of a `DataTable` snapshot as one complete
/// Arrow IPC stream matching the table schema and attachment role.
pub fn encode_table_attachment(
    attachment_id: &str,
    table: &DataTable,
    store: &Store,
    row_index: &RowIndex,
    max_bytes: usize,
) -> Fallible<EncodedAttachment> {
    let active_rows = store.populated_rows();
    let active_rows: Vec<usize> = active_rows
        .into_iter()
        .filter(|&r| r < table.row_count)
        .collect();
    let n_rows = active_rows.len();

    let (descriptor, arrow_schema) = build_schema_and_descriptor(attachment_id, table, n_rows)?;

    // Quick upper-bound check before allocating large builders
    let approx_row_bytes = arrow_schema.fields().len().saturating_mul(16).max(16);
    if n_rows.saturating_mul(approx_row_bytes) > max_bytes.saturating_mul(2) {
        return Err(format!(
            "Table snapshot exceeds compute memory budget ({max_bytes} bytes)."
        ));
    }

    let mut ipc_bytes = Vec::new();
    {
        let mut writer = StreamWriter::try_new(&mut ipc_bytes, &arrow_schema)
            .map_err(|e| format!("Arrow IPC init failed: {e}"))?;

        if n_rows == 0 {
            let empty_batch = build_batch(&arrow_schema, table, store, row_index, &[])?;
            writer
                .write(&empty_batch)
                .map_err(|e| format!("Arrow IPC write failed: {e}"))?;
        } else {
            for chunk in active_rows.chunks(BATCH_ROWS) {
                let batch = build_batch(&arrow_schema, table, store, row_index, chunk)?;
                writer
                    .write(&batch)
                    .map_err(|e| format!("Arrow IPC write failed: {e}"))?;
                if writer.get_ref().len() > max_bytes {
                    return Err(format!(
                        "Encoded Arrow snapshot exceeded memory budget ({max_bytes} bytes)."
                    ));
                }
            }
        }
        writer
            .finish()
            .map_err(|e| format!("Arrow IPC finish failed: {e}"))?;
    }

    if ipc_bytes.len() > max_bytes {
        return Err(format!(
            "Encoded Arrow snapshot exceeded memory budget ({max_bytes} bytes)."
        ));
    }

    Ok(EncodedAttachment {
        descriptor,
        ipc_bytes,
    })
}

fn build_schema_and_descriptor(
    attachment_id: &str,
    table: &DataTable,
    n_rows: usize,
) -> Fallible<(AttachmentDescriptor, Arc<ArrowSchema>)> {
    let mut fields = vec![ArrowField::new("rowId", DataType::Utf8, false)];
    let descriptor = match &table.schema {
        TableSchema::MultipleVariables { columns } => {
            for (i, column) in columns.iter().enumerate() {
                let kind = if column.role == document::VariableRole::Continuous {
                    DataType::Float64
                } else {
                    DataType::Utf8
                };
                fields.push(ArrowField::new(format!("v{i}"), kind, true));
                fields.push(ArrowField::new(
                    format!("excluded{i}"),
                    DataType::Boolean,
                    false,
                ));
            }
            AttachmentDescriptor {
                id: attachment_id.to_owned(),
                role: "variables.v1".into(),
                rows: n_rows,
                variables: Some(columns.clone()),
                columns: None,
                titles: None,
                x: None,
                row_factor: None,
                series: None,
                groups: None,
                table_id: None,
                table_title: None,
                tab_id: None,
            }
        }
        TableSchema::Column { columns } => {
            for (i, _) in columns.iter().enumerate() {
                fields.push(ArrowField::new(format!("v{i}"), DataType::Float64, true));
                fields.push(ArrowField::new(
                    format!("excluded{i}"),
                    DataType::Boolean,
                    false,
                ));
            }
            AttachmentDescriptor {
                id: attachment_id.to_owned(),
                role: "column.v1".into(),
                variables: None,
                rows: n_rows,
                columns: Some(columns.iter().map(|c| c.id.clone()).collect()),
                titles: Some(columns.iter().map(|c| c.title.clone()).collect()),
                x: None,
                row_factor: None,
                series: None,
                groups: None,
                table_id: None,
                table_title: None,
                tab_id: None,
            }
        }
        TableSchema::Xy { x, y } | TableSchema::Survival { x, y } => {
            let x_type = match x.scale {
                XScale::Date => DataType::Date32,
                XScale::Number | XScale::Elapsed => DataType::Float64,
            };
            fields.push(ArrowField::new("x", x_type, true));
            fields.push(ArrowField::new("xExcluded", DataType::Boolean, false));
            let mut series_desc = Vec::with_capacity(y.len());
            for (i, s) in y.iter().enumerate() {
                let reps = s.width();
                for j in 0..reps {
                    fields.push(ArrowField::new(
                        format!("y{i}_r{j}"),
                        DataType::Float64,
                        true,
                    ));
                    fields.push(ArrowField::new(
                        format!("y{i}_r{j}_excluded"),
                        DataType::Boolean,
                        false,
                    ));
                }
                series_desc.push(SeriesDescriptor {
                    id: s.id.clone(),
                    title: s.title.clone(),
                    replicates: reps,
                    layout: s.values.layout_code().map(str::to_owned),
                });
            }
            let scale = match x.scale {
                XScale::Number => "number",
                XScale::Date => "date",
                XScale::Elapsed => "elapsed",
            };
            AttachmentDescriptor {
                id: attachment_id.to_owned(),
                role: if matches!(table.schema, TableSchema::Survival { .. }) {
                    "survival.v1"
                } else {
                    "xy.v1"
                }
                .into(),
                variables: None,
                rows: n_rows,
                columns: None,
                titles: None,
                x: Some(AxisDescriptor {
                    id: x.id.clone(),
                    title: x.title.clone(),
                    scale: Some(scale.into()),
                }),
                row_factor: None,
                series: Some(series_desc),
                groups: None,
                table_id: None,
                table_title: None,
                tab_id: None,
            }
        }
        TableSchema::Grouped { row_factor, groups }
        | TableSchema::Contingency { row_factor, groups }
        | TableSchema::PartsOfWhole { row_factor, groups } => {
            fields.push(ArrowField::new("rowLabel", DataType::Utf8, true));
            let mut group_desc = Vec::with_capacity(groups.len());
            for (i, g) in groups.iter().enumerate() {
                let reps = g.width();
                for j in 0..reps {
                    fields.push(ArrowField::new(
                        format!("g{i}_r{j}"),
                        DataType::Float64,
                        true,
                    ));
                    fields.push(ArrowField::new(
                        format!("g{i}_r{j}_excluded"),
                        DataType::Boolean,
                        false,
                    ));
                }
                group_desc.push(SeriesDescriptor {
                    id: g.id.clone(),
                    title: g.title.clone(),
                    replicates: reps,
                    layout: g.values.layout_code().map(str::to_owned),
                });
            }
            AttachmentDescriptor {
                id: attachment_id.to_owned(),
                role: match table.schema {
                    TableSchema::Contingency { .. } => "contingency.v1",
                    TableSchema::PartsOfWhole { .. } => "partsOfWhole.v1",
                    _ => "grouped.v1",
                }
                .into(),
                variables: None,
                rows: n_rows,
                columns: None,
                titles: None,
                x: None,
                row_factor: Some(AxisDescriptor {
                    id: row_factor.id.clone(),
                    title: row_factor.title.clone(),
                    scale: None,
                }),
                series: None,
                groups: Some(group_desc),
                table_id: None,
                table_title: None,
                tab_id: None,
            }
        }
        TableSchema::Nested { groups } => {
            let mut group_desc = Vec::with_capacity(groups.len());
            for (i, g) in groups.iter().enumerate() {
                let subs = g.width();
                for j in 0..subs {
                    fields.push(ArrowField::new(
                        format!("g{i}_s{j}"),
                        DataType::Float64,
                        true,
                    ));
                    fields.push(ArrowField::new(
                        format!("g{i}_s{j}_excluded"),
                        DataType::Boolean,
                        false,
                    ));
                }
                group_desc.push(SeriesDescriptor {
                    id: g.id.clone(),
                    title: g.title.clone(),
                    replicates: subs,
                    layout: None,
                });
            }
            AttachmentDescriptor {
                id: attachment_id.to_owned(),
                role: "nested.v1".into(),
                variables: None,
                rows: n_rows,
                columns: None,
                titles: None,
                x: None,
                row_factor: None,
                series: None,
                groups: Some(group_desc),
                table_id: None,
                table_title: None,
                tab_id: None,
            }
        }
    };
    Ok((descriptor, Arc::new(ArrowSchema::new(fields))))
}

fn build_batch(
    arrow_schema: &Arc<ArrowSchema>,
    table: &DataTable,
    store: &Store,
    row_index: &RowIndex,
    rows: &[usize],
) -> Fallible<RecordBatch> {
    let mut arrays: Vec<ArrayRef> = Vec::with_capacity(arrow_schema.fields().len());

    let row_ids: Vec<String> = rows
        .iter()
        .map(|&r| {
            row_index
                .row_id(r)
                .ok_or_else(|| format!("Missing rowId for row {r}."))
        })
        .collect::<Fallible<_>>()?;
    arrays.push(Arc::new(StringArray::from(row_ids)));

    match &table.schema {
        TableSchema::MultipleVariables { columns } => {
            for (i, column) in columns.iter().enumerate() {
                if column.role == document::VariableRole::Continuous {
                    push_numeric_pair(&mut arrays, store, rows, i);
                } else {
                    let values: StringArray = rows
                        .iter()
                        .map(|&r| match store.get(r, i).value {
                            Some(Value::Text(s)) => Some(s),
                            _ => None,
                        })
                        .collect();
                    let excluded = BooleanArray::from_iter(
                        rows.iter().map(|&r| Some(store.get(r, i).excluded)),
                    );
                    arrays.push(Arc::new(values));
                    arrays.push(Arc::new(excluded));
                }
            }
        }
        TableSchema::Column { columns } => {
            for c in 0..columns.len() {
                push_numeric_pair(&mut arrays, store, rows, c);
            }
        }
        TableSchema::Xy { x, y } | TableSchema::Survival { x, y } => {
            match x.scale {
                XScale::Date => {
                    let vals: Date32Array = rows
                        .iter()
                        .map(|&r| match store.get(r, 0).value {
                            Some(Value::Date(d)) => Some(d),
                            _ => None,
                        })
                        .collect();
                    arrays.push(Arc::new(vals));
                }
                XScale::Number | XScale::Elapsed => {
                    let vals: Float64Array = rows
                        .iter()
                        .map(|&r| match store.get(r, 0).value {
                            Some(Value::Number(v)) => Some(v),
                            _ => None,
                        })
                        .collect();
                    arrays.push(Arc::new(vals));
                }
            }
            let x_excl: BooleanArray =
                BooleanArray::from_iter(rows.iter().map(|&r| Some(store.get(r, 0).excluded)));
            arrays.push(Arc::new(x_excl));

            let mut phys = 1usize;
            for s in y {
                for _ in 0..s.width() {
                    push_numeric_pair(&mut arrays, store, rows, phys);
                    phys += 1;
                }
            }
        }
        TableSchema::Grouped { groups, .. }
        | TableSchema::Contingency { groups, .. }
        | TableSchema::PartsOfWhole { groups, .. } => {
            let labels: StringArray = rows
                .iter()
                .map(|&r| match store.get(r, 0).value {
                    Some(Value::Text(s)) => Some(s),
                    _ => None,
                })
                .collect();
            arrays.push(Arc::new(labels));

            let mut phys = 1usize;
            for g in groups {
                for _ in 0..g.width() {
                    push_numeric_pair(&mut arrays, store, rows, phys);
                    phys += 1;
                }
            }
        }
        TableSchema::Nested { groups } => {
            let mut phys = 0usize;
            for g in groups {
                for _ in 0..g.width() {
                    push_numeric_pair(&mut arrays, store, rows, phys);
                    phys += 1;
                }
            }
        }
    }

    RecordBatch::try_new(arrow_schema.clone(), arrays)
        .map_err(|e| format!("Arrow batch build failed: {e}"))
}

fn push_numeric_pair(arrays: &mut Vec<ArrayRef>, store: &Store, rows: &[usize], col: usize) {
    let mut vals = Vec::with_capacity(rows.len());
    let mut excl = Vec::with_capacity(rows.len());
    for &r in rows {
        let cell = store.get(r, col);
        vals.push(match cell.value {
            Some(Value::Number(v)) => Some(v),
            _ => None,
        });
        excl.push(Some(cell.excluded));
    }
    arrays.push(Arc::new(Float64Array::from(vals)));
    arrays.push(Arc::new(BooleanArray::from_iter(excl)));
}

/// Decodes a `result_table.v1` Arrow IPC attachment returned by Python into a typed `ResultTable`,
/// verifying row count, finite floats, decoded memory bounds, and absence of trailing stream data.
pub fn decode_result_table_attachment(
    descriptor: &AttachmentDescriptor,
    ipc_bytes: &[u8],
    max_decoded_bytes: usize,
) -> Fallible<ResultTable> {
    if descriptor.role != "result_table.v1" {
        return Err(format!(
            "Unsupported response attachment role '{}'.",
            descriptor.role
        ));
    }
    let mut cursor = Cursor::new(ipc_bytes);
    let reader = StreamReader::try_new(&mut cursor, None)
        .map_err(|e| format!("Invalid Arrow IPC stream in response: {e}"))?;
    let schema = reader.schema();

    let mut columns = Vec::with_capacity(schema.fields().len());
    let titles = descriptor.titles.as_deref();
    for (idx, f) in schema.fields().iter().enumerate() {
        let kind = match f.data_type() {
            DataType::Utf8 | DataType::LargeUtf8 => TableColumnType::String,
            DataType::Float64 => TableColumnType::Float64,
            DataType::Int64 => TableColumnType::Int64,
            DataType::Boolean => TableColumnType::Boolean,
            other => {
                return Err(format!(
                    "Unsupported Arrow column type '{other}' in result table '{}'.",
                    descriptor.id
                ));
            }
        };
        let title = titles
            .and_then(|t| t.get(idx))
            .cloned()
            .unwrap_or_else(|| f.name().clone());
        columns.push(ResultTableColumn {
            key: f.name().clone(),
            title,
            kind,
        });
    }

    let mut rows: Vec<Vec<Json>> = Vec::with_capacity(descriptor.rows.min(1024));
    let mut decoded_bytes = 0usize;

    for batch_res in reader {
        let batch = batch_res.map_err(|e| format!("Arrow batch decode failed: {e}"))?;
        decoded_bytes = decoded_bytes.saturating_add(batch.get_array_memory_size());
        if decoded_bytes > max_decoded_bytes {
            return Err(format!(
                "Decoded Arrow result table exceeded memory budget ({max_decoded_bytes} bytes)."
            ));
        }
        for r in 0..batch.num_rows() {
            let mut row = Vec::with_capacity(batch.num_columns());
            for (c, col_spec) in columns.iter().enumerate() {
                let arr = batch.column(c);
                if arr.is_null(r) {
                    row.push(Json::Null);
                    continue;
                }
                match col_spec.kind {
                    TableColumnType::String => {
                        if let Some(a) = arr.as_any().downcast_ref::<StringArray>() {
                            row.push(Json::String(a.value(r).to_owned()));
                        } else if let Some(a) =
                            arr.as_any().downcast_ref::<arrow_array::LargeStringArray>()
                        {
                            row.push(Json::String(a.value(r).to_owned()));
                        } else {
                            return Err("Arrow string downcast mismatch.".into());
                        }
                    }
                    TableColumnType::Float64 => {
                        let a = arr
                            .as_any()
                            .downcast_ref::<Float64Array>()
                            .ok_or("Arrow Float64 downcast mismatch.")?;
                        let v = a.value(r);
                        if !v.is_finite() {
                            return Err(format!(
                                "Non-finite Float64 value in result attachment '{}'.",
                                descriptor.id
                            ));
                        }
                        row.push(json!(v));
                    }
                    TableColumnType::Int64 => {
                        let a = arr
                            .as_any()
                            .downcast_ref::<Int64Array>()
                            .ok_or("Arrow Int64 downcast mismatch.")?;
                        row.push(json!(a.value(r)));
                    }
                    TableColumnType::Boolean => {
                        let a = arr
                            .as_any()
                            .downcast_ref::<BooleanArray>()
                            .ok_or("Arrow Boolean downcast mismatch.")?;
                        row.push(Json::Bool(a.value(r)));
                    }
                }
            }
            rows.push(row);
        }
    }

    if (cursor.position() as usize) != ipc_bytes.len() {
        return Err("Trailing unparsed bytes after Arrow IPC stream end-of-stream marker.".into());
    }
    if rows.len() != descriptor.rows {
        return Err(format!(
            "Response attachment '{}' declared {} rows but contained {}.",
            descriptor.id,
            descriptor.rows,
            rows.len()
        ));
    }

    Ok(ResultTable {
        id: descriptor
            .table_id
            .clone()
            .unwrap_or_else(|| descriptor.id.clone()),
        title: descriptor
            .table_title
            .clone()
            .unwrap_or_else(|| descriptor.id.clone()),
        columns,
        rows,
    })
}

/// Computes a deterministic SHA-256 hex digest over operation, version, canonical options, and
/// encoded table inputs for reproducible provenance and cache invalidation.
pub fn compute_input_fingerprint(
    operation: &str,
    operation_version: u32,
    options: &Json,
    attachments: &[EncodedAttachment],
) -> String {
    let mut hasher = Sha256::new();
    hasher.update(operation.as_bytes());
    hasher.update(b"\0");
    hasher.update(operation_version.to_be_bytes());
    hasher.update(b"\0");
    hasher.update(canonical_json(options).as_bytes());
    for att in attachments {
        hasher.update(b"\0ATT\0");
        let desc_json = serde_json::to_value(&att.descriptor).unwrap_or(Json::Null);
        hasher.update(canonical_json(&desc_json).as_bytes());
        hasher.update(b"\0");
        hasher.update(&(att.ipc_bytes.len() as u64).to_be_bytes());
        hasher.update(&att.ipc_bytes);
    }
    let digest = hasher.finalize();
    let mut out = String::with_capacity(64);
    for b in digest {
        use std::fmt::Write;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

fn canonical_json(v: &Json) -> String {
    match v {
        Json::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut s = String::from("{");
            for (i, k) in keys.iter().enumerate() {
                if i > 0 {
                    s.push(',');
                }
                s.push_str(&serde_json::to_string(k).unwrap_or_default());
                s.push(':');
                s.push_str(&canonical_json(&map[*k]));
            }
            s.push('}');
            s
        }
        Json::Array(arr) => {
            let mut s = String::from("[");
            for (i, item) in arr.iter().enumerate() {
                if i > 0 {
                    s.push(',');
                }
                s.push_str(&canonical_json(item));
            }
            s.push(']');
            s
        }
        _ => serde_json::to_string(v).unwrap_or_default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use document::{NamedColumn, Series, ValueLayout, XColumn};
    use store::{Cell, Patch};

    #[test]
    fn encodes_column_v1_with_exclusions_and_nulls() {
        let table = DataTable {
            storage_id: "t1".into(),
            row_count: 10,
            schema: TableSchema::Column {
                columns: vec![
                    NamedColumn {
                        id: "control".into(),
                        title: "Control".into(),
                    },
                    NamedColumn {
                        id: "treated".into(),
                        title: "Treated".into(),
                    },
                ],
            },
            derivation: None,
        };
        let mut s = Store::default();
        let mut p = Patch::default();
        p.put(
            0,
            0,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(10.0)),
                excluded: false,
            },
        );
        p.put(
            0,
            1,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(15.0)),
                excluded: false,
            },
        );
        p.put(
            1,
            0,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(30.0)),
                excluded: true,
            },
        );
        p.put(
            1,
            1,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(17.0)),
                excluded: false,
            },
        );
        p.put(
            2,
            0,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(14.0)),
                excluded: false,
            },
        );
        s.patch(p);
        let row_idx = RowIndex::new(10);

        let enc = encode_table_attachment("a1", &table, &s, &row_idx, 1024 * 1024).unwrap();
        assert_eq!(enc.descriptor.role, "column.v1");
        assert_eq!(enc.descriptor.rows, 3);
        assert_eq!(
            enc.descriptor.columns.as_deref(),
            Some(&["control".to_string(), "treated".to_string()][..])
        );

        let mut reader = StreamReader::try_new(Cursor::new(&enc.ipc_bytes), None).unwrap();
        let batch = reader.next().unwrap().unwrap();
        assert_eq!(batch.num_rows(), 3);
        assert_eq!(batch.schema().field(0).name(), "rowId");
        assert_eq!(batch.schema().field(1).name(), "v0");
        assert_eq!(batch.schema().field(2).name(), "excluded0");
        assert_eq!(batch.schema().field(3).name(), "v1");
        assert_eq!(batch.schema().field(4).name(), "excluded1");

        let ex0 = batch
            .column(2)
            .as_any()
            .downcast_ref::<BooleanArray>()
            .unwrap();
        assert!(!ex0.value(0));
        assert!(ex0.value(1));
        let v1 = batch
            .column(3)
            .as_any()
            .downcast_ref::<Float64Array>()
            .unwrap();
        assert!(v1.is_null(2));
    }

    #[test]
    fn encodes_xy_and_grouped_and_decodes_result_table() {
        let xy = DataTable {
            storage_id: "xy1".into(),
            row_count: 5,
            schema: TableSchema::Xy {
                x: XColumn {
                    id: "x".into(),
                    title: "Dose".into(),
                    scale: XScale::Number,
                },
                y: vec![Series {
                    id: "y0".into(),
                    title: "Drug".into(),
                    values: ValueLayout::Replicates { count: 2 },
                }],
            },
            derivation: None,
        };
        let mut s = Store::default();
        let mut p = Patch::default();
        p.put(
            0,
            0,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(1.0)),
                excluded: false,
            },
        );
        p.put(
            0,
            1,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(10.0)),
                excluded: false,
            },
        );
        p.put(
            0,
            2,
            document::Field::Number,
            Cell {
                value: Some(Value::Number(12.0)),
                excluded: true,
            },
        );
        s.patch(p);
        let enc = encode_table_attachment("a1", &xy, &s, &RowIndex::new(5), 1024 * 1024).unwrap();
        assert_eq!(enc.descriptor.role, "xy.v1");
        assert_eq!(enc.descriptor.rows, 1);

        // Build a result_table.v1 IPC stream and decode it
        let schema = Arc::new(ArrowSchema::new(vec![
            ArrowField::new("label", DataType::Utf8, false),
            ArrowField::new("value", DataType::Float64, true),
        ]));
        let batch = RecordBatch::try_new(
            schema.clone(),
            vec![
                Arc::new(StringArray::from(vec!["a", "b"])),
                Arc::new(Float64Array::from(vec![Some(1.5), None])),
            ],
        )
        .unwrap();
        let mut bytes = Vec::new();
        {
            let mut w = StreamWriter::try_new(&mut bytes, &schema).unwrap();
            w.write(&batch).unwrap();
            w.finish().unwrap();
        }
        let desc = AttachmentDescriptor {
            id: "r1".into(),
            variables: None,
            role: "result_table.v1".into(),
            rows: 2,
            columns: None,
            titles: Some(vec!["Label".into(), "Value".into()]),
            x: None,
            row_factor: None,
            series: None,
            groups: None,
            table_id: Some("curve".into()),
            table_title: Some("Fitted curve".into()),
            tab_id: Some("curve".into()),
        };
        let rt = decode_result_table_attachment(&desc, &bytes, 1024 * 1024).unwrap();
        assert_eq!(rt.rows.len(), 2);
        assert_eq!(rt.rows[0], vec![json!("a"), json!(1.5)]);
        assert_eq!(rt.rows[1], vec![json!("b"), Json::Null]);

        // Trailing bytes must be rejected
        let mut bad_bytes = bytes.clone();
        bad_bytes.push(0x99);
        assert!(decode_result_table_attachment(&desc, &bad_bytes, 1024 * 1024).is_err());
    }
}
