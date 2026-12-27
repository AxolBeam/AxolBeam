"""Source preview smoke test, isolated by conftest."""
from PySide6.QtWidgets import QApplication
from axolbeam.gui.main_window import MainWindow
from axolbeam.gui import theme


def test_empty_window_and_help(monkeypatch):
    monkeypatch.setenv("AXOLBEAM_NO_PROMPTS", "1")
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    window = MainWindow()
    try:
        window.show()
        app.processEvents()
        assert window.isVisible()
        assert window.driver() is None
        for lang in ("de", "en"):
            window.set_language(lang, persist=False)
            assert "MPL 2.0" in window.updates_info()
            from axolbeam.gui import ui14
            from PySide6.QtWidgets import QTabWidget
            from unittest.mock import patch
            with patch.object(ui14, "COMMUNITY_URL", "https://github.com/example/example"):
                public = window.updates_info()
                for suffix in ("issues", "releases", "blob/HEAD/LICENSE"):
                    assert ui14.COMMUNITY_URL + "/" + suffix in public
            with patch.object(ui14, "COMMUNITY_URL", "https://github.com/example/example"), \
                    patch.object(ui14, "_no_prompts", return_value=False), \
                    patch("axolbeam.gui.stop_bar.show_beside") as show:
                window.updates_info()
                dialog = show.call_args.args[1]
                from PySide6.QtWidgets import QLabel
                links = next(label for label in dialog.findChildren(QLabel) if label.openExternalLinks())
                for suffix in ("issues", "releases", "blob/HEAD/LICENSE", "blob/HEAD/SECURITY.md"):
                    assert f'href="{ui14.COMMUNITY_URL}/{suffix}"' in links.text()
                tabs = dialog.findChild(QTabWidget)
                assert "Mozilla Public License Version 2.0" in tabs.widget(0).toPlainText()
                assert "pypdf" in tabs.widget(1).toPlainText()
                assert "axolotl" in tabs.widget(2).toPlainText().casefold()
                dialog.close()
            assert window.quick_help()[1]
    finally:
        window.close()
        app.processEvents()
