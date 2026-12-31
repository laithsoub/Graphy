//! Local application settings (never stored in `.graphy` projects) and GitHub update fetcher
//! supporting fine-grained Personal Access Tokens, GitHub Actions Windows artifacts, and Releases.
use base64::Engine as _;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

const DEFAULT_REPO: &str = "laithsoub/Graphy";
const DEFAULT_WORKFLOW: &str = "desktop.yml";
const DEFAULT_BRANCH: &str = "main";
const DEFAULT_ARTIFACT: &str = "Graphy-Windows-x64";
const MAX_DOWNLOAD_BYTES: u64 = 512 * 1024 * 1024; // 512 MiB cap

pub const BUILD_VERSION: &str = env!("CARGO_PKG_VERSION");
pub const BUILD_SHA: &str = env!("GRAPHY_BUILD_SHA");
pub const BUILD_SHORT_SHA: &str = env!("GRAPHY_BUILD_SHORT_SHA");

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub enum UpdateSource {
    Actions,
    Releases,
}

impl Default for UpdateSource {
    fn default() -> Self {
        Self::Actions
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct StoredSettings {
    #[serde(default = "default_repo")]
    repo: String,
    #[serde(default)]
    source: UpdateSource,
    #[serde(default = "default_workflow")]
    workflow: String,
    #[serde(default = "default_branch")]
    branch: String,
    #[serde(default = "default_artifact")]
    artifact_name: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    token_protected: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    token_hint: Option<String>,
}

fn default_repo() -> String {
    DEFAULT_REPO.to_owned()
}
fn default_workflow() -> String {
    DEFAULT_WORKFLOW.to_owned()
}
fn default_branch() -> String {
    DEFAULT_BRANCH.to_owned()
}
fn default_artifact() -> String {
    DEFAULT_ARTIFACT.to_owned()
}

impl Default for StoredSettings {
    fn default() -> Self {
        Self {
            repo: default_repo(),
            source: UpdateSource::Actions,
            workflow: default_workflow(),
            branch: default_branch(),
            artifact_name: default_artifact(),
            token_protected: None,
            token_hint: None,
        }
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SaveSettingsInput {
    pub repo: Option<String>,
    pub source: Option<UpdateSource>,
    pub workflow: Option<String>,
    pub branch: Option<String>,
    pub artifact_name: Option<String>,
    pub token: Option<String>,
    #[serde(default)]
    pub clear_token: bool,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct InstallUpdateInput {
    pub download_url: String,
    pub expected_name: Option<String>,
    pub expected_sha256: Option<String>,
    #[serde(default)]
    pub is_zip: bool,
    #[serde(default)]
    pub launch: bool,
}

fn settings_path(config_dir: &Path) -> PathBuf {
    config_dir.join("settings.json")
}

fn validate_repo(repo: &str) -> Result<String, String> {
    let trimmed = repo.trim();
    let mut parts = trimmed.split('/');
    let Some(owner) = parts.next() else {
        return Err("Repository must be in owner/repo format.".into());
    };
    let Some(name) = parts.next() else {
        return Err("Repository must be in owner/repo format.".into());
    };
    if parts.next().is_some()
        || owner.is_empty()
        || name.is_empty()
        || !owner
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.')
        || !name
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.')
    {
        return Err("Repository must be in owner/repo format (letters, digits, -, _, .).".into());
    }
    Ok(format!("{owner}/{name}"))
}

fn validate_token_segment(value: &str, label: &str) -> Result<String, String> {
    let trimmed = value.trim();
    if trimmed.is_empty()
        || trimmed.len() > 128
        || trimmed.contains("..")
        || trimmed.contains('/')
        || trimmed.contains('\\')
        || trimmed.chars().any(char::is_control)
    {
        return Err(format!("Invalid {label}."));
    }
    Ok(trimmed.to_owned())
}

#[cfg(windows)]
fn protect_secret(plaintext: &str) -> Result<String, String> {
    use windows_sys::Win32::Security::Cryptography::{
        CryptProtectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };
    use windows_sys::Win32::Foundation::LocalFree;

    let bytes = plaintext.as_bytes();
    let in_blob = CRYPT_INTEGER_BLOB {
        cbData: bytes.len() as u32,
        pbData: bytes.as_ptr() as *mut u8,
    };
    let mut out_blob = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptProtectData(
            &in_blob,
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null_mut(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        )
    };
    if ok == 0 || out_blob.pbData.is_null() {
        return Err("Windows DPAPI failed to encrypt the GitHub token.".into());
    }
    let enc = unsafe { std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize) };
    let encoded = base64::engine::general_purpose::STANDARD.encode(enc);
    unsafe {
        LocalFree(out_blob.pbData as _);
    }
    Ok(format!("dpapi:{encoded}"))
}

#[cfg(windows)]
fn unprotect_secret(stored: &str) -> Result<String, String> {
    use windows_sys::Win32::Security::Cryptography::{
        CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };
    use windows_sys::Win32::Foundation::LocalFree;

    let Some(b64) = stored.strip_prefix("dpapi:") else {
        return Err("Stored token format is invalid; please re-enter your GitHub token.".into());
    };
    let raw = base64::engine::general_purpose::STANDARD
        .decode(b64)
        .map_err(|_| "Corrupted stored GitHub token.")?;
    let in_blob = CRYPT_INTEGER_BLOB {
        cbData: raw.len() as u32,
        pbData: raw.as_ptr() as *mut u8,
    };
    let mut out_blob = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptUnprotectData(
            &in_blob,
            std::ptr::null_mut(),
            std::ptr::null(),
            std::ptr::null_mut(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        )
    };
    if ok == 0 || out_blob.pbData.is_null() {
        return Err("Could not decrypt stored GitHub token; please re-enter it in Settings.".into());
    }
    let plain = unsafe { std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize) };
    let text = String::from_utf8(plain.to_vec())
        .map_err(|_| "Decrypted token is not valid UTF-8.")?;
    unsafe {
        LocalFree(out_blob.pbData as _);
    }
    Ok(text)
}

#[cfg(not(windows))]
fn protect_secret(plaintext: &str) -> Result<String, String> {
    let encoded = base64::engine::general_purpose::STANDARD.encode(plaintext.as_bytes());
    Ok(format!("local:{encoded}"))
}

#[cfg(not(windows))]
fn unprotect_secret(stored: &str) -> Result<String, String> {
    let Some(b64) = stored.strip_prefix("local:") else {
        return Err("Stored token format is invalid; please re-enter your GitHub token.".into());
    };
    let raw = base64::engine::general_purpose::STANDARD
        .decode(b64)
        .map_err(|_| "Corrupted stored GitHub token.")?;
    String::from_utf8(raw).map_err(|_| "Stored token is not valid UTF-8.".into())
}

fn load_stored(config_dir: &Path) -> StoredSettings {
    let path = settings_path(config_dir);
    let Ok(text) = fs::read_to_string(path) else {
        return StoredSettings::default();
    };
    serde_json::from_str(&text).unwrap_or_default()
}

fn write_stored(config_dir: &Path, settings: &StoredSettings) -> Result<(), String> {
    fs::create_dir_all(config_dir).map_err(|e| format!("Could not create settings folder: {e}"))?;
    let path = settings_path(config_dir);
    let json_text = serde_json::to_string_pretty(settings).map_err(|e| e.to_string())?;
    let mut tmp = tempfile::NamedTempFile::new_in(config_dir)
        .map_err(|e| format!("Could not create temp settings file: {e}"))?;
    tmp.write_all(json_text.as_bytes())
        .map_err(|e| e.to_string())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = tmp
            .as_file()
            .set_permissions(fs::Permissions::from_mode(0o600));
    }
    tmp.as_file().sync_all().map_err(|e| e.to_string())?;
    tmp.persist(&path).map_err(|e| e.to_string())?;
    Ok(())
}

fn public_settings_json(s: &StoredSettings) -> Value {
    json!({
        "repo": s.repo,
        "source": s.source,
        "workflow": s.workflow,
        "branch": s.branch,
        "artifactName": s.artifact_name,
        "hasToken": s.token_protected.is_some(),
        "tokenHint": s.token_hint,
        "currentVersion": BUILD_VERSION,
        "runNumber": env!("GRAPHY_RUN_NUMBER").parse::<u64>().ok(),
        "currentCommit": BUILD_SHA,
        "currentShortCommit": BUILD_SHORT_SHA,
    })
}

pub fn get_settings(config_dir: &Path) -> Value {
    public_settings_json(&load_stored(config_dir))
}

pub fn save_settings(config_dir: &Path, input: SaveSettingsInput) -> Result<Value, String> {
    let mut stored = load_stored(config_dir);
    if let Some(repo) = input.repo {
        stored.repo = validate_repo(&repo)?;
    }
    if let Some(source) = input.source {
        stored.source = source;
    }
    if let Some(wf) = input.workflow {
        stored.workflow = validate_token_segment(&wf, "workflow filename")?;
    }
    if let Some(br) = input.branch {
        stored.branch = validate_token_segment(&br, "branch name")?;
    }
    if let Some(art) = input.artifact_name {
        stored.artifact_name = validate_token_segment(&art, "artifact name")?;
    }
    if input.clear_token {
        stored.token_protected = None;
        stored.token_hint = None;
    } else if let Some(tok) = input.token {
        let trimmed = tok.trim();
        if !trimmed.is_empty() {
            if trimmed.chars().any(char::is_control) || trimmed.len() > 512 {
                return Err("Invalid GitHub token format.".into());
            }
            stored.token_protected = Some(protect_secret(trimmed)?);
            let tail: String = trimmed
                .chars()
                .rev()
                .take(4)
                .collect::<Vec<_>>()
                .into_iter()
                .rev()
                .collect();
            stored.token_hint = Some(format!("…{tail}"));
        }
    }
    write_stored(config_dir, &stored)?;
    Ok(public_settings_json(&stored))
}

fn http_agent() -> Result<ureq::Agent, String> {
    let tls = native_tls::TlsConnector::new()
        .map_err(|e| format!("Could not initialize system TLS (Schannel/native-tls): {e}"))?;
    Ok(ureq::AgentBuilder::new()
        .tls_connector(std::sync::Arc::new(tls))
        .timeout_connect(Duration::from_secs(15))
        .timeout_read(Duration::from_secs(120))
        .redirects(0)
        .build())
}

fn github_error_detail(resp: ureq::Response) -> String {
    resp.into_json::<Value>()
        .ok()
        .and_then(|v| v["message"].as_str().map(str::to_owned))
        .filter(|s| !s.is_empty())
        .map(|m| format!(" ({m})"))
        .unwrap_or_default()
}

fn github_get_json(agent: &ureq::Agent, url: &str, token: Option<&str>) -> Result<Value, String> {
    let mut req = agent
        .get(url)
        .set("User-Agent", &format!("Graphy/{BUILD_VERSION}"))
        .set("Accept", "application/vnd.github+json")
        .set("X-GitHub-Api-Version", "2022-11-28");
    if let Some(tok) = token {
        req = req.set("Authorization", &format!("Bearer {tok}"));
    }
    match req.call() {
        Ok(resp) => resp
            .into_json::<Value>()
            .map_err(|e| format!("Invalid GitHub JSON response: {e}")),
        Err(ureq::Error::Status(401, resp)) => Err(format!(
            "GitHub rejected the token (HTTP 401){}. Check that your fine-grained PAT is valid and not expired.",
            github_error_detail(resp)
        )),
        Err(ureq::Error::Status(403, resp)) => Err(format!(
            "GitHub denied access (HTTP 403){}. Grant Repository permissions: Actions (Read-only), Contents (Read-only), and Metadata (Read-only) on this repository.",
            github_error_detail(resp)
        )),
        Err(ureq::Error::Status(404, resp)) => Err(format!(
            "Repository, workflow, or release not found on GitHub (HTTP 404){}. Verify the repository name and that your token includes this repository.",
            github_error_detail(resp)
        )),
        Err(ureq::Error::Status(code, resp)) => {
            Err(format!("GitHub API returned HTTP {code}{}.", github_error_detail(resp)))
        }
        Err(ureq::Error::Transport(e)) => {
            Err(format!("Could not reach GitHub (offline or network error): {e}"))
        }
    }
}

// Actions returns a redirect using the GitHub API media type. Release assets
// require the binary media type to select the file rather than its metadata.
fn download_accept(url: &str) -> &'static str {
    if url.contains("/actions/artifacts/") {
        "application/vnd.github+json"
    } else {
        "application/octet-stream"
    }
}

fn newer_build(local: &str, installed: Option<u64>, remote: &str, number: u64) -> bool {
    !remote.is_empty()
        && local != "dev"
        && !local.eq_ignore_ascii_case(remote)
        && installed.is_none_or(|n| number > n)
}

pub fn check_update(config_dir: &Path) -> Result<Value, String> {
    let stored = load_stored(config_dir);
    let token = match stored.token_protected.as_deref() {
        Some(enc) => Some(unprotect_secret(enc)?),
        None => None,
    };
    let agent = http_agent()?;

    match stored.source {
        UpdateSource::Actions => {
            let runs_url = format!(
                "https://api.github.com/repos/{}/actions/workflows/{}/runs?branch={}&status=success&per_page=1",
                stored.repo, stored.workflow, stored.branch
            );
            let runs_json = github_get_json(&agent, &runs_url, token.as_deref())?;
            let run = runs_json["workflow_runs"]
                .as_array()
                .and_then(|arr| arr.first())
                .ok_or("No successful Windows build runs found on that branch yet.")?;

            let run_id = run["id"].as_u64().ok_or("Missing workflow run ID.")?;
            let head_sha = run["head_sha"].as_str().unwrap_or("").to_owned();
            let short_sha: String = head_sha.chars().take(7).collect();
            let commit_msg = run["head_commit"]["message"]
                .as_str()
                .unwrap_or("")
                .lines()
                .next()
                .unwrap_or("")
                .to_owned();
            let published_at = run["updated_at"].as_str().unwrap_or("").to_owned();
            let run_url = run["html_url"].as_str().unwrap_or("").to_owned();
            let run_number = run["run_number"].as_u64().unwrap_or(0);

            let arts_url = format!(
                "https://api.github.com/repos/{}/actions/runs/{}/artifacts",
                stored.repo, run_id
            );
            let arts_json = github_get_json(&agent, &arts_url, token.as_deref())?;
            let artifacts = arts_json["artifacts"]
                .as_array()
                .ok_or("Missing artifacts list on workflow run.")?;
            let artifact = artifacts
                .iter()
                .find(|a| {
                    a["name"].as_str() == Some(stored.artifact_name.as_str())
                        && a["expired"].as_bool() != Some(true)
                })
                .ok_or("Latest successful build has no unexpired Windows installer artifact.")?;

            let download_url = artifact["archive_download_url"]
                .as_str()
                .ok_or("Missing artifact download URL.")?;
            let size_bytes = artifact["size_in_bytes"].as_u64().unwrap_or(0);
            let art_name = artifact["name"]
                .as_str()
                .unwrap_or(&stored.artifact_name)
                .to_owned();
            let expected_sha256 = artifact["digest"]
                .as_str()
                .and_then(|d| d.strip_prefix("sha256:"))
                .map(str::to_owned);

            let installed = if stored.repo.eq_ignore_ascii_case(DEFAULT_REPO)
                && stored.workflow == DEFAULT_WORKFLOW
                && stored.branch == DEFAULT_BRANCH
            {
                env!("GRAPHY_RUN_NUMBER").parse().ok()
            } else {
                None
            };
            let update_available = newer_build(BUILD_SHA, installed, &head_sha, run_number);

            Ok(json!({
                "source": "actions",
                "updateAvailable": update_available,
                "requiresTokenForDownload": true,
                "hasToken": token.is_some(),
                "currentVersion": BUILD_VERSION,
                "currentCommit": BUILD_SHA,
                "currentShortCommit": BUILD_SHORT_SHA,
                "latestLabel": format!("Build #{run_number} ({short_sha})"),
                "commitSha": head_sha,
                "shortSha": short_sha,
                "summary": commit_msg,
                "publishedAt": published_at,
                "artifactName": art_name,
                "sizeBytes": size_bytes,
                "downloadUrl": download_url,
                "expectedSha256": expected_sha256,
                "isZip": true,
                "htmlUrl": run_url,
            }))
        }
        UpdateSource::Releases => {
            let rel_url = format!("https://api.github.com/repos/{}/releases/latest", stored.repo);
            let rel = github_get_json(&agent, &rel_url, token.as_deref())?;
            let tag = rel["tag_name"].as_str().unwrap_or("").to_owned();
            let rel_name = rel["name"].as_str().unwrap_or(&tag).to_owned();
            let notes = rel["body"].as_str().unwrap_or("").to_owned();
            let published_at = rel["published_at"].as_str().unwrap_or("").to_owned();
            let html_url = rel["html_url"].as_str().unwrap_or("").to_owned();

            let assets = rel["assets"].as_array().ok_or("Release has no assets.")?;
            let asset = assets
                .iter()
                .find(|a| {
                    a["name"]
                        .as_str()
                        .is_some_and(|n| n.to_ascii_lowercase().ends_with(".exe"))
                })
                .ok_or("Latest GitHub Release does not contain a Windows .exe installer.")?;

            let asset_name = asset["name"].as_str().unwrap_or("Graphy-setup.exe").to_owned();
            let size_bytes = asset["size"].as_u64().unwrap_or(0);
            // API asset URL works for both public and private repos when requested with Accept: application/octet-stream
            let download_url = asset["url"]
                .as_str()
                .or_else(|| asset["browser_download_url"].as_str())
                .ok_or("Missing release asset download URL.")?;
            let expected_sha256 = asset["digest"]
                .as_str()
                .and_then(|d| d.strip_prefix("sha256:"))
                .map(str::to_owned);

            let remote_ver = tag.trim_start_matches(['v', 'V']);
            let update_available = compare_semver_newer(remote_ver, BUILD_VERSION);

            Ok(json!({
                "source": "releases",
                "updateAvailable": update_available,
                "requiresTokenForDownload": false,
                "hasToken": token.is_some(),
                "currentVersion": BUILD_VERSION,
                "currentCommit": BUILD_SHA,
                "currentShortCommit": BUILD_SHORT_SHA,
                "latestLabel": rel_name,
                "tagName": tag,
                "summary": notes.lines().next().unwrap_or("").to_owned(),
                "publishedAt": published_at,
                "artifactName": asset_name,
                "sizeBytes": size_bytes,
                "downloadUrl": download_url,
                "expectedSha256": expected_sha256,
                "isZip": asset_name.to_ascii_lowercase().ends_with(".zip"),
                "htmlUrl": html_url,
            }))
        }
    }
}

fn compare_semver_newer(remote: &str, current: &str) -> bool {
    let parse = |s: &str| -> Vec<u64> {
        s.split('.')
            .map(|p| {
                p.chars()
                    .take_while(|c| c.is_ascii_digit())
                    .collect::<String>()
                    .parse::<u64>()
                    .unwrap_or(0)
            })
            .collect()
    };
    let r = parse(remote);
    let c = parse(current);
    for i in 0..r.len().max(c.len()) {
        let rv = *r.get(i).unwrap_or(&0);
        let cv = *c.get(i).unwrap_or(&0);
        if rv != cv {
            return rv > cv;
        }
    }
    false
}

fn is_allowed_cdn_url(url: &str) -> bool {
    let Some(rest) = url.strip_prefix("https://") else {
        return false;
    };
    let host = rest.split('/').next().unwrap_or("").to_ascii_lowercase();
    host == "api.github.com"
        || host == "github.com"
        || host.ends_with(".githubusercontent.com")
        || host.ends_with(".blob.core.windows.net")
        || host.ends_with(".github.com")
}

pub fn install_update(
    config_dir: &Path,
    cache_dir: &Path,
    input: InstallUpdateInput,
) -> Result<Value, String> {
    let stored = load_stored(config_dir);
    let expected_prefix = format!("https://api.github.com/repos/{}/", stored.repo);
    let expected_gh_prefix = format!("https://github.com/{}/", stored.repo);
    if !input.download_url.starts_with(&expected_prefix)
        && !input.download_url.starts_with(&expected_gh_prefix)
    {
        return Err("Refused to download from a URL outside the configured GitHub repository.".into());
    }

    let token = match stored.token_protected.as_deref() {
        Some(enc) => Some(unprotect_secret(enc)?),
        None => None,
    };
    if input.download_url.contains("/actions/artifacts/") && token.is_none() {
        return Err(
            "Downloading a GitHub Actions build artifact requires a fine-grained GitHub token with Actions (Read) permission. Add your token in Settings first."
                .into(),
        );
    }

    let agent = http_agent()?;
    let mut req = agent
        .get(&input.download_url)
        .set("User-Agent", &format!("Graphy/{BUILD_VERSION}"))
        .set("Accept", download_accept(&input.download_url))
        .set("X-GitHub-Api-Version", "2022-11-28");
    if let Some(tok) = token.as_deref() {
        req = req.set("Authorization", &format!("Bearer {tok}"));
    }

    let first_resp = req.call().map_err(|e| match e {
        ureq::Error::Status(401 | 403, resp) => format!(
            "GitHub denied the artifact download{}. Confirm your fine-grained PAT grants Repository permissions: Actions (Read-only), Contents (Read-only), and Metadata (Read-only).",
            github_error_detail(resp)
        ),
        ureq::Error::Status(415, _) => "GitHub rejected the download format (HTTP 415). Check the update channel and try again.".to_string(),
        other => format!("Update download failed: {other}"),
    })?;

    // Follow at most one HTTPS redirect WITHOUT forwarding the Authorization header so the PAT
    // is never sent to Azure Blob Storage / CDN hosts.
    let final_resp = if (300..400).contains(&first_resp.status()) {
        let loc = first_resp
            .header("location")
            .ok_or("GitHub redirect missing Location header.")?
            .to_owned();
        if !is_allowed_cdn_url(&loc) {
            return Err("Refused update redirect to an unrecognized host.".into());
        }
        agent
            .get(&loc)
            .set("User-Agent", &format!("Graphy/{BUILD_VERSION}"))
            .call()
            .map_err(|e| format!("Failed downloading update bundle from CDN: {e}"))?
    } else {
        first_resp
    };

    if final_resp.status() != 200 {
        return Err("Unexpected response from the download server.".into());
    }
    let updates_dir = cache_dir.join("updates");
    fs::create_dir_all(&updates_dir)
        .map_err(|e| format!("Could not create updates cache folder: {e}"))?;

    let mut temp_file = tempfile::NamedTempFile::new_in(&updates_dir)
        .map_err(|e| format!("Could not create download temp file: {e}"))?;

    let mut reader = final_resp.into_reader().take(MAX_DOWNLOAD_BYTES + 1);
    let mut hasher = Sha256::new();
    let mut total_bytes = 0u64;
    let mut buf = [0u8; 64 * 1024];
    loop {
        let n = reader
            .read(&mut buf)
            .map_err(|e| format!("Download read error: {e}"))?;
        if n == 0 {
            break;
        }
        total_bytes += n as u64;
        if total_bytes > MAX_DOWNLOAD_BYTES {
            return Err("Downloaded update exceeded 512 MiB safety limit.".into());
        }
        hasher.update(&buf[..n]);
        temp_file
            .write_all(&buf[..n])
            .map_err(|e| format!("Download write error: {e}"))?;
    }
    temp_file.flush().map_err(|e| e.to_string())?;
    let download_sha = hex_digest(hasher.finalize());

    if let Some(expected) = input.expected_sha256.as_deref() {
        if !expected.trim().is_empty() && !download_sha.eq_ignore_ascii_case(expected.trim()) {
            return Err(format!(
                "Update SHA-256 verification failed (expected {expected}, got {download_sha})."
            ));
        }
    }

    let final_exe_path: PathBuf;
    let installer_sha: String;

    if input.is_zip {
        let file = fs::File::open(temp_file.path()).map_err(|e| e.to_string())?;
        let mut archive =
            zip::ZipArchive::new(file).map_err(|e| format!("Invalid artifact ZIP archive: {e}"))?;
        let mut found_idx = None;
        let mut found_name = String::new();
        for i in 0..archive.len() {
            let entry = archive.by_index(i).map_err(|e| e.to_string())?;
            let Some(enclosed) = entry.enclosed_name() else {
                continue;
            };
            if let Some(fname) = enclosed.file_name().and_then(|s| s.to_str()) {
                if fname.to_ascii_lowercase().ends_with(".exe") {
                    found_idx = Some(i);
                    found_name = fname.to_owned();
                    break;
                }
            }
        }
        let idx = found_idx
            .ok_or("Artifact ZIP did not contain a Windows .exe installer.")?;
        let mut entry = archive.by_index(idx).map_err(|e| e.to_string())?;
        let dest_path = updates_dir.join(&found_name);
        let mut out_tmp = tempfile::NamedTempFile::new_in(&updates_dir).map_err(|e| e.to_string())?;
        let mut exe_hasher = Sha256::new();
        let mut extracted = 0u64;
        let mut magic = [0u8; 2];
        let mut magic_len = 0usize;
        loop {
            let n = entry.read(&mut buf).map_err(|e| e.to_string())?;
            if n == 0 {
                break;
            }
            extracted += n as u64;
            if extracted > MAX_DOWNLOAD_BYTES {
                return Err("Extracted installer exceeded 512 MiB safety limit.".into());
            }
            if magic_len < 2 {
                let take = (2 - magic_len).min(n);
                magic[magic_len..magic_len + take].copy_from_slice(&buf[..take]);
                magic_len += take;
            }
            exe_hasher.update(&buf[..n]);
            out_tmp.write_all(&buf[..n]).map_err(|e| e.to_string())?;
        }
        if magic_len < 2 || &magic != b"MZ" {
            return Err("Extracted file is not a valid Windows executable.".into());
        }
        out_tmp.as_file().sync_all().map_err(|e| e.to_string())?;
        out_tmp.persist(&dest_path).map_err(|e| e.to_string())?;
        final_exe_path = dest_path;
        installer_sha = hex_digest(exe_hasher.finalize());
    } else {
        // Verify PE MZ header
        let mut f = fs::File::open(temp_file.path()).map_err(|e| e.to_string())?;
        let mut magic = [0u8; 2];
        f.read_exact(&mut magic)
            .map_err(|_| "Downloaded file is too small to be a Windows installer.")?;
        if &magic != b"MZ" {
            return Err("Downloaded file is not a valid Windows .exe installer.".into());
        }
        let safe_name = input
            .expected_name
            .as_deref()
            .and_then(|s| Path::new(s).file_name())
            .and_then(|s| s.to_str())
            .filter(|s| s.to_ascii_lowercase().ends_with(".exe"))
            .unwrap_or("Graphy-update-setup.exe");
        let dest_path = updates_dir.join(safe_name);
        temp_file.as_file().sync_all().map_err(|e| e.to_string())?;
        temp_file.persist(&dest_path).map_err(|e| e.to_string())?;
        final_exe_path = dest_path;
        installer_sha = download_sha;
    }

    let mut launched = false;
    if input.launch {
        #[cfg(windows)]
        {
            std::process::Command::new(&final_exe_path)
                .spawn()
                .map_err(|e| format!("Could not launch Windows installer: {e}"))?;
            launched = true;
        }
    }

    Ok(json!({
        "installerPath": final_exe_path.to_string_lossy(),
        "sha256": installer_sha,
        "bytes": total_bytes,
        "launched": launched,
    }))
}

fn hex_digest(bytes: impl AsRef<[u8]>) -> String {
    let mut out = String::with_capacity(64);
    for b in bytes.as_ref() {
        use std::fmt::Write;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn actions_and_release_downloads_negotiate_different_formats() {
        let api = "https://api.github.com/repos/laithsoub/Graphy";
        assert_eq!(
            download_accept(&format!("{api}/actions/artifacts/18279104451/zip")),
            "application/vnd.github+json"
        );
        assert_eq!(
            download_accept(&format!("{api}/releases/assets/123")),
            "application/octet-stream"
        );
    }
    #[test]
    fn only_a_newer_successful_build_is_an_update() {
        assert!(!newer_build("fd57696", Some(12), "FD57696", 12));
        assert!(!newer_build("fd57696", Some(12), "older", 11));
        assert!(newer_build("fd57696", Some(12), "newer", 13));
        assert!(newer_build("fd57696", None, "newer", 13));
    }
    #[test]
    fn http_agent_initializes_native_tls() {
        let agent = http_agent().expect("native-tls connector must initialize");
        // Verify non-HTTPS scheme fails normally without panicking, and HTTPS has a real TLS backend
        let err = agent.get("https://127.0.0.1:1/nonexistent").call().unwrap_err();
        let msg = err.to_string();
        assert!(
            !msg.contains("no TLS backend is configured"),
            "ureq must have native-tls configured, got: {msg}"
        );
    }

    #[test]
    fn secret_round_trip_and_allowlist() {
        let protected = protect_secret("github_pat_example_1234").expect("protect");
        assert!(!protected.contains("github_pat_example_1234"));
        assert_eq!(unprotect_secret(&protected).expect("unprotect"), "github_pat_example_1234");
        assert!(is_allowed_cdn_url("https://pipelinesghubeus1.actions.githubusercontent.com/foo"));
        assert!(is_allowed_cdn_url("https://objects.githubusercontent.com/foo"));
        assert!(is_allowed_cdn_url("https://example.blob.core.windows.net/foo"));
        assert!(!is_allowed_cdn_url("http://api.github.com/foo"));
        assert!(!is_allowed_cdn_url("https://evil.example.com/foo"));
    }
}
