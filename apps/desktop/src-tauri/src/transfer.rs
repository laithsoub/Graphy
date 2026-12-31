use super::*;
use std::io::Write;
use std::process::{Command, Stdio};

const DATA_FILES: &[&str] = &[
    "xlsx", "xlsm", "xltx", "xltm", "xls", "csv", "tsv", "txt", "dat", "asc", "prn",
];

/// Asks where to save. The name comes from the sheet, with characters Windows refuses removed.
pub fn destination(name: &str, label: &str, fmt: &str) -> Result<Option<PathBuf>, String> {
    let clean: String = name
        .chars()
        .map(|c| if c.is_control() || r#"<>:"/\|?*"#.contains(c) { ' ' } else { c })
        .take(100)
        .collect();
    let clean = clean.trim().trim_end_matches('.');
    let stem = if clean.is_empty() { "Graphy" } else { clean };
    let Some(path) = rfd::FileDialog::new()
        .add_filter(label, &[fmt])
        .set_file_name(format!("{stem}.{fmt}"))
        .save_file()
    else {
        return Ok(None);
    };
    let same = |e: &std::ffi::OsStr| {
        let e = e.to_string_lossy().to_lowercase();
        e == fmt || matches!((fmt, e.as_str()), ("tiff", "tif") | ("jpg", "jpeg"))
    };
    if !path.extension().is_some_and(same) {
        return Err(format!("Choose a .{fmt} file."));
    }
    Ok(Some(path))
}

/// Writes beside the destination first, so a failed save never damages an existing file.
pub fn write_safely(path: &std::path::Path, text: &str) -> Result<(), String> {
    let save = || -> std::io::Result<()> {
        let folder = path.parent().unwrap_or(std::path::Path::new("."));
        let mut tmp = tempfile::NamedTempFile::new_in(folder)?;
        tmp.write_all(text.as_bytes())?;
        tmp.as_file().sync_all()?;
        tmp.persist(path).map_err(|e| e.error)?;
        Ok(())
    };
    save().map_err(|e| format!("Could not save the file: {e}"))
}

/// Runs one file job in a separate worker process.
pub fn worker(app: &tauri::AppHandle, request: &Value) -> Result<Value, String> {
    let resource = app.path().resource_dir().ok();
    let mut cfg = WorkerConfig::discover(resource.as_deref(), None)?;
    if cfg.args.last().map(String::as_str) != Some("graphy_worker") {
        return Err("Use the bundled Python runtime for file tools.".into());
    }
    cfg.args.pop();
    let mut cmd = Command::new(cfg.program);
    cmd.args(cfg.args)
        .arg("graphy_worker.transfer")
        .envs(cfg.env)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    if let Some(dir) = cfg.cwd {
        cmd.current_dir(dir);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let mut child = cmd.spawn().map_err(|e| e.to_string())?;
    let write_result = child
        .stdin
        .take()
        .ok_or("Missing input pipe.")?
        .write_all(request.to_string().as_bytes());
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    write_result.map_err(|e| e.to_string())?;
    let mut reply: Value = serde_json::from_slice(&out.stdout)
        .map_err(|_| format!("The offline file worker stopped unexpectedly ({}).", out.status))?;
    if let Some(err) = reply["error"].as_str() {
        return Err(err.to_owned());
    }
    Ok(reply["value"].take())
}

pub fn run(app: &tauri::AppHandle, host: &AppHost, mut request: Value) -> Result<Value, String> {
    let task = request["task"]
        .as_str()
        .ok_or("Missing operation.")?
        .to_owned();
    let create = task == "import";
    let revision = host
        .session
        .lock()
        .map_err(|_| "Session unavailable.")?
        .revision();
    request
        .as_object_mut()
        .ok_or("Invalid request.")?
        .remove("path");
    let name = request["name"].as_str().unwrap_or("").to_owned();
    match task.as_str() {
        // Look at a file and describe it. With `again`, the file already chosen is read again.
        "inspect" => {
            let mut picked = host.picked.lock().map_err(|_| "Session unavailable.")?;
            if request["again"] != true {
                let Some(path) = rfd::FileDialog::new()
                    .add_filter("Excel and text files", DATA_FILES)
                    .pick_file()
                else {
                    return Ok(Value::Null);
                };
                *picked = Some(path);
            }
            request["path"] = json!(picked.as_ref().ok_or("Choose a file first.")?);
        }
        "import" => {
            let picked = host.picked.lock().map_err(|_| "Session unavailable.")?;
            request["path"] = json!(picked.as_ref().ok_or("Choose a file first.")?);
        }
        "export" => {
            let fmt = request["format"].as_str().ok_or("Choose a format.")?.to_owned();
            let label = match fmt.as_str() {
                "xlsx" => "Excel workbook",
                "csv" | "tsv" | "txt" => "Text",
                "pzfx" => "GraphPad Prism",
                "xml" => "Prism XML",
                _ => return Err("Unsupported file format.".into()),
            };
            let mut session = host.session.lock().map_err(|_| "Session unavailable.")?;
            if matches!(fmt.as_str(), "pzfx" | "xml") {
                let ids = if request["whole"] == true {
                    json!([])
                } else {
                    json!([request["id"]])
                };
                let data = session.dispatch(json!({"op":"exportPrism","ids":ids}))?;
                drop(session);
                let Some(path) = destination(&name, label, &fmt)? else {
                    return Ok(Value::Null);
                };
                write_safely(&path, data.as_str().ok_or("Missing table data.")?)?;
                return Ok(Value::Bool(true));
            }
            request["sheet"] =
                session.dispatch(json!({"op":"tableValues","id":request["id"]}))?;
            drop(session);
            let Some(path) = destination(&name, label, &fmt)? else {
                return Ok(Value::Null);
            };
            request["path"] = json!(path);
        }
        "figure" => {
            let fmt = request["format"].as_str().ok_or("Choose a format.")?.to_owned();
            const FIGURES: &[&str] = &[
                "pdf", "svg", "eps", "emf", "wmf", "png", "tiff", "jpg", "bmp",
            ];
            if !FIGURES.contains(&fmt.as_str()) {
                return Err("Unsupported file format.".into());
            }
            let Some(path) = destination(&name, &fmt.to_uppercase(), &fmt)? else {
                return Ok(Value::Null);
            };
            request["path"] = json!(path);
        }
        "copy" | "detect" => {}
        _ => return Err("Unsupported operation.".into()),
    }
    let mut value = worker(app, &request)?;
    if !create {
        return Ok(value);
    }
    let mut session = host.session.lock().map_err(|_| "Session unavailable.")?;
    if session.revision() != revision {
        return Err("The project changed. Please run the tool again.".into());
    }
    if value["op"] != "create" {
        return Err("Expected table data.".into());
    }
    let result = session.dispatch(value.take())?;
    host.notify_after_mutation(&mut session);
    Ok(result)
}
