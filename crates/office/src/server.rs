//! The running side of a graph inside a document: what Office talks to after a double-click.
use crate::content::{picture_format, picture_medium, Content};
use crate::{message, CLSID_GRAPH};
use std::cell::{Cell, RefCell};
use std::ffi::c_void;
use std::rc::Rc;
use windows::core::{
    implement, ComObject, Error, IUnknown, IUnknownImpl, Interface, Ref, Result, BOOL, GUID,
    HRESULT, PCWSTR, PWSTR,
};
use windows::Win32::Foundation::{
    CLASS_E_NOAGGREGATION, DATA_S_SAMEFORMATETC, DV_E_DVASPECT, DV_E_FORMATETC, E_NOTIMPL, HWND,
    OLEOBJ_S_INVALIDVERB, OLE_E_NOCONNECTION, OLE_S_USEREG, RECT, SIZE, S_FALSE, S_OK,
};
use windows::Win32::Graphics::Gdi::LOGPALETTE;
use windows::Win32::System::Com::StructuredStorage::{
    IPersistStorage, IPersistStorage_Impl, IStorage,
};
use windows::Win32::System::Com::{
    CoDisconnectObject, CoRegisterClassObject, CreateDataAdviseHolder, IAdviseSink, IDataAdviseHolder, IClassFactory, IClassFactory_Impl,
    IDataObject, IDataObject_Impl, IEnumFORMATETC, IEnumSTATDATA, IMoniker, IPersist_Impl,
    CLSCTX_LOCAL_SERVER, DATADIR_GET, DVASPECT, DVASPECT_CONTENT, FORMATETC, REGCLS_SINGLEUSE,
    STGMEDIUM,
};
use windows::Win32::System::Ole::{
    CreateOleAdviseHolder, IEnumOLEVERB,
    IOleAdviseHolder, IOleClientSite, IOleObject, IOleObject_Impl, OLECLOSE, OLEGETMONIKER,
    OLEIVERB_HIDE, OLEMISC, OLEWHICHMK, USERCLASSTYPE,
};
use windows::Win32::UI::Shell::SHCreateStdEnumFmtEtc;
use windows::Win32::UI::WindowsAndMessaging::MSG;

/// What the application does when a document asks for something. Always called on the thread
/// that ran [`serve`].
pub trait Host {
    /// Show this project for editing. Empty bytes mean a new, blank graph.
    fn open(&self, project: &[u8], document: &str);
    /// Bring the editor forward again.
    fn show(&self);
    /// The document no longer needs the editor.
    fn finished(&self);
}

thread_local! {
    static HOST: RefCell<Option<Rc<dyn Host>>> = const { RefCell::new(None) };
    /// The object being edited. Held only while its window is open.
    static CURRENT: RefCell<Option<ComObject<Graph>>> = const { RefCell::new(None) };
}

fn host() -> Option<Rc<dyn Host>> {
    HOST.with(|h| h.borrow().clone())
}
fn current() -> Option<ComObject<Graph>> {
    CURRENT.with(|c| c.borrow().clone())
}

#[implement(IOleObject, IDataObject, IPersistStorage, Agile = false)]
struct Graph {
    content: RefCell<Content>,
    site: RefCell<Option<IOleClientSite>>,
    document: RefCell<String>,
    changed: Cell<bool>,
    ole: IOleAdviseHolder,
    data: IDataAdviseHolder,
}

impl Drop for Graph {
    fn drop(&mut self) {
        if let Some(host) = host() {
            host.finished();
        }
    }
}

fn no<T>(code: HRESULT) -> Result<T> {
    Err(Error::from_hresult(code))
}

impl Graph_Impl {
    // Borrows end before any call into Office, because Office calls straight back.
    fn site(&self) -> Option<IOleClientSite> {
        self.site.borrow().clone()
    }

    fn open(&self) -> Result<()> {
        let host = host().ok_or_else(|| Error::from_hresult(OLE_E_NOCONNECTION))?;
        if current().is_some() {
            host.show();
            return Ok(());
        }
        CURRENT.with(|c| *c.borrow_mut() = Some(self.to_object()));
        let project = self.content.borrow().project.clone();
        let document = self.document.borrow().clone();
        host.open(&project, &document);
        if let Some(site) = self.site() {
            unsafe {
                let _ = site.ShowObject();
                let _ = site.OnShowWindow(true);
            }
        }
        Ok(())
    }

    /// Stores the object in its document and redraws it there.
    fn save(&self) -> Result<()> {
        let site = self.site().ok_or_else(|| Error::from_hresult(OLE_E_NOCONNECTION))?;
        unsafe {
            site.SaveObject()?;
            let _ = self.data.SendOnDataChange(&self.to_interface::<IDataObject>(), None, 0);
            let _ = self.ole.SendOnSave();
        }
        Ok(())
    }

