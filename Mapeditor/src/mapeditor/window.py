"""Deutsche Qt-Oberfläche entlang der Hauptansicht aus AP17."""

from __future__ import annotations

import bisect
import copy
import hashlib
import json
import os
import math
import re
import time
from pathlib import Path

from PySide6.QtCore import QDateTime, QEvent, QRectF, QSize, Qt, QTimer, QUrl, Slot, QItemSelection, QItemSelectionModel
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QDesktopServices, QKeySequence, QPalette, QColor
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QDialog, QDockWidget, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMenuBar, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QStatusBar, QTabBar, QTabWidget, QTableWidget, QTableWidgetItem,
    QToolBar,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QLineEdit,
)

from .adapter import (ProcessJob, build_grid, camera_auto, camera_plan, camera_station, carrier_path, check_key,
                      env_cache_folder, generator_raw, import_template, spielstrecken, suggest_track, toolkit_path,
                      worker_command)
from .appearance import ensure_fonts
from .document import Document
from .i18n import N_, SPRACHEN, meldung, setze_sprache, sprache, tr, trn
from . import spielordner
from .input_geometry import input_geometry
from .project import KI_RANDSTEIN_NEU, Project, point_xyz, read_json, set_point
from .boxenverlauf import PitGapView

#: wie ``querprofil.LIMITER_MIN_LAENGE_M`` im Werkzeugkasten (Tempolimit mindestens so lang)
LIMITER_MIN_LAENGE_M = 20.0
from .views import CrossSection, MapView, ProfileView, SpeedView
from .paths import writable_path
from . import ansicht, arbeitsbereiche, neigung, querschnitt, umgebung
from .neigung import BankPanel
from .bildvorlage import Nachzeichner, NachzeichnenPanel
from .livemap import LiveMap
from .querschnitt import CrossPanel
from .umgebung_ui import EnvironmentPanel
from .ux import (BOOL_WORDS, CHOICES, ChoiceDelegate, HelpDialog, Section, WelcomePanel, choice_text, choice_value, edit_text,
                 has_icons, icon, level_text, zahl, LEVEL_NAMES)


#: Erklärung je Feld der Eigenschaften (Tooltip am Namen; I8-7, Muster für I8-17)
FIELD_TIPS = {
    "hoehe_monoton": N_("The height runs straight between control points: points at the same height give a level "
                        "stretch, a ramp ends without a bump. Off: the height follows the curve through the points "
                        "and can swing above or below them (check GE-05)."),
    "hoehen_glaettung_m": N_("Moving average of the height over this many metres, rounds off crests and dips."),
    "randstein_nutzen": N_("Share of the kerb width that the racing line and the AI may use beyond the edge of the "
                           "asphalt, e.g. 0.5. The AI's limits then reach the white line as on the game's tracks, so it "
                           "can use the kerbs like a player. 0 = off (AI keeps 1.5 m from the edge). Not yet tested in "
                           "the game."),
    "farbe": N_("Colour of the coloured kerb stripes, white stays white. Red is the base package's kerb, other colours are "
                "made from it when building. Not yet tested in the game."),
    "einfahrt_spur_m": N_("Metres before the open end of the white entry line in which AI cars heading for the pits "
                          "move gently from the racing line to the pit side of the track. Never starts in the corner "
                          "before, at most 250 m, 0 = off."),
    "ausfahrt_spur_m": N_("Metres after the end of the white exit line in which AI cars first reach the pit side of the "
                          "track and then merge gently onto the racing line. Ends at least 120 m before the next corner, "
                          "0 = off."),
    "dicke_m": N_("Thickness of the concrete deck under the upper road. The upper road must lie at least deck "
                          "plus clearance above the lower one (check BR-01). Suzuka: 1.78 m."),
    "lichte_hoehe_m": N_("Free height between the lower road and the underside of the deck. Suzuka: 4.41 m."),
    "schulter_m": N_("On the bridge the barriers stand this close to the road edge instead of the usual "
                             "distance, so the bridge stays narrow."),
    "verjuengung": N_("How gently the barrier moves from its usual distance to the bridge: 0.25 = 1 m sideways "
                              "per 4 m along the track. Smaller values give a longer transition."),
    "boeschung_grad": N_("The walls beside the lower road (abutments) run out along the upper road at this slope "
                                 "down to the ground."),
    "pit_entry_boundary_m": N_("Length of the white line that separates the pit entry from the track. It ends where the "
                               "run-up ends, its open end lies on the track. The pit entry starts this much earlier."),
    "limiter_release_m": N_("Distance of the line at the end of the speed limit before the end of the pit lane."),
    "limiter_start_m": N_("Where the pit speed limit begins, in metres from the start of the pit entry, independent of the "
                          "shape of the pit lane. Empty = at the end of the run-up as before. It never starts before the "
                          "white entry line and always covers all pit boxes and garages (check BO-10). Also draggable "
                          "on the map, the thin lines next to the pit lane show how far."),
    "verlauf": N_("Optional: how far the pit lane lies from the track along its length, as pairs [metres from the start of "
                  "the pit entry, distance in m], e.g. [[0, 0], [60, 8], [250, 35], [520, 20]]. Between the points the "
                  "distance changes smoothly without overshoot, this lets the pit lane split off early and far like at the "
                  "Red Bull Ring. Empty = fixed Distance to track. Check BO-09 warns where the pit lane would fold on the "
                  "inside of a corner."),
    "pit_exit_boundary_m": N_("Length of the white line from the end of the speed limit along the pit exit. Crossing it "
                              "counts as leaving the pit lane. Empty = speed limit line + run-up + 40 m."),
    "kurven_einzeln.name": N_("Your name for this corner, shown in the list. Not used in the game."),
    "bruecken_einzeln.name": N_("Your name for this bridge, shown in the list. Not used in the game."),
    "randstein": N_("Kerbs of this corner: auto = by the curvature threshold under Kerb, or both sides, inside "
                    "only, outside only, off. Cross-section ranges still override it."),
    "kiesbett": N_("Gravel bed outside this corner: auto = by the settings under Gravel bed, on = always, off = "
                   "none. Cross-section ranges still override it."),
    "bremsmarker": N_("Distance boards before this corner: auto = from the speed loss, on = also with little "
                      "speed loss (the straight before must be long enough), off = none."),
    "ki_faktor": N_("How fast the AI takes this corner (corner speed factor of its braking lines, 0.8–1.5, higher = "
                    "faster). Empty = from the corner radius (1.00 for fast corners up to 1.30 for tight ones). Only "
                    "with Adapt AI driving data in the Build window."),
    "poller": N_("Number of bollards at the apex of this corner, 0 = none. They are the game's orange corner bollards "
                 "(as in Miami or Bahrain) that cars can knock over, 2.5 m apart behind the kerb. The build copies "
                 "them read-only from a game track in your game folder."),
    "poller_seite": N_("Where the bollards stand: inside (to stop cutting the corner) or outside."),
    # 30.11.2026 (I8-17): Erklärtexte aller Eigenschaftsfelder; "Kategorie.Feld" vor "Feld" (field_tip)
    "x": N_("X coordinate in metres (left–right on the map)."),
    "z": N_("Z coordinate in metres (up–down on the map)."),
    "y": N_("Height of this point in metres. The road runs smoothly between the points."),
    "start.x": N_("X coordinate in metres where the first segment begins."),
    "start.z": N_("Z coordinate in metres where the first segment begins."),
    "hoehe": N_("Height in metres."),
    "start.hoehe": N_("Height in metres where the first segment begins."),
    "barriere.hoehe": N_("Height of the barrier wall in metres."),
    "richtung_grad": N_("Direction of the first segment in degrees: 0 = to the right on the map, 90 = up, counted "
                        "anticlockwise."),
    "typ": N_("Kind of segment: straight, arc (constant radius) or clothoid (radius changes evenly along its "
              "length)."),
    "laenge": N_("Length of the segment along the centreline in metres."),
    "radius": N_("Radius of the arc in metres. Smaller = tighter corner."),
    "winkel": N_("How far the arc turns, in degrees (90 = right angle)."),
    "richtung": N_("Whether the corner turns left or right in driving direction."),
    "radius_anfang": N_("Radius at the start of the clothoid in metres. The curvature changes evenly to the end radius."),
    "radius_ende": N_("Radius at the end of the clothoid in metres."),
    "hoehe_ende": N_("Height at the end of the segment in metres. In between the height changes smoothly."),
    "steigung_prozent": N_("Alternative to End height: gradient of the segment in percent, positive = uphill."),
    "name": N_("Your name for this segment, shown in the list. Not used in the game."),
    "breite": N_("Width in metres."),
    "object.breite": N_("Road width at this point or segment in metres. Changes blend over the transition length of the "
                        "road."),
    "sections.breite": N_("Road width in this section in metres."),
    "fahrbahn.breite": N_("Total width of the asphalt road for the whole track in metres. Sections and single points can "
                          "change it locally."),
    "randstein.breite": N_("Width of the kerbs in metres."),
    "gruenstreifen.breite": N_("Width of the grass strip between kerb and run-off in metres."),
    "boxengasse.breite": N_("Width of the pit lane (fast lane and working lane) in metres."),
    "breite_links": N_("Left half of the road width in driving direction, in metres. For an asymmetric road."),
    "breite_rechts": N_("Right half of the road width in driving direction, in metres. For an asymmetric road."),
    "asymmetrisch": N_("Yes = set the left and right half-widths separately instead of one total width."),
    "ecke_radius_m": N_("Turns this point into a corner: the track runs straight to the point and turns with this radius."
                        " Empty = the line passes smoothly through the point."),
    "querneigung_grad": N_("Banking in degrees, positive = left side higher. Changes blend smoothly."),
    "uebergang_m": N_("Transition length in metres."),
    "fahrbahn.uebergang_m": N_("Length over which changes of width and banking blend, in metres."),
    "boxengasse.uebergang_m": N_("Length over which the pit lane moves sideways from the track edge to its full distance, in "
                                 "metres."),
    "randlinie_breite": N_("Width of the white edge line on the asphalt in metres, 0 = no line."),
    "abtastung_m": N_("Spacing of the calculated points along the centreline in metres. Smaller is more exact but "
                      "slower."),
    "glaettung_m": N_("Smoothing in metres."),
    "mittellinie.glaettung_m": N_("Gaussian smoothing of the input points (sigma in metres), 0 = off."),
    "kurven.glaettung_m": N_("Smoothing of the curvature before corners are detected, in metres."),
    "schliessen": N_("What happens if the segments do not end exactly at the start: spread the gap over the lap, or "
                     "stop with an error."),
    "max_schliessfehler_m": N_("Largest closing error in metres that is still spread over the lap."),
    "umkehren": N_("Yes = drive the track in the opposite direction."),
    "approximation_m": N_("Smooths a line made of many points (sigma in metres): resample, smooth and fit a spline through "
                          "fewer knots. Good for traced or imported tracks. 0 = off."),
    "s": N_("Where the finish line is, in metres along your input line from its first point."),
    "punkt": N_("Alternative: [X, Z] of a point, the finish line goes to the nearest point of the centreline."),
    "linienbreite": N_("Width of the painted finish line in metres."),
    "aktiv": N_("Yes = on."),
    "kiesbett.aktiv": N_("Yes = tighter corners automatically get gravel beds. Sections in the Cross-section tab can "
                         "override it."),
    "bremsmarker.aktiv": N_("Yes = distance boards (50–250 m) stand before corners with heavy braking."),
    "boxengasse.aktiv": N_("Yes = the track gets a pit lane with boxes and garages. The build for the game needs one (check "
                           "BO-00)."),
    "kameras.aktiv": N_("Yes = this camera group is used. No = its replay cameras are switched off."),
    "mitfuehren": N_("Yes = the base package's replay and TV cameras are moved to your track. No = they are not moved."),
    "verschiebung_m": N_("Moves this camera group along the track in metres."),
    "seitlich_m": N_("Moves the cameras of this group further away from the track in metres."),
    "hoehe_m": N_("Raises the cameras of this group by this many metres."),
    "seite": N_("Side of the pit lane in driving direction. Right is the default and the most tested."),
    "einfahrt_vor_start_m": N_("Where the pit entry begins, in metres before the finish line."),
    "ausfahrt_nach_start_m": N_("Where the pit lane ends, in metres after the finish line."),
    "abstand_fahrbahn": N_("Width of the grass strip between the track edge and the pit lane in metres. The diagram below "
                           "can vary it along the pit lane."),
    "anlauf_m": N_("Length over which the pit lane widens to its full width at the entry and narrows at the exit, in"
                   " metres. The speed limit starts at its end unless you set it yourself."),
    "hinter_box_m": N_("Space between the pit lane and the garage wall in metres."),
    "boxen": N_("Number of pit boxes. At least 11: the base package uses boxes 1–11 for the teams and one more for "
                "MyTeam (check BO-07)."),
    "box_abstand_m": N_("Distance between neighbouring pit boxes in metres. 13.2 m matches the base package's garage modules."),
    "tempolimit_kmh": N_("Speed limit in the pit lane. The game's tracks use 60 or 80 km/h, the build writes it into the "
                         "race data."),
    "mauer_hoehe": N_("Height of the pit wall between track and pit lane in metres."),
    "mauer_dicke": N_("Thickness of the pit wall in metres."),
    "mauer_abstand_m": N_("Distance of the pit wall from the inner edge of the pit lane in metres."),
    "linien": N_("Yes = paint the lines at the start and end of the speed limit and along the pit entry and exit."),
    "linie_breite_m": N_("Width of these painted lines in metres."),
    "gebaeude": N_("Yes = garages behind the pit boxes, one per box."),
    "gebaeude_tiefe_m": N_("Depth of the garages in metres."),
    "gebaeude_hoehe_m": N_("Height of the garages in metres."),
    "gebaeude_wand_m": N_("Wall thickness of the garages in metres."),
    "anzahl": N_("Number."),
    "startaufstellung.anzahl": N_("Number of grid slots. Empty = as many as cars in the build grid (24, or 26 with "
                                  "the 26-car grid). With fewer slots than cars the build adds the missing ones "
                                  "straight behind the last slot."),
    "sektoren.anzahl": N_("Number of sectors. The game needs exactly 3."),
    "drs.anzahl": N_("Number of automatic DRS zones on the longest straights."),
    "abstand_m": N_("Distance between consecutive grid slots in metres."),
    "abstand_pole_m": N_("Distance of the pole position behind the finish line in metres."),
    "pole_seite": N_("On which side of the track the pole position stands."),
    "seitenversatz_m": N_("How far the grid slots stand left and right of the centre, in metres. Empty = a quarter of the "
                          "road width."),
    "fahrzeuglaenge_m": N_("Car length in metres, used to place the grid slots."),
    "startboxen": N_("Yes = paint a grid box on the asphalt in front of every slot."),
    "spur_versatz_m": N_("How far the AI's pit line runs from the middle of the pit lane towards the track, in metres. On "
                         "the game's tracks the boxes lie outside this fast lane."),
    "spur_halbbreite_m": N_("Half width of the fast lane the AI uses in the pit lane, in metres."),
    "kruemmung_schwelle": N_("Curvature threshold (1/radius in metres)."),
    "randstein.kruemmung_schwelle": N_("Corners get kerbs from this curvature on (1/radius). 0.0025 = radius 400 m."),
    "kiesbett.kruemmung_schwelle": N_("Corners get a gravel bed from this curvature on (1/radius). 0.005 = radius 200 m."),
    "kurven.kruemmung_schwelle": N_("From this curvature on a bend counts as a corner (1/radius). 0.002 = radius 500 m."),
    "vorlauf_m": N_("Lead-in in metres."),
    "randstein.vorlauf_m": N_("Inside kerbs start this many metres before the corner."),
    "kiesbett.vorlauf_m": N_("The gravel bed starts this many metres before the apex."),
    "nachlauf_m": N_("Run-out in metres."),
    "randstein.nachlauf_m": N_("Inside kerbs end this many metres after the corner."),
    "kiesbett.nachlauf_m": N_("The gravel bed ends this many metres after the corner."),
    "aussen_nachlauf_m": N_("Outside kerbs run from the apex to this many metres after the end of the corner."),
    "rampe_m": N_("Length over which the kerb width grows at its start and shrinks at its end, in metres."),
    "profil_hoehe_m": N_("How far the kerbs rise above the asphalt in metres, 0 = flat. Portimão uses 3–5 cm."),
    "enden": N_("Yes = every kerb starts and ends with the game's white, rounded end pieces."),
    "tief_breite_m": N_("Width of a lowered (negative) kerb behind the kerb in metres, 0 = none."),
    "tief_m": N_("How deep the negative kerb lies below the asphalt in metres."),
    "abstand": N_("Distance from the track edge to the barrier (run-off area) in metres. Sections can change it, "
                  "the build brings it closer where there is no room."),
    "dicke": N_("Thickness of the barrier wall in metres."),
    "mindestabstand": N_("The barrier never comes closer to the road than this, in metres."),
    "luecke_m": N_("Gap between the barriers of neighbouring parts of the track in metres."),
    "von_s": N_("Start of the section in metres along your input line from its first point."),
    "bis_s": N_("End of the section in metres along your input line from its first point."),
    "suchbereich_anteil": N_("How far a sector boundary may move from a third of the lap to find a straight, as a share of the"
                             " lap."),
    "kruemmung_gerade": N_("A stretch counts as a straight below this curvature (1/radius). 0.0014 = radius 700 m."),
    "mindestlaenge_m": N_("Shortest straight that gets an automatic DRS zone, in metres."),
    "erkennung_vor_m": N_("DRS detection point this many metres before the straight begins."),
    "aktivierung_nach_m": N_("DRS can be opened this many metres after the straight begins."),
    "ende_vor_m": N_("The DRS zone ends this many metres before the end of the straight."),
    "mindestwinkel_grad": N_("A bend must turn at least this many degrees to count as a corner."),
    "zusammenfassen_m": N_("Bends in the same direction with a shorter gap between them count as one corner, in metres."),
    "erkennung_m": N_("DRS detection point in metres from the finish line in driving direction."),
    "aktivierung_m": N_("Where DRS may be opened, in metres from the finish line."),
    "ende_m": N_("Where the DRS zone ends, in metres from the finish line."),
    "von_m": N_("Where the Straight Mode zone starts, in metres from the finish line."),
    "bis_m": N_("Where the Straight Mode zone ends, in metres from the finish line."),
    "partial": N_("Yes = the zone also gets a partial part as on the game's tracks, from Partial starts after to "
                  "the end of the zone."),
    "partial_versatz_m": N_("The partial part starts this many metres after the zone start (game tracks: 60 m)."),
    "uebergang.art": N_("Clothoid transition at the start and end of this segment: auto = the rule under Centreline, "
                        "on or off."),
    "uebergang.laenge_m": N_("Fixed length of the transition in metres; empty = from the rule under Centreline."),
    "gebaeude_modell": N_("Where the garages come from: traeger = the garage modules of the base package (team "
                          "colours, boards, pit wall stands), generiert = plain concrete shells of the generator."),
    "min_abbau_kmh": N_("A corner gets boards when the car loses at least this much speed in its braking zone."),
    "abstaende_m": N_("Which boards are used, in metres before the corner (50, 100, 150, 200, 250)."),
    "rand_m": N_("Distance of the boards from the track edge in metres, at most up to 1.2 m before the barrier."),
    "schritt_m": N_("Spacing of the points of the racing line optimisation in metres."),
    "sicherheitsabstand_m": N_("On the racing line the car's centre stays at least this far from the road edge, in metres."),
    "kruemmung_glaettung_m": N_("Smoothing of the racing line's curvature in metres."),
    "iterationen": N_("How often the racing line is optimised again around the previous result. 1 = simple, default 15."),
    "iterationen_toleranz_m": N_("Stops early when the racing line moves less than this, in metres."),
    "feine_rueckprojektion": N_("Yes = the racing line is projected back onto the track precisely, without clipping (recommended,"
                                " default)."),
    "kruemmung_max": N_("Optional upper limit for the racing line's curvature (1/radius). Empty = off."),
    "mindestzeit": N_("Yes = refines the racing line corner by corner and keeps a change only if the lap gets faster."),
    "mindestzeit_fahrzeug": N_("Car model used to judge the lap time in this refinement. The default is calibrated on the game's"
                               " AI."),
    "uebergaenge.aktiv": N_("Yes = curvature grows evenly between straights and arcs (clothoids) instead of jumping. Can be "
                            "changed per segment."),
    "uebergaenge.laenge_m": N_("Fixed length of all transitions in metres. Empty = from the radius (A = factor × R)."),
    "uebergaenge.a_faktor": N_("Clothoid parameter A as a share of the smallest radius. Larger = longer transitions."),
    "uebergaenge.min_laenge_m": N_("Shortest automatic transition in metres."),
    "uebergaenge.max_laenge_m": N_("Longest automatic transition in metres."),
    "uebergaenge.max_anteil": N_("A transition takes at most this share of the shorter neighbouring segment."),
}


LABELS = {
    "x": N_("X · m"), "y": N_("Height Y · m"), "z": N_("Z · m"), "hoehe": N_("Height · m"),
    "typ": N_("Segment type"), "laenge": N_("Length · m"), "radius": N_("Radius · m"), "winkel": N_("Angle · °"),
    "richtung": N_("Corner direction"), "radius_anfang": N_("Start radius · m"), "radius_ende": N_("End radius · m"),
    "hoehe_ende": N_("End height · m"), "steigung_prozent": N_("Gradient · %"), "name": N_("Name"),
    "breite": N_("Total width · m"), "breite_links": N_("Half-width left · m"), "breite_rechts": N_("Half-width right · m"),
    "asymmetrisch": N_("Asymmetric width"), "ecke_radius_m": N_("Corner radius · m (empty = smooth)"),
    "querneigung_grad": N_("Banking · ° (+ = left higher)"), "uebergang_m": N_("Transition · m"),
    "randlinie_breite": N_("Edge line · m"), "abtastung_m": N_("Sampling · m"), "glaettung_m": N_("Smoothing · m"),
    "hoehen_glaettung_m": N_("Height smoothing · m"), "hoehe_monoton": N_("Height without overshoot"),
    "schliessen": N_("Closing gap"),
    "max_schliessfehler_m": N_("Max. closing error · m"), "umkehren": N_("Reverse direction"),
    "s": N_("Start/finish from input origin · m"), "punkt": N_("Start/finish at point [X,Z]"), "linienbreite": N_("Finish line width · m"),
    "aktiv": N_("Active"), "mitfuehren": N_("Move base package cameras to this track"),
    "verschiebung_m": N_("Shift along the track · m"), "seitlich_m": N_("Cameras further out · m"),
    "hoehe_m": N_("Cameras higher · m"), "seite": N_("Side in driving direction"), "einfahrt_vor_start_m": N_("Entry before finish · m"),
    "ausfahrt_nach_start_m": N_("Exit after finish · m"), "abstand_fahrbahn": N_("Distance to track · m"),
    "anlauf_m": N_("Run-up · m"), "einfahrt_spur_m": N_("AI entry merge before boundary · m"),
    "pit_entry_boundary_m": N_("Pit entry boundary length · m"),
    "limiter_release_m": N_("Pit speed release line before exit · m"),
    "limiter_start_m": N_("Speed limit starts after pit entry start · m"),
    "pit_exit_boundary_m": N_("Pit exit boundary length · m"),
    "verlauf": N_("Distance to track along the pit lane [[m, m], …]"),
    "randstein": N_("Kerbs"), "kiesbett": N_("Gravel bed"), "bremsmarker": N_("Distance boards"),
    "dicke_m": N_("Deck thickness · m"), "lichte_hoehe_m": N_("Clearance below · m"),
    "schulter_m": N_("Barrier on the bridge from the road edge · m"), "verjuengung": N_("Barrier taper (1 : x)"),
    "boeschung_grad": N_("Abutment slope · °"),
    "ki_faktor": N_("AI corner speed factor"),
    "poller": N_("Bollards (number)"), "poller_seite": N_("Bollard side"),
    "ausfahrt_spur_m": N_("AI exit merge after boundary · m"),
    "hinter_box_m": N_("Behind pit boxes · m"), "boxen": N_("Number of pit boxes"),
    "box_abstand_m": N_("Pit box spacing · m"), "tempolimit_kmh": N_("Speed limit · km/h"),
    "mauer_hoehe": N_("Pit wall height · m"), "mauer_dicke": N_("Pit wall thickness · m"), "mauer_abstand_m": N_("Pit wall distance · m"),
    "linien": N_("Lines (speed limit, pit entry/exit)"), "linie_breite_m": N_("Line width · m"),
    "gebaeude": N_("Garage building"), "gebaeude_tiefe_m": N_("Garage depth · m"), "gebaeude_hoehe_m": N_("Garage height · m"),
    "gebaeude_wand_m": N_("Garage wall · m"),
    "anzahl": N_("Count"), "abstand_m": N_("Slot spacing · m"), "abstand_pole_m": N_("Pole behind finish · m"),
    "pole_seite": N_("Pole side"), "seitenversatz_m": N_("Lateral offset · m"), "fahrzeuglaenge_m": N_("Car length · m"),
    "startboxen": N_("Grid boxes on the asphalt"),
    "spur_versatz_m": N_("Pit line offset towards the track · m"), "spur_halbbreite_m": N_("Pit lane half width · m"),
    "kruemmung_schwelle": N_("Curvature threshold · 1/m"), "vorlauf_m": N_("Lead-in · m"), "nachlauf_m": N_("Run-out · m"),
    "aussen_nachlauf_m": N_("Outer run-out · m"), "rampe_m": N_("Ramp · m"),
    "profil_hoehe_m": N_("Kerb height (profile) · m"), "enden": N_("Kerb end pieces (white, rounded)"),
    "tief_breite_m": N_("Negative kerb width · m"), "tief_m": N_("Negative kerb depth · m"), "abstand": N_(("Distance from the track "
                                                                                             "edge · m")),
    "dicke": N_("Thickness · m"), "mindestabstand": N_("Minimum distance · m"), "luecke_m": N_("Gap · m"),
    "von_s": N_("From input s · m"), "bis_s": N_("To input s · m"), "richtung_grad": N_("Start direction · °"),
    "suchbereich_anteil": N_("Sector search range · share"), "kruemmung_gerade": N_("Straight curvature · 1/m"),
    "mindestlaenge_m": N_("Minimum length · m"), "erkennung_vor_m": N_("DRS detection before · m"),
    "aktivierung_nach_m": N_("DRS activation after · m"), "ende_vor_m": N_("DRS end before · m"),
    "mindestwinkel_grad": N_("Minimum angle · °"), "zusammenfassen_m": N_("Merge · m"),
    "approximation_m": N_("Smoothing approximation · σ m (0 = off, 6–8 recommended)"),
    "erkennung_m": N_("Detection point · m from finish"), "aktivierung_m": N_("DRS open from · m from finish"),
    "ende_m": N_("DRS open until · m from finish"), "von_m": N_("Straight Mode from · m from finish"), "bis_m": N_(("Straight Mode until · m "
                                                                                                         "from finish")),
    "partial": N_("Partial zone"), "partial_versatz_m": N_("Partial starts after · m"),
    "uebergang.art": N_("Clothoid transition"), "uebergang.laenge_m": N_("Transition length · m (empty = automatic)"),
    "gebaeude_modell": N_("Garage model"),
    "min_abbau_kmh": N_("Boards from speed loss · km/h"), "abstaende_m": N_("Boards · m before the corner"),
    "rand_m": N_("Distance from the track edge · m"),
    "schritt_m": N_("Sample spacing · m"), "sicherheitsabstand_m": N_("Distance car centre – edge · m"),
    "randstein_nutzen": N_("AI uses kerbs (share 0–1)"), "farbe": N_("Stripe colour"),
    "kruemmung_glaettung_m": N_("Curvature smoothing · m"), "iterationen": N_("Iterations (1 = simple)"),
    "iterationen_toleranz_m": N_("Stop when shift < m"), "feine_rueckprojektion": N_("Fine back-projection"),
    "kruemmung_max": N_("Curvature limit · 1/m (empty = off)"), "mindestzeit": N_(("Minimum-time refinement (apex "
                                                                                  "search)")),
    "mindestzeit_fahrzeug": N_("Car used for evaluation"),
    "uebergaenge.aktiv": N_("Clothoid transitions"), "uebergaenge.laenge_m": N_("Transition fixed length · m"),
    "uebergaenge.a_faktor": N_("Transition A = factor · R"), "uebergaenge.min_laenge_m": N_("Transition min. · m"),
    "uebergaenge.max_laenge_m": N_("Transition max. · m"), "uebergaenge.max_anteil": N_(("Transition max. share of "
                                                                                       "segment")),
}

# Fahrbahnbreite (wie strecke.definition.STANDARD; gilt, solange keine Vorschau geladen ist)
ROAD_WIDTH = 12.0
# Standard der Klothoiden-Übergänge (wie strecke.definition.STANDARD; gilt, solange keine Vorschau geladen ist)
TRANSITION_DEFAULTS = {"aktiv": False, "laenge_m": None, "a_faktor": 0.5, "min_laenge_m": 20.0,
                       "max_laenge_m": 150.0, "max_anteil": 0.4}

# Listen-Eigenschaften: Pfad in der Definition, Felder, Beschriftung je Eintrag, Knöpfe
LISTS = {
    "sections": {"path": ("fahrbahn", "abschnitte"),
                 "keys": ["von_s", "bis_s", "breite", "breite_links", "breite_rechts", "querneigung_grad"],
                 "title": lambda i, z: f"{i + 1} · {z.get('von_s', 0)}–{z.get('bis_s', 0)} m",
                 "add": N_("Section +"), "remove": N_("Section −"), "noun": N_("section profile")},
    "drs_zonen": {"path": ("drs", "zonen"), "keys": ["erkennung_m", "aktivierung_m", "ende_m"],
                  "title": lambda i, z: f"DRS {i + 1} · {z.get('aktivierung_m', 0):.0f}–{z.get('ende_m', 0):.0f} m",
                  "add": N_("DRS zone +"), "remove": N_("DRS zone −"), "noun": N_("DRS zone")},
    "xmode_zonen": {"path": ("x_mode", "zonen"), "keys": ["von_m", "bis_m", "partial", "partial_versatz_m"],
                    "title": lambda i, z: f"Straight Mode {i + 1} · {z.get('von_m', 0):.0f}–{z.get('bis_m', 0):.0f} m",
                    "add": N_("Straight Mode +"), "remove": N_("Straight Mode −"), "noun": N_("Straight Mode zone")},
}
ZONE_CATEGORY = {"drs": "drs_zonen", "xmode": "xmode_zonen"}

#: Werkzeugtasten (Karte, Menü „Map“, fensterweit): Taste → Werkzeug, Reihenfolge wie in der Leiste
TOOL_KEYS_MODES = (("auswahl", "V"), ("punkte", "P"), ("umgebung", "U"), ("streuen", "B"), ("nachzeichnen", "N"),
                   ("kameras", "K"))
TOOL_KEYS = {getattr(Qt, "Key_" + taste): mode for mode, taste in TOOL_KEYS_MODES}
#: Spielweltversatz der Beispielstrecke (Werkzeugkasten ``platzierung.STANDARD_VERSATZ``, so im Spiel gefahren).
#: Ohne ihn öffnete „View example“ mit [0, 0, 0] und scheiterte an KO-02 (UX E1, 2.12.2026).
EXAMPLE_OFFSET = [-591.0, 0.0, -473.0]
#: Mindestbreite der rechten Spalte beim Aufteilen nach Anteilen: Inhalt 300 px (L14) plus senkrechter Rollbalken
RIGHT_COLUMN_MIN = 320
#: Gespeicherte Teilergrößen mit breiterer Eigenschaftenspalte gelten als Fehlstand (maximierter Start bis 1.1.1)
RECHTS_MAX_ANTEIL = 0.45
#: Fahrlinienlauf (Ideallinie) höchstens so lange, dann Abbruch mit Meldung (s); üblich sind 20–60 s
ANALYSE_GRENZE_S = 600
#: Stufen der Meldungen (deutsche Werte aus dem Werkzeugkasten; angezeigt wird ``level_text(stufe)``, UX T8)
ISSUE_LEVELS = list(LEVEL_NAMES)
#: Prüfstufen des Werkzeugkastens (Bericht „stufen“, Meldung „stufe“)
#: Eingabegrenze der Querneigung in Grad (wie das Querneigungsfeld)
BANK_LIMIT = neigung.MAX_GRAD
CHECK_STAGES = [N_("eingabe"), N_("generator"), N_("profil"), N_("logik"), N_("bau"), N_("paket"), N_("Eingabe")]


def issue_order(issue):
    """Reihenfolge der Prüfliste: Fehler, Warnungen, Hinweise, nicht geprüft; je Stufe ohne Ort zuerst, dann
    nach Station."""
    location = issue.get("ort") or {}
    station = location.get("station_m", issue.get("s"))
    known = isinstance(station, (int, float))
    return ({"Fehler": 0, "Warnung": 1, "Hinweis": 2}.get(issue.get("level"), 3), known, station if known else 0)


def german_numbers(text):
    """Dezimalpunkt in Zahlen von Werkzeugmeldungen als Komma anzeigen („989.0 m“ → „989,0 m“); englisch unverändert."""
    from .meldungen_ui import deutsche_zahlen
    return deutsche_zahlen(text)


def lap_text(seconds):
    """Rundenzeit „1:44,7“ (englisch „1:44.7“)."""
    minutes, rest = divmod(float(seconds), 60.0)
    text = f"{int(minutes)}:{rest:04.1f}"
    return text.replace(".", ",") if sprache() == "de" else text


def value_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    simple = edit_text(value)
    return simple if simple is not None else json.dumps(value, ensure_ascii=False)


def field_tip(key, category=None):
    """Erklärtext eines Eigenschaftsfelds: zuerst „Kategorie.Feld“ (gleicher Schlüssel, andere Bedeutung, z. B. breite
    der Fahrbahn oder der Boxengasse), sonst „Feld“; None ohne Text."""
    if category and "%s.%s" % (category, key) in FIELD_TIPS:
        return FIELD_TIPS["%s.%s" % (category, key)]
    return FIELD_TIPS.get(key)


#: Felder mit besserer Eingabe als die Tabelle (UX P5, 2.12.2026): Verlauf der Boxengasse im Diagramm, fester
#: Zielpunkt über den Stationscursor
HIDDEN_FIELDS = {"boxengasse": {"verlauf"}, "start_ziel": {"punkt"}}
#: Grundwerte je Kategorie (UX A10, 2.12.2026): stehen oben, der Rest ist eingeklappte Feinabstimmung
BASIC_FIELDS = {
    "boxengasse": ("aktiv", "seite", "einfahrt_vor_start_m", "ausfahrt_nach_start_m", "abstand_fahrbahn", "boxen",
                   "tempolimit_kmh", "breite", "gebaeude", "linien"),
    "mittellinie": ("glaettung_m", "approximation_m", "hoehen_glaettung_m", "hoehe_monoton", "uebergaenge.aktiv",
                    "uebergaenge.laenge_m"),
    "randstein": ("breite", "farbe", "profil_hoehe_m", "enden", "kruemmung_schwelle"),
    "ideallinie": ("sicherheitsabstand_m", "randstein_nutzen", "mindestzeit"),
}


def split_basic(category, entries):
    """(Einträge mit Grundwerten zuerst, Zeilen der Feinabstimmung); ohne Aufteilung (Einträge, [])."""
    basic = BASIC_FIELDS.get(category)
    if not basic:
        return entries, []
    order = {key: i for i, key in enumerate(basic)}
    grund = sorted((e for e in entries if e[0] in order), key=lambda e: order[e[0]])
    fein = [e for e in entries if e[0] not in order]
    if not grund or not fein:
        return entries, []
    return grund + fein, list(range(len(grund), len(grund) + len(fein)))


def transition_fields(wert):
    """Übergang eines Segments als (Auswahl, Länge) für die Tabelle (UX P5): None → (None, None), also „auto“ nach der
    Regel der Mittellinie; True → („an“, None); False → („aus“, None); Zahl oder {anfang, ende} → („an“, Wert)."""
    if wert is None:
        return None, None
    if wert is False:
        return "aus", None
    if wert is True:
        return "an", None
    return "an", wert


def transition_value(art, laenge):
    """Rückweg zu ``uebergang``: „aus“ → False, Länge → Länge, „an“ → True, sonst None (Regel der Mittellinie)."""
    if art == "aus":
        return False
    if laenge is not None:
        return laenge
    if art == "an":
        return True
    return None


def parse_bool(text):
    word = text.strip().lower()
    if word not in BOOL_WORDS:
        raise ValueError(tr("Please choose yes or no."))
    return BOOL_WORDS[word]


def parse_value(text, template, key):
    text = text.strip()
    if not text:
        return None
    if key in CHOICES:
        return choice_value(key, text)
    if isinstance(template, str) or key in ("typ", "name", "richtung", "seite", "pole_seite", "schliessen"):
        return text
    if isinstance(template, (dict, list)) or key in ("punkt", "verlauf"):
        return json.loads(text)
    if key == "uebergang.laenge_m":
        if text.startswith("{"):
            return json.loads(text)
        number = float(text.replace(",", "."))
        if not math.isfinite(number) or number <= 0:
            raise ValueError(tr("Transition length: a number greater than 0, or empty for automatic."))
        return number
    if key == "uebergang":
        # ja / nein / Länge in m / {"anfang": …, "ende": …}
        if text.lower() in BOOL_WORDS:
            return BOOL_WORDS[text.lower()]
        if text.startswith("{"):
            return json.loads(text)
        number = float(text.replace(",", "."))
        if not math.isfinite(number) or number <= 0:
            raise ValueError(tr("Transition: yes, no, length > 0 or {\"anfang\": …, \"ende\": …}."))
        return number
    if isinstance(template, bool) or key.endswith(".aktiv") or key in ("aktiv", "umkehren", "partial"):
        return parse_bool(text)
    number = float(text.replace(",", "."))
    if not math.isfinite(number):
        raise ValueError(tr("Please enter a finite number."))
    if key == "ecke_radius_m" and number <= 0:
        raise ValueError(tr("The corner radius must be greater than 0 m."))
    if isinstance(template, int) and key in ("anzahl", "boxen", "poller"):
        if number != int(number):
            raise ValueError(tr("Please enter a whole number."))
        return int(number)
    return number


def _outside_slope(ordered, k, step, reach=25.0):
    """Steigung (m/m) neben dem Bereich: vom Punkt k aus mindestens ``reach`` m nach außen (step −1/+1)."""
    n = len(ordered)
    j, travelled = k, 0.0
    while travelled < reach and 0 <= j + step < n:
        j += step
        travelled = abs(ordered[j]["s"] - ordered[k]["s"])
    if j == k or travelled < 1e-6:
        return 0.0
    return (ordered[k]["y"] - ordered[j]["y"]) / (ordered[k]["s"] - ordered[j]["s"])


def smooth_transition(ordered, ka, kb):
    """Sanfter Übergang zwischen den nach Station sortierten Punkten ka (A) und kb (B): kubische Hermite-Kurve über
    der Station, Höhen von A und B bleiben, Endsteigungen = Steigung außerhalb des Bereichs (monoton begrenzt nach
    Fritsch–Carlson, daher kein Über-/Unterschwingen). Rückgabe {Objektindex: Höhe} für die Punkte dazwischen."""
    a, b = ordered[ka], ordered[kb]
    run = b["s"] - a["s"]
    if run <= 1e-6 or kb - ka < 2:
        return {}
    secant = (b["y"] - a["y"]) / run
    def limit(m):
        if secant == 0 or m * secant <= 0:
            return 0.0
        return max(-3 * abs(secant), min(3 * abs(secant), m))
    ma, mb = limit(_outside_slope(ordered, ka, -1)), limit(_outside_slope(ordered, kb, 1))
    out = {}
    for k in range(ka + 1, kb):
        t = (ordered[k]["s"] - a["s"]) / run
        h00, h10, h01, h11 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t, -2 * t**3 + 3 * t**2, t**3 - t**2
        out[ordered[k]["index"]] = h00 * a["y"] + h10 * run * ma + h01 * b["y"] + h11 * run * mb
    return out


def smooth_range(ordered, ka, kb, passes=None):
    """Glätten zwischen ka und kb (Endpunkte fest): wiederholtes 1-2-1-Mitteln, Stärke nach Punktzahl."""
    ys = [n["y"] for n in ordered[ka:kb + 1]]
    for _ in range(passes or max(3, min(40, len(ys)))):
        ys = [ys[0]] + [(ys[i - 1] + 2 * ys[i] + ys[i + 1]) / 4 for i in range(1, len(ys) - 1)] + [ys[-1]]
    return {ordered[ka + i]["index"]: y for i, y in enumerate(ys) if 0 < i < len(ys) - 1}


class PropertyTable(QTableWidget):
    """Nur tatsächlich geänderte Felder schreiben; leeres Feld entfernt eine Vorgabe."""
    def __init__(self):
        super().__init__(0, 2)
        self.setHorizontalHeaderLabels([tr("Property"), tr("Value")])
        self.setItemDelegate(ChoiceDelegate(self))
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                             QAbstractItemView.AnyKeyPressed | QAbstractItemView.SelectedClicked)
        self.setAlternatingRowColors(True)
        # UX L15 (3.12.2026): Bezeichnungen nach Inhalt, aber höchstens so breit, dass die Wertspalte MIN_WERT behält;
        # vorher nahm „Pit entry boundary length · m“ den Platz, die Werte standen als „ri…“, „5…“ da
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.verticalHeader().hide()
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)
        self.entries = []
        self._haken_stand = {}                  # UX P7: letzter Stand der Häkchen je Zeile
        self._haken_aktiv = False
        self.itemChanged.connect(self._haken_geaendert)
        self.setMinimumWidth(300)
        # UX 7b (2.12.2026): so hoch wie die sichtbaren Zeilen (höchstens MAX_HOEHE), nicht über die ganze Spalte
        # gestreckt; Knöpfe und Umschalter stehen direkt darunter, in schmalen Fenstern rollt die Tabelle selbst
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    MAX_HOEHE = 420
    MIN_WERT = 110

    def _spalten_anpassen(self):
        breite = self.viewport().width()
        inhalt = self.sizeHintForColumn(0) if self.rowCount() else 120
        self.setColumnWidth(0, max(90, min(inhalt, breite - self.MIN_WERT)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._spalten_anpassen()

    def sizeHint(self):
        hoehe = (self.horizontalHeader().sizeHint().height() + self.verticalHeader().length()
                 + 2 * self.frameWidth() + 2)
        return QSize(super().sizeHint().width(), max(60, min(hoehe, self.MAX_HOEHE)))

    def populate(self, entries, readonly=False, category=None):
        self.category = category                     # für Erklärtexte je Kategorie (field_tip)
        self.blockSignals(True)
        self.entries = entries
        self._haken_stand = {}
        self.setRowCount(len(entries))
        for row, (key, actual, fallback, label) in enumerate(entries):
            value = actual if actual is not None else fallback
            label_item = QTableWidgetItem(tr(label or LABELS.get(key, key)))
            label_item.setFlags(label_item.flags() & ~Qt.ItemIsEditable)
            tip = field_tip(key, self.category)
            # volle Bezeichnung zuerst: in schmalen Spalten endet sie mit „…“ (UX L15)
            label_item.setToolTip(label_item.text() + "\n" + (tr(tip) + "\n" if tip else "")
                                  + (tr("Custom value") if actual is not None else
                                   tr("Default value (italic) – only saved once you change it"))
                                  + tr("\nField in the definition: {key}", key=key))
            shown = choice_text(value) if key in CHOICES else value_text(value)
            item = QTableWidgetItem(shown)
            item.setData(Qt.UserRole, shown)
            item.setToolTip(tr("Double-click or type to change, Enter applies. Clear the field = restore the default."))
            if actual is None:
                font = item.font()
                font.setItalic(True)
                item.setFont(font)
            if readonly:
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setToolTip(tr("Unknown project version: opened read-only."))
            elif self._ist_jein(key, value):
                # UX P7 (3.12.2026): ein Klick oder die Leertaste schaltet um (vorher Doppelklick, Liste, Wahl, Enter)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if self._ist_ja(shown) else Qt.Unchecked)
                self._haken_stand[row] = self._ist_ja(shown)
                item.setToolTip(tr("Click the box or press Space to switch; clear the field to restore the default."))
            self.setItem(row, 0, label_item)
            self.setItem(row, 1, item)
        self.resizeRowsToContents()
        self._spalten_anpassen()
        self.blockSignals(False)

    @staticmethod
    def _ist_jein(key, value):
        return isinstance(value, bool) or key.endswith(".aktiv") or key in ("aktiv", "umkehren", "partial")

    @staticmethod
    def _ist_ja(text):
        return str(text).strip().casefold() in {w for w, wert in BOOL_WORDS.items() if wert} | {tr("yes").casefold()}

    def _haken_geaendert(self, item):
        """Häkchen und Text „yes/no“ gleich halten: Klick aufs Häkchen ändert den Text (das übernimmt
        ``cellChanged``), eine Wahl in der Klappliste setzt das Häkchen nach."""
        if self._haken_aktiv or item.column() != 1 or not item.flags() & Qt.ItemIsUserCheckable:
            return
        self._haken_aktiv = True
        try:
            row, haken = item.row(), item.checkState() == Qt.Checked
            if haken != self._haken_stand.get(row, haken):
                self._haken_stand[row] = haken
                item.setText(tr("yes") if haken else tr("no"))
            elif item.text().strip() and self._ist_ja(item.text()) != haken:
                self._haken_stand[row] = self._ist_ja(item.text())
                item.setCheckState(Qt.Checked if self._haken_stand[row] else Qt.Unchecked)
        finally:
            self._haken_aktiv = False

    def pending(self):
        return any(self.item(row, 1).text() != self.item(row, 1).data(Qt.UserRole) for row in range(len(self.entries)))

    def changes(self):
        changes = {}
        for row, (key, actual, fallback, label) in enumerate(self.entries):
            item = self.item(row, 1)
            if item.text() != item.data(Qt.UserRole):
                template = actual if actual is not None else fallback
                changes[key] = parse_value(item.text(), 0. if template == "—" else template, key)
        return changes


class StatusZeile(QLabel):
    """Statuszeile unten: der ganze Text steht auch im Tooltip (lange Texte werden umbrochen oder abgeschnitten), und
    es bleibt kein Tooltip eines älteren Textes stehen (UX L20, 3.12.2026)."""

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)


class MainWindow(QMainWindow):
    def __init__(self, project=None, auto_preview=True):
        super().__init__()
        ensure_fonts(QApplication.instance())
        self.document = Document(project)
        self.preview = None
        self.preview_revision = -1
        self.job = None
        self.build_dialog = None
        self.check_generator = False
        self.validation_issues = []
        self.build_issues = []
        self.validation_report = {}
        self.preview_pending = False
        self.defaults = {}
        self.loading_list = False
        self.fit_after_preview = True
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(400)
        self.preview_timer.timeout.connect(self.request_preview)
        # Fahrlinienlauf (voller Generator + Prüfung) im Hintergrund; Ergebnis je Definitionsstand zwischengespeichert
        # und von „Prüfen“ und der Vorabprüfung des Baus wiederverwendet.
        self.analysis = None
        self.netz_3d = None          # Netz der letzten Fahrlinie für die 3D-Ansicht (ansicht3d.netz_datei)
        self.ansicht_3d = None
        self.arbeitsbereich = "alles"   # Arbeitsbereich (arbeitsbereiche.py); Tests behalten die alte Aufteilung
        self.bereich_stand = None
        self._bereich_wechsel = False
        self.analysis_key = None
        self.analysis_job = None
        self.analysis_job_key = None
        self.check_cache = {}
        self.auto_analysis = auto_preview      # Tests ohne Automatik starten keinen Generatorlauf
        self.analysis_timer = QTimer(self)
        self.analysis_timer.setSingleShot(True)
        self.analysis_timer.setInterval(1500)
        self.analysis_timer.timeout.connect(self.request_analysis)
        # Laufzeit des Fahrlinienlaufs (Forum 11.12.2026: „calculating without finishing, 2 hours“): Uhr im Hinweis,
        # nach ANALYSE_GRENZE_S Abbruch mit Meldung und Eintrag im Fehlerprotokoll statt endlos „Calculating …“
        self.analysis_uhr = QTimer(self)
        self.analysis_uhr.setInterval(1000)
        self.analysis_uhr.timeout.connect(self._analysis_tick)
        self._analysis_start = None
        self._analysis_abgebrochen = None
        # Ein-/Ausblenden (Menü Ansicht), Autosicherung, zuletzt geöffnete Projekte
        self.view_state = ansicht.load_state()
        if not auto_preview:
            self.view_state["fahrlinie_auto"] = False      # Tests/Skripte ohne Automatik: kein Generatorlauf
        self.feature_actions, self.feature_checks = {}, {}
        self.view_dialog = None
        self.bank_feature = True
        self.welcome_feature = True
        self.interactive = auto_preview
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(60_000)
        self.autosave_timer.timeout.connect(self.autosave)
        # Umgebung: Katalog (einmal je Fenster geladen, bleibt beim Sprachwechsel), Prüfmeldungen UMG_*, Arbeitsprozesse
        self.env_catalog = None
        self.env_issues = []
        self.env_job = self.env_preview_job = self.env_check_job = None
        self.model_job, self.model_select_after = None, None
        # Kameras des Trägers (spiel_kameras.lage_aus_traeger, einmal je Träger im Arbeitsprozess geladen)
        self.camera_lage, self.camera_lage_path, self.camera_job, self.camera_error = None, None, None, None
        self.camera_groups = []
        self.env_preview_wanted = None
        self.env_preview_paths = {}
        self.env_check_timer = QTimer(self)
        self.env_check_timer.setSingleShot(True)
        self.env_check_timer.setInterval(700)
        self.env_check_timer.timeout.connect(self.request_env_check)
        # Bildvorlage (Werkzeug Nachzeichnen): bleibt beim Sprachwechsel bestehen, Karte und Seitenleiste werden neu verbunden
        self.werkzeug_bild = Nachzeichner(self.document, self)
        self.werkzeug_bild.geaendert.connect(lambda: self.map.viewport().update())
        self.livemap = LiveMap(self.document, self)
        self.livemap.changed.connect(self._livemap_refresh)
        self.werkzeug_bild.massstab_gemessen.connect(self._massstab_gemessen)
        self.resize(1440, 940)
        self.setMinimumSize(1100, 720)
        self._build_ui()
        self.document.changed.connect(self._changed)
        self.document.selection_changed.connect(self._selection_changed)
        self.document.env_selection_changed.connect(self._env_selection_changed)
        self.document.undo.cleanChanged.connect(self._title)
        self._after_build()
        self.map.fit_track()
        self._remember_current()
        self._report_grid_migration()
        if auto_preview:
            self.autosave_timer.start()
            QTimer.singleShot(0, self.offer_recovery)
            QTimer.singleShot(0, self.request_preview)

    def _after_build(self):
        """Frisch aufgebaute Bedienelemente mit dem Dokument und den Ansichtsschaltern füllen."""
        self.werkzeug_bild.sync()       # Bild der Vorlage laden (Start mit Projekt: sonst erst nach der ersten Änderung)
        self._refresh_objects()
        self._refresh_properties()
        self.set_theme(self.document.project.manifest.get("thema", "dunkel"))
        self._title()
        self.map.rebuild()
        self._show_input_profiles()
        self.set_mode("auswahl", focus=False)
        for key, value in self.view_state.items():
            self.apply_feature(key, value, save=False)
        self._restore_layout()
        self._apply_env_catalog()
        self._refresh_env_panel()
        if self.bereich_stand is not None:                     # nach dem Sprachwechsel
            self.set_workspace(self.arbeitsbereich, merken=False)
        elif self.interactive:
            self.set_workspace(arbeitsbereiche.aktiv_laden(), merken=False)

    def action(self, menu, title, callback, shortcut=None):
        action = QAction(title, self)
        action.triggered.connect(callback)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        menu.addAction(action)
        return action

    def _build_ui(self):
        # UX A2 (Paket 8, 3.12.2026): Project enthält nur Dateibefehle, ein Öffnen-Befehl; Bildvorlage → Map,
        # Live-Karte → View, Projektordner öffnen → Tools ▸ Advanced
        file_menu = self.menuBar().addMenu(tr("&Project"))
        self.action(file_menu, tr("New"), self.new_project, "Ctrl+N")
        self.action(file_menu, tr("New from template …"), self.new_from_template)
        self.action(file_menu, tr("Generate suggestion …"), self.new_from_suggestion)
        file_menu.addSeparator()
        self.action(file_menu, tr("Open project …"), self.open_dialog, "Ctrl+O")
        self.recent_menu = file_menu.addMenu(tr("Recently opened"))
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        file_menu.addSeparator()
        self.action(file_menu, tr("Save"), self.save_project, "Ctrl+S")
        self.action(file_menu, tr("Save as …"), lambda: self.save_project(True), "Ctrl+Shift+S")
        file_menu.addSeparator()
        self.action(file_menu, tr("Exit"), self.close, "Alt+F4")
        edit_menu = self.menuBar().addMenu(tr("&Edit"))
        undo = self.document.undo.createUndoAction(self, tr("Undo"))
        undo.setShortcut(QKeySequence("Ctrl+Z"))
        redo = self.document.undo.createRedoAction(self, tr("Redo"))
        redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        undo.setToolTip(tr("No change to undo yet."))
        redo.setToolTip(tr("No undone change to redo yet."))
        self.undo_action, self.redo_action = undo, redo
        undo.changed.connect(self._history_status)
        redo.changed.connect(self._history_status)
        edit_menu.addActions([undo, redo])
        edit_menu.addSeparator()
        # Kopieren/Einfügen von Streckenpunkten (Issue #2); Kürzel nur in der Karte, Textfelder kopieren wie gewohnt
        self.clip_actions = [
            self.action(edit_menu, tr("Copy points"), self.copy_points, "Ctrl+C"),
            self.action(edit_menu, tr("Cut points"), self.cut_points, "Ctrl+X"),
            self.action(edit_menu, tr("Paste points"), self.paste_points, "Ctrl+V"),
        ]
        self.action(edit_menu, tr("Open lap here"), self.open_here)
        self.action(edit_menu, tr("Reverse order of selection"), self.reverse_selection)
        self.action(edit_menu, tr("Cut overlap"), self.cut_overhang)
        edit_menu.addSeparator()
        self.action(edit_menu, tr("Make corner (straight lines, fixed radius)"), self.make_corner)
        self.action(edit_menu, tr("Make smooth (remove corner)"), self.make_smooth)
        self.action(edit_menu, tr("Align to line"), self.align_to_line)
        edit_menu.addSeparator()
        self.action(edit_menu, tr("Scale track …"), self.scale_track)
        self.switch_action = self.action(edit_menu, tr("Straight ↔ arc"), self.document.switch_segment)
        self.convert_action = self.action(edit_menu, tr("Convert to control points"), self.convert_to_points)
        edit_menu.addSeparator()
        self.action(edit_menu, tr("Banking: all corners automatically"), lambda: self.auto_bank(self.bank_panel.amount.value() or 4.0))
        self.action(edit_menu, tr("Banking: whole track flat"), self.flatten_bank)
        view_menu = self.menuBar().addMenu(tr("&View"))
        bereich_menu = view_menu.addMenu(tr("Workspace"))
        self.bereich_actions = {}
        bereich_gruppe = QActionGroup(self)
        bereich_gruppe.setExclusive(True)
        for nummer, key in enumerate(arbeitsbereiche.SCHLUESSEL, 1):
            a = QAction(tr(arbeitsbereiche.NAMEN[key]), self)
            a.setCheckable(True)
            a.setChecked(key == self.arbeitsbereich)
            a.setShortcut(QKeySequence(f"Ctrl+{nummer}"))
            a.setToolTip(tr(arbeitsbereiche.BESCHREIBUNG[key]))
            a.triggered.connect(lambda _c=False, key=key: self.set_workspace(key))
            bereich_gruppe.addAction(a)
            bereich_menu.addAction(a)
            self.bereich_actions[key] = a
        bereich_menu.addSeparator()
        self.action(bereich_menu, tr("Reset this workspace"), self.reset_workspace)
        view_menu.addSeparator()
        for group in ansicht.GROUPS:
            submenu = view_menu.addMenu(tr(group))
            for key, g, label, tip, _ in ansicht.FEATURES:
                if g != group:
                    continue
                action = QAction(tr(label), self)
                action.setCheckable(True)
                action.setChecked(self.view_state.get(key, True))
                action.setToolTip(tr(tip) if tip else "")
                action.toggled.connect(lambda on, key=key: self.apply_feature(key, on))
                submenu.addAction(action)
                self.feature_actions[key] = action
        view_menu.addSeparator()
        self.action(view_menu, tr("Customise view …"), self.open_view_dialog, "Ctrl+Shift+A")
        self.action(view_menu, tr("Show everything"), self.show_all_features)
        self.action(view_menu, tr("Maximise / restore lower area"), self.toggle_results_maximized, "Ctrl+M")
        self.action(view_menu, tr("3D view in its own window …"), self.open_3d_view, "Ctrl+Shift+3")
        self.action(view_menu, tr("Live map …"), self.open_livemap)
        view_menu.addSeparator()
        self.language_menu = view_menu.addMenu(tr("Sprache / Language"))
        self.language_actions = {}
        language_group = QActionGroup(self)
        language_group.setExclusive(True)
        for code, title in SPRACHEN.items():
            action = QAction(title, self)
            action.setCheckable(True)
            action.setChecked(code == sprache())
            action.triggered.connect(lambda checked=False, code=code: self.change_language(code))
            language_group.addAction(action)
            self.language_menu.addAction(action)
            self.language_actions[code] = action
        # UX A8 (Paket 8, 3.12.2026): Tools = tägliche Arbeit und Pflege; Einrichtung im Dialog Settings,
        # Projekt- und Entwicklerbefehle unter Advanced (vorher 12 Einträge aus vier Welten)
        tools = self.menuBar().addMenu(tr("&Tools"))
        self.action(tools, tr("Check current draft"), self.request_check, "Ctrl+Return")
        self.action(tools, tr("Build / package …"), self.open_build)
        self.action(tools, tr("Playtest log …"), self.open_playtests)
        self.action(tools, tr("Swofty add-ons …"), self.open_swofty_addons)
        tools.addSeparator()
        self.action(tools, tr("Clean up old builds …"), self.open_cleanup)
        tools.addSeparator()
        self.action(tools, tr("Settings …"), self.open_settings, "Ctrl+,")
        advanced = tools.addMenu(tr("Advanced"))
        self.action(advanced, tr("Open project folder …"), self.open_folder_dialog)
        self.action(advanced, tr("Set game world offset …"), self.choose_shift)
        self.action(advanced, tr("Choose toolkit …"), self.choose_toolkit)
        self.action(advanced, tr("Open generator output read-only …"), self.open_output)
        help_menu = self.menuBar().addMenu(tr("&Help"))
        self.action(help_menu, tr("How to use"), self.show_help, "F1")
        help_menu.addSeparator()
        self.action(help_menu, tr("What's new …"), self.show_whats_new)
        self.action(help_menu, tr("Check for updates …"), self.check_for_updates)
        toolbar = QToolBar(tr("Design"), self)
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        toolbar.setIconSize(QSize(18, 18))
        self.addToolBar(toolbar)
        self.toolbar = toolbar

        def tool(text, glyph, callback, tip, shortcut_text=""):
            action = QAction(icon(glyph), text, self)
            action.triggered.connect(callback)
            action.setToolTip(f"{tip}  ({shortcut_text})" if shortcut_text else tip)
            toolbar.addAction(action)
            return action
        group = QActionGroup(self)
        group.setExclusive(True)
        self.mode_actions = {}
        for name, mode, glyph, tip, key in ((tr("Select"), "auswahl", "auswahl", tr("Select, drag, rotate"), "V"),
                                            (tr("Points"), "punkte", "punkte", tr(("Click into the map sets a control "
                                                                                   "point")), "P"),
                                            (tr("Place"), "umgebung", "umgebung",
                                             tr("Place, select and move trees, buildings … from the catalogue"), "U"),
                                            (tr("Plant"), "streuen", "streuen",
                                             tr("Plant an area (rectangle or brush) with trees and bushes"), "B"),
                                            (tr("Trace"), "nachzeichnen", "bild",
                                             tr("Trace the track on a reference image (map screenshot)"), "N"),
                                            (tr("Cameras"), "kameras", "kamera",
                                             tr("Replay cameras and their trigger zones: show, drag, calculate "
                                                "automatically"), "K")):
            action = QAction(icon(glyph), name, self)
            action.setCheckable(True)
            action.setChecked(mode == "auswahl")
            action.setToolTip(f"{tip}  ({key})")
            action.triggered.connect(lambda checked=False, mode=mode: self.set_mode(mode))
            group.addAction(action)
            self.mode_actions[mode] = action
            toolbar.addAction(action)
        self._trenner_runde = toolbar.addSeparator()
        # Leiste: nur „Close lap“, solange die Runde offen ist; Öffnen/Schließen immer im Menü Edit (UX E4, 2.12.2026:
        # „Open lap“ stand sonst dauerhaft neben Undo und trennt eine fertige Runde auf)
        self.close_tool = tool(tr("Close lap"), "runde", self.toggle_closed, "")
        toolbar.widgetForAction(self.close_tool).setObjectName("runde")
        self.close_action = QAction(icon("runde"), tr("Close lap"), self)
        self.close_action.triggered.connect(self.toggle_closed)
        self._runde_erlaubt = True
        toolbar.addSeparator()
        undo.setIcon(icon("undo"))
        redo.setIcon(icon("redo"))
        toolbar.addActions([undo, redo])
        compact = Qt.ToolButtonIconOnly if has_icons() else Qt.ToolButtonTextOnly
        for action in (undo, redo):
            toolbar.widgetForAction(action).setToolButtonStyle(compact)
        toolbar.addSeparator()
        fit = tool(tr("Fit"), "einpassen", lambda: self.map.fit_track(), tr("Show whole track"), tr("Home"))
        zoom_in = tool(tr("Zoom in"), "zoom_in", lambda: self.map.zoom_step(1), tr("Zoom into the map"), tr("Mouse wheel"))
        zoom_out = tool(tr("Zoom out"), "zoom_out", lambda: self.map.zoom_step(-1), tr("Zoom out of the map"), tr("Mouse wheel"))
        # Zoomen geht mit dem Mausrad und der Zoomleiste der Karte: im Menü statt in der Werkzeugleiste
        for action in (zoom_in, zoom_out):
            toolbar.removeAction(action)
        zoom_in.setShortcut(QKeySequence.ZoomIn)
        zoom_out.setShortcut(QKeySequence.ZoomOut)
        # Menü „Map“ (UX A4, 2.12.2026): alle Werkzeuge mit ihrer Taste, auch wenn die Leiste sie im Arbeitsbereich
        # nicht zeigt (eigene Aktionen: ausgeblendete Leistenaktionen lassen sich nicht wählen). Die Tasten wirken
        # fensterweit über ``keyPressEvent``, solange kein Feld sie verbraucht (Textfelder, Listen, Tabellen).
        map_menu = QMenu(tr("&Map"), self)
        self.menuBar().insertMenu(tools.menuAction(), map_menu)
        self.tool_menu = QMenu(tr("Tool"), self)          # auch im Kontextmenü der Karte
        self.tool_menu_actions = {}
        werkzeuge = QActionGroup(self)
        werkzeuge.setExclusive(True)
        for mode, taste in TOOL_KEYS_MODES:
            quelle = self.mode_actions[mode]
            a = QAction(quelle.icon(), f"{quelle.text()}\t{taste}", self)
            a.setCheckable(True)
            a.setChecked(quelle.isChecked())
            a.setToolTip(quelle.toolTip())
            a.triggered.connect(lambda _c=False, mode=mode: self.set_mode(mode))
            werkzeuge.addAction(a)
            self.tool_menu.addAction(a)
            map_menu.addAction(a)
            self.tool_menu_actions[mode] = a
        map_menu.addSeparator()
        self.action(map_menu, tr("Show whole track") + "\t" + tr("Home"), lambda: self.map.fit_track())
        self.focus_action = self.action(map_menu, tr("Centre on selection") + "\tF", lambda: self.map.focus_selection())
        map_menu.addActions([zoom_in, zoom_out])
        map_menu.addSeparator()
        self.action(map_menu, tr("Load reference image …"), self.load_bildvorlage)
        self.action(map_menu, tr("Reference image from clipboard"), self.paste_bildvorlage)
        map_menu.setToolTipsVisible(True)
        edit_menu.insertAction(edit_menu.actions()[2], self.close_action)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        toolbar.addWidget(spacer)
        self.check_action = tool(tr("Check"), "pruefen", self.request_check,
                                 tr("Check the track against all rules; result below under “Check”"), tr("Ctrl+Enter"))
        self.build_action = tool(tr("Build"), "bauen", self.open_build, tr("Build the track and install it in Swofty Launcher"))
        self._check_tip, self._build_tip = self.check_action.toolTip(), self.build_action.toolTip()
        toolbar.widgetForAction(self.build_action).setObjectName("primary")
        self.playtest_action = tool(tr("Playtest"), "spieltest", self.open_playtests,
                                    tr("Record the results of your playtests"))
        # Vorschau erneuern / abbrechen: im Menü und in der Statuszeile (läuft automatisch)
        self.preview_action = QAction(icon("runde"), tr("Recalculate preview"), self)
        self.preview_action.triggered.connect(self.request_preview)
        self.cancel_action = QAction(icon("abbrechen"), tr("Cancel preview"), self)
        self.cancel_action.triggered.connect(self.cancel_preview)
        self.cancel_action.setEnabled(False)
        self.cancel_action.setToolTip(tr("No calculation running. The preview starts 400 ms after a change."))
        tools.addSeparator()
        tools.addActions([self.preview_action, self.cancel_action])

        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.display_section = Section(tr("DISPLAY"), self._section_open("anzeige", False))
        self.display_section.toggled.connect(lambda on: self._section_saved("anzeige", on))
        left_layout.addWidget(self.display_section)
        from PySide6.QtWidgets import QCheckBox
        for key in ("raster", "raender", "richtung", "spielbereich", "zonen", "kameras", "ideallinie", "rennbetrieb",
                    "kurvennummern", "umgebung", "eingabepunkte", "fahrlinie_auto"):
            checkbox = QCheckBox(tr(ansicht.LABELS[key]))
            checkbox.setChecked(self.view_state.get(key, key != "kameras"))
            checkbox.setToolTip(tr(ansicht.TIPS[key]) + tr(" · All switches: View → Customise view (Ctrl+Shift+A)"))
            checkbox.toggled.connect(lambda checked, key=key: self.apply_feature(key, checked))
            checkbox.toggled.connect(lambda *_: self._display_summary())
            self.display_section.layout_body.addWidget(checkbox)
            self.feature_checks[key] = checkbox
        self.auto_analysis_box = self.feature_checks["fahrlinie_auto"]
        self._display_summary()
        left_layout.addSpacing(6)
        left_layout.addWidget(self._heading(tr("TRACK")))
        self.source_label = QLabel()
        self.source_label.setWordWrap(True)
        left_layout.addWidget(self.source_label)
        self.find_field = QLineEdit()
        self.find_field.setPlaceholderText(tr("Go to: station (m), T4 or point #12 …"))
        self.find_field.setToolTip(tr("Enter jumps: number = metres from the finish, “T4” = corner 4 (game number), "
                                      "“#12” = object 12. Map, profiles and list follow."))
        self.find_field.returnPressed.connect(self.find_location)
        left_layout.addWidget(self.find_field)
        self.point_section = Section(tr("POINTS"), True)
        self.point_section.toggled.connect(self._point_section_toggled)
        self.point_section_user = self._section_open("punkte", None)     # None: je nach Streckengröße
        left_layout.addWidget(self.point_section, 1)
        self.left_stretch = left_layout.count()
        left_layout.addStretch(0)
        section_layout = self.point_section.layout_body
        self.objects = QListWidget()
        self.objects.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # UX L6 (2.12.2026): eine Zeile je Objekt (vorher brach ein Segment bei 1.366 px auf 3–4 Zeilen um)
        self.objects.setWordWrap(False)
        self.objects.setTextElideMode(Qt.ElideRight)
        self.objects.setUniformItemSizes(True)
        self.objects.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.objects.setAccessibleName(tr("Centreline objects; selection synchronised with map and profile"))
        self.objects.itemSelectionChanged.connect(self._list_selected)
        self.objects.currentRowChanged.connect(self._list_current_selected)
        section_layout.addWidget(self.objects, 1)
        # UX L6 (2.12.2026): zwei Zeilen à zwei Knöpfen statt fünf gestapelter (Segmente: + Gerade, + Bogen / Teilen,
        # Löschen; Kontrollpunkte: + Punkt, Löschen). „Gerade ↔ Bogen“ (auch Feld „Type“) und „In Kontrollpunkte
        # umwandeln“ stehen im Menü Edit und im Kontextmenü eines Segments.
        self.object_buttons = QGridLayout()
        self.object_buttons.setHorizontalSpacing(6)
        self.object_buttons.setVerticalSpacing(6)
        self.add_button = add = QPushButton(tr("+ Point"))
        add.clicked.connect(self.add_object)
        self.remove_button = remove = QPushButton(tr("Delete"))
        remove.clicked.connect(self.remove_object)
        self.arc_button = QPushButton(tr("+ Arc"))
        self.arc_button.clicked.connect(lambda: self.document.insert_segment("bogen"))
        self.split_button = QPushButton(tr("Split segment"))
        self.split_button.clicked.connect(self.document.split_segment)
        self.segment_buttons = [self.arc_button, self.split_button]
        for button in (add, remove, self.arc_button, self.split_button):
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)     # gleich breit, auch in schmaler Spalte
        self._knopf_lage = None                          # neu aufgebaut (auch beim Sprachwechsel): neu anordnen
        self._object_buttons_layout("kontrollpunkte")
        section_layout.addLayout(self.object_buttons)
        self.gap_button = QPushButton(tr("Fill gaps"))              # außerhalb: bleibt bei eingeklappter Liste sichtbar
        self.gap_button.clicked.connect(self.fill_gaps)
        left_layout.addWidget(self.gap_button)
        self.left_layout = left_layout

        self.map = MapView(self.document)
        self.map.context_provider = self._map_context_menu    # Rechtsklick (UX K1)
        self.map.trace = self.werkzeug_bild
        self.map.livemap = self.livemap
        self.bild_panel = NachzeichnenPanel(self.werkzeug_bild)
        self.bild_panel.uebernehmen.connect(self.bildvorlage_uebernehmen)
        self.bild_panel.entfernen.connect(self.remove_bildvorlage)
        self.bild_dock = QDockWidget(tr("Image reference · Trace"), self)
        self.bild_dock.setObjectName("bildvorlage")
        self.bild_dock.setWidget(self.bild_panel)
        self.bild_dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.addDockWidget(Qt.RightDockWidgetArea, self.bild_dock)
        self.bild_dock.hide()
        for action in self.clip_actions:
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.map.addAction(action)
        self.map.mode_changed.connect(self.set_mode)
        self.map.draft_changed.connect(self._draft_profiles)
        # Profile während einer Kartengeste höchstens ~15× pro Sekunde neu zeichnen (Leistung beim Ziehen).
        self.profile_timer = QTimer(self)
        self.profile_timer.setSingleShot(True)
        self.profile_timer.setInterval(66)
        self.profile_timer.timeout.connect(self._show_input_profiles)
        self.map.station_changed.connect(self.set_station)
        self.height = ProfileView()
        self.bank = ProfileView("bank")
        self.cross = CrossSection()
        for profile in (self.height, self.bank):
            profile.station_changed.connect(self.set_station)
            profile.object_selected.connect(self.document.select)
        self.bank.object_selected.connect(lambda i: self.category.setCurrentIndex(self.category.findData("object")))
        # Höhenprofil: Eingabehöhen als Griffe (ziehen, Rahmen, Pfeiltasten, Rechtsklick-Werkzeuge)
        self._geometry_cache = (-1, None)
        self.height.node_source = self._height_nodes
        self.height.nodes_selected.connect(lambda indices, primary: self.document.select_many(indices, primary))
        self.height.heights_changed.connect(self.set_heights)
        self.height.height_tool.connect(self.height_tool)
        # Querneigungsprofil: dieselben Griffe und Werkzeuge, Werte in Grad
        self._bank_nodes_cache = (None, [])
        self.bank.node_source = self._bank_nodes
        self.bank.nodes_selected.connect(lambda indices, primary: self.document.select_many(indices, primary))
        self.bank.heights_changed.connect(self.set_banks)
        self.bank.height_tool.connect(self.bank_tool)
        self.results = QTabWidget()
        # Höhenprofil-Reiter: Knopfleiste für die gewählte Strecke A→B über dem Profil
        self.height_page = QWidget()
        page_layout = QVBoxLayout(self.height_page)
        page_layout.setContentsMargins(6, 4, 6, 0)
        page_layout.setSpacing(2)
        bar = QHBoxLayout()
        self.height_info = QLabel(tr("Drag horizontally to select a range A→B."))
        # wie beim Querneigungs-Reiter: langer Text weitet das Fenster nicht (UX 7a, 2.12.2026: die Infozeile setzte
        # die Mindestbreite der Mitte auf 866 px, bei 1.366 px blieben beiden Seitenspalten nur ihr Minimum)
        self.height_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.height_info.setWordWrap(True)           # UX L18: bei 1.366 px zwei Zeilen statt „… to chang“
        bar.addWidget(self.height_info, 1)
        self.height_buttons = {}
        for key, text, tip in (
                ("uebergang", tr("Smooth transition A→B"), tr("Redistribute the heights between the first (A) and last "
                                                             "(B) selected point as an S-curve: the heights of A and B "
                                                             "stay, the gradient joins at both ends without a kink.")),
                ("rampe", tr("Ramp"), tr("Even gradient from A to B")),
                ("eben", tr("Same height"), tr("All selected points to their mean value")),
                ("glaetten", tr("Smooth"), tr("Even out bumps in the selection (A and B stay)"))):
            button = QPushButton(text)
            button.setToolTip(tip + tr(" · Ctrl+Z undoes."))
            button.clicked.connect(lambda checked=False, key=key: self.height_tool(key))
            bar.addWidget(button)
            self.height_buttons[key] = button
        # Farbe nach Höhe oder Steigung (sichtbar bei „Höhe als Farbe“)
        self.color_mode_box = QComboBox()
        self.color_mode_box.addItem(tr("Colour: height"), "hoehe")
        self.color_mode_box.addItem(tr("Colour: gradient"), "steigung")
        self.color_mode_box.setToolTip(tr("Colour the track by height (blue low, yellow high) or by gradient "
                                          "(blue flat, yellow 12 % and steeper)"))
        modus = ansicht.settings().value("ansicht/farbmodus") or "hoehe"
        self.color_mode_box.setCurrentIndex(max(0, self.color_mode_box.findData(modus)))
        self.color_mode_box.currentIndexChanged.connect(lambda *_: self.set_color_mode(self.color_mode_box.currentData()))
        self.color_mode_box.hide()
        bar.addWidget(self.color_mode_box)
        page_layout.addLayout(bar)
        page_layout.addWidget(self.height, 1)
        self.results.addTab(self.height_page, tr("Height profile"))
        # Querneigungs-Reiter: gleiche Knopfleiste wie beim Höhenprofil
        self.bank_page = QWidget()
        bank_layout = QVBoxLayout(self.bank_page)
        bank_layout.setContentsMargins(6, 4, 6, 0)
        bank_layout.setSpacing(2)
        bank_bar = QHBoxLayout()
        self.bank_info = QLabel(tr("Drag horizontally to select a range A→B · drag vertically to change the banking."))
        self.bank_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # langer Text weitet das Fenster nicht
        self.bank_info.setWordWrap(True)
        bank_bar.addWidget(self.bank_info, 1)
        self.bank_buttons = {}
        for key, text, tip in (
                ("uebergang", tr("Smooth transition A→B"), tr("Redistribute the banking between the first (A) and last "
                                                             "(B) selected point as an S-curve: the values of A and B "
                                                             "stay, without a kink at either end.")),
                ("rampe", tr("Ramp"), tr("Even banking transition from A to B")),
                ("eben", tr("Same value"), tr("All selected points to their mean value")),
                ("glaetten", tr("Smooth"), tr("Even out jumps in the selection (A and B stay)"))):
            button = QPushButton(text)
            button.setToolTip(tip + tr(" · Ctrl+Z undoes."))
            button.clicked.connect(lambda checked=False, key=key: self.bank_tool(key))
            bank_bar.addWidget(button)
            self.bank_buttons[key] = button
        bank_layout.addLayout(bank_bar)
        bank_layout.addWidget(self.bank, 1)
        self.results.addTab(self.bank_page, tr("Banking"))
        # Querschnitt-Reiter: Ansicht + Bearbeiten je Bereich (Fahrbahn, Randstein, Grünstreifen, Auslauf, Barriere)
        self.cross_page = QWidget()
        cross_layout = QHBoxLayout(self.cross_page)
        cross_layout.setContentsMargins(0, 0, 6, 0)
        cross_layout.addWidget(self.cross, 1)
        self.cross_panel = CrossPanel()
        self._cross_loaded = self.cross_panel.fields()      # Stand nach dem letzten Laden: Abweichung = eigene Eingabe
        self.cross_panel.apply_requested.connect(self.apply_cross)
        self.cross_panel.clear_requested.connect(self.clear_cross)
        self.cross_panel.range_requested.connect(self.cross_range)
        self.cross_panel.red_asphalt_requested.connect(self.set_red_asphalt)
        self.cross_panel.side.currentIndexChanged.connect(lambda *_: self._update_cross_panel())
        # Randwinkel sofort in der Ansicht zeigen, nicht erst nach „Übernehmen“
        self.cross_panel.edge.currentIndexChanged.connect(lambda *_: self._cross_edge_input())
        self.cross_panel.edge_angle.valueChanged.connect(lambda *_: self._cross_edge_input())
        for box in (self.cross_panel.von, self.cross_panel.bis):
            box.valueChanged.connect(lambda *_: self._cross_edge_input())
        cross_scroll = QScrollArea()             # sonst bestimmt die Höhe des Felds die Mindesthöhe des unteren Bereichs
        cross_scroll.setWidget(self.cross_panel)
        cross_scroll.setWidgetResizable(True)
        cross_scroll.setFrameShape(QFrame.NoFrame)
        cross_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cross_scroll.setMinimumWidth(570)           # zwei Spalten samt Rollbalken; Stile wirken erst nach dem Messen
        cross_layout.addWidget(cross_scroll)
        self._update_cross_panel()
        self.results.addTab(self.cross_page, tr("Cross-section"))
        self.speed = SpeedView()
        self.speed.station_changed.connect(self.set_station)
        self.results.addTab(self.speed, tr("Speed"))
        self.issues = QListWidget()
        # UX M3 (2.12.2026): eine Zeile je Meldung (Symbol, Titel, Ort, Regel); lange Zeilen enden mit „…“ statt
        # eines waagerechten Rollbalkens. Alles Weitere steht im Detailbereich daneben.
        self.issues.setWordWrap(False)
        self.issues.setTextElideMode(Qt.ElideRight)
        self.issues.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.issues.setUniformItemSizes(True)
        self.issues.itemClicked.connect(self.jump_issue)
        self.issues.itemActivated.connect(self.jump_issue)
        self.issue_panel = QWidget()
        issue_layout = QVBoxLayout(self.issue_panel)
        filter_row = QHBoxLayout()
        self.issue_filter = QComboBox()
        self.issue_filter.setToolTip(tr('Show messages of this severity only.'))
        for level in ISSUE_LEVELS:
            self.issue_filter.addItem(level_text(level), level)
        self.issue_search = QLineEdit()
        self.issue_search.setPlaceholderText(tr("Search message, rule ID or build ID …"))
        self.issue_search.setToolTip(tr('Filter the list: part of a message, a rule ID (e.g. BO-07) or a build ID.'))
        self.issue_filter.currentTextChanged.connect(self.render_issues)
        self.issue_search.textChanged.connect(self.render_issues)
        filter_row.addWidget(self.issue_filter)
        filter_row.addWidget(self.issue_search, 1)
        # KO-02 nennt den passenden Versatz: mit einem Klick übernehmen statt ihn abzutippen (UX M7, 2.12.2026)
        self.suggested_shift = None
        self.issue_fix_button = QPushButton(tr("Centre track in the play area"))
        self.issue_fix_button.setToolTip(tr("Sets the game world offset that the check suggests (KO-02), so the track "
                                            "lies inside the hole of the outer terrain. Undo with Ctrl+Z."))
        self.issue_fix_button.clicked.connect(self.apply_suggested_shift)
        self.issue_fix_button.hide()
        filter_row.addWidget(self.issue_fix_button)
        self.issue_summary = QLabel(tr("Not checked yet"))
        self.issue_summary.linkActivated.connect(lambda _l: self.issue_filter.setCurrentIndex(
            max(0, self.issue_filter.findData("Nicht geprüft"))))
        issue_layout.addLayout(filter_row)
        issue_layout.addWidget(self.issue_summary)
        from .meldungen_ui import MeldungsDetails
        self.issue_details = MeldungsDetails(self._issue_actions)          # Was / Folge / Was tun / Knöpfe (UX M1, M7)
        self.issues.currentItemChanged.connect(
            lambda aktuell, _vorher: self.issue_details.zeigen(aktuell.data(Qt.UserRole) if aktuell is not None else None))
        meldungen_teiler = QSplitter(Qt.Horizontal)
        meldungen_teiler.addWidget(self.issues)
        meldungen_teiler.addWidget(self.issue_details)
        meldungen_teiler.setStretchFactor(0, 3)
        meldungen_teiler.setStretchFactor(1, 2)
        meldungen_teiler.setSizes([550, 450])            # Gewichte: Details etwa 45 % (sonst nur ein Viertel)
        self.issue_split = meldungen_teiler
        issue_layout.addWidget(meldungen_teiler, 1)
        self.issue_tab = self.results.addTab(self.issue_panel, tr("Checks"))
        self.analysis_page = QWidget()
        analysis_layout = QVBoxLayout(self.analysis_page)
        analysis_layout.setContentsMargins(6, 4, 6, 4)
        self.analysis_info = QLabel(tr("The analysis appears after the racing-line run (automatically after a change "
                                       "or with “Check” / Ctrl+Enter)."))
        self.analysis_info.setWordWrap(True)
        self.analysis_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        analysis_layout.addWidget(self.analysis_info)
        self.curve_table = QTableWidget(0, 10)
        self.curve_table.setHorizontalHeaderLabels([tr("Corner"), tr("Direction"), tr("Angle"), tr("R min"), tr("Apex at"),
                                                    tr("v before braking"), "v min", tr("Braking distance"), tr("Boards"), tr("Generator")])
        self.curve_table.verticalHeader().hide()
        self.curve_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.curve_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.curve_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.curve_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.curve_table.horizontalHeader().setStretchLastSection(True)
        self.curve_table.setToolTip(tr("Click a row: map and profiles jump to the apex of the corner"))
        self.curve_table.cellClicked.connect(self._curve_clicked)
        analysis_layout.addWidget(self.curve_table, 1)
        self.output_tree = QTreeWidget()
        self.output_tree.setHeaderLabels([tr("Generator output · read-only"), tr("Value")])
        self.output_tree.hide()
        analysis_layout.addWidget(self.output_tree, 1)
        self.results.addTab(self.analysis_page, tr("Analysis"))
        self.results.setTabToolTip(self.results.indexOf(self.analysis_page),
                                   tr("Lap time, speeds and corner table from the racing-line run; raw data of a "
                                      "generator output via Tools → Advanced → Open generator output read-only"))
        # Umgebung-Reiter: Katalog, Bepflanzen, Eigenschaften der gewählten Objekte (zuletzt, damit die Reiterindizes bleiben)
        self.env_panel = EnvironmentPanel()
        self.env_panel.model_chosen.connect(self._env_model_chosen)
        self.env_panel.preview_requested.connect(self._env_preview_request)
        self.env_panel.refresh_requested.connect(lambda: self.load_env_catalog(neu=True))
        self.env_panel.import_requested.connect(self.import_own_model)
        self.env_panel.remove_model_requested.connect(self.remove_own_model)
        self.env_panel.collision_changed.connect(self.set_own_model_collision)
        self.env_panel.animation_changed.connect(self.set_own_model_animation)
        self.env_panel.settings_changed.connect(self._env_settings_changed)
        self.env_panel.properties_requested.connect(self._env_properties)
        self.env_panel.ground_cover_toggled.connect(self._env_ground_cover)
        self.env_panel.select_group_requested.connect(self._env_select_group)
        self.env_panel.delete_group_requested.connect(self._env_delete_group)
        self.env_panel.delete_requested.connect(lambda: self.document.env_delete())
        self.env_panel.terrain_armed.connect(self._terrain_armed)
        self.env_panel.terrain_values_changed.connect(self._terrain_values)
        self.env_panel.terrain_delete_requested.connect(lambda: self.document.terrain_delete())
        self.env_tab = self.results.addTab(self.env_panel, tr("Environment"))
        self.results.setTabToolTip(self.env_tab, tr("Place and plant trees, bushes, buildings and tents from the game"))
        self.results.currentChanged.connect(self._results_tab_changed)
        self.map.env_place_requested.connect(self._env_place)
        self.map.env_scatter_requested.connect(self._env_scatter)
        self.env_panel.plant_now_requested.connect(self._env_plant_now)
        self.env_panel.library_requested.connect(self.open_model_library)
        self.env_panel.save_to_library_requested.connect(self.save_model_to_library)
        self.env_panel.row_requested.connect(self._env_row)
        self.map.env_disarm_requested.connect(self.env_panel.disarm)
        self.map.env_face_track_requested.connect(self._env_face_track)
        self.env_panel.face_track_requested.connect(self._env_face_track)
        self.env_panel.front_turn_requested.connect(self._env_front_turn)
        self.env_panel.front_reset_requested.connect(self._env_front_reset)
        self.map.terrain_place_requested.connect(self._terrain_place)
        self.map.terrain_brush_done.connect(lambda eintrag: self.document.terrain_map_set(eintrag))
        self.env_panel.terrain_brush_changed.connect(self._terrain_brush)
        self.env_panel.terrain_map_remove_requested.connect(lambda: self.document.terrain_map_set(None))
        self.karten_split = QSplitter(Qt.Horizontal)     # Karte | 3D-Ansicht (Arbeitsbereich „3D“)
        self.karten_split.addWidget(self.map)
        self.platz_3d = QWidget()
        platz_layout = QVBoxLayout(self.platz_3d)
        platz_layout.setContentsMargins(0, 0, 0, 0)
        self.karten_split.addWidget(self.platz_3d)
        self.karten_split.setStretchFactor(1, 1)
        self.platz_3d.hide()
        self._rhi_vorbereiten()
        center = QSplitter(Qt.Vertical)
        center.addWidget(self.karten_split)
        center.addWidget(self.results)
        center.setSizes([540, 300])          # unten genug Höhe für die Profile (E12)
        self.vertical_split = center
        self.results.tabBarDoubleClicked.connect(lambda index: self.toggle_results_maximized())
        self.results.setTabToolTip(0, tr("Double-click a tab: maximise / restore the lower area (Ctrl+M)"))
        self.tab_features = {"reiter_hoehe": self.height_page, "reiter_neigung": self.bank_page, "reiter_querschnitt": self.cross_page,
                             "reiter_geschwindigkeit": self.speed, "reiter_pruefung": self.issue_panel,
                             "reiter_auswertung": self.analysis_page, "reiter_umgebung": self.env_panel}

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(self.env_panel.selection_box)        # nur in den Umgebungswerkzeugen sichtbar
        right_layout.addWidget(self.env_panel.terrain_box)
        for box in (self.env_panel.selection_box, self.env_panel.terrain_box):   # nicht stauchen; Eigenschaften weichen
            box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.inspector_title = self._heading(tr("PROPERTIES"))
        right_layout.addWidget(self.inspector_title)
        self.category = QComboBox()
        self.category.setToolTip(tr("Which settings are shown · ● = own values in this project"))
        self.category.setMaxVisibleItems(28)
        from .uebersicht_ui import GRUPPEN, Uebersicht
        self.category.addItem(tr("Selected object"), "object")
        for _ueberschrift, eintraege in GRUPPEN:          # UX P1 (2.12.2026): dieselben Gruppen wie die Übersicht
            self.category.insertSeparator(self.category.count())
            for key, title, _satz in eintraege:
                self.category.addItem(tr(title), key)
        self._markiert = None                            # Punkte ● der Klappliste (_mark_categories)
        self.category.currentIndexChanged.connect(self._refresh_properties)
        right_layout.addWidget(self.category)
        # „← Overview“ (UX A9): zurück zum Leerzustand bzw. zum gewählten Objekt
        self.overview_back = QPushButton()
        self.overview_back.setFlat(True)
        self.overview_back.setCursor(Qt.PointingHandCursor)
        self.overview_back.setStyleSheet("QPushButton { text-align: left; padding: 2px 0; color: #63BFCF; }")
        self.overview_back.setToolTip(tr("Back to the overview of all settings, or to the selected object"))
        self.overview_back.clicked.connect(lambda: self.category.setCurrentIndex(self.category.findData("object")))
        self.overview_back.hide()
        right_layout.addWidget(self.overview_back)
        self.scope_hint = QLabel(tr("Italic: default/inherited. An empty field removes the setting."))
        self.scope_hint.setWordWrap(True)
        right_layout.addWidget(self.scope_hint)
        self.overview = Uebersicht()                     # Leerzustand: alle Einstellungen auf einen Blick (UX A9)
        self.overview.linkActivated.connect(lambda key: self.category.setCurrentIndex(self.category.findData(key)))
        self.overview.hide()
        right_layout.addWidget(self.overview)
        self.section_choice = QComboBox()
        self.section_choice.setToolTip(tr('Which entry of the list is shown and edited below.'))
        self.section_choice.currentIndexChanged.connect(self._refresh_properties)
        right_layout.addWidget(self.section_choice)
        self.bank_panel = BankPanel()
        self.bank_panel.apply.connect(self.apply_bank)
        self.bank_panel.auto_requested.connect(self.auto_bank)
        self.bank_panel.flat_requested.connect(self.flatten_bank)
        right_layout.addWidget(self.bank_panel)
        self.properties = PropertyTable()
        self.properties.cellChanged.connect(lambda row, col: self.apply_properties() if col == 1 else None)
        right_layout.addWidget(self.properties, 1)
        # UX A10 (2.12.2026): Feinabstimmung unter den Grundwerten ein- und ausklappen (wie „Advanced“ im Baudialog)
        self.fine_toggle = QPushButton()
        self.fine_toggle.setFlat(True)
        self.fine_toggle.setCursor(Qt.PointingHandCursor)
        self.fine_toggle.setStyleSheet("QPushButton { text-align: left; padding: 2px 0; color: #63BFCF; }")
        self.fine_toggle.setToolTip(tr("Show or hide the fine-tuning settings; most tracks do not need them."))
        self.fine_toggle.clicked.connect(self._toggle_fine)
        self.fine_toggle.hide()
        right_layout.addWidget(self.fine_toggle)
        self._fein_offen, self._fein = set(), (None, [])
        from .aussehen_ui import LookPanel
        self.look_panel = LookPanel(self.document)              # Kategorie „Look and identity“ (UX A7, 2.12.2026)
        self.look_panel.hide()
        right_layout.addWidget(self.look_panel)
        # I8-4: Abstand der Boxengasse mit der Maus formen (boxengasse.verlauf)
        self.pit_gap = PitGapView()
        self.pit_gap.profile_changed.connect(self.apply_pit_gap)
        right_layout.addWidget(self.pit_gap)
        section_actions = QHBoxLayout()
        self.add_section_button = QPushButton(tr("Section +"))
        self.remove_section_button = QPushButton(tr("Section −"))
        self.add_section_button.clicked.connect(self.add_section)
        self.remove_section_button.clicked.connect(self.remove_section)
        section_actions.addWidget(self.add_section_button)
        section_actions.addWidget(self.remove_section_button)
        right_layout.addLayout(section_actions)
        # Fahrbahn (ganze Strecke): derselbe Befehl wie Bearbeiten → Strecke skalieren …
        self.scale_button = QPushButton(tr("Scale track …"))
        self.scale_button.setToolTip(tr(("Scale the whole track by a factor or to a length in metres. Ctrl+Z undoes "
                                         "it.")))
        self.scale_button.clicked.connect(self.scale_track)
        right_layout.addWidget(self.scale_button)
        self.camera_auto_button = QPushButton(tr("Calculate cameras automatically"))
        self.camera_auto_button.setToolTip(tr("New layout for the current track: trigger zones before the corners, "
                                              "their cameras behind them on the outside of the corner, at bridges "
                                              "high cameras that show both levels. Ctrl+Z undoes it."))
        self.camera_auto_button.clicked.connect(self.camera_auto)
        right_layout.addWidget(self.camera_auto_button)
        self.camera_reset_button = QPushButton(tr("Discard camera changes"))
        self.camera_reset_button.setToolTip(tr("Back to the base package's cameras moved to this track (no automatic and "
                                               "no manual positions)."))
        self.camera_reset_button.clicked.connect(self.camera_reset)
        right_layout.addWidget(self.camera_reset_button)
        # UX P5: Ziellinie am Stationscursor statt Koordinaten „[X,Z]“ tippen
        self.finish_cursor_button = QPushButton(tr("Finish line at the station cursor"))
        self.finish_cursor_button.setToolTip(tr("Puts the finish line where the station cursor is: click the track in "
                                                "the map or in a profile first. Ctrl+Z undoes it."))
        self.finish_cursor_button.clicked.connect(self.finish_at_cursor)
        right_layout.addWidget(self.finish_cursor_button)
        self.finish_clear_button = QPushButton(tr("Remove fixed finish point"))
        self.finish_clear_button.setToolTip(tr("Use the distance from the input origin again. Ctrl+Z undoes it."))
        self.finish_clear_button.clicked.connect(self.finish_clear)
        right_layout.addWidget(self.finish_clear_button)
        self.right_layout, self.right_stretch = right_layout, right_layout.count()
        right_layout.addStretch(0)                  # hält alles oben, solange die Tabelle ausgeblendet ist
        # Rechte Spalte scrollt, statt Auswahl/Gelände/Eigenschaften unter ihre Mindesthöhe zu quetschen (I8-9, Issue #8:
        # bei 1366×768 lagen die Zeilen der Umgebungsauswahl übereinander)
        right_scroll = QScrollArea()
        right_scroll.setWidget(right)
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        # waagerecht nur bei Bedarf (UX L14, 2.12.2026): im schmalen Fenster (halbe Bildschirmbreite) drückt der Splitter
        # die Spalte unter ihre 300 px, ohne Rollbalken waren Text und Klappliste dann unsichtbar abgeschnitten. Eine
        # feste Mindestbreite der Spalte machte das Fenster für 1366 px bei 125 % zu breit.
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right.setMinimumWidth(300)
        horizontal = QSplitter()
        horizontal.addWidget(left)
        horizontal.addWidget(center)
        horizontal.addWidget(right_scroll)
        horizontal.setSizes([240, 840, 360])
        horizontal.setStretchFactor(1, 1)
        self.horizontal_split, self.left_panel, self.right_panel = horizontal, left, right_scroll
        # UX L17 (3.12.2026): Beim Verkleinern klappte Qt den unteren Bereich auf 0 zu, gespeichert als „635, 0“;
        # danach fehlten Profile und Prüfliste dauerhaft. Unten nie zuklappen; die Karte darf es (Strg+M).
        center.setCollapsible(1, False)
        horizontal.splitterMoved.connect(lambda *args: self._anteile_merken())
        for splitter in (horizontal, center, self.karten_split):
            splitter.splitterMoved.connect(lambda *args: self._save_layout())
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self.project_heading = QLabel()          # Projektinfo: seit 27.11.2026 in der Statusleiste
        self.project_heading.setContentsMargins(8, 0, 8, 0)
        self.project_heading.setTextFormat(Qt.RichText)
        self.bereich_leiste = QTabBar()
        self.bereich_leiste.setObjectName("arbeitsbereiche")
        self.bereich_leiste.setDocumentMode(True)
        self.bereich_leiste.setDrawBase(False)
        self.bereich_leiste.setExpanding(False)
        self.bereich_leiste.setUsesScrollButtons(False)
        self.bereich_leiste.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        for nummer, key in enumerate(arbeitsbereiche.SCHLUESSEL, 1):
            i = self.bereich_leiste.addTab(tr(arbeitsbereiche.NAMEN[key]))
            self.bereich_leiste.setTabToolTip(i, tr(arbeitsbereiche.BESCHREIBUNG[key]) + f"  (Ctrl+{nummer})")
        self.bereich_leiste.setCurrentIndex(arbeitsbereiche.SCHLUESSEL.index(self.arbeitsbereich))
        self.bereich_leiste.currentChanged.connect(lambda i: self.set_workspace(arbeitsbereiche.SCHLUESSEL[i]))
        # eine Leiste statt zwei (27.11.2026): Arbeitsbereiche links in der Werkzeugleiste, daneben die Werkzeuge des
        # Bereichs (_werkzeuge_zeigen)
        erstes = self.mode_actions["auswahl"]
        self.toolbar.insertWidget(erstes, self.bereich_leiste)
        self.toolbar.insertSeparator(erstes)
        content_layout.addWidget(horizontal, 1)
        # Maus auf Karte und Profil markiert dieselbe Stelle
        self.map.hover_changed.connect(self._map_hover)
        self.height.hover_changed.connect(self._profile_hover)
        self.bank.hover_changed.connect(self._profile_hover)
        self.vertical_split.splitterMoved.connect(lambda *args: self._update_track_hover())
        # Startbildschirm über der Karte (leeres Projekt)
        self.welcome = WelcomePanel(self.map)
        self.welcome.chosen.connect(self._welcome_choice)
        self.map.installEventFilter(self)
        self.setCentralWidget(content)
        self.status_label = StatusZeile()
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.statusBar().addWidget(self.status_label, 1)
        self.busy_label = QLabel(tr("Calculating preview …"))
        self.busy_label.hide()
        self.statusBar().addPermanentWidget(self.busy_label)
        self.cancel_button = QPushButton(icon("abbrechen"), tr("Cancel"))
        self.cancel_button.setToolTip(tr("Cancel the running preview; your input is kept."))
        self.cancel_button.clicked.connect(self.cancel_preview)
        self.cancel_button.hide()
        self.statusBar().addPermanentWidget(self.cancel_button)
        self.issue_badge = QPushButton(tr("Not checked yet"))
        self.issue_badge.setFlat(True)
        self.issue_badge.setToolTip(tr("Show check result (Check: Ctrl+Enter)"))
        self.issue_badge.clicked.connect(lambda: self.show_results(self.issue_panel))
        self.statusBar().addPermanentWidget(self.issue_badge)
        self.group_hint = QLabel(tr("To move a group, first “Convert to control points”"))
        self.group_hint.setWordWrap(True)
        self.statusBar().addWidget(self.group_hint, 1)
        self.group_convert_button = QPushButton(tr("Convert to control points"))
        self.group_convert_button.setToolTip(tr("Turn the segments into control points so that the whole track or a group can be moved."))
        self.group_convert_button.clicked.connect(self.convert_to_points)
        self.statusBar().addPermanentWidget(self.group_convert_button)
        self.group_hint.hide()
        self.group_convert_button.hide()
        self.map.group_move_blocked.connect(lambda: self._group_status(force=True))
        self.map.zone_moved.connect(self._zone_moved)
        self.map.zone_clicked.connect(self._zone_clicked)
        self.map.camera_clicked.connect(self._camera_clicked)
        self.map.camera_moved.connect(self._camera_moved)
        self.map.zone_restore.connect(self._update_zone_overlay)
        self.map.turn_clicked.connect(self.show_turn)
        self.map.issue_clicked.connect(self.select_issue)
        self.curve_table.cellDoubleClicked.connect(lambda row, column: self._curve_clicked(row, column, zoom=True))
        self.mode_hint = QLabel()
        self.mode_hint.setToolTip(tr("Active tool (V: select, P: points)"))
        self.statusBar().addPermanentWidget(self.mode_hint)
        self.statusBar().addPermanentWidget(self.project_heading)
        self.statusBar().setFixedHeight(40)

    #: Ab so vielen Punkten klappt die Liste zunächst ein: Sie würde die Spalte nur füllen, gewählt wird auf der Karte
    POINT_LIST_LIMIT = 300

    @staticmethod
    def _section_open(name, default):
        value = ansicht.settings().value(f"ansicht/bereich_{name}")
        return default if value is None else str(value).lower() in ("true", "1")

    @staticmethod
    def _section_saved(name, on):
        ansicht.settings().setValue(f"ansicht/bereich_{name}", on)

    def _display_summary(self):
        on = sum(box.isChecked() for box in self.feature_checks.values())
        self.display_section.set_summary(tr("{an} of {alle} on", an=on, alle=len(self.feature_checks)))

    def _point_section_toggled(self, on):
        if not getattr(self, "_point_section_auto", False):
            self.point_section_user = on
            self._section_saved("punkte", on)
        self._point_section_layout()

    def _point_section_layout(self):
        on = self.point_section.expanded()
        self.left_layout.setStretchFactor(self.point_section, 1 if on else 0)
        self.left_layout.setStretch(self.left_stretch, 0 if on else 1)

    def _point_section_update(self, count):
        """Punktliste einklappen, wenn sie lang ist; im Werkzeug Punkte und nach eigener Wahl gilt das nicht."""
        on = self.point_section_user if self.point_section_user is not None else count <= self.POINT_LIST_LIMIT
        self._point_section_auto = True
        self.point_section.set_expanded(on or getattr(getattr(self, "map", None), "mode", "") == "punkte")
        self._point_section_auto = False
        self.point_section.set_summary("")
        self._point_section_layout()

    @staticmethod
    def _heading(text):
        label = QLabel(text)
        label.setObjectName("heading")
        return label

    def eventFilter(self, obj, event):
        if obj is getattr(self, "map", None) and event.type() == QEvent.Resize:
            self._place_welcome()
        return super().eventFilter(obj, event)

    def _place_welcome(self):
        panel = self.welcome
        size = panel.sizeHint()
        width = min(max(size.width(), 560), self.map.width() - 40)
        # Höhe für diese Breite: sizeHint kennt keine umbrechenden Zeilen, sie wurden abgeschnitten (UX L4)
        need = panel.layout().totalHeightForWidth(width) if panel.layout().hasHeightForWidth() else size.height()
        height = min(max(size.height(), need), self.map.height() - 40)
        panel.setGeometry(max(20, (self.map.width() - width) // 2), max(20, (self.map.height() - height) // 2),
                          width, height)

    def _update_welcome(self):
        if not hasattr(self, "welcome"):
            return
        empty = self.document.ml.get("art", "kontrollpunkte") == "kontrollpunkte" and not self.document.points
        show = (empty and self.map.mode not in ("punkte", "nachzeichnen") and not self.document.project.readonly
                and getattr(self, "welcome_feature", True) and not self.document.project.manifest.get("bildvorlage"))
        if show:
            self.welcome.set_recent(ansicht.recent_projects())
        if show:
            self._place_welcome()
            self.welcome.raise_()
        self.welcome.setVisible(show)

    def _entwurf_text(self):
        """Statuszeile einer offenen Runde (UX T13, 3.12.2026): ohne Punkte ein Einstieg, sonst was fehlt."""
        if self.document.ml.get("art", "kontrollpunkte") == "kontrollpunkte" and not self.document.points:
            if self.map.mode in ("punkte", "nachzeichnen"):
                return tr("New track · click into the map to set the first point")
            return tr("New track · choose above how to start")
        return tr("Lap not closed yet · close it (at least four points) to see the track")

    def _welcome_choice(self, key):
        if key.startswith("zuletzt:"):
            self.load_project(key.split(":", 1)[1])
        elif key == "zeichnen":
            self.set_mode("punkte")
        elif key == "vorlage":
            self.new_from_template()
        elif key == "vorschlag":
            self.new_from_suggestion()
        elif key == "bild":
            self.load_bildvorlage()
        elif key == "oeffnen":
            self.open_folder_dialog()
        elif key == "beispiel":
            try:
                root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
                self.load_project(root / "strecke" / "beispiele" / "teststrecke.json", shift=EXAMPLE_OFFSET)
            except (ValueError, OSError) as error:
                self.error(tr("Example not found: {error}", error=error))

    def _group_status(self, force=False):
        show = self.document.ml.get("art") == "segmente" and (force or len(self.document.selected_indices) > 1)
        whole = self.document.rotatable() == "strecke" and not force
        self.group_hint.setText(tr(("Whole track selected: drag moves, round handle rotates · for partial groups "
                                    "first “Convert to control points”"))
                                if whole else tr("To move a group, first “Convert to control points”"))
        self.group_hint.setVisible(show)
        self.group_convert_button.setVisible(show)
        self.group_convert_button.setEnabled(not self.document.project.readonly)
        self.status_label.setVisible(not show)
        self.mode_hint.setVisible(not show)

    @Slot()
    def _history_status(self):
        action = self.sender()
        if action is self.undo_action:
            action.setToolTip(tr("Undo the last completed input.") if action.isEnabled() else tr("No change to undo yet."))
        elif action is self.redo_action:
            action.setToolTip(tr("Redo the change.") if action.isEnabled() else tr(("No undone change to redo "
                                                                                         "yet.")))

    def _title(self, *args):
        p = self.document.project
        unsaved = not self.document.undo.isClean() or not p.folder
        name = p.raw.get("name", tr("Track"))
        # UX V8: „*“ nur bei Änderungen; ein frisches, unberührtes Projekt ist nicht „geändert“ (Statuszeile: not saved yet)
        stern = " *" if not self.document.undo.isClean() else ""
        self.setWindowTitle(f"{name}{stern} – Mapeditor" + (tr(" (read-only)") if p.readonly else ""))
        state = ("<span style='color:#D6A94A'>● " + tr("unsaved changes") + "</span>" if unsaved and p.folder else
                 "<span style='color:#D6A94A'>● " + tr("not saved yet") + "</span>" if unsaved else
                 "<span style='color:#5BD08A'>● " + tr("saved") + "</span>")
        sicherung = getattr(self, "_sicherung_zeit", None)
        if sicherung and unsaved and p.folder and not self.document.undo.isClean():
            state += ("<span style='color:#8D9BA9'>&nbsp;" + tr("(recovery copy {time})", time=sicherung)
                      + "</span>")
        ordner = str(p.folder) if p.folder else ""
        if len(ordner) > 40:                 # Statusleiste: lange Pfade gekürzt, der volle steht im Tooltip
            teile = Path(ordner).parts
            ordner = "…\\" + "\\".join(teile[-2:]) if len(teile) > 2 else ordner
        where = f"<span style='color:#8D9BA9'>&nbsp;&nbsp;{ordner}</span>" if p.folder else ""
        readonly = ("&nbsp;&nbsp;<span style='color:#F07878'>" + tr("read-only: unknown project version") + "</span>"
                    if p.readonly else "")
        self.project_heading.setText(f"<b>{name}</b>&nbsp;&nbsp;{state}{where}{readonly}")
        self.project_heading.setToolTip(tr("Draft state E{revision}", revision=self.document.revision)
                                        + (f"\n{p.folder}" if p.folder else ""))

    def _changed(self):
        if self.document.env_only:
            self._env_changed()
            return
        self.werkzeug_bild.sync()
        if self.document.bild_only:
            self._bild_changed()
            return
        self._refresh_objects()
        if self.properties.state() != QAbstractItemView.EditingState:
            self._refresh_properties()
        self.map.stale = self.preview_revision != self.document.revision
        self.map.rebuild(self.preview)
        self._show_input_profiles()
        self.cross.stale = True
        self.cross.update()
        self.analysis_timer.stop()
        self._mark_analysis_stale()
        self.status_label.setText(tr("Changed · preview outdated, will be recalculated shortly"))
        if self.map.input["error"]:
            self.status_label.setText(tr("Input error: {error} · input stays editable.", error=self.map.input['error']))
        self.set_issues([], {})
        self.issue_summary.setText(tr("Draft changed · check follows"))
        self.issue_badge.setText(tr("Check follows …"))
        self._title()
        if self.job:
            self.job.cancel()
        self.preview_pending = True
        self.preview_timer.start(400)
        self._update_height_bar()
        self._refresh_env_panel()

    def _height_data(self):
        """Höhenprofil bleibt nach einer Änderung auf der Stationsachse der letzten Vorschau (ab Ziel), solange die
        Objektzahl passt: die Griffe zeigen sofort die neuen Höhen, Zoom und Ausschnitt bleiben stehen."""
        preview = self.preview
        if preview and preview.get("pos") and len(preview.get("object_s") or []) == self.document.object_count                 and not self.map.input.get("error"):
            return preview
        return self.map.input

    def _draft_profiles(self):
        # Daten sofort übernehmen (Tests/Abfragen sehen den Entwurf), Neuzeichnen gedrosselt.
        for widget in (self.height, self.bank, self.cross):
            widget.preview = self._height_data() if widget is not self.cross else self.map.input
        if self.map.drag_point is None and self.map.rotate_center is None:
            self._show_input_profiles()
        elif not self.profile_timer.isActive():
            self.profile_timer.start()

    def _show_input_profiles(self):
        for widget in (self.height, self.bank, self.cross):
            widget.preview = self._height_data() if widget is not self.cross else self.map.input
            widget.update()
        index = self.document.selected
        if 0 <= index < len(self.map.input["object_s"]):
            self.set_station(self.map.input["object_s"][index])
        if self.map.input["error"]:
            self.status_label.setText(self.map.input["error"])

    def _refresh_objects(self):
        self.loading_list = True
        self.objects.clear()
        ml = self.document.ml
        art = ml.get("art", "unbekannt")
        if art == "kontrollpunkte":
            for i, point in enumerate(self.document.points):
                x, y, z = point_xyz(point)
                bank = point.get("querneigung_grad") if isinstance(point, dict) else None
                tilt = f"  ·  ∠ {zahl(abs(bank), 1)}°" if isinstance(bank, (int, float)) and abs(bank) >= .05 else ""
                where = self._object_place(i)
                item = QListWidgetItem(f"{i + 1:>4}   {where}X {x:.0f}  Z {z:.0f}  ·  {zahl(y, 1)} m{tilt}")
                item.setToolTip(tr("Control point {i}: X {x} m, Z {z} m, height {y} m", i=i + 1, x=zahl(x, 2), z=zahl(z, 2), y=zahl(y, 2))
                                + (f" · {where.strip(' ·')}" if where else ""))
                self.objects.addItem(item)
        elif art == "segmente":
            kinds = {"gerade": tr("Straight"), "bogen": tr("Arc"), "klothoide": tr("Clothoid")}
            for i, segment in enumerate(ml.get("segmente", [])):
                def num(value, unit, decimals=0):
                    if not isinstance(value, (float, int)):
                        return "?"
                    return zahl(value, decimals) + "°" if unit == "°" else zahl(value, decimals, unit)
                kind = segment.get("typ", "?")
                if kind == "bogen":
                    measure = f"R {num(segment.get('radius'), 'm')} · {num(segment.get('winkel'), '°')} {choice_text(segment.get('richtung', ''))}".rstrip()
                elif kind == "klothoide":
                    measure = f"{num(segment.get('laenge'), 'm')} {choice_text(segment.get('richtung', ''))}".rstrip()
                else:
                    measure = num(segment.get("laenge"), "m")
                if isinstance(segment.get("hoehe_ende"), (int, float)):
                    measure += tr(" · height {hoehe_ende}", hoehe_ende=zahl(segment['hoehe_ende'], 1))
                if isinstance(segment.get("querneigung_grad"), (int, float)) and abs(segment["querneigung_grad"]) >= .05:
                    measure += f" · ∠ {zahl(abs(segment['querneigung_grad']), 1)}°"
                name = segment.get("name")
                where = self._object_place(i).strip(" ·")
                text = (f"{i + 1:02}  " + (f"{name}  ·  " if name else "") + f"{kinds.get(kind, kind)} · {measure}"
                        + (f"  ·  {where}" if where else ""))
                item = QListWidgetItem(text)                 # eine Zeile (UX L6); der Tooltip zeigt alles
                item.setToolTip(text)
                self.objects.addItem(item)
        self._sync_list_selection()
        state = tr("Lap closed") if self.document.project.closed else tr("Lap open")
        what = {"kontrollpunkte": tr("Control points"), "segmente": tr("Segments")}.get(art, art)
        self.source_label.setText(f"{zahl(self.objects.count(), 0)} {what} · {state}")
        self.point_section.title = what.upper()
        self._point_section_update(self.objects.count())
        self.loading_list = False
        readonly = self.document.project.readonly
        editable = art in ("segmente", "kontrollpunkte") and not readonly
        reason = tr("Unknown project version: read-only.") if readonly else tr("CSV geometry is read-only.")
        self.add_button.setText(tr("+ Straight") if art == "segmente" else tr("+ Point"))
        self._object_buttons_layout(art)
        if hasattr(self, "close_action"):
            self._update_close_action(art, editable, reason)
        for button in (self.add_button, self.remove_button):
            button.setEnabled(editable and (button is self.add_button or self.document.selected >= 0))
            button.setToolTip(reason if not editable else tr("Select an object first.") if not button.isEnabled() else tr(("Takes effect immediately; "
                                                                                                                             "Ctrl+Z undoes.")))
        for i, button in enumerate(self.segment_buttons):
            button.setVisible(art == "segmente")
            button.setEnabled(editable and (i == 0 or self.document.selected >= 0))
            button.setToolTip(reason if readonly else tr("Select a segment first.") if not button.isEnabled() else tr(("Takes effect immediately; "
                                                                                                                          "Ctrl+Z undoes.")))
        self._update_gap_button()
        self._werkzeuge_zeigen()
        self.mode_actions["punkte"].setEnabled(editable and art == "kontrollpunkte")
        self.mode_actions["punkte"].setToolTip(tr("Click inserts a control point.") if editable else reason)
        if art != "kontrollpunkte" and hasattr(self, "map") and self.map.mode == "punkte":
            self.set_mode("auswahl", focus=False)
        self._update_bild_action()
        self._group_status()
        self._update_welcome()

    def _sync_list_selection(self):
        # Eine einzige Auswahloperation statt setSelected je Zeile (Rahmenauswahl über hunderte Punkte).
        self.objects.setCurrentRow(self.document.selected, QItemSelectionModel.NoUpdate)
        model = self.objects.model()
        selection = QItemSelection()
        rows = sorted(i for i in self.document.selected_indices if i < self.objects.count())
        start = None
        for k, row in enumerate(rows):
            if start is None:
                start = row
            if k + 1 == len(rows) or rows[k + 1] != row + 1:
                selection.select(model.index(start, 0), model.index(row, 0))
                start = None
        self.objects.selectionModel().select(selection, QItemSelectionModel.ClearAndSelect)

    def _list_selected(self):
        if not self.loading_list:
            self.loading_list = True
            self.document.select_many({self.objects.row(item) for item in self.objects.selectedItems()}, self.objects.currentRow())
            self.loading_list = False

    def _list_current_selected(self, index):
        if not self.loading_list and index in self.document.selected_indices and index != self.document.selected:
            self.loading_list = True
            self.document.select_many(self.document.selected_indices, index)
            self.loading_list = False

    def _selection_changed(self, index):
        for profile in (self.height, self.bank):
            profile.selected = set(self.document.selected_indices)
            profile.update()
        self._update_height_bar()
        self._update_gap_button()
        if not self.loading_list:
            self.loading_list = True
            self._sync_list_selection()
            self.loading_list = False
        editable = not self.document.project.readonly and self.document.ml.get("art") in ("segmente", "kontrollpunkte")
        self.remove_button.setEnabled(editable and index >= 0)
        self.remove_button.setToolTip(tr("Takes effect immediately; Ctrl+Z undoes.") if self.remove_button.isEnabled() else tr("Select an object first."))
        for button in (self.split_button,):
            button.setEnabled(editable and index >= 0)
            button.setToolTip(tr("Takes effect immediately; Ctrl+Z undoes.") if button.isEnabled() else tr("Select a segment first."))
        self._group_status()
        self._refresh_properties()
        self._cross_follow_selection()

    def _refresh_properties(self, *args):
        if not hasattr(self, "properties"):
            return
        raw = self.document.project.raw
        ml = self.document.ml
        category = self.category.currentData()
        entries = []
        defaults = self.defaults.get(category, {})
        values = raw.get(category, {})
        keys = list(defaults)
        autos = build_grid(self.document.project.manifest)              # Raster des Baus (UX A11)
        if category == "boxengasse":
            defaults = dict(defaults)
            defaults["pit_exit_boundary_m"] = self._pit_settings()["pit_exit_boundary_m"]
            if autos == 26:
                defaults["boxen"] = 13
        if category == "startaufstellung" and autos == 26:
            defaults = dict(defaults, anzahl=26)
        if category == "object":
            index = self.document.selected
            if len(self.document.selected_indices) > 1:
                values, keys = {}, []
                if ml.get("art") == "kontrollpunkte":
                    heights = [point_xyz(self.document.points[i])[1] for i in sorted(self.document.selected_indices)]
                    values = {"y": heights[0] if all(y == heights[0] for y in heights) else "—"}
                    keys = ["y"]
            elif ml.get("art") == "kontrollpunkte" and 0 <= index < len(self.document.points):
                point = self.document.points[index]
                x, y, z = point_xyz(point)
                values = dict(point) if isinstance(point, dict) else {}
                values.update(x=x, y=y, z=z)
                keys = ["x", "z", "y", "ecke_radius_m"] + self._width_keys(values)
            elif ml.get("art") == "segmente" and 0 <= index < len(ml.get("segmente", [])):
                values = dict(ml["segmente"][index])
                shape_keys = {"gerade": ["laenge"], "bogen": ["radius", "winkel", "richtung"] if values.get("winkel") is not None else ["radius", "laenge", "richtung"], "klothoide": ["laenge", "richtung", "radius_anfang", "radius_ende"]}
                keys = ["typ", "name"] + shape_keys.get(values.get("typ"), []) + ["hoehe_ende", "steigung_prozent"] + self._width_keys(values)
                if values.get("typ") != "klothoide":
                    # UX P5 (2.12.2026): Auswahl auto/an/aus und Länge statt Mischfeld „ja/nein/Länge“
                    keys += ["uebergang.art", "uebergang.laenge_m"]
                    values["uebergang.art"], values["uebergang.laenge_m"] = transition_fields(values.get("uebergang"))
            else:
                values, keys = {}, []
            if keys and len(self.document.selected_indices) <= 1:
                if not self.bank_feature:      # sonst steht die Querneigung im Querneigungsfeld darüber
                    keys.append("querneigung_grad")
                values["asymmetrisch"] = True if "breite_links" in keys else None
                halves = self._current_halves(index)               # Breite hier (auch aus Profilabschnitten)
                defaults = dict(defaults, asymmetrisch=False, breite=round(sum(halves), 2) if halves else None,
                                **{"uebergang.art": "auto"})
        elif category == "mittellinie":
            keys = ["abtastung_m", "approximation_m", "glaettung_m", "hoehen_glaettung_m", "hoehe_monoton", "schliessen",
                    "max_schliessfehler_m"]
            values = dict(ml)
            if ml.get("art") == "segmente":
                # Klothoiden-Übergänge: verschachtelte Felder als „uebergaenge.<name>“ zeigen
                rules = ml.get("uebergaenge") if isinstance(ml.get("uebergaenge"), dict) else {}
                fallback = defaults.get("uebergaenge") if isinstance(defaults.get("uebergaenge"), dict) else TRANSITION_DEFAULTS
                defaults = dict(defaults)
                for name in TRANSITION_DEFAULTS:
                    keys.append("uebergaenge." + name)
                    values["uebergaenge." + name] = rules.get(name)
                    defaults["uebergaenge." + name] = fallback.get(name, TRANSITION_DEFAULTS[name])
        elif category == "start":
            keys = ["x", "z", "hoehe", "richtung_grad"] if ml.get("art") == "segmente" else []
            values = ml.get("start", {})
            defaults = {key: 0.0 for key in keys}
        elif category == "kameras":
            keys, values, defaults = self._camera_properties(raw)
        elif category == "kurven_einzeln":
            keys, values, defaults = self._corner_properties(raw)
        elif category == "bruecken_einzeln":
            keys, values, defaults = self._bridge_properties(raw)
        elif category in LISTS:
            spec = LISTS[category]
            items = self._list_items(raw, category)
            previous = self.section_choice.currentIndex()
            titles = [spec["title"](i, z) for i, z in enumerate(items)]
            if [self.section_choice.itemText(i) for i in range(self.section_choice.count())] != titles:
                self.section_choice.blockSignals(True)
                self.section_choice.clear()
                self.section_choice.addItems(titles)
                self.section_choice.setCurrentIndex(max(0, min(previous, len(items) - 1)))
                self.section_choice.blockSignals(False)
            i = self.section_choice.currentIndex()
            values = items[i] if 0 <= i < len(items) else {}
            keys = list(spec["keys"]) if items else []
            defaults = {"partial": True, "partial_versatz_m": 60.0} if category == "xmode_zonen" else {}
        if not keys and isinstance(values, dict) and category not in ("object", "start") and category not in LISTS:
            keys = list(values)
        for key in keys:
            if key in ("art", "abschnitte", "csv_achsen", "umkehren", "zonen") or key in HIDDEN_FIELDS.get(category, ()):
                continue
            if isinstance(defaults.get(key), dict):
                continue
            entries.append((key, values.get(key), defaults.get(key), LABELS.get(key, key)))
        entries, fein = split_basic(category, entries)                  # UX A10: Grundwerte oben
        self.properties.populate(entries, self.document.project.readonly, category)
        self._show_fine_rows(category, fein)
        listed = category in LISTS
        self.section_choice.setVisible(listed or category in ("kameras", "kurven_einzeln", "bruecken_einzeln"))
        self.scale_button.setVisible(category == "fahrbahn")
        self._update_pit_gap(category)
        punkt = (raw.get("start_ziel") or {}).get("punkt") if isinstance(raw.get("start_ziel"), dict) else None
        self.finish_cursor_button.setVisible(category == "start_ziel")
        self.finish_cursor_button.setEnabled(not self.document.project.readonly and bool(self.preview))
        self.finish_clear_button.setVisible(category == "start_ziel" and bool(punkt))
        self.finish_clear_button.setEnabled(not self.document.project.readonly)
        for button in (self.camera_auto_button, self.camera_reset_button):
            button.setVisible(category == "kameras")
            button.setEnabled(not self.document.project.readonly and self.camera_lage is not None and bool(self.preview))
        self.scale_button.setEnabled(not self.document.project.readonly)
        for button in (self.add_section_button, self.remove_section_button):
            button.setVisible(listed)
            button.setEnabled(not self.document.project.readonly)
            button.setToolTip(tr("Unknown project version: read-only.") if self.document.project.readonly else tr(("Takes effect immediately; "
                                                                                                                      "Ctrl+Z undoes.")))
        if listed:
            self.add_section_button.setText(tr(LISTS[category]["add"]))
            self.remove_section_button.setText(tr(LISTS[category]["remove"]))
        self.remove_section_button.setEnabled(not self.document.project.readonly and self.section_choice.count() > 0)
        if self.section_choice.count() == 0:
            self.remove_section_button.setToolTip(tr("Create a {noun} first.", noun=tr(LISTS.get(category, LISTS['sections'])['noun'])))
        text = tr("Double-click to change, Enter applies. Italic = default value.")
        if category == "object":
            if len(self.document.selected_indices) > 1:
                text = tr("{anzahl} objects selected. ", anzahl=len(self.document.selected_indices)) + (tr(("Set the height for all; — = "
                                                                                                           "mixed values. Rotate: round "
                                                                                                           "handle above the selection "
                                                                                                           "box.")) if self.document.points
                    else tr("Whole track: drag on the map = move, round handle = rotate.") if self.document.rotatable() == "strecke"
                    else tr("Group move: first convert to control points."))
            elif self.document.selected < 0:
                text = tr("Nothing selected – click an object in the map or list, or choose what to set up:")
        if category == "sections":
            text += tr(" Metres from the input origin; where sections overlap, the later one wins.")
        if category == "boxengasse":
            text += tr(" Left/right apply in driving direction.")
            if autos == 26:
                text += " " + tr("With 26 cars the build places 13 pit boxes.")
        if category == "boxengasse" and self.pit_gap.isVisible():
            text += " " + tr("The shape along the pit lane is set in the diagram below (double-click adds a point).")
        if category == "start_ziel":
            if punkt:
                text += " " + tr("Finish line fixed at X {x} · Z {z}; the distance from the input origin is not used.",
                                 x=zahl(punkt[0], 1), z=zahl(punkt[1], 1))
            else:
                text += " " + tr("Or click the track to put the station cursor there and use the button below.")
        if category == "startaufstellung":
            eigene_zahl = (raw.get("startaufstellung") or {}).get("anzahl")
            text += " " + tr("Slots for {cars} cars (Build → Grid); Count follows the grid unless you set your own.",
                             cars=autos)
            if autos == 26 and eigene_zahl not in (None, 26):
                text += " " + tr("With 26 cars the build always places 26 slots.")
            elif isinstance(eigene_zahl, (int, float)) and not isinstance(eigene_zahl, bool) and eigene_zahl < autos:
                text += " " + tr("Your count {n} is less than {cars} cars: the build adds the missing slots straight "
                                 "behind the last one, without check SA-01.", n=int(eigene_zahl), cars=autos)
        if category == "ideallinie":
            text = (tr("Racing line of the generator (driving line, braking lines, AI profile). The default works "
                       "iteratively with fine back-projection and minimum-time refinement. Italic = default."))
        if category == "bremsmarker":
            text = (tr("Distance boards (50/100/150/200/250 m) before corners with heavy braking, on the side of the "
                       "racing line. 50 and 100 m from the minimum speed loss, each further 50 m board for 50 km/h "
                       "more speed loss. Appear in game after building."))
        if category == "drs_zonen":
            text = (tr("Custom DRS zones replace the automatic ones. Metres from the finish line in driving direction. "
                       "A new zone is created at the station cursor; drag the squares on the map."))
        if category == "kameras":
            text = self._camera_hint()
        if category == "kurven_einzeln":
            text = self._corner_hint()
        if category == "bruecken_einzeln":
            text = self._bridge_hint()
        if category == "start" and ml.get("art") != "segmente":
            # I8-9 (Issue #8): bisher leere Tabelle ohne Erklärung bei Kontrollpunkt-Strecken
            text = tr("Segment start only applies to tracks made of segments (start point and direction of the first "
                      "segment). A track of control points starts at its points: move them on the map. The finish "
                      "line is set under Start / finish.")
        look = category == "aussehen" and hasattr(self, "look_panel")
        if hasattr(self, "look_panel"):
            self.look_panel.setVisible(look)
        if look:
            self.look_panel.load()
            text = tr("How the track looks and is named in the game. Every build uses these values, the game look of "
                      "the 3D view shows the surface. Ctrl+Z undoes.")
        if category == "xmode_zonen":
            text = (tr("Straight Mode (2026 aero) – custom zones replace the base package zones. Metres from the finish; "
                       "crossing the finish line is allowed. Partial zone as in the originals (default 60 m after the "
                       "start). New zone at the station cursor; drag the squares on the map."))
        self.scope_hint.setText(text)
        # Übersicht im Leerzustand, Punkte ● in der Klappliste, „← Overview“ (UX A9/P1, 2.12.2026)
        from .uebersicht_ui import eigene_werte
        eigene = eigene_werte(raw, self.document.project.manifest)
        leer = (category == "object" and self.document.selected < 0 and len(self.document.selected_indices) <= 1)
        self.overview.setVisible(leer)
        if leer:
            self.overview.zeigen(eigene, ohne=() if ml.get("art") == "segmente" else ("start",))
        self.overview_back.setVisible(category != "object")
        self.overview_back.setText(tr("← Overview") if self.document.selected < 0 else tr("← Selected object"))
        self._mark_categories(eigene)
        filled = self.properties.rowCount() > 0                         # leere Tabelle zeigt nichts Nützliches
        self.properties.setVisible(filled)
        self.right_layout.setStretch(self.right_stretch, 1)    # Rest der Spalte unten frei (Tabelle wächst nicht mehr)
        self.properties.updateGeometry()
        self._refresh_bank_panel()
        self._update_zone_overlay()
        if category == "kameras" and getattr(self, "_kategorie_vorher", None) != "kameras":
            self._kameras_einblenden()
        self._kategorie_vorher = category
        self._update_camera_overlay()
        highlight = {"start_ziel": "start", "startaufstellung": "grid", "sektoren": "sektoren"}.get(category)
        if hasattr(self, "map") and self.map.highlight != highlight:
            self.map.highlight = highlight
            self.map.viewport().update()

    def _show_fine_rows(self, category, fein):
        """Feinabstimmung ein-/ausklappen (UX A10): die Zeilen bleiben in der Tabelle (Reihenfolge wie ``entries``)."""
        self._fein = (category, list(fein))
        offen = category in self._fein_offen
        for row in range(self.properties.rowCount()):
            self.properties.setRowHidden(row, row in fein and not offen)
        self.fine_toggle.setVisible(bool(fein))
        # Höhe folgt den sichtbaren Zeilen (höchstens MAX_HOEHE); nicht stauchen, lieber rollt die rechte Spalte
        self.properties.setMinimumHeight(self.properties.sizeHint().height())
        self.properties.updateGeometry()
        if not fein:
            return
        eigene = sum(1 for row in fein if self.properties.entries[row][1] is not None)
        if offen:
            self.fine_toggle.setText(tr("▾ Hide fine tuning"))
        else:
            text = trn(len(fein), "▸ Fine tuning · {n} more field", "▸ Fine tuning · {n} more fields")
            if eigene:
                text += " · " + trn(eigene, "{n} with your own value", "{n} with your own values")
            self.fine_toggle.setText(text)

    def _toggle_fine(self):
        category, fein = self._fein
        if category is not None:
            self._fein_offen ^= {category}
            self._show_fine_rows(category, fein)

    def finish_at_cursor(self):
        """Ziellinie an den Stationscursor (UX P5): ``start_ziel.punkt`` = Lage der Mittellinie dort."""
        preview = self.preview
        if not preview or not preview.get("s") or self.preview_revision != self.document.revision:
            self.status_label.setText(tr("The finish line needs an up-to-date preview (Ctrl+Enter)."))
            return
        station = float(self.map.station or 0.0) % float(preview["length"])
        i = min(range(len(preview["s"])), key=lambda i: abs(preview["s"][i] - station))
        x, z = round(float(preview["pos"][i][0]), 1), round(float(preview["pos"][i][2]), 1)
        self.document.edit(tr("Move finish line"),
                           lambda raw, meta: raw.setdefault("start_ziel", {}).__setitem__("punkt", [x, z]))

    def finish_clear(self):
        """Festen Zielpunkt entfernen: wieder die Strecke ab Eingabeursprung (``start_ziel.s``)."""
        self.document.edit(tr("Move finish line"), lambda raw, meta: (raw.get("start_ziel") or {}).pop("punkt", None))

    def _object_buttons_layout(self, art):
        """Knöpfe der Objektliste anordnen (UX L6): Segmente 2 × 2 (+ Gerade, + Bogen / Teilen, Löschen),
        Kontrollpunkte eine Zeile (+ Punkt, Löschen)."""
        lage = ((self.add_button, 0, 0), (self.arc_button, 0, 1), (self.split_button, 1, 0), (self.remove_button, 1, 1)) \
            if art == "segmente" else ((self.add_button, 0, 0), (self.remove_button, 0, 1))
        if getattr(self, "_knopf_lage", None) == art:
            return
        self._knopf_lage = art
        for button, zeile, spalte in lage:
            self.object_buttons.addWidget(button, zeile, spalte)
        for button in (self.arc_button, self.split_button):
            button.setVisible(art == "segmente")

    def _mark_categories(self, eigene):
        """Punkt ● vor Kategorien mit eigenen Werten in der Klappliste (UX P1); nur bei Änderung neu setzen."""
        if self._markiert == eigene:
            return
        from .uebersicht_ui import punkt_symbol
        self._markiert = set(eigene)
        an, aus = punkt_symbol(True), punkt_symbol(False)
        for i in range(self.category.count()):
            key = self.category.itemData(i)
            if key:
                self.category.setItemIcon(i, an if key in eigene else aus)

    # ------------------------------------------------------------------ Höhenprofil bearbeiten
    def _input_geometry(self):
        revision, geometry = self._geometry_cache
        if revision != self.document.revision or geometry is None:
            geometry = input_geometry(self.document)
            self._geometry_cache = (self.document.revision, geometry)
        return geometry

    def _height_nodes(self, data):
        """Griffe für das Höhenprofil: Kontrollpunkte bzw. Segmentenden an ihrer Station in ``data``."""
        ml = self.document.ml
        art = ml.get("art")
        self.height.editable = not self.document.project.readonly and not ml.get("umkehren")
        if art not in ("segmente", "kontrollpunkte"):
            return []
        stations, length = data.get("object_s") or [], float(data["length"])
        if art == "kontrollpunkte":
            points = self.document.points
            if len(stations) != len(points):
                return []
            return [{"index": i, "s": float(stations[i]), "y": point_xyz(p)[1]} for i, p in enumerate(points)]
        geometry = self._input_geometry()
        segments = geometry["segments"]
        if geometry["error"] or len(stations) != len(segments) or not segments:
            return []
        n = len(segments)
        nodes = []
        for i, entry in enumerate(segments):
            s = float(stations[i + 1]) if i + 1 < n else (length if data.get("input") else float(stations[0]))
            nodes.append({"index": i, "s": s, "y": float(entry["end"][1])})
        return nodes

    def _update_height_bar(self):
        self._update_bank_bar()
        if not hasattr(self, "height_info"):
            return
        nodes = {n["index"]: n for n in self.height.nodes()} if self.height.preview else {}
        chosen = sorted((i for i in self.document.selected_indices if i in nodes), key=lambda i: nodes[i]["s"])
        editable = self.height.editable and bool(nodes)
        need = {"uebergang": 3, "rampe": 3, "eben": 2, "glaetten": 3}
        for key, button in self.height_buttons.items():
            button.setEnabled(editable and len(chosen) >= need[key])
        if not nodes:
            self.height_info.setText(tr("Editing heights: needs a closed lap with a preview."))
        elif len(chosen) < 2:
            self.height_info.setText(tr(("Drag horizontally to select a range A→B · drag vertically to change the "
                                         "height.")))
        else:
            a, b = nodes[chosen[0]], nodes[chosen[-1]]
            run = b["s"] - a["s"]
            grade = (b["y"] - a["y"]) / run * 100 if run > 1e-6 else 0.0
            self.height_info.setText(tr("A→B: {anzahl} points · {run} · height {y} → {y2} m · Ø {grade} %", anzahl=len(chosen), run=zahl(run, 0, 'm'), y=zahl(a['y'], 1), y2=zahl(b['y'], 1), grade=zahl(grade, 1)))

    def _bank_nodes(self, data):
        """Griffe für das Querneigungsprofil: Kontrollpunkte an ihrer Station, Segmente in ihrer Mitte; Wert = wirksame
        Querneigung der Eingabe (``neigung.current_values``). Zwischengespeichert je Bearbeitungsstand."""
        ml = self.document.ml
        art = ml.get("art")
        self.bank.editable = not self.document.project.readonly and not ml.get("umkehren")
        if art not in ("segmente", "kontrollpunkte"):
            return []
        key = (self.document.revision, self.document.undo.index(), id(data), len(data.get("object_s") or []))
        if self._bank_nodes_cache[0] == key:
            return self._bank_nodes_cache[1]
        stations, length = data.get("object_s") or [], float(data["length"])
        values = neigung.current_values(self.document.project.raw, self.document.project.closed)
        nodes = []
        if values and len(stations) == len(values):
            if art == "kontrollpunkte":
                nodes = [{"index": i, "s": float(s), "y": float(v)} for i, (s, v) in enumerate(zip(stations, values))]
            else:
                closed, n = self.document.project.closed, len(values)
                for i, v in enumerate(values):
                    a = float(stations[i])
                    b = float(stations[(i + 1) % n]) if i + 1 < n or closed else length
                    if b <= a:
                        b += length
                    mid = (a + b) / 2
                    nodes.append({"index": i, "s": mid % length if closed else mid, "y": float(v)})
        self._bank_nodes_cache = (key, nodes)
        return nodes

    def _update_bank_bar(self):
        if not hasattr(self, "bank_info"):
            return
        nodes = {n["index"]: n for n in self.bank.nodes()} if self.bank.preview else {}
        chosen = sorted((i for i in self.document.selected_indices if i in nodes), key=lambda i: nodes[i]["s"])
        editable = self.bank.editable and bool(nodes)
        need = {"uebergang": 3, "rampe": 3, "eben": 2, "glaetten": 3}
        for key, button in self.bank_buttons.items():
            button.setEnabled(editable and len(chosen) >= need[key])
        if not nodes:
            self.bank_info.setText(tr("Editing banking needs a closed lap with a preview."))
        elif len(chosen) < 2:
            self.bank_info.setText(tr(("Drag horizontally to select a range A→B · drag vertically to change the "
                                       "banking.")))
        else:
            a, b = nodes[chosen[0]], nodes[chosen[-1]]
            self.bank_info.setText(tr("A→B: {anzahl} points · {run} · banking {y}° → {y2}°", anzahl=len(chosen),
                                      run=zahl(b["s"] - a["s"], 0, "m"), y=zahl(a["y"], 1), y2=zahl(b["y"], 1)))

    def set_banks(self, changes):
        """Neue Querneigung {Objektindex: Grad} in einem Undo-Schritt (Begrenzung wie im Querneigungsfeld)."""
        art = self.document.ml.get("art")
        if not changes or self.document.project.readonly or art not in ("segmente", "kontrollpunkte"):
            return
        closed = self.document.project.closed
        target = {i: max(-BANK_LIMIT, min(BANK_LIMIT, round(float(v), 2))) for i, v in changes.items()}
        count = len(target)
        self.document.edit(tr("Change banking") if count == 1 else tr("Change banking ({count} points)", count=count),
                           lambda raw, meta: neigung.set_values(raw, target, closed))
        self.status_label.setText(trn(count, "Banking of {n} point changed · Ctrl+Z undoes.",
                                      "Banking of {n} points changed · Ctrl+Z undoes."))

    def set_heights(self, changes):
        """Neue Eingabehöhen {Objektindex: m} in einem Undo-Schritt. Segmente: alle Endhöhen werden fest
        eingetragen (statt relativer Steigung), damit sich die übrigen Punkte nicht mitbewegen."""
        art = self.document.ml.get("art")
        if not changes or self.document.project.readonly or art not in ("segmente", "kontrollpunkte"):
            return
        if art == "kontrollpunkte":
            def operation(raw, meta):
                points = raw["mittellinie"]["punkte"]
                for i, y in changes.items():
                    points[i] = set_point(points[i], y=round(float(y), 3))
        else:
            ends = [float(entry["end"][1]) for entry in self._input_geometry()["segments"]]

            def operation(raw, meta):
                segments = raw["mittellinie"]["segmente"]
                for j, segment in enumerate(segments[:len(ends)]):
                    if segment.get("hoehe_ende") is None:
                        segment["hoehe_ende"] = round(ends[j], 3)
                    segment.pop("steigung_prozent", None)
                for i, y in changes.items():
                    segments[i]["hoehe_ende"] = round(float(y), 3)
        count = len(changes)
        self.document.edit(tr("Change height") if count == 1 else tr("Change height ({count} points)", count=count), operation)
        self.status_label.setText(trn(count, "Height of {n} point changed · Ctrl+Z undoes.",
                                      "Height of {n} points changed · Ctrl+Z undoes."))

    def height_tool(self, tool):
        self._profile_tool(self.height, self.set_heights, tool)

    def bank_tool(self, tool):
        self._profile_tool(self.bank, self.set_banks, tool)

    def _profile_tool(self, view, apply, tool):
        """Werkzeuge Übergang/Rampe/Gleich/Glätten/Eingeben für Höhen- und Querneigungsprofil (``apply`` schreibt)."""
        nodes = {n["index"]: n for n in view.nodes()}
        chosen = sorted((i for i in self.document.selected_indices if i in nodes), key=lambda i: nodes[i]["s"])
        if not chosen:
            return
        ordered = sorted(nodes.values(), key=lambda n: n["s"])
        rank = {n["index"]: k for k, n in enumerate(ordered)}
        if tool == "uebergang" and len(chosen) >= 3:
            apply(smooth_transition(ordered, rank[chosen[0]], rank[chosen[-1]]))
            return
        if tool == "rampe" and len(chosen) >= 3:
            a, b = nodes[chosen[0]], nodes[chosen[-1]]
            run = max(b["s"] - a["s"], 1e-6)
            apply({i: a["y"] + (b["y"] - a["y"]) * (nodes[i]["s"] - a["s"]) / run for i in chosen[1:-1]})
        elif tool == "eben" and len(chosen) >= 2:
            mean = sum(nodes[i]["y"] for i in chosen) / len(chosen)
            apply({i: mean for i in chosen})
        elif tool == "glaetten":
            if len(chosen) >= 3:
                apply(smooth_range(ordered, rank[chosen[0]], rank[chosen[-1]]))
            else:                                   # einzelner Punkt: mit den Nachbarn mitteln
                closed = self.document.project.closed or self.document.ml.get("art") == "segmente"
                new = {}
                for i in chosen:
                    k = rank[i]
                    if not closed and k in (0, len(ordered) - 1):
                        continue
                    before, after = ordered[(k - 1) % len(ordered)], ordered[(k + 1) % len(ordered)]
                    new[i] = (before["y"] + 2 * nodes[i]["y"] + after["y"]) / 4
                apply(new)
        elif tool == "eingeben":
            from PySide6.QtWidgets import QInputDialog
            first = nodes[chosen[0]]["y"]
            if view.kind == "height":
                value, ok = QInputDialog.getDouble(self, tr("Enter height"),
                                                   trn(len(chosen), "Height in m for {n} point:", "Height in m for {n} points:"),
                                                   round(first, 2), -500.0, 1500.0, 2)
            else:
                value, ok = QInputDialog.getDouble(
                    self, tr("Enter banking"),
                    trn(len(chosen), "Banking in ° for {n} point (+ = left higher):",
                        "Banking in ° for {n} points (+ = left higher):"),
                    round(first, 1), -BANK_LIMIT, BANK_LIMIT, 1)
            if ok:
                apply({i: value for i in chosen})

    # ------------------------------------------------------------------ Querneigung
    def _bank_context(self):
        raw, closed = self.document.project.raw, self.document.project.closed
        try:
            return neigung.current_values(raw, closed), neigung.turns(raw, closed)
        except (ValueError, TypeError, KeyError, ZeroDivisionError):
            return [], []

    def _refresh_bank_panel(self):
        if not hasattr(self, "bank_panel"):
            return
        art = self.document.ml.get("art")
        shown = self.category.currentData() == "object" and art in ("segmente", "kontrollpunkte") and self.bank_feature
        shown = shown and self.map.mode not in ("umgebung", "streuen")    # dort brauchen Auswahl und Gelände den Platz
        # ohne Auswahl nur im Reiter Querneigung; „Alle Kurven automatisch“ steht auch im Menü Bearbeiten
        shown = shown and bool(self.document.selected_indices or self.results.currentWidget() is self.bank_page)
        self.bank_panel.setVisible(shown)
        if not shown:
            return
        values, turns = self._bank_context()
        chosen = sorted(i for i in self.document.selected_indices if i < len(values))
        self.bank_panel.show_selection([values[i] for i in chosen], [turns[i][0] for i in chosen], len(chosen),
                                       not self.document.project.readonly)

    def apply_bank(self, magnitude, side):
        values, turns = self._bank_context()
        chosen = [i for i in sorted(self.document.selected_indices) if i < len(turns)]
        if not chosen:
            return
        if side in ("innen", "aussen") and magnitude and not any(turns[i][0] for i in chosen):
            self.status_label.setText(tr("Straights have no corner inside – choose “left higher” or “right higher”."))
            return
        target = {i: neigung.signed(magnitude, side, turns[i][0]) for i in chosen}
        if all(abs(values[i] - v) < 1e-6 for i, v in target.items()):
            return
        closed = self.document.project.closed
        noun = tr("Banking") if len(chosen) == 1 else tr("Banking ({anzahl} objects)", anzahl=len(chosen))
        what = tr("flat") if not magnitude else f"{zahl(magnitude, 1)}° {tr(neigung.SIDES[side])}"
        self.document.edit(f"{noun}: {what}", lambda raw, meta: neigung.set_values(raw, target, closed))

    def auto_bank(self, maximum):
        if self.document.ml.get("art") not in ("segmente", "kontrollpunkte"):
            return
        closed = self.document.project.closed
        values = neigung.auto_values(self.document.project.raw, closed, maximum)
        self.document.edit(tr("Banking: all corners automatically (up to {maximum}°)", maximum=zahl(maximum, 1)),
                           lambda raw, meta: neigung.set_values(raw, values, closed))
        banked = sum(1 for v in values.values() if abs(v) >= .05)
        self.status_label.setText(trn(banked, ("{n} object banked towards the corner inside (up to {maximum}°) · "
                                               "Ctrl+Z undoes."),
                                      ("{n} objects banked towards the corner inside (up to {maximum}°) · Ctrl+Z "
                                       "undoes."),
                                      maximum=zahl(maximum, 1)))

    def flatten_bank(self):
        self.document.edit(tr("Banking: whole track flat"), lambda raw, meta: neigung.flatten(raw))

    @staticmethod
    def _width_keys(values):
        """Breite eines Objekts: Gesamtbreite; Halbbreiten nur, wenn links/rechts verschieden sind."""
        links, rechts = values.get("breite_links") is not None, values.get("breite_rechts") is not None
        if links and rechts:                   # beide gesetzt: die Gesamtbreite wirkt nicht mehr
            return ["asymmetrisch", "breite_links", "breite_rechts"]
        if links or rechts:
            return ["breite", "asymmetrisch", "breite_links", "breite_rechts"]
        return ["breite", "asymmetrisch"]

    def _current_halves(self, index):
        """Halbbreiten (links, rechts) am Objekt ``index`` laut Vorschau; None ohne passende Vorschau."""
        p = self.preview or {}
        stations = p.get("object_s") or []
        if not 0 <= index < len(stations) or not p.get("wl") or not p.get("s"):
            return None
        i = min(range(len(p["s"])), key=lambda k: abs(p["s"][k] - stations[index]))
        return round(float(p["wl"][i]), 2), round(float(p["wr"][i]), 2)

    def _set_asymmetric(self, raw, target, on, halves):
        """Schalter „asymmetrische Breite“: Halbbreiten anlegen (Startwert: Breite am Objekt laut Vorschau,
        sonst die halbe Gesamtbreite) bzw. zur Gesamtbreite zusammenführen."""
        if halves is None:
            fahrbahn = raw.get("fahrbahn") if isinstance(raw.get("fahrbahn"), dict) else {}
            half = (target.get("breite") or fahrbahn.get("breite") or self.defaults.get("fahrbahn", {}).get("breite")
                    or ROAD_WIDTH) / 2
            halves = (half, half)
        links, rechts = target.get("breite_links"), target.get("breite_rechts")
        if on:
            target["breite_links"] = links if links is not None else halves[0]
            target["breite_rechts"] = rechts if rechts is not None else halves[1]
        elif links is not None or rechts is not None:
            total = (links if links is not None else halves[0]) + (rechts if rechts is not None else halves[1])
            target.pop("breite_links", None)
            target.pop("breite_rechts", None)
            target["breite"] = round(total, 3)

    @staticmethod
    def update_fields(target, changes):
        for key, value in changes.items():
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value

    def apply_properties(self):
        try:
            changes = self.properties.changes()
            if not changes:
                return                                 # nichts geändert (z. B. nur das Häkchen nachgeführt, UX P7)
            category = self.category.currentData()
            index = self.document.selected
            section = self.section_choice.currentIndex()
            if category == "object" and len(self.document.selected_indices) > 1:
                if "y" in changes:
                    if changes["y"] is None:
                        raise ValueError(tr("Coordinates must not be empty."))
                    self.document.move_selection(y=changes["y"])
                    QTimer.singleShot(0, self._refresh_properties)
                return
            halves = self._current_halves(index) if "asymmetrisch" in changes else None

            def operation(raw, meta):
                if category == "object":
                    ml = raw["mittellinie"]
                    fields = {key: value for key, value in changes.items() if key != "asymmetrisch"}
                    if ml["art"] == "kontrollpunkte":
                        point = ml["punkte"][index]
                        coords = {key: fields[key] for key in ("x", "y", "z") if key in fields}
                        if any(value is None for value in coords.values()):
                            raise ValueError(tr("Coordinates must not be empty."))
                        updated = set_point(point, **coords)
                        attrs = {key: value for key, value in fields.items() if key not in coords}
                        if (attrs or "asymmetrisch" in changes) and not isinstance(updated, dict):
                            x, y, z = point_xyz(updated)
                            updated = {"x": x, "y": y, "z": z}
                        if attrs:
                            self.update_fields(updated, attrs)
                        if "asymmetrisch" in changes:
                            self._set_asymmetric(raw, updated, bool(changes["asymmetrisch"]), halves)
                        ml["punkte"][index] = updated
                    else:
                        if "typ" in changes and changes["typ"] != ml["segmente"][index].get("typ"):
                            self.document.change_type(ml["segmente"][index], changes["typ"])
                        segment = ml["segmente"][index]
                        if "uebergang.art" in fields or "uebergang.laenge_m" in fields:
                            art_alt, laenge_alt = transition_fields(segment.get("uebergang"))
                            wert = transition_value(fields.pop("uebergang.art", art_alt),
                                                    fields.pop("uebergang.laenge_m", laenge_alt))
                            if wert is None:
                                segment.pop("uebergang", None)
                            else:
                                segment["uebergang"] = wert
                        self.update_fields(segment, fields)
                        if "asymmetrisch" in changes:
                            self._set_asymmetric(raw, ml["segmente"][index], bool(changes["asymmetrisch"]), halves)
                elif category == "kameras":
                    self._apply_camera_changes(raw, section, changes)
                elif category == "kurven_einzeln":
                    self._apply_corner_changes(raw, section, changes)
                elif category == "bruecken_einzeln":
                    self._apply_bridge_changes(raw, section, changes)
                elif category in LISTS:
                    self.update_fields(self._list_items(raw, category, create=True)[section], changes)
                elif category == "start":
                    self.update_fields(raw["mittellinie"].setdefault("start", {}), changes)
                elif category == "mittellinie":
                    nested = {key.split(".", 1)[1]: value for key, value in changes.items() if key.startswith("uebergaenge.")}
                    self.update_fields(raw["mittellinie"], {key: value for key, value in changes.items() if not key.startswith("uebergaenge.")})
                    if nested:
                        rules = raw["mittellinie"].get("uebergaenge")
                        rules = dict(rules) if isinstance(rules, dict) else {}
                        self.update_fields(rules, nested)
                        if rules:
                            raw["mittellinie"]["uebergaenge"] = rules
                        else:
                            raw["mittellinie"].pop("uebergaenge", None)
                else:
                    self.update_fields(raw.setdefault(category, {}), changes)
            if changes:
                self.document.edit(tr("Change property"), operation)
                # Während Qt den Zell-Editor schließt, dessen Widgets nicht ersetzen.
                self.properties.blockSignals(True)
                for row, (key, actual, fallback, label) in enumerate(self.properties.entries):
                    if key in changes:
                        self.properties.item(row, 1).setData(Qt.UserRole, self.properties.item(row, 1).text())
                        self.properties.entries[row] = (key, changes[key], fallback, label)
                self.properties.blockSignals(False)
                QTimer.singleShot(0, self._refresh_after_edit)
        except (ValueError, TypeError, KeyError, IndexError) as error:
            self.status_label.setText(tr("Invalid input: {error} · correct the field; your input is kept.", error=error))

    def _update_pit_gap(self, category=None):
        """Diagramm „Abstand der Boxengasse“ nur in der Kategorie Pit lane und nur mit aktiver Gasse."""
        category = category or self.category.currentData()
        box = dict(self.defaults.get("boxengasse") or {})
        box.update(self.document.project.raw.get("boxengasse") or {})
        show = category == "boxengasse" and bool(box.get("aktiv"))
        self.pit_gap.setVisible(show)
        if not show:
            return
        length = float(box.get("einfahrt_vor_start_m") or 0.0) + float(box.get("ausfahrt_nach_start_m") or 0.0)
        computed = None
        if self.preview and not self.map.stale:
            computed = self.preview.get("pit_gap")
            if computed and computed.get("laenge"):
                length = float(computed["laenge"])       # tatsächliche Länge (kurze Gasse, Steilkurve)
        self.pit_gap.set_data(box.get("verlauf"), box.get("abstand_fahrbahn"), length, computed,
                              not self.document.project.readonly)

    def apply_pit_gap(self, points):
        """Verlauf aus dem Diagramm in die Definition schreiben (Strg+Z macht es rückgängig)."""
        def operation(raw, meta):
            box = raw.setdefault("boxengasse", {})
            if points:
                box["verlauf"] = [[round(float(u), 1), round(float(a), 1)] for u, a in points]
            else:
                box.pop("verlauf", None)
        try:
            self.document.edit(tr("Change pit lane distance"), operation)
            QTimer.singleShot(0, self._refresh_after_edit)
        except (ValueError, TypeError, KeyError) as error:
            self.status_label.setText(tr("Invalid input: {error} · correct the field; your input is kept.", error=error))

    def _refresh_after_edit(self):
        if self.properties.state() != QAbstractItemView.EditingState and not self.properties.pending():
            self._refresh_properties()

    @staticmethod
    def _list_items(raw, category, create=False):
        first, second = LISTS[category]["path"]
        if create:
            return raw.setdefault(first, {}).setdefault(second, [])
        return (raw.get(first) or {}).get(second) or []

    def _track_length(self):
        if self.preview and self.preview.get("length"):
            return float(self.preview["length"])
        return float(self.map.input.get("length") or 1000.0)

    def _new_list_item(self, category):
        if category == "sections":
            return {"von_s": 0, "bis_s": 100}
        L = self._track_length()
        s = float(self.map.station or 0.0) % L
        if category == "drs_zonen":
            return {"erkennung_m": round((s - 150) % L, 1), "aktivierung_m": round(s, 1), "ende_m": round((s + 500) % L, 1)}
        return {"von_m": round(s, 1), "bis_m": round((s + 500) % L, 1)}

    def add_section(self):
        category = self.category.currentData()
        if category not in LISTS:
            return
        item = self._new_list_item(category)
        self.document.edit(tr("Create {noun}", noun=tr(LISTS[category]['noun'])), lambda raw, meta: self._list_items(raw, category, create=True).append(item))
        self._refresh_properties()
        self.section_choice.setCurrentIndex(self.section_choice.count() - 1)

    def remove_section(self):
        category = self.category.currentData()
        index = self.section_choice.currentIndex()
        if category in LISTS and index >= 0:
            self.document.edit(tr("Delete {noun}", noun=tr(LISTS[category]['noun'])), lambda raw, meta: self._list_items(raw, category).pop(index))

    # ------------------------------------------------------------------ DRS / Straight Mode auf der Karte
    def _update_zone_overlay(self):
        if not hasattr(self, "map"):
            return
        raw = self.document.project.raw
        zones = []
        own_drs = self._list_items(raw, "drs_zonen")
        own_x = self._list_items(raw, "xmode_zonen")
        preview_zones = (self.preview or {}).get("zones") or {}
        try:
            if own_drs:
                for i, z in enumerate(own_drs):
                    zones.append({"art": "drs", "index": i, "a": float(z["aktivierung_m"]), "b": float(z["ende_m"]),
                                  "det": float(z["erkennung_m"]), "auto": False, "label": f"DRS {i + 1}"})
            else:
                for i, z in enumerate(preview_zones.get("drs") or []):
                    zones.append({"art": "drs", "index": i, "a": z["aktivierung_s_m"], "b": z["ende_s_m"],
                                  "det": z["erkennung_s_m"], "auto": True, "label": f"DRS {i + 1}"})
            if own_x:
                for i, z in enumerate(own_x):
                    zones.append({"art": "xmode", "index": i, "a": float(z["von_m"]), "b": float(z["bis_m"]),
                                  "auto": False, "label": f"Straight Mode {i + 1}"})
            else:
                for i, z in enumerate(preview_zones.get("xmode") or []):
                    zones.append({"art": "xmode", "index": i, "a": z["von_s_m"], "b": z["bis_s_m"],
                                  "auto": z.get("quelle") != "eingabe", "label": f"Straight Mode {i + 1}"})
            box = self._pit_settings()
            if box and box.get("aktiv") and self.preview:
                length = float(self.preview["length"])
                entry = (length - float(box["einfahrt_vor_start_m"])) % length
                release = (float(box["ausfahrt_nach_start_m"])
                           - float(box.get("limiter_release_m", box.get("anlauf_m", 50.0)))) % length
                pit_entry = (self.preview.get("pit_entry") or {}) if not self.map.stale else {}
                runup = pit_entry.get("runup_s", (entry + float(box.get("anlauf_m", 50.0))) % length)
                entry_boundary_start = pit_entry.get(
                    "boundary_s", (runup - float(box["pit_entry_boundary_m"])) % length
                )
                exit_boundary_end = (release + float(box["pit_exit_boundary_m"])) % length
                # Spielraum der Tempolimit-Linien wie im Werkzeugkasten (querprofil): Beginn nie vor der weißen
                # Einfahrtslinie, mindestens LIMITER_MIN_LAENGE_M Tempolimit, Ende höchstens am Ende der Gasse
                rel = lambda s: ((s - entry) + length / 2) % length - length / 2
                gasse_u = (float(box["ausfahrt_nach_start_m"]) % length - entry) % length
                ende_u = gasse_u - float(box.get("limiter_release_m", box.get("anlauf_m", 50.0)))
                linie_u = rel(entry_boundary_start)
                start_wunsch = (float(box["limiter_start_m"]) if box.get("limiter_start_m") is not None
                                else rel(runup))
                start_u = max(linie_u, min(start_wunsch, ende_u - LIMITER_MIN_LAENGE_M))
                lim_bereiche = {"limiter_start_m": ((entry + linie_u) % length,
                                                    (entry + ende_u - LIMITER_MIN_LAENGE_M) % length),
                                "limiter_release_m": ((entry + start_u + LIMITER_MIN_LAENGE_M) % length,
                                                      (entry + gasse_u) % length)}
                gap = (self.preview.get("pit_gap") or {}) if not self.map.stale else {}
                if gap.get("limit_start_bereich") and gap.get("limit_ende_bereich"):
                    # wie der Bau: Boxen und Garagen liegen im Limit (querprofil, LIMITER_BOX_ABSTAND_M)
                    o = float(gap["origin_s"])
                    lim_bereiche = {"limiter_start_m": tuple((o + u) % length for u in gap["limit_start_bereich"]),
                                    "limiter_release_m": tuple((o + u) % length for u in gap["limit_ende_bereich"])}
                zones.append({"art": "box", "index": 0, "a": entry,
                              "b": float(box["ausfahrt_nach_start_m"]) % length,
                              "c": release,
                              # Beginn des Tempolimits (frei oder Ende des Anlaufs), wie querprofil ohne Begrenzung
                              "i": (entry + float(box["limiter_start_m"] if box.get("limiter_start_m") is not None
                                                  else box.get("anlauf_m", 50.0))) % length,
                              "d": entry_boundary_start,
                              "e": exit_boundary_end,
                              "f": runup,
                              "entry_origin": pit_entry.get("origin_s", entry),
                              "g": (entry_boundary_start - float(box.get("einfahrt_spur_m", 0.0))) % length,
                              "h": (exit_boundary_end + float(box.get("ausfahrt_spur_m", 0.0))) % length,
                              "auto": False, "lim_bereiche": lim_bereiche,
                              "label": tr("Pit lane"), "seite": box.get("seite", "rechts")})
        except (KeyError, TypeError, ValueError):
            pass
        self.map.zones = zones
        category = self.category.currentData() if hasattr(self, "category") else None
        index = self.section_choice.currentIndex() if hasattr(self, "section_choice") else -1
        art = {"drs_zonen": "drs", "xmode_zonen": "xmode"}.get(category)
        self.map.zone_selected = (art, index) if art and index >= 0 else ("box", 0) if category == "boxengasse" else None
        self.map.viewport().update()

    def _pit_settings(self):
        """Boxengasse aus Definition und Standardwerten."""
        merged = dict((self.defaults or {}).get("boxengasse") or {})
        merged.update(self.document.project.raw.get("boxengasse") or {})
        if merged.get("pit_exit_boundary_m") is None:
            merged["pit_exit_boundary_m"] = (float(merged.get("limiter_release_m", merged.get("anlauf_m", 50.0)))
                                                + float(merged.get("anlauf_m", 50.0))
                                                + 40.0)
        return merged

    def _zone_moved(self, art, index, field, station):
        if art == "box":
            length = float(self.preview["length"]) if self.preview else 0.0
            if length <= 0:
                return
            if field == "limiter_release_m":
                exit_station = float(self._pit_settings().get("ausfahrt_nach_start_m", 0.0))
                value = round((exit_station - station) % length, 1)
            elif field == "limiter_start_m":
                zone = next((z for z in self.map.zones if z.get("art") == "box" and z.get("index") == index), {})
                delta = station - float(zone.get("a", 0.0))
                value = round(max(0.0, (delta + length / 2) % length - length / 2), 1)
            elif field == "anlauf_m":
                zone = next((z for z in self.map.zones if z.get("art") == "box" and z.get("index") == index), {})
                delta = station - float(zone.get("entry_origin", zone.get("a", 0.0)))
                value = round(max(0.1, (delta + length / 2) % length - length / 2), 1)
            elif field == "einfahrt_spur_m":
                zone = next((z for z in self.map.zones if z.get("art") == "box" and z.get("index") == index), {})
                delta = (float(zone.get("d", 0.0)) - station + length / 2) % length - length / 2
                value = round(max(0.0, delta), 1)
            elif field == "ausfahrt_spur_m":
                zone = next((z for z in self.map.zones if z.get("art") == "box" and z.get("index") == index), {})
                delta = (station - float(zone.get("e", 0.0)) + length / 2) % length - length / 2
                value = round(max(0.0, delta), 1)
            elif field == "pit_entry_boundary_m":
                zone = next((z for z in self.map.zones if z.get("art") == "box" and z.get("index") == index), {})
                delta = float(zone.get("f", 0.0)) - station
                value = round(max(0.1, (delta + length / 2) % length - length / 2), 1)
            elif field == "pit_exit_boundary_m":
                zone = next((z for z in self.map.zones if z.get("art") == "box" and z.get("index") == index), {})
                value = round((station - float(zone.get("c", 0.0))) % length, 1)
            else:
                value = round((length - station) % length if field == "einfahrt_vor_start_m" else station % length, 1)
            self.document.edit(tr("Move pit lane"),
                               lambda raw, meta: raw.setdefault("boxengasse", {}).__setitem__(field, value))
            self._refresh_properties()
            return
        category = ZONE_CATEGORY[art]
        items = self._list_items(self.document.project.raw, category)
        if not 0 <= index < len(items):
            return
        self.document.edit(tr("Move {noun}", noun=tr(LISTS[category]['noun'])),
                           lambda raw, meta: self._list_items(raw, category)[index].__setitem__(field, station))
        self._refresh_properties()

    # ------------------------------------------------------------------ Kameras (Wiederholungen)
    def _camera_settings(self, raw=None):
        raw = self.document.project.raw if raw is None else raw
        k = raw.get("kameras")
        return k if isinstance(k, dict) else {}

    def _ensure_camera_layout(self):
        """Kameras des Trägers einmal im Arbeitsprozess laden (Träger aus den Baueinstellungen)."""
        manifest = self.document.project.manifest
        try:
            path = str(carrier_path(manifest))
        except ValueError as error:
            self.camera_error = str(error)
            return
        if self.camera_lage is not None and self.camera_lage_path == path:
            return
        if self.camera_job is not None or not Path(path).is_file():
            if not Path(path).is_file():
                self.camera_error = tr("Base package missing: {carrier}", carrier=path)
            return
        self.camera_error = None
        self.camera_job = ProcessJob(self)
        self.camera_job.done.connect(lambda code, text, path=path: self._camera_layout_done(code, text, path))
        self.camera_job.start(worker_command(), {"task": "kameras_lage", "traeger": path,
                                                 "toolkit": str(toolkit_path(manifest.get("werkzeugkasten")))})

    def _camera_layout_done(self, code, text, path):
        job, self.camera_job = self.camera_job, None
        if job:
            job.deleteLater()
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
            self.camera_lage, self.camera_lage_path = result["lage"], path
        except (ValueError, TypeError, KeyError) as error:
            self.camera_error = meldung(str(error))[:300]
        self._update_camera_overlay()
        if self.category.currentData() == "kameras":
            self._refresh_properties()

    def set_camera_layout(self, lage, path=None):
        """Kameralage direkt setzen (Tests, ohne Arbeitsprozess)."""
        self.camera_lage, self.camera_lage_path, self.camera_error = lage, path, None
        self._update_camera_overlay()

    def _kameras_einblenden(self):
        """Ebene „Kameras“ einschalten (beim Öffnen der Kategorie oder des Werkzeugs Kameras); danach entscheidet der
        Haken allein, auch dort."""
        box = getattr(self, "feature_checks", {}).get("kameras")
        if box is not None and not box.isChecked():
            box.setChecked(True)

    def _update_camera_overlay(self):
        if not hasattr(self, "map"):
            return
        wanted = self.map.show_cameras or self.category.currentData() == "kameras" or self.map.mode == "kameras"
        if wanted and self.camera_lage is None:
            self._ensure_camera_layout()
        items, groups = (None, None)
        if self.camera_lage is not None and self.preview:
            try:
                items, groups = camera_plan(self.camera_lage, self.preview, self._camera_settings(),
                                            self.document.project.manifest.get("werkzeugkasten"))
            except (ValueError, KeyError, TypeError, IndexError) as error:
                self.camera_error = str(error)
        self.camera_groups = groups or []
        mitfuehren = self._camera_settings().get("mitfuehren", True) is not False
        self.map.cameras = (items or []) if mitfuehren else []
        self.map.camera_group = self._selected_camera_group() if self.category.currentData() == "kameras" else None
        self.map.viewport().update()

    def _selected_camera_group(self):
        i = self.section_choice.currentIndex() - 1
        return self.camera_groups[i]["gruppe"] if 0 <= i < len(self.camera_groups) else None

    # ------------------------------------------------------------------ Kurven einzeln (kurven.einzeln)
    CORNER_DEFAULTS = {"name": "", "randstein": "auto", "kiesbett": "auto", "bremsmarker": "auto", "ki_faktor": None,
                       "poller": 0, "poller_seite": "innen"}

    def _corner_groups(self):
        """Kurven wie im Spiel nummeriert (T1 …) aus der Fahrlinien-Auswertung: Bereich, Scheitel und Kennwerte."""
        rows = (self.analysis or {}).get("kurven") or []
        gruppen = {}
        for k in rows:
            gruppen.setdefault(k["spiel"], []).append(k)
        out = []
        for nummer in sorted(gruppen):
            teile = sorted(gruppen[nummer], key=lambda k: k["nr"])
            eng = min(teile, key=lambda k: k["r_min"])
            out.append({"spiel": nummer, "teile": teile, "von_m": teile[0]["s_anfang"], "bis_m": teile[-1]["s_ende"],
                        "scheitel_m": eng["s_scheitel"], "r_min": eng["r_min"], "richtung": teile[0]["richtung"],
                        "winkel": sum(k["winkel"] for k in teile),
                        "v_vor": teile[0]["v_vor"], "v_min": min((k["v_min"] for k in teile if k["v_min"] is not None),
                                                                 default=None),
                        "bremsweg_m": teile[0]["bremsweg_m"],
                        "tafeln": sorted({m for k in teile for m in k["tafeln"]})})
        return out

    @staticmethod
    def _corner_entry(raw, gruppe, length):
        """Index des Eintrags in kurven.einzeln, dessen Bereich den Scheitel der Kurve enthält, oder None."""
        for i, e in enumerate(((raw.get("kurven") or {}).get("einzeln")) or []):
            try:
                von, bis = float(e["von_m"]) % length, float(e["bis_m"]) % length
            except (KeyError, TypeError, ValueError):
                continue
            if (gruppe["scheitel_m"] - von) % length <= (bis - von) % length:
                return i
        return None

    def _corner_properties(self, raw):
        """(Schlüssel, Werte, Standard) für die Kategorie Kurven einzeln: ein Eintrag je Kurve."""
        self.corner_groups = self._corner_groups()
        length = float((self.preview or {}).get("length") or 1.0)
        titles = []
        for g in self.corner_groups:
            i = self._corner_entry(raw, g, length)
            name = (raw["kurven"]["einzeln"][i].get("name") if i is not None else None) or ""
            titles.append("T%d" % g["spiel"] + (" · " + name if name else "")
                          + " · %s · R %s" % (zahl(g["scheitel_m"], 0, "m"), zahl(g["r_min"], 0, "m"))
                          + " · " + choice_text(g["richtung"]) + (" ●" if i is not None else ""))
        previous = self.section_choice.currentIndex()
        if [self.section_choice.itemText(i) for i in range(self.section_choice.count())] != titles:
            self.section_choice.blockSignals(True)
            self.section_choice.clear()
            self.section_choice.addItems(titles)
            self.section_choice.setCurrentIndex(max(0, min(previous, len(titles) - 1)))
            self.section_choice.blockSignals(False)
        s = self.section_choice.currentIndex()
        if not 0 <= s < len(self.corner_groups):
            return [], {}, {}
        i = self._corner_entry(raw, self.corner_groups[s], length)
        e = raw["kurven"]["einzeln"][i] if i is not None else {}
        keys = list(self.CORNER_DEFAULTS)
        return keys, {k: e.get(k) for k in keys}, dict(self.CORNER_DEFAULTS)

    def _apply_corner_changes(self, raw, section, changes):
        """Änderungen der gewählten Kurve in kurven.einzeln schreiben; Standardwerte fallen weg, leere Einträge auch."""
        gruppe = self.corner_groups[section]
        length = float((self.preview or {}).get("length") or 1.0)
        liste = raw.setdefault("kurven", {}).setdefault("einzeln", [])
        i = self._corner_entry(raw, gruppe, length)
        if i is None:
            liste.append({})
            i = len(liste) - 1
        e = liste[i]
        e["von_m"], e["bis_m"] = round(float(gruppe["von_m"]), 1), round(float(gruppe["bis_m"]), 1)
        for key, value in changes.items():
            if value is None or value == "" or value == self.CORNER_DEFAULTS.get(key):
                e.pop(key, None)
            else:
                e[key] = value
        if set(e) <= {"von_m", "bis_m"}:
            liste.pop(i)
        if not liste:
            raw["kurven"].pop("einzeln", None)
            if not raw["kurven"]:
                raw.pop("kurven", None)

    def _corner_hint(self):
        groups = getattr(self, "corner_groups", None) or []
        s = self.section_choice.currentIndex()
        if not groups:
            return tr("The corners appear here after the racing line check (Check, or automatic racing line under "
                      "View → Automation). Each corner can then get its own kerbs, gravel bed, distance boards and AI speed.")
        if not 0 <= s < len(groups):
            return ""
        g = groups[s]

        def kmh(v):
            return "–" if v is None else "%.0f" % v
        text = tr("T{nr} · {richtung} {winkel}° · R {radius} · {v_vor} → {v_min} km/h",
                  nr=g["spiel"], richtung=choice_text(g["richtung"]), winkel="%.0f" % g["winkel"],
                  radius=zahl(g["r_min"], 0, "m"), v_vor=kmh(g["v_vor"]), v_min=kmh(g["v_min"]))
        if g["bremsweg_m"]:
            text += tr(" · braking distance {bremsweg_m:.0f} m", bremsweg_m=g["bremsweg_m"])
        if g["tafeln"]:
            text += tr(" · boards {tafeln}", tafeln="/".join(str(m) for m in g["tafeln"]))
        return text + "\n" + tr("Settings for this corner only, italic = automatic. ● in the list = own settings.")

    # ------------------------------------------------------------------ Brücken einzeln (bruecke.einzeln)
    BRIDGE_FIELDS = ("name", "dicke_m", "lichte_hoehe_m", "schulter_m", "verjuengung", "boeschung_grad")
    #: wie strecke.kreuzung.EINZELN_RADIUS_M: ein Eintrag gilt für die Kreuzung höchstens so weit von x/z
    BRIDGE_RADIUS_M = 60.0

    def _bridge_list(self):
        """Kreuzungen der Vorschau (B1 … nach der Lage der unteren Durchfahrt)."""
        return sorted((self.preview or {}).get("bridges") or [], key=lambda b: b["s_lower"])

    def _bridge_entry(self, raw, bridge):
        """Index des Eintrags in bruecke.einzeln, der zur Kreuzung gehört (nächster innerhalb 60 m), oder None."""
        best, beste = None, self.BRIDGE_RADIUS_M
        x, z = bridge["position"]
        for i, e in enumerate(((raw.get("bruecke") or {}).get("einzeln")) or []):
            try:
                d = math.hypot(float(e["x"]) - x, float(e["z"]) - z)
            except (KeyError, TypeError, ValueError):
                continue
            if d <= beste:
                best, beste = i, d
        return best

    def _bridge_defaults(self, raw):
        """Allgemeine Brückenwerte (Kategorie Brücken bzw. Standard)."""
        basis = dict(self.defaults.get("bruecke") or {})
        basis.update({k: v for k, v in (raw.get("bruecke") or {}).items() if k != "einzeln" and v is not None})
        return dict({"name": ""}, **{k: basis.get(k) for k in self.BRIDGE_FIELDS[1:]})

    def _bridge_properties(self, raw):
        """(Schlüssel, Werte, Standard) für die Kategorie Brücken einzeln: ein Eintrag je Kreuzung."""
        self.bridge_groups = self._bridge_list()
        titles = []
        for nr, b in enumerate(self.bridge_groups, 1):
            i = self._bridge_entry(raw, b)
            name = (raw["bruecke"]["einzeln"][i].get("name") if i is not None else None) or ""
            titles.append("B%d" % nr + (" · " + name if name else "")
                          + " · %s / %s" % (zahl(b["s_lower"], 0, "m"), zahl(b["s_upper"], 0, "m"))
                          + " · " + zahl(b["gap"], 1, "m") + ("" if b.get("ok", True) else " ⚠")
                          + (" ●" if i is not None else ""))
        previous = self.section_choice.currentIndex()
        if [self.section_choice.itemText(i) for i in range(self.section_choice.count())] != titles:
            self.section_choice.blockSignals(True)
            self.section_choice.clear()
            self.section_choice.addItems(titles)
            self.section_choice.setCurrentIndex(max(0, min(previous, len(titles) - 1)))
            self.section_choice.blockSignals(False)
        s = self.section_choice.currentIndex()
        if not 0 <= s < len(self.bridge_groups):
            return [], {}, {}
        i = self._bridge_entry(raw, self.bridge_groups[s])
        e = raw["bruecke"]["einzeln"][i] if i is not None else {}
        keys = list(self.BRIDGE_FIELDS)
        return keys, {k: e.get(k) for k in keys}, self._bridge_defaults(raw)

    def _apply_bridge_changes(self, raw, section, changes):
        """Änderungen der gewählten Brücke in bruecke.einzeln schreiben; Werte gleich der Vorgabe fallen weg, leere
        Einträge auch."""
        bridge = self.bridge_groups[section]
        standard = self._bridge_defaults(raw)
        block = raw.setdefault("bruecke", {})
        liste = block.setdefault("einzeln", [])
        i = self._bridge_entry(raw, bridge)
        if i is None:
            liste.append({})
            i = len(liste) - 1
        e = liste[i]
        e["x"], e["z"] = round(float(bridge["position"][0]), 1), round(float(bridge["position"][1]), 1)
        for key, value in changes.items():
            if value is None or value == "" or value == standard.get(key):
                e.pop(key, None)
            else:
                e[key] = value
        if set(e) <= {"x", "z"}:
            liste.pop(i)
        if not liste:
            block.pop("einzeln", None)
            if not block:
                raw.pop("bruecke", None)

    def _bridge_hint(self):
        groups = getattr(self, "bridge_groups", None) or []
        s = self.section_choice.currentIndex()
        if not groups:
            return tr("The bridges appear here once the track crosses itself (preview). Each bridge can then get its "
                      "own deck, clearance, barrier distance, taper and abutment slope.")
        if not 0 <= s < len(groups):
            return ""
        b = groups[s]
        text = tr("B{nr} · lower pass {unten} · upper pass {oben} · {winkel}° · {abstand} apart, needs {noetig}",
                  nr=s + 1, unten=zahl(b["s_lower"], 0, "m"), oben=zahl(b["s_upper"], 0, "m"),
                  winkel="%.0f" % b.get("angle", 0.0), abstand=zahl(b["gap"], 1, "m"),
                  noetig=zahl(b.get("needed", 0.0), 1, "m"))
        return text + "\n" + tr("Settings for this bridge only, italic = value of the category Bridges. ● in the list "
                                "= own settings.")

    def _camera_properties(self, raw):
        """(Schlüssel, Werte, Standard) für die Kategorie Kameras: Eintrag 0 = alle, danach je Gruppe."""
        settings = self._camera_settings(raw)
        self._update_camera_overlay()                      # Gruppen passend zu Strecke und Einstellungen
        titles = [tr("All cameras")] + [
            f"{g['gruppe']} · {g['s']:.0f} m" + (tr(" · off") if g["aus"] else "") if g["s"] is not None else g["gruppe"]
            for g in self.camera_groups]
        previous = self.section_choice.currentIndex()
        if [self.section_choice.itemText(i) for i in range(self.section_choice.count())] != titles:
            self.section_choice.blockSignals(True)
            self.section_choice.clear()
            self.section_choice.addItems(titles)
            self.section_choice.setCurrentIndex(max(0, min(previous, len(titles) - 1)))
            self.section_choice.blockSignals(False)
        i = self.section_choice.currentIndex()
        if i <= 0:
            return ["mitfuehren"], {"mitfuehren": settings.get("mitfuehren")}, {"mitfuehren": True}
        gruppe = self.camera_groups[i - 1]["gruppe"]
        g = (settings.get("gruppen") or {}).get(gruppe) or {}
        values = {"aktiv": False if g.get("aus") else None, "verschiebung_m": g.get("verschiebung_m"),
                  "seitlich_m": g.get("seitlich_m"), "hoehe_m": g.get("hoehe_m")}
        defaults = {"aktiv": True, "verschiebung_m": 0.0, "seitlich_m": 0.0, "hoehe_m": 0.0}
        return ["aktiv", "verschiebung_m", "seitlich_m", "hoehe_m"], values, defaults

    def _apply_camera_changes(self, raw, section, changes):
        k = raw.setdefault("kameras", {})
        if section <= 0:
            self.update_fields(k, {key: value for key, value in changes.items() if key == "mitfuehren"})
        else:
            gruppe = self.camera_groups[section - 1]["gruppe"]
            gruppen = k.setdefault("gruppen", {})
            g = dict(gruppen.get(gruppe) or {})
            if "aktiv" in changes:
                if changes["aktiv"] is False:
                    g["aus"] = True
                else:
                    g.pop("aus", None)
            for key in ("verschiebung_m", "seitlich_m", "hoehe_m"):
                if key in changes:
                    if changes[key] in (None, 0, 0.0):
                        g.pop(key, None)
                    else:
                        g[key] = float(changes[key])
            if g:
                gruppen[gruppe] = g
            else:
                gruppen.pop(gruppe, None)
            if not gruppen:
                k.pop("gruppen", None)
        if not k:
            raw.pop("kameras", None)

    def _camera_hint(self):
        if self.camera_error:
            return tr("Cameras not available: {error}", error=self.camera_error)
        if self.camera_lage is None:
            return tr("Loading the base package's cameras …")
        return tr("Trigger zones (bars across the track) switch the replay to the cameras (diamonds) linked by dotted "
                  "lines. Tool “Cameras” (K): drag a diamond to move that camera, drag a bar to move its zone along the "
                  "track. “Calculate cameras automatically” lays them out anew for this track. Per group: switch off, "
                  "shift, further out, higher. Pit lane cameras follow the pit lane automatically.")

    def camera_auto(self):
        """„Kameras automatisch berechnen“: neue Lage für die aktuelle Strecke, ein Schritt im Verlauf."""
        if self.camera_lage is None or not self.preview:
            self.status_label.setText(tr("Cameras need the preview and the base package's cameras first."))
            return
        objekte = camera_auto(self.camera_lage, self.preview, self.document.project.manifest.get("werkzeugkasten"))
        if not objekte:
            self.status_label.setText(tr("No cameras to calculate."))
            return

        def operation(raw, meta):
            k = raw.setdefault("kameras", {})
            k["objekte"] = objekte
            k.pop("gruppen", None)                       # alte Verschiebungen gelten nicht mehr
        self.document.edit(tr("Calculate cameras automatically"), operation)
        zonen = sum(1 for v in objekte.values() if "quer" not in v)
        self.status_label.setText(tr("Cameras calculated: {zonen} trigger zones, {kameras} cameras · Ctrl+Z: undo",
                                     zonen=zonen, kameras=len(objekte) - zonen))
        self._update_camera_overlay()
        self._refresh_properties()

    def camera_reset(self):
        k = self._camera_settings()
        if not k.get("objekte") and not k.get("gruppen"):
            self.status_label.setText(tr("No camera changes to discard."))
            return

        def operation(raw, meta):
            kam = raw.get("kameras") or {}
            kam.pop("objekte", None)
            kam.pop("gruppen", None)
            if not kam:
                raw.pop("kameras", None)
        self.document.edit(tr("Discard camera changes"), operation)
        self._update_camera_overlay()
        self._refresh_properties()

    def _camera_moved(self, name, template, x, z):
        """Gezogene Kamera (frei) oder Zone (entlang der Strecke) als Station/Querabstand speichern."""
        lage = camera_station(self.preview, x, z, self.document.project.manifest.get("werkzeugkasten"))
        if lage is None:
            return
        s, quer = lage
        eintrag = {"s": round(s, 1)} if template.startswith("TriggerZone") else {"s": round(s, 1), "quer": round(quer, 1)}

        def operation(raw, meta):
            objekte = raw.setdefault("kameras", {}).setdefault("objekte", {})
            alt = objekte.get(name) or {}
            if "quer" in eintrag and alt.get("hoehe") is not None:    # Brückenkamera behält ihre Höhe
                eintrag["hoehe"] = alt["hoehe"]
            objekte[name] = eintrag
        self.document.edit(tr("Move camera") if "quer" in eintrag else tr("Move trigger zone"), operation)
        kurz = name.split("$", 1)[-1]
        self.status_label.setText(tr("{name} at {s} m from the finish · Ctrl+Z: undo", name=kurz, s=round(s)))
        self._update_camera_overlay()

    def _camera_clicked(self, gruppe):
        self.category.setCurrentIndex(self.category.findData("kameras"))
        self._refresh_properties()
        names = [g["gruppe"] for g in self.camera_groups]
        if gruppe in names:
            self.section_choice.setCurrentIndex(names.index(gruppe) + 1)
            self._refresh_properties()
            self.status_label.setText(tr("Camera group {gruppe} selected: change it on the right.", gruppe=gruppe))
        else:
            self.status_label.setText(tr("Camera group {gruppe} follows the track automatically.", gruppe=gruppe))

    def _zone_clicked(self, art, index):
        if art == "box":
            self.category.setCurrentIndex(self.category.findData("boxengasse"))
            self.status_label.setText(tr("Pit lane selected: drag the squares at entry and exit on the map or change "
                                         "the values on the right."))
            self._refresh_properties()
            return
        category = ZONE_CATEGORY[art]
        own = self._list_items(self.document.project.raw, category)
        self.category.setCurrentIndex(self.category.findData(category))
        if own and 0 <= index < len(own):
            self.section_choice.setCurrentIndex(index)
        self.status_label.setText(tr("Automatic zone: create your own zone with “+” to change it.")
                                  if not own else tr(("Zone selected: drag the squares on the map or change the "
                                                      "values on the right.")))
        self._refresh_properties()

    def add_object(self):
        self.document.insert()

    def remove_object(self):
        self.document.delete()

    def _update_gap_button(self):
        """Der Knopf ist aktiv, wenn ein Klick etwas füllen kann: geschlossene Runde (gefüllt wird entlang der berechneten
        Strecke) und eine große Lücke oder zwei gewählte Nachbarpunkte; sonst nennt er den Grund."""
        if not hasattr(self, "gap_button"):
            return
        doc = self.document
        points = doc.ml.get("art", "kontrollpunkte") == "kontrollpunkte"
        targets = doc.gap_targets() if points else {}
        reason = (tr("Unknown project version: read-only.") if doc.project.readonly else
                  tr("Close the lap first: gaps are filled along the computed track.") if not doc.project.closed else
                  tr("Not possible with the driving direction reversed.") if doc.project.raw["mittellinie"].get("umkehren") else
                  tr("No large gaps. Select two neighbouring points to fill exactly that gap.") if not targets else "")
        self.gap_button.setVisible(points)
        self.gap_button.setEnabled(points and not reason)
        self.gap_button.setText(tr("Fill gaps ({anzahl})", anzahl=len(targets)) if targets else tr("Fill gaps"))
        self.gap_button.setToolTip(reason or tr("Fills gaps along the visible track (generator preview) with points at "
                                                "the usual spacing. Two neighbouring points selected: only this gap. "
                                                "Ctrl+Z: undo."))

    def fill_gaps(self):
        """Lücken zwischen Kontrollpunkten entlang der sichtbaren (Generator-)Strecke füllen."""
        doc = self.document
        gaps = doc.gap_targets()
        n = len(doc.points)
        if not gaps:
            self.status_label.setText(tr(("No gap found. Select two neighbouring points or a gap > 4× the point "
                                          "spacing.")))
            return
        if self.preview is None or self.map.stale or doc.project.raw["mittellinie"].get("umkehren"):
            self.status_label.setText(tr(("Filling gaps needs an up-to-date preview (Ctrl+Enter) and no reversed "
                                          "direction.")))
            self.request_preview()
            return
        stations, pos = self.preview["s"], self.preview["pos"]
        L = float(self.preview["length"])
        source = self.preview["object_s"]
        if len(source) != n:
            self.status_label.setText(tr(("Preview does not match the control points – refresh the preview "
                                          "(Ctrl+Enter).")))
            return
        pts = [point_xyz(p) for p in doc.points]
        step = doc.gap_step()
        fills = {}
        for i in gaps:
            s0, s1 = source[i], source[(i + 1) % n]
            span = (s1 - s0) % L
            k = max(1, int(round(span / step)))
            neu = []
            for j in range(1, k):
                s = (s0 + span * j / k) % L
                q = min(bisect.bisect_left(stations, s), len(stations) - 1)
                q0 = max(q - 1, 0)
                # zwischen zwei Vorschaustationen linear (Vorschau ist auf ≤ 1.800 Punkte ausgedünnt)
                sa, sb = stations[q0], stations[q]
                w = 0.0 if sb == sa else min(1.0, max(0.0, (s - sa) / (sb - sa)))
                pa, pb = pos[q0], pos[q]
                x, z = pa[0] + w * (pb[0] - pa[0]), pa[2] + w * (pb[2] - pa[2])
                y = pts[i][1] + (pts[(i + 1) % n][1] - pts[i][1]) * j / k   # Höhe zwischen den Eingabepunkten
                neu.append((x, y, z))
            fills[i] = neu
        added = doc.fill_gaps(fills)
        self.status_label.setText(tr(("Filled {anzahl} gap(s) with {added} points along the visible track · Ctrl+Z: "
                                      "undo."), anzahl=len(fills), added=added))

    def convert_to_points(self):
        try:
            self.document.convert_to_points()
        except ValueError as error:
            self.status_label.setText(meldung(error))

    def _werkzeuge_zeigen(self):
        """Nur die Werkzeuge des aktuellen Arbeitsbereichs zeigen (27.11.2026); „Punkte“ nur bei Kontrollpunkten."""
        if not hasattr(self, "mode_actions"):
            return
        erlaubt = arbeitsbereiche.werkzeuge(getattr(self, "arbeitsbereich", "alles"))
        for modus, action in self.mode_actions.items():
            sichtbar = modus in erlaubt
            if modus == "punkte":
                sichtbar = sichtbar and self.document.ml.get("art") == "kontrollpunkte"
            action.setVisible(sichtbar)
        self._runde_erlaubt = "runde" in erlaubt
        self.close_action.setVisible(self._runde_erlaubt)
        self._close_tool_zeigen()

    def _close_tool_zeigen(self):
        """„Close lap“ in der Leiste: nur im Bereich mit Rundenwerkzeug und nur bei offener Runde (UX E4)."""
        sichtbar = getattr(self, "_runde_erlaubt", True) and not self.document.project.closed
        self.close_tool.setVisible(sichtbar)
        self._trenner_runde.setVisible(sichtbar)

    def set_mode(self, mode, focus=True):
        if mode == "punkte" and self.document.ml.get("art") != "kontrollpunkte":
            mode = "auswahl"
        bereich = getattr(self, "arbeitsbereich", "alles")
        if mode not in arbeitsbereiche.werkzeuge(bereich) and not self._bereich_wechsel:
            # Kürzel eines Werkzeugs aus einem anderen Bereich (z. B. U im Bereich Track): dorthin wechseln
            ziel = arbeitsbereiche.bereich_fuer_werkzeug(mode)
            if ziel and ziel != bereich:
                self.set_workspace(ziel)

        if mode == "nachzeichnen" and (self.werkzeug_bild.vorlage is None or self.document.project.readonly):
            if focus and self.werkzeug_bild.vorlage is None and not self.document.project.readonly:
                self.status_label.setText(tr("Tracing needs a reference image: Map → “Load reference image …” or "
                                             "paste a screenshot with Ctrl+V."))
            mode = "auswahl"
        if mode == "kameras" and self.map.mode != "kameras":
            self._kameras_einblenden()
        self.werkzeug_bild.aktiv = mode == "nachzeichnen"
        if mode == "nachzeichnen":
            self.bild_dock.show()
        self.map.mode = mode
        self.mode_actions[mode].setChecked(True)
        if mode in getattr(self, "tool_menu_actions", {}):
            self.tool_menu_actions[mode].setChecked(True)
        self.map.viewport().update()
        if focus:
            self.map.setFocus()
        self._point_section_update(self.objects.count())
        self.mode_hint.setText({"punkte": tr("Tool: points (INSERT)"), "umgebung": tr("Tool: Place (U)"),
                                "streuen": tr("Tool: Plant (B)"), "nachzeichnen": tr("Tool: Trace (N)"),
                                "kameras": tr("Tool: Cameras (K)")}.get(mode, tr("Tool: select")))
        if mode == "kameras":
            self.category.setCurrentIndex(self.category.findData("kameras"))
            self._refresh_properties()
        self.env_panel.selection_box.setVisible(mode in ("umgebung", "streuen"))
        self.env_panel.terrain_box.setVisible(mode in ("umgebung", "streuen"))
        self.env_panel.show_tool_tab(mode)                    # Unterreiter Modell bzw. Bepflanzen (UX L11)
        self._refresh_bank_panel()
        if mode in ("umgebung", "streuen") and focus and self.arbeitsbereich in ("strecke", "bauen"):
            self.set_workspace("umgebung")
        if mode in ("umgebung", "streuen") and focus:
            self.show_results(self.env_panel)                  # Katalog und Einstellungen zeigen (lädt den Katalog)
            self._results_tab_changed()
        self._update_welcome()

    def layer_changed(self, attr, value):
        if hasattr(self, "map"):
            setattr(self.map, attr, value)
            self.map.rebuild(self.preview)
        if attr == "show_hints" and getattr(self, "ansicht_3d", None) is not None:
            self.ansicht_3d.hinweis_zeigen(value)          # Hinweiszeile der 3D-Ansicht (UX K8)

    def _3d_erzeugen(self):
        """3D-Ansicht anlegen; None, wenn Qt Quick 3D fehlt (z. B. unvollständig gepackt): Meldung statt Absturz
        (26.11.2026: gepackte 0.5.1-Spec schloss QtQuick aus, der Start im Arbeitsbereich 3D brach ab)."""
        try:
            from .ansicht3d_ui import Ansicht3D
        except ImportError as e:
            self.status_label.setText(tr("The 3D view is not available in this installation ({fehler}).", fehler=e))
            return None
        if self.ansicht_3d is None:
            vorhanden = self.netz_3d is not None or self.netz_von_platte()
            self.ansicht_3d = Ansicht3D(self)
            self.ansicht_3d.station_geaendert.connect(lambda s: self.set_station(s, von_3d=True))
            if not vorhanden and self.auto_analysis is False:
                self.status_label.setText(tr("3D view: run the racing line (Check) to see the track."))
            if not vorhanden or not self._welt_3d_vorhanden():
                self.check_cache.pop(self.current_key(), None)     # ältere Läufe ohne Netz (oder Logik) neu rechnen
                self.analysis_timer.start()
        return self.ansicht_3d

    def show_whats_new(self):
        """Hilfe → What's new …: Release Notes der laufenden Version (aktualisierung_ui)."""
        from . import aktualisierung_ui
        aktualisierung_ui.neu_zeigen(self)

    def check_for_updates(self):
        """Hilfe → Check for updates …: neues Release auf GitHub suchen (aktualisierung_ui)."""
        from . import aktualisierung_ui
        self.status_label.setText(tr("Checking for updates …"))
        aktualisierung_ui.pruefen(self, manuell=True)

    def open_3d_view(self):
        """3D-Ansicht im eigenen Fenster (docs/3d_ansicht.md); eingebettet im Arbeitsbereich „3D“."""
        a = self._3d_erzeugen()
        if a is None:
            return
        if a.parent() is not None:                              # aus dem Arbeitsbereich lösen
            self.platz_3d.layout().removeWidget(a)
            a.setParent(None, Qt.Window)
            a.resize(1280, 760)
            self.platz_3d.hide()
        a.show()
        a.raise_()
        a.activateWindow()

    def _3d_einbetten(self):
        platzhalter = None
        if self.ansicht_3d is None and self.isVisible():
            # Anlegen blockiert einige Sekunden (Qt Quick 3D übersetzt die Shader): vorher sichtbar ankündigen
            platzhalter = self._3d_platzhalter()
        try:
            a = self._3d_erzeugen()
        finally:
            if platzhalter is not None:
                self.platz_3d.layout().removeWidget(platzhalter)
                platzhalter.deleteLater()
        if a is None:
            return False
        if a.parent() is not self.platz_3d:
            a.setParent(self.platz_3d, Qt.Widget)
            self.platz_3d.layout().addWidget(a)
        a.show()
        self.platz_3d.show()
        return True

    def _rhi_vorbereiten(self):
        """Ein verborgenes QQuickWidget von Anfang an (27.11.2026): Kommt das erste GPU-Widget erst in das sichtbare
        Fenster, erzeugt Qt das Hauptfenster neu (es verschwindet kurz und erscheint wieder). Kostet beim Start etwa
        0,15 s. ``MAPEDITOR_KEIN_3D_VORLAUF`` schaltet es ab."""
        self._rhi_platzhalter = None
        if os.environ.get("MAPEDITOR_KEIN_3D_VORLAUF"):
            return
        try:
            from PySide6.QtQuickWidgets import QQuickWidget
        except ImportError:                    # ohne Qt Quick gibt es keine 3D-Ansicht
            return
        self._rhi_platzhalter = QQuickWidget(self.platz_3d)
        self._rhi_platzhalter.hide()

    def _3d_platzhalter(self):
        """Hinweis „3D-Ansicht wird geladen“ im Platz der Ansicht, sofort gezeichnet."""
        from PySide6.QtWidgets import QProgressBar
        rahmen = QWidget()
        lay = QVBoxLayout(rahmen)
        lay.addStretch(1)
        text = QLabel("<b>%s</b><br>%s" % (tr("Loading the 3D view …"),
                                            tr("Preparing graphics (shaders), this takes a few seconds.")))
        text.setAlignment(Qt.AlignCenter)
        balken = QProgressBar()
        balken.setRange(0, 0)
        balken.setTextVisible(False)
        balken.setFixedHeight(8)
        balken.setMaximumWidth(360)
        lay.addWidget(text)
        lay.addWidget(balken, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        self.platz_3d.layout().addWidget(rahmen)
        self.platz_3d.show()
        rahmen.show()
        for _ in range(3):                 # Layout und Zeichnen, bevor das Anlegen den Ereignisfluss anhält
            QApplication.processEvents()
        rahmen.repaint()
        return rahmen

    def _3d_ausblenden(self):
        if self.ansicht_3d is not None and self.ansicht_3d.parent() is self.platz_3d:
            self.platz_3d.hide()

    # ------------------------------------------------------------------ Arbeitsbereiche (arbeitsbereiche.py)
    def set_workspace(self, name, merken=True):
        """Arbeitsbereich anwenden: Flächen, Reiter, Werkzeug, 3D-Ansicht und Teilergrößen."""
        if name not in arbeitsbereiche.SCHLUESSEL or self._bereich_wechsel:
            return
        self._bereich_wechsel = True
        breite = self.map.viewport().width()
        zentrum = self.map.mapToScene(self.map.viewport().rect().center())
        vorher = getattr(self, "arbeitsbereich", None)
        try:
            if vorher == "umgebung" and name != "umgebung" and self.map.env_model:
                self.map.env_model = None                  # UX K14: kein „scharfes“ Modell im nächsten Bereich
                if hasattr(self, "env_panel"):
                    self.env_panel.blockSignals(True)
                    try:
                        self.env_panel.list.clearSelection()
                    finally:
                        self.env_panel.blockSignals(False)
            self.arbeitsbereich = name
            stand = self.bereich_stand = (arbeitsbereiche.laden(name) if self.interactive
                                          else arbeitsbereiche.vorgabe(name))
            for key, on in stand["schalter"].items():
                self.apply_feature(key, on, save=False)
            if stand["3d"] and not self._3d_einbetten():
                self._bereich_wechsel = False                # ohne 3D-Ansicht: zurück auf „Track“
                return self.set_workspace("strecke", merken=merken)
            if not stand["3d"]:
                self._3d_ausblenden()
            self._bereich_groessen(stand)
            seite = self.tab_features.get(stand["reiter"]) if stand["reiter"] else None
            if seite is not None and self.results.isTabVisible(self.results.indexOf(seite)):
                self.results.setCurrentWidget(seite)
            werkzeug = stand["werkzeug"]
            if werkzeug == "umgebung" and self.map.mode not in ("umgebung", "streuen"):
                self.set_mode("umgebung", focus=False)
            elif werkzeug == "auswahl" and self.map.mode in ("umgebung", "streuen"):
                self.set_mode("auswahl", focus=False)
            if self.map.mode not in arbeitsbereiche.werkzeuge(name):
                self.set_mode("auswahl", focus=False)
            self._werkzeuge_zeigen()
            if name == "umgebung" and self.category.currentData() == "object":
                # „Selected object“ meint die Strecke und war hier leer (UX L12); Aussehen gehört hierher (UX A7)
                self.category.setCurrentIndex(self.category.findData("aussehen"))
            i = arbeitsbereiche.SCHLUESSEL.index(name)
            if self.bereich_leiste.currentIndex() != i:
                self.bereich_leiste.blockSignals(True)
                self.bereich_leiste.setCurrentIndex(i)
                self.bereich_leiste.blockSignals(False)
            action = self.bereich_actions.get(name)
            if action is not None and not action.isChecked():
                action.setChecked(True)
            if self.interactive and merken:
                arbeitsbereiche.aktiv_merken(name)
            self._results_tab_changed()
        finally:
            self._bereich_wechsel = False
        QTimer.singleShot(0, lambda: self._karte_nach_bereich(breite, zentrum))

    def _karte_nach_bereich(self, breite_vorher, zentrum=None):
        """Nach einem Bereichswechsel: eingepasste Karte neu einpassen; hat der Nutzer gezoomt oder verschoben, bleibt
        die Stelle in der Mitte (UX K14, 3.12.2026: mit U war der Ausschnitt am Objekt weg)."""
        try:
            breite = self.map.viewport().width()
        except RuntimeError:                          # Fenster inzwischen geschlossen oder neu aufgebaut
            return
        if breite_vorher > 0 and abs(breite - breite_vorher) > 0.3 * breite_vorher:
            if getattr(self.map, "_eingepasst", True) or zentrum is None:
                self.map.fit_track()
            else:
                self.map.centerOn(zentrum)

    def _bereich_groessen(self, stand):
        groessen, anteile = stand.get("groessen") or {}, stand.get("anteile") or {}
        for key, splitter in (("horizontal", self.horizontal_split), ("vertikal", self.vertical_split),
                              ("karte3d", self.karten_split)):
            sizes = groessen.get(key)
            if (key == "horizontal" and sizes and len(sizes) == 3 and sum(sizes) > 0
                    and sizes[2] > RECHTS_MAX_ANTEIL * sum(sizes) and sizes[2] > RIGHT_COLUMN_MIN + 100):
                sizes = None        # bis 1.1.1 so gespeichert (maximierter Start, s. u.): Vorgabe des Bereichs nehmen
            aus_anteilen = not sizes or len(sizes) != splitter.count() or sum(sizes) <= 0
            if aus_anteilen:
                if key not in anteile:
                    continue
                gesamt = sum(splitter.sizes()) or (self.width() if splitter.orientation() == Qt.Horizontal
                                                   else QWidget.height(self))
                sizes = arbeitsbereiche.groessen_aus_anteilen(anteile[key], gesamt)
                if key == "horizontal" and len(sizes) == 3 and 0 < sizes[2] < RIGHT_COLUMN_MIN < sizes[1]:
                    # UX 7a (2.12.2026): Inhalt 300 px + senkrechter Rollbalken; bei 1.366 px gab ein Viertel nur
                    # 291 px, mit der langen Übersicht lief die Spalte dann waagerecht über
                    sizes[1] -= RIGHT_COLUMN_MIN - sizes[2]
                    sizes[2] = RIGHT_COLUMN_MIN
            if key == "vertikal" and len(sizes) == 2 and self.results.isVisibleTo(self) and sizes[1] < 80:
                # UX L17: gespeicherte Höhe 0 (zugeklappt) verwerfen, Vorgabe des Bereichs nehmen
                gesamt = sum(sizes) or QWidget.height(self)
                sizes = arbeitsbereiche.groessen_aus_anteilen((anteile.get("vertikal") or [0.68, 0.32]), gesamt)
            splitter.setSizes(sizes)
            if key == "horizontal":
                if aus_anteilen and len(anteile[key]) == 3 and sum(anteile[key]) > 0:
                    # Forum 11.12.2026: vor dem ersten Anzeigen ist der Teiler nur ≈ 630 px breit, die Mindestbreite
                    # der Eigenschaften (320 px) machte daraus 51 %; gemerkt und beim Maximieren hochgerechnet bekam
                    # die rechte Spalte 970 von 1920 px. Gemerkt werden deshalb die Anteile des Bereichs selbst.
                    self._h_anteile = [a / sum(anteile[key]) for a in anteile[key]]
                else:
                    self._anteile_merken(sizes)

    def _anteile_merken(self, sizes=None):
        """Anteile von Seitenleiste | Mitte | Eigenschaften (UX L15/L16): gelten beim Maximieren und Wiederherstellen
        weiter, statt den ganzen Zuwachs der Karte zu geben bzw. sie zum schmalen Band zu machen."""
        sizes = list(sizes if sizes is not None else self.horizontal_split.sizes())
        gesamt = sum(sizes)
        if len(sizes) == 3 and gesamt > 0:
            self._h_anteile = [s / gesamt for s in sizes]

    def _anteile_anwenden(self):
        anteile = getattr(self, "_h_anteile", None)
        if not anteile or not hasattr(self, "horizontal_split") or self._bereich_wechsel:
            return
        sizes = self.horizontal_split.sizes()
        gesamt = sum(sizes)
        if len(sizes) != 3 or gesamt <= 0:
            return
        neu = [int(round(a * gesamt)) for a in anteile]
        for i, panel, minimum in ((0, self.left_panel, self.left_panel.minimumSizeHint().width()),
                                  (2, self.right_panel, RIGHT_COLUMN_MIN)):
            if not panel.isVisible():
                neu[i] = 0
            elif neu[i] < minimum:
                neu[i] = max(minimum, sizes[i] if anteile[i] < 0.05 else minimum)
        neu[1] = max(gesamt - neu[0] - neu[2], int(gesamt * 0.4))
        if neu != sizes:
            self.horizontal_split.setSizes(neu)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() > 0 and abs(event.size().width() - event.oldSize().width()) > 8:
            QTimer.singleShot(0, self._anteile_anwenden)

    def _bereich_merken(self):
        if self.interactive and self.bereich_stand is not None and not self._bereich_wechsel:
            arbeitsbereiche.merken(self.arbeitsbereich, self.bereich_stand)

    def reset_workspace(self):
        """Gemerkte Änderungen des aktuellen Arbeitsbereichs verwerfen."""
        if self.interactive:
            arbeitsbereiche.vergessen(self.arbeitsbereich)
        self.set_workspace(self.arbeitsbereich)
        self.status_label.setText(tr("Workspace “{name}” reset.", name=tr(arbeitsbereiche.NAMEN[self.arbeitsbereich])))

    def set_station(self, station, von_3d=False):
        if not von_3d and self.ansicht_3d is not None and self.ansicht_3d.isVisible() and not self.ansicht_3d.spielt:
            self.ansicht_3d.station_setzen(station)
        self.map.station = station
        self.map.viewport().update()
        for widget in (self.height, self.bank, self.cross, self.speed):
            widget.station = station
            widget.update()
        self._update_cross_panel()

    # ------------------------------------------------------------------ Querschnitt bearbeiten
    def _cross_frame(self):
        """(Länge, s_start) der aktuellen Vorschau oder None (ohne berechnete Vorschau kein Bearbeiten)."""
        p = self.preview
        if not p or p.get("input") or p.get("s_start") is None or not p.get("length"):
            return None
        return float(p["length"]), float(p["s_start"])

    def _update_cross_panel(self):
        if not hasattr(self, "cross_panel"):
            return
        frame = self._cross_frame()
        readonly = self.document.project.readonly
        if frame is None or readonly:
            self.cross_panel.set_enabled(False, tr("Unknown project version: read-only.") if readonly else
                                         tr("Editing the cross-section needs a closed lap with a preview."))
            return
        self.cross_panel.set_enabled(True)
        asphalt_range = (self.document.project.raw.get("fahrbahn") or {}).get("asphalt_rot")
        self.cross_panel.clear_red_asphalt_button.setEnabled(asphalt_range is not None)
        self.cross_panel.red_asphalt_range.setText(
            tr("Red asphalt: {start}–{end}", start=zahl(asphalt_range[0], 0, "m"),
               end=zahl(asphalt_range[1], 0, "m")) if asphalt_range else tr("Red asphalt: off"))
        length, s_start = frame
        if self.cross_panel.von.value() == self.cross_panel.bis.value() == 0:
            self.cross_range("cursor")
        side = self.cross_panel.side.currentData()
        sides = ("links", "rechts") if side == "beide" else (side,)
        s_in = querschnitt.to_input_s(self.cross.station, s_start, length)
        texts = [querschnitt.describe(self.document.project.raw, s_in, name, s_start, length) for name in sides]
        self.cross_panel.info.setText("\n".join(dict.fromkeys(texts)))      # beide Seiten gleich: nur einmal
        self._cross_edge_input()

    def _cross_edge_input(self):
        """Randwinkel aus dem Feld in die Querschnittsansicht, solange er von der übernommenen Einstellung abweicht und
        der Cursor im gewählten Bereich liegt."""
        frame = self._cross_frame()
        panel = self.cross_panel
        wanted = None
        if frame is not None:
            length, s_start = frame
            side = panel.side.currentData()
            value = panel.fields()["rand_neigung"]
            inside = querschnitt._inside(self.cross.station % length, panel.von.value(), panel.bis.value())
            s_in = querschnitt.to_input_s(self.cross.station, s_start, length)
            names = ("links", "rechts") if side == "beide" else (side,)
            saved = [querschnitt.effective(self.document.project.raw, s_in, name).get("rand_neigung") for name in names]
            if inside and any(v != value for v in saved):
                wanted = {"wert": value, "seite": side}
            hint = tr("The cursor is outside the range: the view shows the edge angle only inside it.")
            shown = panel.info.text().replace("\n" + hint, "")
            panel.info.setText(shown + "\n" + hint if not inside and value is not None else shown)
        if wanted != self.cross.edge_input:
            self.cross.edge_input = wanted
            self.cross.update()

    def _cross_follow_selection(self):
        """Zusammenhängende Auswahl wird zum Querschnittsbereich. Eingaben, die noch nicht übernommen sind, bleiben stehen;
        bei Lücken ändert sich nichts. Liegt der Cursor außerhalb, rückt er in die Mitte, damit die Ansicht passt."""
        panel = getattr(self, "cross_panel", None)
        frame = self._cross_frame() if panel is not None else None
        if frame is None:
            return
        stations = self.preview.get("object_s") or []
        chosen = [i for i in self.document.selected_indices if i < len(stations)]
        if querschnitt.contiguous_span(chosen, len(stations), self.document.project.closed) is None:
            return
        length = frame[0]
        clean = panel.fields() == self._cross_loaded and panel.road_half() is None
        self.cross_range("auswahl", load=clean)
        von, bis = panel.von.value(), panel.bis.value()
        if not querschnitt._inside(self.cross.station % length, von, bis):
            self.set_station((von + ((bis - von) % length) / 2) % length)

    def cross_range(self, kind, load=True):
        """Bereich setzen: ``auswahl`` = erster bis letzter gewählter Punkt/Segment, ``cursor`` = Cursor ±50 m,
        ``runde`` = ganze Strecke (bis 1 m vor das Ziel: gleiche Stationen wären ein leerer Bereich)."""
        frame = self._cross_frame()
        if frame is None:
            return
        length, s_start = frame
        stations = self.preview.get("object_s") or []
        chosen = sorted(i for i in self.document.selected_indices if i < len(stations))
        if kind == "runde":
            von, bis = 0.0, max(1.0, length - 1.0)
        elif kind == "auswahl" and chosen:
            first, last = (querschnitt.contiguous_span(chosen, len(stations), self.document.project.closed)
                           or (chosen[0], chosen[-1]))
            von = stations[first]
            if self.document.ml.get("art") == "segmente":       # Segment i reicht bis zum Anfang von i + 1
                bis = stations[last + 1] if last + 1 < len(stations) else length
            else:
                bis = stations[last]
        else:
            von, bis = (self.cross.station - 50) % length, (self.cross.station + 50) % length
        self.cross_panel.set_range(von, bis)
        side = self.cross_panel.side.currentData()
        s_in = querschnitt.to_input_s((von + ((bis - von) % length) / 2) % length, s_start, length)
        if load:
            self.cross_panel.load(querschnitt.effective(self.document.project.raw, s_in, "links" if side == "beide" else side))
            self._cross_loaded = self.cross_panel.fields()
        self._update_cross_panel()

    def apply_cross(self):
        frame = self._cross_frame()
        if frame is None or self.document.project.readonly:
            return
        length, s_start = frame
        von = querschnitt.to_input_s(self.cross_panel.von.value(), s_start, length)
        bis = querschnitt.to_input_s(self.cross_panel.bis.value(), s_start, length)
        side, fields, half = self.cross_panel.side.currentData(), self.cross_panel.fields(), self.cross_panel.road_half()
        alle = fields
        merge = self.cross_panel.only_changed.isChecked()
        if merge:   # I8-11: nur geänderte Felder, vorhandener Abschnitt mit gleichem Bereich wird ergänzt
            fields = querschnitt.changed_fields(fields, self._cross_loaded)
            if {"vorbarriere_art", "vorbarriere_abstand", "vorbarriere_luecke"} & fields.keys():
                fields["vorbarriere_art"] = alle["vorbarriere_art"] or "keine"
                fields["vorbarriere_abstand"] = alle["vorbarriere_abstand"]
                fields["vorbarriere_luecke"] = alle["vorbarriere_luecke"]
                if alle["vorbarriere_art"]:
                    fields["barriere_art"] = alle["barriere_art"] or "mauer"
                    if alle["barriere_art"] in ("fangzaun", "fangzaun_auf_mauer"):
                        fields["barriere_hoehe"] = alle["barriere_hoehe"]
            if not fields and half is None:
                self.status_label.setText(tr("Nothing changed in the cross-section fields."))
                return
        if alle["vorbarriere_art"] and "barriere_art" in fields and fields["barriere_art"] is None:
            fields["barriere_art"] = "mauer"
        self.document.edit(tr("Change cross-section"),
                           lambda raw, meta: querschnitt.apply_section(raw, von, bis, side, fields, half, merge=merge))
        self._cross_loaded = alle
        self.status_label.setText(tr("Cross-section {von}–{bis} changed · Ctrl+Z undoes.",
                                     von=zahl(self.cross_panel.von.value(), 0, "m"), bis=zahl(self.cross_panel.bis.value(), 0, "m")))
        self._update_cross_panel()

    def set_red_asphalt(self, enabled):
        frame = self._cross_frame()
        if frame is None or self.document.project.readonly:
            return
        road = self.document.project.raw.get("fahrbahn") or {}
        asphalt_range = None
        if enabled:
            length, _ = frame
            start = self.cross_panel.von.value()
            end = self.cross_panel.bis.value()
            if end == round(length):
                end = 0.0
            if not (0 <= start < length and 0 <= end < length and start != end):
                self.status_label.setText(tr("Choose two different distances within the lap for red asphalt."))
                return
            asphalt_range = [start, end]
        if road.get("asphalt_rot") == asphalt_range:
            return

        def update(raw, _meta):
            road = raw.setdefault("fahrbahn", {})
            if asphalt_range is None:
                road.pop("asphalt_rot", None)
            else:
                road["asphalt_rot"] = asphalt_range

        self.document.edit(tr("Change red asphalt range"), update)
        self._update_cross_panel()

    def clear_cross(self):
        frame = self._cross_frame()
        if frame is None or self.document.project.readonly:
            return
        length, s_start = frame
        von = querschnitt.to_input_s(self.cross_panel.von.value(), s_start, length)
        bis = querschnitt.to_input_s(self.cross_panel.bis.value(), s_start, length)
        side = self.cross_panel.side.currentData()
        probe = copy.deepcopy(self.document.project.raw)
        if not querschnitt.clear_range(probe, von, bis, side):
            self.status_label.setText(tr("There are no own cross-section sections in the range."))
            return
        self.document.edit(tr("Cross-section: automatic"), lambda raw, meta: querschnitt.clear_range(raw, von, bis, side))
        self.cross_panel.load({})
        self._cross_loaded = self.cross_panel.fields()
        self._update_cross_panel()

    def request_check(self):
        """Prüfen = Fahrlinienlauf (Generator + alle Regeln); gleicher Stand → Ergebnis aus dem Zwischenspeicher."""
        self.show_results(self.issue_panel)
        if not self.document.project.closed:
            self.request_preview()
            return
        if self.job or self.preview_timer.isActive() or self.preview_revision != self.document.revision:
            self.check_after_preview = True        # erst die Vorschau des aktuellen Stands, dann prüfen
            if not self.job:
                self.request_preview()
            return
        self.request_analysis(force=True)

    # ------------------------------------------------------------------ Fahrlinienlauf
    def current_key(self):
        project = self.document.project
        return check_key(generator_raw(project.raw, project.manifest), project.basis,
                         project.manifest.get("versatz", [0, 0, 0]))

    def _auto_analysis_toggled(self, checked):
        self.auto_analysis = checked
        if checked and self.preview is not None:
            self.analysis_timer.start()

    def netz_von_platte(self) -> bool:
        """Netz der 3D-Ansicht zum aktuellen Definitionsstand aus dem Zwischenspeicher (``netz_datei(check_key)``,
        stabil über Sitzungen): sofort zeigen statt auf den Fahrlinienlauf zu warten (3d_ladeperformance.md). Der
        Lauf ersetzt die Datei danach, die Ansicht lädt sie dann neu."""
        try:
            from .ansicht3d import netz_datei
            pfad = netz_datei(self.current_key())
        except Exception:  # noqa: BLE001  ohne Projekt/Schlüssel einfach nicht
            return False
        if pfad.is_file() and str(pfad) != self.netz_3d:
            self.netz_3d = str(pfad)
            return True
        return pfad.is_file()

    def _welt_3d_vorhanden(self) -> bool:
        from .ansicht3d import welt_datei
        return bool(self.netz_3d) and welt_datei(self.netz_3d).is_file()

    def request_analysis(self, force=False):
        if not self.document.project.closed or self.preview is None:
            return
        key = self.current_key()
        if key == self._analysis_abgebrochen and not force:
            return                      # nach Zeitüberschreitung erst nach einer Änderung (oder „Check“) neu rechnen
        if self.ansicht_3d is not None:
            self.netz_von_platte()        # schon gerechneter Stand (z. B. nach Rückgängig): 3D sofort
        if key in self.check_cache:
            self.apply_analysis(self.check_cache[key], key)
            return
        if self.analysis_job is not None:
            if self.analysis_job_key == key:
                return
            old, self.analysis_job = self.analysis_job, None
            old.done.disconnect()
            old.cancel()
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            self.map.analysis_note = tr("Racing line not available: {error}", error=error)
            return
        from .ansicht3d import netz_datei
        payload = {"task": "analyse", "raw": generator_raw(self.document.project.raw, self.document.project.manifest),
                   "basis": str(self.document.project.basis), "toolkit": str(root),
                   "shift": self.document.project.manifest.get("versatz", [0, 0, 0]),
                   "netz_3d": str(netz_datei(key))}
        self.analysis_job, self.analysis_job_key = ProcessJob(self), key
        self.analysis_job.done.connect(lambda code, text, key=key: self._analysis_done(code, text, key))
        self.analysis_job.start(worker_command(), payload)
        self._analysis_start = time.monotonic()
        self.analysis_uhr.start()
        self._set_analysis_note(tr("Calculating racing line …"))

    def _analysis_tick(self):
        if self.analysis_job is None or self._analysis_start is None:
            self.analysis_uhr.stop()
            return
        dauer = time.monotonic() - self._analysis_start
        if dauer < ANALYSE_GRENZE_S:
            if dauer >= 15:
                minuten, sekunden = divmod(int(dauer), 60)
                self._set_analysis_note(tr("Calculating racing line … {zeit}", zeit=f"{minuten}:{sekunden:02d}"))
            return
        key = self.analysis_job_key
        punkte = len(self.document.points)
        self._stop_analysis()
        self._analysis_abgebrochen = key
        minuten = int(ANALYSE_GRENZE_S // 60)
        self._set_analysis_note(tr("Racing line stopped after {minuten} minutes", minuten=minuten))
        self.status_label.setText(tr(("The racing line did not finish within {minuten} minutes and was stopped. Please "
                                      "report it with the project folder; Check starts it again."), minuten=minuten))
        from . import __version__, fehlerprotokoll
        fehlerprotokoll.schreiben(f"Fahrlinienlauf nach {minuten} min abgebrochen (Version {__version__}, "
                                  f"{punkte} Punkte, Projekt {self.document.project.folder})")

    def _stop_analysis(self):
        self.analysis_timer.stop()
        self.analysis_uhr.stop()
        if self.analysis_job is not None:
            job, self.analysis_job = self.analysis_job, None
            self.analysis_job_key = None
            job.done.disconnect()
            job.cancel()
            job.process.waitForFinished(1500)
            job._kill_if_running()

    def _set_analysis_note(self, text):
        self.map.analysis_note = text
        self.map.viewport().update()

    def _analysis_done(self, code, text, key):
        self.analysis_uhr.stop()
        job, self.analysis_job = self.analysis_job, None
        self.analysis_job_key = None
        if job:
            job.deleteLater()
        if code == -2:
            return
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
        except (ValueError, TypeError) as error:
            self._set_analysis_note(tr("Racing line: error in the generator"))
            self.status_label.setText(tr("Racing-line run failed: {error}", error=error))
            return
        self.store_analysis(key, result)

    def store_analysis(self, key, result):
        """Ergebnis eines Fahrlinienlaufs (auch aus dem Baudialog) merken und anzeigen, wenn es zum Stand passt."""
        self.check_cache[key] = result
        while len(self.check_cache) > 8:
            self.check_cache.pop(next(iter(self.check_cache)))
        if key == self.current_key():
            self.apply_analysis(result, key)
        elif self.auto_analysis and self.preview is not None:
            self.analysis_timer.start()

    def apply_analysis(self, result, key):
        self.analysis_key = key
        self.map.focus_curve = None
        self.set_issues(result["issues"], result.get("report", {}))
        self.analysis = result.get("analysis")
        if result.get("netz_3d"):
            self.netz_3d = result["netz_3d"]
        for widget in (self.map, self.speed):
            widget.analysis = self.analysis
        self.map.analysis_stale = self.speed.stale = False
        self.speed.update()
        if self.category.currentData() == "kurven_einzeln":
            self._refresh_after_edit()                     # Kurvenliste aus der neuen Auswertung
        self._update_summary()
        self._refresh_objects()
        if self.analysis:
            self._set_analysis_note(tr("Racing line up to date · lap {zeit}", zeit=lap_text(self.analysis["rundenzeit_s"])))
        else:
            self._set_analysis_note(tr("Racing line: generator did not run (see Check)"))

    def _mark_analysis_stale(self):
        if self.analysis is not None:
            self.map.analysis_stale = self.speed.stale = True
            self.speed.update()
            self._set_analysis_note(tr("Racing line outdated"))

    def _update_summary(self):
        a = self.analysis
        self.curve_table.setRowCount(0)
        if not a:
            self.analysis_info.setText(tr(("No analysis: the generator did not run for this state (messages under "
                                           "Check).")))
            return
        def kmh(v):
            return "–" if v is None else zahl(v, 0, "km/h")
        self.analysis_info.setToolTip(tr(
            "Lap time of the generator car: a simple F1-like point mass (mass, power, drag, downforce, grip) drives the "
            "racing line of the build at its limit. It is a value for comparing designs, "
            "not a prediction: the game's AI and players can be faster or slower, mods are not taken into account. Only "
            "the shape of the racing line is refined with a car calibrated on the game's AI at Portimão."))
        self.analysis_info.setText(
            tr(("<b>Lap {rundenzeit_s}</b> (generator car) · length {laenge_m} · racing line {ideallinie_m} · "
                "{v_min_kmh} … {v_max_kmh} · full throttle {vollgas} · {bremszonen} braking zones · {tafeln} distance "
                "boards · {kurven} corners in game"),
               rundenzeit_s=lap_text(a['rundenzeit_s']), laenge_m=zahl(a['laenge_m'], 0, 'm'),
               ideallinie_m=zahl(a['ideallinie_m'], 0, 'm'), v_min_kmh=kmh(a['v_min_kmh']), v_max_kmh=kmh(a['v_max_kmh']),
               vollgas=zahl(100 * a['vollgas_anteil'], 0, '%'), bremszonen=len(a['bremszonen']), tafeln=len(a['tafeln']),
               kurven=len({k['spiel'] for k in a['kurven']}))
            + ("" if not a.get("berechnung_s") else tr(" · computed in {berechnung_s}", berechnung_s=zahl(a['berechnung_s'], 0, 's'))))
        rows = a["kurven"]
        self.curve_table.setRowCount(len(rows))
        for r, k in enumerate(rows):
            merged = sum(1 for o in rows if o["spiel"] == k["spiel"]) > 1
            values = ["T%d" % k["spiel"], choice_text(k["richtung"]), zahl(k["winkel"], 0, "°"), zahl(k["r_min"], 0, "m"),
                      zahl(k["s_scheitel"], 0, "m"), kmh(k["v_vor"]), kmh(k["v_min"]),
                      "–" if k["bremsweg_m"] is None else zahl(k["bremsweg_m"], 0, "m"),
                      " / ".join(str(m) for m in k["tafeln"]) or "–",
                      tr("Corner {nr}", nr=k["nr"]) + (tr(" · merged") if merged else "")]
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, k["s_scheitel"])
                if c in (2, 3, 4, 5, 6, 7):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.curve_table.setItem(r, c, item)

    def _curve_clicked(self, row, column, zoom=False):
        item = self.curve_table.item(row, 0)
        if item is None or not self.preview:
            return
        station = float(item.data(Qt.UserRole))
        curve = next((k for k in (self.analysis or {}).get("kurven", []) if k["s_scheitel"] == station), None)
        if zoom and curve is not None:
            self.show_curve(curve)
            return
        self.set_station(station)
        i = self.map.station_at(station)
        point = self.preview["pos"][i]
        self.map.centerOn(point[0], point[2])

    def show_turn(self, number):
        """Klick auf eine Kurvennummer der Karte: Kurve groß zeigen und in der Tabelle wählen."""
        curves = [k for k in (self.analysis or {}).get("kurven", []) if k["spiel"] == number]
        if curves:
            self.show_curve(curves[0], curves)
        if self.category.currentData() == "kurven_einzeln":
            nummern = [g["spiel"] for g in getattr(self, "corner_groups", None) or []]
            if number in nummern:
                self.section_choice.setCurrentIndex(nummern.index(number))

    def show_curve(self, curve, group=None):
        """Kurve im Detail (A6): Karte auf Bremszone bis Kurvenende, Infoschild am Scheitel, Tabellenzeile wählen."""
        if not self.preview:
            return
        group = group or [k for k in self.analysis.get("kurven", []) if k["spiel"] == curve["spiel"]]
        length = float(self.preview["length"])
        start = min(k["s_anfang"] for k in group) - max([k["bremsweg_m"] or 0 for k in group] + [0]) - 60
        end = max(k["s_ende"] for k in group) + 50
        points = [self.preview["pos"][self.map.station_at(s % length)]
                  for s in [start + (end - start) * j / 40 for j in range(41)]]
        xs, zs = [p[0] for p in points], [p[2] for p in points]
        margin = 40
        from PySide6.QtCore import QRectF
        self.map.fitInView(QRectF(min(xs) - margin, min(zs) - margin, max(xs) - min(xs) + 2 * margin,
                                  max(zs) - min(zs) + 2 * margin), Qt.KeepAspectRatio)
        def kmh(v):
            return "–" if v is None else f"{v:.0f}"
        info = (f"T{curve['spiel']} · {choice_text(curve['richtung'])} {sum(k['winkel'] for k in group):.0f}° · "
                f"R {curve['r_min']:.0f} m · {kmh(curve['v_vor'])} → "
                f"{kmh(min((k['v_min'] for k in group if k['v_min'] is not None), default=None))} km/h"
                + (tr(" · braking distance {bremsweg_m:.0f} m", bremsweg_m=curve['bremsweg_m']) if curve.get("bremsweg_m") else "")
                + (tr(" · boards {tafeln}", tafeln='/'.join(str(m) for m in curve['tafeln'])) if curve.get("tafeln") else ""))
        self.map.focus_curve = dict(curve, info=info.replace(".", ",") if sprache() == "de" else info)
        self.set_station(curve["s_scheitel"])
        for row in range(self.curve_table.rowCount()):
            item = self.curve_table.item(row, 0)
            if item is not None and item.data(Qt.UserRole) == curve["s_scheitel"]:
                self.curve_table.selectRow(row)
                break
        self.map.viewport().update()

    # ------------------------------------------------------------------ Ein-/Ausblenden (Menü Ansicht)
    MAP_FEATURES = {"raster": "grid", "raender": "bands", "richtung": "direction", "spielbereich": "show_frame",
                    "zonen": "show_zones", "kameras": "show_cameras", "ideallinie": "show_line", "rennbetrieb": "show_race",
                    "kurvennummern": "show_turns", "eingabepunkte": "show_points", "beschriftungen": "show_labels",
                    "massstab": "show_scale", "kartenhinweise": "show_hints", "umgebung": "show_env",
                    "pruefmarken": "show_issues"}

    def apply_feature(self, key, on, save=True):
        on = bool(on)
        self.view_state[key] = on
        if key in self.MAP_FEATURES:
            self.layer_changed(self.MAP_FEATURES[key], on)
        elif key == "seitenleiste":
            self.left_panel.setVisible(on)
        elif key == "eigenschaften":
            self.right_panel.setVisible(on)
        elif key == "unterer_bereich":
            self._update_bottom_area()
            self._update_track_hover()
        elif key == "querneigungsfeld":
            self.bank_feature = on
            self._refresh_properties()             # Querneigung dann wieder als Tabellenzeile
        elif key == "werkzeugleiste":
            self.toolbar.setVisible(on)
        elif key == "kopfzeile":
            self.project_heading.setVisible(on)
        elif key == "statuszeile":
            self.statusBar().setVisible(on)
        elif key in getattr(self, "tab_features", {}):
            index = self.results.indexOf(self.tab_features[key])
            if index >= 0:
                self.results.setTabVisible(index, on)
        elif key == "fahrlinie_auto":
            self._auto_analysis_toggled(on)
        elif key == "hoehenfarben":
            self._apply_height_colors()
        elif key == "startbildschirm":
            self.welcome_feature = on
            self._update_welcome()
        for widget in (self.feature_actions.get(key), self.feature_checks.get(key)):
            if widget is not None and widget.isChecked() != on:
                widget.blockSignals(True)
                widget.setChecked(on)
                widget.blockSignals(False)
        if self.view_dialog is not None:
            self.view_dialog.sync(key, on)
        if save and not (key == "fahrlinie_auto" and not self.interactive):
            ansicht.save_state(key, on)
        if save and key in arbeitsbereiche.SCHALTER and self.bereich_stand is not None:
            self.bereich_stand["schalter"][key] = on
            self._bereich_merken()

    # ------------------------------------------------------------------ Höhe als Farbe, Mauskopplung Karte/Profil
    def _apply_height_colors(self):
        on = bool(self.view_state.get("hoehenfarben"))
        modus = self.color_mode_box.currentData() if hasattr(self, "color_mode_box") else "hoehe"
        self.height.height_colors = on
        self.height.color_mode = modus
        self.height.update()
        if hasattr(self, "color_mode_box"):
            self.color_mode_box.setVisible(on)
        if hasattr(self, "map") and (self.map.height_colors, self.map.color_mode) != (on, modus):
            self.map.height_colors, self.map.color_mode = on, modus
            self.map.rebuild(self.preview)

    def set_color_mode(self, modus):
        """Farbe nach Höhe oder Steigung (Karte und Profil); programmweit gemerkt."""
        if modus not in ("hoehe", "steigung"):
            return
        if self.color_mode_box.currentData() != modus:
            self.color_mode_box.setCurrentIndex(self.color_mode_box.findData(modus))
            return                                   # currentIndexChanged ruft erneut auf
        if self.interactive:
            ansicht.settings().setValue("ansicht/farbmodus", modus)
        self._apply_height_colors()

    def _update_track_hover(self):
        """Mausposition auf der Karte im Profil zeigen, wenn der Reiter Höhenprofil oder Querneigung sichtbar ist."""
        if not hasattr(self, "vertical_split"):
            return
        sizes = self.vertical_split.sizes()
        tab = (self.results.isVisible() and len(sizes) == 2 and sizes[1] > 0
               and self.results.currentWidget() in (self.height_page, self.bank_page))
        on = bool(tab)
        self.map.track_hover = on
        if not on:
            for profile in (self.height, self.bank):
                if profile.hover_station is not None:
                    profile.hover_station = None
                    profile.update()

    def show_results(self, widget):
        """Reiter unter der Karte zeigen."""
        self.results.setCurrentWidget(widget)

    def _map_hover(self, station):
        for profile in (self.height, self.bank):
            if profile.hover_station != station:
                profile.hover_station = station
                profile.update()

    def _profile_hover(self, station):
        if self.map.hover_station != station:
            self.map.hover_station = station
            self.map.viewport().update()

    def open_view_dialog(self):
        self.view_dialog = ansicht.ViewDialog(self.view_state, self)
        self.view_dialog.changed.connect(self.apply_feature)
        self.view_dialog.finished.connect(lambda *args: setattr(self, "view_dialog", None))
        self.view_dialog.show()

    def show_all_features(self):
        for key in ansicht.DEFAULTS:
            if key != "letztes_projekt":
                self.apply_feature(key, True)

    def toggle_results_maximized(self):
        sizes = self.vertical_split.sizes()
        total = sum(sizes) or 1
        if sizes[0] > 40:
            self._sizes_before_max = sizes
            self.vertical_split.setSizes([0, total])
        else:
            vorher = getattr(self, "_sizes_before_max", None)
            if not vorher or len(vorher) != 2 or vorher[0] < 80 or vorher[1] < 80:   # UX L17: nie zurück auf „weg“
                vorher = [int(total * .68), int(total * .32)]
            self.vertical_split.setSizes(vorher)
        self._save_layout()

    def _save_layout(self):
        if not self.interactive:
            return
        store = ansicht.settings()
        store.setValue("layout/horizontal", self.horizontal_split.sizes())
        vertikal = self.vertical_split.sizes()
        store.setValue("layout/vertikal", vertikal)
        if self.bereich_stand is not None and not self._bereich_wechsel:
            groessen = {"horizontal": self.horizontal_split.sizes(), "vertikal": vertikal}
            if self.platz_3d.isVisible():
                groessen["karte3d"] = self.karten_split.sizes()
            self.bereich_stand.setdefault("groessen", {}).update(groessen)
            self._bereich_merken()

    def _restore_layout(self):
        if not self.interactive:
            return
        store = ansicht.settings()
        for key, splitter in (("layout/horizontal", self.horizontal_split), ("layout/vertikal", self.vertical_split)):
            sizes = store.value(key)
            try:
                sizes = [int(s) for s in (sizes or [])]
            except (TypeError, ValueError):
                sizes = []
            if len(sizes) == splitter.count() and sum(sizes) > 0:
                if splitter is self.vertical_split and len(sizes) == 2 and sizes[1] < 80:
                    continue                                   # UX L17: zugeklappten Stand nicht wiederherstellen
                splitter.setSizes(sizes)

    # ------------------------------------------------------------------ zuletzt geöffnet, Autosicherung
    def _remember_current(self):
        project = self.document.project
        if self.interactive and project.folder and not project.readonly:
            ansicht.remember_project(project.folder)

    def _fill_recent_menu(self):
        self.recent_menu.clear()
        paths = ansicht.recent_projects()
        self.recent_menu.setToolTipsVisible(True)
        for path in paths:
            action = self.recent_menu.addAction(Path(path).name or str(path))     # UX T13: Name, Pfad im Tooltip
            action.setToolTip(str(path))
            action.triggered.connect(lambda checked=False, path=path: self.load_project(path))
        if not paths:
            action = self.recent_menu.addAction(tr("(none yet)"))
            action.setEnabled(False)

    def recovery_path(self):
        folder = self.document.project.folder
        return Path(folder) / ".mapeditor_wiederherstellung.json" if folder else None

    def autosave(self):
        """Ungespeicherte Änderungen in eine Wiederherstellungsdatei (das Projekt selbst bleibt unverändert)."""
        path = self.recovery_path()
        if not self.view_state.get("autosicherung", True) or path is None or self.document.undo.isClean() \
                or self.document.project.readonly:
            return False
        try:
            writable_path(path.parent)
            data = {"zeit": QDateTime.currentDateTime().toString(Qt.ISODate),
                    "raw": self.document.project.raw, "manifest": self.document.project.manifest,
                    "umgebung": self.document.project.umgebung}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(path)
            # UX L20: nicht in der Statuszeile (jede Minute über dem Stand der Vorschau), sondern in der Projektzeile
            self._sicherung_zeit = QDateTime.currentDateTime().toString("HH:mm")
            self._title()
            return True
        except (OSError, ValueError, TypeError):
            return False

    def _drop_recovery(self):
        self._sicherung_zeit = None
        path = self.recovery_path()
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def offer_recovery(self, ask=None):
        """Beim Öffnen: neuere Wiederherstellungsdatei anbieten (Übernahme als rückgängig machbarer Schritt)."""
        path = self.recovery_path()
        if path is None or not path.exists():
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if data.get("raw") == self.document.project.raw and data.get("umgebung", self.document.project.umgebung) == self.document.project.umgebung:
            self._drop_recovery()
            return False
        ask = ask or (lambda text: QMessageBox.question(
            self, tr("Restore?"), text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes)
        if not ask(tr("There are unsaved changes for this project from {zeit}. Restore them? (Undo: Ctrl+Z; “No” "
                      "discards the backup.)", zeit=data.get('zeit', '?'))):
            self._drop_recovery()
            return False
        raw, env = data["raw"], data.get("umgebung", self.document.project.umgebung)
        def operation(target, meta, current):
            target.clear()
            target.update(copy.deepcopy(raw))
            return copy.deepcopy(env)
        self.document.replace_content(tr("Apply recovery"), operation)
        return True

    # ------------------------------------------------------------------ Gehe zu
    def _object_place(self, index):
        """„1.234 m · T4 · “ für die Objektliste (nur wenn Vorschau und Fahrlinie zum Stand passen)."""
        preview = self.preview
        if not preview or self.preview_revision != self.document.revision:
            return ""
        stations = preview.get("object_s") or []
        if index >= len(stations):
            return ""
        s = stations[index]
        turn = ""
        if self.analysis and not self.map.analysis_stale:
            length = float(preview["length"])
            for k in self.analysis.get("kurven", []):
                if (s - k["s_anfang"]) % length <= (k["s_ende"] - k["s_anfang"]) % length:
                    turn = tr("T{spiel} · ", spiel=k['spiel'])
                    break
        return f"{zahl(s, 0, 'm')} · {turn}"

    def find_location(self):
        text = self.find_field.text().strip().replace(",", ".")
        if not text or not self.preview:
            return
        match = re.fullmatch(r"[tT]\s*(\d+)", text)
        if match:
            if not self.analysis:
                self.status_label.setText(tr(("Corner numbers are available after the racing-line run (Check: "
                                              "Ctrl+Enter).")))
                return
            self.show_turn(int(match.group(1)))
            return
        match = re.fullmatch(r"#\s*(\d+)", text)
        if match:
            index = int(match.group(1)) - 1
            if 0 <= index < self.objects.count():
                self.document.select(index)
                self.objects.scrollToItem(self.objects.item(index))
                self.map.focus_selection()
            return
        try:
            station = float(text.rstrip("m ").strip()) % float(self.preview["length"])
        except ValueError:
            self.status_label.setText(tr("Go to: metres (e.g. 1250), corner (T4) or object (#12)."))
            return
        stations = self.preview.get("object_s") or []
        if stations:                           # nächstes Objekt wählen, Cursor danach genau auf die Station
            self.document.select(min(range(len(stations)), key=lambda i: abs(stations[i] - station)))
        self.set_station(station)
        point = self.preview["pos"][self.map.station_at(station)]
        self.map.centerOn(point[0], point[2])

    def request_preview(self):
        if self.job:
            self.preview_pending = True
            return
        self.preview_timer.stop()
        self.preview_pending = False
        if not self.document.project.closed:
            self.preview = None
            self.map.rebuild()
            self._show_input_profiles()
            self.cross.preview = None
            self.cross.update()
            self.issues.clear()
            self.issues.addItem("✖  " + tr("The lap is open: create at least four points and close the lap."))
            self.status_label.setText(self._entwurf_text())
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
            revision = self.document.revision
            payload = {"raw": generator_raw(self.document.project.raw, self.document.project.manifest),
                       "basis": str(self.document.project.basis),
                       "toolkit": str(root), "closed": self.document.project.closed,
                       "shift": self.document.project.manifest.get("versatz", [0, 0, 0]),
                       "check_generator": self.check_generator}
            self.check_generator = False
            self.job = ProcessJob(self)
            self.job.done.connect(lambda code, text: self._preview_done(code, text, revision))
            self.preview_action.setEnabled(False)
            self.preview_action.setToolTip(tr(("A preview is already running. Changes replace the calculation "
                                               "automatically; stop it with Cancel.")))
            self.cancel_action.setEnabled(True)
            self.cancel_action.setToolTip(tr(("Cancel the running preview; input is kept. The next change starts the "
                                              "automation again.")))
            self._busy(True)
            self.status_label.setText(tr("Calculating preview …"))
            self.job.start(worker_command(), payload)
        except (ValueError, OSError) as error:
            self.issues.clear()
            self.issues.addItem(tr("Error · preview: {error}", error=error))
            self.status_label.setText(tr("Preview not available: {error} · input stays editable.", error=error))

    def _preview_done(self, code, text, revision):
        job = self.job
        self.job = None
        if job:
            job.deleteLater()
        self.preview_action.setEnabled(True)
        self.preview_action.setToolTip(tr("Request the generator preview again; changes also start it automatically."))
        self.cancel_action.setEnabled(False)
        self._busy(False)
        self.cancel_action.setToolTip(tr("No calculation running. The next change starts the automation."))
        if self.preview_pending and not self.preview_timer.isActive():
            self.preview_timer.start(0)
        if code == -2:
            self.status_label.setText(tr("Preview cancelled · the map shows your input, the computed road is outdated")
                                      + (tr(" · new state follows automatically") if self.preview_pending else ""))
            return
        if revision != self.document.revision:
            self.status_label.setText(tr(("The calculation belongs to an older draft; the new state follows "
                                          "automatically.")))
            return
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
            if result.get("draft"):
                self.defaults = result["defaults"]
                self._refresh_after_edit()
                self.status_label.setText(self._entwurf_text())
                return
            if result.get("validation_only"):
                self.set_issues(result["issues"], result["report"])
                self.status_label.setText(" · ".join(meldung(m["text"]) for m in result["issues"]) + tr(" · input stays editable"))
                return
            self.install_preview(result, revision)
        except (ValueError, TypeError) as error:
            self.issues.clear()
            self.issues.addItem(tr("Error · toolkit: {error}", error=error))
            self.status_label.setText(tr("Preview failed: {error} · the draft can be saved", error=error))

    def install_preview(self, preview, revision=None):
        self.preview, self.preview_revision = preview, self.document.revision if revision is None else revision
        self.defaults = preview["defaults"]
        self.map.stale = False
        self.map.rebuild(preview)
        self._update_zone_overlay()
        self._update_camera_overlay()
        for widget in (self.height, self.bank, self.cross):
            widget.preview = preview
            widget.stale = False
            widget.update()
        self.set_issues(preview["issues"], preview.get("report", {}))
        self._refresh_after_edit()
        self._update_cross_panel()
        self._update_height_bar()
        self._schedule_env_check()
        key = self.current_key()
        if key in self.check_cache:
            self.apply_analysis(self.check_cache[key], key)
        elif getattr(self, "check_after_preview", False):
            self.check_after_preview = False
            self.request_analysis(force=True)
        elif self.auto_analysis:
            self.analysis_timer.start()
        direction = {"im_uhrzeigersinn": tr("clockwise"), "gegen_uhrzeigersinn": tr("anticlockwise")}.get(
            preview["direction"], preview["direction"].replace("_", " "))
        self.status_label.setText(tr(("Preview up to date · length {length} · smallest radius {min_radius} · "
                                      "{direction}"), length=zahl(preview['length'], 0, 'm'), min_radius=zahl(preview['min_radius'], 1, 'm'), direction=direction))
        if self.properties.pending():
            self.status_label.setText(self.status_label.text() + tr((" · Correct the invalid field input; the text is "
                                                                     "kept.")))
        if self.fit_after_preview:
            self.map.fit_track()
            QTimer.singleShot(0, self.map, self.map.fit_track)      # verfällt mit der Karte (Sprachwechsel)
            self.fit_after_preview = False
        # Neue Stationszuordnung synchronisieren, ohne einen offenen/ungültigen
        # Zell-Editor durch erneutes Auswählen und Befüllen zu überschreiben.
        self.map._selection(self.document.selected)

    def cancel_preview(self):
        self.preview_timer.stop()
        self.preview_pending = False
        if self.job:
            self.job.cancel()

    def issue_position(self, issue, preview=None):
        """Kartenpunkt (x, z) einer Meldung oder None: Umgebungsobjekt/Geländeform, sonst Station auf der Strecke
        (aus ``s``, Weltkoordinaten oder Station der Hauptlinie), wie ``jump_issue`` sie anspringt."""
        if preview is None:
            preview = self.preview if self.preview_revision == self.document.revision else self.map.input
        location = issue.get("ort") or {}
        if location.get("objekt"):
            objekt = self.document.env_object(location["objekt"]) or self.document.terrain_form(location["objekt"])
            if objekt is not None:
                return float(objekt["x"]), float(objekt["z"])
        station = self._issue_station(issue, preview)
        if station is None or not preview or not preview.get("s"):
            return None
        i = min(range(len(preview["s"])), key=lambda i: abs(preview["s"][i] - station))
        return float(preview["pos"][i][0]), float(preview["pos"][i][2])

    def _issue_station(self, issue, preview):
        location = issue.get("ort") or {}
        station = issue.get("s")
        if station is None and location.get("welt") and preview and preview.get("pos"):
            shift = self.document.project.manifest.get("versatz", [0, 0, 0])
            world = location["welt"]
            i = min(range(len(preview["pos"])), key=lambda i: sum(
                (preview["pos"][i][k] + shift[k] - world[k]) ** 2 for k in (0, 2)))
            station = preview["s"][i]
        if station is None and location.get("spline") == "maintrack":
            station = location.get("station_m")
        if station is not None and preview and preview.get("length"):
            station %= preview["length"]
        return station

    def update_issue_marks(self, issues=None):
        """Marker der Prüfmeldungen auf der Karte (UX M4): je Stelle einer, die schwerste Stufe zuerst, mit Anzahl."""
        if not hasattr(self, "map"):
            return
        if issues is None:
            issues = self.validation_issues + self.build_issues + self._env_issue_list(
                self.validation_issues + self.build_issues)
        stellen = {}
        rang = {"Fehler": 0, "Warnung": 1, "Hinweis": 2}
        from collections import Counter
        from . import meldungen_ui
        gross = Counter(meldungen_ui.gruppen_schluessel(i) for i in issues)
        for issue in sorted(issues, key=issue_order):
            if issue.get("level") not in rang:
                continue
            try:
                punkt = self.issue_position(issue)
            except (KeyError, IndexError, TypeError, ValueError):
                punkt = None
            if punkt is None:
                continue
            schluessel = (round(punkt[0] / 4.0), round(punkt[1] / 4.0))
            punkt_nur = gross[meldungen_ui.gruppen_schluessel(issue)] >= meldungen_ui.GRUPPE_AB   # UX B15: Punkt statt Schild
            if schluessel in stellen:
                stellen[schluessel]["anzahl"] += 1
                stellen[schluessel]["punkt"] = stellen[schluessel]["punkt"] and punkt_nur
                continue
            stellen[schluessel] = {"x": punkt[0], "z": punkt[1], "level": issue["level"], "issue": issue, "anzahl": 1,
                                   "punkt": punkt_nur}
        self.map.set_issue_marks(stellen.values())

    def select_issue(self, issue):
        """Marker angeklickt: Meldung in der Prüfliste wählen (Reiter „Checks“ nach vorn) und anspringen."""
        for row in range(self.issues.count()):
            item = self.issues.item(row)
            daten = item.data(Qt.UserRole) or {}
            if daten == issue or issue in (daten.get("gruppe") or ()):
                self.results.setCurrentWidget(self.issue_panel)
                self.issues.setCurrentItem(item)
                self.issues.scrollToItem(item)
                self.jump_issue(item)
                return True
        if self.issue_filter.currentData() not in (None, "Alle") or self.issue_search.text():
            self.issue_search.clear()                 # durch Filter verborgen: Filter zurücksetzen, nochmals suchen
            self.issue_filter.setCurrentIndex(max(0, self.issue_filter.findData("Alle")))
            return self.select_issue(issue)
        return False

    def jump_issue(self, item):
        issue = item.data(Qt.UserRole)
        if not issue:
            return
        if issue.get("gruppe"):
            issue = issue["gruppe"][0]                 # Sammelzeile: zur ersten Stelle
        preview = self.preview if self.preview_revision == self.document.revision else self.map.input
        location = issue.get("ort") or {}
        if location.get("objekt") and self.jump_env_object(location["objekt"]):
            return
        station = issue.get("s")
        if station is None and location.get("welt") and preview.get("pos"):
            # Weltkoordinaten enthalten den Spielweltversatz; Boxenstationen liegen
            # auf einer anderen Achse und werden deshalb über die Weltposition zugeordnet.
            shift = self.document.project.manifest.get("versatz", [0, 0, 0])
            world = location["welt"]
            i = min(range(len(preview["pos"])), key=lambda i: sum(
                (preview["pos"][i][k] + shift[k] - world[k]) ** 2 for k in (0, 2)))
            station = preview["s"][i]
        if station is None and location.get("spline") == "maintrack":
            station = location.get("station_m")
        if station is not None and preview.get("s"):
            station %= preview["length"]
            stations = preview["object_s"]
            if stations:
                index = min(range(len(stations)), key=lambda i: min(abs(stations[i] - station), preview["length"] - abs(stations[i] - station)))
                self.document.select(index)
            self.set_station(station)
            i = min(range(len(preview["s"])), key=lambda i: abs(preview["s"][i] - station))
            point = preview["pos"][i]
            self.map.centerOn(point[0], point[2])

    def set_issues(self, issues, report=None):
        self.validation_issues = list(issues)
        self.validation_report = report or {}
        self.render_issues()

    def add_build_issue(self, issue, build_id):
        self.build_issues.append(dict(issue, bau_id=build_id, bau_revision=self.document.revision))
        self.render_issues()

    def clear_build_issues(self):
        """Ein neuer Bau beginnt: die Meldungen des vorigen ersetzen (UX B14, 3.12.2026: nach Abbruch und Neubau standen
        längst behobene Fehler weiter oben, der Zähler lief auf 2/87/18)."""
        if self.build_issues:
            self.build_issues = []
            self.render_issues()

    def _build_issues_now(self):
        """Baumeldungen ohne Doppelte (gleiche Regel und gleicher Text wie die Prüfung des Editors oder untereinander);
        nach einer Änderung als „aus dem letzten Bau“ markiert."""
        eigene = {(i.get("id"), i.get("text")) for i in self.validation_issues}
        aus, gesehen = [], set()
        for issue in self.build_issues:
            k = (issue.get("id"), issue.get("text"))
            if k in eigene or k in gesehen:
                continue
            gesehen.add(k)
            aus.append(dict(issue, bau_veraltet=issue.get("bau_revision") not in (None, self.document.revision)))
        return aus

    def render_issues(self, *args):
        gewaehlt = (self.issues.currentItem().data(Qt.UserRole) if self.issues.currentItem() is not None else None)
        rollstand = self.issues.verticalScrollBar().value()        # UX M13: Liste springt nicht unter dem Zeiger
        self.issues.clear()
        issues = self.validation_issues + self._build_issues_now()
        issues += self._env_issue_list(issues)
        for rule in self.validation_report.get("nicht_geprueft", []):
            issues.append({"id": rule, "level": "Nicht geprüft",
                           "text": tr("This rule has not been checked yet in this check.")})
        level, search = self.issue_filter.currentData() or "Alle", self.issue_search.text().casefold()
        from . import meldungen_ui
        sichtbar = []
        for issue in sorted(issues, key=issue_order):
            text = meldungen_ui.zeile(issue)
            if level == "Alle" and issue["level"] == "Nicht geprüft":
                continue                     # nur mit Filter „Nicht geprüft“ (sonst überdecken sie die Meldungen)
            suchtext = " ".join((text, german_numbers(meldung(issue.get("text", ""))), issue["id"],
                                 str(issue.get("kurz") or ""), str(issue.get("bau_id") or ""))).casefold()
            if level != "Alle" and issue["level"] != level or search and search not in suchtext:
                continue
            sichtbar.append(issue)
        # UX B15: gleiche Meldungen gebündelt; wer nach der Regel sucht („List each“), sieht sie einzeln
        einzeln = {i.get(k) for i in sichtbar for k in ("id", "kurz") if search and str(i.get(k) or "").casefold() == search}
        for issue in meldungen_ui.gruppieren(sichtbar, einzeln=einzeln):
            text = meldungen_ui.zeile(issue)
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, issue)
            tip = text + "\n" + german_numbers(meldung(issue.get("text", "")))
            if issue.get("bau_id"):
                tip += "\n" + tr("Build {id}", id=issue["bau_id"])
            item.setToolTip(tip)
            item.setForeground(QColor("#6F7D8A" if issue.get("bau_veraltet") else
                                      meldungen_ui.FARBEN.get(issue["level"], "#8D9BA9")))
            self.issues.addItem(item)
            if gewaehlt is not None and issue == gewaehlt:
                self.issues.setCurrentItem(item)            # Detailbereich bleibt bei der gewählten Meldung
        self.issues.verticalScrollBar().setValue(rollstand)
        if self.issues.currentItem() is None:
            self.issue_details.zeigen(None)
        self.suggested_shift = next((issue["versatz_vorschlag"] for issue in issues if issue.get("versatz_vorschlag")),
                                    None)
        self.issue_fix_button.setVisible(self.suggested_shift is not None)
        veraltet = [i for i in issues if i.get("bau_veraltet")]
        issues = [i for i in issues if not i.get("bau_veraltet")]    # gezählt und markiert wird der aktuelle Stand
        self.update_issue_marks([i for i in issues if i["level"] != "Nicht geprüft"])
        errors = sum(issue["level"] == "Fehler" for issue in issues)
        warnings = sum(issue["level"] == "Warnung" for issue in issues)
        stages = ", ".join(tr(s) for s in self.validation_report.get("stufen", [])) or tr("pending")
        hints = sum(issue["level"] == "Hinweis" for issue in issues)
        # UX M2 (2.12.2026): „not checked: 49“ klang nach einem Mangel – gemeint sind Regeln, die erst der Bau prüft
        offen = len(self.validation_report.get('nicht_geprueft', []))
        teile = [trn(errors, "{n} error", "{n} errors"), trn(warnings, "{n} warning", "{n} warnings"),
                 trn(hints, "{n} hint", "{n} hints")]
        if offen:     # UX M12: Klick zeigt diese Regeln (Filter „Not checked“)
            teile.append('<a href="#nicht_geprueft" style="color:#8FB8E0">%s</a>' % trn(
                offen, "{n} rule is checked during the build", "{n} rules are checked during the build"))
        if veraltet:
            teile.append(trn(len(veraltet), "{n} message from the last build", "{n} messages from the last build"))
        if self.validation_report.get("stufen") or issues:
            self.issue_summary.setText(" · ".join(teile))
        else:                                  # noch keine Prüfung, aber Meldungen des letzten Baus (UX B14)
            self.issue_summary.setText(" · ".join([tr("Not checked yet")] + teile[3 + bool(offen):]))
        self.issue_summary.setToolTip(tr("Stages checked: {stages}", stages=stages))
        self.issue_summary.setWordWrap(True)
        checked = bool(self.validation_report.get("stufen")) or bool(issues)
        if not checked:
            self.issue_badge.setText(tr("Not checked yet"))
            self.issue_badge.setStyleSheet("")
            self.results.setTabText(self.issue_tab, tr("Checks"))
        else:
            self.issue_badge.setText(" · ".join((trn(errors, "{n} error", "{n} errors"),
                                                trn(warnings, "{n} warning", "{n} warnings"),
                                                trn(hints, "{n} hint", "{n} hints"))) if errors or warnings or hints
                                     else tr("No problems found"))
            self.issue_badge.setStyleSheet("color: %s; font-weight: 600;" % (
                "#F07878" if errors else "#D6A94A" if warnings else "#5BD08A"))
            # UX M5: ein Name, dieselbe Zählweise wie die Statuszeile (Fehler, Warnungen, Hinweise)
            zahlen = [f"{symbol} {anzahl}" for symbol, anzahl in (("✖", errors), ("▲", warnings), ("ⓘ", hints)) if anzahl]
            self.results.setTabText(self.issue_tab, tr("Checks") + " · " + (" ".join(zahlen) if zahlen else tr("ok")))

    def choose_game_folder(self):
        """Spielordner von F1 25 wählen (programmweit gemerkt) und den Umgebungskatalog neu laden."""
        pfad = spielordner.waehlen(self)
        if not pfad:
            return
        self.status_label.setText(tr("Game folder: {ordner}", ordner=pfad))
        if self.env_catalog is None or self.env_panel.isVisible():
            self.load_env_catalog()

    def open_settings(self):
        """Dialog Settings (UX A8): Sprache, Update-Suche, Spielordner, Swofty Launcher, Grundpaket."""
        from .einstellungen_ui import SettingsDialog
        return SettingsDialog.zeigen(self)

    def setup_carrier(self):
        """Portimão-Mod als Träger einrichten (Datei suchen, Download öffnen, prüfen, ablegen)."""
        from .ansicht import settings
        from .traeger_ui import CarrierDialog
        from .adapter import toolkit_path
        try:
            project = self.document.project
            root = toolkit_path(project.manifest.get("werkzeugkasten") if project else None)
        except (ValueError, AttributeError):
            root = None
        path = CarrierDialog.ask(self, None, settings(), root)
        if path:
            self.status_label.setText(tr("Base package set up: {path}", path=path))

    # ------------------------------------------------------------------ Kontextmenü der Karte (UX K1, 2.12.2026)
    def _map_context_menu(self, ziel, pos):
        """Menü für die Stelle unter der Maus: Punkt/Segment, Linie, Zone, Kamera, Kurve, Umgebungsobjekt oder leere
        Fläche. Wie in anderen Editoren folgt die Auswahl dem Rechtsklick (eine gewählte Gruppe bleibt)."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.setToolTipsVisible(True)
        readonly = self.document.project.readonly
        punkte = self.document.ml.get("art") == "kontrollpunkte"
        art = ziel["art"]

        def add(text, callback, enabled=True):
            a = menu.addAction(text)
            a.triggered.connect(lambda _c=False: callback())
            a.setEnabled(enabled)
            return a

        if art == "umgebung":
            kennung = ziel["kennung"]
            if kennung not in self.document.env_selected:
                self.document.env_select({kennung}, kennung)
            editable = self.document.env_editable
            add(tr("Face the track"), self._env_face_track, editable)
            if (self.document.env_object(kennung) or {}).get("gruppe"):
                add(tr("Select group"), self._env_select_group)
            menu.addSeparator()
            add(tr("Delete") + "\t" + tr("Del"), lambda: self.document.env_delete(), editable)
        elif art == "kamera":
            add(tr("Show camera group"), lambda: self._camera_clicked(ziel["gruppe"]))
        elif art == "kurve":
            add(tr("Show corner"), lambda: self.show_turn(ziel["nummer"]))
        elif art == "zone":
            add(tr("Show zone properties"), lambda: self._zone_clicked(*ziel["zone"]))
        elif art in ("punkt", "segment"):
            if ziel["index"] not in self.document.selected_indices:
                self.document.select(ziel["index"])
            add(tr("Properties"), self.show_object_properties)
            if punkte:
                menu.addSeparator()
                add(tr("Make corner (straight lines, fixed radius)"), self.make_corner, not readonly)
                add(tr("Make smooth (remove corner)"), self.make_smooth, not readonly)
                add(tr("Align to line"), self.align_to_line, not readonly and len(self.document.selected_indices) >= 3)
                menu.addSeparator()
                add(tr("Copy points") + "\t" + tr("Ctrl+C"), self.copy_points)
                add(tr("Cut points") + "\t" + tr("Ctrl+X"), self.cut_points, not readonly)
            else:
                menu.addSeparator()
                add(tr("+ Arc"), lambda: self.document.insert_segment("bogen"), not readonly)
                add(tr("Split segment"), self.document.split_segment, not readonly)
                add(tr("Straight ↔ arc"), self.document.switch_segment, not readonly)
                add(tr("Convert to control points"), self.convert_to_points, not readonly)
            if self.document.project.closed:
                add(tr("Open lap here"), self.open_here, not readonly)
            menu.addSeparator()
            add(tr("Delete") + "\t" + tr("Del"), self.document.delete, not readonly)
        elif art == "linie":
            add(tr("Insert point here"), lambda: self.map.insert_at(ziel["punkt_szene"]), not readonly)
        if art == "leer" and punkte and not self.document.project.closed and not readonly:
            add(tr("Paste points") + "\t" + tr("Ctrl+V"), self.paste_points)
        if not self.document.project.closed and self.close_action.isEnabled():
            menu.addSeparator()
            menu.addAction(self.close_action)
        menu.addSeparator()
        add(tr("Show whole track") + "\t" + tr("Home"), self.map.fit_track)
        if self.document.selected_indices and art != "leer":
            add(tr("Centre on selection") + "\tF", self.map.focus_selection)
        menu.addMenu(self.tool_menu)
        return menu

    def ask_action(self, titel, text, knopf, extra=None):
        """Meldung mit dem Schritt, der weiterhilft (UX M8, 2.12.2026): True, wenn der Nutzer ``knopf`` wählt. Ohne
        Bedienung (Tests, Skripte) nur die Meldung wie bisher, nie ein wartendes Fenster. ``extra``: (Text, Aufruf) für
        einen zweiten Weg, z. B. „Get Swofty Launcher …“ (UX B19); er schließt die Frage mit False."""
        if not self.interactive:
            QMessageBox.information(self, titel, text)
            return False
        frage = QMessageBox(QMessageBox.Question, titel, text, parent=self)
        weiter = frage.addButton(knopf, QMessageBox.AcceptRole)
        zweiter = frage.addButton(extra[0], QMessageBox.ActionRole) if extra else None
        frage.addButton(QMessageBox.Cancel)
        frage.setDefaultButton(weiter)
        frage.exec()
        if zweiter is not None and frage.clickedButton() is zweiter:
            extra[1]()
            return False
        return frage.clickedButton() is weiter

    def ask_swofty(self, titel=None):
        """Swofty Launcher fehlt (UX B19): erklären, was er ist, und neben „Choose swofty.exe …“ den Download anbieten."""
        from .ux import SWOFTY_URL
        return self.ask_action(titel or tr("Swofty Launcher"),
                               tr("Swofty Launcher not found. It loads your tracks into F1 25. If it is installed, "
                                  "choose swofty.exe in its bin folder; otherwise get it first."),
                               tr("Choose swofty.exe …"),
                               (tr("Get Swofty Launcher …"), lambda: QDesktopServices.openUrl(QUrl(SWOFTY_URL))))

    # ------------------------------------------------------------------ Meldungen mit Handlung (UX M7, 2.12.2026)
    def _issue_actions(self, issue):
        """Knöpfe im Detailbereich einer Meldung: nur, wo die Handlung eindeutig ist; jede ist rückgängig zu machen."""
        from . import meldungen_ui
        rid = issue.get("id")
        objekt = (issue.get("ort") or {}).get("objekt")
        aktionen = []

        def kategorie(key, text, fein=False):
            aktionen.append((text, lambda: self._show_category(key, fein)))
        if issue.get("gruppe"):                        # Sammelzeile (UX B15): eine Handlung für alle, dann einzeln
            objekte = sorted({(m.get("ort") or {}).get("objekt") for m in issue["gruppe"]} - {None})
            objekte = [o for o in objekte if self.document.env_object(o) is not None]
            if rid == "UMG_SCHIEF" and objekte:
                aktionen.append((trn(len(objekte), "Put {n} object on a foundation", "Put all {n} objects on foundations"),
                                 lambda: self.document.env_set(set(objekte), boden="fundament")))
            if rid == "UMG_AUSSERHALB" and objekte:
                aktionen.append((trn(len(objekte), "Delete {n} object", "Delete all {n} objects"),
                                 lambda: self.document.env_delete(set(objekte))))
            kurz = str(issue.get("kurz") or rid)
            aktionen.append((tr("List each"), lambda: self.issue_search.setText(kurz)))
            return aktionen
        if issue.get("versatz_vorschlag"):
            vorschlag = list(issue["versatz_vorschlag"])
            aktionen.append((tr("Centre track in the play area"),
                             lambda: self.set_shift(vorschlag, tr("Centre track in the play area"))))
        if rid == "LAGE_AUSSERHALB_AO":
            aktionen.append((tr("Set game world offset …"), self.choose_shift))
        if rid in ("LAENGE_UEBER_ORIGINALEN", "KI_GATES_VIELE") or rid == "PVS_ZELLEN_VIELE" and issue["level"] == "Warnung":
            aktionen.append((tr("Scale track …"), self.scale_track))
        if rid in ("GEO_RAND_FALTUNG", "GEO_RAENDER_SCHNITT", "BRUECKE_ZU_NIEDRIG", "BRUECKE_FLACH", "BRUECKE_UEBERLAPPT"):
            aktionen.append((tr("Show properties"), lambda: self._issue_properties(issue)))
        if rid == "GRID_IN_KURVE":
            kategorie("startaufstellung", tr("Starting grid"))
        if rid == "DRS_ANZAHL":
            kategorie("drs_zonen", tr("DRS: own zones"))
        if rid in ("XMODE_IN_KURVE", "XMODE_EIGENE_UNGETESTET"):
            kategorie("xmode_zonen", tr("Straight Mode: zones"))
        if meldungen_ui.unterart(issue)[0] == "klothoide_gekuerzt":
            kategorie("mittellinie", tr("Centreline: smoothing, transitions"))
        if rid == "BRUECKE_ZU_NIEDRIG" and (self.document.project.raw.get("mittellinie") or {}).get("art") == "kontrollpunkte":
            aktionen.append((tr("Raise the upper part"), self._raise_bridge))
        if rid == "BOX_FEHLT":
            aktionen.append((tr("Switch on pit lane"), self._pit_lane_on))
        if rid == "BOX_ANZAHL_ANGEHOBEN":
            aktionen.append((tr("Set 11 pit boxes"), lambda: self._set_pit_boxes(11)))
        if rid in ("BOX_ANZAHL_ANGEHOBEN", "BOX_BEGRENZT", "BOX_LINIE_KURVE", "BOX_SPLINE_SPRUNG"):
            kategorie("boxengasse", tr("Pit lane"), fein=rid == "BOX_LINIE_KURVE")   # Linienlängen: Feinabstimmung
        if rid == "UMG_SCHIEF" and objekt and self.document.env_object(objekt) is not None:
            aktionen.append((tr("Put on a foundation"), lambda: self._env_foundation(objekt)))
        if rid == "UMG_AUSSERHALB" and objekt and self.document.env_object(objekt) is not None:
            aktionen.append((tr("Delete object"), lambda: self.document.env_delete({objekt})))   # UX B16
        if objekt and (self.document.env_object(objekt) is not None
                       or self.document.terrain_form(objekt) is not None):
            aktionen.append((tr("Show object"), lambda: self.jump_env_object(objekt)))
        return aktionen

    def _raise_bridge(self):
        """BR-01 (Brücken B5): obere Äste zu niedriger Kreuzungen im Arbeitsprozess anheben (``kreuzung.anheben``),
        Ergebnis als ein Rückgängig-Schritt übernehmen."""
        if getattr(self, "bridge_job", None):
            return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            QMessageBox.warning(self, tr("Raise the upper part"), meldung(error))
            return
        self.status_label.setText(tr("Raising the upper part of the crossing …"))
        self.bridge_job = ProcessJob(self)
        self.bridge_job.done.connect(self._raise_bridge_done)
        self.bridge_job.start(worker_command(), {"task": "bruecke_anheben", "raw": self.document.project.raw,
                                                 "basis": str(self.document.project.basis), "toolkit": str(root)})

    def _raise_bridge_done(self, code, text):
        job, self.bridge_job = self.bridge_job, None
        if job:
            job.deleteLater()
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
        except (ValueError, TypeError) as error:
            self.status_label.setText(tr("Upper part not raised: {error}", error=meldung(str(error))[:200]))
            return
        neu, bericht = result["raw"], result["bericht"]

        def uebernehmen(raw, meta):
            raw.clear()
            raw.update(neu)
        self.document.edit(tr("Raise the upper part"), uebernehmen)
        from .ux import zahl
        self.status_label.setText(tr("Upper part raised by up to {m} at {n} control points.",
                                     m=zahl(bericht["angehoben_m"], 1, "m"), n=bericht["punkte"]) if bericht["ok"] else
                                  tr("Upper part raised, but the crossing is still too low; raise it further by hand."))

    def _pit_lane_on(self):
        """BO-00 (UX E11): Boxengasse mit Standardwerten einschalten (ein Rückgängig-Schritt) und zeigen."""
        self.document.edit(tr("Switch on pit lane"),
                           lambda raw, meta: raw.setdefault("boxengasse", {}).__setitem__("aktiv", True))
        self._show_category("boxengasse")

    def _show_category(self, key, fein=False):
        """Eigenschaftskategorie zeigen (Knopf einer Meldung); ohne sichtbare Eigenschaften in den Bereich Track.
        ``fein``: Feinabstimmung gleich aufgeklappt (UX A10)."""
        if not self.right_panel.isVisible() or self.arbeitsbereich in ("bauen", "3d"):
            self.set_workspace("strecke")
        if fein:
            self._fein_offen.add(key)
        self.category.setCurrentIndex(self.category.findData(key))
        self._refresh_properties()
        self.right_panel.ensureWidgetVisible(self.properties)

    def _issue_properties(self, issue):
        """Zur Stelle der Meldung springen und die Eigenschaften des Objekts dort zeigen."""
        if self.arbeitsbereich in ("bauen", "3d"):
            self.set_workspace("strecke")
        item = QListWidgetItem()
        item.setData(Qt.UserRole, issue)
        self.jump_issue(item)
        self.show_object_properties()

    def _set_pit_boxes(self, anzahl):
        self.document.edit(tr("Number of pit boxes"),
                           lambda raw, meta: raw.setdefault("boxengasse", {}).__setitem__("boxen", int(anzahl)))

    def _env_foundation(self, kennung):
        """Umgebungsobjekt auf ein Fundament stellen (der Bau ebnet den Boden darunter)."""
        self.jump_env_object(kennung)
        self.document.env_set({kennung}, boden="fundament")

    def show_object_properties(self):
        """Eigenschaften des gewählten Objekts zeigen (Kontextmenü)."""
        if not self.view_state.get("eigenschaften", True):
            self.apply_feature("eigenschaften", True)
        self.category.setCurrentIndex(self.category.findData("object"))
        self.right_panel.ensureWidgetVisible(self.properties)

    def keyPressEvent(self, event):
        """Werkzeugtasten fensterweit (UX A4, 2.12.2026). Sie kommen hier nur an, wenn kein Feld sie verbraucht hat:
        Textfelder, Zahlenfelder, Listen, Tabellen und Klapplisten behalten ihre Buchstaben. In der Karte wirken sie
        wie bisher über ``MapView.keyPressEvent``."""
        mods = event.modifiers() & ~Qt.KeypadModifier
        if mods == Qt.NoModifier and event.key() in TOOL_KEYS:
            self.set_mode(TOOL_KEYS[event.key()])
            event.accept()
            return
        if mods == Qt.NoModifier and event.key() in (Qt.Key_Home, Qt.Key_F):
            self.map.fit_track() if event.key() == Qt.Key_Home else self.map.focus_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def show_look_settings(self):
        """Kategorie „Look and identity“ im Arbeitsbereich Environment zeigen (Link „change …“ im Baudialog)."""
        if self.arbeitsbereich != "umgebung":
            self.set_workspace("umgebung")
        if not self.view_state.get("eigenschaften", True):
            self.apply_feature("eigenschaften", True)
        self.category.setCurrentIndex(self.category.findData("aussehen"))
        self.right_panel.ensureWidgetVisible(self.look_panel)
        self.raise_()
        self.activateWindow()

    def open_build(self):
        from .build import BuildDialog
        d = self.build_dialog
        if d and (d.job or (d.background_hidden and d.project is self.document.project)):
            d.show()                                   # ausgeblendeter Bau bzw. sein Ergebnis wieder anzeigen
            d.raise_()
            return
        if self.build_dialog:
            self.build_dialog.deleteLater()
        self.build_dialog = BuildDialog(self)
        self.build_dialog.setWindowModality(Qt.NonModal)     # Weiterarbeiten während des Baus (Schnappschuss)
        self.build_dialog.show()

    def open_playtests(self, select=None):
        from .build import PlaytestDialog
        self.playtest_dialog = PlaytestDialog(self.document.project, self, select=select)
        self.playtest_dialog.exec()

    def open_swofty_addons(self):
        """Installierte Swofty-Addons verwalten (20.11.2026)."""
        from .adapter import swofty_programm
        from .ansicht import settings as app_settings
        from .build import SwoftyAddonsDialog
        settings = self.document.project.manifest.get("bauen") or {}
        programm = (swofty_programm(app_settings().value("swofty/programm") or None)
                    or swofty_programm(settings.get("swofty_programm")))
        if programm is None:
            # UX M8 (2.12.2026): statt Verweis auf den Baudialog den Launcher hier wählen lassen und weitermachen
            if not self.ask_swofty(tr("Swofty add-ons")):
                return
            wert, _ = QFileDialog.getOpenFileName(self, tr("Choose swofty.exe (the launcher's bin folder)"), "",
                                                  "swofty.exe")
            programm = swofty_programm(wert) if wert else None
            if programm is None:
                return
            app_settings().setValue("swofty/programm", str(programm))
        self.swofty_dialog = SwoftyAddonsDialog(programm, self)
        self.swofty_dialog.exec()

    def open_cleanup(self):
        from .build import CleanupDialog, build_folders
        try:
            output, packages = build_folders(self.document.project)
        except ValueError as error:
            self.error(meldung(error))
            return
        self.cleanup_dialog = CleanupDialog(self.document.project, output, packages, self)
        self.cleanup_dialog.exec()

    def _update_close_action(self, art, editable, reason):
        """Solange die Runde offen ist, ist Schließen der nächste Schritt: Der Knopf fällt dann auf (Regel ``QToolButton#runde``)."""
        closed = self.document.project.closed
        ready = closed or art != "kontrollpunkte" or len(self.document.points) >= 4
        self.close_action.setText(tr("Open lap") if closed else tr("Close lap"))
        tip = (reason if not editable else tr("At least four control points are needed to close the lap.")
               if not ready else tr("Connect the first and last point, or open the lap again"))
        for action in (self.close_action, self.close_tool):
            action.setEnabled(editable and ready)
            action.setToolTip(tip)
        self._close_tool_zeigen()
        button = self.toolbar.widgetForAction(self.close_tool)
        if button is not None and button.property("offen") != (not closed):
            button.setProperty("offen", not closed)
            button.style().unpolish(button)
            button.style().polish(button)
        # UX E2: ohne geschlossene Runde gibt es nichts zu prüfen, zu bauen oder im Profil zu zeigen
        for action, tip_closed in ((self.check_action, self._check_tip), (self.build_action, self._build_tip)):
            action.setEnabled(closed)
            action.setToolTip(tip_closed if closed else tr("Close the lap first (at least four control points)."))
        self._update_bottom_area()

    def _update_bottom_area(self):
        """Reiter unter der Karte: wie im Menü Ansicht, aber erst ab geschlossener Runde (UX E2, 2.12.2026). Vorher gab
        es dort nur Knöpfe ohne Funktion, und dem Zeichnen fehlte ein Drittel der Höhe."""
        if hasattr(self, "results"):
            self.results.setVisible(bool(self.view_state.get("unterer_bereich", True)) and self.document.project.closed)

    def toggle_closed(self):
        try:
            self.document.close_round()
        except ValueError as error:
            self.error(meldung(error))

    def set_theme(self, theme="dunkel"):
        """Farben setzen. Seit 10.11.2026 gibt es nur das dunkle Design; ``thema`` alter Projekte wird ignoriert."""
        dark = True
        palette = QPalette()
        for role, color in ((QPalette.Window, "#101820" if dark else "#F3F6F8"),
                            (QPalette.WindowText, "#F1F5F9" if dark else "#162331"),
                            (QPalette.Base, "#18232E" if dark else "#FFFFFF"),
                            (QPalette.AlternateBase, "#22313F" if dark else "#E8EEF3"),
                            (QPalette.Text, "#F1F5F9" if dark else "#162331"),
                            (QPalette.PlaceholderText, "#9BA9B6" if dark else "#657B8E"),
                            (QPalette.Button, "#22313F" if dark else "#E8EEF3"),
                            (QPalette.ButtonText, "#F1F5F9" if dark else "#162331"),
                            (QPalette.Highlight, "#005C73"), (QPalette.HighlightedText, "#FFFFFF"),
                            (QPalette.ToolTipBase, "#22313F" if dark else "#FFFFFF"),
                            (QPalette.ToolTipText, "#F1F5F9" if dark else "#162331")):
            palette.setColor(role, QColor(color))
        palette.setColor(QPalette.Disabled, QPalette.Text, QColor("#9BA9B6" if dark else "#657B8E"))
        palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#9BA9B6" if dark else "#657B8E"))
        QApplication.instance().setPalette(palette)
        line = "#52677A" if dark else "#CFDAE2"
        muted = "#8D9BA9" if dark else "#5B6F80"
        QApplication.instance().setStyleSheet(
            "QWidget { font-family: 'Segoe UI'; font-size: 13px; } "
            "QToolBar { spacing: 4px; padding: 4px 6px; border-bottom: 1px solid %(line)s; } "
            "QToolButton { padding: 4px 8px; border-radius: 4px; } "
            "QToolButton:checked { background: #005C73; color: #FFFFFF; } "
            "QToolButton#primary { background: #0A7D4B; color: #FFFFFF; font-weight: 600; padding: 4px 14px; } "
            "QToolButton#primary:hover { background: #0E9A5D; } "
            "QToolButton#primary:disabled { background: #3A4A58; color: #9BA9B6; font-weight: 600; } "
            "QToolButton#runde[offen=\"true\"]:enabled { background: #D6A94A; color: #101820; font-weight: 600; padding: 4px 14px; } "
            "QToolButton#runde[offen=\"true\"]:enabled:hover { background: #E8BE62; } "
            "QPushButton, QComboBox { min-height: 30px; } "
            "QLabel#heading { color: %(muted)s; font-size: 11px; font-weight: 600; letter-spacing: 1px; padding-top: 4px; } "
            "QFrame#welcome { border: 1px solid %(line)s; border-radius: 8px; } "
            "QTabBar::tab { padding: 8px 12px; } QTableWidget::item { padding: 5px; } QListWidget::item { padding: 4px; } "
            "QTabBar#arbeitsbereiche::tab { padding: 5px 14px; margin-right: 2px; border: none; border-radius: 4px; "
            "color: %(muted)s; background: transparent; } "
            "QTabBar#arbeitsbereiche::tab:selected { background: #005C73; color: #FFFFFF; font-weight: 600; } "
            "QTabBar#arbeitsbereiche::tab:hover:!selected { color: palette(text); background: %(line)s; } "
            "QSplitter::handle { background: %(line)s; } QStatusBar QLabel { padding: 0 6px; } "
            # UX V9 (3.12.2026): Fokus mit der Tastatur sichtbar (vorher nur im Feld „Go to“ zu ahnen)
            "QToolButton:focus { border: 1px solid #4FB3D9; } "
            "QPushButton:focus { border: 1px solid #4FB3D9; border-radius: 4px; padding: 4px 10px; background: palette(button); } "
            "QLineEdit:focus, QAbstractSpinBox:focus { border: 1px solid #4FB3D9; } "
            "QAbstractItemView:focus { border: 1px solid #4FB3D9; } "
            "QCheckBox:focus, QRadioButton:focus { color: #8FD3F0; }"
            % {"line": line, "muted": muted})
        self.map.dark = dark
        self.map.viewport().update()
        for widget in (self.height, self.bank, self.cross):
            widget.update()

    def choose_toolkit(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Choose the folder containing strecke/definition.py"))
        if folder:
            try:
                toolkit_path(folder)
                self.document.edit(tr("Assign toolkit"), lambda raw, meta: meta.update(werkzeugkasten=folder))
            except ValueError as error:
                self.error(meldung(error))

    def shift_dialog(self):
        """Dialog „Spielweltversatz“: drei Zahlenfelder statt einer JSON-Liste, dazu der Vorschlag der letzten Prüfung
        (UX M7, 2.12.2026). Gibt (Dialog, Felder) zurück; ``choose_shift`` führt ihn aus."""
        current = list(self.document.project.manifest.get("versatz", [0, 0, 0]))
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Game world offset"))
        layout = QVBoxLayout(dialog)
        intro = QLabel(tr("Moves the whole track in the game world, in metres. It has to lie inside the hole of the "
                          "outer terrain; the check (KO-02) suggests a value when it does not."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        fields = []
        for label, value in zip((tr("x (east–west)"), tr("y (height)"), tr("z (north–south)")), current):
            field = QDoubleSpinBox()
            field.setRange(-5000.0, 5000.0)
            field.setDecimals(1)
            field.setSuffix(" m")
            field.setValue(float(value))
            form.addRow(label, field)
            fields.append(field)
        layout.addLayout(form)
        if self.suggested_shift:
            suggestion = list(self.suggested_shift)
            use = QPushButton(tr("Use the suggestion of the check: {wert}",
                                 wert="[%s]" % ", ".join(zahl(v, 0) for v in suggestion)))
            use.clicked.connect(lambda: [f.setValue(float(v)) for f, v in zip(fields, suggestion)])
            layout.addWidget(use)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.setMinimumWidth(420)
        return dialog, fields

    def choose_shift(self):
        dialog, fields = self.shift_dialog()
        if dialog.exec() == QDialog.Accepted:
            self.set_shift([round(f.value(), 1) for f in fields])

    def set_shift(self, value, label=None):
        """Spielweltversatz setzen (mit Rückgängig); gleicher Wert: nichts tun."""
        value = [float(v) for v in value]
        if len(value) != 3 or any(not math.isfinite(v) for v in value):
            self.error(tr("Three finite numbers expected as a JSON list."))
            return
        if [float(v) for v in self.document.project.manifest.get("versatz", [0, 0, 0])] == value:
            return
        self.document.edit(label or tr("Change game world offset"), lambda raw, meta: meta.update(versatz=value))

    def apply_suggested_shift(self):
        """Knopf der Prüfliste: den Versatz aus KO-02 übernehmen, danach prüft der Editor neu."""
        if self.suggested_shift:
            value = list(self.suggested_shift)
            self.set_shift(value, tr("Centre track in the play area"))
            self.status_label.setText(tr("Game world offset set to {wert} · checking again …",
                                         wert="[%s]" % ", ".join(zahl(v, 0) for v in value)))

    def open_output(self):
        filename, _ = QFileDialog.getOpenFileName(self, tr("Read an existing strecke_logik.json"), filter=tr("JSON (*.json)"))
        if filename:
            try:
                self.load_output(filename)
            except (ValueError, OSError) as error:
                self.error(meldung(error))

    def load_output(self, filename):
        data = read_json(filename)
        self.output_file = filename
        self.output_tree.clear()
        self.output_tree.addTopLevelItem(QTreeWidgetItem([str(filename), tr(("External output · relation to the draft "
                                                                             "unchecked · read-only"))]))
        names = {"sektoren": tr("Sectors"), "drs": tr("DRS zones"), "startplaetze": tr("Starting grid"),
                 "boxenplaetze": tr("Pit boxes"), "boxengasse": tr("Pit lane"), "kurven": tr("Detected corners"),
                 "ideallinie": tr("Estimated racing line"), "spielformate": tr("Game format data"),
                 "AISplineData": tr("AI corners and braking lines (AISplineData)"), "TrackSpace": tr("TrackSpace lines"),
                 "pruefung": tr("Generator check"), "annahmen": tr("Assumptions / limits")}
        def append(parent, key, value):
            label = names.get(key, str(key))
            if isinstance(value, (dict, list)):
                node = QTreeWidgetItem([label, tr("{anzahl} entries", anzahl=len(value))])
                parent.addChild(node)
                children = value.items() if isinstance(value, dict) else enumerate(value)
                for child_key, child in children:
                    append(node, child_key, child)
            else:
                parent.addChild(QTreeWidgetItem([label, value_text(value)]))
        append(self.output_tree.invisibleRootItem(), tr("Generator logic · pits / start / sectors / DRS / AI"), data)
        self.output_tree.topLevelItem(1).setExpanded(True)
        self.output_tree.setColumnWidth(0, 460)
        self.output_tree.show()
        self.show_results(self.analysis_page)

    def confirm_discard(self):
        if self.document.undo.isClean():
            return True
        answer = QMessageBox.question(self, tr("Unsaved draft"), tr("Save changes before leaving?"), QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self.save_project()
        return answer == QMessageBox.Discard

    def open_dialog(self):
        filename, _ = QFileDialog.getOpenFileName(self, tr("Open project: choose its projekt.json or a track definition"),
                                                  filter=tr("JSON (*.json)"))
        if filename:
            self.load_project(filename)

    def open_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Open project folder"))
        if folder:
            self.load_project(folder)

    def _ask_save_folder(self):
        """Dialog „Save project“: Name (vorbelegt mit dem Streckennamen) und Ort (Standard Documents\\Mapeditor,
        gemerkt). Gibt den neuen Projektordner zurück; ein automatischer Streckenname wird zum gewählten Namen."""
        from .ansicht import settings as app_settings
        store = app_settings()
        name_jetzt = str(self.document.project.raw.get("name") or tr("New track"))
        vorschlag = re.sub(r'[<>:"/\\|?*]', "", name_jetzt).strip() or "Mapeditor"
        ort = str(store.value("speichern/ort") or (Path.home() / "Documents" / "Mapeditor"))
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Save project"))
        layout = QVBoxLayout(dialog)
        info = QLabel(tr("The project is saved in a new folder with this name."))
        info.setWordWrap(True)
        layout.addWidget(info)
        form = QFormLayout()
        name_feld = QLineEdit(vorschlag)
        form.addRow(tr("Name:"), name_feld)
        ort_zeile = QHBoxLayout()
        ort_feld = QLineEdit(ort)
        waehlen = QPushButton(tr("Choose …"))
        ort_zeile.addWidget(ort_feld, 1)
        ort_zeile.addWidget(waehlen)
        form.addRow(tr("Location:"), ort_zeile)
        layout.addLayout(form)
        ziel = QLabel()
        ziel.setStyleSheet("color: palette(placeholder-text);")
        layout.addWidget(ziel)
        knoepfe = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        knoepfe.button(QDialogButtonBox.Save).setText(tr("Save"))
        knoepfe.button(QDialogButtonBox.Cancel).setText(tr("Cancel"))
        knoepfe.accepted.connect(dialog.accept)
        knoepfe.rejected.connect(dialog.reject)
        layout.addWidget(knoepfe)

        def zeigen():
            sauber = re.sub(r'[<>:"/\\|?*]', "", name_feld.text()).strip()
            ziel.setText(tr("Folder: {path}", path=str(Path(ort_feld.text()) / sauber)) if sauber else "")
            knoepfe.button(QDialogButtonBox.Save).setEnabled(bool(sauber and ort_feld.text().strip()))
        waehlen.clicked.connect(lambda: ort_feld.setText(
            QFileDialog.getExistingDirectory(dialog, tr("Choose where projects are kept"), ort_feld.text()) or ort_feld.text()))
        name_feld.textChanged.connect(zeigen)
        ort_feld.textChanged.connect(zeigen)
        zeigen()
        dialog.setMinimumWidth(520)
        if dialog.exec() != QDialog.Accepted:
            return None
        sauber = re.sub(r'[<>:"/\\|?*]', "", name_feld.text()).strip()
        store.setValue("speichern/ort", ort_feld.text().strip())
        vorlage_muster = "^" + re.escape(tr("{track} (template)", track="SPURNAME")).replace("SPURNAME", ".+") + "$"
        automatisch = (name_jetzt == tr("New track") or re.match(vorlage_muster, name_jetzt)
                       or re.match(r"^" + re.escape(tr("Suggestion {seed}", seed="")) + r"\d+$", name_jetzt))
        if automatisch and sauber != name_jetzt:
            self.document.edit(tr("Rename track"), lambda raw, meta: raw.update(name=sauber))
        return str(Path(ort_feld.text().strip()) / sauber)

    def load_project(self, path, shift=None):
        try:
            project = Project.open(path)
            if shift is not None:
                project.manifest["versatz"] = list(shift)
            if self.confirm_discard():
                self.replace_project(project)
        except (ValueError, OSError, KeyError, TypeError) as error:
            self.error(meldung(error))

    def replace_project(self, project):
        if self.build_dialog and self.build_dialog.job:
            self.status_label.setText(tr("Finish or cancel the build before switching projects."))
            return
        self._sicherung_zeit = None
        self.preview_timer.stop()
        self.preview_pending = False
        if self.job:
            self.job.done.disconnect()
            self.job.cancel()
            self.job.process.waitForFinished(1500)
            self.job.deleteLater()
            self.job = None
        self._stop_analysis()
        self.check_cache.clear()
        self.analysis = self.analysis_key = None
        self.map.analysis = self.speed.analysis = None
        self._set_analysis_note("")
        self._update_summary()
        self.document.project = project
        self.document.undo.clear()
        self.document.selected = -1
        self.document.selected_indices.clear()
        self.document.env_selected.clear()
        self.document.env_primary = None
        self.document.env_only = False
        self.document.bild_only = False
        self.document.revision += 1
        self.env_check_timer.stop()
        self._stop_env_check()
        self.env_issues = []
        self.preview, self.defaults = None, {}
        self.output_tree.clear()
        self.build_issues.clear()
        self.set_issues([], {})
        self.fit_after_preview = True
        self.set_theme(project.manifest.get("thema", "dunkel"))
        self._changed()
        self._remember_current()
        self.request_preview()
        if self.interactive and project.umgebung and project.umgebung.get("objekte"):
            self.load_env_catalog()
        self._report_grid_migration()

    def _report_grid_migration(self):
        """Alte 22 Startplätze wurden beim Öffnen auf das Raster umgestellt: sagen und als ungespeichert markieren."""
        if not getattr(self.document.project, "grid_migrated", False):
            return
        from .adapter import build_grid
        self.document.undo.resetClean()
        self._title()
        self.status_label.setText(tr("Grid slots now follow the build grid ({cars} cars) instead of the old fixed 22. "
                                     "Save to keep it; a fixed number can be set under Starting grid → Count.",
                                     cars=build_grid(self.document.project.manifest)))

    def _base_defaults(self):
        """(Werkzeugkasten, Vorschlag fürs Grundpaket) für die Dialoge „Neu …“ (1.12.2026, Grundpaket wählen)."""
        from . import traeger
        from .ansicht import settings
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError:
            root = None
        app_settings = settings() if self.interactive else None
        return root, traeger.default_base(app_settings, root)

    def _set_base(self, project, key):
        """Gewähltes Grundpaket ins neue Projekt (``bauen.grundpaket``) und als Vorschlag für das nächste merken."""
        from . import traeger
        from .ansicht import settings
        if not key:
            return
        project.manifest.setdefault("bauen", {})["grundpaket"] = key
        if self.interactive:
            traeger.remember_base(settings(), key)

    def new_project(self):
        if not self.confirm_discard():
            return
        key = None
        if self.interactive:
            from .templates import NewProjectDialog
            root, base = self._base_defaults()
            dialog = NewProjectDialog(self, toolkit=root, base=base)
            if dialog.exec() != QDialog.Accepted:
                return
            key = dialog.values()["grundpaket"]
        project = Project()
        self._set_base(project, key)
        self.replace_project(project)
        self._frischer_start()

    def _frischer_start(self):
        """Neues leeres Projekt (UX E13/E12, 3.12.2026): Bereich Track, Werkzeug Select, Übersicht der Eigenschaften,
        kein Modell zum Platzieren und die Karte auf der Spielfläche – vorher blieb der Ausschnitt des alten Projekts,
        gezeichnet wurde dann außerhalb der Fläche."""
        if self.document.project is None or self.document.points:
            return
        self.map.env_model = None
        if hasattr(self, "env_panel"):
            self.env_panel.blockSignals(True)
            try:
                self.env_panel.list.clearSelection()
            finally:
                self.env_panel.blockSignals(False)
        self.set_workspace("strecke")
        self.set_mode("auswahl", focus=False)
        index = self.category.findData("object")
        if index >= 0:
            self.category.setCurrentIndex(index)
        self.map.fit_play_area()

    def new_from_template(self):
        """TUM-CSV, GPX-Spur oder Spielstrecke als neuer, ungespeicherter Entwurf."""
        from .templates import TemplateDialog
        if not self.confirm_discard():
            return
        toolkit = self.document.project.manifest.get("werkzeugkasten")
        def game_tracks():
            try:
                return spielstrecken(toolkit)
            except (ValueError, OSError, RuntimeError) as error:
                # Spiel nicht gefunden: einmal den Ordner wählen lassen, dann erneut
                if not (self.interactive and spielordner.ist_fehlt_meldung(error) and spielordner.anbieten(self)):
                    raise
                return spielstrecken(toolkit)
        root, base = self._base_defaults()
        dialog = TemplateDialog(self, game_tracks=game_tracks, toolkit=root, base=base, bevorzugt_spiel=self.interactive)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["path"]:
            self.error(tr("Please choose a template file."))
            return
        if values["kind"] == "spiel" and not values["code"]:
            self.error(tr("Please enter the track code of the game track (e.g. monza)."))
            return
        entry = dialog.selected_game_track()
        name = entry["name"] if entry else Path(values["path"]).name
        # UX E14: Projektname in der Oberflächensprache („Spielberg (template)“ statt „Vorlage austria (Spiel)“)
        titel = tr("{track} (template)", track=entry["name"].split(" – ")[-1]) if entry else None
        self._create_from_tool(lambda fit: import_template(values["kind"], values["path"], values["code"], fit,
                                                           values["spacing"], toolkit, rennlogik=values["rennlogik"],
                                                           seitenraum=values["seitenraum"], kulisse=values["kulisse"],
                                                           gelaende=values.get("gelaende", False)),
                               tr("Reading template {name}", name=name), values["fit"], tr("Template"),
                               base=values.get("grundpaket"), name=titel)

    def new_from_suggestion(self):
        """Zufälliger, gültiger Streckenvorschlag als neuer, ungespeicherter Entwurf."""
        from .templates import SuggestionDialog
        if not self.confirm_discard():
            return
        root, base = self._base_defaults()
        dialog = SuggestionDialog(self, toolkit=root, base=base)
        if dialog.exec() != QDialog.Accepted:
            return
        v = dialog.values()
        toolkit = self.document.project.manifest.get("werkzeugkasten")
        self._create_from_tool(lambda fit: suggest_track(v["seed"], v["length_m"], v["curves"], v["min_radius_m"], toolkit),
                               tr("Calculating suggestion (seed {seed})", seed=v['seed']), True, tr("Suggestion"),
                               base=v.get("grundpaket"))

    def _create_from_tool(self, make, busy_text, fit, label, base=None, name=None):
        """Führt ``make(fit)`` mit Wartecursor aus, fragt bei zu großer Vorlage nach dem Verkleinern und öffnet das Ergebnis."""
        def run(fit_now):
            self.status_label.setText(busy_text + " …")
            QApplication.setOverrideCursor(Qt.WaitCursor)
            QApplication.processEvents()
            try:
                return make(fit_now)
            finally:
                QApplication.restoreOverrideCursor()
        try:
            result = run(fit)
            info = result["info"]
            if not info.get("passt_in_ao", True):
                answer = QMessageBox.question(
                    self, tr("Template too large"),
                    tr("The template is {breite:.0f} × {tiefe:.0f} m and does not fit into the game world even when "
                       "rotated (about 1,944 × 2,032 m).\n\nScale it down evenly? Widths and heights are kept. With "
                       "“No” the original size is kept; the check then reports it as an error.", breite=info['ausdehnung_m'][0], tiefe=info['ausdehnung_m'][1]), QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
                if answer == QMessageBox.Yes:
                    result = run(True)
                    info = result["info"]
            project = Project(result["raw"], result["manifest"])
            # UX E14: Namen des Werkzeugkastens („Vorlage austria (Spiel)“, „Vorschlag 417433“) in der Oberflächensprache;
            # Spielstrecken aus der Liste mit ihrem Anzeigenamen („Spielberg (template)“)
            alt = str(project.raw.get("name", ""))
            vorlage = re.match(r"^Vorlage (.+) \((?:TUM|GPX|Spiel)\)$", alt)
            vorschlag = re.match(r"^Vorschlag (\d+)$", alt)
            if vorlage:
                project.raw["name"] = name or tr("{track} (template)", track=vorlage.group(1))
            elif vorschlag:
                project.raw["name"] = tr("Suggestion {seed}", seed=vorschlag.group(1))
            boxen = project.raw.setdefault("boxengasse", {})
            if "aktiv" not in boxen:
                boxen["aktiv"] = True            # UX E11: jedes Grundpaket braucht eine Boxengasse (sonst BO-00)
            # I8-6: die KI nutzt den halben Randstein wie auf den Spielstrecken (vorher 1,5 m Abstand zur Linie)
            project.raw.setdefault("ideallinie", {}).setdefault("randstein_nutzen", KI_RANDSTEIN_NEU)
            self._set_base(project, base)
            if result.get("umgebung"):
                project.umgebung = result["umgebung"]       # Kulisse einer Spielstrecke (umgebung.json beim Speichern)
        except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
            self.status_label.setText(tr("{label} not possible: {error}", label=label, error=error))
            self.error(tr("{label} not possible:\n{error}", label=label, error=error))
            return
        self.replace_project(project)
        if self.document.project is not project:
            return
        # Der Entwurf ist neu und ungespeichert: Schließen/Neu fragt vorher nach dem Speichern.
        self.document.undo.resetClean()
        self._title()
        parts = [tr("{label}: {anzahl} points", label=label, anzahl=len(project.raw['mittellinie']['punkte'])), f"{info.get('laenge_m', 0) / 1000:.2f} km"]
        if info.get("kurven_gezaehlt") is not None:
            parts.append(tr("{kurven} corners, smallest radius {radius} m, attempt {versuch}", kurven=info['kurven_gezaehlt'],
                            radius=info.get('radius_min_m'), versuch=info.get('versuch')))
        if info.get("drehung_grad"):
            parts.append(tr("rotated by {grad:.1f}°", grad=info['drehung_grad']))
        if info.get("massstab", 1.0) != 1.0:
            parts.append(tr("scaled down to {prozent:.1f} %", prozent=info['massstab'] * 100))
        if info.get("rennlogik"):
            raw = project.raw
            parts.append(tr("{drs} DRS, {xm} Straight Mode zones, pit lane {box}",
                            drs=len((raw.get("drs") or {}).get("zonen") or []),
                            xm=len((raw.get("x_mode") or {}).get("zonen") or []),
                            box=tr("yes") if (raw.get("boxengasse") or {}).get("aktiv") else tr("no")))
        if info.get("seitenraum"):
            parts.append(tr("{anzahl} side sections", anzahl=len((project.raw.get("seitenraum") or {}).get("abschnitte") or [])))
        if info.get("kulisse"):
            parts.append(tr("{anzahl} scenery objects", anzahl=info["kulisse"].get("objekte", 0)))
        if info.get("gelaende"):
            g = info["gelaende"]
            parts.append(tr("terrain {min} … {max} m", min=zahl(g.get("min_m", 0), 0), max=zahl(g.get("max_m", 0), 0)))
        parts += [meldung(w) for w in info.get("warnungen", [])]
        text = " · ".join(parts) + tr(" · unsaved (Project → Save as …)")
        self.status_label.setText(text)                 # UX L20: ganz in der Statuszeile, kurz als Hinweis über der Karte
        self.map.show_notice(" · ".join(parts[:2]), 12000)

    def save_project(self, save_as=False):
        if self.document.project.readonly:
            self.error(tr("Unknown project version: opened read-only."))
            return False
        folder = self.document.project.folder
        if folder:
            try:
                writable_path(folder)
            except ValueError:
                save_as = True
        if save_as or folder is None:
            if self.interactive:                      # UX S1 (3.12.2026): Name und Ort, der Ordner entsteht selbst
                chosen = self._ask_save_folder()
            else:
                chosen = QFileDialog.getExistingDirectory(self, tr(("Choose project folder (contains projekt.json and "
                                                                    "definition.json)")))
            if not chosen:
                return False
            folder = Path(chosen)
            if (folder / "projekt.json").exists() and folder != self.document.project.folder:
                answer = QMessageBox.question(self, tr("Replace project"), tr(("The chosen folder already contains a "
                                                                                "project. Replace it?")), QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if answer != QMessageBox.Yes:
                    return False
        try:
            self.document.project.save(folder)
            self.document.undo.setClean()
            self._title()
            self.status_label.setText(tr("Project saved: {folder}", folder=folder))
            self._drop_recovery()
            self._remember_current()
            return True
        except (ValueError, OSError) as error:
            self.error(tr("Saving failed: {error}", error=error))
            return False

    def error(self, text):
        self.status_label.setText(text)
        QMessageBox.warning(self, "Mapeditor", text)

    # ------------------------------------------------------------------ Kopieren und Einfügen (Issue #2)
    def copy_points(self):
        from PySide6.QtCore import QMimeData
        from . import kopieren
        try:
            daten = kopieren.kopie(self.document)
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return False
        text = kopieren.als_text(daten)
        mime = QMimeData()
        mime.setData(kopieren.MIME, text.encode("utf-8"))
        mime.setText(text)
        QApplication.clipboard().setMimeData(mime)
        self.status_label.setText(tr("{anzahl} points copied · paste into an open track with Ctrl+V.",
                                     anzahl=len(daten["punkte"])))
        return True

    def cut_points(self):
        if self.document.project.readonly or not self.copy_points():
            return
        anzahl = len(self.document.selected_indices)
        self.document.delete()
        self.status_label.setText(tr("{anzahl} points cut · Ctrl+Z: undo.", anzahl=anzahl))

    # ------------------------------------------------------------------ Bildvorlage (Nachzeichnen)
    def _update_bild_action(self):
        vorhanden = self.werkzeug_bild.vorlage is not None
        action = self.mode_actions.get("nachzeichnen")
        if action is not None:
            action.setEnabled(not self.document.project.readonly)
            action.setToolTip(tr("Trace the track on the reference image  (N)") if vorhanden else
                              tr("Load a reference image first: Map → “Load reference image …” or Ctrl+V with a "
                                 "screenshot"))
        if hasattr(self, "bild_dock"):
            if not vorhanden:
                self.bild_dock.hide()
            if not vorhanden and self.map.mode == "nachzeichnen":
                self.set_mode("auswahl", focus=False)

    def _bild_changed(self):
        """Nur die Bildvorlage wurde geändert (Stützpunkte, Maßstab …): Vorschau und Fahrlinie bleiben gültig."""
        self._title()
        self._update_bild_action()
        self._update_welcome()
        self.map.viewport().update()

    def open_livemap(self):
        if self.document.project.readonly:
            QMessageBox.information(self, tr("Live map"), tr("Unknown project version: read-only."))
            return
        self.livemap.open_dialog(self, self.map)

    def _livemap_refresh(self):
        view = getattr(self, "map", None)
        if view is not None:
            view.viewport().update()

    def load_bildvorlage(self):
        if self.document.project.readonly:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Load reference image"), "",
                                              tr("Images (*.png *.jpg *.jpeg *.bmp *.webp);;All files (*)"))
        if not path:
            return
        try:
            daten = Path(path).read_bytes()
        except OSError as error:
            self.error(tr("Image cannot be read: {error}", error=error))
            return
        self._bildvorlage_setzen(daten, Path(path).name)

    def paste_bildvorlage(self):
        image = QApplication.clipboard().image()
        if image.isNull():
            self.error(tr("The clipboard contains no image. Take a snip with Win+Shift+S, then paste."))
            return
        from .bildvorlage import qimage_png
        self._bildvorlage_setzen(qimage_png(image), tr("Clipboard"))

    def _bildvorlage_setzen(self, daten, quelle):
        from .bildvorlage import SCHLUESSEL, bild_png, neue_vorlage
        if self.document.project.readonly:
            return
        try:
            png, (breite, hoehe) = bild_png(daten)
        except ValueError as error:
            self.error(str(error))
            return
        alt = self.document.project.manifest.get(SCHLUESSEL)
        if isinstance(alt, dict) and alt.get("punkte"):
            answer = QMessageBox.question(self, tr("Replace reference image"),
                                          tr(("The current reference image and its guide points will be replaced. "
                                              "Continue?")),
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        self.document.project.bildvorlage_daten = png
        vorlage = neue_vorlage(breite, hoehe)
        vorlage["quelle"] = quelle
        self.document.edit(tr("Load reference image"), lambda raw, meta: meta.__setitem__(SCHLUESSEL, vorlage))
        self.set_mode("nachzeichnen")
        self.map.fitInView(QRectF(vorlage["x"], vorlage["z"], breite, hoehe).adjusted(-40, -40, 40, 40), Qt.KeepAspectRatio)
        self.status_label.setText(tr("Reference image {quelle} loaded ({breite} × {hoehe} pixels) · first “Measure "
                                     "scale” on the right, then click the start/finish line", quelle=quelle, breite=breite, hoehe=hoehe))

    def remove_bildvorlage(self):
        from .bildvorlage import SCHLUESSEL
        self.document.edit(tr("Remove reference image"), lambda raw, meta: meta.pop(SCHLUESSEL, None))
        self.set_mode("auswahl", focus=False)

    def _massstab_gemessen(self, pixel):
        meter, ok = QInputDialog.getDouble(self, tr("Scale"), tr("How many metres does the measured scale bar show?"),
                                           100.0, 0.1, 100000.0, 1)
        if ok and meter > 0:
            self.werkzeug_bild.massstab(meter / pixel, True)
            self.status_label.setText(tr("Scale measured: {wert} per pixel", wert=zahl(meter / pixel, 3, "m")))

    def bildvorlage_uebernehmen(self):
        """Gültige Runde der Bildvorlage als Kontrollpunkt-Strecke (ein Undo-Schritt, Runde geschlossen)."""
        werkzeug = self.werkzeug_bild
        if not werkzeug.gueltig() or self.document.project.readonly:
            return
        vorlage = werkzeug.vorlage
        hinweise = []
        if not vorlage.get("massstab_geprueft"):
            hinweise.append(tr("The scale was not measured on the scale bar; length and size may be wrong."))
        if not (vorlage.get("massstab_geprueft") and vorlage.get("laenge_soll_m")):
            hinweise.append(tr(("Whether the lap is complete was not checked (measure the scale and enter the target "
                                "length).")))
        if self.document.points or self.document.ml.get("art") != "kontrollpunkte":
            hinweise.append(tr("The current track will be replaced (Ctrl+Z undoes it)."))
        if hinweise:
            answer = QMessageBox.question(self, tr("Use as track"), "\n\n".join(hinweise + [tr("Use it anyway?")]),
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer != QMessageBox.Yes:
                return
        punkte = werkzeug.kontrollpunkte()

        def uebernehmen(raw, meta):
            raw["mittellinie"] = {"art": "kontrollpunkte", "punkte": punkte, "approximation_m": 6.0, "hoehe_monoton": True}
            fahrbahn = raw.setdefault("fahrbahn", {})
            if not any(k in fahrbahn for k in ("breite", "breite_links", "breite_rechts")):
                fahrbahn["breite"] = 14.0
            meta["runde_geschlossen"] = True
        self.document.edit(tr("Use reference image as track"), uebernehmen)
        self.set_mode("auswahl", focus=False)
        self.map.fit_track()
        weit = max(max(abs(p["x"]), abs(p["z"])) for p in punkte) + 7.0
        text = tr("Track taken over: {anzahl} points, {laenge}", anzahl=len(punkte),
                  laenge=zahl(werkzeug.befund["laenge_m"], 0, "m"))
        if weit > 1024:
            text += tr(" · reaches {weite} from the origin, game area ±1,024 m: check the scale or move the track",
                       weite=zahl(weit, 0, "m"))
        self.status_label.setText(text)

    def paste_points(self):
        from . import kopieren
        mime = QApplication.clipboard().mimeData()
        if mime is not None and mime.hasImage() and not mime.hasFormat(kopieren.MIME) and not (mime.text() or "").strip():
            self.paste_bildvorlage()               # Bildschirmfoto (Win+Umschalt+S) als Bildvorlage
            return
        roh = bytes(mime.data(kopieren.MIME)).decode("utf-8") if mime is not None and mime.hasFormat(kopieren.MIME) else             (mime.text() if mime is not None else "")
        try:
            plan = self.document.paste_points(kopieren.aus_text(roh))
        except ValueError as error:
            self.map.overlap_marks = []
            self.status_label.setText(meldung(error))
            return
        # Das eingefügte Stück ist gewählt: im Auswahlwerkzeug verschiebt Ziehen es, statt einen Punkt zu setzen
        self.set_mode("auswahl")
        a, b = plan["neu"]
        teile = [tr("{anzahl} points pasted", anzahl=b - a + 1),
                 tr("added at the end") if plan["hinten"] else tr("added at the start")]
        if plan["umgedreht"]:
            teile.append(tr("reversed"))
        if plan["verschoben"] is not None:
            teile.append(tr("moved to the open end ({abstand} m away)", abstand=round(plan["abstand_m"])))
        if plan["versatz_m"]:
            teile.append(tr("track metres shifted by {meter} m", meter=round(plan["versatz_m"], 1)))
        marken = [point_xyz(self.document.points[i]) for i in plan["ueberschneidungen"]]
        self.map.set_overlap_marks([(x, z) for x, _, z in marken])
        if marken:
            teile.append(tr("overlaps the track at {anzahl} points (red) · “Cut overlap” or move it",
                            anzahl=len(marken)))
        teile.append(tr("Ctrl+Z: undo"))
        self.status_label.setText(" · ".join(teile))

    def track_length(self):
        """Länge der Strecke: aus der aktuellen Vorschau (berechnete Linie), sonst aus der Eingabelinie."""
        if self.preview is not None and not self.map.stale and self.preview.get("length"):
            return float(self.preview["length"]), True
        return float(input_geometry(self.document)["length"]), False

    def scale_track(self):
        from .skalieren import SkalierenDialog
        laenge, aus_vorschau = self.track_length()
        if laenge < 1:
            self.status_label.setText(tr("No track to scale."))
            return
        dialog = SkalierenDialog(laenge, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            faktor = self.document.scale_track(dialog.wert())
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.set_mode("auswahl")
        self.map.fit_track()
        self.status_label.setText(tr(("Track scaled by factor {faktor}, new length about {laenge} m{hinweis} · "
                                      "Ctrl+Z: undo."),
                                     faktor=f"{faktor:.3f}", laenge=f"{laenge * faktor:,.0f}".replace(",", "."),
                                     hinweis="" if aus_vorschau else " " + tr(("(input line, the preview shows the "
                                                                               "exact length)"))))

    def open_here(self):
        try:
            self.document.open_here()
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.set_mode("auswahl")
        self.status_label.setText(tr("Lap opened at the selection · Ctrl+V adds copied points to an open end."))

    def reverse_selection(self):
        try:
            self.document.reverse_selection()
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.set_mode("auswahl")
        self.status_label.setText(tr("Order reversed · Ctrl+Z: undo."))

    def make_corner(self):
        """Gewählte Punkte zu Eckpunkten: gerade Linien auf den Punkt zu, Bogen mit festem Radius."""
        try:
            anzahl = self.document.set_corners(self._selected_corner_radius() or self.document.ECKE_RADIUS_M)
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.status_label.setText(tr("{anzahl} points are corners now (radius in the properties) · Ctrl+Z: undo.",
                                     anzahl=anzahl))

    def _selected_corner_radius(self):
        """Radius eines schon gewählten Eckpunkts übernehmen (mehrere Ecken gleich groß machen)."""
        for i in sorted(self.document.selected_indices):
            p = self.document.points[i] if 0 <= i < len(self.document.points) else None
            if isinstance(p, dict) and p.get("ecke_radius_m"):
                return p["ecke_radius_m"]
        return None

    def make_smooth(self):
        try:
            anzahl = self.document.set_corners(None)
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.status_label.setText(tr("{anzahl} points are smooth again · Ctrl+Z: undo.", anzahl=anzahl))

    def align_to_line(self):
        try:
            anzahl = self.document.align_to_line()
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.set_mode("auswahl")
        self.status_label.setText(tr("{anzahl} points aligned, the track is straight between them · Ctrl+Z: undo.",
                                     anzahl=anzahl))

    def cut_overhang(self):
        try:
            anzahl = self.document.cut_overhang()
        except ValueError as error:
            self.status_label.setText(meldung(error))
            return
        self.set_mode("auswahl")
        self.map.set_overlap_marks([])
        self.status_label.setText(tr("{anzahl} overlapping points removed · Ctrl+Z: undo.", anzahl=anzahl))

    #: Kategorie der rechten Spalte → Abschnitt der Hilfe (F1, UX H5)
    HELP_CATEGORIES = {"boxengasse": "pit", "ideallinie": "racing", "bremsmarker": "racing", "kameras": "cameras",
                       "randstein": "kerbs", "kiesbett": "cross", "gruenstreifen": "cross", "barriere": "cross",
                       "fahrbahn": "cross", "aussehen": "look", "startaufstellung": "properties",
                       "start_ziel": "properties", "drs_zonen": "properties", "xmode_zonen": "properties",
                       "sektoren": "properties", "bruecke": "bridges", "bruecken_einzeln": "bridges"}

    def help_anchor(self):
        """Abschnitt der Hilfe zu dem, was gerade zu sehen ist: Werkzeug, Arbeitsbereich, Kategorie, unterer Reiter."""
        mode = getattr(self.map, "mode", "")
        if mode in ("nachzeichnen", "kameras", "umgebung", "streuen"):
            return {"nachzeichnen": "trace", "kameras": "cameras"}.get(mode, "env")
        seite = self.results.currentWidget() if hasattr(self, "results") else None
        fokus = QApplication.focusWidget()
        if seite is None or fokus is None or not (fokus is seite or seite.isAncestorOf(fokus)):
            seite = None                                # unterer Reiter nur, wenn dort gearbeitet wird
        for page, anchor in ((getattr(self, "height_page", None), "height"), (getattr(self, "bank_page", None), "banking"),
                             (getattr(self, "cross_page", None), "cross"), (getattr(self, "issue_panel", None), "checklist")):
            if page is not None and seite is page:
                return anchor
        # UX H6 (3.12.2026): erst wo der Fokus ist (unterer Reiter), dann Arbeitsbereich, dann Kategorie rechts
        bereich = {"3d": "3d", "umgebung": "env", "bauen": "checklist"}.get(self.arbeitsbereich)
        if bereich:
            return bereich
        kategorie = self.HELP_CATEGORIES.get(self.category.currentData() if hasattr(self, "category") else None)
        if kategorie:
            return kategorie
        return "quick"

    def show_help(self, *_args, anchor=None):
        """F1: Hilfe am Abschnitt des aktuellen Kontexts; ein offenes Hilfefenster springt nur dorthin."""
        anchor = anchor or self.help_anchor()
        dialog = getattr(self, "help_dialog", None)
        try:
            if dialog is not None and dialog.isVisible():
                dialog.jump(anchor)
                dialog.raise_()
                dialog.activateWindow()
                return dialog
        except RuntimeError:                                 # nach Neuaufbau der Oberfläche gelöscht
            pass
        self.help_dialog = HelpDialog(self, anchor, window=self)
        self.help_dialog.show()
        return self.help_dialog

    def _busy(self, running):
        self.busy_label.setVisible(running)
        self.cancel_button.setVisible(running)

    # ------------------------------------------------------------------ Umgebung (Bäume, Gebäude …)
    def _apply_env_catalog(self):
        """Katalog in Karte und Reiter eintragen (nach dem Laden und nach jedem Neuaufbau der Oberfläche)."""
        self.map.env_index = umgebung.katalog_index(self.env_catalog)
        self.env_panel.set_catalog(self.env_catalog)
        self.map.viewport().update()

    def set_env_catalog(self, katalog):
        self.env_catalog = katalog
        self._apply_env_catalog()

    def _results_tab_changed(self, *args):
        if self.bereich_stand is not None and not self._bereich_wechsel and args:
            key = next((k for k, w in self.tab_features.items() if w is self.results.currentWidget()), None)
            if key and self.bereich_stand.get("reiter") != key:
                self.bereich_stand["reiter"] = key
                self._bereich_merken()
        self._refresh_bank_panel()
        self._update_track_hover()
        if self.results.currentWidget() is self.env_panel and self.env_catalog is None and self.interactive:
            self.load_env_catalog()

    def load_env_catalog(self, neu=False):
        """Katalog im Arbeitsprozess laden (die Oberfläche bleibt frei); ``neu`` baut ihn aus dem Spielordner neu auf."""
        if self.env_job:
            return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            self.env_panel.set_catalog(None, meldung(error))
            return
        self.env_job = ProcessJob(self)
        self.env_job.done.connect(self._env_catalog_done)
        self.env_panel.status.setText(tr("Loading catalogue …") if not neu else tr(("Rebuilding the catalogue "
                                                                                       "(this takes a while) …")))
        self.env_panel.reload_button.setEnabled(False)
        self.env_job.start(worker_command(), {"task": "umgebung_katalog", "neu": neu, "toolkit": str(root),
                                              "projekt": self._model_project()})

    def _env_catalog_done(self, code, text):
        job, self.env_job = self.env_job, None
        if job:
            job.deleteLater()
        self.env_panel.reload_button.setEnabled(True)
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
            self.set_env_catalog(result)
            if self.model_select_after:
                wanted, self.model_select_after = self.model_select_after, None
                self.env_panel.category.setCurrentIndex(max(0, self.env_panel.category.findData("__projekt__")))
                self.env_panel.select_models([wanted])
        except (ValueError, TypeError) as error:
            self.env_panel.set_catalog(self.env_catalog, tr("Catalogue not available: {error}", error=str(error)[:300]))
            if self.interactive and spielordner.ist_fehlt_meldung(error) and spielordner.anbieten(self):
                self.load_env_catalog()

    def _env_model_chosen(self, modell):
        """Ein Modell im Katalog gewählt: die Karte platziert es mit dem nächsten Klick."""
        self.map.env_model = modell
        if modell:
            self.map.terrain_armed = None
            self.map.terrain_brush = None
            self.env_panel.disarm_brush()
        if modell and self.map.mode not in ("umgebung", "streuen"):
            self.set_mode("umgebung", focus=False)
        self.map.viewport().update()

    def _terrain_brush(self, werte):
        """Geländepinsel (G3) an/aus bzw. neue Werte: malt mit gedrückter Maustaste im Werkzeug „Umgebung“."""
        self.map.terrain_brush = werte
        if werte:
            self.map.env_model = None
            self.map.terrain_armed = None
            if self.map.mode != "umgebung":
                self.set_mode("umgebung", focus=False)
        self.map.viewport().update()

    def _terrain_armed(self, art):
        """Knopf „Hügel/Berg setzen“: der nächste Klick auf die Karte setzt die Form."""
        self.map.terrain_armed = art
        if art:
            self.map.env_model = None
            self.map.terrain_radius = self.env_panel.terrain_values()["radius_m"]
            if self.map.mode != "umgebung":
                self.set_mode("umgebung", focus=False)
        self.map.viewport().update()

    def _terrain_place(self, art, x, z):
        if not self.document.env_editable:
            return
        form = self.document.terrain_place(art, x, z, **self.env_panel.terrain_values())
        self.map.terrain_armed = None
        self.env_panel.disarm_terrain()
        if form:
            problem = umgebung.form_problem(art, form, self.document.project.manifest.get("versatz", [0, 0, 0]))
            self.status_label.setText(tr("{name} “{id}” placed ({hoehe} m, radius {radius} m) · Ctrl+Z undoes.",
                                         name=tr(umgebung.FORM_NAMEN[art]), id=form["id"], hoehe=zahl(form["hoehe_m"], 0),
                                         radius=zahl(form["radius_m"], 0))
                                      + (" ⚠ " + tr(problem) if problem else ""))

    def _terrain_values(self, felder):
        if self.document.terrain_selected:
            self.document.terrain_set(self.document.terrain_selected, **felder)
        if "radius_m" in felder:
            self.map.terrain_radius = float(felder["radius_m"])

    def _env_settings_changed(self):
        settings = self.env_panel.scatter_settings()
        self.map.env_form, self.map.env_radius = settings["form"], float(settings["radius"])
        self.map.viewport().update()

    def _env_preview_request(self, modell):
        """Silhouette des gewählten Modells: aus dem Zwischenspeicher oder im Arbeitsprozess erzeugen. Eigene Modelle
        (Quelle ``projekt``) bekommen ein Schrägbild aus ihrer Datei, Schlüssel mit dem Dateistand."""
        eintrag = (self.env_panel.index or {}).get(modell) or {}
        schluessel = modell + "|schraegbild"        # I8-14: neue Vorschau, alte Silhouetten nicht wiederverwenden
        if eintrag.get("quelle") == "projekt":
            datei = Path(self._model_project() or ".") / "modelle" / str(eintrag.get("datei", ""))
            try:
                schluessel = "%s|%s|%s" % (modell, datei, datei.stat().st_mtime_ns)
            except OSError:
                schluessel = "%s|%s" % (modell, datei)
        path = env_cache_folder() / (hashlib.sha1(schluessel.encode("utf-8")).hexdigest()[:20] + ".png")
        if path.is_file():
            self.env_panel.set_preview(modell, path)
            return
        self.env_preview_wanted = modell
        if self.env_preview_job:
            return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError:
            self.env_panel.set_preview(modell, None)
            return
        self.env_preview_job = ProcessJob(self)
        self.env_preview_job.done.connect(lambda code, text, modell=modell, path=path: self._env_preview_done(modell, path, code, text))
        self.env_preview_job.start(worker_command(), {"task": "umgebung_vorschau", "modell": modell, "pfad": str(path),
                                                      "groesse": 160, "toolkit": str(root),
                                                      "projekt": self._model_project()})

    # ------------------------------------------------------------------ eigene 3D-Modelle (M4)
    def _model_project(self):
        """Projektordner für eigene Modelle (``<projekt>/modelle``) oder None (Projekt ohne Ordner)."""
        folder = getattr(self.document.project, "folder", None)
        return str(folder) if folder else None

    def open_model_library(self):
        """Modellbibliothek: Modell ins Projekt übernehmen oder aus der Bibliothek löschen (20.11.2026)."""
        from . import bibliothek
        from .umgebung_ui import LibraryDialog
        dialog = LibraryDialog(bibliothek.liste(), self)
        if dialog.exec() != QDialog.Accepted or dialog.gewaehlt() is None:
            return
        eintrag = dialog.gewaehlt()
        if dialog.aktion == "loeschen":
            bibliothek.entfernen(eintrag["name"])
            self.status_label.setText(tr("usr_{name} deleted from the model library.", name=eintrag["name"]))
            return
        auftrag = bibliothek.import_auftrag(eintrag)
        self.import_own_model(auftrag["datei"], auftrag["lods"], name=auftrag["name"], optionen=auftrag["optionen"])

    def save_model_to_library(self, name):
        """Eigenes Modell des Projekts samt Einstellungen in die Bibliothek kopieren."""
        from . import bibliothek
        project = self._model_project()
        if not project:
            return
        try:
            tabelle = json.loads((Path(project) / "modelle" / "modelle.json").read_text(encoding="utf-8"))
            eintrag = next(e for e in tabelle.get("modelle", []) if e.get("name") == name)
        except (OSError, ValueError, StopIteration):
            self.status_label.setText(tr("usr_{name} could not be saved to the library.", name=name))
            return
        vorhanden = any(e["name"] == name for e in bibliothek.liste())
        if vorhanden and self.interactive and QMessageBox.question(
                self, tr("Save to library"), tr("usr_{name} is already in the library. Replace it?", name=name)
        ) != QMessageBox.Yes:
            return
        try:
            bibliothek.speichern(project, eintrag, ersetzen=vorhanden)
        except bibliothek.BibliothekFehler as error:
            self.status_label.setText(tr("usr_{name} could not be saved to the library.", name=name) + " " + str(error))
            return
        self.status_label.setText(tr("usr_{name} saved to the model library.", name=name))

    def import_own_model(self, path=None, lods=None, name=None, optionen=None):
        """Eigenes 3D-Modell ins Projekt übernehmen (Arbeitsprozess) und danach im Katalog wählen."""
        project = self._model_project()
        if not project and not self.document.project.readonly:
            # UX M8 (2.12.2026): statt „erst speichern“ und Abbruch gleich speichern anbieten und danach weitermachen
            if not self.ask_action(tr("Import model"), tr("Own models are stored in the subfolder modelle of the "
                                                          "project, so the project needs a folder first."),
                                   tr("Save project now …")):
                return
            if not self.save_project() or not self._model_project():
                return
            project = self._model_project()
        if not project or self.document.project.readonly:
            QMessageBox.information(self, tr("Import model"), tr("Save the project in a folder first: own models are "
                                                                   "stored in the subfolder modelle of the project."))
            return
        if self.model_job:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("Import model"), "",
                                                  tr("3D models (*.glb *.gltf *.obj);;glTF Binary (*.glb)"))
            if not path:
                return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            QMessageBox.warning(self, tr("Import model"), meldung(error))
            return
        self.model_job = ProcessJob(self)
        self.model_job.done.connect(lambda code, text, path=path: self._model_import_done(path, code, text))
        self.status_label.setText(tr("Importing model {datei} …", datei=Path(path).name))
        auftrag = {"task": "modell_importieren", "projekt": project, "datei": str(path),
                   "lods": [str(x) for x in (lods or [])], "toolkit": str(root)}
        if name:                       # aus der Modellbibliothek: Name und Einstellungen übernehmen, Eintrag ersetzen
            auftrag.update(name=name, optionen=optionen or {}, ersetzen=True)
        self.model_job.start(worker_command(), auftrag)

    def _model_import_done(self, path, code, text):
        job, self.model_job = self.model_job, None
        if job:
            job.deleteLater()
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
        except (ValueError, TypeError) as error:
            if self.interactive:
                QMessageBox.warning(self, tr("Import model"), tr("{datei} could not be imported:\n{error}",
                                                                 datei=Path(path).name, error=meldung(str(error))[:600]))
            self.status_label.setText(tr("Model not imported: {error}", error=meldung(str(error))[:200]))
            return
        stat = result.get("statistik") or {}
        notes = [meldung(t) for t in list(stat.get("warnungen") or []) + list(stat.get("hinweise") or [])]
        name = result.get("name", "")
        self.status_label.setText(tr("Model “{name}” imported ({anzahl} triangles) and chosen in the catalogue: click "
                                     "the map to place it.", name=name, anzahl=zahl((stat.get("dreiecke") or [0])[0], 0)))
        if notes and self.interactive:
            QMessageBox.information(self, tr("Import model"), "\n".join([name] + ["• " + n for n in notes[:8]]))
        self.model_select_after = result.get("modell")
        self.load_env_catalog()
        if not self.document.project.readonly:
            self.set_mode("umgebung", focus=False)            # Werkzeug Platzieren: der nächste Klick setzt das Modell
            self.map.show_notice(tr("“{name}” imported · click the map to place it", name=name))

    def remove_own_model(self, name):
        """Eigenes Modell samt Dateien aus dem Projekt entfernen (nach Rückfrage)."""
        project = self._model_project()
        if not project or not name or self.model_job:
            return
        if self.interactive and QMessageBox.question(
                self, tr("Remove own model"), tr("Delete usr_{name} and its files from the project folder? Placed "
                                                  "objects stay and are reported as unknown.", name=name)) != QMessageBox.Yes:
            return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            QMessageBox.warning(self, tr("Remove own model"), meldung(error))
            return
        self.model_job = ProcessJob(self)
        self.model_job.done.connect(lambda code, text, name=name: self._model_remove_done(name, code, text))
        self.model_job.start(worker_command(), {"task": "modell_entfernen", "projekt": project, "name": name,
                                                "toolkit": str(root)})

    def set_own_model_collision(self, name, an):
        """M5b: Kollisionsquader eines eigenen Modells ein-/ausschalten (``modelle.json`` → ``kollision``)."""
        project = self._model_project()
        if not project or not name or self.model_job:
            return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            QMessageBox.warning(self, tr("Collision"), meldung(error))
            return
        self.model_job = ProcessJob(self)
        self.model_job.done.connect(lambda code, text, name=name, an=an: self._model_collision_done(name, an, code, text))
        self.model_job.start(worker_command(), {"task": "modell_aendern", "projekt": project, "name": name,
                                                "optionen": {"kollision": "quader" if an else "keine"},
                                                "toolkit": str(root)})

    def set_own_model_animation(self, name, an):
        """A4: Animation eines eigenen Modells abspielen oder nicht (``modelle.json`` → ``animation``)."""
        project = self._model_project()
        if not project or not name or self.model_job:
            return
        try:
            root = toolkit_path(self.document.project.manifest.get("werkzeugkasten"))
        except ValueError as error:
            QMessageBox.warning(self, tr("Play animation"), meldung(error))
            return
        self.model_job = ProcessJob(self)
        self.model_job.done.connect(lambda code, text, name=name, an=an: self._model_animation_done(name, an, code, text))
        self.model_job.start(worker_command(), {"task": "modell_aendern", "projekt": project, "name": name,
                                                "optionen": {"animation": "an" if an else "aus"},
                                                "toolkit": str(root)})

    def _model_animation_done(self, name, an, code, text):
        job, self.model_job = self.model_job, None
        if job:
            job.deleteLater()
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
        except (ValueError, TypeError) as error:
            self.status_label.setText(tr("Animation not changed: {error}", error=meldung(str(error))[:200]))
            self.load_env_catalog()
            return
        self.status_label.setText(tr("Model usr_{name}: animation plays.", name=name) if an else
                                  tr("Model usr_{name}: animation off, rest pose.", name=name))
        self.load_env_catalog()

    def _model_collision_done(self, name, an, code, text):
        job, self.model_job = self.model_job, None
        if job:
            job.deleteLater()
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
        except (ValueError, TypeError) as error:
            self.status_label.setText(tr("Collision not changed: {error}", error=meldung(str(error))[:200]))
            self.load_env_catalog()
            return
        self.status_label.setText(tr("Model usr_{name}: collision on.", name=name) if an else
                                  tr("Model usr_{name}: collision off.", name=name))
        self.load_env_catalog()

    def _model_remove_done(self, name, code, text):
        job, self.model_job = self.model_job, None
        if job:
            job.deleteLater()
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
        except (ValueError, TypeError) as error:
            self.status_label.setText(tr("Model not removed: {error}", error=meldung(str(error))[:200]))
            return
        self.status_label.setText(tr("Model usr_{name} removed.", name=name))
        self.env_panel.disarm_models()
        self.load_env_catalog()

    def _env_preview_done(self, modell, path, code, text):
        job, self.env_preview_job = self.env_preview_job, None
        if job:
            job.deleteLater()
        ok = code == 0 and Path(path).is_file()
        self.env_panel.set_preview(modell, path if ok else None)
        wanted, self.env_preview_wanted = self.env_preview_wanted, None
        if wanted and wanted != modell and wanted == self.env_panel.armed_model():
            self._env_preview_request(wanted)

    def _env_obstacle(self):
        """Abstand zur Strecke für das Bepflanzen: Vorschaugeometrie (Mauer), sonst die Eingabegeometrie."""
        preview = self.preview if self.preview and self.preview_revision == self.document.revision else None
        try:
            if preview and preview.get("sides"):
                analysis = self.analysis if self.analysis and not self.map.analysis_stale else None
                return umgebung.Hindernis.aus_vorschau(preview, analysis)
            return umgebung.Hindernis.aus_eingabe(self.map.input) if self.map.input.get("pos") else None
        except (KeyError, ValueError, IndexError):
            return None

    def _env_place(self, x, z):
        modell = self.env_panel.armed_model() or self.map.env_model
        if not modell or not self.document.env_editable:
            return
        objekt = self.document.env_place(modell, x, z)
        self.status_label.setText(tr("{modell} placed at X {x} · Z {z} · Ctrl+Z undoes.",
                                     modell=umgebung.kurzname(modell), x=zahl(objekt["x"], 1), z=zahl(objekt["z"], 1)))

    def _env_line(self):
        """Mittellinie als ``umgebung.Linie`` (Vorschau ab Start/Ziel, sonst Eingabe) oder None."""
        punkte = self._env_centreline()
        try:
            return umgebung.Linie(punkte) if punkte else None
        except ValueError:
            return None

    def _env_plant_now(self):
        """Band entlang der Strecke oder Innenfeld bepflanzen (ohne Zeichnen, 20.11.2026)."""
        if not self.document.env_editable:
            return
        linie = self._env_line()
        if linie is None:
            self.status_label.setText(tr("No track yet: close the lap first."))
            return
        settings = self.env_panel.scatter_settings()
        try:
            if settings["form"] == "band":
                hindernis = self._env_obstacle()
                gebiet = umgebung.GebietBand(linie, settings["band_von"], settings["band_bis"], settings["band_seite"],
                                             settings["abstand_fahrbahn"],
                                             settings["abstand_fahrbahn"] + settings["band_breite"], hindernis)
            else:
                gebiet = umgebung.GebietInnen(linie)
        except umgebung.StreuFehler:
            self.status_label.setText(tr("Planting not possible: no area or no model."))
            return
        self._env_scatter(None, gebiet)

    def _env_row(self, settings):
        """Reihe entlang der Strecke (Tribünen, Zäune, Fahnen): erstes gewähltes Modell, ein Undo-Schritt."""
        if not self.document.env_editable:
            return
        modelle = self.env_panel.chosen_models()
        modell = (modelle[0] if modelle else None) or self.env_panel.armed_model()
        if not modell:
            self.status_label.setText(tr("To place a row, first choose a model in the catalogue."))
            return
        linie = self._env_line()
        if linie is None:
            self.status_label.setText(tr("No track yet: close the lap first."))
            return
        korrekturen = self.document.env.get("vorderseiten") or {}
        vorne = umgebung.vorderseite(modell, self.map.env_index, korrekturen)[0]
        gruppe = settings["gruppe"] or umgebung.neue_gruppe(self.document.env_objects, tr("Row {n}"))
        try:
            objekte, info = umgebung.reihe(
                linie, modell, settings["von_s"], settings["bis_s"], settings["schritt_m"], settings["seite"],
                settings["abstand_m"], hindernis=self._env_obstacle(), ausrichtung=settings["ausrichtung"],
                vorne_grad=vorne, gruppe=gruppe, vorhanden=self.document.env_objects,
                versatz=self.document.project.manifest.get("versatz", [0, 0, 0]))
        except umgebung.StreuFehler as error:
            self.status_label.setText(
                tr("Too many objects ({anzahl}, at most {maximum}): reduce the density or the area.", **error.werte)
                if error.code == "zu_viele" else tr("Distance between objects must be greater than 0."))
            return
        if not objekte:
            self.status_label.setText(tr("Nothing placed: the area is outside the track area (world X −920 … 1128, "
                                         "Z −1008 … 1040 m, offset included)."))
            return
        self.document.env_add(objekte, tr("Row along the track ({anzahl} objects)", anzahl=len(objekte)))
        text = tr("{anzahl} objects placed in the group “{gruppe}” · Ctrl+Z undoes.", anzahl=len(objekte), gruppe=gruppe)
        if not info["ab_mauer"]:
            text += " " + tr("(distance measured from the centreline: the preview is not up to date)")
        self.status_label.setText(text)

    def _env_scatter(self, area, gebiet=None):
        """Fläche bepflanzen: Einstellungen aus dem Reiter, Ergebnis als ein Undo-Schritt und eine Gruppe."""
        settings = self.env_panel.scatter_settings()
        modelle = self.env_panel.chosen_models()
        if not modelle:
            self.status_label.setText(tr("To plant, first choose one or more models in the catalogue."))
            return
        shift = self.document.project.manifest.get("versatz", [0, 0, 0])
        try:
            if gebiet is None:
                gebiet = (umgebung.Gebiet("pinsel", punkte=area["punkte"], radius=area["radius"])
                          if area["form"] == "pinsel" else umgebung.Gebiet("rechteck", rechteck=area["rechteck"]))
            gruppe = settings["gruppe"] or umgebung.neue_gruppe(self.document.env_objects, tr("Scatter {n}"))
            objekte, info = umgebung.streuen(
                gebiet, modelle, settings["dichte"], settings["seed"], hindernis=self._env_obstacle(),
                abstand_fahrbahn=settings["abstand_fahrbahn"], abstand_objekte=settings["abstand_objekte"],
                skala=settings["skala"], drehung_zufall=settings["drehung_zufall"], gruppe=gruppe,
                vorhanden=self.document.env_objects, versatz=shift)
        except umgebung.StreuFehler as error:
            self.status_label.setText(
                tr("Too many objects ({anzahl}, at most {maximum}): reduce the density or the area.", **error.werte)
                if error.code == "zu_viele" else tr("Planting not possible: no area or no model."))
            return
        if not objekte:
            if info["verworfen_welt"] > max(info["verworfen_strecke"], info["verworfen_abstand"]):
                self.status_label.setText(tr("Nothing placed: the area is outside the track area (world X −920 … 1128, "
                                             "Z −1008 … 1040 m, offset included)."))
            else:
                self.status_label.setText(tr(("Nothing placed: the area is on the track, too close to it, or the "
                                              "density is too low.")))
            return
        self.document.env_add(objekte, tr("Plant area ({anzahl} objects)", anzahl=len(objekte)))
        text = tr("{anzahl} objects placed in the group “{gruppe}” · Ctrl+Z undoes.", anzahl=len(objekte), gruppe=gruppe)
        if len(objekte) < info["gewuenscht"]:
            text += " " + tr("({gewuenscht} requested; the rest was too close to the track and neighbours)", gewuenscht=info["gewuenscht"])
        self.status_label.setText(text)

    def _env_properties(self, felder):
        if self.document.env_selected:
            self.document.env_set(self.document.env_selected, **felder)

    def _env_centreline(self):
        """Mittellinie [(x, z)] für „Face the track“: Vorschau, sonst Eingabegeometrie; None ohne Strecke."""
        preview = self.preview if self.preview and self.preview_revision == self.document.revision else None
        pos = (preview or {}).get("pos") or self.map.input.get("pos") or []
        punkte = [(float(p[0]), float(p[2])) for p in pos if len(p) >= 3]
        return punkte if len(punkte) >= 2 else None

    def _env_face_track(self):
        """Gewählte Objekte mit der Vorderseite zum nächsten Punkt der Mittellinie drehen (ein Undo-Schritt)."""
        document = self.document
        linie = self._env_centreline()
        if not document.env_selected or linie is None or not document.env_editable:
            return
        korrekturen = document.env.get("vorderseiten") or {}
        drehungen = {}
        for o in document.env_objects:
            if o["id"] in document.env_selected:
                ziel = umgebung.naechster_punkt(linie, o["x"], o["z"])
                if ziel is not None and math.hypot(ziel[0] - o["x"], ziel[1] - o["z"]) > 1e-6:
                    drehungen[o["id"]] = umgebung.drehung_zur_strecke(o, self.map.env_index, ziel, korrekturen)
        document.env_rotate(drehungen, tr("Face the track"))

    def _env_front_models(self):
        return {o["modell"] for o in self.document.env_objects if o["id"] in self.document.env_selected}

    def _env_front_turn(self, grad):
        """Vorderseite der gewählten Modelle im Modellraum um ``grad`` weiterdrehen (Korrektur je Modell)."""
        korrekturen = self.document.env.get("vorderseiten") or {}
        self.document.env_set_front({m: (umgebung.vorderseite(m, self.map.env_index, korrekturen)[0] + grad) % 360.0
                                     for m in self._env_front_models()})

    def _env_front_reset(self):
        self.document.env_set_front({m: None for m in self._env_front_models()})

    def _env_ground_cover(self, on):
        self.document.env_set_ground_cover(on)

    def _env_select_group(self):
        primary = self.document.env_object(self.document.env_primary) if self.document.env_primary else None
        if primary and primary.get("gruppe"):
            self.document.env_select(self.document.env_group(primary["gruppe"]), primary["id"])

    def _env_delete_group(self):
        primary = self.document.env_object(self.document.env_primary) if self.document.env_primary else None
        if primary and primary.get("gruppe"):
            self.document.env_delete(self.document.env_group(primary["gruppe"]))

    def jump_env_object(self, kennung):
        """Zu einem Umgebungsobjekt springen (Meldung angeklickt): wählen, Karte mittig, Werkzeug „Umgebung“."""
        objekt = self.document.env_object(kennung)
        if objekt is None:
            objekt = self.document.terrain_form(kennung)
            if objekt is None:
                return False
            self.document.terrain_select(kennung)
            self.map.centerOn(objekt["x"], objekt["z"])
            self.map.viewport().update()
            return True
        self.document.env_select({kennung}, kennung)
        self.map.centerOn(objekt["x"], objekt["z"])
        self.map.viewport().update()
        return True

    def _env_selection_changed(self):
        self._refresh_env_panel()

    def _refresh_env_panel(self):
        if not hasattr(self, "env_panel"):
            return
        document = self.document
        chosen = [o for o in (document.env_object(k) for k in sorted(document.env_selected)) if o]
        chosen.sort(key=lambda o: o["id"] != document.env_primary)       # das erste Objekt zeigt die Werte
        project = document.project
        self.env_panel.show_selection(chosen, self.map.env_index, anzahl=len(document.env_objects),
                                      bodenbewuchs=project.umgebung.get("bodenbewuchs") if project.umgebung is not None else False,
                                      editierbar=document.env_editable,
                                      korrekturen=document.env.get("vorderseiten") or {})
        form = document.terrain_form(document.terrain_selected) if document.terrain_selected else None
        art = umgebung.form_art(document.env, form["id"]) if form else None
        self.env_panel.show_terrain(art, form, umgebung.form_problem(art, form, project.manifest.get("versatz", [0, 0, 0]))
                                    if form else None, editierbar=document.env_editable)
        self.map.viewport().update()

    def _env_changed(self):
        """Nur die Umgebung wurde geändert: Karte, Reiter, Titel; Vorschau und Fahrlinie bleiben gültig."""
        self._refresh_env_panel()
        self._title()
        self.map.viewport().update()
        count = len(self.document.env_objects)
        self.status_label.setText(tr("Environment changed · {anzahl} objects", anzahl=zahl(count, 0)))
        self._schedule_env_check()

    # --- Prüfung (UM-01 … UM-05)
    def _schedule_env_check(self):
        if self.document.env_objects or self.document.terrain_forms or self.env_issues:
            self.env_check_timer.start()

    def _stop_env_check(self):
        job, self.env_check_job = self.env_check_job, None
        if job:
            job.done.disconnect()
            job.cancel()
            job.process.waitForFinished(500)
            job.deleteLater()

    def request_env_check(self):
        """Prüfregeln der Umgebung im Arbeitsprozess; die Meldungen erscheinen in der Prüfliste (Klick springt zum Objekt)."""
        project = self.document.project
        if not self.document.env_objects and not self.document.terrain_forms:
            if self.env_issues:
                self.env_issues = []
                self.render_issues()
            return
        if not project.closed:
            return
        self._stop_env_check()
        try:
            root = toolkit_path(project.manifest.get("werkzeugkasten"))
        except ValueError:
            return
        payload = {"task": "umgebung_pruefen", "umgebung": copy.deepcopy(project.umgebung), "raw": copy.deepcopy(project.raw),
                   "basis": str(project.basis), "shift": project.manifest.get("versatz", [0, 0, 0]), "toolkit": str(root),
                   "projekt": self._model_project()}
        revision = self.document.env_revision, self.document.revision
        self.env_check_job = ProcessJob(self)
        self.env_check_job.done.connect(lambda code, text: self._env_check_done(code, text, revision))
        self.env_check_job.start(worker_command(), payload)

    def _env_check_done(self, code, text, revision):
        job, self.env_check_job = self.env_check_job, None
        if job:
            job.deleteLater()
        if code == -2 or revision != (self.document.env_revision, self.document.revision):
            return
        try:
            result = json.loads(text)
            if code != 0 or "error" in result:
                raise ValueError(result.get("error", text))
            self.env_issues = list(result["issues"])
        except (ValueError, TypeError, KeyError) as error:
            self.env_issues = [{"id": "UMG_PRUEFUNG", "kurz": "UM", "level": "Hinweis", "schwere": "hinweis", "stufe": "eingabe",
                                "text": tr("The environment could not be checked: {error}", error=str(error)[:200])}]
        self.render_issues()

    def _env_issue_list(self, present):
        """Meldungen der Umgebung für die Prüfliste: Dateifehler, Prüfregeln UMG_*; ohne Doppelte."""
        issues = []
        error = self.document.project.umgebung_fehler
        if error:
            issues.append({"id": "UMG_DATEI", "kurz": "UM-01", "level": "Fehler", "schwere": "fehler", "stufe": "eingabe",
                           "text": tr("umgebung.json is unreadable and stays unchanged: {error}", error=error)})
        seen = {(i.get("id"), (i.get("ort") or {}).get("objekt"), i.get("text")) for i in present}
        for issue in self.env_issues:
            key = (issue.get("id"), (issue.get("ort") or {}).get("objekt"), issue.get("text"))
            if key not in seen:
                seen.add(key)
                issues.append(issue)
        return issues

    # ------------------------------------------------------------------ Sprache
    def change_language(self, code, ask=True):
        """Sprache wechseln und speichern. Wirkt sofort ohne Neustart: das Fenster baut seine Bedienelemente in der
        neuen Sprache neu auf; Projekt, Rückgängig-Verlauf, Vorschau, Fahrlinie, Kartenausschnitt und ein laufender Bau
        bleiben erhalten. ``ask`` bleibt für alte Aufrufer (es gibt nichts mehr zu fragen)."""
        if code not in SPRACHEN:
            return None
        ansicht.save_language(code)
        if code != sprache():
            self.retranslate(code)
        return self

    def retranslate(self, code):
        state = self._ui_state()
        setze_sprache(code)
        self._rebuild_ui()
        self._restore_ui_state(state)
        # UX L20: Bestätigung über der Karte; die Statuszeile behält den (übersetzten) Stand der Vorschau
        self.map.show_notice(tr("Language: {name}", name=SPRACHEN[code]), 4000)

    def _ui_state(self):
        """Was der Nutzer gerade sieht (nur Ansicht; Daten liegen im Dokument und bleiben ohnehin)."""
        self._save_layout()
        view = self.map
        return {"transform": view.transform(), "center": view.mapToScene(view.viewport().rect().center()),
                "station": view.station, "mode": view.mode, "highlight": view.highlight,
                "focus_curve": view.focus_curve, "tab": self.results.currentIndex(), "env_model": view.env_model,
                "category": self.category.currentData(), "section": self.section_choice.currentIndex(),
                "find": self.find_field.text(), "issue_filter": self.issue_filter.currentData(),
                "issue_search": self.issue_search.text(), "horizontal": self.horizontal_split.sizes(),
                "vertical": self.vertical_split.sizes(),
                "view_dialog": self.view_dialog is not None and self.view_dialog.isVisible(),
                "help": getattr(self, "help_dialog", None) is not None and self.help_dialog.isVisible(),
                "output": getattr(self, "output_file", None)}

    def _rebuild_ui(self):
        """Menüs, Werkzeugleiste, Seiten, Karte und Statuszeile neu erzeugen (Texte in der aktiven Sprache)."""
        keep = {self.preview_timer, self.analysis_timer, self.analysis_uhr, self.autosave_timer, self.env_check_timer}
        old = [child for child in self.children()
               if isinstance(child, (QAction, QActionGroup, QTimer)) and child not in keep]
        try:
            self.document.selection_changed.disconnect(self.map._selection)
        except (RuntimeError, TypeError):
            pass
        for dialog in (self.view_dialog, getattr(self, "help_dialog", None)):
            if dialog is not None:
                dialog.close()
        self.view_dialog = self.help_dialog = None
        if self.ansicht_3d is not None:                 # Texte der 3D-Ansicht: neu erzeugen
            self.ansicht_3d.setParent(None)
            self.ansicht_3d.close()
            self.ansicht_3d.deleteLater()
            self.ansicht_3d = None
        self.removeToolBar(self.toolbar)
        self.toolbar.deleteLater()
        self.removeDockWidget(self.bild_dock)
        self.bild_dock.deleteLater()
        self.setMenuBar(QMenuBar(self))                # Qt löscht die alte Leiste
        self.setStatusBar(QStatusBar(self))
        for child in old:
            if isinstance(child, QTimer):
                child.stop()
            child.deleteLater()
        self.feature_actions, self.feature_checks = {}, {}
        self._build_ui()                               # neues Zentralelement ersetzt (und löscht) das alte
        self._after_build()

    def _restore_ui_state(self, state):
        if self.preview is not None:
            fit, self.fit_after_preview = self.fit_after_preview, False
            self.install_preview(self.preview, self.preview_revision)
            self.fit_after_preview = fit
        else:
            self.render_issues()
        if self.analysis is not None and self.analysis_key != self.current_key():
            for widget in (self.map, self.speed):       # veraltete Fahrlinie bleibt sichtbar, als veraltet markiert
                widget.analysis = self.analysis
            self._update_summary()
            self._mark_analysis_stale()
        if self.analysis_job is not None:
            self._set_analysis_note(tr("Calculating racing line …"))
        self._busy(self.job is not None)
        self.cancel_action.setEnabled(self.job is not None)
        self.horizontal_split.setSizes(state["horizontal"])
        self.vertical_split.setSizes(state["vertical"])
        self.results.setCurrentIndex(state["tab"])
        index = self.category.findData(state["category"])
        if index >= 0:
            self.category.setCurrentIndex(index)
        if 0 <= state["section"] < self.section_choice.count():
            self.section_choice.setCurrentIndex(state["section"])
        self.find_field.setText(state["find"])
        index = self.issue_filter.findData(state["issue_filter"])
        if index >= 0:
            self.issue_filter.setCurrentIndex(index)
        self.issue_search.setText(state["issue_search"])
        if state.get("env_model"):
            # UX X1 (3.12.2026): das gewählte Modell meldete sich wie eine Bedienung, schaltete „Place“ ein und wechselte
            # damit in den Bereich Environment – jetzt still wiederherstellen, das Werkzeug folgt dem Stand davor
            self.env_panel.blockSignals(True)
            try:
                self.env_panel.select_models([state["env_model"]])
            finally:
                self.env_panel.blockSignals(False)
            self.map.env_model = state["env_model"]
        self.set_mode(state["mode"], focus=False)
        self.map.highlight = state["highlight"]
        self.map.focus_curve = state["focus_curve"]
        if state["station"] is not None:
            self.set_station(state["station"])
        if state["output"]:
            try:
                self.load_output(state["output"])
            except (ValueError, OSError):
                pass
            self.results.setCurrentIndex(state["tab"])

        def view(transform=state["transform"], center=state["center"]):
            self.map.setTransform(transform)
            self.map.centerOn(center)
        view()
        QTimer.singleShot(0, self.map, view)           # nach dem ersten Layout der neuen Karte noch einmal
        if state["view_dialog"]:
            self.open_view_dialog()
        if state["help"]:
            self.show_help()
        old = self.build_dialog
        if old is not None and old.isVisible() and not old.job and not old.inject_job and not old.status_job:
            fields = (old.name.text(), old.note.text(), old.code.currentData(), None,    # Name: im Projekt (UX A7)
                      old.pvs.currentData(), old.advanced_toggle.isChecked(), old.game_state, old.status_read,
                      old.target.currentData())
            old.close()
            self.open_build()                          # Baudialog in der neuen Sprache, Eingaben übernommen
            d = self.build_dialog
            d.name.setText(fields[0])
            d.note.setText(fields[1])
            d.pvs.setCurrentIndex(max(0, d.pvs.findData(fields[4])))
            d.target.setCurrentIndex(max(0, d.target.findData(fields[8])))
            d.advanced_toggle.setChecked(fields[5])
            if d.status_job is None:
                d.game_state, d.status_read = fields[6], fields[7]
                d._fill_codes()
            d.code.setCurrentIndex(max(0, d.code.findData(fields[2])))
            d._update_code_info()

    def closeEvent(self, event: QCloseEvent):
        if self.build_dialog and self.build_dialog.job:
            self.build_dialog.show()
            self.build_dialog.raise_()
            self.build_dialog.phase.setText(tr("Build running · choose Cancel first and wait for the build to end."))
            event.ignore()
            return
        if not getattr(self, "_rebuilding", False) and not self.confirm_discard():
            event.ignore()
            return
        self.preview_timer.stop()
        self.preview_pending = False
        self._stop_analysis()
        self.autosave_timer.stop()
        self.env_check_timer.stop()
        self._stop_env_check()
        for job in (self.env_job, self.env_preview_job, self.model_job):
            if job:
                job.done.disconnect()
                job.process.kill()
                job.process.waitForFinished(500)
        self.env_job = self.env_preview_job = self.model_job = None
        if not getattr(self, "_rebuilding", False):
            self.werkzeug_bild.beenden()
        if self.document.undo.isClean():
            self._drop_recovery()
        self._save_layout()
        if self.job:
            self.job.done.disconnect()
            self.job.cancel()
            self.job.process.waitForFinished(1500)
            self.job._kill_if_running()
            self.job.process.waitForFinished(1000)
        event.accept()
