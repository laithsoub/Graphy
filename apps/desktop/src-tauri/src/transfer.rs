use super::*;
use std::io::Write;
use std::process::{Command, Stdio};

pub fn run(app: &tauri::AppHandle, host: &AppHost, mut request: Value) -> Result<Value, String> {
    let task = request["task"]
        .as_str()
        .ok_or("Missing operation.")?
        .to_owned();
    let create = matches!(task.as_str(), "import");
    let revision = host
        .session
        .lock()
        .map_err(|_| "Session unavailable.")?
        .revision();
    request
        .as_object_mut()
        .ok_or("Invalid request.")?
        .remove("path");
    if matches!(task.as_str(), "export") {
        request["sheet"] = host
            .session
            .lock()
            .map_err(|_| "Session unavailable.")?
            .dispatch(json!({"op":"tableValues","id":request["id"]}))?;
    }
    match task.as_str() {
        "import" => {
            let Some(path) = rfd::FileDialog::new()
                .add_filter("Data file", &["xlsx", "csv", "tsv", "txt"])
                .pick_file()
            else {
                return Ok(Value::Null);
            };
            request["path"] = json!(path);
        }
        "export" | "figure" => {
            let fmt = request["format"].as_str().ok_or("Choose a format.")?;
            let allowed: &[&str] = if task == "export" {
                &["xlsx", "csv", "tsv", "pzfx"]
            } else {
                &["pdf", "png", "tiff", "eps", "emf"]
            };
            if !allowed.contains(&fmt) {
                return Err("Unsupported file format.".into());
            }
            let Some(path) = rfd::FileDialog::new()
                .add_filter(fmt.to_uppercase(), &[fmt])
                .set_file_name(format!("Graphy.{fmt}"))
                .save_file()
            else {
                return Ok(Value::Null);
            };
            if !path
                .extension()
                .is_some_and(|e| e.eq_ignore_ascii_case(fmt))
            {
                return Err(format!("Choose a .{fmt} file."));
            }
            request["path"] = json!(path);
        }
        "copy" | "powerpoint" | "word" | "detect" => {}
        _ => return Err("Unsupported operation.".into()),
    }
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
        .map_err(|_| "The offline file worker could not finish this request.")?;
    if let Some(err) = reply["error"].as_str() {
        return Err(err.to_owned());
    }
    if !create {
        return Ok(reply["value"].take());
    }
    let mut session = host.session.lock().map_err(|_| "Session unavailable.")?;
    if session.revision() != revision {
        return Err("The project changed. Please run the tool again.".into());
    }
    if reply["value"]["op"] != "create" {
        return Err("Expected table data.".into());
    }
    let result = session.dispatch(reply["value"].take())?;
    host.notify_after_mutation(&mut session);
    Ok(result)
}
