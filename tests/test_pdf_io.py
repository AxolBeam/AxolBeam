import base64
import io
import sys
from unittest.mock import patch

from PIL import Image
from laserwerk.core.document import Document, Shape
from laserwerk.core.formats import load_pdf, save_pdf


def test_bitmap_and_curve_without_mupdf(tmp_path):
    raw = io.BytesIO()
    Image.new("RGB", (16, 8), "blue").save(raw, "PNG")
    d = Document()
    d.add(Shape("bitmap", 0, (0, 1, -1, 0, 50, 60), dict(data=base64.b64encode(raw.getvalue()).decode(), w=20, h=10)))
    d.add(Shape("path", 2, (1, 0, 0, 1, 0, 0), dict(subpaths=[dict(start=[1, 2], segs=[["C",3,4,5,6,7,8]], closed=False)])))
    path = str(tmp_path / "out.pdf")
    with patch.dict(sys.modules, {"pymupdf": None}):
        save_pdf(d, path)
        out = load_pdf(path)
    assert not out.import_notes
    image, curve = out.shapes
    assert image.params["px_w"] == 16
    assert tuple(round(n) for n in image.xform) == (0, 1, -1, 0, 50, 60)
    assert curve.layer == 2 and curve.params["subpaths"][0]["segs"][0][0] == "C"


def test_import_reports_live_text_and_clipping(tmp_path):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject
    from laserwerk.gui.texts import t
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    stream = DecodedStreamObject()
    stream.set_data(b"q 0 0 40 40 re W n 10 10 80 80 re S Q BT (Test) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    path = tmp_path / "partial.pdf"
    writer.write(path)
    doc = load_pdf(str(path))
    assert set(doc.import_notes) == {t("pdf.text"), t("pdf.partial")}
