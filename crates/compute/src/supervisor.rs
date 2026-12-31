//! Persistent Python 3.12 worker supervision over private stdio with handshake, cancellation,
//! timeouts, single-retry crash recovery, stderr redaction and clean shutdown.
use crate::arrow_io::{decode_result_table_attachment, EncodedAttachment};
use crate::frame::{
    read_attachment, read_frame, write_attachment, write_frame, Frame, FrameError,
    DEFAULT_CHUNK_LEN, DEFAULT_MEMORY_BUDGET,
};
use crate::protocol::{
    decode_incoming, encode_notification, encode_request, AnalysisCancelParams, AnalysisInputRef,
    AnalysisProgressParams, AnalysisRunParams, AnalysisRunResult, AttachmentDescriptor,
    IncomingControl, WorkerHelloParams, WorkerHelloResult, ERR_CANCELLED, PROTOCOL_VERSION_1,
};
use document::{AnalysisError, AnalysisWarning, Provenance, ResultTabData};
use serde_json::{json, Value as Json};
use std::collections::{BTreeMap, VecDeque};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Debug)]
pub struct WorkerConfig {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub cwd: Option<PathBuf>,
    pub env: Vec<(String, String)>,
    pub memory_budget: usize,
    pub handshake_timeout: Duration,
    pub job_timeout: Duration,
    pub cancel_grace_period: Duration,
}

impl WorkerConfig {
    pub fn new(program: impl Into<PathBuf>, args: Vec<String>) -> Self {
        Self {
            program: program.into(),
            args,
            cwd: None,
            env: Vec::new(),
            memory_budget: DEFAULT_MEMORY_BUDGET,
            handshake_timeout: Duration::from_secs(20),
            job_timeout: Duration::from_secs(60),
            cancel_grace_period: Duration::from_secs(2),
        }
    }

    /// Discovers the bundled offline Python 3.12 worker or development sidecar environment.
    /// Search order:
    /// 1. `GRAPHY_WORKER_EXE` (bundled standalone executable)
    /// 2. Bundled `resource_dir/worker/python.exe` (Windows offline embeddable runtime)
    /// 3. `GRAPHY_PYTHON` + local `sidecar/python/src`
    /// 4. Repository `sidecar/python/.venv` Python 3.12 interpreter
    pub fn discover(resource_dir: Option<&Path>, repo_root: Option<&Path>) -> Result<Self, String> {
        if let Ok(exe) = std::env::var("GRAPHY_WORKER_EXE") {
            let path = PathBuf::from(exe);
            if path.is_file() {
                return Ok(Self::new(path, vec![]));
            }
        }

        if let Some(res) = resource_dir {
            let win_embed = res.join("worker").join("python.exe");
            if win_embed.is_file() {
                let mut cfg = Self::new(
                    win_embed,
                    vec!["-I".into(), "-u".into(), "-m".into(), "graphy_worker".into()],
                );
                cfg.cwd = Some(res.join("worker"));
                return Ok(cfg);
            }
            let unix_embed = res.join("worker").join("bin").join("python3");
            if unix_embed.is_file() {
                let mut cfg = Self::new(
                    unix_embed,
                    vec!["-I".into(), "-u".into(), "-m".into(), "graphy_worker".into()],
                );
                cfg.cwd = Some(res.join("worker"));
                return Ok(cfg);
            }
        }

        let sidecar_src = find_sidecar_src(repo_root);

        if let Ok(py) = std::env::var("GRAPHY_PYTHON") {
            let path = PathBuf::from(py);
            if path.is_file() {
                let mut cfg = Self::new(path, vec!["-u".into(), "-m".into(), "graphy_worker".into()]);
                if let Some(src) = &sidecar_src {
                    cfg.env
                        .push(("PYTHONPATH".into(), src.to_string_lossy().into_owned()));
                }
                return Ok(cfg);
            }
        }

        if let Some(src) = sidecar_src {
            let sidecar_root = src.parent().unwrap_or(&src);
            let candidates = [
                sidecar_root.join(".venv").join("Scripts").join("python.exe"),
                sidecar_root.join(".venv").join("bin").join("python3"),
                sidecar_root.join(".venv").join("bin").join("python"),
            ];
            for py in candidates {
                if py.is_file() {
                    let mut cfg =
                        Self::new(py, vec!["-u".into(), "-m".into(), "graphy_worker".into()]);
                    cfg.env
                        .push(("PYTHONPATH".into(), src.to_string_lossy().into_owned()));
                    return Ok(cfg);
                }
            }
        }

        Err(
            "Offline Python 3.12 statistical worker was not found. Reinstall Graphy or configure sidecar/python/.venv."
                .into(),
        )
    }
}

