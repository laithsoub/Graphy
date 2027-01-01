use super::*;
fn columns() -> Json {
    json!({"kind":"column","columns":[{"id":"a","title":"A"},{"id":"b","title":"B"}]})
}
fn setup(schema: Json) -> Session {
    let mut s = Session::default();
    s.dispatch(json!({"op":"create","schema":schema,"title":"Test","rows":2}))
        .unwrap();
    s
}
fn paste(s: &mut Session, t: &str) -> Fallible<Json> {
    s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":t}))
}
fn rect(op: &str) -> Json {
    json!({"op":op,"id":"t1","rect":{"r":0,"c":0,"w":2,"h":2}})
}
#[test]
fn tsv_is_atomic() {
    let mut s = setup(columns());
    paste(&mut s, "0\t1\r\n2\t\r\n").unwrap();
    assert_eq!(s.dispatch(rect("copy")).unwrap(), "0\t1\r\n2\t");
    let before = s.state();
    for invalid in ["4\t2\n3\tNaN", "inf", "3\t2\t0", "1\t2\n3"] {
        assert!(paste(&mut s, invalid).is_err());
        assert_eq!(s.state(), before);
    }
    assert_eq!(s.dispatch(rect("copy")).unwrap(), "0\t1\r\n2\t");
}
#[test]
fn undo_keeps_values_flags_and_dimensions() {
    let mut s = setup(columns());
    paste(&mut s, "1\t2\n3\t\n4\t5").unwrap();
    let excluded = s.dispatch(rect("exclude")).unwrap();
    assert_eq!(
        excluded["document"]["nodes"][0]["payload"]["table"]["rowCount"],
        3
    );
    assert_eq!(
        s.dispatch(rect("tile")).unwrap(),
        json!([[["1", true], ["2", true]], [["3", true], ["", false]]])
    );
    assert!(s.current("t1", 3));
    s.dispatch(json!({"op":"undo"})).unwrap();
    assert!(!s.current("t1", 3));
    assert_eq!(s.dispatch(rect("tile")).unwrap()[0][0], json!(["1", false]));
    s.dispatch(json!({"op":"undo"})).unwrap();
    assert_eq!(s.active.table("t1").unwrap().row_count, 2);
    s.dispatch(json!({"op":"redo"})).unwrap();
    s.dispatch(json!({"op":"redo"})).unwrap();
    let file = s.active.file().unwrap();
    let restored = Snapshot::open(&file).unwrap();
    assert_eq!(restored.file().unwrap(), file);
    s.dispatch(json!({"op":"undo"})).unwrap();
    paste(&mut s, "0").unwrap();
    assert!(s.redo.is_empty())
}
#[test]
fn schema_constraints_and_date_round_trip() {
    let xy = json!({"kind":"xy","x":{"id":"x","title":"Date","scale":"date"},"y":[{"id":"a","title":"A","values":{"mode":"replicates","count":2}}]});
    let mut s = setup(xy);
    assert!(paste(&mut s, "2023-02-29\t1\t2").is_err());
    paste(&mut s, "2024-02-29\t1\t2").unwrap();
    assert_eq!(s.dispatch(rect("tile")).unwrap()[0][0][0], "2024-02-29");
    let grouped = json!({"kind":"grouped","rowFactor":{"id":"label","title":"Group"},"groups":[{"id":"a","title":"A","values":{"mode":"replicates","count":2}}]});
    let mut s = setup(grouped.clone());
    paste(&mut s, "Baseline\t2\t3").unwrap();
    s.dispatch(rect("exclude")).unwrap();
    assert_eq!(
        s.dispatch(rect("tile")).unwrap()[0][0],
        json!(["Baseline", false])
    );
    let mut bad = grouped;
    bad["groups"][0]["values"]["count"] = json!(513);
    assert!(s
        .dispatch(json!({"op":"create","schema":bad,"title":"bad","rows":10}))
        .is_err())
}
#[test]
fn sparse_maximum_width() {
    let groups: Vec<_> = (0..2048)
        .map(|i| json!({"id":i.to_string(),"title":"A","values":{"mode":"replicates","count":512}}))
        .collect();
    let mut s =
        setup(json!({"kind":"grouped","rowFactor":{"id":"row","title":"Row"},"groups":groups}));
    s.dispatch(json!({"op":"edit","id":"t1","r":16777215,"c":1048576,"text":"3.5"}))
        .unwrap();
    assert_eq!(s.active.stores["t1"].populated().count(), 1);
    assert_eq!(
        s.dispatch(json!({"op":"tile","id":"t1","rect":{"r":16777215,"c":1048576,"w":1,"h":1}}))
            .unwrap(),
        json!([[["3.5", false]]])
    )
}
#[test]
fn graph_orders_joins_and_rejects_cycles() {
    let node = |id: &str, from: &[&str]| DagNode {
        id: id.into(),
        title: id.into(),
        payload: Payload::Graph {
            definition: id.into(),
        },
        inputs: from
            .iter()
            .map(|x| Input {
                slot: x.to_string(),
                source: x.to_string(),
                output: vec![],
            })
            .collect(),
    };
    let mut nodes = vec![
        node("join", &["b", "c"]),
        node("a", &[]),
        node("b", &["a"]),
        node("c", &["a"]),
        node("other", &[]),
    ];
    assert_eq!(
        Dag::compile(&nodes).unwrap().affected("a"),
        vec!["a", "b", "c", "join"]
    );
    nodes[1] = node("a", &["join"]);
    assert!(Dag::compile(&nodes).is_err());
    nodes[1] = node("a", &["missing"]);
    assert!(Dag::compile(&nodes).is_err());
}
#[test]
fn invalid_file_does_not_replace_project() {
    let mut s = setup(columns());
    let mut bad: Json = serde_json::from_str(&s.active.file().unwrap()).unwrap();
    bad["cells"]["t1"] = json!([[0, 99, "7", false]]);
    assert!(s
        .dispatch(json!({"op":"open","text":bad.to_string()}))
        .is_err());
    assert_eq!(s.active.doc.nodes.len(), 1);
    assert_eq!(s.revision, 1)
}

#[test]
fn staggered_jobs_wait_for_both_parents_and_supersede_old_completions() {
    use scheduler::Status;
    let mut s = setup(columns());
    let downstream = |id: &str, from: &[&str]| DagNode {
        id: id.into(),
        title: id.into(),
        payload: Payload::Graph {
            definition: id.into(),
        },
        inputs: from
            .iter()
            .map(|x| Input {
                slot: x.to_string(),
                source: x.to_string(),
                output: vec![],
            })
            .collect(),
    };
    s.active.doc.nodes.extend([
        downstream("left", &["t1"]),
        downstream("right", &["t1"]),
        downstream("join", &["left", "right"]),
        downstream("layout", &["join"]),
    ]);
    paste(&mut s, "2").unwrap();
    let old = s.scheduler.claim(&s.active.doc.nodes, 1).remove(0);
    paste(&mut s, "3").unwrap();
    assert!(!s.scheduler.finish(&old, true));
    let batch = s.scheduler.claim(&s.active.doc.nodes, 2);
    assert_eq!(batch.len(), 2);
    assert!(s.scheduler.finish(&batch[0], true));
    assert!(!s.scheduler.finish(&batch[0], true));
    assert!(s.scheduler.claim(&s.active.doc.nodes, 2).is_empty());
    assert!(s.scheduler.finish(&batch[1], false));
    assert!(s.scheduler.claim(&s.active.doc.nodes, 2).is_empty());
    assert_eq!(s.scheduler.status("layout"), Some(Status::Blocked));
    s.dispatch(json!({"op":"undo"})).unwrap();
    for job in s.scheduler.claim(&s.active.doc.nodes, 2) {
        assert!(s.scheduler.finish(&job, true))
    }
    let join = s.scheduler.claim(&s.active.doc.nodes, 2);
    assert_eq!(join.len(), 1);
    assert_eq!(join[0].id, "join");
    assert!(s.scheduler.finish(&join[0], true));
    assert_eq!(s.scheduler.claim(&s.active.doc.nodes, 2)[0].id, "layout");
}

