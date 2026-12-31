//! Versioned .graphy container. No entry is extracted to the filesystem.
use std::io::{Cursor, Read, Seek, Write};
use zip::{write::SimpleFileOptions, ZipArchive, ZipWriter};
const LIMIT: u64 = 512 * 1024 * 1024;
const MANIFEST: &str = r#"{"format":"Graphy","version":1}"#;
pub fn save(writer: impl Write + Seek, data: &str) -> Result<(), String> {
    let mut dst = writer;
    if data.len() as u64 > LIMIT {
        return Err("Project exceeds the 512 MiB archive limit.".into());
    }
    // Keep older documents readable by previous Graphy versions.
    if !data.starts_with(r#"{"fileVersion":4,"#) {
        return dst.write_all(data.as_bytes()).map_err(|e| e.to_string());
    }
    let mut z = ZipWriter::new(dst);
    for (name, content) in [("manifest.json", MANIFEST), ("document.json", data)] {
        z.start_file(
            name,
            SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated),
        )
        .map_err(|e| e.to_string())?;
        z.write_all(content.as_bytes()).map_err(|e| e.to_string())?;
    }
    z.finish().map_err(|e| e.to_string())?;
    Ok(())
}
/// Prism's own files are ZIP containers too, so look for Graphy's manifest.
pub fn is_graphy(bytes: &[u8]) -> bool {
    bytes.starts_with(b"PK")
        && ZipArchive::new(Cursor::new(bytes)).is_ok_and(|z| z.index_for_name("manifest.json").is_some())
}
pub fn open(bytes: Vec<u8>) -> Result<String, String> {
    if !bytes.starts_with(b"PK") {
        return Ok(String::from_utf8(bytes)
            .unwrap_or_else(|e| e.into_bytes().into_iter().map(char::from).collect()));
    }
    let mut zip = ZipArchive::new(Cursor::new(bytes)).map_err(|e| e.to_string())?;
    if zip.len() != 2 {
        return Err("Invalid Graphy archive.".into());
    }
    let mut read = |name: &str, limit: u64| -> Result<String, String> {
        let f = zip.by_name(name).map_err(|_| format!("Missing {name}."))?;
        let mut s = String::new();
        if f.size() > limit {
            return Err("Project entry too large.".into());
        }
        f.take(limit + 1)
            .read_to_string(&mut s)
            .map_err(|e| e.to_string())?;
        if s.len() as u64 > limit {
            return Err("Oversized data.".into());
        }
        Ok(s)
    };
    let manifest: serde_json::Value =
        serde_json::from_str(&read("manifest.json", 1024)?).map_err(|e| e.to_string())?;
    if manifest["format"] != "Graphy" || manifest["version"] != 1 {
        return Err("Unsupported Graphy archive version.".into());
    }
    read("document.json", LIMIT)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn archive_round_trip_and_legacy() {
        for v in [2, 3, 4] {
            let src = format!(r#"{{"fileVersion":{v},"text":"Δ"}}"#);
            let mut out = Cursor::new(Vec::new());
            save(&mut out, &src).unwrap();
            assert_eq!(out.get_ref().starts_with(b"PK"), v == 4);
            assert_eq!(open(out.into_inner()).unwrap(), src);
        }
        assert!(open(b"PK broken".to_vec()).is_err());
        assert!(!is_graphy(b"PK broken"));
        let mut out = Cursor::new(Vec::new());
        save(&mut out, r#"{"fileVersion":4,"x":1}"#).unwrap();
        assert!(is_graphy(out.get_ref()));
    }
}
