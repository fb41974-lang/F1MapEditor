"""I8-4 Stufe 1: Feld boxengasse.verlauf im Editor (JSON-Eingabe) und Diagramm „Abstand der Boxengasse“ mit der Maus."""
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from mapeditor import window
from mapeditor.boxenverlauf import PitGapView, monoton
from test_journeys import current_preview, edit_field, journey, undo  # noqa: F401  (Fixture)
from test_zonen import choose_category


def test_verlauf_wird_als_json_gelesen():
    assert window.parse_value("[[0, 0], [60, 8], [250, 35]]", None, "verlauf") == [[0, 0], [60, 8], [250, 35]]
    assert window.parse_value("", None, "verlauf") is None


def test_verlauf_ungueltig():
    with pytest.raises(ValueError):
        window.parse_value("[[0, 0], [60", None, "verlauf")


def test_verlauf_hat_bezeichnung_und_tooltip():
    assert "verlauf" in window.LABELS and "verlauf" in window.FIELD_TIPS


def test_monoton_wie_werkzeugkasten():
    xk, yk = [0, 60, 250, 450, 700], [0, 8, 35, 20, 20]
    assert monoton(250, xk, yk) == pytest.approx(35)
    assert all(abs(monoton(u, xk, yk) - 20) < 1e-9 for u in range(450, 701, 25))      # kein Überschwingen
    werte = [monoton(u, xk, yk) for u in range(60, 251, 5)]
    assert all(b >= a - 1e-9 for a, b in zip(werte, werte[1:]))


def _punkt(view, u, a):
    view.repaint()
    return view._xy(u, a).toPoint()


@pytest.fixture
def diagramm(app):
    view = PitGapView()
    view.resize(640, 240)
    view.show()
    QTest.qWaitForWindowExposed(view)
    gesendet = []
    view.profile_changed.connect(gesendet.append)
    view.set_data(None, 20.0, 800.0)
    yield view, gesendet
    view.close()


def test_diagramm_doppelklick_legt_verlauf_an(diagramm):
    view, gesendet = diagramm
    QTest.mouseDClick(view, Qt.LeftButton, pos=_punkt(view, 300, 35))
    assert len(gesendet) == 1
    punkte = gesendet[-1]
    assert punkte[0] == [0.0, 20.0] and punkte[-1] == [800.0, 20.0] and len(punkte) == 3
    assert punkte[1][0] == pytest.approx(300, abs=4) and punkte[1][1] == pytest.approx(35, abs=1)


def test_diagramm_ziehen_und_entfernen(diagramm):
    view, gesendet = diagramm
    view.set_data([[0, 0], [300, 30], [800, 20]], 20.0, 800.0)
    start = _punkt(view, 300, 30)
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    QTest.mouseMove(view, _punkt(view, 350, 40))
    QTest.mouseRelease(view, Qt.LeftButton, pos=_punkt(view, 350, 40))
    u, a = gesendet[-1][1]
    assert u == pytest.approx(350, abs=4) and a == pytest.approx(40, abs=1)
    # Umschalt: nur senkrecht
    start = _punkt(view, u, a)
    QTest.mousePress(view, Qt.LeftButton, Qt.ShiftModifier, start)
    QTest.mouseMove(view, _punkt(view, 500, 10))
    QTest.mouseRelease(view, Qt.LeftButton, Qt.ShiftModifier, _punkt(view, 500, 10))
    assert gesendet[-1][1][0] == u and gesendet[-1][1][1] == pytest.approx(10, abs=1)
    # nicht über den Nachbarn hinaus
    QTest.mousePress(view, Qt.LeftButton, pos=_punkt(view, *gesendet[-1][1]))
    QTest.mouseMove(view, _punkt(view, 790, 10))
    QTest.mouseRelease(view, Qt.LeftButton, pos=_punkt(view, 790, 10))
    assert gesendet[-1][1][0] <= 800 - 2.0
    # Entf über einem Punkt entfernt ihn, unter zwei Punkten gilt wieder der feste Abstand
    QTest.mouseMove(view, _punkt(view, *gesendet[-1][1]))
    view.setFocus()
    QTest.keyClick(view, Qt.Key_Delete)
    assert len(gesendet[-1]) == 2
    QTest.mouseMove(view, _punkt(view, *gesendet[-1][0]))
    QTest.keyClick(view, Qt.Key_Delete)
    assert gesendet[-1] is None and view.points is None


def test_diagramm_im_fenster(journey):
    w = journey()
    choose_category(w, "boxengasse")
    if not (w.document.project.raw.get("boxengasse") or {}).get("aktiv"):
        edit_field(w, "aktiv", "ja")
        current_preview(w)
    assert w.pit_gap.isVisible()
    gap = w.preview.get("pit_gap")
    assert gap and len(gap["u"]) > 10 and max(gap["gap"]) > 0             # berechneter Grünstreifen aus der Vorschau
    view = w.pit_gap
    QTest.mouseDClick(view, Qt.LeftButton, pos=_punkt(view, view.length / 2, view.fixed + 10))
    verlauf = w.document.project.raw["boxengasse"]["verlauf"]
    assert len(verlauf) == 3 and verlauf[1][1] == pytest.approx(view.fixed + 10, abs=1.5)
    current_preview(w)
    neu = w.preview["pit_gap"]
    mitte = min(range(len(neu["u"])), key=lambda i: abs(neu["u"][i] - verlauf[1][0]))
    assert neu["gap"][mitte] == pytest.approx(verlauf[1][1], abs=1.0)    # Werkzeugkasten folgt dem Verlauf
    undo(w)
    assert "verlauf" not in w.document.project.raw["boxengasse"]
    choose_category(w, "fahrbahn")
    assert not w.pit_gap.isVisible()
