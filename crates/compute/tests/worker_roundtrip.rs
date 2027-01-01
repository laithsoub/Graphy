//! End-to-end Rust ↔ Python worker transport, Arrow IPC, cancellation, timeout and crash-retry tests.
use compute::{
    compute_input_fingerprint, encode_table_attachment, AnalysisInputRef, CancelToken,
    ComputeError, JobRequest, WorkerConfig, WorkerSupervisor, ERR_INVALID_INPUTS,
    ERR_UNSUPPORTED_OPERATION,
};
use document::{DataTable, Field, NamedColumn, TableSchema};
use serde_json::json;
use std::path::PathBuf;
use std::time::Duration;
use store::{Cell, Patch, RowIndex, Store, Value};

/// The worker refuses incomplete settings, so tests send the same complete set the dialog does.
trait RunAnalysis {
    fn run_analysis(&mut self, command: serde_json::Value) -> Result<serde_json::Value, String>;
}
impl RunAnalysis for engine::Session {
    fn run_analysis(&mut self, mut command: serde_json::Value) -> Result<serde_json::Value, String> {
        let state = self.dispatch(json!({"op":"state"}))?;
        let nodes = state["document"]["nodes"].as_array().unwrap();
        let node = nodes.iter().find(|n| n["id"] == command["source"]).unwrap();
        let schema: TableSchema =
            serde_json::from_value(node["payload"]["table"]["schema"].clone()).unwrap();
        let operation = command["operation"].as_str().unwrap().to_owned();
        document::complete_options(&operation, &mut command["options"], Some(&schema));
        self.dispatch(command)
    }
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .to_path_buf()
}

fn discover_worker() -> WorkerConfig {
    WorkerConfig::discover(None, Some(&repo_root())).expect("Python 3.12 worker venv must exist")
}

