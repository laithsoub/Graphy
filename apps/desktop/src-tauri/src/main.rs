#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
mod archive;
mod clipboard;
mod feedback;
mod documents;
mod transfer;
mod updater;
use compute::{
    prepare_job_request, CancelToken, ComputeError, WorkerConfig, WorkerSupervisor,
    DEFAULT_MEMORY_BUDGET,
};
use engine::Session;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::sync::{mpsc, Arc, Mutex};
use tauri::{Emitter, Manager};

struct AppHost {
    session: Arc<Mutex<Session>>,
    cancels: Arc<Mutex<BTreeMap<String, CancelToken>>>,
    wake_tx: Mutex<mpsc::Sender<WorkerSignal>>,
    coordinator: Mutex<Option<std::thread::JoinHandle<()>>>,
    /// The data file last chosen for import. The interface never supplies paths.
    picked: Mutex<Option<PathBuf>>,
    /// The project file that Save writes to again.
    file: Mutex<Option<PathBuf>>,
    /// Why this window was started: normally, for a file, or for a graph inside a document.
    launch: documents::Launch,
}

enum WorkerSignal {
    Wake,
    Shutdown,
}

impl AppHost {
    /// Save goes back to an opened Graphy file, but never over a Prism file or a template.
    fn remember(&self, path: &std::path::Path, as_template: bool) {
        let own = !as_template && path.extension().is_some_and(|e| e.eq_ignore_ascii_case("graphy"));
        if let Ok(mut file) = self.file.lock() {
            *file = own.then(|| path.to_owned());
        }
    }
    fn notify_after_mutation(&self, session: &mut Session) {
        let obsolete = session.take_obsolete_jobs();
        if !obsolete.is_empty() {
            if let Ok(mut map) = self.cancels.lock() {
                for job_id in obsolete {
                    if let Some(tok) = map.remove(&job_id) {
                        tok.cancel();
                    }
                }
            }
        }
        if session.has_dirty_analyses() {
            if let Ok(tx) = self.wake_tx.lock() {
                let _ = tx.send(WorkerSignal::Wake);
            }
        }
    }
}