#[test]
fn analysis_lifecycle_delete_protection_and_v1_v2_migration() {
    let mut s = setup(columns());
    paste(&mut s, "10\t15\n30\t17\n14\t").unwrap();
    // Save as legacy v1 file (no fileVersion field) and verify migration
    let mut v1_json: Json = serde_json::from_str(&s.active.file().unwrap()).unwrap();
    v1_json.as_object_mut().unwrap().remove("fileVersion");
    s.dispatch(json!({"op": "open", "text": v1_json.to_string()}))
        .unwrap();
    assert_eq!(s.active.row_indices["t1"].row_id(0).as_deref(), Some("r1"));

    // Create column.describe analysis
    let state = s
        .dispatch(json!({
            "op": "createAnalysis",
            "source": "t1",
            "operation": "column.describe",
            "options": { "confidenceLevel": 0.95 }
        }))
        .unwrap();
    // Analysis node + 1 Result tab node added
    assert_eq!(state["document"]["nodes"].as_array().unwrap().len(), 3);
    assert!(s.has_dirty_analyses());

    // Incompatible schema rejected (xy.linear_regression on Column table)
    assert!(s
        .dispatch(json!({
            "op": "createAnalysis",
            "source": "t1",
            "operation": "xy.linear_regression"
        }))
        .is_err());

    // Deleting referenced data table without cascade must fail
    assert!(s.dispatch(json!({"op": "delete", "id": "t1"})).is_err());

    // Claim job, publish result, verify v2 save & open round-trip preserves cache
    let jobs = s.claim_analysis_jobs(1);
    assert_eq!(jobs.len(), 1);
    let receipt = jobs[0].receipt.clone();
    let published = s.publish_job_success(
        &receipt,
        vec![ResultTabData {
            id: "summary".into(),
            title: "Summary".into(),
            scalars: BTreeMap::from([("a".into(), json!({"n": 3, "mean": 18.0}))]),
            tables: vec![],
            attachment: None,
        }],
        vec![],
        Provenance {
            operation: "column.describe".into(),
            operation_version: 1,
            options: json!({"confidenceLevel": 0.95}),
            input_fingerprint: "abc123".into(),
            worker_build_id: "test".into(),
            python_version: "3.12.0".into(),
            packages: BTreeMap::new(),
            seed: None,
        },
    );
    assert!(published);
    assert!(!s.has_dirty_analyses());

    let saved_v2 = s.active.file().unwrap();
    let old_token = s.session_token().to_owned();
    s.dispatch(json!({"op": "open", "text": saved_v2})).unwrap();
    assert_ne!(s.session_token(), old_token, "reopening allocates new session token");
    assert!(!s.has_dirty_analyses(), "valid cache stays clean on reload");

    // Re-publishing old receipt against new session token must be rejected
    assert!(!s.publish_job_success(
        &receipt,
        vec![],
        vec![],
        Provenance {
            operation: "column.describe".into(),
            operation_version: 1,
            options: json!({}),
            input_fingerprint: "old".into(),
            worker_build_id: "test".into(),
            python_version: "3.12.0".into(),
            packages: BTreeMap::new(),
            seed: None,
        },
    ));

    // Cascading delete of data table removes its analysis and result tabs atomically
    s.dispatch(json!({"op": "delete", "id": "t1", "cascade": true}))
        .unwrap();
    assert!(s.active.doc.nodes.is_empty());
    assert!(s.active.definitions.is_empty());
    assert!(s.active.caches.is_empty());

    // Undo restores data table, analysis, and result tabs together
    s.dispatch(json!({"op": "undo"})).unwrap();
    assert_eq!(s.active.doc.nodes.len(), 3);
}

