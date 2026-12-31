use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::Value;
use std::io::{Cursor, Write};

fn decode_archive(encoded: &str) -> Result<Vec<u8>, String> {
    if encoded.len() > 20 * 1024 * 1024 {
        return Err("Feedback too large. Attach a smaller screenshot.".into());
    }
    let bytes = STANDARD.decode(encoded).map_err(|e| e.to_string())?;
    let archive = zip::ZipArchive::new(Cursor::new(&bytes)).map_err(|e| e.to_string())?;
    let mut names: Vec<_> = archive.file_names().collect();
    names.sort_unstable();
    if names != ["feedback.txt", "report.json"]
        && names != ["feedback.txt", "report.json", "screenshot.png"]
    {
        return Err("Unexpected feedback files.".into());
    }
    drop(archive);
    Ok(bytes)
}

pub fn save(input: &Value) -> Result<Value, String> {
    let encoded = input["archive"].as_str().ok_or("Missing feedback archive.")?;
    let bytes = decode_archive(encoded)?;
    let Some(path) = rfd::FileDialog::new()
        .add_filter("Feedback ZIP", &["zip"])
        .set_file_name("Graphy-feedback.zip")
        .save_file()
    else {
        return Ok(Value::Bool(false));
    };
    if !path.extension().is_some_and(|e| e.eq_ignore_ascii_case("zip")) {
        return Err("Choose a .zip file.".into());
    }
    let folder = path.parent().ok_or("Missing destination folder.")?;
    let mut temp = tempfile::NamedTempFile::new_in(folder).map_err(|e| e.to_string())?;
    temp.write_all(&bytes).map_err(|e| e.to_string())?;
    temp.as_file().sync_all().map_err(|e| e.to_string())?;
    temp.persist(&path).map_err(|e| e.to_string())?;
    Ok(Value::Bool(true))
}

fn issue_url(repo: &str, title: &str, body: &str) -> Result<String, String> {
    let safe = |c: char| c.is_ascii_alphanumeric() || "-_./".contains(c);
    if repo.split('/').count() != 2 || !repo.chars().all(safe) {
        return Err("Set the GitHub repository under Settings & updates first.".into());
    }
    let encode = |text: &str, limit: usize| -> String {
        let mut out = String::new();
        for c in text.chars() {
            let mut bytes = [0; 4];
            let part: String = if c.is_ascii_alphanumeric() || "-_.~".contains(c) {
                c.into()
            } else {
                c.encode_utf8(&mut bytes).bytes().map(|b| format!("%{b:02X}")).collect()
            };
            // Browsers and GitHub refuse very long addresses.
            if out.len() + part.len() > limit {
                break;
            }
            out.push_str(&part);
        }
        out
    };
    Ok(format!(
        "https://github.com/{repo}/issues/new?title={}&body={}",
        encode(title, 300),
        encode(body, 5500)
    ))
}

/// Opens a filled-in GitHub issue in the browser. Nothing is sent until the person submits it.
pub fn open_issue(repo: &str, input: &Value) -> Result<Value, String> {
    let text = |key: &str| input[key].as_str().unwrap_or("");
    let url = issue_url(repo, text("title"), text("body"))?;
    #[cfg(windows)]
    office::open_link(&url)?;
    #[cfg(not(windows))]
    std::process::Command::new("xdg-open").arg(&url).spawn().map_err(|e| e.to_string())?;
    Ok(Value::Bool(true))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn issue_links_stay_on_github_and_within_limits() {
        let url = issue_url("a/b", "Fit & plot", &"é\n".repeat(5000)).unwrap();
        assert!(url.starts_with("https://github.com/a/b/issues/new?title=Fit%20%26%20plot&body=%C3%A9%0A"));
        assert!(url.len() < 6000 && !url.ends_with("%C3"));
        for bad in ["", "a", "a/b/c", "a/b?x=1", "https://evil/x"] {
            assert!(issue_url(bad, "", "").is_err());
        }
    }

    #[test]
    fn only_feedback_files_can_be_saved() {
        for extra in [None, Some("screenshot.png"), Some("project.graphy")] {
            let mut writer = zip::ZipWriter::new(Cursor::new(Vec::new()));
            for name in ["feedback.txt", "report.json"].into_iter().chain(extra) {
                writer.start_file(name, zip::write::SimpleFileOptions::default()).unwrap();
                writer.write_all(b"sample").unwrap();
            }
            let bytes = writer.finish().unwrap().into_inner();
            let result = decode_archive(&STANDARD.encode(&bytes));
            if extra == Some("project.graphy") {
                assert!(result.is_err());
            } else {
                assert_eq!(result.unwrap(), bytes);
            }
        }
        assert!(decode_archive("invalid").is_err());
    }
}
