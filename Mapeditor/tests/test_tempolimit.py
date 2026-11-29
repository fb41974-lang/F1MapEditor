"""Beginn des Tempolimits der Boxengasse frei (boxengasse.limiter_start_m, 29.11.2026): Feld und Kartenpunkt."""
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from mapeditor import window
from test_journeys import current_preview, edit_field, journey, undo  # noqa: F401  (Fixture)
from test_zonen import choose_category


def test_feld_hat_bezeichnung_und_tooltip():
    assert "limiter_start_m" in window.LABELS and "limiter_start_m" in window.FIELD_TIPS


def test_feld_und_kartenpunkt(journey):
    w = journey()
    choose_category(w, "boxengasse")
    if not (w.document.project.raw.get("boxengasse") or {}).get("aktiv"):
        edit_field(w, "aktiv", "ja")
        current_preview(w)
    assert any(e[0] == "limiter_start_m" for e in w.properties.entries)
    edit_field(w, "limiter_start_m", "150")
    assert w.document.project.raw["boxengasse"]["limiter_start_m"] == 150
    current_preview(w)
    zone = next(z for z in w.map.zones if z["art"] == "box")
    L = w.preview["length"]
    assert (zone["i"] - zone["a"]) % L == pytest.approx(150, abs=0.5)
    griffe = dict(w.map.zone_handles())
    assert "limiter_start_m" in griffe
    # Punkt mit der Maus 60 m weiter ziehen
    start = griffe["limiter_start_m"].toPoint()
    ziel_s = (zone["i"] + 60) % L
    i = w.map.station_at(ziel_s)
    p = w.preview["pos"][i]
    to_view = w.map._to_view()
    ziel = QPointF(*to_view(p[0], p[2])).toPoint()
    QTest.mousePress(w.map.viewport(), Qt.LeftButton, pos=start)
    QTest.mouseMove(w.map.viewport(), (start + ziel) / 2)
    QTest.mouseMove(w.map.viewport(), ziel)
    QTest.mouseRelease(w.map.viewport(), Qt.LeftButton, pos=ziel)
    QTest.qWait(30)
    wert = w.document.project.raw["boxengasse"]["limiter_start_m"]
    assert wert == pytest.approx(210, abs=8)
    undo(w)
    assert w.document.project.raw["boxengasse"]["limiter_start_m"] == 150


def test_spielraum_der_limitlinien(journey):
    """Spielraum auf der orangen Gassenlinie wie im Bau (querprofil): Beginn vom Anfang der weißen Einfahrtslinie bis
    10 m vor der ersten Garage, Ende von 10 m hinter der letzten Garage bis zum Ende der Gasse."""
    w = journey()
    choose_category(w, "boxengasse")
    if not (w.document.project.raw.get("boxengasse") or {}).get("aktiv"):
        edit_field(w, "aktiv", "ja")
        current_preview(w)
    zone = next(z for z in w.map.zones if z["art"] == "box")
    gap = w.preview["pit_gap"]
    L = w.preview["length"]
    rel = lambda s: ((s - gap["origin_s"]) + L / 2) % L - L / 2
    s0, s1 = zone["lim_bereiche"]["limiter_start_m"]
    e0, e1 = zone["lim_bereiche"]["limiter_release_m"]
    assert [rel(s0), rel(s1)] == pytest.approx(gap["limit_start_bereich"], abs=0.01)
    assert [rel(e0), rel(e1)] == pytest.approx(gap["limit_ende_bereich"], abs=0.01)
    assert rel(s1) < rel(e0)                               # Beginn vor den Boxen, Ende dahinter
    assert gap["limit_ende_bereich"][0] - gap["limit_start_bereich"][1] > 100      # Boxenanlage dazwischen
    w.map.viewport().repaint()
    assert set(w.map.limit_ranges_drawn) == {"limiter_start_m", "limiter_release_m"}