#[test]
fn graph_lifecycle_hooks_brackets_and_v2_round_trip() {
    let mut s = setup(columns());
    paste(&mut s, "10\t22\n12\t25\n14\t28\n16\t31").unwrap();

    // Create an analysis and publish a summary result with scalar + comparison outputs
    s.dispatch(json!({
        "op": "createAnalysis",
        "source": "t1",
        "operation": "column.ttest",
        "options": {}
    }))
    .unwrap();
    let res_id = s
        .active
        .doc
        .nodes
        .iter()
        .find(|n| matches!(&n.payload, Payload::Result { tab } if tab == "summary"))
        .unwrap()
        .id
        .clone();
    let jobs = s.claim_analysis_jobs(1);
    assert_eq!(jobs.len(), 1);
    assert!(s.publish_job_success(
        &jobs[0].receipt,
        vec![ResultTabData {
            id: "summary".into(),
            title: "Summary".into(),
            scalars: BTreeMap::from([(
                "test".into(),
                json!({
                    "columnA": "A",
                    "columnB": "B",
                    "pValue": 0.0021,
                    "stars": "**",
                    "difference": 13.5,
                }),
            )]),
            tables: vec![],
            attachment: None,
        }],
        vec![],
        Provenance {
            operation: "column.ttest".into(),
            operation_version: 1,
            options: json!({}),
            input_fingerprint: "fp".into(),
            worker_build_id: "test".into(),
            python_version: "3.12.0".into(),
            packages: BTreeMap::new(),
            seed: None,
        },
    ));

    // Create a Graph linked to t1
    let st = s
        .dispatch(json!({
            "op": "createGraph",
            "source": "t1",
            "plotType": "violin",
            "title": "Comparison plot"
        }))
        .unwrap();
    let gnode = st["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["payload"]["kind"] == "graph")
        .unwrap();
    let gid = gnode["id"].as_str().unwrap().to_owned();
    assert_eq!(st["nodeStates"][&gid]["status"], "clean");

    // Fetch graph data and verify points, KDE violin summary, and available results
    let payload = s
        .dispatch(json!({"op": "getGraphData", "id": &gid}))
        .unwrap();
    assert_eq!(payload["series"].as_array().unwrap().len(), 2);
    assert_eq!(
        payload["series"][0]["points"].as_array().unwrap().len(),
        4
    );
    assert_eq!(payload["series"][0]["points"][0]["row"], 0);
    assert_eq!(payload["series"][0]["points"][0]["col"], 0);
    assert!(!payload["series"][0]["groups"][0]["summary"]["kde"]
        .as_array()
        .unwrap()
        .is_empty());
    assert_eq!(payload["availableResults"].as_array().unwrap().len(), 2);

    // Update graph with log10 Y-axis, axis break, DAG scalar hook, and significance bracket
    let mut def: GraphDefinition =
        serde_json::from_value(payload["definition"].clone()).unwrap();
    def.y_axis.scale = AxisScale::Log10;
    def.y_axis.breaks = vec![AxisBreak {
        start: 18.0,
        end: 21.0,
        gap_pt: 10.0,
    }];
    def.scalar_hooks = vec![ScalarHookSpec {
        id: "h1".into(),
        slot: "hook_1".into(),
        label_prefix: "p = ".into(),
        precision: 4,
        x_frac: 0.7,
        y_frac: 0.15,
    }];
    def.brackets = vec![SignificanceBracketSpec {
        id: "b1".into(),
        group_a: 0,
        group_b: 1,
        label: "ns".into(),
        y_offset_pt: 20.0,
        result_slot: Some("bracket_1".into()),
        comparison_key: Some("test".into()),
        series_a: None,
        series_b: None,
    }];

    s.dispatch(json!({
        "op": "updateGraph",
        "id": &gid,
        "definition": def,
        "inputs": [
            {"slot": "points", "source": "t1", "output": []},
            {"slot": "hook_1", "source": &res_id, "output": ["scalars", "test", "pValue"]},
            {"slot": "bracket_1", "source": &res_id, "output": ["scalars", "test"]}
        ]
    }))
    .unwrap();

    let updated = s
        .dispatch(json!({"op": "getGraphData", "id": &gid}))
        .unwrap();
    assert_eq!(updated["resolvedHooks"][0]["formattedValue"], "0.0021");
    assert_eq!(updated["resolvedHooks"][0]["stale"], false);
    assert_eq!(updated["resolvedBrackets"][0]["label"], "**");
    assert_eq!(updated["resolvedBrackets"][0]["pValue"], 0.0021);

    // Invalid log axis min <= 0 must be rejected atomically
    let mut bad_def: GraphDefinition =
        serde_json::from_value(updated["definition"].clone()).unwrap();
    bad_def.y_axis.min = Some(-5.0);
    assert!(s
        .dispatch(json!({"op": "updateGraph", "id": &gid, "definition": bad_def}))
        .is_err());

    // Editing source table marks linked analysis and graph dirty, and hooks/brackets stale
    paste(&mut s, "11\t22").unwrap();
    let stale_payload = s
        .dispatch(json!({"op": "getGraphData", "id": &gid}))
        .unwrap();
    assert_eq!(stale_payload["status"], "dirty");
    assert_eq!(stale_payload["resolvedHooks"][0]["stale"], true);
    assert_eq!(stale_payload["resolvedBrackets"][0]["stale"], true);

    // Save & reopen v2 round-trip preserves graph definitions, hooks, brackets, and breaks
    let saved = s.active.file().unwrap();
    s.dispatch(json!({"op": "open", "text": saved})).unwrap();
    let reopened = s
        .dispatch(json!({"op": "getGraphData", "id": &gid}))
        .unwrap();
    assert_eq!(reopened["definition"]["plotType"], "violin");
    assert_eq!(reopened["definition"]["yAxis"]["scale"], "log10");
    assert_eq!(
        reopened["definition"]["yAxis"]["breaks"]
            .as_array()
            .unwrap()
            .len(),
        1
    );

    // Deleting the analysis without cascade must fail because the graph references its Result node
    assert!(s.dispatch(json!({"op": "delete", "id": &res_id})).is_err());
    // Deleting the graph itself succeeds and frees the graph definition
    s.dispatch(json!({"op": "delete", "id": &gid})).unwrap();
    assert!(s.active.graph_definitions.is_empty());
    // Undo restores the graph cleanly
    s.dispatch(json!({"op": "undo"})).unwrap();
    assert_eq!(s.active.graph_definitions.len(), 1);
}

#[test]
fn pzfx_import_oneway_xy_twoway_and_exclusions() {
    let xml = r#"<?xml version="1.0" encoding="UTF-8"?>
<GraphPadPrismFile xmlns="http://graphpad.com/prism/Prism.htm" PrismXMLVersion="5.00">
<TableSequence>
  <Ref ID="TableB"/>
  <Ref ID="TableA"/>
  <Ref ID="TableC"/>
</TableSequence>
<Table ID="TableA" XFormat="numbers" YFormat="replicates" Replicates="2" TableType="XY" EVFormat="AsteriskAfterNumber">
  <Title>Dose &amp; Response</Title>
  <XColumn><Title>Dose</Title><Subcolumn><d>0</d><d>1</d><d>10</d></Subcolumn></XColumn>
  <YColumn><Title>Drug A</Title>
    <Subcolumn><d>3.5</d><d>12.0*</d><d>45.2</d></Subcolumn>
    <Subcolumn><d>3.8</d><d>11.5</d><d/></Subcolumn>
  </YColumn>
</Table>
<Table ID="TableB" XFormat="none" TableType="OneWay" EVFormat="AsteriskAfterNumber">
  <Title>Column Study</Title>
  <YColumn><Title>Control</Title><Subcolumn><d>10</d><d Excluded="1">99</d><d>12</d></Subcolumn></YColumn>
  <YColumn><Title><TextAlign Align="Right">Treated D14</TextAlign></Title><Subcolumn><d>21.5</d><d>23.0</d></Subcolumn></YColumn>
</Table>
<Table ID="TableC" XFormat="none" YFormat="replicates" Replicates="2" TableType="TwoWay">
  <Title>Time Course</Title>
  <RowTitlesColumn><Subcolumn><d>Day 0</d><d>Day 7</d></Subcolumn></RowTitlesColumn>
  <YColumn><Title>WT</Title>
    <Subcolumn><d>5.1</d><d>6.2</d></Subcolumn>
    <Subcolumn><d>5.3</d><d>6.4</d></Subcolumn>
  </YColumn>
</Table>
<Template xmlns:dt="urn:schemas-microsoft-com:datatypes" dt:dt="bin.base64">AAAA====</Template>
</GraphPadPrismFile>"#;

    let mut s = Session::default();
    let st = s
        .dispatch(json!({"op": "open", "text": xml, "title": "Synthetic Prism"}))
        .unwrap();
    assert_eq!(st["document"]["title"], "Synthetic Prism");
    let nodes = st["document"]["nodes"].as_array().unwrap();
    assert_eq!(nodes.len(), 3);
    // TableSequence order: TableB -> TableA -> TableC
    assert_eq!(nodes[0]["title"], "Column Study");
    assert_eq!(nodes[0]["payload"]["table"]["schema"]["kind"], "column");
    assert_eq!(
        nodes[0]["payload"]["table"]["schema"]["columns"][1]["title"],
        "Treated D14"
    );
    assert_eq!(nodes[1]["title"], "Dose & Response");
    assert_eq!(nodes[1]["payload"]["table"]["schema"]["kind"], "xy");
    assert_eq!(nodes[2]["title"], "Time Course");
    assert_eq!(nodes[2]["payload"]["table"]["schema"]["kind"], "grouped");

    // Verify excluded cell via Excluded="1" on TableB (t1) row 1, col 0
    let tile_b = s
        .dispatch(json!({"op":"tile","id":"t1","rect":{"r":0,"c":0,"h":3,"w":2}}))
        .unwrap();
    assert_eq!(tile_b[1][0], json!(["99", true]));
    assert_eq!(tile_b[0][1], json!(["21.5", false]));

    // Verify asterisk exclusion on TableA (t2) row 1, col 1
    let tile_a = s
        .dispatch(json!({"op":"tile","id":"t2","rect":{"r":0,"c":0,"h":3,"w":3}}))
        .unwrap();
    assert_eq!(tile_a[1][1], json!(["12", true]));
    assert_eq!(tile_a[2][2], json!(["", false]));

    // Verify row titles on TableC (t3)
    let tile_c = s
        .dispatch(json!({"op":"tile","id":"t3","rect":{"r":0,"c":0,"h":2,"w":3}}))
        .unwrap();
    assert_eq!(tile_c[0][0], json!(["Day 0", false]));
    assert_eq!(tile_c[1][0], json!(["Day 7", false]));
    assert_eq!(tile_c[1][2], json!(["6.4", false]));

    // Verify the imported project saves and reopens cleanly as .graphy v2
    let saved = s.active.file().unwrap();
    s.dispatch(json!({"op": "open", "text": saved})).unwrap();
    assert_eq!(s.active.doc.nodes.len(), 3);
}

#[test]
fn variable_rename_keeps_graph_bindings_and_rejects_ambiguous_names() {
    let mut s = setup(json!({"kind":"multipleVariables","columns":[
        {"id":"a","title":"A","role":"continuous"},
        {"id":"b","title":"B","role":"continuous"}
    ]}));
    let st = s
        .dispatch(json!({"op":"createGraph","source":"t1"}))
        .unwrap();
    let gid = &st["document"]["nodes"][1]["id"];
    let mut def = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap()["definition"].clone();
    def["yAxis"]["title"] = json!("Custom");
    s.dispatch(json!({"op":"updateGraph","id":gid,"definition":def}))
        .unwrap();
    assert!(s
        .dispatch(json!({"op":"rename","id":"t1","column":"a","title":"B"}))
        .is_err());
    for (column, title) in [("a", "New A"), ("b", "New B")] {
        s.dispatch(json!({"op":"rename","id":"t1","column":column,"title":title}))
            .unwrap();
    }
    let g = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
    assert_eq!(g["definition"]["variableAxes"], json!(["a", "b"]));
    assert_eq!(g["definition"]["xAxis"]["title"], "New A");
    assert_eq!(g["definition"]["yAxis"]["title"], "Custom");
    assert_eq!(g["series"][0]["title"], "New B");
}

fn cases() -> Session {
    setup(json!({"kind":"multipleVariables","columns":[
        {"id":"a","title":"A","role":"continuous"},
        {"id":"b","title":"B","role":"continuous"},
        {"id":"c","title":"C","role":"categorical"}]}))
}
fn calculate(s: &mut Session, title: &str, formula: Json) {
    s.dispatch(json!({"op":"setFormula","id":"t1","title":title,"formula":formula}))
        .unwrap();
}
fn derived(s: &mut Session, h: usize, w: usize) -> Json {
    s.dispatch(json!({"op":"tile","id":"t1","rect":{"r":0,"c":3,"w":w,"h":h}}))
        .unwrap()
}
#[test]
fn formulas_recalculate_and_round_trip_only_raw_cells() {
    let mut s = cases();
    paste(&mut s, "100\t10\n8\t0\n3\t\n-2\t1").unwrap();
    calculate(
        &mut s,
        "Ratio",
        json!({"kind":"ratio","source":"a","other":"b"}),
    );
    calculate(&mut s, "Log", json!({"kind":"log10","source":"calc4"}));
    assert_eq!(
        derived(&mut s, 4, 2),
        json!([
            [["10", false], ["1", false]],
            [["#DIV/0!", false], ["", false]],
            [["", false], ["", false]],
            [["-2", false], ["#DOMAIN!", false]]
        ])
    );
    assert_eq!(
        s.dispatch(json!({"op":"copy","id":"t1","rect":{"r":1,"c":3,"w":2,"h":1}}))
            .unwrap(),
        "\t"
    );
    s.dispatch(json!({"op":"rename","id":"t1","column":"b","title":"Mass"}))
        .unwrap();
    s.dispatch(json!({"op":"exclude","id":"t1","rect":{"r":0,"c":1,"w":1,"h":1}}))
        .unwrap();
    assert_eq!(derived(&mut s, 1, 2), json!([[["10", true], ["1", true]]]));
    paste(&mut s, "1000").unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][1], json!(["2", true]));
    s.dispatch(json!({"op":"undo"})).unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][1], json!(["1", true]));
    s.dispatch(json!({"op":"redo"})).unwrap();
    let saved = s.active.file().unwrap();
    let mut file: Json = serde_json::from_str(&saved).unwrap();
    assert_eq!(file["fileVersion"], 3);
    assert_eq!(file["cells"]["t1"].as_array().unwrap().len(), 7);
    s.dispatch(json!({"op":"open","text":saved})).unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][1], json!(["2", true]));
    file["fileVersion"] = json!(2);
    assert!(Snapshot::open(&file.to_string()).is_err());
    file["fileVersion"] = json!(3);
    file["cells"]["t1"][0] = json!([0, 3, "99", false]);
    assert!(Snapshot::open(&file.to_string()).is_err());
    s.dispatch(json!({"op":"clear","id":"t1","rect":{"r":0,"c":0,"w":2,"h":1}}))
        .unwrap();
    assert_eq!(derived(&mut s, 1, 2), json!([[["", false], ["", false]]]));
}

