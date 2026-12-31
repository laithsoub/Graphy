//! Graphs inside PowerPoint and Word, and project files opened from Windows Explorer.
//!
//! Windows starts Graphy with `-Embedding` after a double-click on a graph in a document. That
//! process edits only that graph, sends every change back, and ends with its window.
#[cfg(windows)]
use crate::transfer;
use crate::{archive, open_path, AppHost};
use serde_json::{json, Value};
use std::ffi::OsString;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Manager, Window, WindowEvent};

#[derive(Default)]
pub struct Launch {
    embedded: bool,
    file: Mutex<Option<PathBuf>>,
    /// Name of the document being edited, once it has handed over its graph.
    document: Mutex<Option<String>>,
}

impl Launch {
    pub fn from_arguments(arguments: impl Iterator<Item = OsString>) -> Self {
        let mut launch = Self::default();
        for argument in arguments {
            match argument.to_string_lossy().to_ascii_lowercase().as_str() {
                "-embedding" | "/embedding" => launch.embedded = true,
                text if text.starts_with('-') => {}
                _ => {
                    let path = PathBuf::from(argument);
                    if path.is_file() {
                        launch.file = Mutex::new(Some(path));
                    }
                }
            }
        }
        launch
    }
}

/// What the interface shows first.
pub fn startup(host: &AppHost) -> Result<Value, String> {
    let launch = &host.launch;
    if launch.embedded {
        let document = launch.document.lock().map_err(|_| "Session unavailable.")?.clone();
        return Ok(json!({"mode":"embedded","document":document}));
    }
    let file = launch.file.lock().map_err(|_| "Session unavailable.")?.take();
    let Some(path) = file else {
        return Ok(json!({"mode":"normal"}));
    };
    let mut session = host.session.lock().map_err(|_| "Session unavailable.")?;
    open_path(&mut session, &path, false)?;
    host.remember(&path, false);
    host.notify_after_mutation(&mut session);
    Ok(json!({"mode":"file"}))
}

/// The project behind one graph, packed as it travels inside a document.
#[cfg_attr(not(windows), allow(dead_code))]
fn pack(host: &AppHost, id: &Value) -> Result<Vec<u8>, String> {
    let mut session = host.session.lock().map_err(|_| "Session unavailable.")?;
    let text = session.dispatch(json!({"op":"saveFamily","id":id}))?;
    drop(session);
    let mut out = std::io::Cursor::new(Vec::new());
    archive::save(&mut out, text.as_str().ok_or("Missing project data.")?)?;
    Ok(out.into_inner())
}

#[cfg(not(windows))]
mod platform {
    use super::*;
    const NEEDS: &str = "PowerPoint and Word transfer needs Windows.";
    pub fn start(_: &AppHandle, _: &Arc<AppHost>) -> Result<(), String> {
        Ok(())
    }
    pub fn send(_: &AppHandle, _: &AppHost, _: &Value) -> Result<Value, String> {
        Err(NEEDS.into())
    }
    pub fn update(_: &AppHandle, _: &AppHost, _: &Value) -> Result<Value, String> {
        Err(NEEDS.into())
    }
    pub fn finish(_: &AppHandle) -> Result<Value, String> {
        Err(NEEDS.into())
    }
}

#[cfg(windows)]
mod platform {
    use super::*;
    use office::{Content, Insert, Outcome, Target};
    use std::rc::Rc;
    use std::sync::mpsc;
    use std::time::Duration;

