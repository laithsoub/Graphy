//! Rust ↔ Python worker transport, Arrow IPC snapshot serialization and process supervision.
pub mod arrow_io;
pub mod frame;
pub mod protocol;
pub mod supervisor;

pub use arrow_io::{
    compute_input_fingerprint, decode_result_table_attachment, encode_table_attachment,
    EncodedAttachment,
};
pub use frame::{Frame, FrameError, DEFAULT_MEMORY_BUDGET, MAX_FRAME_LEN};
pub use protocol::{
    AnalysisCancelParams, AnalysisInputRef, AnalysisProgressParams, AnalysisRunParams,
    AnalysisRunResult, AttachmentDescriptor, WorkerHelloResult, ERR_CANCELLED,
    ERR_INVALID_INPUTS, ERR_NUMERICAL_FAILURE, ERR_RESOURCE_LIMIT, ERR_UNSUPPORTED_OPERATION,
    PROTOCOL_VERSION_1,
};
pub use supervisor::{
    redact_diagnostic_line, CancelToken, ComputeError, JobOutput, JobRequest, WorkerConfig,
    WorkerSupervisor,
};

/// Serializes all immutable table snapshots in an `engine::DispatchedJob` into Arrow IPC streams
/// and computes the deterministic SHA-256 input fingerprint. Call this AFTER releasing the
/// session lock so encoding never blocks UI interactions.
pub fn prepare_job_request(
    job: &engine::DispatchedJob,
    memory_budget: usize,
) -> Result<JobRequest, ComputeError> {
    let mut attachments = Vec::with_capacity(job.inputs.len());
    let mut input_refs = Vec::with_capacity(job.inputs.len());
    let mut remaining = memory_budget;

    for (idx, inp) in job.inputs.iter().enumerate() {
        let att_id = format!("a{}", idx + 1);
        let encoded =
            encode_table_attachment(&att_id, &inp.table, &inp.store, &inp.row_index, remaining)
                .map_err(|msg| {
                    ComputeError::Application(document::AnalysisError {
                        code: ERR_RESOURCE_LIMIT,
                        message: msg,
                        data: Some(serde_json::json!({ "slot": inp.slot, "reason": "memoryBudget" })),
                    })
                })?;
        remaining = remaining.saturating_sub(encoded.ipc_bytes.len());
        input_refs.push(AnalysisInputRef {
            slot: inp.slot.clone(),
            source: inp.source_id.clone(),
            version: inp.source_version.clone(),
            attachment: att_id,
        });
        attachments.push(encoded);
    }

    let fingerprint = compute_input_fingerprint(
        &job.definition.operation,
        job.definition.operation_version,
        &job.definition.options,
        &attachments,
    );

    Ok(JobRequest {
        session: job.receipt.session_token.clone(),
        node: job.receipt.node_id.clone(),
        generation: job.receipt.generation,
        operation: job.definition.operation.clone(),
        operation_version: job.definition.operation_version,
        options: job.definition.options.clone(),
        inputs: input_refs,
        attachments,
        input_fingerprint: fingerprint,
    })
}
