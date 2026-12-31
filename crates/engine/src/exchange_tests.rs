//! Files exchanged with Prism, built here from scratch.
use super::*;
use base64::Engine as _;
use std::io::Write as _;

fn bundle(files: &[(&str, String)]) -> String {
    let mut z = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
    for (name, text) in files {
        z.start_file(*name, zip::write::SimpleFileOptions::default())
            .unwrap();
        z.write_all(text.as_bytes()).unwrap();
    }
    base64::engine::general_purpose::STANDARD.encode(z.finish().unwrap().into_inner())
}
fn open(data: String) -> Fallible<(Session, Json)> {
    let mut s = Session::default();
    let state = s.dispatch(json!({"op":"open","data":data,"title":"File"}))?;
    Ok((s, state))
}
fn encoded(text: &str) -> String {
    base64::engine::general_purpose::STANDARD.encode(text)
}
fn error(data: String) -> String {
    match open(data) {
        Ok(_) => panic!("opened"),
        Err(e) => format!("{e:?}"),
    }
}
fn tile(s: &mut Session, id: &str, h: usize, w: usize) -> Json {
    s.dispatch(json!({"op":"tile","id":id,"rect":{"r":0,"c":0,"h":h,"w":w}}))
        .unwrap()
}

/// A column table of three groups with a one-way ANOVA against a control.
fn prism(test: &str, control: &str) -> Vec<(&'static str, String)> {
    let set = |title: &str, extra: Json| {
        let mut v = json!({"title":{"string":title},"format":"y_replicates"});
        for (k, x) in extra.as_object().unwrap() {
            v[k] = x.clone();
        }
        v.to_string()
    };
    vec![
        (
            "document.json",
            json!({"@class":"Document","sheets":{"data":["s1"],"analyses":["a1"],"info":["i1"],"graphs":["g1"]}})
                .to_string(),
        ),
        (
            "data/sheets/s1/sheet.json",
            json!({"title":"Weights","table":{"uid":"t","format":"column","dataFormat":"y_single","replicatesCount":1,
                "dataSets":["d1","d2","d3"]}})
            .to_string(),
        ),
        ("data/tables/t/data.csv", "1,\"2,5\",3\n2,3,\n4,5,6\n".into()),
        ("data/sets/d1.json", set("A", json!({}))),
        (
            "data/sets/d2.json",
            set("B", json!({"decimalDelimiters":[{"symbol":",","rows":"0"}]})),
        ),
        (
            "data/sets/d3.json",
            set("C", json!({"replicates":[{"cellAttributes":[{"rows":"2","attributes":["EXCLUDED"]}]}]})),
        ),
        (
            "analyses/a1/sheet.json",
            json!({"title":"ANOVA of Weights","analysisClass":"ONE_WAY_ANOVA","inputSheets":[{"uid":"s1"}],
                "inputDataSets":[{"uid":"d1"},{"uid":"d2"},{"uid":"d3"}]})
            .to_string(),
        ),
        (
            "analyses/a1/parameters.json",
            json!({"content":{"experimentalDesign":"ORDINARY_ANOVA","options":{"significanceLevel":0.05},
                "postTests":{"type":"PAIRWISE_TESTS","pairwiseTests":{
                    "pairwiseDesign":{"type":"CONTROL_VS_ALL","controlID":{"col":{"uid":control}}},
                    "multipleComparisons":{"type":"STATISTICAL","statistical":{"test":test,"options":{"significanceLevel":0.01}}}}}}})
            .to_string(),
        ),
        (
            "info/i1/sheet.json",
            json!({"title":"Notes","notesText":"Fed twice","constants":[{"name":"Batch","value":"7"}]}).to_string(),
        ),
    ]
}