    /// Document calls belong to the main thread, which runs the message loop they need.
    fn on_main<T: Send + 'static>(
        app: &AppHandle,
        job: impl FnOnce() -> Result<T, String> + Send + 'static,
    ) -> Result<T, String> {
        let (tx, rx) = mpsc::channel();
        app.run_on_main_thread(move || {
            let _ = tx.send(job());
        })
        .map_err(|e| e.to_string())?;
        rx.recv_timeout(Duration::from_secs(60))
            .map_err(|_| "The document did not answer. Close any open dialog there and try again.")?
    }

    struct Bridge {
        app: AppHandle,
        host: Arc<AppHost>,
    }
    impl office::Host for Bridge {
        fn open(&self, project: &[u8], document: &str) {
            let result = (|| {
                if project.is_empty() {
                    return Ok(());
                }
                let text = archive::open(project.to_vec())?;
                let mut session = self.host.session.lock().map_err(|_| "Session unavailable.")?;
                session.dispatch(json!({"op":"open","text":text}))?;
                self.host.notify_after_mutation(&mut session);
                Ok::<(), String>(())
            })();
            if let Ok(mut name) = self.host.launch.document.lock() {
                *name = Some(document.to_owned());
            }
            let _ = self.app.emit("embedded-open", json!({"document":document,"error":result.err()}));
            self.show();
        }
        fn show(&self) {
            if let Some(window) = self.app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }
        fn finished(&self) {
            self.app.exit(0);
        }
    }

    pub fn start(app: &AppHandle, host: &Arc<AppHost>) -> Result<(), String> {
        office::initialize()?;
        if !host.launch.embedded {
            if let Ok(exe) = std::env::current_exe() {
                // A locked-down registry only costs the double-click, never the app.
                let _ = office::register(&exe);
            }
            return Ok(());
        }
        office::serve(Rc::new(Bridge { app: app.clone(), host: host.clone() }))?;
        let log = std::env::args().find_map(|a| a.strip_prefix("--verify-embed=").map(PathBuf::from));
        if let Some(log) = log {
            verify(app.clone(), log);
        }
        // Started for a document that then never asked for anything.
        let (app, host) = (app.clone(), host.clone());
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_secs(120));
            let waiting = host.launch.document.lock().is_ok_and(|d| d.is_none());
            if waiting {
                app.exit(0);
            }
        });
        Ok(())
    }

    /// Packaging CI plays the person: change the graph, wait for the document, return to it.
    /// What the window shows goes to `log`, so a failure there can be explained.
    fn verify(app: AppHandle, log: PathBuf) {
        std::thread::spawn(move || {
            for _ in 0..400 {
                std::thread::sleep(Duration::from_millis(300));
                let Some(window) = app.get_webview_window("main") else {
                    return;
                };
                let log = log.clone();
                let _ = window.eval_with_callback(
                    r#"(() => {
                        const text = (selector) => document.querySelector(selector)?.textContent ?? null;
                        const bar = document.querySelector('.embedBar');
                        const option = document.querySelector('.graphInspector input[type=checkbox]');
                        const drawn = !!document.querySelector('svg.graphSvg');
                        const seen = {bar: text('.embedBar'), title: text('h1'), toast: text('.toast'),
                            error: text('.callout'), badge: text('.badge'), drawn, option: !!option, edited: !!window.graphyEdited};
                        if (bar && drawn && option) {
                            if (!window.graphyEdited) { window.graphyEdited = true; option.click(); }
                            else if (bar.textContent.includes('Document updated')) bar.querySelector('button').click();
                        }
                        return seen;
                    })()"#,
                    move |seen| {
                        let _ = std::fs::write(&log, seen);
                    },
                );
            }
        });
    }

    /// The graph as a project and as a picture, plus the picture's temporary file.
    fn content(app: &AppHandle, host: &AppHost, input: &Value) -> Result<(Content, tempfile::TempDir, PathBuf), String> {
        let project = pack(host, &input["id"])?;
        let folder = tempfile::tempdir().map_err(|e| e.to_string())?;
        let path = folder.path().join("Graphy.emf");
        transfer::worker(
            app,
            &json!({"task":"figure","format":"emf","pages":[input["svg"]],"path":path}),
        )?;
        let picture = std::fs::read(&path).map_err(|e| e.to_string())?;
        Ok((Content { project, picture }, folder, path))
    }

    pub fn send(app: &AppHandle, host: &AppHost, input: &Value) -> Result<Value, String> {
        let title = input["title"].as_str().unwrap_or("Graph").to_owned();
        let target = match input["to"].as_str() {
            Some("clipboard") => None,
            Some("powerpoint") => Some(Target::PowerPoint),
            Some("word") => Some(Target::Word),
            _ => return Err("Choose where to send the graph.".into()),
        };
        if input["as"] == "prism" {
            let target = target.ok_or("Choose PowerPoint or Word.")?;
            let mut session = host.session.lock().map_err(|_| "Session unavailable.")?;
            let xml = session.dispatch(json!({"op":"exportPrism","ids":input["tables"]}))?;
            drop(session);
            let folder = tempfile::tempdir().map_err(|e| e.to_string())?;
            let path = folder.path().join("Graphy.pzfx");
            std::fs::write(&path, xml.as_str().ok_or("Missing table data.")?).map_err(|e| e.to_string())?;
            office::initialize()?;
            office::send(target, Insert::File(&path))?;
            return Ok(json!("Inserted. Double-click it to open it in Prism."));
        }
        let (content, _folder, picture) = content(app, host, input)?;
        on_main(app, move || office::copy(content, &title))?;
        let Some(target) = target else {
            return Ok(json!("Copied. Paste it, then double-click it to edit it in Graphy."));
        };
        office::initialize()?;
        Ok(json!(match office::send(target, Insert::Clipboard { picture: &picture })? {
            Outcome::Object => "Inserted. Double-click it to edit it in Graphy.",
            Outcome::Picture =>
                "Inserted as a picture, because this document did not accept an editable graph.",
        }))
    }

    pub fn update(app: &AppHandle, host: &AppHost, input: &Value) -> Result<Value, String> {
        let (content, _folder, _) = content(app, host, input)?;
        on_main(app, move || office::update(content))?;
        Ok(Value::Bool(true))
    }

    pub fn finish(app: &AppHandle) -> Result<Value, String> {
        on_main(app, || {
            office::close();
            Ok(())
        })?;
        app.exit(0);
        Ok(Value::Bool(true))
    }
}
pub use platform::{finish, send, update};

/// Runs on the main thread before the window is shown.
pub fn start(app: &AppHandle, host: &Arc<AppHost>) -> Result<(), String> {
    platform::start(app, host)?;
    if !host.launch.embedded {
        if let Some(window) = app.get_webview_window("main") {
            window.show().map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

/// Closing the editor of an embedded graph first stores its last change in the document.
pub fn window_event(window: &Window, event: &WindowEvent) {
    let WindowEvent::CloseRequested { api, .. } = event else {
        return;
    };
    let host = window.state::<Arc<AppHost>>();
    if !host.launch.embedded {
        return;
    }
    api.prevent_close();
    let _ = window.emit("embedded-close", ());
    // The interface answers with `embedClose`. If it cannot, end without it.
    let app = window.app_handle().clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(20));
        let _ = finish(&app);
        app.exit(0);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arguments_choose_the_mode() {
        let launch = |list: &[&str]| Launch::from_arguments(list.iter().map(OsString::from));
        assert!(launch(&["-Embedding"]).embedded && launch(&["/embedding"]).embedded);
        assert!(!launch(&[]).embedded && !launch(&["--other"]).embedded);
        assert!(launch(&["missing.graphy"]).file.lock().unwrap().is_none());
        let file = tempfile::NamedTempFile::new().unwrap();
        let path = file.path().to_str().unwrap();
        assert!(launch(&[path]).file.lock().unwrap().is_some());
    }
}
