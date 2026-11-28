"""Fahrlinienlauf: Auswertung (Ideallinie, Kurven, Bremszonen, Tafeln, Box, Sektoren), Karte, Geschwindigkeit,
Auswertungsreiter, Zwischenspeicher und ziehbare Boxengasse."""

import math
import sys

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtTest import QTest

from mapeditor.adapter import analysis_summary, calculate_analysis, game_numbers
from mapeditor.project import Project
from mapeditor.window import MainWindow, lap_text
from conftest import EXAMPLES, ROOT, doc_screenshot


@pytest.fixture(scope="session")
def example_analysis():
    project = Project.open(EXAMPLES / "teststrecke.json")
    return calculate_analysis({"raw": project.raw, "basis": str(project.basis), "shift": [-591, 0, -473]})


def test_game_numbers_merge_shortest_straight_like_the_build():
    # 17 Kurven, Gerade zwischen 3/4 am kürzesten, danach 9/10 → 15 Spielkurven
    kurven, i = [], 0
    for k in range(17):
        gap = 5 if k in (3, 9) else 100
        kurven.append({"i_anfang": i, "i_ende": i + 20})
        i += 20 + gap
    numbers = game_numbers(kurven, i + 50)
    assert max(numbers) == 15
    assert numbers[3] == numbers[4] and numbers[9] == numbers[10]
    assert numbers == sorted(numbers)
    assert game_numbers(kurven[:15], 5000) == list(range(1, 16))


def test_pit_lane_exit_blends_to_track_before_spline_end():
    sys.path.insert(0, str(ROOT / "ego-werkzeuge"))
    from strecke.logik import _box_ausfahrt_blenden, _box_einfahrt_blenden

    assert _box_einfahrt_blenden(-120.0, -120.0, 120.0) == pytest.approx(0.0)
    assert _box_einfahrt_blenden(-60.0, -120.0, 120.0) == pytest.approx(0.5)
    assert _box_einfahrt_blenden(0.0, -120.0, 120.0) == pytest.approx(1.0)
    assert _box_ausfahrt_blenden(1000.0, 1000.0, 120.0) == pytest.approx(1.0)
    assert _box_ausfahrt_blenden(1060.0, 1000.0, 120.0) == pytest.approx(0.5)
    assert _box_ausfahrt_blenden(1120.0, 1000.0, 120.0) == pytest.approx(0.0)
    assert _box_ausfahrt_blenden(1150.0, 1000.0, 120.0) == pytest.approx(0.0)


