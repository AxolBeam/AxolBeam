"""Print sheet with the small boards for the head camera (one per size of camera picture), for the printer or
as a PDF. The boards come from laserwerk.camera.head_lens; the print size does not have to be exact."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QImage, QPainter, QPen

from ..camera import head_lens as HL
from .texts import t

DPI = 600
PAGE_MM = (210.0, 297.0)          # A4 upright


def pattern_mm(square_mm: float) -> tuple[float, float]:
    """Width and height of the black pattern as printed at 100 % (what one measures with a ruler)."""
    return (HL.HEAD_PATTERN[0] + 1) * square_mm, (HL.HEAD_PATTERN[1] + 1) * square_mm


def _mm_text(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


RULER = (20.0, 185.0, 100.0)      # left, top and length of the measuring line (mm)


ROWS = ((40.0, ("A", "B", "C")), (110.0, ("D",)))     # top of each row (mm) and its cards
COLUMN = 62.0                                         # width of a column: card, cutting line and its label


def layout() -> list[tuple[str, float, QRectF]]:
    """(name, square mm, place of the card on the page in mm), with room for cutting between them."""
    sizes = dict(HL.CARDS)
    out = []
    for top, names in ROWS:
        for i, name in enumerate(names):
            sq = sizes[name]
            img = HL.card_image(sq, DPI)
            w, h = img.shape[1] / DPI * 25.4, img.shape[0] / DPI * 25.4
            out.append((name, sq, QRectF(20.0 + i * COLUMN, top, w, h)))
    return out


def _label_top(top: float) -> float:
    """Labels of a row on one line, under its highest card."""
    return max(r.bottom() for _, _, r in layout() if abs(r.y() - top) < 1e-6) + 6.0


def draw(device) -> None:
    """Paint the sheet on a QPrinter or QPdfWriter (full page; places in mm, see layout())."""
    k = device.resolution() / 25.4

    def mm(r: QRectF) -> QRectF:
        return QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k)

    p = QPainter(device)
    f = QFont("Arial")
    f.setPointSizeF(14)
    p.setFont(f)
    p.drawText(mm(QRectF(20, 12, 170, 10)), Qt.AlignLeft, t("headcard.title"))
    f.setPointSizeF(9)
    p.setFont(f)
    p.drawText(mm(QRectF(20, 22, 170, 14)), Qt.TextWordWrap, t("headcard.how") + " " + t("headcard.which"))
    _ruler(p, k, mm)
    for name, sq, r in layout():
        img = HL.card_image(sq, DPI)
        q = QImage(img.data, img.shape[1], img.shape[0], img.shape[1], QImage.Format_Grayscale8)
        p.drawImage(mm(r), q)
        pen = QPen(Qt.gray)
        pen.setStyle(Qt.DashLine)
        pen.setWidthF(0.2 * k)
        p.setPen(pen)
        p.drawRect(mm(r.adjusted(-3, -3, 3, 3)))        # cutting line
        p.setPen(Qt.black)
        p.drawText(mm(QRectF(r.x() - 3, _label_top(r.y()), COLUMN - 4, 12)), Qt.AlignLeft | Qt.TextWordWrap,
                   t("headcard.card", name=name, w=_mm_text(pattern_mm(sq)[0]),
                     h=_mm_text(pattern_mm(sq)[1])))
    p.end()


def _ruler(p, k, mm) -> None:
    """A 10 cm line with centimetre and millimetre ticks, to check the print with a ruler."""
    x0, y0, length = RULER
    pen = QPen(Qt.black)
    pen.setWidthF(0.25 * k)
    p.setPen(pen)
    p.drawLine(int(x0 * k), int(y0 * k), int((x0 + length) * k), int(y0 * k))
    for i in range(int(length) + 1):
        tick = 4.0 if i % 10 == 0 else (2.5 if i % 5 == 0 else 1.5)
        p.drawLine(int((x0 + i) * k), int(y0 * k), int((x0 + i) * k), int((y0 + tick) * k))
        if i % 10 == 0:
            p.drawText(mm(QRectF(x0 + i - 4, y0 + 4.5, 8, 4)), Qt.AlignHCenter, str(i // 10))
    p.drawText(mm(QRectF(x0 + length + 3, y0 + 1, 15, 5)), Qt.AlignLeft, "cm")
    p.drawText(mm(QRectF(x0, y0 + 11, 170, 12)), Qt.TextWordWrap, t("headcard.ruler"))


def save_pdf(path: str) -> None:
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter
    w = QPdfWriter(path)
    w.setResolution(DPI)
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0)))
    draw(w)


def print_sheet(parent, *, overview=False):
    """Both preparation pages use the same print dialog. No file dialog on cancelling or missing printers."""
    from PySide6.QtGui import QPageLayout, QPageSize
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
    from PySide6.QtWidgets import QDialog, QMessageBox
    from PySide6.QtCore import QMarginsF
    if not QPrinterInfo.availablePrinterNames():
        QMessageBox.information(parent, t("guide.print" if overview else "headlens.print"), t("guide.no_printer"))
        return
    pr = QPrinter(QPrinter.HighResolution)
    orientation = QPageLayout.Landscape if overview else QPageLayout.Portrait
    pr.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), orientation, QMarginsF(0, 0, 0, 0)))
    pr.setFullPage(True)
    if QPrintDialog(pr, parent).exec() == QDialog.Accepted:
        if overview:
            from .camera_live import LensWizard
            LensWizard.draw_board(pr)
        else:
            draw(pr)
