#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use engine::Session;
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};
use tauri::Manager;

type Project = Arc<Mutex<Session>>;
#[tauri::command]
async fn request(state: tauri::State<'_, Project>, input: Value) -> Result<Value, String> {
    let project = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut session = project.lock().map_err(|_| "Session lock unavailable.")?;
        match input["op"].as_str() {
            Some("saveFile") => {
                let Some(path) = rfd::FileDialog::new()
                    .add_filter("Graphy project", &["graphy"])
                    .set_file_name("Project.graphy")
                    .save_file()
                else {
                    return Ok(Value::Null);
                };
                let data = session.dispatch(json!({"op":"save"}))?;
                let mut tmp = tempfile::NamedTempFile::new_in(
                    path.parent().ok_or("Missing destination folder.")?,
                )
                .map_err(|e| e.to_string())?;
                use std::io::Write;
                tmp.write_all(data.as_str().ok_or("Missing project data.")?.as_bytes())
                    .map_err(|e| e.to_string())?;
                tmp.as_file().sync_all().map_err(|e| e.to_string())?;
                tmp.persist(&path).map_err(|e| e.to_string())?;
                Ok(Value::Bool(true))
            }
            Some("openFile") => {
                let Some(path) = rfd::FileDialog::new()
                    .add_filter("Graphy project", &["graphy"])
                    .pick_file()
                else {
                    return Ok(Value::Null);
                };
                let text = std::fs::read_to_string(path).map_err(|e| e.to_string())?;
                session.dispatch(json!({"op":"open","text":text}))
            }
            _ => session.dispatch(input),
        }
    })
    .await
    .map_err(|e| e.to_string())?
}
fn main() {
    tauri::Builder::default()
        .manage(Project::default())
        .setup(|app| {
            // Packaging CI uses a fresh profile and waits for an actual Rust-backed cell.
            if std::env::var("GRAPHY_VERIFY_STARTUP").as_deref()==Ok("1") {
                let window=app.get_webview_window("main").expect("main window");
                let handle=app.handle().clone();
                std::thread::spawn(move || {
                    for _ in 0..120 {
                        std::thread::sleep(std::time::Duration::from_millis(500));
                        let exit=handle.clone();
                        let _=window.eval_with_callback(
                            r#"Boolean(document.querySelector('[role="grid"]') && document.querySelector("canvas")?.width > 0 && document.querySelector('[aria-label="Cell value"]')?.value === "0")"#,
                            move |value|{if value=="true"||value=="1"{exit.exit(0)}}
                        );
                    }
                    handle.exit(2)
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![request])
        .run(tauri::generate_context!())
        .expect("Graphy could not start");
}
