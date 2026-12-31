//! Copying a graph. Office pastes it as an editable object, other programs as a picture.
use crate::content::{format, memory_medium, picture_format, picture_medium, Content};
use crate::{message, CLSID_GRAPH, USER_TYPE};
use std::mem::{size_of, ManuallyDrop};
use windows::core::{implement, w, Error, Ref, Result, BOOL, HRESULT, PCWSTR};
use windows::Win32::Foundation::{
    DATA_S_SAMEFORMATETC, DV_E_FORMATETC, E_NOTIMPL, OLE_E_ADVISENOTSUPPORTED, POINTL, S_OK,
};
use windows::Win32::System::Com::StructuredStorage::{IStorage, StgCreateDocfile};
use windows::Win32::System::Com::{
    IAdviseSink, IDataObject, IDataObject_Impl, IEnumFORMATETC, IEnumSTATDATA, DATADIR_GET,
    DVASPECT_CONTENT, FORMATETC, STGMEDIUM, STGMEDIUM_0, STGM_CREATE, STGM_DELETEONRELEASE,
    STGM_READWRITE, STGM_SHARE_EXCLUSIVE, STGM_TRANSACTED, TYMED_ENHMF, TYMED_HGLOBAL, TYMED_ISTORAGE,
};
use windows::Win32::System::DataExchange::RegisterClipboardFormatW;
use windows::Win32::System::Ole::{OleFlushClipboard, OleSetClipboard, CF_ENHMETAFILE, OBJECTDESCRIPTOR};
use windows::Win32::UI::Shell::SHCreateStdEnumFmtEtc;

pub(crate) fn registered(name: PCWSTR) -> u16 {
    unsafe { RegisterClipboardFormatW(name) as u16 }
}
pub(crate) fn embed_source() -> FORMATETC {
    format(registered(w!("Embed Source")), TYMED_ISTORAGE.0 as u32)
}
fn descriptor_format() -> FORMATETC {
    format(registered(w!("Object Descriptor")), TYMED_HGLOBAL.0 as u32)
}

#[implement(IDataObject, Agile = false)]
struct Copied {
    content: Content,
    source: String,
}

impl Copied {
    /// Names, size and class, in the layout of OBJECTDESCRIPTOR followed by its two strings.
    fn descriptor(&self) -> Vec<u8> {
        let kind: Vec<u16> = unsafe { USER_TYPE.as_wide() }.iter().copied().chain([0]).collect();
        let source: Vec<u16> = self.source.encode_utf16().chain([0]).collect();
        let head = size_of::<OBJECTDESCRIPTOR>();
        let info = OBJECTDESCRIPTOR {
            cbSize: (head + 2 * (kind.len() + source.len())) as u32,
            clsid: CLSID_GRAPH,
            dwDrawAspect: DVASPECT_CONTENT.0,
            sizel: self.content.size(),
            pointl: POINTL::default(),
            dwStatus: 0,
            dwFullUserTypeName: head as u32,
            dwSrcOfCopy: (head + 2 * kind.len()) as u32,
        };
        let mut out = unsafe {
            std::slice::from_raw_parts((&info as *const OBJECTDESCRIPTOR).cast::<u8>(), head)
        }
        .to_vec();
        out.extend(kind.iter().chain(&source).flat_map(|c| c.to_le_bytes()));
        out
    }
    fn storage(&self) -> Result<IStorage> {
        let mode = STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE | STGM_TRANSACTED | STGM_DELETEONRELEASE;
        let storage = unsafe { StgCreateDocfile(None, mode, None) }?;
        self.content.write_with_cache(&storage)?;
        Ok(storage)
    }
}

fn wants(asked: &FORMATETC, offered: &FORMATETC) -> bool {
    asked.cfFormat == offered.cfFormat
        && asked.dwAspect == offered.dwAspect
        && asked.tymed & offered.tymed != 0
}