#[test]
fn aggregate_formulas_recompute_other_rows_and_follow_exclusions() {
    let mut s = cases();
    paste(&mut s, "1\n2\n3").unwrap();
    calculate(&mut s, "Percent", json!({"kind":"normalize","source":"a"}));
    calculate(&mut s, "Z", json!({"kind":"standardize","source":"a"}));
    calculate(
        &mut s,
        "Flag",
        json!({"kind":"threshold","source":"calc4","cutoff":50,"below":-1,"otherwise":1}),
    );
    let v = derived(&mut s, 3, 3);
    assert_eq!(v[1][0][0], "50");
    assert_eq!(v[1][2][0], "1");
    for i in 0..3 {
        assert!(
            (v[i][1][0].as_str().unwrap().parse::<f64>().unwrap() - (i as f64 - 1.)).abs() < 1e-12
        );
    }
    paste(&mut s, "2").unwrap();
    assert_eq!(derived(&mut s, 3, 3)[1][2][0], "-1");
    s.dispatch(json!({"op":"exclude","id":"t1","rect":{"r":2,"c":0,"w":1,"h":1}}))
        .unwrap();
    assert_eq!(derived(&mut s, 3, 3)[0][0][0], "#SCALE!");
    paste(&mut s, "1").unwrap();
    let v = derived(&mut s, 3, 3);
    assert_eq!(v[1][0][0], "100");
    assert_eq!(v[2][0], json!(["200", true]));
    assert_eq!(v[2][2], json!(["1", true]));
}

#[test]
fn calculation_edits_are_atomic_and_allow_forward_references() {
    let mut s = cases();
    paste(&mut s, "2\t3\tcat").unwrap();
    calculate(
        &mut s,
        "Sum",
        json!({"kind":"sum","source":"a","other":"b"}),
    );
    calculate(
        &mut s,
        "Product",
        json!({"kind":"product","source":"a","other":"b"}),
    );
    s.dispatch(json!({"op":"setFormula","id":"t1","column":"calc4","formula":{"kind":"difference","source":"calc5","other":"a"}})).unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][0][0], "4");
    paste(&mut s, "4").unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][0][0], "8");
    let before = s.active.file().unwrap();
    for (column, source) in [
        ("calc5", "calc4"),
        ("calc4", "calc4"),
        ("a", "b"),
        ("calc4", "unknown"),
        ("calc4", "c"),
    ] {
        assert!(s.dispatch(json!({"op":"setFormula","id":"t1","column":column,"formula":{"kind":"ln","source":source}})).is_err());
    }
    for op in ["exclude", "clear"] {
        assert!(s
            .dispatch(json!({"op":op,"id":"t1","rect":{"r":0,"c":0,"w":4,"h":1}}))
            .is_err());
    }
    assert!(paste(&mut s, "99\t22\tdog\t111").is_err());
    assert_eq!(s.active.file().unwrap(), before);
    paste(&mut s, "1e308").unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][1][0], "#NUM!");
}

#[test]
fn normalization_handles_extreme_ranges_and_tight_clusters() {
    let mut s = cases();
    paste(&mut s, "-1e308\n0\n1e308").unwrap();
    calculate(&mut s, "Percent", json!({"kind":"normalize","source":"a"}));
    calculate(&mut s, "Z", json!({"kind":"standardize","source":"a"}));
    let v = derived(&mut s, 3, 2);
    assert_eq!(v[1][0][0], "50");
    assert_eq!(v[2][1][0], "1");
    paste(
        &mut s,
        "10000000000000000\n10000000000000002\n10000000000000004",
    )
    .unwrap();
    assert_eq!(derived(&mut s, 3, 2)[1][1][0], "0");
}

#[test]
fn remove_only_unused_calculated_columns_and_preserve_ids() {
    let mut s = cases();
    paste(&mut s, "2\t3").unwrap();
    calculate(
        &mut s,
        "Sum",
        json!({"kind":"sum","source":"a","other":"b"}),
    );
    calculate(&mut s, "Log", json!({"kind":"ln","source":"calc4"}));
    calculate(
        &mut s,
        "Area",
        json!({"kind":"product","source":"a","other":"b"}),
    );
    let remove = |column: &str| json!({"op":"removeFormula","id":"t1","column":column});
    assert!(s.dispatch(remove("a")).is_err());
    assert!(s.dispatch(remove("calc4")).is_err());
    s.dispatch(remove("calc5")).unwrap();
    assert_eq!(derived(&mut s, 1, 2)[0][1][0], "6");
    s.dispatch(json!({"op":"undo"})).unwrap();
    assert_eq!(derived(&mut s, 1, 3)[0][2][0], "6");
    s.dispatch(json!({"op":"redo"})).unwrap();
    s.dispatch(json!({"op":"createAnalysis","source":"t1","title":"Relations","operation":"variables.correlation","options":{"columns":["a","calc6"],"method":"pearson"}})).unwrap();
    assert!(s.dispatch(remove("calc6")).is_err());
    s.dispatch(remove("calc4")).unwrap();
    paste(&mut s, "3").unwrap();
    assert_eq!(derived(&mut s, 1, 1)[0][0][0], "9");
}