fn find_sidecar_src(hint: Option<&Path>) -> Option<PathBuf> {
    let mut bases = Vec::new();
    if let Some(h) = hint {
        bases.push(h.to_path_buf());
    }
    if let Ok(cwd) = std::env::current_dir() {
        let mut cur: Option<&Path> = Some(cwd.as_path());
        while let Some(p) = cur {
            bases.push(p.to_path_buf());
            cur = p.parent();
        }
    }
    for base in bases {
        let candidate = base.join("sidecar").join("python").join("src");
        if candidate.is_dir() {
            return Some(candidate);
        }
    }
    None
}

#[derive(Clone, Default)]
pub struct CancelToken {
    cancelled: Arc<AtomicBool>,
}

impl CancelToken {
    pub fn new() -> Self {
        Self::default()
    }
    pub fn cancel(&self) {
        self.cancelled.store(true, Ordering::SeqCst);
    }
    pub fn is_cancelled(&self) -> bool {
        self.cancelled.load(Ordering::SeqCst)
    }
}

pub struct JobRequest {
    pub session: String,
    pub node: String,
    pub generation: u64,
    pub operation: String,
    pub operation_version: u32,
    pub options: Json,
    pub inputs: Vec<AnalysisInputRef>,
    pub attachments: Vec<EncodedAttachment>,
    pub input_fingerprint: String,
}

#[derive(Clone, Debug)]
pub struct JobOutput {
    pub tabs: Vec<ResultTabData>,
    pub warnings: Vec<AnalysisWarning>,
    pub provenance: Provenance,
}

#[derive(Clone, Debug)]
pub enum ComputeError {
    Application(AnalysisError),
    Cancelled,
    Timeout(String),
    IncompatibleWorker(String),
    WorkerCrashed { message: String, stderr: Vec<String> },
    SpawnFailed(String),
}

impl ComputeError {
    pub fn to_analysis_error(&self) -> AnalysisError {
        match self {
            Self::Application(e) => e.clone(),
            Self::Cancelled => AnalysisError {
                code: ERR_CANCELLED,
                message: "Analysis was cancelled.".into(),
                data: None,
            },
            Self::Timeout(msg) => AnalysisError {
                code: -32014,
                message: msg.clone(),
                data: Some(json!({ "reason": "timeout" })),
            },
            Self::IncompatibleWorker(msg) => AnalysisError {
                code: -32010,
                message: msg.clone(),
                data: Some(json!({ "reason": "incompatibleWorker" })),
            },
            Self::WorkerCrashed { message, .. } => AnalysisError {
                code: -32603,
                message: message.clone(),
                data: Some(json!({ "reason": "workerCrashed" })),
            },
            Self::SpawnFailed(msg) => AnalysisError {
                code: -32603,
                message: msg.clone(),
                data: Some(json!({ "reason": "spawnFailed" })),
            },
        }
    }
}

impl std::fmt::Display for ComputeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.to_analysis_error().message)
    }
}

impl std::error::Error for ComputeError {}

