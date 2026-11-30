"""Eigenschaftsseite „Corners (each)“ (kurven.einzeln, 30.11.2026): eine Zeile je Kurve wie im Spiel nummeriert."""

from PySide6.QtTest import QTest

from mapeditor.project import Project
from mapeditor.ux import choice_text
from mapeditor.window import MainWindow

from conftest import EXAMPLES
from test_fahrlinie import example_analysis  # noqa: F401  (Fixture)
from test_journeys import edit_field


def _fenster(app, example_preview, example_analysis):
    project = Project.open(EXAMPLES / "teststrecke.json")
    project.manifest["versatz"] = [-591, 0, -473]
    w = MainWindow(project, auto_preview=False)
    w.resize(1500, 950)
    w.show()
    QTest.qWaitForWindowExposed(w)
    w.activateWindow()
    w.install_preview(example_preview)
    w.store_analysis(w.current_key(), example_analysis)
    w.category.setCurrentIndex(w.category.findData("kurven_einzeln"))
    w._refresh_properties()
    return w


def test_liste_und_eintrag_je_kurve(app, example_preview, example_analysis):
    w = _fenster(app, example_preview, example_analysis)
    try:
        spiel = sorted({k["spiel"] for k in example_analysis["analysis"]["kurven"]})
        assert w.section_choice.isVisible() and w.section_choice.count() == len(spiel)
        assert w.section_choice.itemText(0).startswith("T%d" % spiel[0])
        assert [e[0] for e in w.properties.entries] == ["name", "randstein", "kiesbett", "bremsmarker", "ki_faktor",
                                                        "poller", "poller_seite"]
        w.section_choice.setCurrentIndex(1)
        w._refresh_properties()
        edit_field(w, "randstein", choice_text("aus"))
        einzeln = w.document.project.raw["kurven"]["einzeln"]
        g = w.corner_groups[1]
        assert len(einzeln) == 1 and einzeln[0]["randstein"] == "aus"
        assert (einzeln[0]["von_m"], einzeln[0]["bis_m"]) == (round(g["von_m"], 1), round(g["bis_m"], 1))
        w._refresh_properties()            # im Editor nach der automatischen Vorschau, hier ist sie abgeschaltet
        assert w.section_choice.itemText(1).endswith("●")
        edit_field(w, "ki_faktor", "1,2" if choice_text("aus") == "aus" else "1.2")
        assert w.document.project.raw["kurven"]["einzeln"][0]["ki_faktor"] == 1.2
        # zurück auf Automatik: Eintrag verschwindet ganz
        edit_field(w, "poller", "3")                         # Eckpoller (I8-12): ganze Zahl
        assert w.document.project.raw["kurven"]["einzeln"][0]["poller"] == 3
        w.document.edit("Kurve", lambda raw, meta: w._apply_corner_changes(raw, 1, {"poller": 0}))
        assert "poller" not in w.document.project.raw["kurven"]["einzeln"][0]
        # Feld leeren (edit_field tippt bei leerem Text nichts): wie die Tabelle mit None
        w.document.edit("Kurve", lambda raw, meta: w._apply_corner_changes(raw, 1, {"ki_faktor": None}))
        w._refresh_properties()
        edit_field(w, "randstein", choice_text("auto"))
        assert "kurven" not in w.document.project.raw or not w.document.project.raw["kurven"].get("einzeln")
        # Klick auf eine Kurvennummer der Karte wählt die Kurve auf der Seite
        w.show_turn(spiel[-1])
        assert w.section_choice.currentIndex() == len(spiel) - 1
        assert w.scope_hint.text().startswith("T%d" % spiel[-1])
    finally:
        w.document.undo.setClean()
        w.close()


def test_ohne_auswertung_hinweis(app, example_preview):
    project = Project.open(EXAMPLES / "teststrecke.json")
    w = MainWindow(project, auto_preview=False)
    try:
        w.install_preview(example_preview)
        w.category.setCurrentIndex(w.category.findData("kurven_einzeln"))
        w._refresh_properties()
        assert w.section_choice.count() == 0 and w.properties.rowCount() == 0
        assert len(w.scope_hint.text()) > 40
    finally:
        w.document.undo.setClean()
        w.close()
