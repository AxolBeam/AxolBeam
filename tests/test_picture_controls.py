"""Only show controls offered by the visible camera, without touching hardware."""
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from axolbeam.camera.store import CameraConfig
from axolbeam.camera.usb_controls import Control
from axolbeam.gui.usb_controls import PictureControls


def test_picture_controls_follow_camera_and_capabilities():
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    layout = QVBoxLayout(parent)
    view = QWidget()
    layout.addWidget(view)
    current = [CameraConfig("Overview", "overview", "dshow:Example")]
    spec = Control(1, 100, 1, 15, False, 8, False)
    save = Mock()
    with patch("axolbeam.gui.usb_controls.adjust", return_value={"focus": spec, "usb_contrast": spec}) as read:
        strip = PictureControls(layout, view, lambda: current[0], None, save=save)
        try:
            assert not read.called
            parent.show()
            app.processEvents()
            bar = strip.bar
            assert bar.isVisible()
            assert bar.selector.count() == 2
            assert bar.selector.currentData() == "usb_contrast"
            bar.selector.setCurrentIndex(1)
            assert bar.rows["focus"][2].isVisible()
            assert not bar.rows["focus"][3].isVisible()
            assert not bar.rows["usb_contrast"][2].isVisible()
            view.hide()
            assert not bar.isVisible()
            current[0] = CameraConfig("Head", "head", "endoskop")
            view.show()
            assert strip.bar is None
            assert not save.called
        finally:
            parent.close()
            parent.deleteLater()


def test_pi_hides_late_response_when_picture_is_hidden():
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    layout = QVBoxLayout(parent)
    view = QWidget()
    layout.addWidget(view)
    cam = CameraConfig("Head", "head", "http://pi.local:8082/stream")
    with patch("axolbeam.gui.camera_pi.PiSliders._go"):
        strip = PictureControls(layout, view, cam, None, save=Mock())
        try:
            parent.show()
            app.processEvents()
            view.hide()
            strip.bar._answer({"focus": dict(min=1, max=20, step=1, default=3, value=2,
                                            can_auto=True, auto=True)}, None)
            assert not strip.bar.isVisible()
            view.show()
            strip.bar._answer({"focus": dict(min=1, max=20, step=1, default=3, value=2,
                                            can_auto=True, auto=True)}, None)
            assert strip.bar.isVisible()
            assert strip.bar.rows["focus"][3].isChecked()
            assert not strip.bar.rows["focus"][2].isEnabled()
        finally:
            parent.close()
            parent.deleteLater()
