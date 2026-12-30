//! Typed analysis definitions, result tabs, warnings, errors and reproducible provenance.
use crate::{operations::ResultTabSpec, Fallible};
use serde::{Deserialize, Serialize};
use serde_json::Value as Json;
use std::collections::BTreeMap;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisDefinition {
    pub id: String,
    pub operation: String,
    pub operation_version: u32,
    pub config_version: u64,
    #[serde(default)]
    pub options: Json,
    #[serde(default)]
    pub tabs: Vec<ResultTabSpec>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisWarning {
    pub code: String,
    pub message: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub column: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub field: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisError {
    pub code: i32,
    pub message: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub data: Option<Json>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub enum TableColumnType {
    String,
    Float64,
    Int64,
    Boolean,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ResultTableColumn {
    pub key: String,
    pub title: String,
    #[serde(rename = "type")]
    pub kind: TableColumnType,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ResultTable {
    pub id: String,
    pub title: String,
    pub columns: Vec<ResultTableColumn>,
    pub rows: Vec<Vec<Json>>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ResultTabData {
    pub id: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub scalars: BTreeMap<String, Json>,
    #[serde(default)]
    pub tables: Vec<ResultTable>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub attachment: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Provenance {
    pub operation: String,
    pub operation_version: u32,
    pub options: Json,
    pub input_fingerprint: String,
    pub worker_build_id: String,
    pub python_version: String,
    pub packages: BTreeMap<String, String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seed: Option<u64>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisCache {
    pub tabs: Vec<ResultTabData>,
    #[serde(default)]
    pub warnings: Vec<AnalysisWarning>,
    pub provenance: Provenance,
    pub input_versions: BTreeMap<String, String>,
    pub config_version: u64,
}

/// Validates that a JSON value contains no NaN/Infinity floats (which serde_json rejects on
/// parse, though f64 values constructed in memory could still be checked) and validates typed
/// result tabs before accepting worker output or persisted cache.
pub fn validate_json_finite(value: &Json) -> Fallible<()> {
    match value {
        Json::Number(n) => {
            if let Some(f) = n.as_f64() {
                if !f.is_finite() {
                    return Err("Non-finite number in JSON payload.".into());
                }
            }
            Ok(())
        }
        Json::Array(items) => {
            for item in items {
                validate_json_finite(item)?;
            }
            Ok(())
        }
        Json::Object(map) => {
            for val in map.values() {
                validate_json_finite(val)?;
            }
            Ok(())
        }
        _ => Ok(()),
    }
}

impl ResultTabData {
    /// Resolve a typed output path such as `["scalars", "control", "mean"]` exactly.
    pub fn resolve_output<'a>(&'a self, path: &[String]) -> Option<&'a Json> {
        if path.is_empty() {
            return None;
        }
        if path[0] != "scalars" || path.len() < 2 {
            return None;
        }
        let mut current = self.scalars.get(&path[1])?;
        for seg in &path[2..] {
            current = current.as_object()?.get(seg)?;
        }
        Some(current)
    }

    pub fn validate(&self) -> Fallible<()> {
        if self.id.trim().is_empty() {
            return Err("Result tab ID cannot be empty.".into());
        }
        for val in self.scalars.values() {
            validate_json_finite(val)?;
        }
        for table in &self.tables {
            if table.id.trim().is_empty() {
                return Err("Result table ID cannot be empty.".into());
            }
            let width = table.columns.len();
            for row in &table.rows {
                if row.len() != width {
                    return Err(format!(
                        "Result table '{}' row width {} does not match {} columns.",
                        table.id,
                        row.len(),
                        width
                    ));
                }
                for (val, col) in row.iter().zip(&table.columns) {
                    if val.is_null() {
                        continue;
                    }
                    match col.kind {
                        TableColumnType::String if val.is_string() => {}
                        TableColumnType::Float64 if val.is_number() => {
                            validate_json_finite(val)?;
                        }
                        TableColumnType::Int64 if val.is_i64() || val.is_u64() => {}
                        TableColumnType::Boolean if val.is_boolean() => {}
                        _ => {
                            return Err(format!(
                                "Result table '{}' column '{}' type mismatch.",
                                table.id, col.key
                            ));
                        }
                    }
                }
            }
        }
        Ok(())
    }
}