#[test]
fn nested_schema_wrangling_simulation_and_cox_formula_guard() {
    let mut s = Session::default();
    // 1. Nested schema + Graph data resolution + Save/Open round-trip
    s.dispatch(json!({
        "op": "create",
        "title": "Biopsies",
        "rows": 32,
        "schema": {
            "kind": "nested",
            "groups": [
                {"id": "g0", "title": "Control", "values": {"mode": "replicates", "count": 2}},
                {"id": "g1", "title": "Drug", "values": {"mode": "replicates", "count": 2}}
            ]
        }
    }))
    .unwrap();
    s.dispatch(json!({
        "op": "paste",
        "id": "t1",
        "r": 0,
        "c": 0,
        "text": "10\t12\t20\t22\n11\t13\t21\t24"
    }))
    .unwrap();
    s.dispatch(json!({"op": "createGraph", "source": "t1"})).unwrap();
    let g_id = s.state()["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["payload"]["kind"] == "graph")
        .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let g_data = s.dispatch(json!({"op": "getGraphData", "id": g_id})).unwrap();
    assert_eq!(g_data["series"].as_array().unwrap().len(), 2);
    assert_eq!(g_data["series"][0]["points"].as_array().unwrap().len(), 4);

    // 2. Transform, Filter, Reshape (Wide->Long->Wide), and Undo/Redo
    s.dispatch(json!({
        "op": "transformTable",
        "source": "t1",
        "title": "Log10 Biopsies",
        "kind": "log10",
        "target": "all",
        "inPlace": false
    }))
    .unwrap();
    let log_id = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let t_cell = s
        .dispatch(json!({"op": "tile", "id": log_id, "rect": {"r": 0, "c": 0, "h": 1, "w": 1}}))
        .unwrap();
    assert!((t_cell[0][0][0].as_str().unwrap().parse::<f64>().unwrap() - 1.0).abs() < 1e-9);

    s.dispatch(json!({
        "op": "reshapeTable",
        "source": "t1",
        "title": "Stacked Biopsies",
        "mode": "wideToLong"
    }))
    .unwrap();
    let long_id = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let long_node = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap().clone();
    assert_eq!(long_node["payload"]["table"]["schema"]["kind"], "multipleVariables");

    s.dispatch(json!({
        "op": "filterTable",
        "source": long_id,
        "title": "High Values",
        "matchAll": true,
        "rules": [{"column": 2, "op": "gte", "value": "20"}]
    }))
    .unwrap();
    let filt_id = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let filt_rows = s
        .dispatch(json!({"op": "tile", "id": filt_id, "rect": {"r": 0, "c": 0, "h": 6, "w": 3}}))
        .unwrap();
    assert_eq!(filt_rows[0][0][0], "Drug");
    assert_eq!(filt_rows[3][0][0], "Drug");
    assert_eq!(filt_rows[4][0][0], "");

    s.dispatch(json!({
        "op": "reshapeTable",
        "source": long_id,
        "title": "Unstacked Biopsies",
        "mode": "longToWide",
        "groupCol": 0,
        "valueCol": 2
    }))
    .unwrap();
    let wide_node = s.state()["document"]["nodes"].as_array().unwrap().last().unwrap().clone();
    assert_eq!(wide_node["payload"]["table"]["schema"]["kind"], "column");

    // 3. Deterministic Simulation across all 4 modes
    for kind in ["xyCurve", "columnSamples", "nestedSamples", "survivalCohort"] {
        s.dispatch(json!({
            "op": "simulateData",
            "title": format!("Sim {kind}"),
            "kind": kind,
            "seed": 123,
            "nPoints": 8,
            "replicates": 2,
            "groups": 2,
            "noiseSd": 1.5
        }))
        .unwrap();
    }
    let saved = s.dispatch(json!({"op": "save"})).unwrap();
    let mut reopened = Session::default();
    reopened
        .dispatch(json!({"op": "open", "text": saved.as_str().unwrap()}))
        .unwrap();
    assert_eq!(
        reopened.state()["document"]["nodes"].as_array().unwrap().len(),
        s.state()["document"]["nodes"].as_array().unwrap().len()
    );

    // 4. Cox formula delete protection (time & event options)
    let mut mv = cases();
    paste(&mut mv, "10\t2\n20\t5\n30\t8").unwrap();
    calculate(
        &mut mv,
        "HighB",
        json!({"kind": "threshold", "source": "b", "cutoff": 4.0, "below": 0.0, "otherwise": 1.0}),
    );
    mv.dispatch(json!({
        "op": "createAnalysis",
        "source": "t1",
        "title": "Cox Model",
        "operation": "variables.cox",
        "options": {"time": "a", "event": "calc4", "columns": ["b"]}
    }))
    .unwrap();
    assert!(mv
        .dispatch(json!({"op": "removeFormula", "id": "t1", "column": "calc4"}))
        .is_err());
}

#[test]
fn pzfx_import_nested_survival_contingency_and_parts() {
    let xml = r#"<?xml version="1.0" encoding="UTF-8"?>
<GraphPadPrismFile PrismXMLVersion="5.00">
  <Table ID="Table0" TableType="Nested" YFormat="replicates" Replicates="2">
    <Title>Nested Assay</Title>
    <YColumn><Title>Ctrl</Title><Subcolumn><d>1</d><d>2</d></Subcolumn><Subcolumn><d>3</d><d>4</d></Subcolumn></YColumn>
    <YColumn><Title>Drug</Title><Subcolumn><d>5</d><d>6</d></Subcolumn><Subcolumn><d>7</d><d>8</d></Subcolumn></YColumn>
  </Table>
  <Table ID="Table1" TableType="Survival" XFormat="numbers">
    <Title>KM Study</Title>
    <XColumn><Title>Days</Title><Subcolumn><d>5</d><d>12</d></Subcolumn></XColumn>
    <YColumn><Title>Control</Title><Subcolumn><d>1</d><d>0</d></Subcolumn></YColumn>
    <YColumn><Title>Treated</Title><Subcolumn><d>0</d><d>1</d></Subcolumn></YColumn>
  </Table>
  <Table ID="Table2" TableType="Contingency">
    <Title>Counts</Title>
    <RowTitlesColumn><Title>Arm</Title><Subcolumn><d>A</d><d>B</d></Subcolumn></RowTitlesColumn>
    <YColumn><Title>Yes</Title><Subcolumn><d>10</d><d>4</d></Subcolumn></YColumn>
    <YColumn><Title>No</Title><Subcolumn><d>5</d><d>12</d></Subcolumn></YColumn>
  </Table>
  <Table ID="Table3" TableType="PartsOfWhole">
    <Title>Shares</Title>
    <RowTitlesColumn><Title>Slice</Title><Subcolumn><d>Alpha</d><d>Beta</d></Subcolumn></RowTitlesColumn>
    <YColumn><Title>Fraction</Title><Subcolumn><d>40</d><d>60</d></Subcolumn></YColumn>
  </Table>
</GraphPadPrismFile>"#;
    let mut s = Session::default();
    s.dispatch(json!({"op": "open", "text": xml, "title": "Prism Phase4"}))
        .unwrap();
    let nodes = s.state()["document"]["nodes"].as_array().unwrap().clone();
    assert_eq!(nodes.len(), 4);
    assert_eq!(nodes[0]["payload"]["table"]["schema"]["kind"], "nested");
    assert_eq!(nodes[1]["payload"]["table"]["schema"]["kind"], "survival");
    assert_eq!(nodes[2]["payload"]["table"]["schema"]["kind"], "contingency");
    assert_eq!(nodes[3]["payload"]["table"]["schema"]["kind"], "partsOfWhole");
}

#[test]
fn layout_info_and_pipeline_are_live_and_atomic() {
    let mut s = setup(columns());
    paste(&mut s, "1\t2\n3\t4").unwrap();
    s.dispatch(json!({"op":"createAnalysis","source":"t1","operation":"column.describe",
        "options":{"confidenceLevel":0.95,"quartileMethod":"weibull"}}))
        .unwrap();
    let graph = s
        .dispatch(json!({"op":"createGraph","source":"t1","title":"Test graph"}))
        .unwrap();
    let id = graph["document"]["nodes"]
        .as_array()
        .unwrap()
        .last()
        .unwrap()["id"]
        .clone();
    let info=s.dispatch(json!({"op":"putSheet","title":"Notes","payload":{"kind":"info","notes":"Origin","constants":{"Batch":"27"}}})).unwrap();
    let infoid = info["document"]["nodes"]
        .as_array()
        .unwrap()
        .last()
        .unwrap()["id"]
        .clone();
    let mut layout = json!({"op":"putSheet","title":"Page","payload":{"kind":"layout","width":600,"height":800,"pages":1,"caption":"Batch {{Batch}}","info":infoid,"panels":[{"graph":id,"x":10,"y":12,"width":400,"height":300,"label":"A","page":0}]}});
    let st = s.dispatch(layout.clone()).unwrap();
    let page = st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].clone();
    assert_eq!(
        s.scheduler.status(page.as_str().unwrap()),
        Some(Status::Clean)
    );
    let before = s.active.file().unwrap();
    layout["payload"]["panels"][0]["x"] = json!(500);
    assert!(s.dispatch(layout).is_err());
    assert!(s.dispatch(json!({"op":"delete","id":id})).is_err());
    assert!(s.dispatch(json!({"op":"delete","id":infoid})).is_err());
    assert_eq!(s.active.file().unwrap(), before);
    let st = paste(&mut s, "9").unwrap();
    assert!(st["affected"].as_array().unwrap().contains(&page));
    let st=s.dispatch(json!({"op":"create","title":"Other","schema":columns(),"rows":3,"text":"8\t9\n10\t12"})).unwrap();
    let other = st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].clone();
    let st = s
        .dispatch(json!({"op":"copyPipeline","source":"t1","target":other}))
        .unwrap();
    let graphs = st["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|n| n["payload"]["kind"] == "graph")
        .collect::<Vec<_>>();
    assert_eq!(graphs.len(), 2);
    let dest = &graphs[1]["id"];
    assert_eq!(graphs[1]["inputs"][0]["source"], other);
    let gd = s.dispatch(json!({"op":"getGraphData","id":dest})).unwrap();
    assert_eq!(gd["series"][0]["points"][0]["y"], 8.);
    let mut style = gd["definition"].clone();
    style["fontSizePt"] = json!(18);
    s.dispatch(json!({"op":"updateGraph","id":dest,"definition":style}))
        .unwrap();
    s.dispatch(json!({"op":"copyStyle","source":dest,"targets":[id]}))
        .unwrap();
    let styled = s.dispatch(json!({"op":"getGraphData","id":id})).unwrap();
    assert_eq!(styled["definition"]["fontSizePt"], 18.);
    assert_eq!(styled["definition"]["title"], "Test graph");
    let file = s.active.file().unwrap();
    assert_eq!(Snapshot::open(&file).unwrap().file().unwrap(), file);
    assert_eq!(s.claim_analysis_jobs(5).len(), 2);
}

