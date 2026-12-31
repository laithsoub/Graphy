"""Offline publication and file exchange, including the actual Windows PDFium path."""

import sys
import json
import subprocess
from xml.etree import ElementTree as ET
import pytest
import pypdfium2 as pdfium
from PIL import Image
from graphy_worker.transfer import run

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="72pt" height="36pt" viewBox="0 0 72 36" font-family="Arial">
<defs><clipPath id="clip1"><rect width="72" height="36"/></clipPath></defs>
<g transform="translate(2 2)"><path d="M 0 0 L 12 0 L 12 10 Z" fill="#087968" clip-path="url(#clip1)"/>
<text x="0" y="24" font-size="8" font-weight="bold">Batch 42</text></g></svg>"""


def figure(tmp_path, fmt, **extras):
    path = tmp_path / ("trial." + fmt)
    assert run(dict(task="figure", format=fmt, path=str(path), pages=[SVG]) | extras)
    return path


def test_pdf_and_eps(tmp_path):
    path = figure(tmp_path, "pdf", pages=[SVG, SVG])
    with pdfium.PdfDocument(path) as doc:
        assert len(doc) == 2
        page = doc[1]
        assert page.get_size() == (72, 36)
        assert "Batch 42" in page.get_textpage().get_text_range()
    assert b"EPSF" in figure(tmp_path, "eps").read_bytes()[:32]


@pytest.mark.parametrize(
    "fmt,dpi,mode", [("png", 300, "RGB"), ("tiff", 600, "RGB"), ("tiff", 1200, "CMYK")]
)
def test_raster(tmp_path, fmt, dpi, mode):
    with Image.open(figure(tmp_path, fmt, dpi=str(dpi), mode=mode)) as im:
        assert im.size == (dpi, dpi // 2)
        assert im.mode == mode
        assert abs(im.info["dpi"][0] - dpi) < 0.1
        if fmt == "tiff":
            assert im.info["compression"] == "tiff_lzw"
        assert im.convert("RGB").getextrema()[0][0] < 150


@pytest.mark.skipif(sys.platform != "win32", reason="Windows GDI")
def test_emf(tmp_path):
    data = figure(tmp_path, "emf").read_bytes()
    assert int.from_bytes(data[:4], "little") == 1 and data[40:44] == b" EMF"
    assert int.from_bytes(data[52:56], "little") > 3
    assert (
        int.from_bytes(data[32:36], "little"),
        int.from_bytes(data[36:40], "little"),
    ) == (2540, 1270)


def test_reject_external_image_and_preserve_file(tmp_path):
    path = figure(tmp_path, "pdf")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        figure(
            tmp_path,
            "pdf",
            pages=[SVG.replace("</svg>", '<image href="file:///ignored"/></svg>')],
        )
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "fmt, name, mode, expected",
    [
        ("jpg", "JPEG", "RGB", "RGB"), ("jpg", "JPEG", "CMYK", "CMYK"), ("bmp", "BMP", "RGB", "RGB"),
        ("png", "PNG", "Gray", "L"), ("tiff", "TIFF", "Gray", "L"),
    ],
)
def test_other_image_formats(tmp_path, fmt, name, mode, expected):
    with Image.open(figure(tmp_path, fmt, dpi=100, mode=mode)) as img:
        assert (img.format, img.mode, img.size) == (name, expected, (100, 50))
        assert round(float(img.info["dpi"][0])) == 100


@pytest.mark.parametrize("fmt", ["png", "tiff"])
def test_transparent_background(tmp_path, fmt):
    with Image.open(figure(tmp_path, fmt, dpi=300, background="transparent")) as img:
        assert img.mode == "RGBA"
        alpha = img.getchannel("A")
        assert alpha.getextrema() == (0, 255)
    for bad in (dict(fmt="jpg", background="transparent"), dict(fmt="bmp", mode="CMYK"), dict(fmt="png", dpi=5)):
        with pytest.raises(ValueError):
            figure(tmp_path, bad.pop("fmt"), **bad)


def test_svg_is_kept_as_drawn(tmp_path):
    text = figure(tmp_path, "svg").read_text("utf-8")
    assert text.startswith("<?xml") and ET.fromstring(text.encode()).tag.endswith("svg")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows metafiles need GDI")
def test_placeable_metafile(tmp_path):
    data = figure(tmp_path, "wmf").read_bytes()
    assert data[:4] == b"\xd7\xcd\xc6\x9a" and len(data) > 100
    words = [int.from_bytes(data[i : i + 2], "little") for i in range(0, 22, 2)]
    total = 0
    for word in words[:10]:
        total ^= word
    assert total == words[10]


def test_transfer_protocol(tmp_path):
    q = dict(
        task="figure", format="pdf", pages=[SVG], path=str(tmp_path / "figure.pdf")
    )
    out = subprocess.run(
        [sys.executable, "-m", "graphy_worker.transfer"],
        input=json.dumps(q).encode(),
        capture_output=True,
        check=True,
    )
    assert json.loads(out.stdout) == dict(value=True)