#[tauri::command]
async fn request(
    app: tauri::AppHandle,
    state: tauri::State<'_, Arc<AppHost>>,
    input: Value,
) -> Result<Value, String> {
    let host = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        // Local settings and GitHub update network calls run completely outside the session lock.
        match input["op"].as_str() {
            Some("saveFeedback") => return feedback::save(&input),
            Some("tableTool") => return transfer::run(&app, &host, input),
            Some("clipboardWrite") => return clipboard::write(&input),
            Some("clipboardRead") => return clipboard::read(),
            Some("reportOnline") => {
                let cfg_dir = app
                    .path()
                    .app_config_dir()
                    .map_err(|e| format!("Config folder unavailable: {e}"))?;
                let repo = updater::get_settings(&cfg_dir)["repo"].as_str().unwrap_or("").to_owned();
                return feedback::open_issue(&repo, &input);
            }
            Some("office") => return documents::send(&app, &host, &input),
            Some("startup") => return documents::startup(&host),
            Some("embedUpdate") => return documents::update(&app, &host, &input),
            Some("embedClose") => return documents::finish(&app),
            Some("getSettings") => {
                let cfg_dir = app
                    .path()
                    .app_config_dir()
                    .map_err(|e| format!("Config folder unavailable: {e}"))?;
                return Ok(updater::get_settings(&cfg_dir));
            }
            Some("saveSettings") => {
                let cfg_dir = app
                    .path()
                    .app_config_dir()
                    .map_err(|e| format!("Config folder unavailable: {e}"))?;
                let parsed: updater::SaveSettingsInput =
                    serde_json::from_value(input).map_err(|e| e.to_string())?;
                return updater::save_settings(&cfg_dir, parsed);
            }
            Some("checkUpdate") => {
                let cfg_dir = app
                    .path()
                    .app_config_dir()
                    .map_err(|e| format!("Config folder unavailable: {e}"))?;
                return updater::check_update(&cfg_dir);
            }
            Some("installUpdate") => {
                let cfg_dir = app
                    .path()
                    .app_config_dir()
                    .map_err(|e| format!("Config folder unavailable: {e}"))?;
                let cache_dir = app
                    .path()
                    .app_cache_dir()
                    .map_err(|e| format!("Cache folder unavailable: {e}"))?;
                let parsed: updater::InstallUpdateInput =
                    serde_json::from_value(input).map_err(|e| e.to_string())?;
                return updater::install_update(&cfg_dir, &cache_dir, parsed);
            }
            Some("workerStatus") => {
                return Ok(json!({ "available": true, "mode": "native" }));
            }
            _ => {}
        }

        // Dialogs come before the lock, so results keep arriving while one is open.
        let op = input["op"].as_str().unwrap_or("").to_owned();
        let chosen = match op.as_str() {
            "saveFile" => {
                let known = host.file.lock().map_err(|_| "Session unavailable.")?.clone();
                match known.filter(|_| input["as"] != true) {
                    Some(path) => Some(path),
                    None => transfer::destination(
                        input["name"].as_str().unwrap_or("Project"),
                        "Graphy project",
                        "graphy",
                    )?,
                }
            }
            "openFile" => rfd::FileDialog::new()
                .add_filter(
                    "Graphy and Prism files",
                    &["graphy", "prism", "prismt", "pzfx", "pzf", "pzt", "xml"],
                )
                .add_filter("Graphy project", &["graphy"])
                .add_filter("GraphPad Prism", &["prism", "prismt", "pzfx", "pzf", "pzt", "xml"])
                .add_filter("All files", &["*"])
                .pick_file(),
            "saveText" => {
                let format = input["format"].as_str().ok_or("Choose a format.")?;
                let name = input["name"].as_str().unwrap_or("Graphy");
                let Some(path) = transfer::destination(name, "Table", format)? else {
                    return Ok(Value::Null);
                };
                transfer::write_safely(&path, input["text"].as_str().ok_or("Nothing to save.")?)?;
                return Ok(json!(path.file_name().map(|n| n.to_string_lossy())));
            }
            _ => None,
        };
        let mut session = host
            .session
            .lock()
            .map_err(|_| "Session lock unavailable.")?;
        let res = match op.as_str() {
            "saveFile" => {
                let Some(path) = chosen else {
                    return Ok(Value::Null);
                };
                let data = session.dispatch(json!({"op":"save"}))?;
                drop(session);
                let fail = |e: String| format!("Could not save the project: {e}");
                let mut tmp = tempfile::NamedTempFile::new_in(
                    path.parent().ok_or("Missing destination folder.")?,
                )
                .map_err(|e| fail(e.to_string()))?;
                archive::save(&mut tmp, data.as_str().ok_or("Missing project data.")?)?;
                tmp.as_file().sync_all().map_err(|e| fail(e.to_string()))?;
                tmp.persist(&path).map_err(|e| fail(e.to_string()))?;
                let name = path.file_name().map(|n| n.to_string_lossy().into_owned());
                *host.file.lock().map_err(|_| "Session unavailable.")? = Some(path);
                return Ok(json!(name));
            }
            "openFile" => {
                let Some(path) = chosen else {
                    return Ok(Value::Null);
                };
                let as_template = input["asTemplate"].as_bool().unwrap_or(false);
                let opened = open_path(&mut session, &path, as_template);
                if opened.is_ok() {
                    host.remember(&path, as_template);
                }
                opened
            }
            "new" | "open" => {
                let opened = session.dispatch(input);
                if opened.is_ok() {
                    *host.file.lock().map_err(|_| "Session unavailable.")? = None;
                }
                opened
            }
            _ => session.dispatch(input),
        };
        if res.is_ok() {
            host.notify_after_mutation(&mut session);
        }
        res
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Opens a Graphy or Prism project.
fn open_path(session: &mut Session, path: &std::path::Path, as_template: bool) -> Result<Value, String> {
    let stem = path.file_stem().and_then(|s| s.to_str()).map(str::to_owned);
    let bytes = std::fs::read(path).map_err(|e| format!("Could not read this file: {e}"))?;
    if archive::is_graphy(&bytes) {
        let text = archive::open(bytes)?;
        session.dispatch(json!({"op":"open","text":text,"title":stem,"asTemplate":as_template}))
    } else {
        // The engine recognises every other file by its content, not its name.
        use base64::Engine as _;
        let data = base64::engine::general_purpose::STANDARD.encode(bytes);
        session.dispatch(json!({"op":"open","data":data,"title":stem,"asTemplate":as_template}))
    }
}

fn spawn_compute_loop(
    app_handle: tauri::AppHandle,
    session: Arc<Mutex<Session>>,
    cancels: Arc<Mutex<BTreeMap<String, CancelToken>>>,
    wake_rx: mpsc::Receiver<WorkerSignal>,
    resource_dir: Option<PathBuf>,
) -> std::thread::JoinHandle<()> {
    std::thread::Builder::new()
        .name("graphy-worker-coordinator".into())
        .spawn(move || {
            let mut supervisor: Option<WorkerSupervisor> = None;

            loop {
                match wake_rx.recv() {
                    Ok(WorkerSignal::Wake) => {}
                    Ok(WorkerSignal::Shutdown) | Err(_) => {
                        if let Some(mut sup) = supervisor.take() {
                            sup.shutdown();
                        }
                        return;
                    }
                }

                loop {
                    let mut shutting_down = false;
                    while let Ok(sig) = wake_rx.try_recv() {
                        if matches!(sig, WorkerSignal::Shutdown) {
                            shutting_down = true;
                        }
                    }
                    if shutting_down {
                        if let Some(mut sup) = supervisor.take() {
                            sup.shutdown();
                        }
                        return;
                    }

                    // Claim one ready analysis job and register its CancelToken atomically under
                    // the session lock (consistent lock order: session -> cancels), then release
                    // the lock BEFORE emitting UI updates, serializing Arrow IPC, or running Python.
                    let claimed = {
                        let Ok(mut guard) = session.lock() else {
                            return;
                        };
                        let mut jobs = guard.claim_analysis_jobs(1);
                        if let Some(job) = jobs.pop() {
                            let token = CancelToken::new();
                            if let Ok(mut map) = cancels.lock() {
                                map.insert(job.receipt.job_id.clone(), token.clone());
                            }
                            Some((job, token, guard.state()))
                        } else {
                            None
                        }
                    };

                    let Some((job, cancel_token, running_state)) = claimed else {
                        break;
                    };
                    let _ = app_handle.emit("session-updated", running_state);

                    // Lazily initialize the Python 3.12 worker supervisor on first analysis job.
                    if supervisor.is_none() {
                        match WorkerConfig::discover(resource_dir.as_deref(), None) {
                            Ok(cfg) => supervisor = Some(WorkerSupervisor::new(cfg)),
                            Err(msg) => {
                                let err = ComputeError::SpawnFailed(msg).to_analysis_error();
                                let updated = {
                                    let Ok(mut guard) = session.lock() else {
                                        return;
                                    };
                                    if let Ok(mut map) = cancels.lock() {
                                        map.remove(&job.receipt.job_id);
                                    }
                                    if guard.publish_job_failure(&job.receipt, err) {
                                        Some(guard.state())
                                    } else {
                                        None
                                    }
                                };
                                if let Some(state) = updated {
                                    let _ = app_handle.emit("session-updated", state);
                                }
                                continue;
                            }
                        }
                    }

                    let outcome = match prepare_job_request(&job, DEFAULT_MEMORY_BUDGET) {
                        Ok(req) => {
                            let sup = supervisor.as_mut().unwrap();
                            let sess_progress = session.clone();
                            let receipt_progress = job.receipt.clone();
                            let app_progress = app_handle.clone();
                            sup.execute_job(&req, &cancel_token, |frac| {
                                let maybe_state = {
                                    let Ok(mut guard) = sess_progress.lock() else {
                                        return;
                                    };
                                    if guard.update_job_progress(&receipt_progress, frac) {
                                        Some(guard.state())
                                    } else {
                                        None
                                    }
                                };
                                if let Some(state) = maybe_state {
                                    let _ = app_progress.emit("session-updated", state);
                                }
                            })
                        }
                        Err(e) => Err(e),
                    };

                    // Re-acquire session lock and recheck session/node/generation/inputs before publishing.
                    let published_state = {
                        let Ok(mut guard) = session.lock() else {
                            return;
                        };
                        if let Ok(mut map) = cancels.lock() {
                            map.remove(&job.receipt.job_id);
                        }
                        let changed = match outcome {
                            Ok(out) => guard.publish_job_success(
                                &job.receipt,
                                out.tabs,
                                out.warnings,
                                out.provenance,
                            ),
                            Err(ComputeError::Cancelled) => false,
                            Err(err) => guard.publish_job_failure(
                                &job.receipt,
                                err.to_analysis_error(),
                            ),
                        };
                        if changed {
                            Some(guard.state())
                        } else {
                            None
                        }
                    };
                    if let Some(state) = published_state {
                        let _ = app_handle.emit("session-updated", state);
                    }
                }
            }
        })
        .expect("spawn worker coordinator thread")
}

fn main() {
    let (wake_tx, wake_rx) = mpsc::channel::<WorkerSignal>();
    let host = Arc::new(AppHost {
        session: Arc::new(Mutex::new(Session::default())),
        cancels: Arc::new(Mutex::new(BTreeMap::new())),
        wake_tx: Mutex::new(wake_tx),
        coordinator: Mutex::new(None),
        picked: Mutex::new(None),
                file: Mutex::new(None),
        launch: documents::Launch::from_arguments(std::env::args_os().skip(1)),
    });
    let host_setup = host.clone();
    let host_exit = host.clone();
    let wake_rx_slot = Mutex::new(Some(wake_rx));

    let app = tauri::Builder::default()
        .manage(host)
        .on_window_event(documents::window_event)
        .setup(move |app| {
            documents::start(app.handle(), &host_setup)?;
            let resource_dir = app.path().resource_dir().ok();
            if let Some(rx) = wake_rx_slot.lock().unwrap().take() {
                let handle = spawn_compute_loop(
                    app.handle().clone(),
                    host_setup.session.clone(),
                    host_setup.cancels.clone(),
                    rx,
                    resource_dir,
                );
                if let Ok(mut slot) = host_setup.coordinator.lock() {
                    *slot = Some(handle);
                }
            }

            // Packaging CI exercises a populated grid and a local screenshot in WebView2.
            if std::env::var("GRAPHY_VERIFY_STARTUP").as_deref() == Ok("1") {
                let window = app.get_webview_window("main").expect("main window");
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    for _ in 0..120 {
                        std::thread::sleep(std::time::Duration::from_millis(500));
                        let exit = handle.clone();
                        let _ = window.eval_with_callback(
                            r#"(() => {
                                const find = (selector) => document.querySelector(selector);
                                const press = (text) => [...document.querySelectorAll('button')]
                                    .find((b) => !b.disabled && b.textContent.trim() === text)?.click();
                                // A result must reach the window by itself.
                                if (!window.computed) {
                                    if (find('.toast')) return false;
                                    if (find('article')?.textContent.includes('Up to date')) {
                                        window.computed = true;
                                        press('Dose response');
                                    } else if (find('.analyzeForm')) press('Run analysis');
                                    else if (!window.asked && find('.ribbon .analyzeBtn')) {
                                        window.asked = true;
                                        find('.ribbon .analyzeBtn').click();
                                    }
                                    return false;
                                }
                                if (!find('[role="grid"]') || !find("canvas")?.width ||
                                    find('[aria-label="Cell value"]')?.value !== "0" ||
                                    !find('.ribbon .analyzeBtn')) return false;
                                if (!find('dialog.feedbackWindow[open]')) {
                                    find('.feedbackTrigger')?.click();
                                    return false;
                                }
                                const image = find('.feedbackWindow .proof img');
                                if (!image) {
                                    find('.feedbackWindow .emptyShot:not(:disabled)')?.click();
                                    return false;
                                }
                                return image.naturalWidth > 200 && image.naturalHeight > 100;
                            })()"#,
                            move |value| {
                                if value == "true" || value == "1" {
                                    exit.exit(0)
                                }
                            },
                        );
                    }
                    handle.exit(2)
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![request])
        .build(tauri::generate_context!())
        .expect("Graphy could not start");

    app.run(move |_handle, event| {
        if let tauri::RunEvent::Exit = event {
            if let Ok(mut map) = host_exit.cancels.lock() {
                for tok in map.values() {
                    tok.cancel();
                }
                map.clear();
            }
            if let Ok(tx) = host_exit.wake_tx.lock() {
                let _ = tx.send(WorkerSignal::Shutdown);
            }
            if let Ok(mut slot) = host_exit.coordinator.lock() {
                if let Some(handle) = slot.take() {
                    let _ = handle.join();
                }
            }
        }
    });
}
