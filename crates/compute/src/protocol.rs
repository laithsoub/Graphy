//! JSON-RPC 2.0 control messages and descriptors for Graphy worker protocol v1.
use document::{validate_json_finite, AnalysisError, AnalysisWarning, ResultTabData};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value as Json};
use std::collections::BTreeMap;

pub const PROTOCOL_VERSION_1: u32 = 1;

// Application-reserved JSON-RPC error codes (docs/architecture/worker.md)
pub const ERR_UNSUPPORTED_OPERATION: i32 = -32010;
pub const ERR_INVALID_INPUTS: i32 = -32011;
pub const ERR_NUMERICAL_FAILURE: i32 = -32012;
pub const ERR_CANCELLED: i32 = -32013;
pub const ERR_RESOURCE_LIMIT: i32 = -32014;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct WorkerHelloParams {
    pub protocol_versions: Vec<u32>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct WorkerHelloResult {
    pub protocol_version: u32,
    pub build_id: String,
    pub python_version: String,
    #[serde(default)]
    pub packages: BTreeMap<String, String>,
    #[serde(default)]
    pub operations: BTreeMap<String, u32>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisInputRef {
    pub slot: String,
    pub source: String,
    pub version: String,
    pub attachment: String,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct SeriesDescriptor {
    pub id: String,
    pub title: String,
    pub replicates: usize,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub layout: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AxisDescriptor {
    pub id: String,
    pub title: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scale: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AttachmentDescriptor {
    pub id: String,
    pub role: String,
    pub rows: usize,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub columns: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub variables: Option<Vec<document::Variable>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub titles: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub x: Option<AxisDescriptor>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub row_factor: Option<AxisDescriptor>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub series: Option<Vec<SeriesDescriptor>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub groups: Option<Vec<SeriesDescriptor>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub table_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub table_title: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tab_id: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisRunParams {
    pub session: String,
    pub node: String,
    pub generation: String,
    pub operation: String,
    pub operation_version: u32,
    pub options: Json,
    pub inputs: Vec<AnalysisInputRef>,
    #[serde(default)]
    pub attachments: Vec<AttachmentDescriptor>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisRunResult {
    pub session: String,
    pub node: String,
    pub generation: String,
    pub tabs: Vec<ResultTabData>,
    #[serde(default)]
    pub warnings: Vec<AnalysisWarning>,
    #[serde(default)]
    pub attachments: Vec<AttachmentDescriptor>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seed: Option<u64>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisProgressParams {
    pub job_id: String,
    pub fraction: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AnalysisCancelParams {
    pub job_id: String,
}

#[derive(Debug, PartialEq)]
pub enum IncomingControl {
    Response {
        id: String,
        result: Json,
        attachments: Vec<AttachmentDescriptor>,
    },
    Error {
        id: String,
        error: AnalysisError,
    },
    Progress(AnalysisProgressParams),
}

pub fn encode_request(id: &str, method: &str, params: Json) -> Result<Vec<u8>, String> {
    validate_json_finite(&params)?;
    let msg = json!({
        "jsonrpc": "2.0",
        "id": id,
        "method": method,
        "params": params,
    });
    serde_json::to_vec(&msg).map_err(|e| e.to_string())
}

pub fn encode_notification(method: &str, params: Json) -> Result<Vec<u8>, String> {
    validate_json_finite(&params)?;
    let msg = json!({
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
    });
    serde_json::to_vec(&msg).map_err(|e| e.to_string())
}

/// Parses and strictly validates one incoming JSON-RPC 2.0 frame from Python.
/// Rejects non-objects (batches), non-2.0 messages, responses having both/neither result & error,
/// non-string IDs, and out-of-range progress values.
pub fn decode_incoming(bytes: &[u8]) -> Result<IncomingControl, String> {
    let val: Json = serde_json::from_slice(bytes)
        .map_err(|e| format!("Invalid JSON from worker: {e}"))?;
    validate_json_finite(&val)?;
    let obj = val
        .as_object()
        .ok_or("Worker JSON-RPC frame must be a single JSON object (no batches).")?;
    if obj.get("jsonrpc").and_then(Json::as_str) != Some("2.0") {
        return Err("Worker message missing jsonrpc: '2.0'.".into());
    }

    // Notification (has method, omits id)
    if let Some(method) = obj.get("method") {
        if obj.contains_key("id") {
            return Err("Worker notifications must omit 'id'.".into());
        }
        let method = method
            .as_str()
            .ok_or("Worker notification 'method' must be a string.")?;
        match method {
            "analysis.progress" => {
                let params: AnalysisProgressParams = serde_json::from_value(
                    obj.get("params")
                        .cloned()
                        .ok_or("Missing progress params.")?,
                )
                .map_err(|e| format!("Invalid analysis.progress params: {e}"))?;
                if params.job_id.is_empty()
                    || !params.fraction.is_finite()
                    || !(0.0..=1.0).contains(&params.fraction)
                {
                    return Err("Invalid progress jobId or fraction outside [0, 1].".into());
                }
                return Ok(IncomingControl::Progress(params));
            }
            other => {
                return Err(format!("Unsupported worker notification '{other}'."));
            }
        }
    }

    // Response (must echo string id and have exactly one of result / error)
    let id = obj
        .get("id")
        .and_then(Json::as_str)
        .filter(|s| !s.is_empty())
        .ok_or("Worker response missing non-empty string 'id'.")?
        .to_owned();
    let has_result = obj.contains_key("result");
    let has_error = obj.contains_key("error");
    match (has_result, has_error) {
        (true, false) => {
            let result = obj["result"].clone();
            let attachments = match result.get("attachments") {
                Some(v) if !v.is_null() => serde_json::from_value::<Vec<AttachmentDescriptor>>(
                    v.clone(),
                )
                .map_err(|e| format!("Invalid response attachments descriptor: {e}"))?,
                _ => Vec::new(),
            };
            Ok(IncomingControl::Response {
                id,
                result,
                attachments,
            })
        }
        (false, true) => {
            let error: AnalysisError = serde_json::from_value(obj["error"].clone())
                .map_err(|e| format!("Invalid JSON-RPC error object: {e}"))?;
            Ok(IncomingControl::Error { id, error })
        }
        _ => Err("Worker response must contain exactly one of 'result' and 'error'.".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn worker_contract_fixtures_validate() {
        let raw = include_str!("../../../contracts/fixtures/worker_messages.json");
        let fixtures: Json = serde_json::from_str(raw).unwrap();

        let hello: WorkerHelloParams =
            serde_json::from_value(fixtures["helloRequest"]["params"].clone()).unwrap();
        assert_eq!(hello.protocol_versions, vec![1]);

        let run_params: AnalysisRunParams =
            serde_json::from_value(fixtures["analysisRunRequest"]["params"].clone()).unwrap();
        assert_eq!(run_params.operation, "column.describe");
        assert_eq!(run_params.attachments[0].role, "column.v1");

        let resp_bytes = serde_json::to_vec(&fixtures["analysisRunResponse"]).unwrap();
        let decoded = decode_incoming(&resp_bytes).unwrap();
        match decoded {
            IncomingControl::Response {
                id,
                result,
                attachments,
            } => {
                assert_eq!(id, "job-31");
                assert!(attachments.is_empty());
                let parsed: AnalysisRunResult = serde_json::from_value(result).unwrap();
                assert_eq!(parsed.node, "stats");
                assert_eq!(parsed.tabs[0].id, "summary");
                assert_eq!(
                    parsed.tabs[0].resolve_output(&[
                        "scalars".into(),
                        "control".into(),
                        "mean".into()
                    ]),
                    Some(&json!(12))
                );
            }
            _ => panic!("expected response"),
        }

        let err_bytes = serde_json::to_vec(&fixtures["analysisErrorResponse"]).unwrap();
        match decode_incoming(&err_bytes).unwrap() {
            IncomingControl::Error { id, error } => {
                assert_eq!(id, "job-32");
                assert_eq!(error.code, ERR_INVALID_INPUTS);
            }
            _ => panic!("expected error"),
        }
    }

    #[test]
    fn rejects_batches_and_ambiguous_responses() {
        assert!(decode_incoming(b"[]").is_err());
        assert!(decode_incoming(
            br#"{"jsonrpc":"2.0","id":"1","result":{},"error":{"code":-1,"message":"bad"}}"#
        )
        .is_err());
        assert!(decode_incoming(br#"{"jsonrpc":"2.0","id":"1"}"#).is_err());
    }
}
