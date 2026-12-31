"""Render Graphy's restricted SVG scenes locally, with dimensions in points."""

from io import BytesIO
import re
import math
from xml.etree import ElementTree as ET
from defusedxml.ElementTree import fromstring
from reportlab.graphics import renderPDF, renderPS
from reportlab.pdfgen.canvas import Canvas
from svglib.svglib import svg2rlg

NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
ELEMENTS = {
    f"{{{NS}}}{tag}"
    for tag in "svg defs clipPath g rect line circle polygon path text".split()
}
ATTRS = set("""width height viewBox x y x1 y1 x2 y2 r rx cx cy fill fill-opacity
stroke stroke-width stroke-opacity stroke-dasharray font-size font-weight font-family
text-anchor dominant-baseline transform clip-path id points d""".split())


def drawing(svg):
    root = fromstring(svg, forbid_dtd=True)
    if root.tag != f"{{{NS}}}svg":
        raise ValueError("Expected a Graphy scene.")
    for el in root.iter():
        if el.tag not in ELEMENTS or not ATTRS.issuperset(el.attrib):
            raise ValueError("Unsupported SVG content.")
        for k, v in el.attrib.items():
            if k == "font-family":
                el.set(k, "Helvetica")
            if k == "clip-path":
                if not re.fullmatch(r"url\(#[\w-]+\)", v):
                    raise ValueError("Invalid local clipping path.")
            elif re.search(r"url\s*\(", v, re.I) or "\\" in v:
                raise ValueError("External resources are disabled.")
    for key in ("width", "height"):
        size = float(root.attrib[key].removesuffix("pt"))
        if not 1 <= size <= 5000:
            raise ValueError("Invalid page dimensions.")
        root.set(key, f"{size}pt")
    result = svg2rlg(BytesIO(ET.tostring(root, encoding="utf-8")))
    if result is None:
        raise ValueError("Could not render the figure.")
    return result


def pdf_bytes(pages):
    stream = BytesIO()
    canvas = Canvas(stream, pageCompression=1)
    canvas.setCreator("Graphy")
    for svg in pages:
        scene = drawing(svg)
        canvas.setPageSize((scene.width, scene.height))
        renderPDF.draw(scene, canvas, 0, 0)
        canvas.showPage()
    canvas.save()
    return stream.getvalue()


def publish(q, out):
    pages, fmt = q["pages"], q["format"]
    if not 1 <= len(pages) <= 64 or (fmt != "pdf" and len(pages) > 1):
        raise ValueError("Choose PDF for multiple pages.")
    if fmt == "eps":
        out.write_bytes(renderPS.drawToString(drawing(pages[0])))
        return
    pdf = pdf_bytes(pages)
    if fmt == "pdf":
        out.write_bytes(pdf)
        return
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(pdf) as doc:
        page = doc[0]
        if fmt == "emf":
            from .office import write_emf

            write_emf(page, out)
            return
        if fmt not in ("png", "tiff"):
            raise ValueError("Unsupported format.")
        dpi = int(q.get("dpi", 600))
        if dpi not in (300, 600, 1200):
            raise ValueError("Invalid resolution.")
        if math.prod(math.ceil(x * dpi / 72) for x in page.get_size()) > 110_000_000:
            raise ValueError("Use a smaller page or lower DPI for this image.")
        bitmap = page.render(scale=dpi / 72)
        img = bitmap.to_pil().convert(
            "CMYK" if fmt == "tiff" and q.get("mode") == "CMYK" else "RGB"
        )
        img.save(
            out,
            format=fmt.upper(),
            dpi=(dpi, dpi),
            **({"compression": "tiff_lzw"} if fmt == "tiff" else {}),
        )
