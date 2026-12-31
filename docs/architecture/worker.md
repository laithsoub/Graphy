# Rust ↔ Python worker protocol

[Graphy](../../README.md) / [Data contract](model.md) / Worker protocol v1

Use a persistent Python 3.12 child process with private binary stdin and stdout. Rust owns process lifetime, snapshots and publication. Python owns the mapping from validated scientific inputs to result tabs. No listening socket, network service, system Python installation or project file access is required.

## Wire format v1

Use [JSON-RPC 2.0](https://www.jsonrpc.org/specification) for control messages and [Arrow IPC streams](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format) for bulk tables. The following framing is specific to Graphy.

| Offset | Size | Meaning |
| --- | --- | --- |
| 0 | 1 byte | ASCII `J` for JSON, `B` for binary data, `E` for end of an attachment |
| 1 | 4 bytes | Unsigned big-endian payload length in bytes, excluding this header |
| 5 | Declared length | One UTF-8 JSON object, one chunk of Arrow bytes or an empty end marker |

- Negotiate protocol version before sending tables. Allow 1 to 8,388,608 bytes for J and B, exactly zero for E. Read exactly the declared length even when pipe reads split a header or combine frames. Bound total transfer size and decoded arrays against the job's memory budget before accepting them.
- Use one active analysis per worker and one ordered writer per direction. A J object declaring `attachments` is followed by one or more B frames and one E for each listed attachment in order. Each attachment contains one complete Arrow IPC stream, including its own end-of-stream marker. Chunk boundaries are independent of record batches. An absent or empty attachment list means no binary frames. Never interleave messages within an attachment sequence.
- Use JSON objects only, no batches. Requests carry unique string IDs. Notifications omit the ID and receive no reply. A response echoes the request ID and contains exactly one of `result` and `error`. No NaN or Infinity in JSON. Reserve stdout for frames. Drain stderr independently and redact data values and paths from diagnostic logs.
- Reject an unknown frame type, bad length, unexpected attachment, trailing stream data or truncated frame. Discard the incomplete job and restart the worker because stream alignment is uncertain. Validate declared roles, column types, dimensions, row IDs and masks before computation or publication.

## Lifecycle

| Method | Direction | Semantics |
| --- | --- | --- |
| `worker.hello` | Rust → Python request | Offer supported protocol versions. Return selected version, build ID, Python version, package versions and operation versions. Reject incompatible workers before dispatch. |
| `analysis.run` | Rust → Python request | Submit a frozen job with a versioned operation, resolved parameters, inputs and attachments. One terminal response per request while the connection survives. |
| `analysis.progress` | Python → Rust notification | Optional job ID and fraction from 0 to 1. Discard events for obsolete jobs. |
| `analysis.cancel` | Rust → Python notification | Set the cancellation flag for the given job ID. Ignore unknown or finished IDs. |
| `worker.shutdown` | Rust → Python request | After draining or cancelling active work, acknowledge and exit. |

Keep a control reader responsive during computation. Use bounded queues, asynchronous pipe handling and a separate compute task. On invalidation, mark the job obsolete immediately. If its attachment is still being written, finish the transfer before sending cancellation or terminate the process on timeout. A blocked native solver may never poll for cancellation. After the configured grace period, terminate and reap that worker, then start a fresh handshake. Retry a crashed current job at most once with a new request ID. Never retry invalid data or silently change an algorithm.

## Example request

The [worked example](review.md) uses three rows and two columns. Here the control frame is followed by one Arrow attachment. IDs are illustrative. The request ID doubles as the job ID.

```json
{
  "jsonrpc": "2.0",
  "id": "job-31",
  "method": "analysis.run",
  "params": {
    "session": "window-7",
    "node": "stats",
    "generation": "9",
    "operation": "column.describe",
    "operationVersion": 1,
    "options": { "statistics": ["n", "mean"], "missing": "perColumn" },
    "inputs": [
      { "slot": "sample", "source": "measurements", "version": "18", "attachment": "a1" }
    ],
    "attachments": [
      { "id": "a1", "role": "column.v1", "rows": 3, "columns": ["control", "treated"] }
    ]
  }
}
```

For `column.v1`, send non-null UTF-8 `rowId` followed by a nullable Float64 `v0` and non-null Boolean `excluded0` for the first logical column, then `v1` and `excluded1`, and so on in descriptor order. Generate field names by ordinal to avoid collisions with user labels. Null and excluded remain distinguishable. Use the same row IDs for paired analyses. Define separate versioned descriptors for XY, Grouped and result tables before enabling those operations.

## Example response

```json
{
  "jsonrpc": "2.0",
  "id": "job-31",
  "result": {
    "session": "window-7",
    "node": "stats",
    "generation": "9",
    "tabs": [
      {
        "id": "summary",
        "scalars": {
          "control": { "n": 2, "mean": 12 },
          "treated": { "n": 2, "mean": 16 }
        }
      }
    ],
    "warnings": [],
    "attachments": []
  }
}
```

Large tabs use a typed attachment descriptor and a tab-level attachment ID instead of rows in JSON. For undefined scalar outputs return null with a reason in warnings. Distinguish an undefined statistic from a failed job. Resolve hooks using stable tab and scalar keys.

Rust records the job's session, generation, input versions, configuration version and negotiated worker build before sending it. Check the returned identity against that record and compare the record with current state after decoding all attachments. Publish all tabs in a single transaction only if still current. Persist operation, versions, options, input fingerprint and any stochastic seed alongside cached output. A mismatched cache must be recomputed.

## Failure example

```json
{
  "jsonrpc": "2.0",
  "id": "job-32",
  "error": {
    "code": -32011,
    "message": "No included observations remain in Control.",
    "data": { "slot": "sample", "column": "control", "reason": "emptySample" }
  }
}
```

Use standard JSON-RPC errors for malformed requests, unknown methods and invalid parameters. Reserve application codes −32010 for unsupported operation versions, −32011 for invalid scientific inputs, −32012 for numerical failure, −32013 for cancellation and −32014 for resource limits. A crash or broken pipe is a local supervisor failure. Show actionable errors on the affected analysis and block dependent exports.

## Phase 4 operations in 0.4.0

All three operations take a single `sample` input and an empty options object. The first field is a non-null UTF-8 `rowId`. Each value column has a non-null Boolean exclusion mask. Use the descriptor IDs for scalar paths even when a user renames a header.

| Operation version 1 | Arrow input role | Result tabs and example paths |
| --- | --- | --- |
| `contingency.independence` | `contingency.v1` | `summary` and `cells`. Pearson P is at `scalars.pValue`. Only 2 × 2 tables have `scalars.fisherP` and ratio estimates. |
| `survival.kaplan_meier` | `survival.v1` | `summary` and `curve`. For group ID `c0`, `scalars.c0.median` is null if survival never reaches 0.5. When estimable, `scalars.logRank.pValue` and `scalars.breslow.pValue` compare the included groups. |
| `partsOfWhole.shares` | `partsOfWhole.v1` | `summary` with `scalars.total`, `scalars.parts` and `scalars.omitted`. Omitted counts refer to populated rows in the snapshot. |

The two labeled layouts reuse the Grouped field order with exactly one value per group. After `rowId` come `rowLabel` and the pairs `g{i}_r0`, `g{i}_r0_excluded`. Excluded or missing counts invalidate the contingency matrix. Both row and column margins must be positive. Empty and excluded amounts are omitted from shares. A zero total is invalid.

Survival uses `x` (Float64 elapsed time), `xExcluded` and the pairs `y{i}_r0`, `y{i}_r0_excluded`. Excluding X removes the entire time row from every sample. Missing status cells are absent observations. Each present, included status needs a time. Observations censored at an event time remain in that time's risk set. The life table reports survival after the events at each time.

The [reference tests](../../sidecar/python/tests/test_phase4.py) cover published examples, blank and excluded cells, zero denominators, ties, singular comparisons and long result attachments. The [live transport test](../../crates/compute/tests/worker_roundtrip.rs) verifies all three roles, atomic paste failure, cache restoration and invalidation on edit.

## Multiple Variables in 0.4.1

The `variables.v1` attachment uses a `variables` descriptor array in physical order. Each item has `id`, `title` and `role`. After `rowId`, each variable contributes a nullable `v{i}` field and a required Boolean `excluded{i}` mask. Values are Float64 for continuous variables and UTF-8 for labels and categories. Options identify variables by stable ID.

The three version 1 operations share a complete-case mask across selected variables. Rows with an excluded selected cell count as excluded before the remaining incomplete rows count as missing. Labels and unselected variables do not affect inclusion. The first label appears alongside the stable row ID in scores and residuals. Require at least three included cases and reject constant inputs. The worker limits selection to 128 variables and three million selected input cells. Expanded regression designs are limited to 128 terms and two million cells.

| Operation | Options | Outputs |
| --- | --- | --- |
| `variables.correlation` | `columns` and `method` of `pearson` or `spearman` | `matrix` and `pValues`. Both expose lower triangle values at `scalars.pairs.<later ID>.<earlier ID>`. Tests are two-sided and unadjusted. Spearman P values are asymptotic. |
| `variables.pca` | `columns` and Boolean `standardize` (default true) | `variance`, `loadings` and `scores`. Centered singular value decomposition with optional division by sample SD. Loadings are unit eigenvectors. The largest absolute weight per component is oriented positive. Biplot arrows use a common displayed multiplier. |
| `variables.linear` | Continuous `response` and distinct predictor IDs in `columns` | `model`, `coefficients` and `residuals`. Ordinary least squares includes the intercept. The first sorted level of each category is the reference. Singular designs and models without residual degrees of freedom are rejected. |

[Reference tests](../../sidecar/python/tests/test_variables.py) cover NIST Longley, SciPy correlation examples, Smith PCA, missingness and categorical encoding. The [live case workflow](../../crates/compute/tests/worker_roundtrip.rs) exercises Arrow, cache restore, graph bindings and selective exclusion.

## Phase 7 analysis extensions

The [Phase 7 methods](phase7.md) register 20 additional version 1 operations on existing Column, XY, Grouped, Multiple Variables, Contingency and Survival attachments. No new frame, project version or input role is needed. The Phase 7 worker reported build ID `graphy-worker-0.7.0`. Keep operation keys and result tab IDs synchronized in `crates/document/src/operations.rs`, `apps/desktop/src/model.ts` and `sidecar/python/src/graphy_worker/stats/__init__.py`. The native bundle handshake checks the new operations. The live integration test checks the tab IDs and reopens every new analysis from a saved project.

## Scientific acceptance

Each operation must declare compatible schemas, parameter types, missing-data policy, output paths and a deterministic version. Resolve constants in Rust before dispatch. Custom equations require a restricted expression grammar with bounded complexity and an allowlist of functions. Never execute arbitrary project text as Python.

For each algorithm, require pytest fixtures with the reference source, exact inputs, options, expected outputs and per-field tolerances. Compare unrounded values to at least four significant figures where the reference supports it. Define absolute tolerances near zero, check counts and labels exactly, and cover exclusions, ties, singular fits and nonconvergence where applicable. Independently validate the transport with a Rust-to-Python round trip on Windows x64.

## Phase 8 equation catalog

Worker `graphy-worker-0.7.1` extends the existing version 1 nonlinear regression and shared-parameter comparison operations. The [catalog and reference workflow](phase8.md) document stable IDs, parameter names, constraints and the four result tabs. Keep `stats/equations.json` in the packaged worker. The frontend imports the same file at build time. To regenerate the reference example, set `GRAPHY_TEST_EXPORT_DIR` to an existing temporary directory and run `cargo test --locked -p compute phase8_misra_fit_reopens_with_linked_curve`. The desktop test uses the generated `phase8.graphy` when this variable is set and falls back to the checked-in example otherwise.
