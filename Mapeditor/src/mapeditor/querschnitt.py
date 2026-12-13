"""Querschnitt bearbeiten (27.10.2026): Fahrbahnbreite, Randstein, Grünstreifen, Auslauf, Barriere und Randwinkel je
Bereich.

Der Generator legt die Bänder neben der Fahrbahn automatisch an (Randsteine in Kurven, Kiesbett außen nach engen
Kurven, Barriere im Standardabstand). Abschnitte überschreiben das zwischen zwei Stationen auf einer oder beiden
Seiten: ``seitenraum.abschnitte`` (Werkzeugkasten ``strecke/querprofil.py``) und für die Fahrbahn
``fahrbahn.abschnitte``. Beide zählen in Metern ab Eingabeursprung (``von_s``/``bis_s``); im Editor wird in
Metern ab Ziel gearbeitet und mit ``s_start`` der Vorschau umgerechnet.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
    QWidget,
)

from .i18n import N_, tr
from .ux import zahl

SIDES = {"beide": N_("both sides"), "links": N_("left"), "rechts": N_("right")}
#: Barrierenarten (I8-15, 4.12.2026; strecke/barrieren.py): None = Betonmauer wie bisher (kein Eintrag)
BARRIER_TYPES = {None: N_("Concrete wall"), "leitplanke": N_("Guardrail"), "tecpro": N_("TecPro"),
                 "reifen": N_("Tyre wall"), "fangzaun": N_("Catch fence"),
                 "fangzaun_auf_mauer": N_("Catch fence on concrete wall")}
RUNOFFS = {None: N_("auto"), "gras": N_("Grass"), "kies": N_("Gravel"), "asphalt": N_("Asphalt"),
           "kunstrasen": N_("Artificial grass")}
#: Randsteinarten (25.11.2026, docs/kerbtypen.md): Vorgaben für Profilhöhe, Breite und Tiefe des abgesenkten Randsteins
KERB_TYPES = {None: (N_("Choose …"), None), "flach": (N_("Flat"), (0.0, 0.0, None)),
              "erhoeht": (N_("Raised"), (0.04, 0.0, None)), "tief": (N_("Negative behind"), (0.0, 1.0, 0.05)),
              "doppelt": (N_("Double (raised + negative)"), (0.04, 1.0, 0.05))}
#: Felder eines Seitenraum-Abschnitts mit Zahlenwert (None = Automatik)
NUMBER_FIELDS = ("randstein_breite", "gruenstreifen_breite", "barriere_abstand", "wulst_hoehe", "wulst_breite",
                 "wulst_abstand", "wulst_stueck", "wulst_luecke", "randstein_hoehe", "tief_breite", "tief_tiefe",
                 "barriere_hoehe", "vorbarriere_abstand", "vorbarriere_luecke")
#: Wulstrandsteine (Sausage Kerbs): Grenzen wie strecke/definition.py WULST_GRENZEN
SAUSAGE_HEIGHT_MAX, SAUSAGE_WIDTH = 0.4, (0.2, 3.0)
SAUSAGE_GAP = (-3.0, 20.0)
SAUSAGE_PIECE, SAUSAGE_SPACING = (0.5, 50.0), (0.0, 20.0)
FRONT_WALL_GAP_M = 0.65
AUTO = -1.0              # Wert der Eingabefelder für „auto“ (Sondertext; UX T9: ein Wort überall)
#: Randwinkel: waagerecht (kein Eintrag), wie die Fahrbahn an dieser Stelle, eigener Winkel
EDGES = {None: N_("Level"), "strecke": N_("Same as track"), "eigen": N_("Custom angle")}
EDGE_MAX = 30.0          # Grad, wie strecke/definition.py RAND_NEIGUNG_MAX


# ------------------------------------------------------------------ Logik (ohne Qt-Widgets)
def to_input_s(station, s_start, length):
    """Station ab Ziel → Meter ab Eingabeursprung (wie ``von_s``/``bis_s`` der Definition)."""
    return round((float(station) + float(s_start)) % float(length), 1)


def to_station(input_s, s_start, length):
    return (float(input_s) - float(s_start)) % float(length)


def side_sections(raw):
    sections = (raw.get("seitenraum") or {}).get("abschnitte")
    return sections if isinstance(sections, list) else []


def _inside(s, von, bis):
    return von <= s <= bis if von <= bis else s >= von or s <= bis


def sections_at(raw, input_s, side):
    """Seitenraum-Abschnitte, die bei ``input_s`` auf ``side`` wirken (Index, Eintrag); der letzte gewinnt."""
    return [(i, ab) for i, ab in enumerate(side_sections(raw))
            if ab.get("seite", "beide") in ("beide", side) and _inside(input_s, float(ab["von_s"]), float(ab["bis_s"]))]


def effective(raw, input_s, side):
    """Eigene Werte bei ``input_s`` auf ``side`` (fehlende Felder = Automatik)."""
    values = {}
    for _, ab in sections_at(raw, input_s, side):
        front = ab.get("vorbarriere_art")
        distance = ab.get("vorbarriere_abstand")
        if front is None and ab.get("tecpro_abstand") is not None:
            front, distance = "tecpro", ab["tecpro_abstand"]
        wall = ab.get("barriere_art") == "fangzaun_auf_mauer" or front in ("tecpro", "reifen")
        if wall and ab.get("barriere") is not False:
            values.pop("barriere", None)
        values.update({k: v for k, v in ab.items()
                       if k in NUMBER_FIELDS + ("auslauf", "rand_neigung", "barriere", "barriere_art") and v is not None})
        if front is not None:
            values["vorbarriere_art"] = front
            values["vorbarriere_abstand"] = distance
            values["vorbarriere_luecke"] = ab.get("vorbarriere_luecke")
    return values


def _same_range(ab, von, bis):
    return abs(float(ab["von_s"]) - von) < 0.05 and abs(float(ab["bis_s"]) - bis) < 0.05


def contiguous_span(indices, count, closed):
    """(erster, letzter) Index eines zusammenhängenden Laufs in Fahrtrichtung; None bei Lücken oder weniger als zwei
    Punkten. In einer geschlossenen Runde darf der Lauf über den letzten Punkt hinweg zum ersten führen."""
    chosen = sorted(set(indices))
    if len(chosen) < 2:
        return None
    gaps = [(a, b) for a, b in zip(chosen, chosen[1:]) if b - a > 1]
    if not gaps:
        return chosen[0], chosen[-1]
    if closed and len(gaps) == 1 and chosen[0] == 0 and chosen[-1] == count - 1:
        return gaps[0][1], gaps[0][0]
    return None


def changed_fields(fields, loaded):
    """Nur die Felder, die sich seit dem Laden geändert haben (I8-11, Issue #8: „Apply“ überschrieb sonst sorgfältig
    gesetzte Werte im ganzen Bereich)."""
    return {k: v for k, v in fields.items() if v != (loaded or {}).get(k)}


def apply_section(raw, von, bis, side, fields, road_half=None, merge=False):
    """Abschnitt von ``von`` bis ``bis`` (Meter ab Eingabeursprung) setzen.

    ``fields``: Randstein/Grünstreifen/Barriere in m, ``auslauf`` gras|kies|asphalt, ``rand_neigung`` "strecke" oder
    Grad; None = Automatik.
    Ein bestehender Abschnitt mit gleichem Bereich und gleicher Seite wird ersetzt, mit ``merge`` ergänzt (nur die
    übergebenen Felder ändern sich). ``road_half``: halbe Fahrbahnbreite auf der Seite (bei „beide“ auf beiden) als
    ``fahrbahn.abschnitte``-Eintrag; None = unverändert."""
    entry = {"von_s": von, "bis_s": bis, "seite": side}
    if merge:
        alt = next((ab for ab in side_sections(raw)
                    if _same_range(ab, von, bis) and ab.get("seite", "beide") == side), None)
        if alt is not None:
            entry.update({k: v for k, v in alt.items() if k not in entry})
            for k, v in fields.items():
                if v is None:
                    entry.pop(k, None)
    entry.update({k: v for k, v in fields.items() if v is not None})
    sections = [ab for ab in side_sections(raw)
                if not (_same_range(ab, von, bis) and ab.get("seite", "beide") == side)]
    if len(entry) > 3:
        sections.append(entry)
    if sections:
        raw.setdefault("seitenraum", {})["abschnitte"] = sections
    elif isinstance(raw.get("seitenraum"), dict):
        raw["seitenraum"].pop("abschnitte", None)
        if not raw["seitenraum"]:
            raw.pop("seitenraum")
    if road_half is not None:
        road = raw.setdefault("fahrbahn", {})
        keys = ("breite_links", "breite_rechts") if side == "beide" else ("breite_" + side,)
        road_sections = [ab for ab in road.get("abschnitte") or []
                         if not (_same_range(ab, von, bis) and set(ab) - {"von_s", "bis_s"} == set(keys))]
        road_sections.append(dict({"von_s": von, "bis_s": bis}, **{k: float(road_half) for k in keys}))
        road["abschnitte"] = road_sections


def clear_range(raw, von, bis, side):
    """Eigene Abschnitte (Seitenraum und Fahrbahnbreite) entfernen, die den Bereich auf ``side`` berühren."""
    def touches(ab):
        a, b = float(ab["von_s"]), float(ab["bis_s"])
        return _inside(a, von, bis) or _inside(b, von, bis) or _inside(von, a, b)
    before = len(side_sections(raw))
    kept = [ab for ab in side_sections(raw)
            if not (touches(ab) and (side == "beide" or ab.get("seite", "beide") in ("beide", side)))]
    removed = before - len(kept)
    if isinstance(raw.get("seitenraum"), dict):
        if kept:
            raw["seitenraum"]["abschnitte"] = kept
        else:
            raw.pop("seitenraum")
    road = raw.get("fahrbahn") or {}
    if road.get("abschnitte"):
        keys = {"breite_links", "breite_rechts", "breite"} if side == "beide" else {"breite_" + side, "breite"}
        kept_road = [ab for ab in road["abschnitte"] if not (touches(ab) and set(ab) & keys)]
        removed += len(road["abschnitte"]) - len(kept_road)
        road["abschnitte"] = kept_road
    return removed


# ------------------------------------------------------------------ Bedienfeld
def _number_box(suffix, auto_text, maximum, tip, minimum=None, decimals=1, step=0.5):
    """Zahlenfeld mit „Automatik“ auf dem kleinsten Wert (Standard ``AUTO``; bei Feldern mit negativen Werten
    ``minimum`` − ein Schritt)."""
    box = QDoubleSpinBox()
    unten = AUTO if minimum is None else minimum - step
    box.setRange(unten, maximum)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setSuffix(suffix)
    box.setSpecialValueText(auto_text)          # kleinster Wert zeigt „Automatik“
    box.setValue(unten)
    box.setToolTip(tip)
    return box


def _box_value(box):
    """Wert eines Zahlenfelds oder None für „Automatik“ (kleinster Wert)."""
    return None if box.value() <= box.minimum() + 1e-9 else round(box.value(), 2)


class CrossPanel(QFrame):
    """Bereich (ab Ziel), Seite und Werte; „Übernehmen“ setzt einen Abschnitt, „Automatik“ entfernt eigene."""

    apply_requested = Signal()
    clear_requested = Signal()
    range_requested = Signal(str)       # auswahl / cursor
    red_asphalt_requested = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 2)
        layout.setSpacing(3)
        form = QFormLayout()
        form.setVerticalSpacing(3)
        span = QHBoxLayout()
        self.von, self.bis = QDoubleSpinBox(), QDoubleSpinBox()
        for box in (self.von, self.bis):
            box.setRange(0.0, 100000.0)
            box.setDecimals(0)
            box.setSingleStep(10)
            box.setSuffix(" m")
            box.setToolTip(tr(("Metres from the finish in driving direction; across the finish line allowed (from > "
                               "to).")))
            span.addWidget(box, 1)
        form.addRow(tr("From / to"), span)
        quick = QHBoxLayout()
        self.selection_button = QPushButton(tr("Selection A→B"))
        self.selection_button.setToolTip(tr("Range between the first and last selected point/segment"))
        self.selection_button.clicked.connect(lambda: self.range_requested.emit("auswahl"))
        self.cursor_button = QPushButton(tr("Cursor ±50 m"))
        self.cursor_button.setToolTip(tr('Set the range to 50 m before and after the station cursor.'))
        self.cursor_button.clicked.connect(lambda: self.range_requested.emit("cursor"))
        self.lap_button = QPushButton(tr("Whole lap"))
        self.lap_button.setToolTip(tr("Range over the whole track"))
        self.lap_button.clicked.connect(lambda: self.range_requested.emit("runde"))
        quick.addWidget(self.selection_button)
        quick.addWidget(self.cursor_button)
        quick.addWidget(self.lap_button)
        form.addRow("", quick)
        asphalt = QHBoxLayout()
        self.red_asphalt_button = QPushButton(tr("Set red asphalt"))
        self.red_asphalt_button.setToolTip(tr("Use the selected range for red asphalt across the full road width."))
        self.red_asphalt_button.clicked.connect(lambda: self.red_asphalt_requested.emit(True))
        self.clear_red_asphalt_button = QPushButton(tr("Clear red asphalt"))
        self.clear_red_asphalt_button.clicked.connect(lambda: self.red_asphalt_requested.emit(False))
        asphalt.addWidget(self.red_asphalt_button)
        asphalt.addWidget(self.clear_red_asphalt_button)
        form.addRow("", asphalt)
        self.red_asphalt_range = QLabel()
        form.addRow("", self.red_asphalt_range)
        self.side = QComboBox()
        for key, text in SIDES.items():
            self.side.addItem(tr(text), key)
        self.side.setToolTip(tr("Left/right in driving direction"))
        # zweispaltig: Alle Felder und „Übernehmen“ passen ohne Scrollen in den unteren Bereich
        grid = QGridLayout()
        grid.setVerticalSpacing(3)
        grid.setHorizontalSpacing(8)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        def field(row, column, text, widget):
            grid.addWidget(QLabel(text), row, column * 2)
            grid.addWidget(widget, row, column * 2 + 1)
        field(0, 0, tr("Side"), self.side)
        # „—“ = Bereich ändert die Breite nicht (UX T9, 2.12.2026: vorher „unchanged“, daneben „Automation“, „Default“)
        self.road = _number_box(" m", "—", 30.0, tr("Half road width on this side (asphalt). — = keep the road width "
                                                     "of the track."))
        field(0, 1, tr("Road (half)"), self.road)
        self.kerb = _number_box(" m", tr("auto"), 10.0, tr("Kerb width; 0 = no kerb"))
        field(1, 0, tr("Kerb"), self.kerb)
        self.grass = _number_box(" m", tr("auto"), 30.0, tr("Grass strip between kerb and run-off"))
        field(1, 1, tr("Grass strip"), self.grass)
        self.runoff = QComboBox()
        for key, text in RUNOFFS.items():
            self.runoff.addItem(tr(text), key)
        self.runoff.setToolTip(tr("Run-off area up to the barrier: grass, gravel or asphalt"))
        field(2, 0, tr("Run-off"), self.runoff)
        self.barrier = _number_box(" m", tr("auto"), 200.0, tr("Distance road edge → barrier (at most as far as "
                                                                    "there is room to the next part of the track)"))
        field(2, 1, tr("Barrier"), self.barrier)
        self.no_barrier = QCheckBox(tr("No barrier"))
        self.no_barrier.setToolTip(tr("No barrier in this range on this side: an open run-off up to the terrain, e.g. on "
                                      "the inside of a corner (a barrier there can only be as far away as the other side "
                                      "of the corner)."))
        self.barrier_type = QComboBox()
        for key, text in BARRIER_TYPES.items():
            self.barrier_type.addItem(tr(text), key)
        self.barrier_type.setAccessibleName(tr("Barrier type"))
        self.barrier_type.setToolTip(tr("What the barrier looks like: a concrete wall or a row of game models (guardrail, "
                                        "TecPro, tyre wall, catch fence). Cars always hit the same wall."))
        self.no_barrier.toggled.connect(lambda an: (self.barrier.setEnabled(not an), self.barrier_type.setEnabled(not an)))
        layout_bar = QHBoxLayout()
        layout_bar.addWidget(QLabel(tr("Barrier type")))
        layout_bar.addWidget(self.barrier_type)
        layout_bar.addWidget(self.no_barrier)
        layout_bar.addStretch(1)
        self.wall_height = _number_box(" m", tr("auto"), 10.0, tr("Concrete wall height below the catch fence. "
                                       "Auto uses the track's default wall height."), minimum=0.1, decimals=2, step=0.01)
        self.wall_height_label = QLabel(tr("Wall height"))
        layout_bar.addWidget(self.wall_height_label)
        layout_bar.addWidget(self.wall_height)
        self.barrier_type.currentIndexChanged.connect(self._update_wall_height)
        self.no_barrier.toggled.connect(self._update_wall_height)
        self.front_type = QComboBox()
        for value, label in (("keine", "None"), ("tecpro", "TecPro"), ("reifen", "Tyre wall")):
            self.front_type.addItem(tr(label), value)
        self.front_label = QLabel(tr("In front of barrier"))
        self.front_distance_label = QLabel(tr("Distance from track edge"))
        self.front_distance = QDoubleSpinBox()
        self.front_distance.setRange(0.0, 200.0)
        self.front_distance.setDecimals(2)
        self.front_distance.setSingleStep(0.5)
        self.front_distance.setValue(3.0)
        self.front_distance.setSuffix(" m")
        self.front_distance.setToolTip(tr("Distance from the track edge to the front face. The wall is placed behind it."))
        self.front_gap_label = QLabel(tr("Gap to backing barrier"))
        self.front_gap = QDoubleSpinBox()
        self.front_gap.setRange(0.0, 20.0)
        self.front_gap.setDecimals(2)
        self.front_gap.setSingleStep(0.25)
        self.front_gap.setValue(FRONT_WALL_GAP_M)
        self.front_gap.setSuffix(" m")
        self.front_gap.setToolTip(tr("Clear space from the rear of TecPro or tyres to the backing barrier."))
        front_row = QHBoxLayout()
        for widget in (self.front_label, self.front_type, self.front_distance_label, self.front_distance,
                       self.front_gap_label, self.front_gap):
            front_row.addWidget(widget)
        front_row.addStretch(1)
        self._barrier_controls_enabled = True
        self.front_type.currentIndexChanged.connect(self._update_front_barrier)
        self.no_barrier.toggled.connect(self._update_front_barrier)
        self.barrier_type.currentIndexChanged.connect(self._update_front_barrier)
        self._update_front_barrier()
        self._update_wall_height()
        edge = QHBoxLayout()
        self.edge = QComboBox()
        for key, text in EDGES.items():
            self.edge.addItem(tr(text), key)
        self.edge.setToolTip(tr("Angle beside the road: “Same as track” continues the banking at every point over the "
                                "first 12 m, then it stays level."))
        self.edge_angle = QDoubleSpinBox()
        self.edge_angle.setRange(-EDGE_MAX, EDGE_MAX)
        self.edge_angle.setDecimals(1)
        self.edge_angle.setSuffix(" °")
        self.edge_angle.setToolTip(tr("Positive: the edge rises outwards, negative: it falls."))
        self.edge.currentIndexChanged.connect(lambda *_: self.edge_angle.setVisible(self.edge.currentData() == "eigen"))
        self.edge_angle.setVisible(False)
        edge.addWidget(self.edge, 1)
        edge.addWidget(self.edge_angle)
        grid.addWidget(QLabel(tr("Edge angle")), 3, 0)
        grid.addLayout(edge, 3, 1, 1, 3)
        self.sausage = _number_box(" m", tr("none"), SAUSAGE_HEIGHT_MAX,
                                   tr("Sausage kerb: raised kerb behind the kerb, height in metres (real ones 0.05–0.3 m). "
                                      "Continuous by default, physics surface BUMP like in the game."),
                                   decimals=2, step=0.05)
        field(4, 0, tr("Sausage kerb"), self.sausage)
        self.sausage_width = _number_box(" m", tr("auto"), SAUSAGE_WIDTH[1],
                                         tr("Width of the sausage kerb (standard 0.6 m)"),
                                         minimum=SAUSAGE_WIDTH[0], decimals=2, step=0.1)
        field(4, 1, tr("Sausage width"), self.sausage_width)
        self.sausage_gap = _number_box(" m", tr("auto"), SAUSAGE_GAP[1],
                                       tr("Distance from the outer edge of the kerb to the sausage kerb (standard 0.1 m, "
                                          "negative = on the kerb)"), minimum=SAUSAGE_GAP[0], decimals=2, step=0.1)
        field(5, 0, tr("Behind kerb"), self.sausage_gap)
        self.sausage_piece = _number_box(" m", tr("auto"), SAUSAGE_PIECE[1],
                                         tr("Length of one sausage kerb piece (standard 4 m)"),
                                         minimum=SAUSAGE_PIECE[0], decimals=1, step=0.5)
        field(5, 1, tr("Piece length"), self.sausage_piece)
        self.sausage_spacing = _number_box(" m", tr("auto"), SAUSAGE_SPACING[1],
                                           tr("Gap between the pieces (standard 0 m = continuous, ends sloped only at the "
                                              "start and end of the range)"),
                                           minimum=SAUSAGE_SPACING[0], decimals=1, step=0.1)
        field(6, 0, tr("Gap between pieces"), self.sausage_spacing)
        self.kerb_type = QComboBox()
        for key, (text, _) in KERB_TYPES.items():
            self.kerb_type.addItem(tr(text), key)
        self.kerb_type.setToolTip(tr("Presets for kerb height and negative kerb (fills the fields below)"))
        self.kerb_type.currentIndexChanged.connect(self._kerb_type_chosen)
        field(7, 0, tr("Kerb type"), self.kerb_type)
        self.kerb_height = _number_box(" m", tr("auto"), 0.1,
                                       tr("Kerb profile: raised above the asphalt with sloped edges (Portimão 0.03–0.05 m, "
                                          "standard 0 = flat)"), minimum=0.0, decimals=2, step=0.01)
        field(7, 1, tr("Kerb height"), self.kerb_height)
        self.negative_width = _number_box(" m", tr("auto"), 5.0,
                                          tr("Negative kerb: lowered strip behind the kerb with the off-track rumble "
                                             "physics (0 = none)"), minimum=0.0, decimals=2, step=0.1)
        field(8, 0, tr("Negative kerb"), self.negative_width)
        self.negative_depth = _number_box(" m", tr("auto"), 0.15,
                                          tr("Depth of the negative kerb below the asphalt (Portimão 0.01–0.07 m, standard "
                                             "0.05 m)"), minimum=0.0, decimals=2, step=0.01)
        field(8, 1, tr("Depth"), self.negative_depth)
        layout.addLayout(form)
        layout.addLayout(grid)
        layout.addLayout(layout_bar)
        layout.addLayout(front_row)
        self.only_changed = QCheckBox(tr("Only apply changed values"))
        self.only_changed.setChecked(True)
        self.only_changed.setToolTip(tr("Apply writes only the fields you changed since the range was loaded, so values "
                                        "set elsewhere in the range (width, banking, kerbs …) stay. Off: all fields "
                                        "shown are written for the whole range."))
        layout.addWidget(self.only_changed)
        buttons = QHBoxLayout()
        self.apply_button = QPushButton(tr("Apply"))
        self.apply_button.setToolTip(tr("Set a section for the range · Ctrl+Z undoes."))
        self.apply_button.clicked.connect(self.apply_requested.emit)
        self.clear_button = QPushButton(tr("Reset to auto"))
        self.clear_button.setToolTip(tr("Remove your own sections in the range (roadside and road width)"))
        self.clear_button.clicked.connect(self.clear_requested.emit)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.clear_button)
        layout.addLayout(buttons)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        layout.addStretch(1)

    def set_range(self, von, bis):
        self.von.setValue(round(von))
        self.bis.setValue(round(bis))

    def load(self, values):
        """Eingabefelder auf eigene Werte (``effective``) setzen; fehlende = Automatik."""
        for box, key in ((self.kerb, "randstein_breite"), (self.grass, "gruenstreifen_breite"),
                         (self.barrier, "barriere_abstand"), (self.sausage, "wulst_hoehe"),
                         (self.sausage_width, "wulst_breite"), (self.sausage_gap, "wulst_abstand"),
                         (self.sausage_piece, "wulst_stueck"), (self.sausage_spacing, "wulst_luecke"),
                         (self.kerb_height, "randstein_hoehe"), (self.negative_width, "tief_breite"),
                         (self.negative_depth, "tief_tiefe"), (self.wall_height, "barriere_hoehe")):
            box.setValue(float(values[key]) if values.get(key) is not None else box.minimum())
        self.runoff.setCurrentIndex(max(0, self.runoff.findData(values.get("auslauf"))))
        self.no_barrier.setChecked(values.get("barriere") is False)
        art = values.get("barriere_art")
        self.barrier_type.setCurrentIndex(max(0, self.barrier_type.findData(None if art == "mauer" else art)))
        self.front_type.setCurrentIndex(max(0, self.front_type.findData(values.get("vorbarriere_art"))))
        distance = values.get("vorbarriere_abstand")
        self.front_distance.setValue(3.0 if distance is None else float(distance))
        gap = values.get("vorbarriere_luecke")
        self.front_gap.setValue(FRONT_WALL_GAP_M if gap is None else float(gap))
        rand = values.get("rand_neigung")
        self.edge.setCurrentIndex(max(0, self.edge.findData(rand if rand in (None, "strecke") else "eigen")))
        self.edge_angle.setValue(float(rand) if rand not in (None, "strecke") else 0.0)
        self.road.setValue(AUTO)
        self._update_front_barrier()

    def _front_available(self):
        return not self.no_barrier.isChecked() and self.barrier_type.currentData() not in ("tecpro", "reifen")

    def _front_kind(self):
        return self.front_type.currentData() if self._front_available() else "keine"

    def _update_front_barrier(self):
        enabled = self._barrier_controls_enabled
        available = self._front_available()
        active = self._front_kind() != "keine"
        self.front_label.setVisible(available)
        self.front_type.setVisible(available)
        self.front_type.setEnabled(enabled)
        self.front_distance_label.setVisible(active)
        self.front_distance.setVisible(active)
        self.front_distance.setEnabled(enabled)
        self.front_gap_label.setVisible(active)
        self.front_gap.setVisible(active)
        self.front_gap.setEnabled(enabled)
        self.barrier.setEnabled(enabled and not self.no_barrier.isChecked() and not active)
        self._update_wall_height()

    def fields(self):
        def number(box):
            return None if box.value() <= AUTO + 1e-9 else round(box.value(), 2)
        rand = self.edge.currentData()
        return {"randstein_breite": number(self.kerb), "gruenstreifen_breite": number(self.grass),
                "auslauf": self.runoff.currentData(), "barriere_abstand": number(self.barrier),
                "rand_neigung": round(self.edge_angle.value(), 1) if rand == "eigen" else rand,
                "wulst_hoehe": _box_value(self.sausage), "wulst_breite": _box_value(self.sausage_width),
                "wulst_abstand": _box_value(self.sausage_gap), "wulst_stueck": _box_value(self.sausage_piece),
                "wulst_luecke": _box_value(self.sausage_spacing), "randstein_hoehe": _box_value(self.kerb_height),
                "tief_breite": _box_value(self.negative_width), "tief_tiefe": _box_value(self.negative_depth),
                "barriere": False if self.no_barrier.isChecked() else None,
                "barriere_art": None if self.no_barrier.isChecked() else self.barrier_type.currentData(),
                "barriere_hoehe": _box_value(self.wall_height) if self._stacked_fence() else None,
                "vorbarriere_art": self._front_kind() if self._front_kind() != "keine" else None,
                "vorbarriere_abstand": self.front_distance.value() if self._front_kind() != "keine" else None,
                "vorbarriere_luecke": self.front_gap.value() if self._front_kind() != "keine" else None}

    def _stacked_fence(self):
        kind = self.barrier_type.currentData()
        return not self.no_barrier.isChecked() and (
            kind == "fangzaun_auf_mauer" or
            (kind == "fangzaun" and self._front_kind() != "keine"))

    def _update_wall_height(self):
        show = self._stacked_fence()
        self.wall_height_label.setVisible(show)
        self.wall_height.setVisible(show)

    def _kerb_type_chosen(self, *_):
        """Vorgabe der Randsteinart in die Felder schreiben (Tiefe nur, wenn die Vorgabe eine hat)."""
        werte = KERB_TYPES.get(self.kerb_type.currentData(), (None, None))[1]
        if werte is None:
            return
        hoehe, breite, tiefe = werte
        self.kerb_height.setValue(hoehe)
        self.negative_width.setValue(breite)
        if tiefe is not None:
            self.negative_depth.setValue(tiefe)

    def road_half(self):
        return None if self.road.value() <= AUTO + 1e-9 else round(self.road.value(), 2)

    def set_enabled(self, enabled, reason=""):
        self._barrier_controls_enabled = enabled
        for widget in (self.von, self.bis, self.selection_button, self.cursor_button, self.lap_button, self.side,
                       self.road, self.kerb, self.grass, self.runoff, self.barrier, self.barrier_type, self.edge,
                       self.edge_angle,
                       self.sausage, self.sausage_width, self.sausage_gap, self.sausage_piece, self.sausage_spacing,
                       self.kerb_type, self.kerb_height, self.negative_width, self.negative_depth,
                       self.apply_button, self.clear_button, self.red_asphalt_button, self.clear_red_asphalt_button,
                       self.wall_height):
            widget.setEnabled(enabled)
        self._update_front_barrier()
        if reason:
            self.info.setText(reason)


def describe(raw, input_s, side, s_start, length):
    """Kurztext: welche eigenen Abschnitte am Cursor wirken."""
    found = sections_at(raw, input_s, side)
    if not found:
        return tr("At the cursor ({side}): automatic.", side=tr(SIDES.get(side, side)))
    parts = []
    for i, ab in found:
        von, bis = (zahl(to_station(ab[k], s_start, length), 0, "m") for k in ("von_s", "bis_s"))
        parts.append(tr("Section {nr} ({seite}, {von}–{bis})", nr=i + 1, seite=tr(SIDES.get(ab.get("seite", "beide"))),
                        von=von, bis=bis))
    return tr("Active at the cursor: ") + "; ".join(parts)
