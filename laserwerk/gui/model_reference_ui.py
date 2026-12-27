"""Read-only model and material references. No path to a job or device settings."""
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHeaderView, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem

from ..core.laser_models import MODELS
from ..core.model_references import REFERENCES
from .glas_dialog import NoticeLabel
from .texts import current, num, t
from .tool_window import ToolDialog


def display(value):
    if value is None:
        return "—"
    if isinstance(value, str):
        return value.replace(".", ",") if current() == "de" else value
    return num(value, 3)


class ReferenceDialog(ToolDialog):
    WIDTH = 880

    def __init__(self, parent, key, library=False):
        super().__init__(parent, "reference")
        self.pick = QComboBox()
        self.pick.setMaxVisibleItems(12)
        self.pick.addItem(t("reference.choose"), "")
        for code in sorted(REFERENCES, key=lambda k: MODELS[k].name.casefold()):
            if not library or REFERENCES[code].get("materials"):
                self.pick.addItem(REFERENCES[code]["name"], code)
        self.body.addWidget(self.pick)
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.body.addWidget(self.description)
        self.notice = NoticeLabel(kind="attention")
        self.body.addWidget(self.notice)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("reference.filter"))
        self.body.addWidget(self.search)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(False)
        self.table.setHeaderLabels([t("reference.col." + col) for col in
                                    ("stock", "mm", "mode", "power", "speed", "passes", "more")])
        self.table.setMinimumHeight(232)
        header = self.table.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        self.body.addWidget(self.table)
        self.sources = QLabel()
        self.sources.setTextFormat(Qt.RichText)
        self.sources.setWordWrap(True)
        self.sources.setOpenExternalLinks(True)
        self.body.addWidget(self.sources)
        self.footer(close="reference.close")
        self.pick.setCurrentIndex(max(0, self.pick.findData(key)))
        self.pick.currentIndexChanged.connect(self._show_model)
        self.search.textChanged.connect(self._filter)
        self._show_model()

    def _show_model(self):
        key = self.pick.currentData()
        entry = REFERENCES.get(key, {})
        lines = []
        if key and MODELS[key].area:
            lines.append(t("setup.model.area", area=MODELS[key].area))
        if entry.get("distance"):
            lines.append(t("reference.distance", mm=num(entry["distance"]), datum=t("reference." + entry["datum"])))
        if entry.get("note"):
            lines.append(t("reference.note." + entry["note"]))
        self.description.setText("\n".join(lines))
        self.description.setVisible(bool(lines))
        rows = entry.get("materials", ())
        self.notice.setText(t("reference.notice" if rows else "reference.none" if key else "reference.pick"))
        self.table.clear()
        self.search.clear()
        self.search.setVisible(bool(rows))
        self.table.setVisible(bool(rows))
        lang = "de" if current() == "de" else "en"
        for row in rows:
            extra = []
            if row.get("air"):
                extra.append(t("reference.air"))
            if row.get("ppi"):
                extra.append(t("reference.ppi", value=row["ppi"]))
            if "original_z" in row:
                extra.append(t("reference.z", mm=display(row["original_z"])))
            if row.get("step"):
                extra.append(t("reference.step", mm=display(row["step"])))
            item = QTreeWidgetItem([row[lang], display(row["mm"]), t("reference." + row["mode"]),
                                    display(row["power"]) + " %", display(row["speed"]) + " " + row["unit"],
                                    display(row["passes"]), " · ".join(extra) or "—"])
            item.setToolTip(0, row["id"] + " · " + entry["references"][row["ref"]])
            self.table.addTopLevelItem(item)
        self.table.setColumnHidden(6, not any("air" in r or "ppi" in r or "step" in r or "original_z" in r for r in rows))
        links = []
        def link(url, label):
            if url and url.startswith("https://"):
                links.append(f'<a href="{escape(url)}" style="color:#67d8ff">{escape(label)}</a>')
        link(entry.get("source"), t("reference.model"))
        link(entry.get("other"), t("reference.also"))
        if entry.get("distance_source") != entry.get("source"):
            link(entry.get("distance_source"), t("reference.focus"))
        for number, url in entry.get("references", {}).items():
            link(url, t("reference.recipe", number=number))
        self.sources.setText(" &nbsp; · &nbsp; ".join(links))
        if self.isVisible():
            self.fit()

    def _filter(self, value):
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            item.setHidden(value.strip().casefold() not in item.text(0).casefold())