def test_ai_pit_line_is_centered_at_entry_and_exit_only():
    sys.path.insert(0, str(ROOT / "ego-werkzeuge"))
    from strecke import definition, erzeugung

    n = 150
    raw = {
        "name": "Pit-lane centering",
        "mittellinie": {"art": "kontrollpunkte", "punkte": [
            {"x": round(700 * math.cos(k / n * math.tau), 3),
             "z": round(700 * math.sin(k / n * math.tau), 3), "y": 0.0}
            for k in range(n)
        ]},
        "boxengasse": {"aktiv": True, "seite": "rechts", "einfahrt_vor_start_m": 400.0,
                       "ausfahrt_nach_start_m": 400.0, "anlauf_m": 120.0},
    }
    defn = definition.aus_dict(raw)
    assert defn.param["boxengasse"]["ausfahrt_spur_m"] == 250.0
    erg = erzeugung.berechnen(defn)
    box = erg["logik"]["boxengasse"]
    zones = erg["logik"]["spielformate"]["TM"]["markup"]
    limiter = next(z for z in zones if z["Type"] == "pit_lim_on")
    exit_zone = next(z for z in zones if z["Type"] == "pitlane_exit_zone")
    assert limiter["End"] == pytest.approx(exit_zone["Start"])
    assert exit_zone["Start"] == pytest.approx(box["tempolimit_ende_pit_progress"])
    assert limiter["End"] == pytest.approx(box["tempolimit_ende_pit_progress"])
    marks = box["markierungen"]
    u_exit = erg["querprofil"].box["laenge_entlang_strecke"]
    assert 0.0 in marks["entry"]["u"]
    assert u_exit in marks["exit"]["u"]
    assert all(math.isfinite(d) for side in marks.values() for d in side["d"])
    assert len(box["pit_exit_position"]) == 3
    ai = erg["logik"]["spielformate"]["AISplineData"]
    pit_gates = sorted(
        (g for g in ai["gates"] if g["name"].startswith("ai_gate_track_pit_")),
        key=lambda g: int(g["id"]),
    )
    assert min(math.dist(g["position"], box["position"][-1]) for g in pit_gates) < 5.0
    all_gates = {int(g["id"]): g for g in ai["gates"]}
    links = {int(link["id"]): link for link in ai["links"]}
    pit_route = next(route for route in ai["routes"] if route["type"] == "pit")
    entry_gate = all_gates[links[int(pit_route["from_link"])]["from_gate"]]
    exit_gate = all_gates[links[int(pit_route["to_link"])]["to_gate"]]
    assert box["pit_exit_position"] == exit_gate["position"]
    assert math.dist(pit_gates[-1]["position"], exit_gate["position"]) < 20.0
    ai_route = analysis_summary(erg)["boxengasse"]
    assert (ai_route["x"][0], ai_route["z"][0]) == (
        round(entry_gate["position"][0], 2), round(entry_gate["position"][2], 2))
    assert (ai_route["x"][-1], ai_route["z"][-1]) == (
        round(exit_gate["position"][0], 2), round(exit_gate["position"][2], 2))
    assert ai_route["laenge_m"] > (
        raw["boxengasse"]["einfahrt_vor_start_m"] + raw["boxengasse"]["ausfahrt_nach_start_m"])
    progress = box["progress"]
    positions = box["position"]
    centers = box["mitte_position"]

    for key in ("einfahrt_pit_progress", "ausfahrt_pit_progress"):
        i = min(range(len(progress)), key=lambda j: abs(progress[j] - box[key]))
        assert math.dist((positions[i][0], positions[i][2]), (centers[i][0], centers[i][2])) < 1e-6
    assert max(math.dist((p[0], p[2]), (c[0], c[2]))
               for p, c in zip(positions, centers)) > 2.5
    logik = erg["logik"]
    line = logik["ideallinie"]

    def nearest_progress(values, target):
        return min(range(len(values)), key=lambda i: abs((values[i] - target + 0.5) % 1.0 - 0.5))

    aus = box["ausfahrt_main_progress"]
    nach_ausfahrt = (aus + 120.0 / logik["laenge_m"]) % 1.0
    pit_aus = nearest_progress(box["main_progress"], aus)
    pit_nach = nearest_progress(box["main_progress"], nach_ausfahrt)
    line_aus = nearest_progress(line["progress"], aus)
    line_nach = nearest_progress(line["progress"], nach_ausfahrt)
    abstand_aus = math.dist(box["position"][pit_aus], line["position"][line_aus])
    abstand_nach = math.dist(box["position"][pit_nach], line["position"][line_nach])
    assert abstand_aus > abstand_nach + 1.0
    assert abstand_nach < 1.0


