import threading
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from axolbeam.gui.pi_setup_ui import PiSetupWizard
from axolbeam.gui.texts import t
from axolbeam.pi.client import PiError
from axolbeam.pi_setup.provision import watch_controller


class ControllerStatus(unittest.TestCase):
    def observe(self, packets, simulated=False, failure=None):
        stop = threading.Event()
        client = Mock()
        client.closed = threading.Event()
        client.login.return_value = {"laser_ok": True, "simulated": simulated}
        client.login.side_effect = failure
        client.events = packets.copy()

        def receive(pred, timeout):
            if not client.events:
                stop.set()
                return None
            return next(e for e in client.events if pred(e))

        client.wait_event.side_effect = receive
        states = []

        def report(state):
            states.append(state)
            if state == "offline":
                stop.set()

        with patch("axolbeam.remote.pairing.get", return_value={"fingerprint": "stub", "client_id": "", "token": ""}), \
                patch("axolbeam.pi.client.PiClient", return_value=client) as factory:
            watch_controller("example.local", stop, report)
        self.assertFalse(factory.call_args.kwargs["keepalive"])
        client.request.assert_not_called()
        client.close.assert_called_once()
        return states

    def test_hotplug_and_loss_use_live_status_only(self):
        def event(ok, age=0):
            return dict(type="status", laser_ok=ok, _t=time.monotonic() - age)
        packets = [event(True, 10), event(True), event(True), event(False), event(True)]
        self.assertEqual(self.observe(packets), ["waiting", "online", "waiting", "online"])

    def test_welcome_alone_cannot_confirm(self):
        self.assertNotIn("online", self.observe([]))

    def test_reject_simulated_and_unknown_service(self):
        for sim in (True, None):
            self.assertEqual(self.observe([], simulated=sim), ["unverified"])

    def test_login_failure(self):
        self.assertEqual(self.observe([], failure=PiError("denied")), ["offline"])


class StatusPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_no_second_laser_check_or_repeated_camera_confirmation(self):
        w = PiSetupWizard()
        self.addCleanup(w.deleteLater)
        with patch("axolbeam.gui.pi_setup_ui.threading.Thread") as task:
            w._on_provisioned(dict(host="example.local", ip=""), None)
            task.return_value.start.assert_called_once()
        self.assertTrue(w.b_check.isHidden())
        self.assertFalse(w._checked)
        stop = w._watch_stop
        for state in ("online", "waiting", "online"):
            w._on_laser((stop, state), None)
            self.assertEqual(w._checked, state == "online")
            self.assertTrue(w.b_check.isHidden())
            self.assertEqual(w.laser_note.text(), t("pi.controller.lost" if state == "waiting" else "pi.controller.online"))
        w.reject()
        self.assertTrue(stop.is_set())
        w._on_laser((stop, "offline"), None)
        self.assertTrue(w._checked)
