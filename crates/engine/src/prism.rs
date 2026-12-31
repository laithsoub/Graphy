//! Reads Prism 10 and 11 projects (`.prism`, `.prismt`): a ZIP of JSON descriptions and
//! CSV data. Graphy reads these files. Prism seals each data table with a private check
//! value, so projects go back to Prism as `.pzfx`.
use crate::interchange::{Data, InfoSheet, Kind, Layout, Raw, Sheet, XFormat};
use crate::prism_analyses::Stored;
use document::{Fallible, VariableRole};
use serde_json::Value as Json;
use std::collections::BTreeMap;
use std::io::{Cursor, Read};
use zip::ZipArchive;

const TOTAL: u64 = 512 * 1024 * 1024;

struct Bundle {
    zip: ZipArchive<Cursor<Vec<u8>>>,
    read: u64,
}
impl Bundle {
    fn text(&mut self, name: &str) -> Fallible<Option<String>> {
        let Ok(file) = self.zip.by_name(name) else {
            return Ok(None);
        };
        // Count what is really unpacked. The size in the header can lie.
        let left = TOTAL - self.read;
        let mut bytes = Vec::new();
        file.take(left + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| format!("This Prism file is damaged ({name} cannot be unpacked)."))?;
        if bytes.len() as u64 > left {
            return Err("This Prism file unpacks to more than 512 MiB.".into());
        }
        self.read += bytes.len() as u64;
        Ok(Some(crate::decode_text(bytes)))
    }
    fn json(&mut self, name: &str) -> Fallible<Option<Json>> {
        match self.text(name)? {
            Some(text) => serde_json::from_str(text.trim_start_matches('\u{feff}'))
                .map(Some)
                .map_err(|_| format!("This Prism file is damaged ({name} is not valid).")),
            None => Ok(None),
        }
    }
}

/// Prism writes plain strings, or an object with formatting ranges.
fn rich(value: &Json) -> String {
    value
        .as_str()
        .or_else(|| value["string"].as_str())
        .unwrap_or("")
        .to_owned()
}

fn strings(value: &Json) -> Vec<String> {
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|v| v.as_str().map(str::to_owned))
        .collect()
}

/// "3" or "3~7", inclusive and zero-based.
fn span(value: &Json) -> Option<(usize, usize)> {
    let text = value.as_str()?;
    let (a, b) = text.split_once('~').unwrap_or((text, text));
    Some((a.trim().parse().ok()?, b.trim().parse().ok()?))
}

fn csv(text: &str) -> Vec<Vec<String>> {
    let text = text.trim_start_matches('\u{feff}');
    let mut rows = Vec::new();
    let mut row = Vec::new();
    let mut cell = String::new();
    let mut quoted = false;
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        match c {
            '"' if quoted && chars.peek() == Some(&'"') => {
                chars.next();
                cell.push('"');
            }
            '"' if quoted => quoted = false,
            '"' if cell.is_empty() => quoted = true,
            ',' if !quoted => row.push(std::mem::take(&mut cell)),
            '\r' if !quoted => {}
            '\n' if !quoted => {
                row.push(std::mem::take(&mut cell));
                rows.push(std::mem::take(&mut row));
            }
            c => cell.push(c),
        }
    }
    if !cell.is_empty() || !row.is_empty() {
        row.push(cell);
        rows.push(row);
    }
    rows
}

fn layout(format: &str) -> Layout {
    match format {
        "y_sd" => Layout::Sd,
        "y_se" => Layout::Se,
        "y_cv" => Layout::Cv,
        "y_sd_n" => Layout::SdN,
        "y_se_n" => Layout::SeN,
        "y_cv_n" => Layout::CvN,
        // Both hold distances from the mean, also when the user typed limits.
        "y_high_low" | "y_plus_minus" => Layout::Errors,
        _ => Layout::Values,
    }
}

/// Marks cells Prism excluded and rewrites decimal commas in the rows it lists.
fn annotate(set: &Json, subs: &mut [Vec<Raw>]) {
    let mut exclude = |sub: usize, rep: &Json| {
        for a in rep["cellAttributes"].as_array().into_iter().flatten() {
            if !strings(&a["attributes"]).iter().any(|x| x == "EXCLUDED") {
                continue;
            }
            if let (Some((from, to)), Some(cells)) = (span(&a["rows"]), subs.get_mut(sub)) {
                for cell in cells.iter_mut().take(to.saturating_add(1)).skip(from) {
                    cell.1 = true;
                }
            }
        }
    };
    for (i, rep) in set["replicates"].as_array().into_iter().flatten().enumerate() {
        exclude(i, rep);
    }
    for group in set["replicate ranges"].as_array().into_iter().flatten() {
        if let Some((from, to)) = span(&group["range"]) {
            for i in from..=to.min(from + 4096) {
                exclude(i, &group["replicate"]);
            }
        }
    }
    if strings(&set["flags"]).iter().any(|f| f == "EXCLUDED") {
        subs.iter_mut().flatten().for_each(|c| c.1 = true);
    }
    for d in set["decimalDelimiters"].as_array().into_iter().flatten() {
        if let (Some(","), Some((from, to))) = (d["symbol"].as_str(), span(&d["rows"])) {
            for cells in subs.iter_mut() {
                for cell in cells.iter_mut().take(to.saturating_add(1)).skip(from) {
                    if cell.0.matches(',').count() == 1 && !cell.0.contains('.') {
                        cell.0 = cell.0.replace(',', ".");
                    }
                }
            }
        }
    }
}