fn review_example_table() -> (DataTable, Store, RowIndex) {
    let table = DataTable {
        storage_id: "measurements".into(),
        row_count: 3,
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
    let mut store = Store::default();
    let mut patch = Patch::default();
    // r1: Control=10, Treated=15
    patch.put(
        0,
        0,
        Field::Number,
        Cell {
            value: Some(Value::Number(10.0)),
            excluded: false,
        },
    );
    patch.put(
        0,
        1,
        Field::Number,
        Cell {
            value: Some(Value::Number(15.0)),
            excluded: false,
        },
    );
    // r2: Control=30 (excluded), Treated=17
    patch.put(
        1,
        0,
        Field::Number,
        Cell {
            value: Some(Value::Number(30.0)),
            excluded: true,
        },
    );
    patch.put(
        1,
        1,
        Field::Number,
        Cell {
            value: Some(Value::Number(17.0)),
            excluded: false,
        },
    );
    // r3: Control=14, Treated=null
    patch.put(
        2,
        0,
        Field::Number,
        Cell {
            value: Some(Value::Number(14.0)),
            excluded: false,
        },
    );
    store.patch(patch);
    (table, store, RowIndex::new(3))
}

#[test]
fn live_python_worker_handshake_and_column_describe_round_trip() {
    let cfg = discover_worker();
    let mut sup = WorkerSupervisor::new(cfg);

    let hello = sup.handshake().expect("worker.hello succeeds");
    assert_eq!(hello.protocol_version, 1);
    assert!(hello.python_version.starts_with("3.12."));
    assert_eq!(hello.operations.get("column.describe"), Some(&1));
    assert!(hello.packages.contains_key("numpy"));
    assert!(hello.packages.contains_key("scipy"));
    assert!(hello.packages.contains_key("pyarrow"));

    let (table, store, row_idx) = review_example_table();
    let att = encode_table_attachment("a1", &table, &store, &row_idx, 16 * 1024 * 1024).unwrap();
    let options = json!({ "confidenceLevel": 0.95, "quartileMethod": "weibull" });
    let fp = compute_input_fingerprint("column.describe", 1, &options, std::slice::from_ref(&att));

    let job = JobRequest {
        session: "window-7".into(),
        node: "stats".into(),
        generation: 9,
        operation: "column.describe".into(),
        operation_version: 1,
        options,
        inputs: vec![AnalysisInputRef {
            slot: "sample".into(),
            source: "measurements".into(),
            version: "18".into(),
            attachment: "a1".into(),
        }],
        attachments: vec![att],
        input_fingerprint: fp.clone(),
    };

    let cancel = CancelToken::new();
    let mut progress_events = Vec::new();
    let out = sup
        .execute_job(&job, &cancel, |p| progress_events.push(p))
        .expect("column.describe completes");

    assert!(!progress_events.is_empty());
    assert_eq!(out.tabs.len(), 1);
    let summary = &out.tabs[0];
    assert_eq!(summary.id, "summary");
    assert_eq!(
        summary.resolve_output(&["scalars".into(), "control".into(), "n".into()]),
        Some(&json!(2))
    );
    assert_eq!(
        summary.resolve_output(&["scalars".into(), "control".into(), "mean".into()]),
        Some(&json!(12.0))
    );
    assert_eq!(
        summary.resolve_output(&["scalars".into(), "treated".into(), "n".into()]),
        Some(&json!(2))
    );
    assert_eq!(
        summary.resolve_output(&["scalars".into(), "treated".into(), "mean".into()]),
        Some(&json!(16.0))
    );
    assert_eq!(out.provenance.input_fingerprint, fp);
    assert!(out.provenance.python_version.starts_with("3.12."));

    // Now test empty sample returns -32011 without killing worker
    let empty_store = Store::default();
    let empty_att =
        encode_table_attachment("a1", &table, &empty_store, &row_idx, 16 * 1024 * 1024).unwrap();
    let empty_job = JobRequest {
        session: "window-7".into(),
        node: "stats".into(),
        generation: 10,
        operation: "column.describe".into(),
        operation_version: 1,
        options: json!({}),
        inputs: vec![AnalysisInputRef {
            slot: "sample".into(),
            source: "measurements".into(),
            version: "19".into(),
            attachment: "a1".into(),
        }],
        attachments: vec![empty_att],
        input_fingerprint: "empty".into(),
    };
    let err = sup
        .execute_job(&empty_job, &cancel, |_| {})
        .expect_err("empty sample fails with -32011");
    match err {
        ComputeError::Application(ae) => assert_eq!(ae.code, ERR_INVALID_INPUTS),
        other => panic!("expected application error -32011, got {other:?}"),
    }
    assert!(sup.is_alive(), "application error must keep worker alive");

    // Unsupported operation version returns -32010
    let bad_ver_job = JobRequest {
        session: "window-7".into(),
        node: "stats".into(),
        generation: 11,
        operation: "column.describe".into(),
        operation_version: 99,
        options: json!({}),
        inputs: vec![],
        attachments: vec![],
        input_fingerprint: "v99".into(),
    };
    let err2 = sup
        .execute_job(&bad_ver_job, &cancel, |_| {})
        .expect_err("unsupported version fails");
    match err2 {
        ComputeError::Application(ae) => assert_eq!(ae.code, ERR_UNSUPPORTED_OPERATION),
        other => panic!("expected -32010, got {other:?}"),
    }

    sup.shutdown();
    assert!(!sup.is_alive());
}

#[test]
fn supervisor_retries_once_after_crash_and_reaps_blocked_timeout() {
    let base = discover_worker();
    let marker = std::env::temp_dir().join(format!("graphy_crash_marker_{}", std::process::id()));
    let _ = std::fs::remove_file(&marker);

    // Inline Python harness that crashes once on first analysis.run, then succeeds on restart,
    // and hangs when operation == "hang.test" so we verify timeout + kill + reap + recovery.
    let script = r#"
import os, struct, sys, json, time
if sys.platform == "win32":
    import msvcrt
    msvcrt.setmode(0, os.O_BINARY)
    msvcrt.setmode(1, os.O_BINARY)
rin = sys.stdin.buffer
rout = sys.stdout.buffer
def rframe():
    h = rin.read(5)
    if not h: return None
    tag = h[:1]
    (n,) = struct.unpack(">I", h[1:5])
    return tag, (rin.read(n) if n else b"")
def wjson(obj):
    b = json.dumps(obj).encode()
    rout.write(b"J" + struct.pack(">I", len(b)) + b)
    rout.flush()

marker = sys.argv[1]
while True:
    f = rframe()
    if f is None:
        break
    tag, payload = f
    msg = json.loads(payload.decode())
    m = msg.get("method")
    rid = msg.get("id")
    if m == "worker.hello":
        wjson({"jsonrpc":"2.0","id":rid,"result":{"protocolVersion":1,"buildId":"mock","pythonVersion":"3.12.0","packages":{},"operations":{}}})
    elif m == "analysis.run":
        op = msg["params"]["operation"]
        if op == "crash.once":
            if not os.path.exists(marker):
                with open(marker, "w") as fp:
                    fp.write("crashed")
                os._exit(13)
            wjson({"jsonrpc":"2.0","id":rid,"result":{"session":msg["params"]["session"],"node":msg["params"]["node"],"generation":msg["params"]["generation"],"tabs":[{"id":"summary","title":"Summary","scalars":{"ok":True},"tables":[]}],"warnings":[],"attachments":[]}})
        elif op == "slow.test":
            # Twice the limit in total, but never silent for long.
            for i in range(1, 15):
                time.sleep(0.05)
                wjson({"jsonrpc":"2.0","method":"analysis.progress","params":{"jobId":rid,"fraction":i/15}})
            wjson({"jsonrpc":"2.0","id":rid,"result":{"session":msg["params"]["session"],"node":msg["params"]["node"],"generation":msg["params"]["generation"],"tabs":[{"id":"summary","title":"Summary","scalars":{"ok":True},"tables":[]}],"warnings":[],"attachments":[]}})
        elif op == "hang.test":
            time.sleep(30)
    elif m == "worker.shutdown":
        wjson({"jsonrpc":"2.0","id":rid,"result":{"ok":True}})
        break
"#;

    let mut cfg = WorkerConfig::new(
        base.program,
        vec![
            "-u".into(),
            "-c".into(),
            script.into(),
            marker.to_string_lossy().into_owned(),
        ],
    );
    cfg.job_timeout = Duration::from_millis(350);
    cfg.cancel_grace_period = Duration::from_millis(200);

    let mut sup = WorkerSupervisor::new(cfg);
    let cancel = CancelToken::new();

    // 1. First call crashes worker; supervisor automatically restarts & retries once and succeeds!
    let crash_job = JobRequest {
        session: "s1".into(),
        node: "n1".into(),
        generation: 1,
        operation: "crash.once".into(),
        operation_version: 1,
        options: json!({}),
        inputs: vec![],
        attachments: vec![],
        input_fingerprint: "fp1".into(),
    };
    let out = sup
        .execute_job(&crash_job, &cancel, |_| {})
        .expect("single retry after crash must succeed");
    assert_eq!(out.tabs[0].scalars.get("ok"), Some(&json!(true)));
    assert!(marker.exists());

    // A long job that keeps reporting progress is left to finish.
    let slow_job = JobRequest {
        session: "s1".into(),
        node: "n1".into(),
        generation: 1,
        operation: "slow.test".into(),
        operation_version: 1,
        options: json!({}),
        inputs: vec![],
        attachments: vec![],
        input_fingerprint: "fp3".into(),
    };
    let began = std::time::Instant::now();
    sup.execute_job(&slow_job, &cancel, |_| {})
        .expect("progress keeps a long job alive");
    assert!(began.elapsed() > Duration::from_millis(600));

    // 2. Blocked solver times out -> supervisor cancels, kills, reaps worker, returns Timeout
    let hang_job = JobRequest {
        session: "s1".into(),
        node: "n2".into(),
        generation: 2,
        operation: "hang.test".into(),
        operation_version: 1,
        options: json!({}),
        inputs: vec![],
        attachments: vec![],
        input_fingerprint: "fp2".into(),
    };
    let err = sup
        .execute_job(&hang_job, &cancel, |_| {})
        .expect_err("hang.test must time out");
    assert!(matches!(err, ComputeError::Timeout(_)));
    assert!(!sup.is_alive(), "unresponsive worker must be killed and reaped");

    // 3. Subsequent job cleanly starts a fresh worker and succeeds!
    let out2 = sup
        .execute_job(&crash_job, &cancel, |_| {})
        .expect("fresh worker recovers after timeout kill");
    assert_eq!(out2.tabs[0].scalars.get("ok"), Some(&json!(true)));

    let _ = std::fs::remove_file(&marker);
}

#[test]
fn review_md_exclude_undo_late_reply_redo_end_to_end() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;

    let mut session = Session::default();
    session
        .dispatch(json!({
            "op": "create",
            "title": "Response",
            "rows": 3,
            "schema": {
                "kind": "column",
                "columns": [
                    { "id": "control", "title": "Control" },
                    { "id": "treated", "title": "Treated" }
                ]
            }
        }))
        .unwrap();
    session
        .dispatch(json!({
            "op": "paste",
            "id": "t1",
            "r": 0,
            "c": 0,
            "text": "10\t15\n30\t17\n14\t"
        }))
        .unwrap();
    let st = session
        .run_analysis(json!({
            "op": "createAnalysis",
            "source": "t1",
            "operation": "column.describe",
            "options": { "confidenceLevel": 0.95 }
        }))
        .unwrap();
    let result_node_id = st["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["payload"]["kind"] == "result")
        .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();

    let mut sup = WorkerSupervisor::new(discover_worker());
    let cancel = CancelToken::new();

    // Helper: run one claimed job outside session lock
    let run_job = |sup: &mut WorkerSupervisor, job: &engine::DispatchedJob| {
        let req = prepare_job_request(job, DEFAULT_MEMORY_BUDGET).unwrap();
        sup.execute_job(&req, &cancel, |_| {}).unwrap()
    };

    // Baseline (revision with all 3 Control values included): Control mean = 18, Treated mean = 16
    let j0 = session.claim_analysis_jobs(1).remove(0);
    let o0 = run_job(&mut sup, &j0);
    assert!(session.publish_job_success(&j0.receipt, o0.tabs, o0.warnings, o0.provenance));
    let r0 = session
        .dispatch(json!({"op": "getResult", "id": result_node_id}))
        .unwrap();
    assert_eq!(r0["cache"]["tabs"][0]["scalars"]["control"]["mean"], json!(18.0));
    assert_eq!(r0["cache"]["tabs"][0]["scalars"]["control"]["n"], json!(3));
    assert_eq!(r0["cache"]["tabs"][0]["scalars"]["treated"]["mean"], json!(16.0));
    assert_eq!(r0["stale"], json!(false));

    // Exclude Control r2 (30) -> claim job A, but undo BEFORE job A finishes!
    session
        .dispatch(json!({"op": "exclude", "id": "t1", "rect": {"r": 1, "c": 0, "h": 1, "w": 1}}))
        .unwrap();
    let job_excluded = session.claim_analysis_jobs(1).remove(0);

    // Undo while job_excluded is running -> supersedes job_excluded
    session.dispatch(json!({"op": "undo"})).unwrap();
    let obsolete = session.take_obsolete_jobs();
    assert!(obsolete.contains(&job_excluded.receipt.job_id));

    // Even if job_excluded finishes late in Python (computing mean=12), Session MUST reject it!
    let late_out = run_job(&mut sup, &job_excluded);
    assert_eq!(late_out.tabs[0].scalars["control"]["mean"], json!(12.0));
    assert!(
        !session.publish_job_success(
            &job_excluded.receipt,
            late_out.tabs,
            late_out.warnings,
            late_out.provenance,
        ),
        "late reply for superseded job must never publish"
    );

    // Claim and complete current post-undo job -> Control mean stays 18 (N=3), Treated = 16 (N=2)
    let job_restored = session.claim_analysis_jobs(1).remove(0);
    let out_restored = run_job(&mut sup, &job_restored);
    assert!(session.publish_job_success(
        &job_restored.receipt,
        out_restored.tabs,
        out_restored.warnings,
        out_restored.provenance,
    ));
    let r1 = session
        .dispatch(json!({"op": "getResult", "id": result_node_id}))
        .unwrap();
    assert_eq!(r1["cache"]["tabs"][0]["scalars"]["control"]["mean"], json!(18.0));
    assert_eq!(r1["cache"]["tabs"][0]["scalars"]["control"]["n"], json!(3));
    assert_eq!(r1["cache"]["tabs"][0]["scalars"]["treated"]["mean"], json!(16.0));
    assert_eq!(r1["cache"]["tabs"][0]["scalars"]["treated"]["n"], json!(2));

    // Redo -> excludes 30 again, fresh generation returns Control mean = 12 (N=2)
    session.dispatch(json!({"op": "redo"})).unwrap();
    let job_redo = session.claim_analysis_jobs(1).remove(0);
    let out_redo = run_job(&mut sup, &job_redo);
    assert!(session.publish_job_success(
        &job_redo.receipt,
        out_redo.tabs,
        out_redo.warnings,
        out_redo.provenance,
    ));
    let r2 = session
        .dispatch(json!({"op": "getResult", "id": result_node_id}))
        .unwrap();
    assert_eq!(r2["cache"]["tabs"][0]["scalars"]["control"]["mean"], json!(12.0));
    assert_eq!(r2["cache"]["tabs"][0]["scalars"]["control"]["n"], json!(2));

    sup.shutdown();
}

#[test]
fn live_xy_and_grouped_arrow_roundtrip_with_response_attachments() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;

    let mut session = Session::default();
    // Create XY Dose-Response table with X=0 and 3 replicates
    session
        .dispatch(json!({
            "op": "create",
            "title": "Dose response",
            "rows": 10,
            "schema": {
                "kind": "xy",
                "x": { "id": "x", "title": "Dose (µM)", "scale": "number" },
                "y": [
                    { "id": "c0", "title": "Compound A", "values": { "mode": "replicates", "count": 3 } }
                ]
            }
        }))
        .unwrap();
    session
        .dispatch(json!({
            "op": "paste",
            "id": "t1",
            "r": 0,
            "c": 0,
            "text": "0\t3.2\t4.1\t3.8\n0.01\t4.6\t5.2\t4.8\n0.03\t7.3\t8.1\t7.9\n0.1\t14.5\t16.2\t15.1\n0.3\t28.1\t26.4\t29.3\n1\t48.6\t51.2\t49.7\n3\t69.2\t72.4\t70.8\n10\t86.4\t84.2\t87.6\n30\t93.8\t92.1\t94.2\n100\t97.4\t95.8\t96.2"
        }))
        .unwrap();
    session
        .run_analysis(json!({
            "op": "createAnalysis",
            "source": "t1",
            "operation": "xy.nonlinear_regression",
            "options": { "model": "fourPL", "xScale": "linear" }
        }))
        .unwrap();

    // Create Grouped Time-Course table and run REML mixed-effects two-way ANOVA
    session
        .dispatch(json!({
            "op": "create",
            "title": "Time course",
            "rows": 5,
            "schema": {
                "kind": "grouped",
                "rowFactor": { "id": "row", "title": "Time point" },
                "groups": [
                    { "id": "g0", "title": "Untreated", "values": { "mode": "replicates", "count": 3 } },
                    { "id": "g1", "title": "Treated", "values": { "mode": "replicates", "count": 3 } }
                ]
            }
        }))
        .unwrap();
    let grouped_id = session.state()["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["title"] == "Time course")
        .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    session
        .dispatch(json!({
            "op": "paste",
            "id": grouped_id,
            "r": 0,
            "c": 0,
            "text": "Baseline\t12\t13\t11\t12\t11\t14\n2h\t15\t13\t14\t29\t30\t27\n6h\t18\t19\t16\t47\t45\t42\n12h\t22\t17\t20\t69\t70\t68\n24h\t21\t24\t22\t80\t82\t78"
        }))
        .unwrap();
    session
        .run_analysis(json!({
            "op": "createAnalysis",
            "source": grouped_id,
            "operation": "grouped.two_way_anova",
            "options": { "model": "reml", "repeatedFactor": "rows", "multipleComparisons": "sidak" }
        }))
        .unwrap();

    let mut sup = WorkerSupervisor::new(discover_worker());
    let cancel = CancelToken::new();

    let jobs = session.claim_analysis_jobs(4);
    assert_eq!(jobs.len(), 2);

    for job in jobs {
        let req = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
        let out = sup.execute_job(&req, &cancel, |_| {}).unwrap();
        assert!(session.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
    }

    // Verify XY 4PL result decoded the Arrow IPC fitted curve attachment cleanly!
    let xy_analysis_id = session.state()["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["payload"]["kind"] == "analysis" && n["inputs"][0]["source"] == "t1")
        .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let xy_res = session
        .dispatch(json!({"op": "getResult", "id": xy_analysis_id}))
        .unwrap();
    let ec50 = xy_res["cache"]["tabs"][0]["scalars"]["c0"]["bestFit"]["EC50"]
        .as_f64()
        .unwrap();
    assert!((0.8..1.3).contains(&ec50), "Expected EC50 near 1.0, got {ec50}");
    let curve_tab = xy_res["cache"]["tabs"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["id"] == "curve")
        .unwrap();
    assert_eq!(
        curve_tab["tables"][0]["rows"].as_array().unwrap().len(),
        150,
        "Arrow IPC result_table.v1 curve must be decoded into tab tables"
    );

    // Verify Grouped REML result published cleanly
    let grp_analysis_id = session.state()["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["payload"]["kind"] == "analysis" && n["inputs"][0]["source"] == grouped_id)
        .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let grp_res = session
        .dispatch(json!({"op": "getResult", "id": grp_analysis_id}))
        .unwrap();
    let inter_p = grp_res["cache"]["tabs"][0]["scalars"]["anova"]["interaction"]["pValue"]
        .as_f64()
        .unwrap();
    assert!(inter_p < 1e-6, "Expected highly significant time x treatment interaction, got {inter_p}");

    sup.shutdown();
}

#[test]
fn phase_four_tables_validate_paste_recompute_and_restore_results() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut worker = WorkerSupervisor::new(discover_worker());
    let groups = json!([
        {"id":"a","title":"A","values":{"mode":"single"}},
        {"id":"b","title":"B","values":{"mode":"single"}}
    ]);
    let row = json!({"id":"row","title":"Group"});
    let long_series = (1..=300)
        .map(|i| format!("Part {i}\t1"))
        .collect::<Vec<_>>()
        .join("\n");
    for (schema, op, valid, bad, path, expected) in [
        (
            json!({"kind":"contingency","rowFactor":row,"groups":groups}),
            "contingency.independence",
            "X\t6\t2\nY\t1\t4",
            "Z\t2\t1.5",
            "/oddsRatio",
            12.,
        ),
        (
            json!({"kind":"survival","x":{"id":"time","title":"Time","scale":"elapsed"},"y":groups}),
            "survival.kaplan_meier",
            "1\t0\t1\n2\t1\t0\n3\t1\t",
            "3\t1\t2",
            "/a/median",
            2.5, // Survival is exactly 50% from 2 until the next event at 3
        ),
        (
            json!({"kind":"partsOfWhole","rowFactor":row,"groups":[groups[0]]}),
            "partsOfWhole.shares",
            long_series.as_str(),
            "Z\t-0.1",
            "/total",
            300.,
        ),
    ] {
        let mut s = Session::default();
        s.dispatch(json!({"op":"create","title":"Study","rows":2,"schema":schema}))
            .unwrap();
        s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":valid}))
            .unwrap();
        let save = json!({"op":"save"});
        let before = s.dispatch(save.clone()).unwrap();
        assert!(s
            .dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":bad}))
            .is_err());
        assert_eq!(before, s.dispatch(save.clone()).unwrap());
        s.run_analysis(json!({"op":"createAnalysis","source":"t1","operation":op,"options":{}}))
            .unwrap();
        let job = s.claim_analysis_jobs(1).remove(0);
        let req = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
        let out = worker
            .execute_job(&req, &CancelToken::new(), |_| {})
            .unwrap();
        assert_eq!(
            json!(out.tabs[0].scalars).pointer(path).unwrap().as_f64(),
            Some(expected)
        );
        if op == "partsOfWhole.shares" {
            assert_eq!(out.tabs[0].tables[0].rows.len(), 300);
        }
        assert!(s.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
        let saved = s.dispatch(save).unwrap();
        s.dispatch(json!({"op":"open","text":saved})).unwrap();
        let state = s.state();
        let id = &state["document"]["nodes"]
            .as_array()
            .unwrap()
            .iter()
            .find(|n| n["payload"]["kind"] == "analysis")
            .unwrap()["id"];
        let result = s.dispatch(json!({"op":"getResult","id":id})).unwrap();
        assert_eq!(
            result["cache"]["tabs"][0]["scalars"]
                .pointer(path)
                .unwrap()
                .as_f64(),
            Some(expected)
        );
        s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":1,"text":if op=="partsOfWhole.shares" {"2"} else {"1"}})).unwrap();
        assert_eq!(s.claim_analysis_jobs(1).len(), 1);
    }
    worker.shutdown();
}
#[test]
fn live_case_table_workflow() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut s = Session::default();
    s.dispatch(json!({"op":"new","title":"Synthetic study · Battery endurance"}))
        .unwrap();
    let schema = json!({"kind":"multipleVariables","columns":[
        {"id":"id","title":"Unit","role":"label"},
        {"id":"pack","title":"Design","role":"categorical"},
        {"id":"temp","title":"Temperature (°C)","role":"continuous"},
        {"id":"life","title":"Runtime (min)","role":"continuous"},
        {"id":"load","title":"Load (W)","role":"continuous"}
    ]});
    s.dispatch(json!({"op":"create","schema":schema,"title":"Endurance tests","rows":12}))
        .unwrap();
    let tsv="U01\tA\t18\t220\t4\nU02\tB\t22\t254\t3\nU03\tA\t26\t176\t6\nU04\tB\t31\t199\t5\nU05\tA\t34\t188\t4\nU06\tB\t36\t172\t7\nU07\tA\t17\t186\t7\nU08\tB\t20\t242\t4\nU09\tA\t23\t193\t5\nU10\tB\t27\t222\t5\nU11\tA\t30\t174\t6\nU12\tB\t33\t242\t3";
    s.dispatch(json!({"op":"paste","id":"t1","text":tsv,"r":0,"c":0}))
        .unwrap();
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    assert!(s
        .dispatch(json!({"op":"paste","id":"t1","text":"A\tB\tbad","r":0,"c":0}))
        .is_err());
    assert_eq!(s.dispatch(json!({"op":"save"})).unwrap(), saved);

    let st = s
        .dispatch(json!({"op":"createGraph","source":"t1","title":"Runtime by temperature"}))
        .unwrap();
    let gid = &st["document"]["nodes"][1]["id"];
    let graph = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
    assert_eq!(graph["definition"]["variableAxes"], json!(["temp", "life"]));
    assert_eq!(graph["series"][0]["points"][0]["label"], "U01");
    let mut invalid = graph["definition"].clone();
    invalid["variableAxes"] = json!(["pack", "life"]);
    assert!(s
        .dispatch(json!({"op":"updateGraph","id":gid,"definition":invalid}))
        .is_err());

    for (name, op, options) in [
        (
            "Relationships",
            "variables.correlation",
            json!({"columns":["temp","life","load"],"method":"pearson"}),
        ),
        (
            "Components",
            "variables.pca",
            json!({"columns":["temp","life","load"],"standardize":true}),
        ),
        (
            "Runtime model",
            "variables.linear",
            json!({"response":"life","columns":["temp","load","pack"]}),
        ),
    ] {
        s.run_analysis(json!({"op":"createAnalysis","source":"t1","title":name,"operation":op,"options":options})).unwrap();
    }
    let mut worker = WorkerSupervisor::new(discover_worker());
    for iteration in 0..2 {
        let jobs = s.claim_analysis_jobs(4);
        assert_eq!(jobs.len(), 3);
        for job in jobs {
            let req = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
            let out = worker
                .execute_job(&req, &CancelToken::new(), |_| {})
                .unwrap();
            let tab = &out.tabs[0];
            let expected = if iteration == 1 && tab.id == "model" {
                11
            } else {
                12
            };
            assert_eq!(tab.scalars["n"], expected);
            if tab.id == "variance" {
                assert_eq!(out.tabs[2].tables[0].rows[0][1], "U01");
            }
            if tab.id == "model" {
                assert_eq!(out.tabs[1].tables[0].rows.len(), 4);
            }
            assert!(s.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
        }
        let saved = s.dispatch(json!({"op":"save"})).unwrap();
        s.dispatch(json!({"op":"open","text":saved})).unwrap();
        assert_eq!(s.claim_analysis_jobs(4).len(), 0);
        if iteration == 0 {
            s.dispatch(json!({"op":"exclude","id":"t1","rect":{"r":0,"c":1,"w":1,"h":1}}))
                .unwrap();
        }
    }
    worker.shutdown();
}

#[test]
fn live_calculated_scatter_and_correlation() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut s = Session::default();
    s.dispatch(json!({"op":"new","title":"Synthetic study · Energy use"}))
        .unwrap();
    let schema = json!({"kind":"multipleVariables","columns":[
        {"id":"trip","title":"Run","role":"label"},
        {"id":"speed","title":"Speed (km/h)","role":"continuous"},
        {"id":"energy","title":"Energy (Wh)","role":"continuous"},
        {"id":"distance","title":"Distance (km)","role":"continuous"}
    ]});
    s.dispatch(json!({"op":"create","schema":schema,"title":"Test rides","rows":20}))
        .unwrap();
    s.dispatch(json!({"op":"paste","id":"t1","text":"A\t10\t40\t5\nB\t15\t80\t8\nC\t20\t72\t6\nD\t25\t140\t10\nE\t30\t112\t7\nF\t35\t90\t5\nG\t40\t120\t6\nH\t45\t220\t10","r":0,"c":0})).unwrap();
    for (title, formula) in [
        (
            "Wh per km",
            json!({"kind":"ratio","source":"energy","other":"distance"}),
        ),
        (
            "Relative use (%)",
            json!({"kind":"normalize","source":"calc5"}),
        ),
        (
            "Over budget",
            json!({"kind":"threshold","source":"calc5","cutoff":16,"below":0,"otherwise":1}),
        ),
    ] {
        s.dispatch(json!({"op":"setFormula","id":"t1","title":title,"formula":formula}))
            .unwrap();
    }
    let st = s
        .dispatch(json!({"op":"createGraph","source":"t1","title":"Energy use by speed"}))
        .unwrap();
    let gid = &st["document"]["nodes"][1]["id"];
    let graph = json!({"op":"getGraphData","id":gid});
    let mut def = s.dispatch(graph.clone()).unwrap()["definition"].clone();
    def["variableAxes"] = json!(["speed", "calc5"]);
    def["yAxis"]["title"] = json!("Wh per km");
    s.dispatch(json!({"op":"updateGraph","id":gid,"definition":def}))
        .unwrap();
    s.run_analysis(json!({"op":"createAnalysis","source":"t1","title":"Energy use","operation":"variables.correlation","options":{"columns":["speed","calc5"],"method":"pearson"}})).unwrap();
    let mut worker = WorkerSupervisor::new(discover_worker());
    for iteration in 0..3 {
        let points = s.dispatch(graph.clone()).unwrap()["series"][0]["points"].clone();
        assert_eq!(points.as_array().unwrap().len(), 8);
        assert_eq!(points[0]["y"], if iteration == 0 { 8. } else { 20. });
        assert_eq!(points[0]["excluded"], iteration == 2);
        let mut jobs = s.claim_analysis_jobs(1);
        let job = jobs.pop().unwrap();
        let req = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
        let out = worker
            .execute_job(&req, &CancelToken::new(), |_| {})
            .unwrap();
        let tab = &out.tabs[0];
        assert_eq!(tab.scalars["n"], if iteration == 2 { 7 } else { 8 });
        let r = tab.scalars["pairs"]["calc5"]["speed"].as_f64().unwrap();
        if iteration == 1 {
            assert!(r < 0.9)
        } else {
            assert!((1. - r).abs() < 1e-12)
        }
        assert!(s.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
        let saved = s.dispatch(json!({"op":"save"})).unwrap();
        s.dispatch(json!({"op":"open","text":saved})).unwrap();
        assert!(s.claim_analysis_jobs(1).is_empty());
        if iteration == 0 {
            s.dispatch(json!({"op":"edit","id":"t1","r":0,"c":3,"text":"2"}))
                .unwrap();
            let pending = s.dispatch(json!({"op":"save"})).unwrap();
            let file: serde_json::Value = serde_json::from_str(pending.as_str().unwrap()).unwrap();
            assert!(file.get("caches").is_none());
            s.dispatch(json!({"op":"open","text":pending})).unwrap();
        } else if iteration == 1 {
            s.dispatch(json!({"op":"exclude","id":"t1","rect":{"r":0,"c":2,"w":1,"h":1}}))
                .unwrap();
        }
    }
    worker.shutdown();
}

#[test]
fn phase4_new_operations_live_worker_roundtrip() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;

    let mut worker = WorkerSupervisor::new(discover_worker());
    let cancel = CancelToken::new();

    let run_all = |session: &mut Session, worker: &mut WorkerSupervisor| {
        while let Some(job) = session.claim_analysis_jobs(1).pop() {
            let req = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
            let out = worker.execute_job(&req, &cancel, |_| {}).unwrap();
            assert!(session.publish_job_success(
                &job.receipt,
                out.tabs,
                out.warnings,
                out.provenance,
            ));
        }
    };

    // 1. Multiple Variables: Logistic (on calculated Threshold 0/1 response!), Poisson, and Cox
    let mut s = Session::default();
    s.dispatch(json!({
        "op": "create",
        "title": "Clinical Cohort",
        "rows": 32,
        "schema": {
            "kind": "multipleVariables",
            "columns": [
                {"id": "dose", "title": "Dose", "role": "continuous"},
                {"id": "arm", "title": "Arm", "role": "categorical"},
                {"id": "biomarker", "title": "Biomarker", "role": "continuous"},
                {"id": "counts", "title": "Counts", "role": "continuous"},
                {"id": "time", "title": "Time", "role": "continuous"}
            ]
        }
    }))
    .unwrap();
    s.dispatch(json!({
        "op": "paste",
        "id": "t1",
        "r": 0,
        "c": 0,
        "text": "\
1\tControl\t2.1\t2\t4
2\tControl\t3.0\t4\t6
3\tControl\t4.8\t6\t8
4\tControl\t6.1\t10\t10
5\tControl\t4.2\t14\t12
1\tDrug\t3.2\t3\t9
2\tDrug\t5.5\t6\t14
3\tDrug\t6.8\t9\t18
4\tDrug\t8.0\t15\t22
5\tDrug\t9.1\t23\t28
2.5\tControl\t5.4\t5\t7
3.5\tDrug\t4.6\t11\t20"
    }))
    .unwrap();
    // Create live calculated 0/1 threshold response: Biomarker >= 5 -> 1 else 0
    s.dispatch(json!({
        "op": "setFormula",
        "id": "t1",
        "title": "Responder",
        "formula": {"kind": "threshold", "source": "biomarker", "cutoff": 5.0, "below": 0.0, "otherwise": 1.0}
    }))
    .unwrap();

    // Logistic on calculated column calc6 with explicit reference level
    s.run_analysis(json!({
        "op": "createAnalysis",
        "source": "t1",
        "title": "Logistic",
        "operation": "variables.logistic",
        "options": {"response": "calc6", "columns": ["dose", "arm"], "references": {"arm": "Control"}, "cutoff": 0.5}
    }))
    .unwrap();
    // Poisson on counts
    s.run_analysis(json!({
        "op": "createAnalysis",
        "source": "t1",
        "title": "Poisson",
        "operation": "variables.poisson",
        "options": {"response": "counts", "columns": ["dose", "arm"], "references": {"arm": "Control"}}
    }))
    .unwrap();
    // Cox on time + calculated 0/1 event
    s.run_analysis(json!({
        "op": "createAnalysis",
        "source": "t1",
        "title": "Cox",
        "operation": "variables.cox",
        "options": {"time": "time", "event": "calc6", "columns": ["dose", "arm"], "references": {"arm": "Control"}}
    }))
    .unwrap();
    run_all(&mut s, &mut worker);

    let nodes = s.state()["document"]["nodes"].as_array().unwrap().clone();
    let find_analysis = |title: &str| {
        nodes
            .iter()
            .find(|n| n["payload"]["kind"] == "analysis" && n["title"] == title)
            .unwrap()["id"]
            .as_str()
            .unwrap()
            .to_owned()
    };
    let log_res = s.dispatch(json!({"op": "getResult", "id": find_analysis("Logistic")})).unwrap();
    assert_eq!(log_res["cache"]["tabs"].as_array().unwrap().len(), 5);
    assert!(log_res["cache"]["tabs"][0]["scalars"]["auc"].as_f64().unwrap() > 0.7);
    assert!(!log_res["cache"]["tabs"][3]["tables"][0]["rows"].as_array().unwrap().is_empty());

    let pois_res = s.dispatch(json!({"op": "getResult", "id": find_analysis("Poisson")})).unwrap();
    assert_eq!(pois_res["cache"]["tabs"].as_array().unwrap().len(), 3);
    assert!(pois_res["cache"]["tabs"][0]["scalars"]["lrtP"].as_f64().unwrap() < 0.01);

    let cox_res = s.dispatch(json!({"op": "getResult", "id": find_analysis("Cox")})).unwrap();
    assert_eq!(cox_res["cache"]["tabs"].as_array().unwrap().len(), 3);
    assert_eq!(cox_res["cache"]["tabs"][0]["scalars"]["n"], json!(12));

    // 2. Nested REML, Column ROC, and XY AUC
    s.dispatch(json!({
        "op": "simulateData",
        "title": "Nested Sim",
        "kind": "nestedSamples",
        "seed": 7,
        "nPoints": 5,
        "replicates": 3,
        "groups": 2,
        "noiseSd": 1.0,
        "clusterSd": 2.0,
        "effectSize": 8.0
    }))
    .unwrap();
    let nested_id = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    s.run_analysis(json!({
        "op": "createAnalysis",
        "source": nested_id,
        "title": "Nested REML",
        "operation": "nested.analyze",
        "options": {"multipleComparisons": "tukey"}
    }))
    .unwrap();

    s.dispatch(json!({
        "op": "simulateData",
        "title": "Col Sim",
        "kind": "columnSamples",
        "seed": 9,
        "nPoints": 8,
        "groups": 2,
        "noiseSd": 1.0,
        "effectSize": 5.0
    }))
    .unwrap();
    let col_id = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    s.run_analysis(json!({
        "op": "createAnalysis",
        "source": col_id,
        "title": "Col ROC",
        "operation": "column.roc",
        "options": {"controlColumn": 0, "patientColumn": 1, "direction": "higher"}
    }))
    .unwrap();

    s.dispatch(json!({
        "op": "simulateData",
        "title": "XY Sim",
        "kind": "xyCurve",
        "seed": 11,
        "nPoints": 8,
        "replicates": 2,
        "groups": 1,
        "noiseSd": 0.5,
        "model": "linear"
    }))
    .unwrap();
    let xy_id = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    s.run_analysis(json!({
        "op": "createAnalysis",
        "source": xy_id,
        "title": "XY AUC",
        "operation": "xy.area_under_curve",
        "options": {"baseline": 0.0}
    }))
    .unwrap();

    run_all(&mut s, &mut worker);
    let nodes2 = s.state()["document"]["nodes"].as_array().unwrap().clone();
    let find2 = |title: &str| {
        nodes2
            .iter()
            .find(|n| n["payload"]["kind"] == "analysis" && n["title"] == title)
            .unwrap()["id"]
            .as_str()
            .unwrap()
            .to_owned()
    };
    let n_res = s.dispatch(json!({"op": "getResult", "id": find2("Nested REML")})).unwrap();
    assert!(n_res["cache"]["tabs"][0]["scalars"]["pValue"].as_f64().unwrap() < 0.05);

    let roc_res = s.dispatch(json!({"op": "getResult", "id": find2("Col ROC")})).unwrap();
    assert!(roc_res["cache"]["tabs"][0]["scalars"]["auc"].as_f64().unwrap() > 0.9);

    let auc_res = s.dispatch(json!({"op": "getResult", "id": find2("XY AUC")})).unwrap();
    assert!(auc_res["cache"]["tabs"][0]["scalars"]["c0"]["positiveArea"].as_f64().unwrap() > 100.0);

    worker.shutdown();
}


#[test]
fn phase7_live_worker_roundtrip() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut worker = WorkerSupervisor::new(discover_worker());
    let hello = worker.handshake().unwrap();
    for spec in document::OPERATIONS {
        assert_eq!(hello.operations.get(spec.id), Some(&spec.version));
    }
    let series = json!([
        {"id":"a","title":"A","values":{"mode":"single"}},
        {"id":"b","title":"B","values":{"mode":"single"}}
    ]);
    let column = json!({"kind":"column","columns":[{"id":"a","title":"A"},{"id":"b","title":"B"},{"id":"c","title":"C"}]});
    let variables = json!({"kind":"multipleVariables","columns":[
        {"id":"x","title":"X","role":"continuous"},
        {"id":"y","title":"Y","role":"continuous"},
        {"id":"a","title":"Arm","role":"categorical"},
        {"id":"b","title":"Site","role":"categorical"}]});
    let cases="1\t1\tA\tL\n2\t3\tA\tL\n3\t4\tA\tR\n4\t5\tA\tR\n10\t9\tB\tL\n11\t10\tB\tL\n12\t11\tB\tR\n13\t13\tB\tR";
    let values = "1\t2\t1\n3\t2\t6\n2\t3\t7\n4\t3\t2";
    let row = json!({"id":"row","title":"Group"});
    let samples = [
        (
            column.clone(),
            values,
            vec![
                "column.frequency",
                "column.qq",
                "column.goodness",
                "column.ratio",
                "column.agreement",
                "column.ks",
                "column.friedman",
                "column.pairwise",
                "column.power",
                "column.monte_carlo",
            ],
        ),
        (column, "0.01\t0.04\t0.03", vec!["column.stack"]),
        (
            variables,
            cases,
            vec![
                "variables.hierarchical",
                "variables.kmeans",
                "variables.parallel",
                "variables.factorial",
            ],
        ),
        (
            json!({"kind":"xy","x":{"id":"x","title":"X","scale":"number"},"y":series}),
            "0\t1\t5\n1\t2\t3\n3\t4\t0",
            vec!["xy.calculus"],
        ),
        (
            json!({"kind":"survival","x":{"id":"x","title":"Time","scale":"elapsed"},"y":series}),
            "1\t1\t0\n2\t1\t1\n3\t0\t1",
            vec!["survival.comparison"],
        ),
        (
            json!({"kind":"contingency","rowFactor":row,"groups":series}),
            "X\t6\t2\nY\t1\t4",
            vec!["contingency.trend", "contingency.simulate"],
        ),
        (
            json!({"kind":"grouped","rowFactor":row,"groups":[
            {"id":"a","title":"A","values":{"mode":"replicates","count":3}},
            {"id":"b","title":"B","values":{"mode":"replicates","count":3}}]}),
            "A\t1\t2\t3\t2\t4\t6\nB\t2\t5\t8\t1\t2\t4",
            vec!["grouped.screen"],
        ),
    ];
    for (schema, text, ops) in samples {
        let mut s = Session::default();
        s.dispatch(json!({"op":"create","title":"Experiment","rows":2,"schema":schema}))
            .unwrap();
        s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":text}))
            .unwrap();
        for op in ops {
            let options = if op == "variables.factorial" {
                json!({"response":"y","columns":["a","b"]})
            } else {
                json!({})
            };
            s.run_analysis(json!({"op":"createAnalysis","title":op,"source":"t1","operation":op,"options":options})).unwrap();
            let job = s.claim_analysis_jobs(1).remove(0);
            let request = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
            let result = worker
                .execute_job(&request, &CancelToken::new(), |_| {})
                .unwrap_or_else(|e| panic!("{op}: {e:?}"));
            let expected = document::lookup_operation(op, 1).unwrap().tabs;
            assert_eq!(result.tabs.len(), expected.len());
            for (tab, spec) in result.tabs.iter().zip(expected) {
                assert_eq!(tab.id, spec.0);
                assert!(!tab.tables[0].rows.is_empty());
            }
            assert!(s.publish_job_success(
                &job.receipt,
                result.tabs,
                result.warnings,
                result.provenance
            ));
            let saved = s.dispatch(json!({"op":"save"})).unwrap();
            if let Some(dir) = std::env::var_os("GRAPHY_TEST_EXPORT_DIR") {
                let path = std::path::PathBuf::from(dir).join(format!("{op}.graphy"));
                std::fs::write(path, saved.as_str().unwrap()).unwrap();
            }
            s.dispatch(json!({"op":"open","text":saved})).unwrap();
            let state = s.state();
            let analysis = state["document"]["nodes"]
                .as_array()
                .unwrap()
                .iter()
                .find(|n| n["title"] == op && n["payload"]["kind"] == "analysis")
                .unwrap();
            let restored = s
                .dispatch(json!({"op":"getResult","id":analysis["id"]}))
                .unwrap();
            assert_eq!(restored["cache"]["tabs"][0]["id"], expected[0].0);
            let sheet = state["document"]["nodes"]
                .as_array()
                .unwrap()
                .iter()
                .find(|n| n["payload"]["kind"] == "result" && n["inputs"][0]["source"] == analysis["id"])
                .unwrap()["id"]
                .clone();
            let figure = s.dispatch(json!({"op":"getFigure","id":sheet})).unwrap()["figure"].clone();
            let wanted = match op {
                "column.frequency" => "Histogram",
                "column.qq" => "Normal Q–Q plot",
                "column.agreement" => "Bland–Altman plot",
                "variables.parallel" => "Parallel analysis",
                "xy.calculus" => "Smoothed curve",
                "grouped.screen" => "Volcano plot",
                _ => "",
            };
            assert_eq!(figure["figure"].as_str().unwrap_or(""), wanted, "{op}");
            let graph = json!({"op":"createGraph","source":sheet});
            if wanted.is_empty() {
                assert!(s.dispatch(graph).is_err(), "{op} has no graph of its own");
                continue;
            }
            // The graph sheet draws what the results page showed, and survives saving.
            let state = s.dispatch(graph).unwrap();
            let gid = state["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].clone();
            let text = s.dispatch(json!({"op":"save"})).unwrap();
            s.dispatch(json!({"op":"open","text":text})).unwrap();
            let drawn = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
            assert_eq!(drawn["schemaKind"], "result");
            assert_eq!(drawn["sourceId"], sheet);
            for key in ["series", "guides", "categories", "binWidth"] {
                assert_eq!(drawn[key], figure[key], "{op} {key}");
            }
            // What PowerPoint or Word keeps with the picture is enough to draw it again.
            let kept = s.dispatch(json!({"op":"saveFamily","id":gid})).unwrap();
            let mut office = Session::default();
            office.dispatch(json!({"op":"open","text":kept})).unwrap();
            let again = office.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
            assert_eq!(again["series"], drawn["series"], "{op}");
            // The data cannot go while its graph stays, and a copy brings its own results along.
            assert!(s.dispatch(json!({"op":"delete","id":sheet,"cascade":false})).is_err());
            let copied = s
                .dispatch(json!({"op":"duplicateFamily","source":"t1","clearData":false}))
                .unwrap();
            let twin = copied["document"]["nodes"]
                .as_array()
                .unwrap()
                .iter()
                .rfind(|n| n["payload"]["kind"] == "graph")
                .unwrap()
                .clone();
            assert_ne!(twin["inputs"][0]["source"], sheet);
            let waiting = s.dispatch(json!({"op":"getGraphData","id":twin["id"]})).unwrap();
            assert_eq!(waiting["notice"], "Waiting for the results…");
            s.dispatch(json!({"op":"open","text":saved})).unwrap();
        }
    }
    worker.shutdown();
}

#[test]
fn phase8_misra_fit_reopens_with_linked_curve() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut s = Session::default();
    s.dispatch(json!({"op":"create","title":"Misra1a","rows":14,"schema":{
        "kind":"xy","x":{"id":"x","title":"Pressure","scale":"number"},
        "y":[{"id":"a","title":"Response","values":{"mode":"single"}}]
    }}))
    .unwrap();
    s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,
        "text":"77.6\t10.07\n114.9\t14.73\n141.1\t17.94\n190.8\t23.93\n239.9\t29.61\n289\t35.18\n332.8\t40.02\n378.4\t44.82\n434.8\t50.76\n477.3\t55.05\n536.8\t61.01\n593.1\t66.40\n689.1\t75.47\n760\t81.78"
    })).unwrap();
    s.run_analysis(
        json!({"op":"createAnalysis","title":"Association","source":"t1",
            "operation":"xy.nonlinear_regression","options":{"model":"associationZero"}
        }),
    )
    .unwrap();
    let job = s.claim_analysis_jobs(1).remove(0);
    let request = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
    let mut worker = WorkerSupervisor::new(discover_worker());
    let out = worker
        .execute_job(&request, &CancelToken::new(), |_| {})
        .unwrap();
    worker.shutdown();
    assert!(s.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
    let state = s.state();
    let nodes = state["document"]["nodes"].as_array().unwrap();
    let analysis = nodes.iter().find(|n| n["title"] == "Association").unwrap();
    let result = s
        .dispatch(json!({"op":"getResult","id":analysis["id"]}))
        .unwrap();
    let scalars = &result["cache"]["tabs"][0]["scalars"]["a"];
    assert!((scalars["bestFit"]["Plateau"].as_f64().unwrap() - 238.94212918).abs() < 0.001);
    assert!((scalars["bestFit"]["K"].as_f64().unwrap() - 0.00055015643181).abs() < 1e-9);
    assert!((scalars["sse"].as_f64().unwrap() - 0.12455138894).abs() < 1e-8);
    let rid = &nodes
        .iter()
        .find(|n| n["payload"]["tab"] == "curve")
        .unwrap()["id"];
    let state = s
        .dispatch(
            json!({"op":"createGraph","title":"Association curve","source":"t1","resultId":rid}),
        )
        .unwrap();
    let gid = &state["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["title"] == "Association curve")
        .unwrap()["id"];
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    s.dispatch(json!({"op":"open","text":saved})).unwrap();
    let graph = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
    let curve = &graph["curves"][0];
    assert_eq!(curve["resultNodeId"], *rid);
    assert_eq!(curve["stale"], false);
    let points = curve["points"].as_array().unwrap();
    assert_eq!(points.len(), 150);
    for pt in points {
        let x = pt["x"].as_f64().unwrap();
        let y = 238.94212918 * (1.0 - (-0.00055015643181 * x).exp());
        assert!((pt["y"].as_f64().unwrap() - y).abs() < 0.0001);
    }
    if let Some(dir) = std::env::var_os("GRAPHY_TEST_EXPORT_DIR") {
        std::fs::write(
            PathBuf::from(dir).join("phase8.graphy"),
            saved.as_str().unwrap(),
        )
        .unwrap();
    }
}

#[test]
fn phase8_global_decay_reopens_both_curves() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut s = Session::default();
    s.dispatch(json!({"op":"create","title":"Decay","rows":6,"schema":{
        "kind":"xy","x":{"id":"x","title":"Time","scale":"number"},
        "y":[{"id":"a","title":"A","values":{"mode":"single"}},
             {"id":"b","title":"B","values":{"mode":"single"}}]
    }})).unwrap();
    s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,
        "text":"0\t10\t18\n1\t6\t10\n2\t4\t6\n3\t3\t4\n4\t2.5\t3\n5\t2.25\t2.5"
    })).unwrap();
    s.run_analysis(json!({"op":"createAnalysis","title":"Global decay","source":"t1",
        "operation":"xy.nonlinear_regression","options":{"model":"onePhaseDecay",
        "sharedParameters":["K","Plateau"]}
    })).unwrap();
    let job = s.claim_analysis_jobs(1).remove(0);
    let request = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
    let mut worker = WorkerSupervisor::new(discover_worker());
    let out = worker
        .execute_job(&request, &CancelToken::new(), |_| {})
        .unwrap();
    worker.shutdown();
    assert!(s.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
    let state = s.state();
    let nodes = state["document"]["nodes"].as_array().unwrap();
    let rid = &nodes.iter().find(|n| n["payload"]["tab"] == "curve").unwrap()["id"];
    let state = s.dispatch(json!({
        "op":"createGraph","title":"Decay curves","source":"t1","resultId":rid
    })).unwrap();
    let gid = &state["document"]["nodes"]
        .as_array().unwrap().iter().find(|n| n["title"] == "Decay curves").unwrap()["id"];
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    s.dispatch(json!({"op":"open","text":saved})).unwrap();
    let result = s.dispatch(json!({"op":"getResult","id":rid})).unwrap();
    let diag = &result["cache"]["tabs"][1]["scalars"];
    assert_eq!(diag["df"], 8);
    assert!((diag["sharedEstimates"]["K"].as_f64().unwrap() - std::f64::consts::LN_2).abs() < 1e-7);
    let graph = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
    let curves = graph["curves"].as_array().unwrap();
    assert_eq!(curves.len(), 2);
    for (name, amplitude) in [("A", 8.0), ("B", 16.0)] {
        let c = curves.iter().find(|c| c["seriesTitle"] == name).unwrap();
        assert_eq!(c["resultNodeId"], *rid);
        assert_eq!(c["stale"], false);
        let points = c["points"].as_array().unwrap();
        assert_eq!(points.len(), 150);
        for point in points {
            let time = point["x"].as_f64().unwrap();
            let expected = 2.0 + amplitude * 0.5_f64.powf(time);
            assert!((point["y"].as_f64().unwrap() - expected).abs() < 1e-6);
        }
    }
    if let Some(dir) = std::env::var_os("GRAPHY_TEST_EXPORT_DIR") {
        std::fs::write(
            PathBuf::from(dir).join("global-decay.graphy"),
            saved.as_str().unwrap(),
        ).unwrap();
    }
}