enum ReaderEvent {
    Response {
        id: String,
        result: Json,
        attachments: Vec<(AttachmentDescriptor, Vec<u8>)>,
    },
    Error {
        id: String,
        error: AnalysisError,
    },
    Progress(AnalysisProgressParams),
    ProtocolError(String),
    Eof,
}

struct LiveWorker {
    child: Child,
    stdin: BufWriter<ChildStdin>,
    rx: mpsc::Receiver<ReaderEvent>,
    reader_thread: Option<JoinHandle<()>>,
    stderr_thread: Option<JoinHandle<()>>,
    stderr_tail: Arc<Mutex<VecDeque<String>>>,
    handshake: WorkerHelloResult,
}

impl LiveWorker {
    fn stderr_snapshot(&self) -> Vec<String> {
        self.stderr_tail
            .lock()
            .map(|q| q.iter().cloned().collect())
            .unwrap_or_default()
    }

    fn kill_and_reap(mut self) {
        drop(self.stdin);
        let _ = self.child.kill();
        let _ = self.child.wait();
        if let Some(t) = self.reader_thread.take() {
            let _ = t.join();
        }
        if let Some(t) = self.stderr_thread.take() {
            let _ = t.join();
        }
    }
}

/// Supervises a persistent Python 3.12 worker process for one active analysis at a time.
pub struct WorkerSupervisor {
    config: WorkerConfig,
    worker: Option<LiveWorker>,
    seq: AtomicU64,
}

impl WorkerSupervisor {
    pub fn new(config: WorkerConfig) -> Self {
        Self {
            config,
            worker: None,
            seq: AtomicU64::new(0),
        }
    }

    pub fn handshake(&mut self) -> Result<WorkerHelloResult, ComputeError> {
        self.ensure_worker()?;
        Ok(self.worker.as_ref().unwrap().handshake.clone())
    }

    pub fn is_alive(&self) -> bool {
        self.worker.is_some()
    }

    fn next_id(&self, prefix: &str) -> String {
        let n = self.seq.fetch_add(1, Ordering::Relaxed) + 1;
        format!("{prefix}-{n}")
    }

