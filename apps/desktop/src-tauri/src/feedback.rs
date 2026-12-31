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

#[cfg(test)]
mod tests {
    use super::*;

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
