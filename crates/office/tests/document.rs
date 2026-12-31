//! Plays both parts of an Office edit: this process is the document, and the copy of itself
//! that Windows starts with `-Embedding` is Graphy. With `GRAPHY_EXE` set, the real program
//! takes that part instead, started with `--verify-embed=<log>` so that it changes the graph
//! and returns by itself.
#[cfg(not(windows))]
fn main() {}

#[cfg(windows)]
fn main() {
    if std::env::args().any(|a| a.eq_ignore_ascii_case("-Embedding")) {
        graphy::run();
    } else {
        container::run();
        println!("test embedded graph ... ok");
    }
}

#[cfg(windows)]
mod picture {
    use windows::Win32::Foundation::RECT;
    use windows::Win32::Graphics::Gdi::*;
    /// A metafile of the given size in 0.01 mm.
    pub fn draw(width: i32, height: i32) -> Vec<u8> {
        unsafe {
            let frame = RECT { left: 0, top: 0, right: width, bottom: height };
            let dc = CreateEnhMetaFileW(None, None, Some(&frame), None);
            let _ = Rectangle(HDC(dc.0), 0, 0, 40, 40);
            let handle = CloseEnhMetaFile(dc);
            let mut data = vec![0; GetEnhMetaFileBits(handle, None) as usize];
            GetEnhMetaFileBits(handle, Some(&mut data));
            let _ = DeleteEnhMetaFile(Some(handle));
            data
        }
    }
}

#[cfg(windows)]
mod graphy {
    use super::picture;
    use office::{Content, Host};
    use std::rc::Rc;
    use windows::Win32::UI::WindowsAndMessaging::*;

    struct Editor;
    impl Host for Editor {
        fn open(&self, project: &[u8], document: &str) {
            assert_eq!(document, "Slides.pptx");
            let next = [project, b" edited"].concat();
            // Edit after the document's call has returned, as a person would.
            unsafe { SetTimer(None, 0, 200, None) };
            NEXT.with(|n| *n.borrow_mut() = next);
        }
        fn show(&self) {}
        fn finished(&self) {
            unsafe { PostQuitMessage(0) };
        }
    }
    thread_local!(static NEXT: std::cell::RefCell<Vec<u8>> = const { std::cell::RefCell::new(vec![]) });

    pub fn run() {
        office::initialize().unwrap();
        office::serve(Rc::new(Editor)).unwrap();
        let mut message = MSG::default();
        while unsafe { GetMessageW(&mut message, None, 0, 0) }.as_bool() {
            if message.message == WM_TIMER && office::is_open() {
                let project = NEXT.with(|n| n.borrow().clone());
                office::update(Content { project, picture: picture::draw(9000, 6000) }).unwrap();
                office::close();
            }
            unsafe { DispatchMessageW(&message) };
        }
    }
}

#[cfg(windows)]
mod container {
    use super::picture;
    use office::{Content, CLSID_GRAPH};
    use serde_json::json;
    use std::cell::{Cell, RefCell};
    use std::rc::Rc;
    use std::time::{Duration, Instant};
    use windows::core::*;
    use windows::Win32::Foundation::*;
    use windows::Win32::System::Com::StructuredStorage::*;
    use windows::Win32::System::Com::*;
    use windows::Win32::System::Ole::*;
    use windows::Win32::UI::WindowsAndMessaging::*;

    #[derive(Default)]
    struct Seen {
        saves: Cell<u32>,
        redraws: Cell<u32>,
        closed: Cell<bool>,
        object: RefCell<Option<IOleObject>>,
    }
    #[implement(IOleClientSite, IAdviseSink, Agile = false)]
    struct Slide {
        storage: IStorage,
        seen: Rc<Seen>,
    }
    impl IOleClientSite_Impl for Slide_Impl {
        fn SaveObject(&self) -> Result<()> {
            let object = self.seen.object.borrow().clone().unwrap();
            let persist: IPersistStorage = object.cast()?;
            unsafe {
                OleSave(&persist, &self.storage, true)?;
                persist.SaveCompleted(None)?;
                self.storage.Commit(0)?;
            }
            self.seen.saves.set(self.seen.saves.get() + 1);
            Ok(())
        }
        fn GetMoniker(&self, _: &OLEGETMONIKER, _: &OLEWHICHMK) -> Result<IMoniker> {
            Err(E_NOTIMPL.into())
        }
        fn GetContainer(&self) -> Result<IOleContainer> {
            Err(E_NOINTERFACE.into())
        }
        fn ShowObject(&self) -> Result<()> {
            Ok(())
        }
        fn OnShowWindow(&self, _: BOOL) -> Result<()> {
            Ok(())
        }
        fn RequestNewObjectLayout(&self) -> Result<()> {
            Err(E_NOTIMPL.into())
        }
    }
    impl IAdviseSink_Impl for Slide_Impl {
        fn OnDataChange(&self, _: *const FORMATETC, _: *const STGMEDIUM) {}
        fn OnViewChange(&self, _: u32, _: i32) {
            self.seen.redraws.set(self.seen.redraws.get() + 1);
        }
        fn OnRename(&self, _: Ref<IMoniker>) {}
        fn OnSave(&self) {}
        fn OnClose(&self) {
            self.seen.closed.set(true);
        }
    }