@pytest.mark.parametrize("side", ["links", "rechts"])
def test_pit_white_boundary_tracks_pit_road_edge(side):
    sys.path.insert(0, str(ROOT / "ego-werkzeuge"))
    from strecke import definition, erzeugung

    n = 150
    raw = {
        "name": "Pit boundary geometry",
        "mittellinie": {"art": "kontrollpunkte", "punkte": [
            {"x": round(700 * math.cos(k / n * math.tau), 3),
             "z": round(700 * math.sin(k / n * math.tau), 3), "y": 0.0}
            for k in range(n)
        ]},
        "boxengasse": {"aktiv": True, "seite": side, "einfahrt_vor_start_m": 400.0,
                       "ausfahrt_nach_start_m": 400.0, "anlauf_m": 120.0, "ausfahrt_spur_m": 250.0},
    }
    erg = erzeugung.berechnen(definition.aus_dict(raw))
    box = erg["logik"]["boxengasse"]
    qp, ml = erg["querprofil"], erg["mittellinie"]
    entry_marks = box["markierungen"]["entry"]["u"]
    assert entry_marks[0] == pytest.approx(120.0 - box["pit_entry_boundary_m"])
    assert entry_marks[-1] == pytest.approx(120.0)
    u_exit = qp.box["laenge_entlang_strecke"]
    marks = box["markierungen"]["exit"]
    j = marks["u"].index(u_exit)
    st = ml.stationen([qp.box["s_einfahrt"] + u_exit])
    sign = 1.0 if side == "links" else -1.0
    width = st.wl[0] if sign > 0 else st.wr[0]
    expected_boundary_d = sign * (width + box["breite"] / 2 - box["breite"] / 4)
    assert marks["d"][j] == pytest.approx(expected_boundary_d)
    entry_marks = box["markierungen"]["entry"]
    entry_join = entry_marks["u"].index(120.0)
    entry_st = ml.stationen([qp.box["s_einfahrt"] + 120.0])
    entry_width = entry_st.wl[0] if sign > 0 else entry_st.wr[0]
    expected_entry_d = sign * (entry_width + box["breite"] / 2 - box["breite"] / 4)
    assert entry_marks["d"][entry_join] == pytest.approx(expected_entry_d, abs=1e-3)
    assert marks["u"][-1] > u_exit
    pit = erg["logik"]["boxengasse"]
    assert math.dist(pit["pit_exit_boundary_position"][0][::2], pit["pit_exit_position"][::2]) < 0.25


def test_analysis_summary_contents(example_analysis):
    a = example_analysis["analysis"]
    assert "generator" in example_analysis["report"]["stufen"]
    assert 40 < a["rundenzeit_s"] < 200 and a["v_max_kmh"] > a["v_min_kmh"] > 0
    line = a["linie"]
    assert len(line["x"]) == len(line["z"]) == len(line["s"]) == len(line["v"]) == len(line["zustand"]) > 100
    assert set(line["zustand"]) <= {"b", "r", "g"} and "b" in line["zustand"]
    assert a["kurven"] and all(k["spiel"] >= 1 for k in a["kurven"])
    assert a["bremszonen"] and all(z["v_start"] > z["v_ende"] for z in a["bremszonen"])
    assert all(t["meter"] in (50, 100, 150, 200, 250) for t in a["tafeln"])
    assert [s["nummer"] for s in a["sektoren"]] == [1, 2, 3]
    assert len(a["startplaetze"]) == 22
    assert lap_text(104.74) == "1:44,7"


