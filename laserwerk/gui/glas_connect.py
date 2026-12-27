""
from __future__ import annotations

import threading

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QMenuBar, QMessageBox, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..remote.pairing import display_name

CYAN = QColor("#4fd1ff")
OK = QColor("#39f0a0")
WARN = QColor("#ff6a76")
TEXT = QColor("#eaf4ff")
SOFT = QColor(190, 215, 240, 158)
EDGE = QColor(150, 172, 205, 51)
MONO = '"Share Tech Mono", "Cascadia Mono", Consolas'


def draw_icon(p: QPainter, kind: str, rect: QRectF, color: QColor):
    """WLAN (three arcs and a dot) or USB (trident), drawn on a 24x24 grid like the HTML symbols."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(rect.topLeft())
    s = rect.width() / 24.0
    p.scale(s, s)
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind == "wifi":
        for r in (15, 10.5, 5.5):                             # arcs of the HTML symbol, one common centre
            p.drawArc(QRectF(12 - r, 20.25 - r, 2 * r, 2 * r), 48 * 16, 84 * 16)
        p.setBrush(color)
        p.drawEllipse(QPointF(12, 19.5), 1.1, 1.1)
    else:
        p.drawLine(QPointF(12, 3), QPointF(12, 17))
        p.drawEllipse(QPointF(12, 19), 2, 2)
        path = QPainterPath()
        path.moveTo(12, 9)
        path.lineTo(7, 8)
        path.lineTo(7, 13)
        path.moveTo(12, 12)
        path.lineTo(17, 10)
        path.lineTo(17, 8)
        p.drawPath(path)
        p.drawRect(QRectF(5.5, 12, 3, 3))
        p.setBrush(color)
        p.drawEllipse(QPointF(17, 7), 1.3, 1.3)
    p.restore()


class ConnButton(QWidget):
    """The element in the menu bar: icon, status dot and text."""
    clicked = Signal()

    def shown(self) -> str:
        """The state text in the current language, decided when painting (the language may change later)."""
        from . import i18n_de
        t = self.text
        if i18n_de.LANGUAGE == "en":
            t = (t.replace("Nicht verbunden", "Not connected").replace(" verbunden", " connected"))
        else:
            t = t.replace("Not connected", "Nicht verbunden").replace(" connected", " verbunden")
        return t

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind, self.on, self.text = "wifi", False, "Nicht verbunden"
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setObjectName("glas_conn")
        self.setToolTip("Verbindung zum Laser wählen")

    def set_state(self, kind: str, on: bool, text: str):
        self.kind, self.on, self.text = kind, on, text
        self.updateGeometry()
        self.update()

    def _font(self) -> QFont:
        f = QFont(self.font())
        f.setWeight(QFont.DemiBold)
        return f

    def sizeHint(self) -> QSize:
        w = self.fontMetrics().horizontalAdvance(self.shown()) + 12 + 18 + 8 + 8 + 8 + 12 + 6
        return QSize(max(w, 150), 30)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(79, 209, 255, 128) if self._hover else EDGE, 1))
        p.setBrush(QColor(79, 209, 255, 22) if self._hover else Qt.NoBrush)
        p.drawRoundedRect(r, 3, 3)
        x = 12.0
        draw_icon(p, self.kind, QRectF(x, (self.height() - 18) / 2, 18, 18), TEXT if self.on else SOFT)
        x += 18 + 8
        col = OK if self.on else QColor("#ffc15c") if getattr(self, "partial", False) else WARN
        cy = self.height() / 2
        for rad, a in ((6.5, 30), (5.0, 60)):                    # glow of the dot
            g = QColor(col)
            g.setAlpha(a)
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(QPointF(x + 4, cy), rad, rad)
        p.setBrush(col)
        p.drawEllipse(QPointF(x + 4, cy), 4, 4)
        x += 8 + 8
        p.setFont(self._font())
        p.setPen(TEXT)
        p.drawText(QRectF(x, 0, self.width() - x - 8, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.shown())


def _lang(text: str) -> str:
    """Gezeichnete Texte (kein Widget-Text) bei Sprache Englisch übersetzen."""
    try:
        from . import i18n_de
        return i18n_de.en_of(text) if i18n_de.LANGUAGE == "en" and text else text
    except Exception:  # noqa: BLE001
        return text


class OptionButton(QPushButton):
    """One choice in the popup (.opt): icon, title, small second line."""

    def __init__(self, kind: str, title: str, sub: str, parent=None):
        super().__init__(parent)
        self.kind, self.title, self.sub = kind, title, sub
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(52)
        self.setMinimumWidth(300)

    def fonts(self) -> tuple[QFont, QFont]:
        """Of the title and of the small second line."""
        f, f2 = QFont(self.font()), QFont(self.font())
        f.setWeight(QFont.DemiBold)
        f2.setWeight(QFont.Normal)
        f2.setPointSizeF(max(8.0, f.pointSizeF() - 2.0))
        return f, f2

    def set_sub(self, sub: str):
        self.sub = sub
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        sel, hov = self.isChecked(), self.underMouse() and self.isEnabled()
        p.setPen(QPen(CYAN if sel else (QColor(79, 209, 255, 128) if hov else EDGE), 1))
        p.setBrush(QColor(79, 209, 255, 26) if sel else (QColor(79, 209, 255, 14) if hov else Qt.NoBrush))
        p.drawRoundedRect(r, 2, 2)
        op = 1.0 if self.isEnabled() else 0.45
        p.setOpacity(op)
        draw_icon(p, self.kind, QRectF(10, (self.height() - 22) / 2, 22, 22), CYAN if sel else TEXT)
        f, f2 = self.fonts()
        p.setFont(f)
        p.setPen(TEXT)
        p.drawText(QRectF(42, 7, self.width() - 52, 20), Qt.AlignVCenter | Qt.AlignLeft, _lang(self.title))
        p.setFont(f2)
        p.setPen(SOFT)
        p.drawText(QRectF(42, 27, self.width() - 52, 18), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f2).elidedText(_lang(self.sub), Qt.ElideRight, self.width() - 52))


class _Primary(QPushButton):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(36)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = QLinearGradient(0, 0, 0, self.height())
        k = 1.25 if self.underMouse() else 1.0
        g.setColorAt(0, QColor("#2f7bff").lighter(int(100 * k)))
        g.setColorAt(1, QColor("#0d3bb0").lighter(int(100 * k)))
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(g if self.isEnabled() else QColor(40, 60, 90))
        p.setPen(QPen(QColor("#6fdcff"), 1))
        p.drawRoundedRect(r, 3, 3)
        f = QFont(self.font())
        f.setWeight(QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        p.setFont(f)
        p.setPen(QColor("#ffffff") if self.isEnabled() else SOFT)
        p.drawText(self.rect(), Qt.AlignCenter, self.text())


class ConnPopup(QFrame):
    """Glass popup below the element: choose Raspberry Pi (WLAN) or USB, then Connect / Disconnect."""
    found = Signal(list)

    def __init__(self, win, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.win = win
        self.setObjectName("glas_connpanel")
        self.setAttribute(Qt.WA_StyleSheet, False)
        self.setStyleSheet("")
        self.pis: list[dict] = []
        self._mode = "pi"
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 14)
        v.setSpacing(0)
        t = QLabel("VERBINDUNG")
        tf = QFont(self.font())
        tf.setFamilies(["Orbitron", "Bahnschrift", "Segoe UI"])
        tf.setPointSizeF(8.0)
        tf.setLetterSpacing(QFont.AbsoluteSpacing, 2.0)
        t.setFont(tf)
        t.setStyleSheet("color: rgba(190,215,240,158); background: transparent;")
        v.addWidget(t)
        v.addSpacing(6)
        self.opt_pi = OptionButton("wifi", "Raspberry Pi über WLAN", "Suche läuft …")
        self.opt_usb = OptionButton("usb", "USB-Kabel", "")
        self.opt_sim = OptionButton("usb", "Simulator (zum Testen ohne Laser)",
                                    "Nur zum Üben: nichts brennt, nichts fährt")
        for o, m in ((self.opt_pi, "pi"), (self.opt_usb, "usb"), (self.opt_sim, "sim")):
            o.clicked.connect(lambda _=False, mm=m: self.set_mode(mm))
            v.addWidget(o)
            v.addSpacing(8)
        self.choice = QComboBox()
        self.choice.setFixedHeight(28)
        v.addWidget(self.choice)
        self.choice.currentIndexChanged.connect(self._usb_line)
        self.go = _Primary("Verbinden")
        self.go.clicked.connect(self._go)
        v.addSpacing(10)
        v.addWidget(self.go)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: rgba(190,215,240,200); background: transparent; padding-top: 8px;")
        self.status.hide()
        v.addWidget(self.status)
        self.found.connect(self._found)
        self.setFixedWidth(340)

    # ---- drawing
    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor(24, 39, 63))
        g.setColorAt(1, QColor(11, 19, 34))
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(g)
        p.setPen(QPen(QColor(150, 172, 205, 70), 1))
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QPen(QColor(255, 255, 255, 36), 1))                 # light edge on top
        p.drawLine(QPointF(4, 1.5), QPointF(self.width() - 4, 1.5))

    # ---- state
    def laser(self):
        return getattr(self.win, "laser", None)

    def connected(self) -> bool:
        L = self.laser()
        return bool(L is not None and L.btn_conn.isChecked())

    def spec(self) -> str:
        """What is connected right now. Not the port box: that one may have moved on to another port since."""
        br = getattr(self.win, "bridge", None)
        L = self.laser()
        return (getattr(br, "spec", "") if getattr(br, "drv", None) is not None else "") or (L.spec() if L else "")

    def usb_ports(self) -> list[tuple[str, str]]:
        """(label, spec) of the serial ports the port box already lists."""
        out = []
        L = self.laser()
        if L is None:
            return out
        for i in range(L.port.count()):
            d = L.port.itemData(i)
            if isinstance(d, str) and d and not d.startswith(("lwpi://", "tcp://", "ws://", "sim")):
                out.append((L.port.itemText(i), d))
        return out

    def open_(self, anchor: QWidget):
        L = self.laser()
        if L is not None and hasattr(L, "refresh_ports") and not self.connected():
            try:
                L.refresh_ports()
            except Exception:  # noqa: BLE001
                pass
        self.status.hide()
        self._fill_modes()
        self.adjustSize()
        g = anchor.mapToGlobal(anchor.rect().bottomRight())
        self.move(g.x() - self.width() + 1, g.y() + 6)
        self.show()
        if not self.connected():
            self.search()

    def _fill_modes(self):
        on = self.connected()
        spec = self.spec() if on else ""
        if on:
            self._mode = "pi" if spec.startswith("lwpi://") else ("sim" if spec == "sim" else "usb")
        self._usb_line()
        self.opt_pi.set_sub(self._pi_sub())
        self.opt_pi.setEnabled(not on)
        self.opt_usb.setEnabled(not on)
        self.opt_sim.setEnabled(not on)
        self.set_mode(self._mode)
        from .texts import t
        txt = t("connect.disconnect" if on else "connect.connect")
        self.go.setText(txt)


        self.go.setProperty("en_text", txt)

    def _pi_sub(self) -> str:
        if self.pis:
            p = self.pis[0]
            return f"{display_name(p.get('name') or p['host'])} · automatisch gefunden"
        saved = self._saved_pis()
        if saved:
            return f"{display_name(saved[0]['host'])} · gekoppelt"
        return "Kein Pi gefunden · Suche läuft …" if getattr(self, "_searching", False) else "Kein Pi gefunden"

    @staticmethod
    def _saved_pis() -> list[dict]:
        try:
            from ..remote import pairing
            return [dict(v, host=v.get("host", k.rpartition(":")[0])) for k, v in pairing.load_all().items()
                    if isinstance(v, dict) and v.get("host")]
        except Exception:  # noqa: BLE001
            return []

    def set_mode(self, mode: str):
        self._mode = mode
        self.opt_pi.setChecked(mode == "pi")
        self.opt_usb.setChecked(mode == "usb")
        self.opt_sim.setChecked(mode == "sim")
        self.choice.clear()
        if mode == "sim":
            self.choice.addItem("Simulator (zum Testen ohne Laser)", "sim")
        elif mode == "usb":
            for label, spec in self.usb_ports():
                self.choice.addItem(label, spec)
            if self.connected():
                self._choose(self.spec())
        else:
            # one entry per real Pi: a found Pi and its saved pairing (same name with .local, or same host) are one
            seen, names = set(), set()
            for p in self.pis:
                names.add(str(p.get("name") or "").lower())
                names.add(str(p["host"]).lower())
            entries = [(p, False) for p in self.pis] + [(p, True) for p in self._saved_pis()]
            for p, saved in entries:
                host = str(p["host"])
                base = host.lower().removesuffix(".local")
                if saved and (host.lower() in names or base in names):
                    continue                                    # already listed as found
                spec = f"lwpi://{host}:{p.get('port', 7733)}"
                if spec in seen:
                    continue
                seen.add(spec)
                label = f"{display_name(p.get('name') or host)}  ({host})" if not saved else display_name(host)
                self.choice.addItem(label, spec)
            if self.connected():
                self._choose(self.spec())
        self.choice.setEnabled(not self.connected() and self.choice.count() > 0)
        self.choice.setVisible(self.choice.count() > 0)
        self.go.setEnabled(self.connected() or self.choice.count() > 0)
        self.adjustSize()

    def _usb_line(self, *_):
        """Under "USB-Kabel": the port that is connected or chosen in the list below, otherwise the first one."""
        ports = self.usb_ports()
        port = (self.choice.currentData() if self._mode == "usb" else "") or (ports[0][1] if ports else "")
        baud = getattr(getattr(self.win, "device", None), "baud", 115200)
        self.opt_usb.set_sub(f"{port} · {baud} Baud" if port else "Kein USB-Gerät gefunden")

    def _choose(self, spec: str):
        """The connected device in the list, added when the list does not know it."""
        if self.choice.findData(spec) < 0:
            self.choice.addItem(spec, spec)
        self.choice.setCurrentIndex(self.choice.findData(spec))

    # ---- Pi search (background, never blocks the window)
    def search(self):
        self._searching = True
        self.opt_pi.set_sub(self._pi_sub())

        def work():
            try:
                from ..remote import pairing
                res = pairing.discover(1.0)
            except Exception:  # noqa: BLE001
                res = []
            try:
                self.found.emit(res)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _found(self, res: list):
        self._searching = False
        self.pis = [r for r in res if isinstance(r, dict) and r.get("host")]
        self.opt_pi.set_sub(self._pi_sub())
        if self._mode == "pi" and not self.connected():
            self.set_mode("pi")

    # ---- connect / disconnect over the old panel
    def say(self, text: str, error: bool = False):
        self.status.setText(text)
        self.status.setStyleSheet("background: transparent; padding-top: 8px; color: "
                                  + ("#ff6a76" if error else "rgba(190,215,240,200)") + ";")
        self.status.show()
        self.adjustSize()

    def _go(self):
        L = self.laser()
        if L is None:
            self.say("Kein Laser-Bereich im Fenster.", True)
            return
        if self.connected():
            L.btn_conn.click()                               # -> disconnectRequested
            self.say("Getrennt.")
            QTimer.singleShot(500, self.close)
            return
        spec = self.choice.currentData()
        if not spec:
            self.say("Nichts zum Verbinden gefunden.", True)
            return
        if L.port.findData(spec) < 0:                          # same box the old panel reads (spec())
            L.port.addItem(spec, spec)
        L.port.setCurrentIndex(L.port.findData(spec))
        self.say("Verbinde …")
        self.repaint()
        msgs: list[str] = []
        orig = (QMessageBox.warning, QMessageBox.information, QMessageBox.critical)
        try:                                                    # errors become the status line, no modal box
            def grab(*a, **k):
                msgs.append(" ".join(str(x) for x in a[2:3]))
                return QMessageBox.Ok
            QMessageBox.warning = QMessageBox.information = QMessageBox.critical = staticmethod(grab)
            L.btn_conn.click()                               # -> connectRequested(spec)
        except Exception as e:  # noqa: BLE001
            msgs.append(str(e))
        finally:
            QMessageBox.warning, QMessageBox.information, QMessageBox.critical = orig
        if self.connected():
            self.say("Verbunden.")
            QTimer.singleShot(500, self.close)
        else:
            if L.btn_conn.isChecked():
                L.btn_conn.setChecked(False)
            if msgs and "\n" not in msgs[0].strip():         # a whole sentence that says what to do
                self.say(msgs[0].strip(), True)
                return
            first = (msgs[0].strip().splitlines() or ["Verbindung fehlgeschlagen"])[-1] if msgs else ""
            self.say("Verbindung fehlgeschlagen" + (f": {first}" if first else "."), True)


class ConnState:
    """Installs the element into a main window and keeps it in step with the old panel."""

    def __init__(self, win):
        self.win = win
        self.btn = ConnButton()
        self.holder = QWidget()
        h = QHBoxLayout(self.holder)
        h.setContentsMargins(0, 3, 10, 3)
        h.addWidget(self.btn)
        self.popup = ConnPopup(win, win)
        self.btn.clicked.connect(self.toggle)
        self.spec = ""
        self.pi_names: dict[str, str] = {}
        L = getattr(win, "laser", None)
        if L is not None:
            L.btn_conn.toggled.connect(self.refresh)
        self.refresh()

    def toggle(self):
        if self.popup.isVisible():
            self.popup.close()
        else:
            self.popup.open_(self.btn)

    def refresh(self, *_):
        L = getattr(self.win, "laser", None)
        on = bool(L is not None and L.btn_conn.isChecked())
        from .glas_widgets import _tr
        kind, text = "wifi", _tr("Not connected", "Nicht verbunden")
        if on:
            br = getattr(self.win, "bridge", None)
            spec = (getattr(br, "spec", "") if getattr(br, "drv", None) is not None else "") or L.spec()
            if spec.startswith("lwpi://"):
                name = ""
                for p in self.popup.pis + self.popup._saved_pis():
                    if f"lwpi://{p['host']}:{p.get('port', 7733)}" == spec:
                        name = p.get("name") or ""
                if not name or name == "Laserwerk-PC":
                    name = spec[7:].rpartition(":")[0] or spec[7:]
                label = display_name(name)
                if label != "AxolBeam-Pi":
                    label = f"Pi · {label}"
                text = _tr(f"{label} connected", f"{label} verbunden")
            elif spec == "sim":
                kind, text = "usb", _tr("Simulator connected", "Simulator verbunden")
            else:
                port = spec.split()[0] if spec else "?"
                kind, text = "usb", _tr(f"USB · {port} connected", f"USB · {port} verbunden")
        driver = getattr(getattr(self.win, "bridge", None), "drv", None)
        issue = driver.connection_issue() if on and hasattr(driver, "connection_issue") else ""
        self.btn.partial = issue in ("pi.usb_down", "pi.view_only")
        if issue:
            from .texts import t
            on, text = False, t(issue)
        self.btn.set_state(kind, on, text)
        self.holder.adjustSize()
        mb = self.win.menuBar()
        mb.updateGeometry()
        if hasattr(self, "brand"):
            self.brand.place()
        mb.update()
        if self.popup.isVisible():
            self.popup._fill_modes()


def install(win):
    """Element in the menu bar corner. Safe to call twice."""
    if getattr(win, "_glas_conn", None) is not None:
        return
    st = ConnState(win)
    mb: QMenuBar = win.menuBar()
    from .branding import MenuLogo
    st.brand = MenuLogo(mb, st.holder)
    st.holder.show()
    win._glas_conn = st