#[test]
fn import_exports_only_committed_cells_and_rejects_bad_rows() {
    let mut s = Session::default();
    let mut cmd = json!({"op":"create","title":"Imported","schema":columns(),"rows":2,"text":"0\t1\n2\tbad\n"});
    assert!(s.dispatch(cmd.clone()).is_err());
    assert!(s.active.doc.nodes.is_empty());
    cmd["text"] = json!("0\t1\n2\t\n");
    s.dispatch(cmd).unwrap();
    let id = s.active.doc.nodes[0].id.clone();
    let result = s.dispatch(json!({"op":"tableValues","id":id})).unwrap();
    assert_eq!(result["values"], json!([[0.0, 1.0], [2.0, null]]));
    s.dispatch(json!({"op":"undo"})).unwrap();
    assert!(s.active.doc.nodes.is_empty());
}

#[test]
fn phase6_summary_subcolumns_validation_asymmetrical_errors_and_roundtrip() {
    let mut s = Session::default();
    // Summary subcolumns rejected on survival schema
    let bad_schema = json!({
        "kind": "survival",
        "x": {"id":"x","title":"Time","scale":"number"},
        "y": [{"id":"y1","title":"A","values":{"mode":"meanSdN"}}]
    });
    assert!(s.dispatch(json!({"op":"create","title":"Bad","schema":bad_schema,"rows":2})).is_err());

    // Valid Grouped MeanUpperLower table with asymmetrical errors
    let ul_schema = json!({
        "kind": "grouped",
        "rowFactor": {"id":"r","title":"Condition"},
        "groups": [
            {"id":"g1","title":"Drug","values":{"mode":"meanUpperLower"}}
        ]
    });
    let st = s.dispatch(json!({
        "op":"create",
        "title":"Summary UL",
        "schema":ul_schema,
        "rows":2,
        "text":"Ctrl\t10\t2.5\t1.0\nDose\t20\t4.0\t1.5"
    })).unwrap();
    let tid = st["document"]["nodes"][0]["id"].as_str().unwrap().to_string();

    // Negative +Error rejected by Nonnegative field constraint
    assert!(s.dispatch(json!({"op":"paste","id":tid,"r":0,"c":2,"text":"-1"})).is_err());

    // Graph data includes asymmetrical errorLow / errorHigh
    let gst = s.dispatch(json!({
        "op":"createGraph",
        "title":"UL Graph",
        "source":tid,
        "definition":{
            "kind":"bar",
            "title":"UL",
            "showPoints":false,
            "errorBars":"sd",
            "xAxis":{"title":"","scale":"linear","tickCount":5,"showGrid":false},
            "yAxis":{"title":"Y","scale":"linear","tickCount":5,"showGrid":true},
            "legend":{"visible":true,"position":"right"},
            "palette":"okabeIto",
            "fontSizePt":11,
            "annotations":[]
        }
    })).unwrap();
    let gid = gst["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let gd = s.dispatch(json!({"op":"getGraphData","id":gid})).unwrap();
    assert_eq!(gd["series"][0]["groups"][0]["summary"]["mean"], json!(10.0));
    assert_eq!(gd["series"][0]["groups"][0]["summary"]["errorHigh"], json!(2.5));
    assert_eq!(gd["series"][0]["groups"][0]["summary"]["errorLow"], json!(1.0));

    // MeanSdN rejects fractional N and serializes with fileVersion 4
    let sd_schema = json!({
        "kind":"xy",
        "x":{"id":"x","title":"Conc","scale":"number"},
        "y":[{"id":"y1","title":"Resp","values":{"mode":"meanSdN"}}]
    });
    let st2 = s.dispatch(json!({
        "op":"create",
        "title":"XY Summary",
        "schema":sd_schema,
        "rows":2,
        "text":"1\t10\t2\t4\n2\t20\t3\t9"
    })).unwrap();
    let tid2 = st2["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    assert!(s.dispatch(json!({"op":"paste","id":tid2,"r":0,"c":3,"text":"3.5"})).is_err());

    let file = s.active.file().unwrap();
    let parsed: serde_json::Value = serde_json::from_str(&file).unwrap();
    assert_eq!(parsed["fileVersion"], json!(4));
    assert_eq!(Snapshot::open(&file).unwrap().file().unwrap(), file);
}

#[test]
fn phase6_green_grid_group_a_live_cascading_and_guards() {
    let mut s = Session::default();
    let xy_schema = json!({
        "kind":"xy",
        "x":{"id":"x","title":"Conc (uM)","scale":"number"},
        "y":[
            {"id":"y1","title":"Drug A","values":{"mode":"replicates","count":2}}
        ]
    });
    let st = s.dispatch(json!({
        "op":"create",
        "title":"Raw Assay",
        "schema":xy_schema,
        "rows":4,
        "text":"1\t10\t14\n10\t20\t24\n100\t40\t44\n1000\t100\t104"
    })).unwrap();
    let raw_id = st["document"]["nodes"][0]["id"].as_str().unwrap().to_string();

    // Info sheet with constant {{Scale}} and {{Top}}
    let info_st = s.dispatch(json!({
        "op":"putSheet",
        "title":"Constants",
        "payload":{"kind":"info","notes":"Assay info","constants":{"Scale":"2","Top":"100"}}
    })).unwrap();
    let info_id = info_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();

    // 1. TransformConcentrations (uM -> log10M: 1 uM = -6, 10 uM = -5, 100 uM = -4, 1000 uM = -3)
    let tc_st = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Log10 Conc",
        "derivation":{"kind":"transformConcentrations","fromUnit":"uM","toUnit":"log10M"}
    })).unwrap();
    let tc_id = tc_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let tc_vals = s.dispatch(json!({"op":"tableValues","id":tc_id})).unwrap();
    assert!((tc_vals["values"][0][0].as_f64().unwrap() - (-6.0)).abs() < 1e-9);
    assert!((tc_vals["values"][3][0].as_f64().unwrap() - (-3.0)).abs() < 1e-9);

    // Derived Green-Grid tables are strictly read-only
    assert!(s.dispatch(json!({"op":"paste","id":tc_id,"r":0,"c":0,"text":"99"})).is_err());
    assert!(s.dispatch(json!({"op":"sortTable","id":tc_id,"column":0,"descending":false})).is_err());

    // 2. Chained Green-Grid: RowStatistics (meanSdN) on Log10 Conc
    let rs_st = s.dispatch(json!({
        "op":"processTable",
        "source":tc_id,
        "title":"Row Means",
        "derivation":{"kind":"rowStatistics","metric":"meanSdN"}
    })).unwrap();
    let rs_id = rs_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let rs_vals = s.dispatch(json!({"op":"tableValues","id":rs_id})).unwrap();
    // Row 0: x=-6, mean(10,14)=12, sd(10,14)=sqrt(8)=2.828427, n=2
    assert!((rs_vals["values"][0][1].as_f64().unwrap() - 12.0).abs() < 1e-9);
    assert!((rs_vals["values"][0][2].as_f64().unwrap() - 8.0_f64.sqrt()).abs() < 1e-9);
    assert_eq!(rs_vals["values"][0][3], json!(2.0));

    // Edit raw table cell (10 -> 20) and verify LIVE cascading update across tc_id -> rs_id!
    s.dispatch(json!({"op":"paste","id":raw_id,"r":0,"c":1,"text":"20"})).unwrap();
    let rs_after = s.dispatch(json!({"op":"tableValues","id":rs_id})).unwrap();
    // Now row 0 mean(20, 14) = 17!
    assert!((rs_after["values"][0][1].as_f64().unwrap() - 17.0).abs() < 1e-9);

    // 3. Transform with Info {{Scale}} constant -> updates live when Info sheet changes!
    let tr_st = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Scaled",
        "derivation":{"kind":"transform","transformKind":"custom","target":"y","customFormula":"y * {{Scale}}","infoId":info_id}
    })).unwrap();
    let tr_id = tr_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let tr_vals = s.dispatch(json!({"op":"tableValues","id":tr_id})).unwrap();
    assert_eq!(tr_vals["values"][0][1], json!(40.0)); // 20 * 2
    // Update Info constant Scale: 2 -> 5
    s.dispatch(json!({
        "op":"putSheet",
        "id":info_id,
        "title":"Constants",
        "payload":{"kind":"info","notes":"Assay info","constants":{"Scale":"5","Top":"100"}}
    })).unwrap();
    let tr_after = s.dispatch(json!({"op":"tableValues","id":tr_id})).unwrap();
    assert_eq!(tr_after["values"][0][1], json!(100.0)); // 20 * 5!

    // 4. Normalize (0..100% with Info constant {{Top}})
    let norm_st = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Normalized",
        "derivation":{"kind":"normalize","scale":"percent","zeroMode":"value","zeroValue":0.0,"hundredMode":"value","hundredConstant":"Top","infoId":info_id}
    })).unwrap();
    let norm_id = norm_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let norm_vals = s.dispatch(json!({"op":"tableValues","id":norm_id})).unwrap();
    assert_eq!(norm_vals["values"][0][1], json!(20.0));
    assert_eq!(norm_vals["values"][3][1], json!(100.0));

    // 5. PruneRows (averageBlocks of 2)
    let pr_st = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Pruned",
        "derivation":{"kind":"pruneRows","mode":"averageBlocks","step":2}
    })).unwrap();
    let pr_id = pr_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let pr_vals = s.dispatch(json!({"op":"tableValues","id":pr_id})).unwrap();
    assert_eq!(pr_vals["values"].as_array().unwrap().len(), 2);
    assert_eq!(pr_vals["values"][0][0], json!(5.5)); // avg(1, 10)

    // 6. Transpose
    let tp_st = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Transposed",
        "derivation":{"kind":"transpose"}
    })).unwrap();
    let tp_id = tp_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let tp_vals = s.dispatch(json!({"op":"tableValues","id":tp_id})).unwrap();
    // 2 Y replicate subcolumns become 2 rows with X values as column headers
    assert_eq!(tp_vals["values"].as_array().unwrap().len(), 2);
    assert_eq!(tp_vals["values"][0][1], json!(20.0));
    assert_eq!(tp_vals["values"][0][4], json!(100.0));

    // 7. FractionOfTotal (column %)
    let ft_st = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Fractions",
        "derivation":{"kind":"fractionOfTotal","basis":"column","percent":true}
    })).unwrap();
    let ft_id = ft_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let ft_vals = s.dispatch(json!({"op":"tableValues","id":ft_id})).unwrap();
    // Column 1 values are 20, 20, 40, 100 -> sum = 180; row 3 = 100/180*100
    assert!((ft_vals["values"][3][1].as_f64().unwrap() - (10000.0 / 180.0)).abs() < 1e-6);

    // 8. Live Filter
    let fl_st = s.dispatch(json!({
        "op":"filterTable",
        "source":raw_id,
        "title":"High Conc",
        "matchAll":true,
        "rules":[{"column":0,"op":"gte","value":"100"}],
        "live":true
    })).unwrap();
    let fl_id = fl_st["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();
    let fl_vals = s.dispatch(json!({"op":"tableValues","id":fl_id})).unwrap();
    assert_eq!(fl_vals["values"].as_array().unwrap().len(), 2);

    // SortTable on raw table (descending on X)
    s.dispatch(json!({"op":"sortTable","id":raw_id,"column":0,"descending":true})).unwrap();
    let sorted = s.dispatch(json!({"op":"tableValues","id":raw_id})).unwrap();
    assert_eq!(sorted["values"][0][0], json!(1000.0));
    assert_eq!(sorted["values"][3][0], json!(1.0));

    // Undo restores sort order
    s.dispatch(json!({"op":"undo"})).unwrap();
    let restored = s.dispatch(json!({"op":"tableValues","id":raw_id})).unwrap();
    assert_eq!(restored["values"][0][0], json!(1.0));
}

