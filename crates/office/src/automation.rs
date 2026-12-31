//! Puts a graph into the open presentation or document.
use crate::PROG_ID;
use std::path::Path;
use std::time::Duration;
use windows::core::{Error, Interface, BSTR, GUID, HRESULT, HSTRING, IUnknown, PCWSTR};
use windows::Win32::Foundation::DISP_E_PARAMNOTFOUND;
use windows::Win32::System::Com::{
    CLSIDFromProgID, CoCreateInstance, IDispatch, CLSCTX_LOCAL_SERVER, DISPATCH_FLAGS,
    DISPATCH_METHOD, DISPATCH_PROPERTYGET, DISPATCH_PROPERTYPUT, DISPPARAMS, EXCEPINFO,
};
use windows::Win32::System::Ole::{GetActiveObject, DISPID_PROPERTYPUT};
use windows::Win32::System::Variant::{VARIANT, VT_ERROR};

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Target {
    PowerPoint,
    Word,
}
pub enum Insert<'a> {
    /// The graph [`crate::copy`] just put on the clipboard, or this picture if that fails.
    Clipboard { picture: &'a Path },
    /// A file whose own program provides the object, such as a Prism project.
    File(&'a Path),
}
#[derive(PartialEq, Debug)]
pub enum Outcome {
    Object,
    Picture,
}

/// A failed Office call with whatever explanation Office gave.
struct Failure {
    code: HRESULT,
    detail: String,
}
impl From<Error> for Failure {
    fn from(e: Error) -> Self {
        Self { code: e.code(), detail: String::new() }
    }
}
type Call<T> = Result<T, Failure>;

struct Obj(IDispatch);

fn missing() -> VARIANT {
    let mut v = VARIANT::default();
    unsafe {
        let inner = &mut v.Anonymous.Anonymous;
        inner.vt = VT_ERROR;
        inner.Anonymous.scode = DISP_E_PARAMNOTFOUND.0;
    }
    v
}

impl Obj {
    fn invoke(&self, name: &str, flags: DISPATCH_FLAGS, args: &[VARIANT]) -> Call<VARIANT> {
        let mut args: Vec<VARIANT> = args.iter().rev().cloned().collect();
        let mut id = 0;
        let wide = HSTRING::from(name);
        unsafe {
            self.0.GetIDsOfNames(&GUID::zeroed(), &PCWSTR(wide.as_ptr()), 1, 0x0409, &mut id)?;
        }
        let mut put = DISPID_PROPERTYPUT;
        let setting = flags == DISPATCH_PROPERTYPUT;
        let params = DISPPARAMS {
            rgvarg: args.as_mut_ptr(),
            rgdispidNamedArgs: if setting { &mut put } else { std::ptr::null_mut() },
            cArgs: args.len() as u32,
            cNamedArgs: u32::from(setting),
        };
        // Office answers "busy" while a dialog is open or a slide is redrawn.
        for attempt in 0.. {
            let mut out = VARIANT::default();
            let mut info = EXCEPINFO::default();
            let result = unsafe {
                self.0.Invoke(id, &GUID::zeroed(), 0x0409, flags, &params, Some(&mut out), Some(&mut info), None)
            };
            let detail = info.bstrDescription.to_string();
            let error = match result {
                Ok(()) => return Ok(out),
                Err(e) => e,
            };
            if !busy(error.code()) || attempt >= 40 {
                let code = if info.scode != 0 { HRESULT(info.scode) } else { error.code() };
                return Err(Failure { code, detail });
            }
            std::thread::sleep(Duration::from_millis(200));
        }
        unreachable!()
    }
    fn get(&self, name: &str) -> Call<Obj> {
        self.item(name, &[])
    }
    /// A property or method that returns an object.
    fn item(&self, name: &str, args: &[VARIANT]) -> Call<Obj> {
        let value = self.invoke(name, DISPATCH_FLAGS(DISPATCH_METHOD.0 | DISPATCH_PROPERTYGET.0), args)?;
        Ok(Obj(IDispatch::try_from(&value)?))
    }
    fn number(&self, name: &str) -> Call<f64> {
        Ok(f64::try_from(&self.invoke(name, DISPATCH_PROPERTYGET, &[])?)?)
    }
    fn text(&self, name: &str) -> Call<String> {
        Ok(BSTR::try_from(&self.invoke(name, DISPATCH_PROPERTYGET, &[])?)?.to_string())
    }
    fn set(&self, name: &str, value: impl Into<VARIANT>) -> Call<()> {
        self.invoke(name, DISPATCH_PROPERTYPUT, &[value.into()]).map(|_| ())
    }
    fn call(&self, name: &str, args: &[VARIANT]) -> Call<()> {
        self.invoke(name, DISPATCH_METHOD, args).map(|_| ())
    }
}

fn busy(code: HRESULT) -> bool {
    // RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER, VBA_E_IGNORE
    matches!(code.0 as u32, 0x8001_0001 | 0x8001_010A | 0x800A_C472)
}

/// The running program, or a new one.
fn application(id: &str) -> Call<Obj> {
    unsafe {
        let class = CLSIDFromProgID(&HSTRING::from(id))?;
        let mut found: Option<IUnknown> = None;
        if GetActiveObject(&class, None, &mut found).is_ok() {
            if let Some(app) = found.and_then(|a| a.cast::<IDispatch>().ok()) {
                return Ok(Obj(app));
            }
        }
        let app: IDispatch = CoCreateInstance(&class, None, CLSCTX_LOCAL_SERVER)?;
        Ok(Obj(app))
    }
}

/// Shrinks to fit without changing the proportions.
fn fit(shape: &Obj, width: f64, height: f64) -> Call<(f64, f64)> {
    let _ = shape.set("LockAspectRatio", -1);
    let (w, h) = (shape.number("Width")?, shape.number("Height")?);
    let scale = (width / w).min(height / h).min(1.0);
    if scale < 1.0 {
        shape.set("Width", w * scale)?;
        // Some versions ignore the lock on objects.
        shape.set("Height", h * scale)?;
    }
    Ok((w * scale, h * scale))
}

fn powerpoint(insert: &Insert) -> Call<Outcome> {
    let app = application("PowerPoint.Application")?;
    app.set("Visible", -1)?;
    let shows = app.get("Presentations")?;
    if shows.number("Count")? < 1.0 {
        shows.item("Add", &[(-1).into()])?;
    }
    let window = app.get("ActiveWindow")?;
    let show = window.get("Presentation")?;
    let slides = show.get("Slides")?;
    if slides.number("Count")? < 1.0 {
        slides.item("Add", &[1.into(), 12.into()])?; // ppLayoutBlank
    }
    // Slide sorter, reading and master views have no slide to work on.
    let slide = match window.get("View").and_then(|v| v.get("Slide")) {
        Ok(slide) => slide,
        Err(_) => {
            window.set("ViewType", 9)?; // ppViewNormal
            window.get("View")?.get("Slide")?
        }
    };
    let shapes = slide.get("Shapes")?;
    let picture = |path: &Path| {
        let file = VARIANT::from(path.to_string_lossy().as_ref());
        shapes.item("AddPicture", &[file, 0.into(), (-1).into(), 0.into(), 0.into()])
    };
    let (shape, outcome) = match insert {
        Insert::Clipboard { picture: file } => {
            let pasted = shapes
                .item("PasteSpecial", &[10.into()]) // ppPasteOLEObject
                .and_then(|range| range.item("Item", &[1.into()]));
            match pasted {
                Ok(shape) => {
                    let object = shape.get("OLEFormat").and_then(|o| o.text("ProgID"));
                    let kind = if object.is_ok_and(|id| id == PROG_ID) { Outcome::Object } else { Outcome::Picture };
                    (shape, kind)
                }
                Err(_) => (picture(file)?, Outcome::Picture),
            }
        }
        Insert::File(path) => {
            let file = VARIANT::from(path.to_string_lossy().as_ref());
            let args = [0.into(), 0.into(), (-1).into(), (-1).into(), missing(), file, 0.into()];
            (shapes.item("AddOLEObject", &args)?, Outcome::Object)
        }
    };
    let setup = show.get("PageSetup")?;
    let (width, height) = (setup.number("SlideWidth")?, setup.number("SlideHeight")?);
    let (w, h) = fit(&shape, width - 48.0, height - 48.0)?;
    shape.set("Left", (width - w) / 2.0)?;
    shape.set("Top", (height - h) / 2.0)?;
    let _ = app.call("Activate", &[]);
    Ok(outcome)
}

fn word(insert: &Insert) -> Call<Outcome> {
    let app = application("Word.Application")?;
    app.set("Visible", true)?;
    let documents = app.get("Documents")?;
    if documents.number("Count")? < 1.0 {
        documents.item("Add", &[])?;
    }
    let document = app.get("ActiveDocument")?;
    let selection = app.get("Selection")?;
    let shapes = document.get("InlineShapes")?;
    // Replacing selected text would lose the reader's words.
    selection.call("Collapse", &[0.into()])?;
    let picture = |path: &Path| {
        let file = VARIANT::from(path.to_string_lossy().as_ref());
        selection.get("InlineShapes")?.item("AddPicture", &[file, false.into(), true.into()])
    };
    let (shape, outcome) = match insert {
        Insert::Clipboard { picture: file } => {
            let range = selection.get("Range")?;
            let start = range.number("Start")?;
            let before = shapes.number("Count")?;
            // IconIndex, Link, Placement (inline), DisplayAsIcon, DataType (object)
            let pasted = selection
                .call("PasteSpecial", &[0.into(), false.into(), 0.into(), false.into(), 0.into()])
                .and_then(|_| {
                    let end = selection.get("Range")?.number("End")?;
                    document
                        .item("Range", &[(start as i32).into(), (end as i32).into()])?
                        .get("InlineShapes")?
                        .item("Item", &[1.into()])
                });
            match pasted {
                Ok(shape) if shapes.number("Count")? > before => {
                    let object = shape.get("OLEFormat").and_then(|o| o.text("ProgID"));
                    let kind = if object.is_ok_and(|id| id == PROG_ID) { Outcome::Object } else { Outcome::Picture };
                    (shape, kind)
                }
                _ => (picture(file)?, Outcome::Picture),
            }
        }
        Insert::File(path) => {
            let file = VARIANT::from(path.to_string_lossy().as_ref());
            let added = selection
                .get("InlineShapes")?
                .item("AddOLEObject", &[missing(), file, false.into(), false.into()])?;
            (added, Outcome::Object)
        }
    };
    let setup = selection.get("PageSetup")?;
    let room = |size: &str, a: &str, b: &str| -> Call<f64> {
        Ok(setup.number(size)? - setup.number(a)? - setup.number(b)?)
    };
    fit(
        &shape,
        room("PageWidth", "LeftMargin", "RightMargin")?,
        room("PageHeight", "TopMargin", "BottomMargin")?,
    )?;
    let _ = app.call("Activate", &[]);
    Ok(outcome)
}

/// Inserts into the active slide or at the cursor, starting the program when needed.
/// Call on a thread that ran [`crate::initialize`].
pub fn send(target: Target, insert: Insert) -> Result<Outcome, String> {
    let (name, result) = match target {
        Target::PowerPoint => ("PowerPoint", powerpoint(&insert)),
        Target::Word => ("Word", word(&insert)),
    };
    result.map_err(|e| match e.code.0 as u32 {
        // CO_E_CLASSSTRING, REGDB_E_CLASSNOTREG
        0x8004_01F3 | 0x8004_0154 => format!(
            "{name} is not installed on this computer. Use Copy, then paste the graph where you need it."
        ),
        _ if busy(e.code) => format!("{name} is busy. Close any open dialog there and try again."),
        // CO_E_SERVER_EXEC_FAILURE
        0x8008_0005 => format!("{name} did not start. Open it yourself, then try again."),
        code => {
            let detail = e.detail.trim();
            let reason = if detail.is_empty() { format!("Error {code:#010x}.") } else { detail.to_owned() };
            format!("{name} could not insert the graph. Open an editable document and try again. {name} says: {reason}")
        }
    })
}