fn data_sheet(b: &mut Bundle, id: &str, notes: &mut Vec<String>) -> Fallible<Option<Sheet>> {
    let Some(info) = b.json(&format!("data/sheets/{id}/sheet.json"))? else {
        return Ok(None);
    };
    let title = rich(&info["title"]);
    let table = &info["table"];
    let kind = match table["format"].as_str().unwrap_or("") {
        "column" => Kind::Column,
        "xy" => Kind::Xy,
        "grouped" => Kind::Grouped,
        "contingency" => Kind::Contingency,
        "survival" => Kind::Survival,
        "parts_of_whole" => Kind::Parts,
        "nested" => Kind::Nested,
        "multivariable" => Kind::Variables,
        // Views of results, not data.
        _ => return Ok(None),
    };
    if table["dataFormat"] == "text" {
        return Ok(None);
    }
    let uid = table["uid"].as_str().unwrap_or("");
    let rows = csv(&b
        .text(&format!("data/tables/{uid}/data.csv"))?
        .unwrap_or_default());
    let replicates = table["replicatesCount"].as_u64().unwrap_or(1).max(1) as usize;
    let mut at = 0;
    let mut load = |b: &mut Bundle, id: &str| -> Fallible<Option<(Json, Data)>> {
        let Some(set) = b.json(&format!("data/sets/{id}.json"))? else {
            return Ok(None);
        };
        let format = set["format"].as_str().unwrap_or("");
        let width = match format {
            "y_replicates" => replicates,
            // Generated from a start value and a step, never stored.
            "series" => 0,
            "y_errorBar" | "date_se" => 2,
            _ => layout(format).width().unwrap_or(1),
        };
        let mut subs: Vec<Vec<Raw>> = (at..at + width)
            .map(|c| {
                rows.iter()
                    .map(|r| (r.get(c).cloned().unwrap_or_default(), false))
                    .collect()
            })
            .collect();
        at += width;
        annotate(&set, &mut subs);
        let data = Data {
            title: rich(&set["title"]),
            subs,
            role: match set["currentType"].as_str() {
                Some("continuous") => Some(VariableRole::Continuous),
                Some("categorical") => Some(VariableRole::Categorical),
                Some("label") => Some(VariableRole::Label),
                _ => None,
            },
            uid: id.to_owned(),
        };
        Ok(Some((set, data)))
    };
    // Column order in the CSV: row titles, X, then each Y data set.
    let row_titles = match table["rowTitlesDataSet"].as_str() {
        Some(id) => load(b, id)?.map(|(_, d)| d),
        None => None,
    };
    let x = match table["xDataSet"].as_str() {
        Some(id) => load(b, id)?.map(|(set, d)| {
            let format = match set["format"].as_str().unwrap_or("") {
                "series" => {
                    let rep = &set["replicates"][0];
                    XFormat::Series {
                        start: rep["startValue"].as_f64().unwrap_or(0.0),
                        step: rep["interval"].as_f64().unwrap_or(1.0),
                    }
                }
                "date_se" => XFormat::StartEnd,
                "date" => XFormat::Date,
                "time" | "elapsed" => XFormat::Elapsed,
                _ if kind == Kind::Survival => XFormat::Elapsed,
                _ => XFormat::Number,
            };
            (d, format)
        }),
        None => None,
    };
    let mut ys = Vec::new();
    let mut lost = 0;
    for id in strings(&table["dataSets"]) {
        match load(b, &id)? {
            Some((_, d)) => ys.push(d),
            None => lost += 1,
        }
    }
    if lost > 0 {
        // Column positions after a missing set are unknown, so the numbers cannot be trusted.
        notes.push(format!(
            "Not opened: \"{title}\" is incomplete in the Prism file ({lost} data set{} missing).",
            if lost == 1 { " is" } else { "s are" }
        ));
        return Ok(None);
    }
    let mut sub_titles = Vec::new();
    if let Some(id) = table["subcolumnTitlesDataSet"].as_str() {
        if let Some(set) = b.json(&format!("data/sets/{id}.json"))? {
            for column in set["titles"].as_array().into_iter().flatten() {
                for rep in column["replicates"].as_array().into_iter().flatten().take(512) {
                    let name = rich(&rep["name"]);
                    if !name.trim().is_empty() {
                        sub_titles.push(format!(
                            "{}{}: {}",
                            crate::interchange::col_letters(
                                column["column"].as_u64().unwrap_or(0) as usize
                            ),
                            rep["replicate"].as_u64().unwrap_or(0) + 1,
                            name.trim()
                        ));
                    }
                }
            }
        }
    }
    Ok(Some(Sheet {
        title,
        kind,
        layout: layout(table["dataFormat"].as_str().unwrap_or("")),
        x,
        rows: row_titles,
        ys,
        sub_titles,
    }))
}