#[test]
fn phase8_robust_decay_resists_an_outlier_after_reopen() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut s = Session::default();
    s.dispatch(json!({"op":"create","title":"Decay","rows":10,"schema":{
        "kind":"xy","x":{"id":"x","title":"Time","scale":"number"},
        "y":[{"id":"a","title":"A","values":{"mode":"single"}}]
    }}))
    .unwrap();
    // Y = 2 + 16 * 2^-X with small scatter. The value at X = 4 should be near 3.
    s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,
        "text":"0\t18.1\n1\t9.9\n2\t6.1\n3\t3.9\n4\t15\n5\t2.6\n6\t2.2\n7\t2.2\n8\t2\n9\t2.1"
    }))
    .unwrap();
    s.run_analysis(json!({"op":"createAnalysis","title":"Robust decay","source":"t1",
        "operation":"xy.nonlinear_regression",
        "options":{"model":"onePhaseDecay","objective":"robust"}
    }))
    .unwrap();
    let job = s.claim_analysis_jobs(1).remove(0);
    let request = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
    let mut worker = WorkerSupervisor::new(discover_worker());
    let out = worker
        .execute_job(&request, &CancelToken::new(), |_| {})
        .unwrap();
    worker.shutdown();
    assert!(s.publish_job_success(&job.receipt, out.tabs, out.warnings, out.provenance));
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    assert!(saved.as_str().unwrap().contains("\"objective\":\"robust\""));
    s.dispatch(json!({"op":"open","text":saved})).unwrap();
    let state = s.state();
    let nodes = state["document"]["nodes"].as_array().unwrap();
    let analysis = nodes.iter().find(|n| n["title"] == "Robust decay").unwrap();
    let result = s
        .dispatch(json!({"op":"getResult","id":analysis["id"]}))
        .unwrap();
    let fit = &result["cache"]["tabs"][0]["scalars"]["a"];
    assert!((fit["bestFit"]["K"].as_f64().unwrap() - std::f64::consts::LN_2).abs() < 0.05);
    assert!((fit["bestFit"]["Plateau"].as_f64().unwrap() - 2.0).abs() < 0.2);
    assert!(fit["rsdr"].as_f64().unwrap() < 0.5);
    assert!(fit["parameters"]["K"]["se"].is_null() && fit["aicc"].is_null());
    let residuals = result["cache"]["tabs"][3]["tables"][0]["rows"]
        .as_array()
        .unwrap();
    let influence = |row: usize| residuals[row][6].as_f64().unwrap();
    assert!(influence(4) < 0.01 && influence(0) > 0.1);
}