def test_window_shows_analysis_layers_speed_and_table(app, example_preview, example_analysis):
    project = Project.open(EXAMPLES / "teststrecke.json")
    project.manifest["versatz"] = [-591, 0, -473]
    w = MainWindow(project, auto_preview=False)
    w.resize(1500, 950)
    w.show()
    w.install_preview(example_preview)
    assert w.analysis is None and w.analysis_job is None          # ohne Automatik kein Generatorlauf
    w.store_analysis(w.current_key(), example_analysis)
    assert w.analysis is example_analysis["analysis"] and w.map.analysis is w.analysis
    # Pit overlay markers must not abort the rest of analysis drawing (notably
    # the racing line) when painted in the map view.
    w.map.analysis = dict(w.map.analysis, boxengasse={"x": [0.0, 1.0], "z": [0.0, 1.0]},
                          pit_marker={"x": [0.0, 1.0], "z": [0.5, 1.5]},
                          pit_markings={"entry": [[[0.0, 0.0], [1.0, 1.0]]]},
                          pit_boundary_markers={"entry": [[0.0, 0.0], [1.0, 1.0]]},
                          pit_exit_marker=[1.0, 1.0])
    image = QPixmap(100, 100)
    painter = QPainter(image)
    w.map._draw_analysis_scene(painter, w.map._to_view())
    painter.end()
    assert "Fahrlinie aktuell" in w.map.analysis_note and "Runde" in w.map.analysis_note
    assert w.curve_table.rowCount() == len(w.analysis["kurven"])
    assert w.curve_table.item(0, 0).text().startswith("T")
    assert "Runde" in w.analysis_info.text()
    # Kurve anklicken → Cursor am Scheitel in Karte, Profilen und Geschwindigkeit
    w.results.setCurrentWidget(w.analysis_page)
    w._curve_clicked(1, 0)
    s = w.analysis["kurven"][1]["s_scheitel"]
    assert w.map.station == w.speed.station == w.height.station == s
    w.results.setCurrentWidget(w.speed)
    QTest.qWait(50)
    assert w.speed.speed_at(s) is not None
    QTest.mouseClick(w.speed, Qt.LeftButton, pos=w.speed.rect().center())
    assert abs(w.map.station - w.analysis["laenge_m"] / 2) < w.analysis["laenge_m"] * 0.05
    doc_screenshot(w.speed, "geschwindigkeit.png")
    w.map.fit_track()
    QTest.qWait(50)
    doc_screenshot(w, "fahrlinie_karte.png")
    # Änderung: Fahrlinie veraltet (gedimmt), Rückgängig: Zwischenspeicher passt wieder
    w.document.edit("Name", lambda raw, meta: raw.update(name="anders"))
    assert w.map.analysis_stale and w.speed.stale and "veraltet" in w.map.analysis_note
    w.document.undo.undo()
    w.cancel_preview()
    w.install_preview(example_preview)
    assert not w.map.analysis_stale and w.analysis_key == w.current_key()
    w.document.undo.setClean()
    w.close()


def test_pit_lane_zone_drag_sets_entry_and_exit(app, example_preview):
    project = Project.open(EXAMPLES / "teststrecke.json")
    project.raw.setdefault("boxengasse", {})["aktiv"] = True
    w = MainWindow(project, auto_preview=False)
    w.resize(1400, 900)
    w.show()
    w.install_preview(example_preview)
    zone = next(z for z in w.map.zones if z["art"] == "box")
    length = example_preview["length"]
    settings = w._pit_settings()
    assert abs(zone["a"] - (length - settings["einfahrt_vor_start_m"])) < 1e-6
    assert abs(zone["b"] - settings["ausfahrt_nach_start_m"]) < 1e-6
    before = project.raw["boxengasse"].get("ausfahrt_nach_start_m")
    w.category.setCurrentIndex(w.category.findData("boxengasse"))
    assert w.map.zone_selected == ("box", 0)
    property_names = {entry[0] for entry in w.properties.entries}
    assert {"pit_entry_boundary_m", "pit_exit_boundary_m"} <= property_names
    assert not {"uebergang_m", "ausfahrt_spur_m"} & property_names
    w.map.fit_track()
    QTest.qWait(50)
    handles = dict(w.map.zone_handles())
    assert set(handles) == {"einfahrt_vor_start_m", "ausfahrt_nach_start_m", "limiter_release_m", "anlauf_m",
                            "pit_entry_boundary_m", "pit_exit_boundary_m"}
    # Ausfahrt-Griff auf eine Stelle weiter hinten ziehen
    target_s = 700.0
    p = example_preview["pos"][w.map.station_at(target_s)]
    target = w.map.mapFromScene(QPointF(p[0], p[2]))
    start = handles["ausfahrt_nach_start_m"].toPoint()
    QTest.mousePress(w.map.viewport(), Qt.LeftButton, pos=start)
    QTest.mouseMove(w.map.viewport(), target)
    QTest.mouseRelease(w.map.viewport(), Qt.LeftButton, pos=target)
    value = w.document.project.raw["boxengasse"]["ausfahrt_nach_start_m"]
    assert abs(value - target_s) < 40
    w.document.undo.undo()
    assert w.document.project.raw["boxengasse"].get("ausfahrt_nach_start_m") == before
    w.document.undo.setClean()
    w.close()
