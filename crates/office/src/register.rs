//! Tells Windows, for the current user only, which program edits a Graphy graph.
use crate::{CLSID_GRAPH, PROG_ID};
use std::path::Path;
use windows::core::{w, HSTRING, PCWSTR};
use windows::Win32::Foundation::ERROR_SUCCESS;
use windows::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegDeleteTreeW, RegSetValueExW, HKEY, HKEY_CURRENT_USER,
    KEY_WRITE, REG_OPTION_NON_VOLATILE, REG_SZ,
};
use windows::Win32::UI::Shell::{SHChangeNotify, SHCNE_ASSOCCHANGED, SHCNF_IDLIST};

const ROOT: &str = "Software\\Classes\\";
/// Project files, kept apart from the object class so that inserting a file never starts it.
const FILE_ID: &str = "Graphy.Project";

fn set(key: &str, name: Option<&str>, value: &str) -> Result<(), String> {
    let failed = |code: u32| format!("Windows refused to register Graphy (error {code}).");
    let mut handle = HKEY::default();
    unsafe {
        let status = RegCreateKeyExW(
            HKEY_CURRENT_USER,
            &HSTRING::from(format!("{ROOT}{key}")),
            None,
            PCWSTR::null(),
            REG_OPTION_NON_VOLATILE,
            KEY_WRITE,
            None,
            &mut handle,
            None,
        );
        if status != ERROR_SUCCESS {
            return Err(failed(status.0));
        }
        let bytes: Vec<u8> = value.encode_utf16().chain([0]).flat_map(u16::to_le_bytes).collect();
        let name = name.map(HSTRING::from);
        let pointer = name.as_ref().map_or(PCWSTR::null(), |n| PCWSTR(n.as_ptr()));
        let status = RegSetValueExW(handle, pointer, None, REG_SZ, Some(&bytes));
        let _ = RegCloseKey(handle);
        if status != ERROR_SUCCESS {
            return Err(failed(status.0));
        }
    }
    Ok(())
}

fn class_key() -> String {
    format!("CLSID\\{{{CLSID_GRAPH:?}}}")
}

/// Safe to repeat. Run at every start so that updates and moved copies stay registered.
pub fn register(program: &Path) -> Result<(), String> {
    let exe = program.display().to_string();
    let class = format!("{{{CLSID_GRAPH:?}}}");
    // 32-bit Office looks in its own part of the registry.
    for prefix in ["", "Wow6432Node\\"] {
        let key = format!("{prefix}{}", class_key());
        for (sub, value) in [
            ("", "Graphy graph".to_owned()),
            ("\\LocalServer32", format!("\"{exe}\"")),
            ("\\InprocHandler32", "ole32.dll".into()),
            ("\\ProgID", PROG_ID.into()),
            ("\\VersionIndependentProgID", "Graphy.Graph".into()),
            ("\\AuxUserType\\2", "Graph".into()),
            ("\\AuxUserType\\3", "Graphy".into()),
            ("\\DefaultIcon", format!("\"{exe}\",0")),
            ("\\MiscStatus", "0".into()),
            ("\\Verb\\0", "&Edit,0,2".into()),
            ("\\DataFormats\\GetSet\\0", "14,1,64,1".into()),
        ] {
            set(&format!("{key}{sub}"), None, &value)?;
        }
    }
    for (key, value) in [
        (PROG_ID.to_owned(), "Graphy graph".to_owned()),
        (format!("{PROG_ID}\\CLSID"), class.clone()),
        ("Graphy.Graph".into(), "Graphy graph".into()),
        ("Graphy.Graph\\CLSID".into(), class),
        ("Graphy.Graph\\CurVer".into(), PROG_ID.into()),
        (FILE_ID.into(), "Graphy project".into()),
        (format!("{FILE_ID}\\DefaultIcon"), format!("\"{exe}\",0")),
        (format!("{FILE_ID}\\shell\\open\\command"), format!("\"{exe}\" \"%1\"")),
        (".graphy".into(), FILE_ID.into()),
    ] {
        set(&key, None, &value)?;
    }
    // Offer Graphy for Prism files without taking them over from Prism.
    for ext in [".prism", ".pzfx"] {
        set(&format!("{ext}\\OpenWithProgids"), Some(FILE_ID), "")?;
    }
    unsafe { SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None) };
    Ok(())
}

pub fn unregister() {
    for key in [
        class_key(),
        format!("Wow6432Node\\{}", class_key()),
        PROG_ID.into(),
        "Graphy.Graph".into(),
        FILE_ID.into(),
        ".graphy".into(),
    ] {
        let _ = unsafe { RegDeleteTreeW(HKEY_CURRENT_USER, &HSTRING::from(format!("{ROOT}{key}"))) };
    }
    unsafe { SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None) };
    let _ = w!("");
}
