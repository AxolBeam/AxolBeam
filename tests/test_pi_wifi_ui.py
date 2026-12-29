import unittest

from PySide6.QtWidgets import QApplication

from axolbeam.gui.pi_setup_ui import PiSetupWizard, parse_wifi_networks


class WifiPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        wizard = self.w = PiSetupWizard()
        self.addCleanup(wizard.deleteLater)
        wizard.wifi_hook = lambda: ("A", ["A"])
        wizard.check_existing = lambda: None
        wizard.ssh_public_key = lambda: "ssh-ed25519 placeholder"
        wizard.go_to("settings")

    def test_validation_updates_without_navigation(self):
        self.assertFalse(self.w.b_next.isEnabled())
        self.w.wifi_pw.setText("x" * 8)
        self.assertTrue(self.w.b_next.isEnabled())
        self.w.hostname.clear()
        self.assertFalse(self.w.b_next.isEnabled())
        self.w.hostname.setText("pi")
        self.assertTrue(self.w.b_next.isEnabled())
        self.w.wifi_pw.clear()
        self.assertFalse(self.w.b_next.isEnabled())

    def test_refresh_preserves_manual_choice_and_ethernet(self):
        for choice in ("B", ""):
            self.w.ssid.setText(choice)
            self.w._on_wifi(("A", ["A", "B", "C"], ""), None)
            self.assertEqual(self.w.ssid.text(), choice)
            self.assertEqual(self.w.ssid_pick.count(), 4)
            self.assertFalse(self.w.retry_wifi.isHidden())

    def test_names(self):
        self.assertEqual(parse_wifi_networks("SSID 1 : A\nSSID 2 : B:2\nSSID 3 : A\nSSID 4 : "), ["A", "B:2"])
