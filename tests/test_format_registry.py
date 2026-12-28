"""Built-in converters only, tested with local synthetic drawings."""
import pytest
from axolbeam.core.document import Document
from axolbeam.core.formats import BY_SUFFIX, EXPORT_EXT, FileFormat, index_formats, load_any


def test_index_is_closed_and_rejects_conflicts():
    def reader(path):
        return Document()
    example = FileFormat("Example", (".example",), reader)
    assert index_formats([example])[".example"].read("sample.example").shapes == []
    with pytest.raises(TypeError):
        BY_SUFFIX[".example"] = example
    for ext in (".axb", ".lwk", ".lwpkg", ".lbrn2", ".png", ".example", "*", ".ABC"):
        with pytest.raises(ValueError):
            index_formats([example, FileFormat("Another", (ext,), reader)])
    assert load_any("sample.unknown") is None


def test_filters_follow_registered_capabilities():
    from axolbeam.gui.main_window import EXPORT_FILTER, FILE_FILTER
    for ext in BY_SUFFIX:
        assert "*" + ext in FILE_FILTER
        assert ("*" + ext in EXPORT_FILTER) == (ext in EXPORT_EXT)
    assert EXPORT_EXT == (".svg", ".dxf", ".pdf", ".ai")


def test_hpgl_and_conversions(tmp_path):
    source = tmp_path / "vector.HPG"
    source.write_text("IN;SP1;PU40,40;PD440,440;PU;", encoding="ascii")
    doc = Document.load(str(source))
    assert doc.shapes
    for ext in EXPORT_EXT:
        target = str(tmp_path / ("export" + ext.upper()))
        doc.save(target)
        assert Document.load(target).shapes, ext
    path = str(tmp_path / "drawing.lwk")
    doc.save(path)
    assert Document.load(path).shapes