impl IDataObject_Impl for Copied_Impl {
    fn GetData(&self, asked: *const FORMATETC) -> Result<STGMEDIUM> {
        let asked = unsafe { &*asked };
        if wants(asked, &embed_source()) {
            Ok(STGMEDIUM {
                tymed: TYMED_ISTORAGE.0 as u32,
                u: STGMEDIUM_0 { pstg: ManuallyDrop::new(Some(self.storage()?)) },
                pUnkForRelease: ManuallyDrop::new(None),
            })
        } else if wants(asked, &descriptor_format()) {
            memory_medium(&self.descriptor())
        } else if wants(asked, &picture_format()) {
            Ok(picture_medium(self.content.metafile()?))
        } else {
            Err(Error::from_hresult(DV_E_FORMATETC))
        }
    }
    fn GetDataHere(&self, asked: *const FORMATETC, medium: *mut STGMEDIUM) -> Result<()> {
        let (asked, medium) = unsafe { (&*asked, &*medium) };
        if !wants(asked, &embed_source()) || medium.tymed != TYMED_ISTORAGE.0 as u32 {
            return Err(Error::from_hresult(DV_E_FORMATETC));
        }
        match unsafe { medium.u.pstg.as_ref() } {
            Some(storage) => self.content.write_with_cache(storage),
            None => Err(Error::from_hresult(DV_E_FORMATETC)),
        }
    }
    fn QueryGetData(&self, asked: *const FORMATETC) -> HRESULT {
        let asked = unsafe { &*asked };
        let offered = [embed_source(), descriptor_format(), picture_format()];
        if offered.iter().any(|f| wants(asked, f)) {
            S_OK
        } else {
            DV_E_FORMATETC
        }
    }
    fn GetCanonicalFormatEtc(&self, _: *const FORMATETC, out: *mut FORMATETC) -> HRESULT {
        unsafe { (*out).ptd = std::ptr::null_mut() };
        DATA_S_SAMEFORMATETC
    }
    fn SetData(&self, _: *const FORMATETC, _: *const STGMEDIUM, _: BOOL) -> Result<()> {
        Err(Error::from_hresult(E_NOTIMPL))
    }
    fn EnumFormatEtc(&self, direction: u32) -> Result<IEnumFORMATETC> {
        if direction != DATADIR_GET.0 as u32 {
            return Err(Error::from_hresult(E_NOTIMPL));
        }
        // Programs take the first format they know, so the editable object leads.
        unsafe { SHCreateStdEnumFmtEtc(&[embed_source(), descriptor_format(), picture_format()]) }
    }
    fn DAdvise(&self, _: *const FORMATETC, _: u32, _: Ref<IAdviseSink>) -> Result<u32> {
        Err(Error::from_hresult(OLE_E_ADVISENOTSUPPORTED))
    }
    fn DUnadvise(&self, _: u32) -> Result<()> {
        Err(Error::from_hresult(OLE_E_ADVISENOTSUPPORTED))
    }
    fn EnumDAdvise(&self) -> Result<IEnumSTATDATA> {
        Err(Error::from_hresult(OLE_E_ADVISENOTSUPPORTED))
    }
}

/// Puts an editable graph on the clipboard, where it stays after Graphy closes.
/// Call on a thread that ran [`crate::initialize`].
pub fn copy(content: Content, source: &str) -> std::result::Result<(), String> {
    let data: IDataObject = Copied { content, source: source.to_owned() }.into();
    let mut attempt = 0;
    loop {
        // Another program may be holding the clipboard for a moment.
        match unsafe { OleSetClipboard(&data) } {
            Ok(()) => break,
            Err(_) if attempt < 20 => {
                attempt += 1;
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
            Err(e) => return Err(format!("The clipboard is in use by another program. {}", message(e))),
        }
    }
    unsafe { OleFlushClipboard() }.map_err(message)
}

const _: () = assert!(CF_ENHMETAFILE.0 == 14 && TYMED_ENHMF.0 == 64);