    fn ensure_worker(&mut self) -> Result<(), ComputeError> {
        if let Some(w) = &mut self.worker {
            if let Ok(None) = w.child.try_wait() {
                return Ok(());
            }
            if let Some(dead) = self.worker.take() {
                dead.kill_and_reap();
            }
        }

        let mut cmd = Command::new(&self.config.program);
        cmd.args(&self.config.args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONUTF8", "1");

        if let Some(cwd) = &self.config.cwd {
            cmd.current_dir(cwd);
        }
        for (k, v) in &self.config.env {
            cmd.env(k, v);
        }
        #[cfg(windows)]
        {
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child = cmd.spawn().map_err(|e| {
            ComputeError::SpawnFailed(format!(
                "Could not launch Python statistical worker ({}): {e}",
                self.config.program.display()
            ))
        })?;

        let stdin = BufWriter::new(
            child
                .stdin
                .take()
                .ok_or_else(|| ComputeError::SpawnFailed("Worker stdin unavailable.".into()))?,
        );
        let mut stdout = child
            .stdout
            .take()
            .ok_or_else(|| ComputeError::SpawnFailed("Worker stdout unavailable.".into()))?;
        let stderr = child
            .stderr
            .take()
            .ok_or_else(|| ComputeError::SpawnFailed("Worker stderr unavailable.".into()))?;

        // Drain stderr continuously so the child can never deadlock on stderr pipe pressure.
        let stderr_tail = Arc::new(Mutex::new(VecDeque::with_capacity(64)));
        let tail_clone = stderr_tail.clone();
        let stderr_thread = thread::spawn(move || {
            let reader = BufReader::new(stderr);
            for line in reader.lines().map_while(Result::ok) {
                let redacted = redact_diagnostic_line(&line);
                if let Ok(mut q) = tail_clone.lock() {
                    if q.len() >= 64 {
                        q.pop_front();
                    }
                    q.push_back(redacted);
                }
            }
        });

        let (tx, rx) = mpsc::sync_channel::<ReaderEvent>(32);
        let budget_limit = self.config.memory_budget;
        let reader_thread = thread::spawn(move || {
            loop {
                let frame = match read_frame(&mut stdout) {
                    Ok(f) => f,
                    Err(FrameError::Eof) => {
                        let _ = tx.send(ReaderEvent::Eof);
                        break;
                    }
                    Err(e) => {
                        let _ = tx.send(ReaderEvent::ProtocolError(e.to_string()));
                        break;
                    }
                };
                let Frame::Json(json_bytes) = frame else {
                    let _ = tx.send(ReaderEvent::ProtocolError(
                        "Unexpected binary or end frame outside attachment sequence.".into(),
                    ));
                    break;
                };
                match decode_incoming(&json_bytes) {
                    Ok(IncomingControl::Progress(p)) => {
                        let _ = tx.try_send(ReaderEvent::Progress(p));
                    }
                    Ok(IncomingControl::Error { id, error }) => {
                        if tx.send(ReaderEvent::Error { id, error }).is_err() {
                            break;
                        }
                    }
                    Ok(IncomingControl::Response {
                        id,
                        result,
                        attachments,
                    }) => {
                        let mut remaining = budget_limit;
                        let mut pairs = Vec::with_capacity(attachments.len());
                        let mut failed = None;
                        for desc in attachments {
                            match read_attachment(&mut stdout, &mut remaining) {
                                Ok(bytes) => pairs.push((desc, bytes)),
                                Err(e) => {
                                    failed = Some(e.to_string());
                                    break;
                                }
                            }
                        }
                        if let Some(err) = failed {
                            let _ = tx.send(ReaderEvent::ProtocolError(err));
                            break;
                        }
                        if tx
                            .send(ReaderEvent::Response {
                                id,
                                result,
                                attachments: pairs,
                            })
                            .is_err()
                        {
                            break;
                        }
                    }
                    Err(e) => {
                        let _ = tx.send(ReaderEvent::ProtocolError(e));
                        break;
                    }
                }
            }
        });

        let mut live = LiveWorker {
            child,
            stdin,
            rx,
            reader_thread: Some(reader_thread),
            stderr_thread: Some(stderr_thread),
            stderr_tail,
            handshake: WorkerHelloResult {
                protocol_version: 0,
                build_id: String::new(),
                python_version: String::new(),
                packages: BTreeMap::new(),
                operations: BTreeMap::new(),
            },
        };

        // Perform protocol handshake before accepting any jobs.
        let hello_id = self.next_id("hello");
        let hello_params = serde_json::to_value(WorkerHelloParams {
            protocol_versions: vec![PROTOCOL_VERSION_1],
        })
        .map_err(|e| ComputeError::SpawnFailed(e.to_string()))?;
        let payload = encode_request(&hello_id, "worker.hello", hello_params)
            .map_err(ComputeError::SpawnFailed)?;
        if let Err(e) =
            write_frame(&mut live.stdin, &Frame::Json(payload)).and_then(|_| live.stdin.flush().map_err(FrameError::from))
        {
            let tail = live.stderr_snapshot();
            live.kill_and_reap();
            return Err(ComputeError::WorkerCrashed {
                message: format!("Failed to send worker.hello: {e}"),
                stderr: tail,
            });
        }

        let deadline = Instant::now() + self.config.handshake_timeout;
        loop {
            let now = Instant::now();
            if now >= deadline {
                let tail = live.stderr_snapshot();
                live.kill_and_reap();
                return Err(ComputeError::WorkerCrashed {
                    message: "Timed out waiting for Python worker handshake.".into(),
                    stderr: tail,
                });
            }
            match live.rx.recv_timeout(deadline - now) {
                Ok(ReaderEvent::Response {
                    id,
                    result,
                    attachments,
                }) => {
                    if id != hello_id || !attachments.is_empty() {
                        live.kill_and_reap();
                        return Err(ComputeError::IncompatibleWorker(
                            "Malformed worker.hello response.".into(),
                        ));
                    }
                    let hello: WorkerHelloResult = serde_json::from_value(result).map_err(|e| {
                        ComputeError::IncompatibleWorker(format!(
                            "Invalid worker.hello payload: {e}"
                        ))
                    })?;
                    if hello.protocol_version != PROTOCOL_VERSION_1
                        || hello.build_id.is_empty()
                        || hello.python_version.is_empty()
                    {
                        live.kill_and_reap();
                        return Err(ComputeError::IncompatibleWorker(format!(
                            "Incompatible worker protocol version {} (expected {}).",
                            hello.protocol_version, PROTOCOL_VERSION_1
                        )));
                    }
                    live.handshake = hello;
                    self.worker = Some(live);
                    return Ok(());
                }
                Ok(ReaderEvent::Error { error, .. }) => {
                    live.kill_and_reap();
                    return Err(ComputeError::IncompatibleWorker(error.message));
                }
                Ok(ReaderEvent::Progress(_)) => continue,
                Ok(ReaderEvent::ProtocolError(msg)) => {
                    let tail = live.stderr_snapshot();
                    live.kill_and_reap();
                    return Err(ComputeError::WorkerCrashed {
                        message: format!("Worker handshake protocol failure: {msg}"),
                        stderr: tail,
                    });
                }
                Ok(ReaderEvent::Eof) | Err(mpsc::RecvTimeoutError::Disconnected) => {
                    let tail = live.stderr_snapshot();
                    live.kill_and_reap();
                    return Err(ComputeError::WorkerCrashed {
                        message: "Python worker exited before completing handshake.".into(),
                        stderr: tail,
                    });
                }
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
            }
        }
    }

    /// Executes one analysis job, retrying a crashed current job at most once with a fresh worker
    /// and a new request ID. Never retries invalid data, cancellation, or application errors.
    pub fn execute_job<F>(
        &mut self,
        job: &JobRequest,
        cancel: &CancelToken,
        mut on_progress: F,
    ) -> Result<JobOutput, ComputeError>
    where
        F: FnMut(f64),
    {
        if cancel.is_cancelled() {
            return Err(ComputeError::Cancelled);
        }

        // Enforce outbound memory budget before touching the worker pipe.
        let total_bytes: usize = job.attachments.iter().map(|a| a.ipc_bytes.len()).sum();
        if total_bytes > self.config.memory_budget {
            return Err(ComputeError::Application(AnalysisError {
                code: -32014,
                message: format!(
                    "Job input size ({total_bytes} bytes) exceeds worker memory budget ({} bytes).",
                    self.config.memory_budget
                ),
                data: Some(json!({ "reason": "memoryBudget" })),
            }));
        }

        let mut last_crash: Option<ComputeError> = None;
        for attempt in 0..2 {
            if cancel.is_cancelled() {
                return Err(ComputeError::Cancelled);
            }
            match self.execute_once(job, cancel, &mut on_progress) {
                Ok(out) => return Ok(out),
                Err(err @ ComputeError::WorkerCrashed { .. }) if attempt == 0 && !cancel.is_cancelled() => {
                    last_crash = Some(err);
                    continue;
                }
                Err(err) => return Err(err),
            }
        }
        Err(last_crash.unwrap_or_else(|| ComputeError::WorkerCrashed {
            message: "Python worker crashed twice while executing job.".into(),
            stderr: Vec::new(),
        }))
    }

    fn execute_once<F>(
        &mut self,
        job: &JobRequest,
        cancel: &CancelToken,
        on_progress: &mut F,
    ) -> Result<JobOutput, ComputeError>
    where
        F: FnMut(f64),
    {
        self.ensure_worker()?;
        let job_id = self.next_id("job");

        let handshake = self.worker.as_ref().unwrap().handshake.clone();
        if let Some(&supported_ver) = handshake.operations.get(&job.operation) {
            if supported_ver != job.operation_version {
                return Err(ComputeError::Application(AnalysisError {
                    code: -32010,
                    message: format!(
                        "Worker supports '{}' v{supported_ver}, not v{}.",
                        job.operation, job.operation_version
                    ),
                    data: Some(json!({ "operation": job.operation, "version": job.operation_version })),
                }));
            }
        }

        let params = AnalysisRunParams {
            session: job.session.clone(),
            node: job.node.clone(),
            generation: job.generation.to_string(),
            operation: job.operation.clone(),
            operation_version: job.operation_version,
            options: job.options.clone(),
            inputs: job.inputs.clone(),
            attachments: job.attachments.iter().map(|a| a.descriptor.clone()).collect(),
        };
        let params_val = serde_json::to_value(&params)
            .map_err(|e| ComputeError::Application(AnalysisError {
                code: -32602,
                message: format!("Invalid analysis parameters: {e}"),
                data: None,
            }))?;
        let req_bytes = encode_request(&job_id, "analysis.run", params_val).map_err(|e| {
            ComputeError::Application(AnalysisError {
                code: -32602,
                message: e,
                data: None,
            })
        })?;

        // Write JSON control frame + sequential attachment streams without interleaving.
        let write_res = {
            let live = self.worker.as_mut().unwrap();
            let mut r = write_frame(&mut live.stdin, &Frame::Json(req_bytes));
            if r.is_ok() {
                for att in &job.attachments {
                    r = write_attachment(&mut live.stdin, &att.ipc_bytes, DEFAULT_CHUNK_LEN);
                    if r.is_err() {
                        break;
                    }
                }
            }
            if r.is_ok() {
                r = live.stdin.flush().map_err(FrameError::from);
            }
            r
        };
        if let Err(e) = write_res {
            let tail = self.kill_current();
            return Err(ComputeError::WorkerCrashed {
                message: format!("Failed writing analysis request to worker: {e}"),
                stderr: tail,
            });
        }

        // The limit is on silence, so long jobs that keep reporting progress may finish.
        let mut last_sign = Instant::now();
        let mut furthest = 0.0;
        let mut cancel_sent_at: Option<Instant> = None;
        let mut timed_out = false;

        loop {
            let now = Instant::now();
            if cancel.is_cancelled() && cancel_sent_at.is_none() {
                self.send_cancel(&job_id);
                cancel_sent_at = Some(now);
            } else if now.duration_since(last_sign) >= self.config.job_timeout
                && cancel_sent_at.is_none()
            {
                timed_out = true;
                self.send_cancel(&job_id);
                cancel_sent_at = Some(now);
            }

            if let Some(sent) = cancel_sent_at {
                if now.duration_since(sent) >= self.config.cancel_grace_period {
                    self.kill_current();
                    return if timed_out {
                        Err(ComputeError::Timeout(format!(
                            "Analysis '{}' made no progress for {:?}, so it was stopped.",
                            job.operation, self.config.job_timeout
                        )))
                    } else {
                        Err(ComputeError::Cancelled)
                    };
                }
            }

            let event = {
                let live = self.worker.as_ref().unwrap();
                live.rx.recv_timeout(Duration::from_millis(25))
            };

            match event {
                Ok(ReaderEvent::Progress(p)) => {
                    if p.job_id == job_id && !cancel.is_cancelled() {
                        if p.fraction > furthest {
                            furthest = p.fraction;
                            last_sign = Instant::now();
                        }
                        on_progress(p.fraction);
                    }
                }
                Ok(ReaderEvent::Response {
                    id,
                    result,
                    attachments,
                }) => {
                    if id != job_id {
                        // Obsolete or mismatched response -> stream protocol mismatch; restart.
                        let tail = self.kill_current();
                        return Err(ComputeError::WorkerCrashed {
                            message: format!(
                                "Worker replied with unexpected job ID '{id}' (expected '{job_id}')."
                            ),
                            stderr: tail,
                        });
                    }
                    if cancel.is_cancelled() {
                        return Err(ComputeError::Cancelled);
                    }
                    let parsed: AnalysisRunResult = match serde_json::from_value(result) {
                        Ok(r) => r,
                        Err(e) => {
                            let tail = self.kill_current();
                            return Err(ComputeError::WorkerCrashed {
                                message: format!("Malformed analysis.run result: {e}"),
                                stderr: tail,
                            });
                        }
                    };
                    if parsed.session != job.session
                        || parsed.node != job.node
                        || parsed.generation != job.generation.to_string()
                    {
                        let tail = self.kill_current();
                        return Err(ComputeError::WorkerCrashed {
                            message: "Worker returned mismatched session/node/generation identity."
                                .into(),
                            stderr: tail,
                        });
                    }

                    let mut tabs = parsed.tabs;
                    let mut remaining_decoded = self.config.memory_budget;
                    for (desc, ipc_bytes) in attachments {
                        let table = match decode_result_table_attachment(
                            &desc,
                            &ipc_bytes,
                            remaining_decoded,
                        ) {
                            Ok(t) => t,
                            Err(e) => {
                                let tail = self.kill_current();
                                return Err(ComputeError::WorkerCrashed {
                                    message: format!("Invalid worker Arrow attachment: {e}"),
                                    stderr: tail,
                                });
                            }
                        };
                        remaining_decoded = remaining_decoded.saturating_sub(ipc_bytes.len());
                        let target_tab_id = desc.tab_id.as_deref();
                        let tab = tabs
                            .iter_mut()
                            .find(|t| {
                                t.attachment.as_deref() == Some(desc.id.as_str())
                                    || target_tab_id == Some(t.id.as_str())
                            });
                        if let Some(tab) = tab {
                            tab.tables.push(table);
                            if tab.attachment.as_deref() == Some(desc.id.as_str()) {
                                tab.attachment = None;
                            }
                        } else {
                            let tail = self.kill_current();
                            return Err(ComputeError::WorkerCrashed {
                                message: format!(
                                    "Worker sent unreferenced result attachment '{}'.",
                                    desc.id
                                ),
                                stderr: tail,
                            });
                        }
                    }

                    for tab in &tabs {
                        if let Err(e) = tab.validate() {
                            let tail = self.kill_current();
                            return Err(ComputeError::WorkerCrashed {
                                message: format!("Worker produced invalid tab '{}': {e}", tab.id),
                                stderr: tail,
                            });
                        }
                    }

                    let provenance = Provenance {
                        operation: job.operation.clone(),
                        operation_version: job.operation_version,
                        options: job.options.clone(),
                        input_fingerprint: job.input_fingerprint.clone(),
                        worker_build_id: handshake.build_id,
                        python_version: handshake.python_version,
                        packages: handshake.packages,
                        seed: parsed.seed,
                    };

                    return Ok(JobOutput {
                        tabs,
                        warnings: parsed.warnings,
                        provenance,
                    });
                }
                Ok(ReaderEvent::Error { id, error }) => {
                    if id != job_id {
                        let tail = self.kill_current();
                        return Err(ComputeError::WorkerCrashed {
                            message: format!(
                                "Worker error ID '{id}' did not match active job '{job_id}'."
                            ),
                            stderr: tail,
                        });
                    }
                    if error.code == ERR_CANCELLED || cancel.is_cancelled() {
                        return if timed_out {
                            Err(ComputeError::Timeout(format!(
                                "Analysis '{}' made no progress for {:?}, so it was stopped.",
                                job.operation, self.config.job_timeout
                            )))
                        } else {
                            Err(ComputeError::Cancelled)
                        };
                    }
                    return Err(ComputeError::Application(error));
                }
                Ok(ReaderEvent::ProtocolError(msg)) => {
                    let tail = self.kill_current();
                    return Err(ComputeError::WorkerCrashed {
                        message: format!("Worker protocol violation: {msg}"),
                        stderr: tail,
                    });
                }
                Ok(ReaderEvent::Eof) | Err(mpsc::RecvTimeoutError::Disconnected) => {
                    let tail = self.kill_current();
                    return Err(ComputeError::WorkerCrashed {
                        message: "Python worker terminated unexpectedly during computation.".into(),
                        stderr: tail,
                    });
                }
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
            }
        }
    }

    fn send_cancel(&mut self, job_id: &str) {
        if let Some(live) = self.worker.as_mut() {
            if let Ok(params) = serde_json::to_value(AnalysisCancelParams {
                job_id: job_id.to_owned(),
            }) {
                if let Ok(payload) = encode_notification("analysis.cancel", params) {
                    let _ = write_frame(&mut live.stdin, &Frame::Json(payload));
                    let _ = live.stdin.flush();
                }
            }
        }
    }

    fn kill_current(&mut self) -> Vec<String> {
        if let Some(live) = self.worker.take() {
            let tail = live.stderr_snapshot();
            live.kill_and_reap();
            tail
        } else {
            Vec::new()
        }
    }

    pub fn shutdown(&mut self) {
        let Some(mut live) = self.worker.take() else {
            return;
        };
        let id = self.next_id("shutdown");
        if let Ok(payload) = encode_request(&id, "worker.shutdown", json!({})) {
            let _ = write_frame(&mut live.stdin, &Frame::Json(payload));
            let _ = live.stdin.flush();
            let deadline = Instant::now() + Duration::from_secs(2);
            while Instant::now() < deadline {
                match live.rx.recv_timeout(Duration::from_millis(50)) {
                    Ok(ReaderEvent::Response { id: rid, .. }) if rid == id => break,
                    Ok(ReaderEvent::Eof) | Err(mpsc::RecvTimeoutError::Disconnected) => break,
                    _ => {}
                }
            }
        }
        // Wait briefly for clean exit, then force kill & reap.
        drop(live.stdin);
        let exit_deadline = Instant::now() + Duration::from_millis(500);
        while Instant::now() < exit_deadline {
            if let Ok(Some(_)) = live.child.try_wait() {
                break;
            }
            thread::sleep(Duration::from_millis(20));
        }
        let _ = live.child.kill();
        let _ = live.child.wait();
        if let Some(t) = live.reader_thread.take() {
            let _ = t.join();
        }
        if let Some(t) = live.stderr_thread.take() {
            let _ = t.join();
        }
    }
}

impl Drop for WorkerSupervisor {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// Redacts filesystem paths and numeric measurements from worker stderr before storing in logs.
pub fn redact_diagnostic_line(line: &str) -> String {
    let mut out = Vec::new();
    for token in line.split_whitespace() {
        let looks_like_path = token.contains(":\\")
            || token.starts_with('/')
            || token.starts_with("\\\\")
            || token.contains(".graphy")
            || token.contains(".pzfx");
        let cleaned = token.trim_matches(|c: char| ",;:()[]{}\"'".contains(c));
        let looks_like_num = !cleaned.is_empty()
            && cleaned.parse::<f64>().is_ok()
            && cleaned.len() > 2;
        if looks_like_path {
            out.push("<path>");
        } else if looks_like_num {
            out.push("<num>");
        } else {
            out.push(token);
        }
    }
    let joined = out.join(" ");
    if joined.len() > 512 {
        format!("{}…", &joined[..512])
    } else {
        joined
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_paths_and_numbers_in_diagnostics() {
        let msg = redact_diagnostic_line(
            "Warning in /home/user/secret/data.graphy at C:\\Users\\Alice\\exp.py value 123.456 failed",
        );
        assert!(!msg.contains("Alice"));
        assert!(!msg.contains("secret"));
        assert!(!msg.contains("123.456"));
        assert!(msg.contains("<path>"));
        assert!(msg.contains("<num>"));
    }
}
