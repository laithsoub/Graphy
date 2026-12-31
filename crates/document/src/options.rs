//! Analysis settings shared with the worker and the dialog through `options.json`.
//!
//! The worker refuses to compute with a missing or invalid setting. Projects saved before a
//! setting existed get the value they implicitly used, written out when the file is opened.
use crate::{TableSchema, VariableRole};
use serde_json::{json, Map, Value as Json};
use std::sync::OnceLock;

const SPEC: &str =
    include_str!("../../../sidecar/python/src/graphy_worker/stats/options.json");

fn fields(operation: &str) -> &'static [Json] {
    static PARSED: OnceLock<Json> = OnceLock::new();
    PARSED
        .get_or_init(|| serde_json::from_str(SPEC).expect("options.json is valid"))
        .get(operation)
        .and_then(Json::as_array)
        .map_or(&[], Vec::as_slice)
}

fn applies(when: Option<&Json>, options: &Map<String, Json>) -> bool {
    let Some(when) = when.and_then(Json::as_object) else {
        return true;
    };
    let listed = |key: &str, values: &Json| {
        options.get(key).is_some_and(|v| {
            values.as_array().is_some_and(|allowed| allowed.contains(v))
        })
    };
    when.iter().all(|(key, values)| match (key.as_str(), values) {
        ("not", Json::Object(not)) => !not.iter().any(|(k, v)| listed(k, v)),
        _ => listed(key, values),
    })
}

/// Column choices older versions made on their own when a project did not name any.
fn from_table(field: &Json, schema: &TableSchema) -> Option<Json> {
    let columns: Vec<&str> = match schema {
        TableSchema::Column { columns } => columns.iter().map(|c| c.id.as_str()).collect(),
        TableSchema::Grouped { groups, .. } | TableSchema::Nested { groups } => {
            groups.iter().map(|g| g.id.as_str()).collect()
        }
        TableSchema::Xy { y, .. } => y.iter().map(|g| g.id.as_str()).collect(),
        _ => vec![],
    };
    match field["type"].as_str()? {
        "column" => columns.first().map(|c| json!(c)),
        "columns" if columns.len() >= 2 => Some(json!(columns[..2])),
        "columnIndex" => Some(json!(usize::from(field["key"] == "patientColumn"))),
        "row" => Some(json!(1)),
        "equation" => Some(json!("fourPL")),
        "variables" => match schema {
            TableSchema::MultipleVariables { columns } if field["role"] == "continuous" => Some(json!(columns
                .iter()
                .filter(|v| v.role == VariableRole::Continuous)
                .map(|v| &v.id)
                .collect::<Vec<_>>())),
            _ => None,
        },
        _ => None,
    }
}

/// Writes out every setting that applies and has a known value but is absent.
/// With a table, columns are filled the way earlier versions chose them.
pub fn complete_options(operation: &str, options: &mut Json, table: Option<&TableSchema>) {
    if options.is_null() {
        *options = json!({});
    }
    let Some(options) = options.as_object_mut() else {
        return;
    };
    for field in fields(operation) {
        let Some(key) = field["key"].as_str() else {
            continue;
        };
        if options.get(key).is_some_and(|v| !v.is_null())
            || field["optional"] == true
            || !applies(field.get("when"), options)
        {
            continue;
        }
        let mut value = match table {
            Some(_) => field.get("legacy").or(field.get("default")).cloned(),
            None => field.get("default").cloned(),
        };
        if let Some(choices) = field["choices"].as_array() {
            let mut open = choices.iter().filter(|c| applies(c.get("when"), options));
            let fits = open.clone().any(|c| Some(&c["value"]) == value.as_ref());
            if !fits {
                value = open.next().map(|c| c["value"].clone());
            }
        }
        if let Some(value) = value.or_else(|| from_table(field, table?)) {
            options.insert(key.to_owned(), value);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{NamedColumn, OPERATIONS};

    #[test]
    fn every_operation_declares_its_settings() {
        let spec: Json = serde_json::from_str(SPEC).unwrap();
        let spec = spec.as_object().unwrap();
        assert_eq!(spec.len(), OPERATIONS.len());
        for op in OPERATIONS {
            let fields = spec[op.id].as_array().unwrap();
            for field in fields {
                for part in ["key", "label", "type"] {
                    assert!(field[part].is_string(), "{} {part}", op.id);
                }
                assert_eq!(field["type"] == "choice", field["choices"].is_array());
            }
        }
    }

    #[test]
    fn older_projects_gain_the_values_they_implied() {
        let column = |id: &str| NamedColumn {
            id: id.into(),
            title: id.into(),
        };
        let table = TableSchema::Column {
            columns: vec![column("a"), column("b"), column("c")],
        };
        let mut options = json!({"model": "ordinary", "multipleComparisons": "dunnett"});
        complete_options("column.one_way_anova", &mut options, Some(&table));
        assert_eq!(options["comparisons"], "control");
        assert_eq!(options["controlColumn"], "a");
        assert_eq!(options["confidenceLevel"], 0.95);
        assert!(options.get("assumeSphericity").is_none(), "only settings that apply");
        // Curve fits made before 0.8.1 used symmetric intervals. New ones do not.
        for (from, intervals) in [(Some(&table), "symmetric"), (None, "profile")] {
            let mut options = json!({"model": "fourPL"});
            complete_options("xy.nonlinear_regression", &mut options, from);
            assert_eq!(options["intervals"], intervals);
        }
        let mut options = json!({"model": "fourPL", "objective": "robust"});
        complete_options("xy.nonlinear_regression", &mut options, None);
        assert!(options.get("intervals").is_none(), "robust fits have none");
        let mut options = json!({"testType": "welch"});
        complete_options("column.ttest", &mut options, Some(&table));
        assert_eq!(options["columns"], json!(["a", "b"]));
        let mut options = json!({"testType": "oneSample"});
        complete_options("column.ttest", &mut options, None);
        assert!(options.get("hypotheticalMean").is_none(), "never invent a value to test");
    }
}