    fn mode() -> STGM {
        STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE | STGM_TRANSACTED
    }
    /// The picture a document shows without starting Graphy.
    fn size(object: &IOleObject) -> (i32, i32) {
        let data: IDataObject = object.cast().unwrap();
        let format = FORMATETC {
            cfFormat: CF_ENHMETAFILE.0,
            ptd: std::ptr::null_mut(),
            dwAspect: DVASPECT_CONTENT.0,
            lindex: -1,
            tymed: TYMED_ENHMF.0 as u32,
        };
        unsafe {
            let mut medium = data.GetData(&format).expect("the document has no picture");
            let mut header = windows::Win32::Graphics::Gdi::ENHMETAHEADER::default();
            let bytes = std::mem::size_of_val(&header) as u32;
            windows::Win32::Graphics::Gdi::GetEnhMetaFileHeader(medium.u.hEnhMetaFile, bytes, Some(&mut header));
            ReleaseStgMedium(&mut medium);
            (header.rclFrame.right - header.rclFrame.left, header.rclFrame.bottom - header.rclFrame.top)
        }
    }
    fn about(actual: (i32, i32), expected: (i32, i32)) {
        let near = |a: i32, b: i32| (a - b).abs() <= 60;
        assert!(near(actual.0, expected.0) && near(actual.1, expected.1), "{actual:?} is not {expected:?}");
    }

    /// The real program, when it plays its own part.
    fn program() -> Option<std::path::PathBuf> {
        std::env::var_os("GRAPHY_EXE").map(Into::into)
    }
    fn log() -> std::path::PathBuf {
        std::env::temp_dir().join("graphy-embed.json")
    }
    fn project() -> Vec<u8> {
        if program().is_none() {
            return b"project".to_vec();
        }
        let mut s = engine::Session::default();
        for command in [
            json!({"op":"create","title":"Yield","rows":3,"schema":{"kind":"column",
                "columns":[{"id":"a","title":"A"},{"id":"b","title":"B"}]}}),
            json!({"op":"paste","id":"t1","r":0,"c":0,"text":"1\t2\n3\t4\n5\t7"}),
        ] {
            s.dispatch(command).unwrap();
        }
        let state = s.dispatch(json!({"op":"createGraph","source":"t1"})).unwrap();
        let id = state["document"]["nodes"][1]["id"].clone();
        let text = s.dispatch(json!({"op":"saveFamily","id":id})).unwrap();
        text.as_str().unwrap().as_bytes().to_vec()
    }

    pub fn run() {
        office::initialize().unwrap();
        let exe = program().unwrap_or_else(|| std::env::current_exe().unwrap());
        office::register(&exe).unwrap();
        if program().is_some() {
            let command = format!("\"{}\" \"--verify-embed={}\"", exe.display(), log().display());
            for prefix in ["", "Wow6432Node\\"] {
                let key = format!("HKCU\\Software\\Classes\\{prefix}CLSID\\{{{CLSID_GRAPH:?}}}\\LocalServer32");
                let done = std::process::Command::new("reg").args(["add", &key, "/ve", "/f", "/d", &command]).status();
                assert!(done.unwrap().success());
            }
        }
        let path = std::env::temp_dir().join(format!("graphy-ole-{}.doc", std::process::id()));
        let file = HSTRING::from(path.as_path());
        paste_and_save(&file);
        edit_in_place(&file);
        reopened(&file);
        let _ = std::fs::remove_file(path);
        if program().is_none() {
            office::unregister();
        }
    }

