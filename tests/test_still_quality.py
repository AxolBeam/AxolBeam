from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch
import cv2
import numpy as np
from laserwerk.camera import still
from laserwerk.gui import camera_panel as panel

SOURCE = "http://example.invalid:8080/stream"


def test_full_frame_is_rgb_and_only_uses_known_pi(monkeypatch):
    monkeypatch.setattr(still, "_hosts", set())
    ok, raw = cv2.imencode(".jpg", np.full((22, 38, 3), [0, 0, 240], np.uint8))
    assert ok
    with patch.object(still.urllib.request, "urlopen", return_value=BytesIO(raw.tobytes())) as get:
        assert still.full_frame(SOURCE) is None
        still.register_device(SimpleNamespace(connection="laserwerk_pi", address="lwpi://example.invalid:7420"))
        assert still.full_frame(SOURCE.replace("8080", "8081")) is None
        get.assert_not_called()
        with patch.object(panel, "feed", side_effect=AssertionError):
            result = panel.frame_from_feed(SOURCE.replace("8080", "8082"))
        assert result.shape == (22, 38, 3) and result[0, 0, 0] > 220
        assert get.call_args.args[0].endswith("/snapshot4k?cam=2")


def test_failed_still_only_accepts_new_live_frame(monkeypatch):
    monkeypatch.setattr(still, "_hosts", {"example.invalid"})
    stream = Mock(count=15)
    stream.wait_frame.return_value = (16, "new")
    with patch.object(still.urllib.request, "urlopen", return_value=BytesIO(b"bad")), patch.object(panel, "feed", return_value=stream):
        assert panel.frame_from_feed(SOURCE, 0) == "new"
        stream.wait_frame.assert_called_once_with(15, 8.0)
        stream.release.assert_called_once()


def test_save_at_sensor_size(tmp_path):
    host = Mock()
    host.runner.run.side_effect = lambda work, done: done(work(), None)
    cam = SimpleNamespace(source=SOURCE, name="Test", settings={})
    with patch.object(still, "full_frame", return_value=np.zeros((2160, 3840, 3), np.uint8)):
        panel.CameraPanel.snapshot(host, cam, str(tmp_path))
    assert cv2.imread(str(next(tmp_path.glob("*.jpg")))).shape[:2] == (2160, 3840)


def test_full_frame_confirmation_discards_a_late_result():
    from laserwerk.gui import head_spot_ui as spot
    d = Mock()
    d.cam.source = SOURCE
    d.mark = 1
    d.pad.position.return_value = (10, 30)
    d._still_request = None
    with patch.object(still, "available", return_value=True), patch.object(spot, "connection", return_value="sim"):
        spot.HeadSpotDialog.here(d)
        done = d._still_runner.run.call_args.args[1]
        d.pad.position.return_value = (11, 30)
        done(((800, 600), (1600, 1200)), None)
        d._confirm_cross.assert_not_called()
        spot.HeadSpotDialog.here(d)
        d._still_runner.run.call_args.args[1](((800, 600), (1600, 1200)), None)
        d._confirm_cross.assert_called_once_with((800, 600), (11, 30), (1600, 1200))


def test_lens_observations_stay_in_one_coordinate_system():
    from laserwerk.gui.camera_live import LensWizard
    wizard = Mock()
    wizard._rev = 2
    wizard.size = (1920, 1080)
    wizard.sets = []
    data = (np.array([[220., 440.]]), (3840, 2160), wizard.image_settings())
    LensWizard._finish_job(wizard, ("still", True, data, None, 2))
    assert np.allclose(wizard._add.call_args.args[0], [[110., 220.]])
    assert wizard._add.call_args.args[1] == (1920, 1080)