#[test]
fn profile_limits_reach_the_project_and_report_an_open_side() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut s = Session::default();
    s.dispatch(json!({"op":"create","title":"Dose","rows":10,"schema":{
        "kind":"xy","x":{"id":"x","title":"Log dose","scale":"number"},
        "y":[{"id":"a","title":"A","values":{"mode":"single"}}]
    }}))
    .unwrap();
    s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,
        "text":"-9\t2\n-8.5\t3\n-8\t9\n-7.5\t20\n-7\t42\n-9\t1\n-8.5\t5\n-8\t8\n-7.5\t22\n-7\t38"
    }))
    .unwrap();
    s.run_analysis(json!({"op":"createAnalysis","title":"Unfinished curve","source":"t1",
        "operation":"xy.nonlinear_regression",
        "options":{"model":"fourPL","xScale":"log","objective":"leastSquares","intervals":"profile"}
    }))
    .unwrap();
    let job = s.claim_analysis_jobs(1).remove(0);
    let request = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
    let mut worker = WorkerSupervisor::new(discover_worker());
    let out = worker
        .execute_job(&request, &CancelToken::new(), |_| {})
        .unwrap();
    worker.shutdown();
    assert!(out.warnings.iter().any(|w| format!("{w:?}").contains("openInterval")));
    let top = &out.tabs[0].scalars["a"]["parameters"]["Top"];
    assert!(top["ciUpper"].is_null() && top["open"] == "no upper limit");
    assert!((top["ciLower"].as_f64().unwrap() - 44.1189).abs() < 1e-3);
}

