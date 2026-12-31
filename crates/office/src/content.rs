//! What one object holds, and how it is written into a document's storage.
use crate::{CLSID_GRAPH, USER_TYPE};
use std::mem::ManuallyDrop;
use windows::core::{w, Error, Interface, Result, HRESULT, PCWSTR};
use windows::Win32::Foundation::{E_FAIL, HGLOBAL, SIZE, STG_E_FILENOTFOUND};
use windows::Win32::Graphics::Gdi::{SetEnhMetaFileBits, HENHMETAFILE};
use windows::Win32::System::Com::StructuredStorage::{
    IPersistStorage, IStorage, WriteClassStg, WriteFmtUserTypeStg,
};
use windows::Win32::System::Com::{
    CreateDataCache,
    IStream, DVASPECT_CONTENT, FORMATETC, STATFLAG_NONAME, STGMEDIUM, STGMEDIUM_0, STGM_CREATE,
    STGM_READ, STGM_READWRITE, STGM_SHARE_EXCLUSIVE, STREAM_SEEK_SET, TYMED_ENHMF, TYMED_HGLOBAL,
};
use windows::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE};
use windows::Win32::System::Ole::{IOleCache, CF_ENHMETAFILE};

const PROJECT: PCWSTR = w!("Graphy Project");
const PICTURE: PCWSTR = w!("Graphy Picture");
const LIMIT: u64 = 512 * 1024 * 1024;

#[derive(Clone, Default, PartialEq, Debug)]
pub struct Content {
    /// A complete Graphy project holding the graph and everything it depends on.
    pub project: Vec<u8>,
    /// An enhanced metafile of the graph.
    pub picture: Vec<u8>,
}

impl Content {
    /// Physical size in 0.01 mm, read from the metafile header.
    pub fn size(&self) -> SIZE {
        let read = |at: usize| {
            self.picture
                .get(at..at + 4)
                .map_or(0, |b| i32::from_le_bytes(b.try_into().unwrap()))
        };
        let (width, height) = (read(32) - read(24), read(36) - read(28));
        if width > 0 && height > 0 {
            SIZE { cx: width, cy: height }
        } else {
            SIZE { cx: 12700, cy: 8900 }
        }
    }

    pub(crate) fn metafile(&self) -> Result<HENHMETAFILE> {
        let handle = unsafe { SetEnhMetaFileBits(&self.picture) };
        if handle.is_invalid() {
            return Err(Error::new(E_FAIL, "The picture of this graph is damaged."));
        }
        Ok(handle)
    }

    /// Writes the object and its class. The document keeps its own cached picture.
    pub(crate) fn write(&self, storage: &IStorage) -> Result<()> {
        unsafe {
            WriteClassStg(storage, &CLSID_GRAPH)?;
            WriteFmtUserTypeStg(storage, 0, USER_TYPE)?;
        }
        write_stream(storage, PROJECT, &self.project)?;
        write_stream(storage, PICTURE, &self.picture)
    }

    pub(crate) fn read(storage: &IStorage) -> Result<Self> {
        Ok(Self {
            project: read_stream(storage, PROJECT)?,
            picture: read_stream(storage, PICTURE)?,
        })
    }

    /// Writes the object with a cached picture, so it shows without starting Graphy.
    pub(crate) fn write_with_cache(&self, storage: &IStorage) -> Result<()> {
        unsafe {
            WriteClassStg(storage, &CLSID_GRAPH)?;
            let cache: IOleCache = CreateDataCache(None, &CLSID_GRAPH)?;
            let persist: IPersistStorage = cache.cast()?;
            persist.InitNew(storage)?;
            let format = picture_format();
            cache.Cache(&format, 0)?;
            let medium = picture_medium(self.metafile()?);
            // The cache owns the metafile from here on.
            cache.SetData(&format, &medium, true)?;
            persist.Save(storage, true)?;
            persist.SaveCompleted(None)?;
        }
        self.write(storage)?;
        unsafe { storage.Commit(0) }
    }
}

pub(crate) fn picture_format() -> FORMATETC {
    format(CF_ENHMETAFILE.0, TYMED_ENHMF.0 as u32)
}
pub(crate) fn format(id: u16, tymed: u32) -> FORMATETC {
    FORMATETC {
        cfFormat: id,
        ptd: std::ptr::null_mut(),
        dwAspect: DVASPECT_CONTENT.0,
        lindex: -1,
        tymed,
    }
}
pub(crate) fn picture_medium(handle: HENHMETAFILE) -> STGMEDIUM {
    STGMEDIUM {
        tymed: TYMED_ENHMF.0 as u32,
        u: STGMEDIUM_0 { hEnhMetaFile: handle },
        pUnkForRelease: ManuallyDrop::new(None),
    }
}
pub(crate) fn memory(data: &[u8]) -> Result<HGLOBAL> {
    unsafe {
        let handle = GlobalAlloc(GMEM_MOVEABLE, data.len().max(1))?;
        let target = GlobalLock(handle);
        if target.is_null() {
            return Err(Error::from_thread());
        }
        std::ptr::copy_nonoverlapping(data.as_ptr(), target.cast(), data.len());
        let _ = GlobalUnlock(handle);
        Ok(handle)
    }
}
pub(crate) fn memory_medium(data: &[u8]) -> Result<STGMEDIUM> {
    Ok(STGMEDIUM {
        tymed: TYMED_HGLOBAL.0 as u32,
        u: STGMEDIUM_0 { hGlobal: memory(data)? },
        pUnkForRelease: ManuallyDrop::new(None),
    })
}

fn check(code: HRESULT, moved: usize, expected: usize) -> Result<()> {
    code.ok()?;
    if moved != expected {
        return Err(Error::new(E_FAIL, "The document is full or damaged."));
    }
    Ok(())
}

fn write_stream(storage: &IStorage, name: PCWSTR, data: &[u8]) -> Result<()> {
    unsafe {
        let stream: IStream =
            storage.CreateStream(name, STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE, 0, 0)?;
        for part in data.chunks(1 << 20) {
            let mut written = 0;
            let code = stream.Write(part.as_ptr().cast(), part.len() as u32, Some(&mut written));
            check(code, written as usize, part.len())?;
        }
        stream.SetSize(data.len() as u64)
    }
}

fn read_stream(storage: &IStorage, name: PCWSTR) -> Result<Vec<u8>> {
    unsafe {
        let stream = match storage.OpenStream(name, None, STGM_READ | STGM_SHARE_EXCLUSIVE, 0) {
            Ok(s) => s,
            Err(e) if e.code() == STG_E_FILENOTFOUND => return Ok(vec![]),
            Err(e) => return Err(e),
        };
        let mut stat = Default::default();
        stream.Stat(&mut stat, STATFLAG_NONAME)?;
        if stat.cbSize > LIMIT {
            return Err(Error::new(E_FAIL, "This graph is too large to open."));
        }
        stream.Seek(0, STREAM_SEEK_SET, None)?;
        let mut out = vec![0u8; stat.cbSize as usize];
        for part in out.chunks_mut(1 << 20) {
            let mut read = 0;
            let code = stream.Read(part.as_mut_ptr().cast(), part.len() as u32, Some(&mut read));
            check(code, read as usize, part.len())?;
        }
        Ok(out)
    }
}
