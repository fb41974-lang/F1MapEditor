import json

import numpy as np

from conftest import ROOT


def test_build_removes_wall_crossing_offset_pit_exit(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "ego-werkzeuge"))
    from strecke import spiel_geometrie

    # The long vertical face crosses the exported line near its end. Its
    # midpoint is outside the old clearance around the pit-lane centre.
    vertices = np.array([
        [1, 0, -1], [1, 1, -1], [1, 0, 20],
        [0, 0, -2], [0, 1, -2], [2, 0, -2],
        [1, 0, -1], [1, 1, -1], [1, 0, 20],
    ], dtype=float)
    triangles = np.arange(len(vertices)).reshape(-1, 3)
    surfaces = np.array([0, 0, 1])
    centre = [[0, 0, 5], [2, 0, 5]]
    drive = [[0, 0, 0], [2, 0, 0]]
    logic = {
        "boxengasse": {"mitte_position": centre, "position": drive},
        "spielformate": {"TrackSpace": {"splines": [{"closed": False, "position": drive}]}},
    }
    (tmp_path / "strecke_logik.json").write_text(json.dumps(logic), encoding="utf-8")
    kept, classes = spiel_geometrie._mauer_auf_boxenlinie_entfernen(
        tmp_path / "strecke.npz", vertices, triangles, surfaces, ["mauer", "asphalt"],
        {"boxengasse": {"breite": 4.0}},
    )
    np.testing.assert_array_equal(kept, triangles[1:])
    np.testing.assert_array_equal(classes, surfaces[1:])