    fn end(&self) {
        let open = CURRENT.with(|c| c.borrow_mut().take());
        if let Some(site) = self.site.borrow_mut().take() {
            unsafe {
                if open.is_some() {
                    let _ = site.OnShowWindow(false);
                }
                let _ = self.ole.SendOnClose();
            }
        }
        unsafe {
            let _ = CoDisconnectObject(&self.to_interface::<IUnknown>(), None);
        }
        if let (Some(_), Some(host)) = (open, host()) {
            host.finished();
        }
    }
}

impl IOleObject_Impl for Graph_Impl {
    fn SetClientSite(&self, site: Ref<IOleClientSite>) -> Result<()> {
        *self.site.borrow_mut() = site.cloned();
        Ok(())
    }
    fn GetClientSite(&self) -> Result<IOleClientSite> {
        self.site().ok_or_else(Error::empty)
    }
    fn SetHostNames(&self, app: &PCWSTR, name: &PCWSTR) -> Result<()> {
        let text = |p: &PCWSTR| if p.is_null() { String::new() } else { unsafe { p.to_string() }.unwrap_or_default() };
        let (app, name) = (text(app), text(name));
        *self.document.borrow_mut() = if name.is_empty() { app } else { name };
        Ok(())
    }
    fn Close(&self, option: &OLECLOSE) -> Result<()> {
        // 1 is OLECLOSE_NOSAVE. Otherwise keep the last changes.
        if option.0 != 1 && self.changed.get() {
            let _ = self.save();
        }
        self.end();
        Ok(())
    }
    fn SetMoniker(&self, _: &OLEWHICHMK, _: Ref<IMoniker>) -> Result<()> {
        no(E_NOTIMPL)
    }
    fn GetMoniker(&self, _: &OLEGETMONIKER, _: &OLEWHICHMK) -> Result<IMoniker> {
        no(E_NOTIMPL)
    }
    fn InitFromData(&self, _: Ref<IDataObject>, _: BOOL, _: u32) -> Result<()> {
        no(E_NOTIMPL)
    }
    fn GetClipboardData(&self, _: u32) -> Result<IDataObject> {
        no(E_NOTIMPL)
    }
    fn DoVerb(&self, verb: i32, _: *const MSG, _: Ref<IOleClientSite>, _: i32, _: HWND, _: *const RECT) -> Result<()> {
        if verb == OLEIVERB_HIDE.0 {
            return Ok(());
        }
        self.open()?;
        if verb > 0 {
            return no(OLEOBJ_S_INVALIDVERB);
        }
        Ok(())
    }
    fn EnumVerbs(&self) -> Result<IEnumOLEVERB> {
        no(OLE_S_USEREG)
    }
    fn Update(&self) -> Result<()> {
        Ok(())
    }
    fn IsUpToDate(&self) -> Result<()> {
        Ok(())
    }
    fn GetUserClassID(&self) -> Result<GUID> {
        Ok(CLSID_GRAPH)
    }
    fn GetUserType(&self, _: &USERCLASSTYPE) -> Result<PWSTR> {
        no(OLE_S_USEREG)
    }
    fn SetExtent(&self, _: DVASPECT, _: *const SIZE) -> Result<()> {
        // The document scales the picture. The graph keeps its own physical size.
        Ok(())
    }
    fn GetExtent(&self, aspect: DVASPECT) -> Result<SIZE> {
        if aspect != DVASPECT_CONTENT {
            return no(DV_E_DVASPECT);
        }
        Ok(self.content.borrow().size())
    }
    fn Advise(&self, sink: Ref<IAdviseSink>) -> Result<u32> {
        unsafe { self.ole.Advise(sink.as_ref()) }
    }
    fn Unadvise(&self, connection: u32) -> Result<()> {
        unsafe { self.ole.Unadvise(connection) }
    }
    fn EnumAdvise(&self) -> Result<IEnumSTATDATA> {
        unsafe { self.ole.EnumAdvise() }
    }
    fn GetMiscStatus(&self, _: DVASPECT) -> Result<OLEMISC> {
        no(OLE_S_USEREG)
    }
    fn SetColorScheme(&self, _: *const LOGPALETTE) -> Result<()> {
        no(E_NOTIMPL)
    }
}