#[test]
fn incomplete_or_invalid_settings_are_refused_before_computing() {
    use compute::{prepare_job_request, DEFAULT_MEMORY_BUDGET};
    use engine::Session;
    let mut worker = WorkerSupervisor::new(discover_worker());
    let schema = json!({"kind":"column","columns":[{"id":"a","title":"A"},{"id":"b","title":"B"}]});
    for (options, field) in [
        (json!({"testType":"unpaired","columns":["a","b"],"confidenceLevel":0.95}), "tail"),
        (json!({"testType":"oneSample","tail":"twoSided","confidenceLevel":0.95}), "hypotheticalMean"),
        (json!({"testType":"welch","columns":["a","a"],"tail":"twoSided","confidenceLevel":0.95}), "columns"),
        (json!({"testType":"welch","columns":["a","b"],"tail":"twoSided","confidenceLevel":95}), "confidenceLevel"),
        (json!({"testType":"welch","columns":["a","b"],"tail":"twoSided","confidenceLevel":0.95,"x":1}), "x"),
    ] {
        let mut s = Session::default();
        s.dispatch(json!({"op":"create","title":"T","rows":3,"schema":schema})).unwrap();
        s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":"1\t4\n2\t5\n3\t7"})).unwrap();
        s.dispatch(json!({"op":"createAnalysis","source":"t1","operation":"column.ttest","options":options})).unwrap();
        let job = s.claim_analysis_jobs(1).remove(0);
        let request = prepare_job_request(&job, DEFAULT_MEMORY_BUDGET).unwrap();
        match worker.execute_job(&request, &CancelToken::new(), |_| {}) {
            Err(ComputeError::Application(error)) => {
                assert_eq!(error.code, ERR_INVALID_INPUTS);
                assert_eq!(error.data.unwrap()["field"], field);
            }
            other => panic!("{field} was not refused: {other:?}"),
        }
    }
    worker.shutdown();
}