#[test]
fn phase6_duplicate_family_and_open_as_template() {
    let mut s = Session::default();
    let st = s.dispatch(json!({
        "op":"create",
        "title":"Experiment 1",
        "schema":columns(),
        "rows":3,
        "text":"10\t20\n30\t40\n50\t60"
    })).unwrap();
    let raw_id = st["document"]["nodes"][0]["id"].as_str().unwrap().to_string();

    // Add Green-Grid derived table + Analysis + Graph
    let tr = s.dispatch(json!({
        "op":"processTable",
        "source":raw_id,
        "title":"Doubled",
        "derivation":{"kind":"transform","transformKind":"custom","target":"all","customFormula":"y * 2"}
    })).unwrap();
    let derived_id = tr["document"]["nodes"].as_array().unwrap().last().unwrap()["id"].as_str().unwrap().to_string();

    s.dispatch(json!({
        "op":"createAnalysis",
        "title":"Stats",
        "operation":"column.describe",
        "source":derived_id,
        "options":{}
    })).unwrap();
    s.dispatch(json!({
        "op":"createGraph",
        "title":"Plot",
        "source":derived_id,
        "definition":{
            "kind":"bar","title":"Doubled","showPoints":true,"errorBars":"sd",
            "xAxis":{"title":"","scale":"linear","tickCount":5,"showGrid":false},
            "yAxis":{"title":"Y","scale":"linear","tickCount":5,"showGrid":true},
            "legend":{"visible":true,"position":"right"},"palette":"okabeIto","fontSizePt":11,"annotations":[]
        }
    })).unwrap();

    // Duplicate family with clearData: true
    let dup = s.dispatch(json!({
        "op":"duplicateFamily",
        "source":raw_id,
        "clearData":true
    })).unwrap();
    let nodes = dup["document"]["nodes"].as_array().unwrap();
    // Original: 1 raw + 1 derived + 1 analysis + 1 result + 1 graph = 5 nodes -> Duplicated: 10 nodes!
    assert_eq!(nodes.len(), 10);

    // Find cloned raw table & cloned derived table
    let cloned_raw = nodes.iter().find(|n| n["payload"]["kind"] == "data" && n["id"] != raw_id && n["payload"]["table"]["derivation"].is_null()).unwrap()["id"].as_str().unwrap().to_string();
    let cloned_derived = nodes.iter().find(|n| n["payload"]["kind"] == "data" && n["id"] != derived_id && !n["payload"]["table"]["derivation"].is_null()).unwrap()["id"].as_str().unwrap().to_string();

    // Cloned raw table is cleared while original is intact
    let cloned_raw_vals = s.dispatch(json!({"op":"tableValues","id":cloned_raw})).unwrap();
    assert_eq!(cloned_raw_vals["values"][0][0], json!(null));
    let orig_vals = s.dispatch(json!({"op":"tableValues","id":raw_id})).unwrap();
    assert_eq!(orig_vals["values"][0][0], json!(10.0));

    // Typing into cloned raw table updates cloned derived table without affecting original!
    s.dispatch(json!({"op":"paste","id":cloned_raw,"r":0,"c":0,"text":"7"})).unwrap();
    let cloned_der_vals = s.dispatch(json!({"op":"tableValues","id":cloned_derived})).unwrap();
    assert_eq!(cloned_der_vals["values"][0][0], json!(14.0));
    let orig_der_vals = s.dispatch(json!({"op":"tableValues","id":derived_id})).unwrap();
    assert_eq!(orig_der_vals["values"][0][0], json!(20.0));

    // Open saved file as template -> clears all raw tables, preserves all 10 nodes, fresh projectId
    let saved = s.active.file().unwrap();
    let orig_proj = s.active.doc.project_id.clone();
    let mut s2 = Session::default();
    s2.dispatch(json!({"op":"open","text":saved,"asTemplate":true})).unwrap();
    assert_ne!(s2.active.doc.project_id, orig_proj);
    assert_eq!(s2.active.doc.nodes.len(), 10);
    let tmpl_raw = s2.dispatch(json!({"op":"tableValues","id":raw_id})).unwrap();
    assert_eq!(tmpl_raw["values"][0][0], json!(null));
    let tmpl_der = s2.dispatch(json!({"op":"tableValues","id":derived_id})).unwrap();
    assert_eq!(tmpl_der["values"][0][0], json!(null));
}