fn definition(state: &Json) -> Option<&Json> {
    state["document"]["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["payload"]["kind"] == "analysis")
        .map(|n| &n["payload"])
}

#[test]
fn prism_projects_open_with_their_analyses() {
    let (mut s, state) = open(bundle(&prism("DUNNETT", "d2"))).unwrap();
    let t = tile(&mut s, "t1", 3, 3);
    assert_eq!(t[0][1], json!(["2.5", false]));
    assert_eq!(t[1][2], json!(["", false]));
    assert_eq!(t[2][2], json!(["6", true]));
    assert!(definition(&state).is_some());
    let found = state.to_string();
    for part in [
        "column.one_way_anova",
        r#""multipleComparisons":"dunnett""#,
        r#""controlColumn":"c1""#,
        r#""confidenceLevel":0.99"#,
        r#""model":"ordinary""#,
    ] {
        assert!(found.contains(part), "{part} in {found}");
    }
    let all = state.to_string();
    assert!(all.contains("Fed twice") && all.contains("1 graphs"));
    // The project saves and opens again as a Graphy project.
    let saved = s.dispatch(json!({"op":"save"})).unwrap();
    let mut again = Session::default();
    again
        .dispatch(json!({"op":"open","text":saved}))
        .unwrap();
    assert_eq!(tile(&mut again, "t1", 3, 3), t);
}

#[test]
fn analyses_that_cannot_be_matched_are_reported_not_guessed() {
    for (test, control) in [("SOMETHING_NEW", "d2"), ("DUNNETT", "gone")] {
        let (_, state) = open(bundle(&prism(test, control))).unwrap();
        assert!(definition(&state).is_none());
        assert!(state.to_string().contains("ANOVA of Weights"));
    }
}

#[test]
fn damaged_and_foreign_files_are_refused_with_a_reason() {
    assert!(error(encoded("PCFF\u{1}\u{2}")).contains("old binary Prism file"));
    assert!(error(bundle(&[("word/document.xml", "<a/>".into())])).contains("not a Prism or Graphy"));
    assert!(error(encoded("PK\u{3}\u{4}broken")).contains("damaged"));
    assert!(error(String::new()).contains("empty"));
    assert!(error("***".into()).contains("could not be read"));
    let mut bad = prism("DUNNETT", "d2");
    bad[0].1 = "{oops".into();
    assert!(error(bundle(&bad)).contains("damaged"));
    // A missing data set shifts every later column, so that table is left out.
    let missing: Vec<_> = prism("DUNNETT", "d2")
        .into_iter()
        .filter(|f| f.0 != "data/sets/d2.json")
        .collect();
    let text = open(bundle(&missing)).map_or_else(|e| format!("{e:?}"), |r| r.1.to_string());
    assert!(text.contains("incomplete") || text.contains("no data"), "{text}");
}

#[test]
fn graphy_archives_open_whatever_they_are_called() {
    let mut s = Session::default();
    s.dispatch(json!({"op":"create","title":"T","rows":1,
        "schema":{"kind":"column","columns":[{"id":"a","title":"A"}]}}))
        .unwrap();
    let doc = s.dispatch(json!({"op":"save"})).unwrap();
    let files = |v: u8| {
        bundle(&[
            ("manifest.json", format!(r#"{{"format":"Graphy","version":{v}}}"#)),
            ("document.json", doc.as_str().unwrap().into()),
        ])
    };
    assert_eq!(open(files(1)).unwrap().1["document"]["nodes"][0]["title"], "T");
    assert!(error(files(9)).contains("newer version"));
}

#[test]
fn every_table_type_survives_a_trip_through_prism_xml() {
    let single = |id: &str| json!({"id":id,"title":id.to_uppercase(),"values":{"mode":"single"}});
    let reps = |id: &str| json!({"id":id,"title":id.to_uppercase(),"values":{"mode":"replicates","count":2}});
    let row = json!({"id":"r","title":"Row"});
    let x = |scale: &str| json!({"id":"x","title":"X","scale":scale});
    let cases = [
        (json!({"kind":"column","columns":[{"id":"a","title":"A & B"},{"id":"b","title":"B"}]}), "1\t2\n3\t\n5\t1e-7"),
        (json!({"kind":"xy","x":x("number"),"y":[reps("a"),reps("b")]}), "0.5\t2\t3\t4\t5\n1\t\t4\t5\t6"),
        (json!({"kind":"xy","x":x("date"),"y":[single("a")]}), "2024-05-01\t2\n2024-06-01\t4"),
        (json!({"kind":"xy","x":x("number"),"y":[{"id":"a","title":"A","values":{"mode":"meanSdN"}}]}), "1\t5\t0.5\t3\n2\t6\t0.7\t4"),
        (json!({"kind":"grouped","rowFactor":row,"groups":[reps("a"),reps("b")]}), "Low\t2\t3\t4\t5\nHigh\t3\t4\t\t6"),
        (json!({"kind":"contingency","rowFactor":row,"groups":[single("a"),single("b")]}), "Yes\t2\t3\nNo\t3\t4"),
        (json!({"kind":"survival","x":x("elapsed"),"y":[single("a"),single("b")]}), "5\t1\t\n7\t\t0"),
        (json!({"kind":"partsOfWhole","rowFactor":row,"groups":[single("a")]}), "Red\t2\nBlue\t3"),
        (json!({"kind":"nested","groups":[reps("a"),reps("b")]}), "1\t2\t3\t4\n5\t6\t7\t8"),
    ];
    for (schema, text) in cases {
        let kind = schema["kind"].clone();
        let mut s = Session::default();
        s.dispatch(json!({"op":"create","title":"T <1>","rows":3,"schema":schema}))
            .unwrap_or_else(|e| panic!("{kind}: {e:?}"));
        s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":text}))
            .unwrap_or_else(|e| panic!("{kind}: {e:?}"));
        let width = text.lines().next().unwrap().split('\t').count();
        s.dispatch(json!({"op":"exclude","id":"t1","rect":{"r":0,"c":width-1,"w":1,"h":1}}))
            .unwrap();
        let before = tile(&mut s, "t1", 2, width);
        let xml = s.dispatch(json!({"op":"exportPrism"})).unwrap();
        let (mut back, state) = open(encoded(xml.as_str().unwrap()))
            .unwrap_or_else(|e| panic!("{kind}: {e:?}"));
        assert_eq!(state["document"]["nodes"][0]["title"], "T <1>");
        assert_eq!(state["document"]["nodes"][0]["payload"]["table"]["schema"]["kind"], kind);
        assert_eq!(tile(&mut back, "t1", 2, width), before, "{kind}");
    }
}

#[test]
fn wide_tables_and_utf16_xml_are_read() {
    let xml = r#"<?xml version="1.0"?><GraphPadPrismFile PrismXMLVersion="5.00">
<TableSequence><Ref ID="Table0"/></TableSequence>
<HugeTable ID="Table0" XFormat="none" TableType="OneWay" EVFormat="AsteriskAfterNumber"><Title>Wide</Title>
<YColumn Decimals="2" Subcolumns="1"><Title>A</Title><Subcolumn><d>1</d><d>2*</d></Subcolumn></YColumn></HugeTable></GraphPadPrismFile>"#;
    let mut wide = vec![0xff, 0xfe];
    wide.extend(xml.encode_utf16().flat_map(u16::to_le_bytes));
    let data = base64::engine::general_purpose::STANDARD.encode(wide);
    for data in [encoded(xml), data] {
        let (mut s, _) = open(data).unwrap();
        assert_eq!(tile(&mut s, "t1", 2, 1), json!([[["1", false]], [["2", true]]]));
    }
}

#[test]
fn a_shared_graph_carries_only_what_it_needs() {
    let mut s = Session::default();
    let schema = json!({"kind":"column","columns":[{"id":"a","title":"A"},{"id":"b","title":"B"}]});
    for title in ["Needed", "Private"] {
        s.dispatch(json!({"op":"create","title":title,"rows":2,"schema":schema})).unwrap();
    }
    s.dispatch(json!({"op":"paste","id":"t1","r":0,"c":0,"text":"1\t2\n3\t4"})).unwrap();
    s.dispatch(json!({"op":"paste","id":"t2","r":0,"c":0,"text":"777\t2\n3\t4"})).unwrap();
    let mut state = Json::Null;
    for id in ["t1", "t2"] {
        state = s.dispatch(json!({"op":"createGraph","source":id})).unwrap();
    }
    let nodes = state["document"]["nodes"].as_array().unwrap();
    let graph = nodes
        .iter()
        .find(|n| n["payload"]["kind"] == "graph" && n["inputs"].to_string().contains("\"t1\""))
        .unwrap()["id"]
        .clone();
    let text = s.dispatch(json!({"op":"saveFamily","id":graph})).unwrap();
    assert!(!text.as_str().unwrap().contains("777") && !text.as_str().unwrap().contains("Private"));
    let mut other = Session::default();
    let opened = other.dispatch(json!({"op":"open","text":text})).unwrap();
    assert_eq!(opened["document"]["nodes"].as_array().unwrap().len(), 2);
    let drawn = other.dispatch(json!({"op":"getGraphData","id":graph})).unwrap();
    assert_eq!(drawn["definition"], s.dispatch(json!({"op":"getGraphData","id":graph})).unwrap()["definition"]);
}
