"""Windows enhanced metafile and Office picture transfer."""

import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import tempfile
import subprocess
import time
import os


def bind(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype = result
    f.argtypes = args
    return f


def check(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


def write_emf(page, out):
    import pypdfium2.raw as pdf

    gdi = c.WinDLL("gdi32", use_last_error=True)
    create = bind(
        gdi, "CreateEnhMetaFileW", w.HDC, w.HDC, w.LPCWSTR, c.POINTER(w.RECT), w.LPCWSTR
    )
    close = bind(gdi, "CloseEnhMetaFile", w.HANDLE, w.HDC)
    delete = bind(gdi, "DeleteEnhMetaFile", w.BOOL, w.HANDLE)
    caps = bind(gdi, "GetDeviceCaps", c.c_int, w.HDC, c.c_int)
    width, height = page.get_size()
    frame = w.RECT(0, 0, round(width * 2540 / 72), round(height * 2540 / 72))
    dc = check(create(None, str(out), c.byref(frame), None))
    try:
        # Keep sub-point coordinates while recording a physical frame in 0.01 mm.
        extent = (round(width * 10), round(height * 10))
        viewport = (round(width * caps(dc, 88) / 72), round(height * caps(dc, 90) / 72))
        check(bind(gdi, "SetMapMode", c.c_int, w.HDC, c.c_int)(dc, 8))
        for name, size in (("SetWindowExtEx", extent), ("SetViewportExtEx", viewport)):
            check(
                bind(gdi, name, w.BOOL, w.HDC, c.c_int, c.c_int, c.c_void_p)(
                    dc, *size, None
                )
            )
        check(pdf.FPDF_SetPrintMode(pdf.FPDF_PRINTMODE_EMF))
        check(pdf.FPDF_RenderPage(dc, page.raw, 0, 0, *extent, 0, pdf.FPDF_PRINTING))
    finally:
        handle = check(close(dc))
        delete(handle)


def write_wmf(page, out):
    """A placeable Windows metafile, converted from the same drawing as the EMF."""
    import struct
    import tempfile
    from pathlib import Path

    gdi = c.WinDLL("gdi32", use_last_error=True)
    load = bind(gdi, "GetEnhMetaFileW", w.HANDLE, w.LPCWSTR)
    delete = bind(gdi, "DeleteEnhMetaFile", w.BOOL, w.HANDLE)
    convert = bind(gdi, "GetWinMetaFileBits", w.UINT, w.HANDLE, w.UINT, c.c_void_p, c.c_int, w.HDC)
    create = bind(gdi, "CreateCompatibleDC", w.HDC, w.HDC)
    drop = bind(gdi, "DeleteDC", w.BOOL, w.HDC)
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "page.emf"
        write_emf(page, source)
        handle, dc = check(load(str(source))), check(create(None))
        try:
            size = check(convert(handle, 0, None, 8, dc))
            bits = (c.c_ubyte * size)()
            check(convert(handle, size, bits, 8, dc))
        finally:
            drop(dc)
            delete(handle)
    # The placeable header gives the size, here in units of 1/1440 inch or coarser.
    width, height = page.get_size()
    inch = min(1440, int(32767 * 72 / max(width, height)))
    head = struct.pack(
        "<LHhhhhHL", 0x9AC6CDD7, 0, 0, 0, round(width * inch / 72), round(height * inch / 72), inch, 0
    )
    total = 0
    for word in struct.unpack("<10H", head):
        total ^= word
    out.write_bytes(head + struct.pack("<H", total) + bytes(bits))


def clipboard(path, svg, pdf):
    ui = c.WinDLL("user32", use_last_error=True)
    mem = c.WinDLL("kernel32", use_last_error=True)
    gdi = c.WinDLL("gdi32", use_last_error=True)
    create = bind(
        ui,
        "CreateWindowExW",
        w.HWND,
        w.DWORD,
        w.LPCWSTR,
        w.LPCWSTR,
        w.DWORD,
        c.c_int,
        c.c_int,
        c.c_int,
        c.c_int,
        w.HWND,
        w.HMENU,
        w.HINSTANCE,
        c.c_void_p,
    )
    destroy = bind(ui, "DestroyWindow", w.BOOL, w.HWND)
    start = bind(ui, "OpenClipboard", w.BOOL, w.HWND)
    put = bind(ui, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)
    register = bind(ui, "RegisterClipboardFormatW", w.UINT, w.LPCWSTR)
    alloc = bind(mem, "GlobalAlloc", w.HANDLE, w.UINT, c.c_size_t)
    lock = bind(mem, "GlobalLock", c.c_void_p, w.HANDLE)
    unlock = bind(mem, "GlobalUnlock", w.BOOL, w.HANDLE)
    free = bind(mem, "GlobalFree", w.HANDLE, w.HANDLE)
    delete = bind(gdi, "DeleteEnhMetaFile", w.BOOL, w.HANDLE)
    window = check(create(0, "STATIC", "Graphy", 0, 0, 0, 0, 0, -3, None, None, None))
    handles = {}
    try:
        handles[14] = (
            check(bind(gdi, "GetEnhMetaFileW", w.HANDLE, w.LPCWSTR)(str(path))),
            delete,
        )
        for label, data in (
            ("image/svg+xml", svg),
            ("SVG", svg),
            ("Portable Document Format", pdf),
        ):
            fmt = check(register(label))
            h = check(alloc(2, len(data)))
            handles[fmt] = (h, free)
            c.memmove(check(lock(h)), data, len(data))
            unlock(h)
        for _ in range(20):
            if start(window):
                break
            time.sleep(0.025)
        else:
            raise ValueError("The clipboard is busy. Try again.")
        try:
            check(ui.EmptyClipboard())
            for fmt in list(handles):
                check(put(fmt, handles[fmt][0]))
                del handles[fmt]  # Windows owns each successfully transferred handle.
        finally:
            ui.CloseClipboard()
    finally:
        for h, release in handles.values():
            release(h)
        destroy(window)


WORD = """
$ErrorActionPreference='Stop'
$app=[Runtime.InteropServices.Marshal]::GetActiveObject('Word.Application')
$range=$app.Selection.Range.Duplicate
$range.Collapse(0)
$size=$range.PageSetup
$shape=$app.ActiveDocument.InlineShapes.AddPicture($env:GRAPHY_EMF,$false,$true,$range)
$shape.LockAspectRatio=-1
$width=$size.PageWidth-$size.LeftMargin-$size.RightMargin
$height=$size.PageHeight-$size.TopMargin-$size.BottomMargin
if ($shape.Width -gt $width) { $shape.Width=$width }
if ($shape.Height -gt $height) { $shape.Height=$height }
"""

POWERPOINT = """
$ErrorActionPreference='Stop'
$app=[Runtime.InteropServices.Marshal]::GetActiveObject('PowerPoint.Application')
$slide=$app.ActiveWindow.View.Slide
$size=$app.ActivePresentation.PageSetup
$shape=$slide.Shapes.AddPicture($env:GRAPHY_EMF,0,-1,0,0,-1,-1)
$shape.LockAspectRatio=-1
if ($shape.Width -gt $size.SlideWidth-48) { $shape.Width=$size.SlideWidth-48 }
if ($shape.Height -gt $size.SlideHeight-48) { $shape.Height=$size.SlideHeight-48 }
$shape.Left=($size.SlideWidth-$shape.Width)/2
$shape.Top=($size.SlideHeight-$shape.Height)/2
"""


def office(q):
    from .publication import pdf_bytes
    import pypdfium2 as pdfium

    (svg,) = q["pages"]
    pdf = pdf_bytes([svg])
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "Graphy.emf"
        with pdfium.PdfDocument(pdf) as doc:
            write_emf(doc[0], path)
        if q["task"] == "copy":
            clipboard(path, svg.encode(), pdf)
            return "Copied a vector picture for Office."
        shell = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        result = subprocess.run(
            [
                str(shell),
                "-NoProfile",
                "-NonInteractive",
                "-STA",
                "-Command",
                WORD if q["task"] == "word" else POWERPOINT,
            ],
            env=dict(os.environ, GRAPHY_EMF=str(path)),
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
            capture_output=True,
        )
        if q["task"] == "word":
            if result.returncode:
                raise ValueError(
                    "Word could not insert the picture. Place the cursor in an editable document and try again."
                )
            return "Inserted a vector picture in the active Word document."
        if result.returncode:
            raise ValueError(
                "PowerPoint could not insert the picture. Select a slide in an editable presentation and try again."
            )
        return "Inserted a vector picture on the active slide."


def prism_registration(preference=""):
    """Read the registered document class. Never instantiate a user-provided COM class."""
    import winreg
    from uuid import UUID

    def read(path, view):
        try:
            with winreg.OpenKey(
                winreg.HKEY_CLASSES_ROOT, path, 0, winreg.KEY_READ | view
            ) as key:
                return str(winreg.QueryValueEx(key, None)[0])
        except OSError:
            return ""

    desired = UUID(preference) if preference else None
    for bitness, view in [(64, winreg.KEY_WOW64_64KEY), (32, winreg.KEY_WOW64_32KEY)]:
        for ext in (".pzfx", ".prism", ".pzf"):
            prog = read(ext, view)
            clsid = read(prog + "\\CLSID", view) if prog else ""
            try:
                identifier = desired or UUID(clsid)
            except ValueError:
                continue
            key = "CLSID\\{" + str(identifier).upper() + "}"
            title = read(key, view)
            server = read(key + "\\LocalServer32", view)
            registered = read(key + "\\ProgID", view)
            description = " ".join([title, server, registered]).lower()
            if (
                "prism" in description
                and ("graphpad" in description or "graphpad" in prog.lower())
                and server
            ):
                return f"{title or registered} · {bitness}-bit registry · {identifier}"
    return "No matching GraphPad Prism document server detected."
