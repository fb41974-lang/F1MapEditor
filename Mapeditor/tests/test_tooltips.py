"""I8-17 (Issue #8): jedes Bedienelement im Hauptfenster und im Baudialog hat einen Tooltip."""
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QSlider, QToolButton, QWidget

from mapeditor.build import BuildDialog
from mapeditor.project import Project
from mapeditor.window import MainWindow

from conftest import EXAMPLES

TYPEN = (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QSlider)


def ohne_tooltip(fenster):
    fehlt = []
    for x in fenster.findChildren(QWidget):
        if not isinstance(x, TYPEN) or x.toolTip().strip() or x.objectName().startswith("qt_"):
            continue
        if isinstance(x, QToolButton) and not x.text():     # interne Pfeil- und Scrollknöpfe von Qt
            continue
        text = x.currentText() if isinstance(x, QComboBox) else getattr(x, "text", lambda: "")()
        fehlt.append("%s %r" % (type(x).__name__, text))
    return fehlt


def test_alle_bedienelemente_haben_tooltips(app):
    w = MainWindow(Project.open(EXAMPLES / "teststrecke.json"), auto_preview=False)
    try:
        dialog = BuildDialog(w)
        assert ohne_tooltip(w) == []
        assert ohne_tooltip(dialog) == []
        dialog.close()
    finally:
        w.document.undo.setClean()
        w.close()


def test_jedes_eigenschaftsfeld_hat_erklaertext():
    """I8-17 (30.11.2026): jede Zeile der Eigenschaftstabelle erklärt sich; mehrdeutige Felder je Kategorie."""
    from mapeditor import window
    assert [k for k in window.LABELS if not window.field_tip(k)] == []
    assert window.field_tip("breite", "boxengasse") != window.field_tip("breite", "randstein")
    assert window.field_tip("anzahl", "sektoren") != window.field_tip("anzahl", "drs")
    assert window.field_tip("breite", "unbekannt") == window.FIELD_TIPS["breite"]