impl IDataObject_Impl for Graph_Impl {
    fn GetData(&self, asked: *const FORMATETC) -> Result<STGMEDIUM> {
        if self.QueryGetData(asked) != S_OK {
            return no(DV_E_FORMATETC);
        }
        Ok(picture_medium(self.content.borrow().metafile()?))
    }
    fn GetDataHere(&self, _: *const FORMATETC, _: *mut STGMEDIUM) -> Result<()> {
        no(DV_E_FORMATETC)
    }
    fn QueryGetData(&self, asked: *const FORMATETC) -> HRESULT {
        let (asked, offered) = (unsafe { &*asked }, picture_format());
        let known = asked.cfFormat == offered.cfFormat
            && asked.dwAspect == offered.dwAspect
            && asked.tymed & offered.tymed != 0;
        if known && !self.content.borrow().picture.is_empty() {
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
        no(E_NOTIMPL)
    }
    fn EnumFormatEtc(&self, direction: u32) -> Result<IEnumFORMATETC> {
        if direction != DATADIR_GET.0 as u32 {
            return no(E_NOTIMPL);
        }
        unsafe { SHCreateStdEnumFmtEtc(&[picture_format()]) }
    }
    fn DAdvise(&self, format: *const FORMATETC, flags: u32, sink: Ref<IAdviseSink>) -> Result<u32> {
        unsafe { self.data.Advise(&self.to_interface::<IDataObject>(), format, flags, sink.as_ref()) }
    }
    fn DUnadvise(&self, connection: u32) -> Result<()> {
        unsafe { self.data.Unadvise(connection) }
    }
    fn EnumDAdvise(&self) -> Result<IEnumSTATDATA> {
        unsafe { self.data.EnumAdvise() }
    }
}

impl IPersist_Impl for Graph_Impl {
    fn GetClassID(&self) -> Result<GUID> {
        Ok(CLSID_GRAPH)
    }
}
impl IPersistStorage_Impl for Graph_Impl {
    fn IsDirty(&self) -> HRESULT {
        if self.changed.get() {
            S_OK
        } else {
            S_FALSE
        }
    }
    fn InitNew(&self, _: Ref<IStorage>) -> Result<()> {
        self.changed.set(true);
        Ok(())
    }
    fn Load(&self, storage: Ref<IStorage>) -> Result<()> {
        let content = Content::read(storage.ok()?)?;
        *self.content.borrow_mut() = content;
        self.changed.set(false);
        Ok(())
    }
    fn Save(&self, storage: Ref<IStorage>, _: BOOL) -> Result<()> {
        let content = self.content.borrow().clone();
        content.write(storage.ok()?)?;
        self.changed.set(false);
        Ok(())
    }
    fn SaveCompleted(&self, _: Ref<IStorage>) -> Result<()> {
        Ok(())
    }
    fn HandsOffStorage(&self) -> Result<()> {
        Ok(())
    }
}

#[implement(IClassFactory, Agile = false)]
struct Factory;
impl IClassFactory_Impl for Factory_Impl {
    fn CreateInstance(&self, outer: Ref<IUnknown>, iid: *const GUID, out: *mut *mut c_void) -> Result<()> {
        unsafe { *out = std::ptr::null_mut() };
        if outer.is_some() {
            return no(CLASS_E_NOAGGREGATION);
        }
        let graph = Graph {
            content: RefCell::default(),
            site: RefCell::default(),
            document: RefCell::default(),
            changed: Cell::new(false),
            ole: unsafe { CreateOleAdviseHolder() }?,
            data: unsafe { CreateDataAdviseHolder() }?,
        };
        let object: IUnknown = graph.into();
        unsafe { object.query(iid, out) }.ok()
    }
    fn LockServer(&self, _: BOOL) -> Result<()> {
        Ok(())
    }
}

/// Offers one object to whoever started this process with `-Embedding`.
pub fn serve(host: Rc<dyn Host>) -> std::result::Result<(), String> {
    HOST.with(|h| *h.borrow_mut() = Some(host));
    let factory: IClassFactory = Factory.into();
    unsafe { CoRegisterClassObject(&CLSID_GRAPH, &factory, CLSCTX_LOCAL_SERVER, REGCLS_SINGLEUSE) }
        .map(|_| ())
        .map_err(message)
}

/// Whether a document's graph is being edited.
pub fn is_open() -> bool {
    current().is_some()
}

/// Replaces the edited graph and stores it in the document.
pub fn update(content: Content) -> std::result::Result<(), String> {
    let graph = current().ok_or("The document that holds this graph has been closed.")?;
    if *graph.content.borrow() == content {
        return Ok(());
    }
    *graph.content.borrow_mut() = content;
    graph.changed.set(true);
    graph
        .save()
        .map_err(|e| format!("The document did not accept the change. {}", message(e)))
}

/// Ends editing. The document keeps the last update.
pub fn close() {
    if let Some(graph) = current() {
        if graph.changed.get() {
            let _ = graph.save();
        }
        graph.end();
    }
}