    fn paste_and_save(file: &HSTRING) {
        let content = Content { project: project(), picture: picture::draw(12000, 8000) };
        assert_eq!((content.size().cx - 12000).abs() < 60, true);
        office::copy(content, "Graph of Response").unwrap();
        unsafe {
            let data: IDataObject = OleGetClipboard().unwrap();
            // The object must come before the picture, or Office pastes a picture.
            let first = {
                let formats = data.EnumFormatEtc(DATADIR_GET.0 as u32).unwrap();
                let mut one = [FORMATETC::default()];
                formats.Next(&mut one, None).ok().unwrap();
                one[0].cfFormat
            };
            assert_eq!(first, RegisterClipboard("Embed Source"));
            OleQueryCreateFromData(&data).ok().expect("Office would refuse to paste an object");
            let storage = StgCreateDocfile(file, mode(), None).unwrap();
            let child = storage.CreateStorage(w!("Object 1"), STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE, 0, 0).unwrap();
            let mut raw = std::ptr::null_mut();
            OleCreateFromData(&data, &IOleObject::IID, OLERENDER_DRAW, std::ptr::null(), None, &child, &mut raw).unwrap();
            let object = IOleObject::from_raw(raw);
            assert_eq!(object.GetUserClassID().unwrap(), CLSID_GRAPH);
            let persist: IPersistStorage = object.cast().unwrap();
            OleSave(&persist, &child, true).unwrap();
            persist.SaveCompleted(None).unwrap();
            let _ = object.Close(OLECLOSE_NOSAVE);
            drop((object, persist));
            child.Commit(0).unwrap();
            drop(child);
            storage.Commit(0).unwrap();
        }
    }
    #[allow(non_snake_case)]
    fn RegisterClipboard(name: &str) -> u16 {
        unsafe { windows::Win32::System::DataExchange::RegisterClipboardFormatW(&HSTRING::from(name)) as u16 }
    }

    fn load(storage: &IStorage) -> IOleObject {
        unsafe {
            let mut raw = std::ptr::null_mut();
            OleLoad(storage, &IOleObject::IID, None, &mut raw).unwrap();
            IOleObject::from_raw(raw)
        }
    }

    fn edit_in_place(file: &HSTRING) {
        unsafe {
            let root = StgOpenStorage(file, None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE | STGM_TRANSACTED, None, 0).unwrap();
            let child = root.OpenStorage(w!("Object 1"), None, STGM_READWRITE | STGM_SHARE_EXCLUSIVE, std::ptr::null(), 0).unwrap();
            let object = load(&child);
            about(size(&object), (12000, 8000));
            let seen = Rc::new(Seen::default());
            *seen.object.borrow_mut() = Some(object.clone());
            let slide = ComObject::new(Slide { storage: child.clone(), seen: seen.clone() });
            let site: IOleClientSite = slide.to_interface();
            let sink: IAdviseSink = slide.to_interface();
            object.SetClientSite(&site).unwrap();
            object.SetHostNames(w!("PowerPoint"), w!("Slides.pptx")).unwrap();
            object.Advise(&sink).unwrap();
            let view: IViewObject2 = object.cast().unwrap();
            view.SetAdvise(DVASPECT_CONTENT, 0, &sink).unwrap();
            // A double-click.
            object
                .DoVerb(OLEIVERB_PRIMARY.0, std::ptr::null(), &site, 0, HWND::default(), std::ptr::null())
                .expect("double-click must start Graphy");
            let began = Instant::now();
            while !seen.closed.get() {
                assert!(
                    began.elapsed() < Duration::from_secs(150),
                    "Graphy never closed the graph. Its window showed: {}",
                    std::fs::read_to_string(log()).unwrap_or_else(|e| e.to_string())
                );
                let mut message = MSG::default();
                while PeekMessageW(&mut message, None, 0, 0, PM_REMOVE).as_bool() {
                    DispatchMessageW(&message);
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            assert!(seen.saves.get() >= 1, "the edit was not stored");
            assert!(seen.redraws.get() >= 1, "the slide was not redrawn");
            if program().is_none() {
                about(size(&object), (9000, 6000));
            } else {
                assert_ne!(size(&object), (12000, 8000), "the slide kept the old picture");
            }
            let persist: IPersistStorage = object.cast().unwrap();
            OleSave(&persist, &child, true).unwrap();
            persist.SaveCompleted(None).unwrap();
            let _ = object.Close(OLECLOSE_NOSAVE);
            seen.object.borrow_mut().take();
            child.Commit(0).unwrap();
            drop((object, persist, view, site, sink, slide, child));
            root.Commit(0).unwrap();
        }
    }

    fn reopened(file: &HSTRING) {
        unsafe {
            let root = StgOpenStorage(file, None, STGM_READ | STGM_SHARE_EXCLUSIVE, None, 0).unwrap();
            let child = root.OpenStorage(w!("Object 1"), None, STGM_READ | STGM_SHARE_EXCLUSIVE, std::ptr::null(), 0).unwrap();
            let stream = child.OpenStream(w!("Graphy Project"), None, STGM_READ | STGM_SHARE_EXCLUSIVE, 0).unwrap();
            let mut text = vec![0u8; 1 << 20];
            let mut read = 0;
            stream.Read(text.as_mut_ptr().cast(), text.len() as u32, Some(&mut read)).ok().unwrap();
            text.truncate(read as usize);
            if program().is_none() {
                assert_eq!(text, b"project edited");
            } else {
                assert!(!text.is_empty() && text != project(), "the edit is not in the document");
            }
        }
    }
}
