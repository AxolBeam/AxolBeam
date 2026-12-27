"""The text catalogues (laserwerk/lang/*.json): complete, same placeholders, switchable."""
import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from laserwerk.gui import texts  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Texts(unittest.TestCase):
    def test_catalogues_are_consistent(self):
        self.assertIn("en", texts.languages())
        self.assertEqual(texts.check(), [])

    def test_every_key_used_in_the_code_exists(self):
        ref = texts.catalogue(texts.REFERENCE)
        used = set()
        pat = re.compile(r"""\b(?:t|bind)\(\s*(?:[\w.]+\s*,\s*)?["']([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)["']""")
        for base, _dirs, files in os.walk(os.path.join(ROOT, "laserwerk")):
            for f in files:
                if f.endswith(".py") and f != "texts.py":
                    with open(os.path.join(base, f), encoding="utf-8") as fh:
                        src = fh.read()
                    if "texts import" in src or "texts." in src:
                        used |= set(pat.findall(src))
        self.assertEqual(sorted(k for k in used if k not in ref), [])

    def test_text_placeholders_plural_and_fallback(self):
        self.assertEqual(texts.t("status.new_shapes_layer", "de", name="T1"), "Neue Formen kommen auf Ebene T1")
        self.assertEqual(texts.t("status.new_shapes_layer", "en", name="C03"), "New shapes go onto layer C03")
        self.assertIn("1 gesperrte Form bleibt", texts.t("status.locked_stay", "de", n=1))
        self.assertIn("3 locked shapes stay", texts.t("status.locked_stay", "en", n=3))
        self.assertEqual(texts.t("layers.empty", "xx"), texts.t("layers.empty", "de"))      # unknown language: German

    def test_numbers_and_durations_read_like_a_sentence(self):
        from laserwerk.gui import i18n_de
        before = i18n_de.LANGUAGE
        try:
            i18n_de.LANGUAGE = "de"
            self.assertEqual([texts.num(v) for v in (0.5, 3.0, 1200, 0.004, -0.0001)], ["0,5", "3", "1200", "0,004", "0"])
            self.assertEqual([texts.duration(s) for s in (0, 59, 61, 170, 7500)],
                             ["geschätzt unter 1 Minute", "geschätzt unter 1 Minute", "etwa 1 Minute", "etwa 3 Minuten", "etwa 2 Std. 5 Min."])
            i18n_de.LANGUAGE = "en"
            self.assertEqual((texts.num(0.5), texts.duration(6)), ("0.5", "estimated under 1 minute"))
        finally:
            i18n_de.LANGUAGE = before

    def test_show_does_not_restore_cached_german_label(self):
        from PySide6.QtWidgets import QApplication, QPushButton, QWidget
        from laserwerk.gui import i18n_de
        app = QApplication.instance() or QApplication([])
        root = QWidget()
        button = QPushButton(root)
        button.setProperty("en_text", "Zu Position …")
        before = i18n_de.LANGUAGE
        try:
            i18n_de.LANGUAGE = "en"
            texts.bind(button, "move.goto")
            texts.bind(button, "move.goto.tip", "toolTip")
            i18n_de.translate_widgets(root, "en")
            self.assertEqual(button.text(), texts.t("move.goto", "en"))
        finally:
            i18n_de.LANGUAGE = before
            root.deleteLater()

    def test_bound_widgets_follow_the_language(self):
        from PySide6.QtWidgets import QApplication, QLabel
        from laserwerk.gui import i18n_de
        app = QApplication.instance() or QApplication([])  # noqa: F841
        before = i18n_de.LANGUAGE
        try:
            i18n_de.LANGUAGE = "de"
            lab = texts.bind(QLabel(), "layers.empty")
            self.assertEqual(lab.text(), "Noch keine Ebenen. Zeichne eine Form.")
            i18n_de.LANGUAGE = "en"
            texts.retranslate()
            self.assertEqual(lab.text(), "No layers yet. Draw a shape.")
            self.assertEqual(lab.property("tx_key"), "layers.empty")
        finally:
            i18n_de.LANGUAGE = before
            texts.retranslate()


if __name__ == "__main__":
    unittest.main()
