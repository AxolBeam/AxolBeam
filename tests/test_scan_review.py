"""Run with the device guard. No real camera, connection or motion is needed."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QWidget

from axolbeam.core.device import DeviceProfile
from axolbeam.core.scan_measure import measure_field
from axolbeam.gui.scan_review import ScanReview
from axolbeam.gui.fresh_button import FreshButton


def pattern(shift=3, rows=20):
    a = np.full((300, 500), 210, np.uint8)
    for k in range(rows):
        y = 225 - k * 8
        x = 90 + (k % 2) * shift
        a[y-1:y+2, x:x+320] = 45
    a[284:] = 0  # edge of the material
    a[1:4, 90:410] = 25  # neighbouring field
    return a


@pytest.mark.parametrize("shift", [-4, 0, 3])
def test_both_ends_and_direction(shift):
    result = measure_field(pattern(shift), 1 / 16, 0)
    assert result is not None
    assert result.shift == pytest.approx(shift / 16, abs=.005)
    assert len(result.lines) == 20


def test_reject_partial_or_unreadable_fields():
    assert measure_field(pattern(rows=19), 1 / 16, 0) is None
    assert measure_field(np.full((300, 500), 220), 1 / 16, 0) is None
    assert measure_field(pattern(), 0, 0) is None
    a = pattern()
    a[:, 400:] = 220
    assert measure_field(a, 1 / 16, 0) is None


@pytest.fixture
def review():
    app = QApplication.instance() or QApplication([])
    win = QWidget()
    win.doc = SimpleNamespace(width=400, height=400)
    win.device = DeviceProfile(name="example", max_speed_x=10000)
    win.camera_panel = None
    win.drv_now = win.driver = lambda: None
    win.save_device_profile = Mock()
    win.home_ok = lambda: False
    win.head_position = lambda: None
    dlg = ScanReview(win, win)
    try:
        yield dlg
    finally:
        dlg.close()
        win.deleteLater()
        app.processEvents()


def test_no_connection_or_job_cannot_start_motion(review):
    assert isinstance(review.b_burn, FreshButton)
    assert isinstance(review.b_measure, FreshButton)
    with patch.object(review.pad, "go_to") as move, patch.object(review.win, "run_test_doc", create=True) as start:
        review.measure()
        review.burn()
        move.assert_not_called()
        start.assert_not_called()


def test_stop_invalidates_measurement_before_capture(review):
    review.pending = (0, (1, 2), 0)
    review.ground = ("old",)
    with patch.object(review, "_capture") as capture:
        review.pad.halted.emit()
        review.poll()
        assert review.pending is None and review.ground is None
        capture.assert_not_called()


def test_review_changes_only_on_apply(review):
    review.record(0, pattern(), measure_field(pattern(), 1/16, 0))
    assert review.view.img is not None
    assert review.edits[0].value() == pytest.approx(.188, abs=.001)
    review.edits[0].setValue(.125)
    review.record(1, pattern(), None)
    assert review.edits[1].value() == review.EMPTY
    assert review.win.device.scan_offsets == []
    review.apply()
    review.win.save_device_profile.assert_not_called()
    review.confirm.setChecked(True)
    review.apply()
    assert review.win.device.scan_offsets == [[2000., -.125, 0.]]
    assert review.win.device.scan_offset_enabled
    review.win.save_device_profile.assert_called_once()


def test_only_calibration_job_ignores_saved_correction(review):
    from axolbeam.gui.laser_ops import LaserOpsMixin
    from axolbeam.core.setup_wizard import scan_offset_test
    host = Mock(rotary=None)
    host.canvas.selected_shapes.return_value = []
    host.device = review.device
    host.device.scan_offset_enabled = True
    host.device.scan_offsets = [[1000., .1, 0.]]
    host._doc_override = scan_offset_test([1000])
    host._doc_override.placed = True
    opts = LaserOpsMixin._options(host)
    assert not opts.device.scan_offset_enabled
    assert opts.start_from == "absolute"
    host._doc_override = None
    assert LaserOpsMixin._options(host).device is review.device
    assert review.device.scan_offset_enabled


def test_reject_unreachable_camera_targets(review):
    with patch.object(review, "cam") as camera:
        camera.return_value.head.return_value.offset = (50, 0)
        assert review._refuse((20, 20, 60, 90), (40, 55))
        assert not review._refuse((20, 20, 60, 90), (140, 155))

def test_retry_selected_speed_preserves_other_fields_and_checks_placement(review):
    from axolbeam.gui import scan_review
    review.speeds = [2000., 4000.]
    review._show_speeds()
    review.edits[0].setValue(.125)
    review.edits[1].setValue(.25)
    review.select(1)
    review.power.setValue(28)
    d = SimpleNamespace(connected=True, busy=False, _settings_seen={110: 10000})
    sent = []
    def place(win, doc, over, refuse):
        assert doc.scan_speeds == [4000.]
        assert doc.layers[doc.shapes[0].layer].max_power == 28
        for shape in doc.shapes:
            shape.translate(80, 60)
        doc.placed = True
        return Mock(exec=Mock(return_value=True))
    def run(doc, action, title):
        sent.append(action)
        d._job = SimpleNamespace(finished=True)
    with patch.object(review.win, "drv_now", return_value=d), \
            patch.object(review.win, "run_test_doc", run, create=True), \
            patch.object(review.pad, "still", return_value=True), \
            patch.object(scan_review, "leaves_height", return_value=False), \
            patch.object(scan_review, "PatternPlaceDialog", place):
        review.burn(single=True)
        assert sent == ["start"]
        assert review.values() == [(2000., .125), (4000., .25)]
        review.job.poll()
        assert review.values() == [(2000., .125)]
        assert review.targets == {1: (110., 85.)}
        assert review._refuse((20, 20, 60, 30), (120, 85), 1)
        assert not review._refuse((20, 20, 60, 30), (180, 85), 1)


def test_failed_repeat_keeps_saved_and_edited_values(review):
    review.edits[0].setValue(.22)
    review.win.device.scan_offsets = [[1000., .15, 0.]]
    review._ended(False)
    assert review.values() == [(2000., .22)]
    assert review.win.device.scan_offsets == [[1000., .15, 0.]]
    assert not review.targets
    assert not review.confirm.isChecked()


def test_measurement_displays_fresh_preview_then_freezes_the_measured_photo(review):
    from axolbeam.camera.calib import HeadCalibration
    from axolbeam.gui import camera_panel
    from axolbeam.gui.scan_review import burn_place
    cal = HeadCalibration(mm_per_px=.0625, offset=(1., 2.), image_size=(500, 300))
    cam = SimpleNamespace(source="mock", settings={}, lens=None, orient=lambda: {}, head=lambda: cal)
    driver = SimpleNamespace(connected=True, busy=False,
                             query_status=lambda: SimpleNamespace(state="Idle", mpos=(29, 23, 0)))
    stream = Mock(count=5, frame=np.zeros((20, 32, 3), dtype=np.uint8))
    stream.start.return_value = stream
    review.win.camera_panel = SimpleNamespace(head_cam=lambda: cam)
    review.win._to_machine = lambda xy: xy
    review.targets = {0: (30, 25)}
    review.camera_key = review._identity()
    review.ground = burn_place.ground(review.win, driver)
    with patch.object(review.win, "drv_now", return_value=driver), \
            patch.object(review.pad, "still", return_value=True), \
            patch.object(review.pad, "position", return_value=(29, 23)), \
            patch("axolbeam.camera.live.feed", return_value=stream), \
            patch("axolbeam.gui.scan_review.beside", side_effect=lambda d, fn: fn()), \
            patch("axolbeam.gui.head_board_ui.SETTLE_S", 0), \
            patch.object(camera_panel, "frame_from_feed", return_value=pattern()):
        review.measure()
        review._preview()
        assert review.view.img is None
        stream.count += 1
        review._preview()
        assert review.view.img.width() == 32
        review.poll()
        stream.release.assert_called_once()
        assert review.view.img.width() == 500
        assert review.values() == [(2000., .188)]
        assert review.pending is None
        review._preview()
        assert review.view.img.width() == 500
