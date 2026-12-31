//! Graphy graphs as real Windows document objects (OLE).
//!
//! A graph copied into PowerPoint or Word carries a picture and the project behind it.
//! Double-clicking starts Graphy as the server of that object, and every change flows back
//! into the document. Office needs no add-in for this, only the registration below.
#![cfg(windows)]

mod automation;
mod clipboard;
mod content;
mod register;
mod server;

pub use automation::{send, Insert, Outcome, Target};
pub use clipboard::copy;
pub use content::Content;
pub use register::{register, unregister};
pub use server::{close, is_open, serve, update, Host};

use windows::core::{w, GUID, PCWSTR};

/// Identifies Graphy graphs in documents. Never change it: saved documents refer to it.
pub const CLSID_GRAPH: GUID = GUID::from_u128(0x614a0554_f878_4e18_ab53_f3bf1bbd26d1);
pub const PROG_ID: &str = "Graphy.Graph.1";
pub(crate) const USER_TYPE: PCWSTR = w!("Graphy graph");

/// Prepares the calling thread for documents and the clipboard. Safe to repeat.
pub fn initialize() -> Result<(), String> {
    unsafe { windows::Win32::System::Ole::OleInitialize(None) }.map_err(message)
}

/// Opens a web address in the default browser.
pub fn open_link(url: &str) -> Result<(), String> {
    use windows::Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL};
    if !url.starts_with("https://") {
        return Err("Only secure web addresses can be opened.".into());
    }
    let address = windows::core::HSTRING::from(url);
    let result = unsafe { ShellExecuteW(None, w!("open"), &address, None, None, SW_SHOWNORMAL) };
    if result.0 as usize > 32 {
        Ok(())
    } else {
        Err("Windows could not open the browser.".into())
    }
}

pub(crate) fn message(e: windows::core::Error) -> String {
    let text = e.message();
    if text.trim().is_empty() {
        format!("Windows reported error {:#010x}.", e.code().0)
    } else {
        text.trim().to_owned()
    }
}
