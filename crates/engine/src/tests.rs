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