#[test]
fn rows_and_data_sets_can_be_added_and_removed() {
    let mut s = setup(json!({"kind":"grouped","rowFactor":{"id":"r","title":"Row"},"groups":[
        {"id":"a","title":"A","values":{"mode":"replicates","count":2}},
        {"id":"b","title":"B","values":{"mode":"replicates","count":2}}]}));
    paste(&mut s, "x\t1\t2\t3\t4\ny\t5\t6\t7\t8").unwrap();
    s.dispatch(json!({"op":"exclude","id":"t1","rect":{"r":1,"c":3,"w":1,"h":1}})).unwrap();
    let all = |s: &mut Session, h: usize, w: usize| {
        s.dispatch(json!({"op":"copy","id":"t1","rect":{"r":0,"c":0,"h":h,"w":w}})).unwrap()
    };
    s.dispatch(json!({"op":"insertRows","id":"t1","at":1,"count":1})).unwrap();
    assert_eq!(all(&mut s, 3, 5), "x\t1\t2\t3\t4\r\n\t\t\t\t\r\ny\t5\t6\t7\t8");
    s.dispatch(json!({"op":"insertSeries","id":"t1","at":1})).unwrap();
    assert_eq!(all(&mut s, 1, 7), "x\t1\t2\t\t\t3\t4");
    let tile = s.dispatch(json!({"op":"tile","id":"t1","rect":{"r":2,"c":5,"h":1,"w":1}})).unwrap();
    assert_eq!(tile, json!([[["7", true]]]), "exclusions move with their values");
    s.dispatch(json!({"op":"deleteSeries","id":"t1","series":["a"]})).unwrap();
    assert_eq!(all(&mut s, 1, 5), "x\t\t\t3\t4");
    s.dispatch(json!({"op":"deleteRows","id":"t1","at":0,"count":2})).unwrap();
    assert_eq!(all(&mut s, 1, 5), "y\t\t\t7\t8");
    for bad in [
        json!({"op":"deleteRows","id":"t1","at":0,"count":9}),
        json!({"op":"deleteSeries","id":"t1","series":["b","c2"]}),
        json!({"op":"deleteSeries","id":"t1","series":["nope"]}),
        json!({"op":"insertRows","id":"t1","at":99,"count":1}),
    ] {
        assert!(s.dispatch(bad).is_err());
    }
    for _ in 0..4 {
        s.dispatch(json!({"op":"undo"})).unwrap();
    }
    assert_eq!(all(&mut s, 2, 5), "x\t1\t2\t3\t4\r\ny\t5\t6\t7\t8");
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    assert!(s.dispatch(json!({"op":"open","text":saved})).is_ok());
}

#[test]
fn find_and_replace_checks_every_new_value_first() {
    let mut s = setup(columns());
    paste(&mut s, "10\t2\n3\t100").unwrap();
    let find = |s: &mut Session, whole: bool| {
        s.dispatch(json!({"op":"find","id":"t1","text":"10","whole":whole})).unwrap()
    };
    assert_eq!(find(&mut s, false), json!([[0, 0], [1, 1]]));
    assert_eq!(find(&mut s, true), json!([[0, 0]]));
    let before = s.state();
    assert!(s.dispatch(json!({"op":"replace","id":"t1","text":"10","with":"x"})).is_err());
    assert!(s.dispatch(json!({"op":"replace","id":"t1","text":"77","with":"1"})).is_err());
    assert_eq!(s.state(), before);
    s.dispatch(json!({"op":"replace","id":"t1","text":"10","with":"20"})).unwrap();
    assert_eq!(s.dispatch(rect("copy")).unwrap(), "20\t2\r\n3\t200");
}

#[test]
fn drawings_are_kept_and_checked() {
    let mut s = setup(columns());
    let state = s.dispatch(json!({"op":"createGraph","source":"t1"})).unwrap();
    let id = state["document"]["nodes"][1]["id"].clone();
    let mut def = s.dispatch(json!({"op":"getGraphData","id":id})).unwrap()["definition"].clone();
    let arrow = json!({"id":"d1","kind":"arrow","x1":0.1,"y1":0.2,"x2":0.5,"y2":0.6,"color":"#ff0000"});
    def["drawings"] = json!([arrow]);
    def["plotType"] = json!("heatMap");
    s.dispatch(json!({"op":"updateGraph","id":id,"definition":def})).unwrap();
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    s.dispatch(json!({"op":"open","text":saved})).unwrap();
    let back = s.dispatch(json!({"op":"getGraphData","id":id})).unwrap();
    assert_eq!(back["definition"]["drawings"][0]["kind"], "arrow");
    for (key, value) in [("x1", json!(3)), ("color", json!("red\"/>")), ("sizePt", json!(500))] {
        let mut bad = def.clone();
        bad["drawings"][0][key] = value;
        assert!(s.dispatch(json!({"op":"updateGraph","id":id,"definition":bad})).is_err());
    }
}

#[test]
fn functions_are_plotted_only_where_they_exist() {
    let mut s = Session::default();
    s.dispatch(json!({"op":"new","title":"P"})).unwrap();
    let state = s.dispatch(json!({"op":"plotFunction","formula":"ln(x)","xMin":-1,"xMax":2})).unwrap();
    let nodes = state["document"]["nodes"].as_array().unwrap();
    assert_eq!(nodes.len(), 2);
    let data = s.dispatch(json!({"op":"getGraphData","id":nodes[1]["id"]})).unwrap();
    let points = data["series"][0]["points"].as_array().unwrap();
    assert!(points.iter().all(|p| (p["y"].as_f64().unwrap() - p["x"].as_f64().unwrap().ln()).abs() < 1e-12));
    assert_eq!(points.len(), 200, "x = 0 and below have no logarithm");
    for bad in [
        json!({"op":"plotFunction","formula":"a*x","xMin":0,"xMax":2}),
        json!({"op":"plotFunction","formula":"x +","xMin":0,"xMax":2}),
        json!({"op":"plotFunction","formula":"x","xMin":2,"xMax":2}),
    ] {
        assert!(s.dispatch(bad).is_err());
    }
    s.dispatch(json!({"op":"undo"})).unwrap();
    assert!(s.state()["document"]["nodes"].as_array().unwrap().is_empty());
}