/// The project text when this ZIP is one of Graphy's own files.
pub(crate) fn graphy_archive(bytes: &[u8]) -> Fallible<Option<String>> {
    let Ok(zip) = ZipArchive::new(Cursor::new(bytes.to_vec())) else {
        return Ok(None);
    };
    if zip.index_for_name("manifest.json").is_none() {
        return Ok(None);
    }
    let mut b = Bundle { zip, read: 0 };
    let manifest = b.json("manifest.json")?.unwrap_or_default();
    if manifest["format"] != "Graphy" {
        return Ok(None);
    }
    if manifest["version"] != 1 {
        return Err("This project was saved by a newer version of Graphy. Update Graphy to open it.".into());
    }
    b.text("document.json")?
        .ok_or_else(|| "This Graphy project is damaged.".into())
        .map(Some)
}

fn stored(b: &mut Bundle, id: &str, sheets: &[String]) -> Fallible<Option<Stored>> {
    let base = format!("analyses/{id}");
    let (Some(sheet), Some(params)) = (
        b.json(&format!("{base}/sheet.json"))?,
        b.json(&format!("{base}/parameters.json"))?,
    ) else {
        return Ok(None);
    };
    let uid = |v: &Json| v["uid"].as_str().map(str::to_owned);
    let inputs = sheet["inputSheets"].as_array().map_or(&[][..], Vec::as_slice);
    let source = match inputs {
        [one] => uid(one).and_then(|u| sheets.iter().position(|s| *s == u)),
        _ => None,
    };
    // Two settings are only settled in the results: the test behind a multiple t test, whose
    // name for the SD assumption is unreliable, and the comparison test Prism picked itself.
    let class = sheet["analysisClass"].as_str().unwrap_or("");
    let ran = if class.contains("MULTIPLE_TWO_SAMPLE") || class.contains("ANOVA") {
        b.json(&format!("{base}/results.json"))?.and_then(|r| {
            let content = r["content"].as_object()?;
            if let Some(rows) = content.get("rows").and_then(Json::as_object) {
                let mut keys =
                    rows.values().filter_map(|v| v["value"].as_object()).flat_map(|m| m.keys());
                return keys.find(|k| k.ends_with("Model")).cloned();
            }
            let mut models = content.values();
            models.find_map(|m| m["multipleComparisons"]["method"].as_str().map(str::to_owned))
        })
    } else {
        None
    };
    Ok(Some(Stored {
        ran,
        title: rich(&sheet["title"]),
        class: sheet["analysisClass"].as_str().unwrap_or("").to_owned(),
        params: params["content"].clone(),
        sheet: source,
        inputs: sheet["inputDataSets"].as_array().into_iter().flatten().filter_map(uid).collect(),
    }))
}

type Contents = (Vec<Sheet>, Vec<InfoSheet>, Vec<String>, Vec<Stored>);

pub(crate) fn read(bytes: Vec<u8>) -> Fallible<Contents> {
    let zip = ZipArchive::new(Cursor::new(bytes))
        .map_err(|_| "This file is damaged or was not saved completely.")?;
    let mut b = Bundle { zip, read: 0 };
    let doc = b
        .json("document.json")?
        .filter(|d| d["@class"] == "Document" || d["sheets"].is_object())
        .ok_or("This is not a Prism or Graphy project.")?;
    let mut notes = Vec::new();
    let mut sheets = Vec::new();
    let mut sheet_ids = Vec::new();
    for id in strings(&doc["sheets"]["data"]) {
        if let Some(sheet) = data_sheet(&mut b, &id, &mut notes)? {
            sheets.push(sheet);
            sheet_ids.push(id);
        }
    }
    let mut analyses = Vec::new();
    for id in strings(&doc["sheets"]["analyses"]) {
        analyses.extend(stored(&mut b, &id, &sheet_ids)?);
    }
    let mut infos = Vec::new();
    for id in strings(&doc["sheets"]["info"]) {
        let Some(info) = b.json(&format!("info/{id}/sheet.json"))? else {
            continue;
        };
        let mut constants: Vec<(String, String)> = info["constants"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|c| (rich(&c["name"]), rich(&c["value"])))
            .collect();
        if constants.iter().all(|c| c.1.trim().is_empty()) {
            constants.clear();
        }
        infos.push(InfoSheet {
            title: rich(&info["title"]),
            constants,
            notes: rich(&info["notesText"]).replace('\r', "\n"),
        });
    }
    let mut kinds = BTreeMap::new();
    for key in ["graphs", "layouts"] {
        let n = strings(&doc["sheets"][key]).len();
        if n > 0 {
            kinds.insert(key, n);
        }
    }
    if !kinds.is_empty() {
        let list: Vec<String> = kinds.iter().map(|(k, n)| format!("{n} {k}")).collect();
        notes.push(format!(
            "The Prism file also holds {}. Their format is private to Prism, so create them again in Graphy.",
            list.join(", ")
        ));
    }
    Ok((sheets, infos, notes, analyses))
}
