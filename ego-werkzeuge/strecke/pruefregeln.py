"""Prüfregeln für neue Strecken mit stabilen Meldungs-IDs (AP24).

Die im Spiel teuer gelernten Regeln (Bremslinien in Kurven, Zeitfahrzonen relativ zur Ziellinie,
Boxen-Spline-Verlängerung, Boxengassen-Regeln R1–R5, Minimap-Rundung, ±1024 m, Streckencode …)
stehen hier **an einer Stelle**: als Konstanten, die der Bau (``spiel_welt``, ``spiel_geometrie``,
``spiel_minimap``) selbst verwendet, und als Prüffunktionen, die Meldungen liefern.

Stufen (``Regel.stufe``):

- ``eingabe``   Definition allein (Mittellinie, Ränder, Lage) – schnell, für den Editor live.
- ``generator`` zusätzlich Generatorausgabe (``strecke_logik.json``/``erzeugung.berechnen``).
- ``profil``    Bauoptionen (Streckencode, PVS-Variante …).
- ``logik``     platzierte Logik nach ``spiel_welt.logik_vorbereiten`` (``logik_platziert.json``)
                oder aus einer gebauten ERP (``logik_aus_erp``).
- ``bau``       Prüfergebnisse des Baus (ERP neu gelesen, Plätze auf dem Netz, TRN~).
- ``paket``     Paketprüfung (``paket_tool.py pruefen --tief``), Manifest, Minimap.

Einstieg: ``vorab_pruefen`` (Stufe a, ohne Bau), ``logik_pruefen`` (Stufe b), ``katalog()``.
Eine Meldung ist ein ``dict`` (JSON-fähig, Schema in ``docs/editor_schnittstelle.md``).
Abhängigkeiten: nur numpy und ``strecke``-Module; ERP-Zugriffe nur in ``logik_aus_erp``.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

SCHEMA_MELDUNG = "ego-meldung/1"
FEHLER, WARNUNG, HINWEIS = "fehler", "warnung", "hinweis"
SCHWEREN = (FEHLER, WARNUNG, HINWEIS)
STUFEN = ("eingabe", "generator", "profil", "logik", "bau", "paket")

# =============================================================================== Regelkonstanten
# Diese Werte verwendet der Bau selbst (eine Quelle für Bau und Prüfung).

#: AO-Atlas des Portimão-Trägers deckt das Terrain in X/Z ±1024 m ab (docs/formate/licht.md, platzierung.py).
AO_HALBBREITE_M = 1024.0
#: Loch des Außenterrains im Portimão-Träger (x0, z0, Kante in m): Die Strecke muss vollständig darin liegen
LOCH_AUSSENTERRAIN = (-920.13, -1008.23, 2048.0)
#: Bremslinien der Hauptroute paarweise mindestens so viele Gates auseinander (Spieltest 15.10.2026).
BREMSLINIEN_MIN_ABSTAND_GATES = 3
#: Haupt-Bremslinien im Portimão-Träger (ID-Satz der 38 ``.brakelinesettings``: 15 Haupt + 3 Box).
PORTIMAO_BREMSLINIEN_HAUPT = 15
PORTIMAO_BREMSLINIEN_IDS = frozenset((0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 135, 909, 910, 911))
#: Verlängerung der Boxen-Spline vor die Einfahrt / hinter die Ausfahrt (Absturz v8 bei der Übergabe).
BOXEN_VERLAENGERUNG_VOR_M = 300.0
BOXEN_VERLAENGERUNG_NACH_M = 200.0
#: Mindestwerte für die Prüfung: Spline reicht über Einfahrts-/Ausfahrtszone hinaus (Absturz v8: 0 m).
#: 30 Originale: Vorlauf 35…551 m (Monaco 35), Nachlauf ab 40 m (Brasilien); Bau: 300 m / 200 m.
BOXEN_VORLAUF_MIN_M = 25.0
BOXEN_NACHLAUF_MIN_M = 25.0
#: Anfang/Ende der Boxen-Spline höchstens so weit neben der Hauptlinie (Originale bis 3,4 m, Texas).
BOXEN_ENDE_ABSTAND_MAX_M = 5.0
#: Minimap-Eckpunkte auf mm (Installer „Ordered PKG roundtrip failed“, v1).
MINIMAP_NACHKOMMA = 3
#: Zonen mit Meterabständen zur Ziellinie wie in der Vorlage (Absturz v3 und bei ERS-Wechsel, v8).
ZEITFAHR_ZONEN = ("rollingstart_tt", "rollingstart_fly", "rollingstart_osq", "ai_flying_lap_trigger",
                  "tt_invalidate_lap", "safety_car_main", "safety_car_player_control_countdown",
                  # Spieltest 15.10.2026: Absturz, als die ERS-Anzeige auf „Overtake“ wechselte (Boxenausfahrt,
                  # KI-Anlauf) → ERS-Override- und X-Mode-Zonen ebenfalls wie in der Vorlage
                  "ers_override_detection_1", "ers_override_activation_1", "x_mode_1", "x_mode_2")
#: Meterabstände der Zeitfahrzonen zur Ziellinie im Portimão-Original (Start, Ende; negativ = vor der
#: Linie; 0 und 1 bleiben Fortschrittswerte). Abgeleitet mit ``zeitfahr_vorlage`` aus dem unveränderten
#: Portimão (Hauptlinie 4.649,34 m), siehe tests/pruefregeln_test.py.
PORTIMAO_ZEITFAHR_M = {
    "rollingstart_tt": (-1162.33, -767.14), "rollingstart_fly": (-2045.71, -1599.37),
    "rollingstart_osq": (-720.65, 0.0), "tt_invalidate_lap": (-813.63, 1.0), "safety_car_main": (0.0, 474.0),
    "safety_car_player_control_countdown": (-1069.35, 0.0), "ai_flying_lap_trigger": (-1129.79, -939.17),
    "x_mode_1": (-246.41, 446.34), "x_mode_2": (1148.39, 1520.33),
    "ers_override_detection_1": (-563.96, -552.34), "ers_override_activation_1": (-350.56, -336.61)}
ZEITFAHR_TOLERANZ_M = 1.0
#: ``safety_car_main`` endet bei allen 30 Spielstrecken kurz hinter der Einmündung der Boxengasse in die Strecke (Median
#: +71 m, Spanne −44 … +355 m; ``analyse/safety_car_zonen.py``), nicht in festem Abstand zur Ziellinie. Der Bau setzt das
#: Ende so weit hinter das Ende der Gasse (Issue #8, I8-5, 28.11.2026; vorher fest Portimãos 474 m)
SC_MAIN_NACH_AUSFAHRT_M = 70.0
#: BO-08: weiße Ausfahrtslinie endet mindestens so weit vor der nächsten Kurve (= querprofil.PIT_AUSFAHRT_VOR_KURVE_M)
BOX_AUSFAHRT_VOR_KURVE_M = 120.0
SC_MAIN_AUSFAHRT_SPANNE_M = (-50.0, 360.0)
#: Höchstwerte aller 28 Spielstrecken (Abfrage 16.10.2026): KI-Gates (Madrid), PVS-Gruppe-A-Zellen (Losail).
ORIGINAL_MAX_GATES = 571
#: Haupt-Bremslinien-IDs des Portimão-Trägers (.brakelinesettings: 0, 10 … 130, 135). Alle 28 Originale haben
#: mindestens so viele Haupt-Bremslinien wie Hauptkurven; der Bau legt überzählige Kurven zusammen.
TRAEGER_BREMSLINIEN = sum(1 for i in PORTIMAO_BREMSLINIEN_IDS if i < 900)
#: Geometrie-Kennwerte aller 28 Spielstrecken (24.10.2026, TrackSpace-Hauptlinie, Messung ``geometrie_kennwerte``):
#: kleinster Radius 7,5 m (Bahrain), größte Krümmungsänderung 1,05e-2 /m² (Monaco), Länge bis 7.007 m (Spa).
ORIGINAL_MIN_RADIUS_M = 7.5
ORIGINAL_MAX_DKAPPA = 1.05e-2
ORIGINAL_MAX_LAENGE_M = 7007.0
#: FIA-Kennwerte Grade 1 (Fachpresse, docs/recherche_generierung.md §4) – nur Hinweise, das Spiel verlangt sie nicht.
FIA_MIN_BREITE_M = 12.0
FIA_MIN_GRID_BREITE_M = 15.0
FIA_LAENGE_M = (3500.0, 7000.0)
FIA_MAX_GERADE_M = 2000.0
FIA_MAX_QUERNEIGUNG_GRAD = 5.7
FIA_MAX_START_STEIGUNG = 0.02
ORIGINAL_MAX_PVS_ZELLEN = 36409
#: Zwei bekannte falsche MD5 des Portimão-Mod-Trägers (Hash vom Geschwister kopiert, CLAUDE.md).
TRAEGER_MD5_ALTLAST = ("portimao_f1_previous_story.wep", "portimao_f2_26.wep")
#: Boxengassen-Regeln (AP21): Anteil der Boxen-Spline im Limiterbereich innerhalb der Haupt-TS (Originale ≤ 20,5 %).
BOX_IN_HAUPT_TS_MAX_ANTEIL = 0.25
#: Querversatzsprung der Boxen-Spline je Knoten, der auf der Hauptlinie (< 1 m) beginnt (R3: v17 0 → 5,9 m;
#: Originale dort ≤ 2,2 m).
BOX_SPRUNG_MAX_M = 3.0
BOX_SPRUNG_NAH_M = 1.0

QUELLEN = {
    "absturz": "docs/zwischenstand/absturz_analyse.md",
    "bremslinien": "docs/zwischenstand/absturz_analyse.md#ursache-gefunden-15102026-nachts-bremslinien-außerhalb-der-kurven",
    "ap21": "docs/zwischenstand/ap21.md",
    "swofty": "docs/swofty_launcher.md",
    "streckencode": "docs/streckencode.md",
    "schritt2": "docs/schritt2_ergebnisse.md",
    "platzierung": "ego-werkzeuge/strecke/platzierung.py",
    "definition": "ego-werkzeuge/strecke/definition.py",
    "mittellinie": "ego-werkzeuge/strecke/mittellinie.py",
    "ux": "docs/mapeditor/ux_konzept.md#9-validierung-und-fehlerbehandlung",
    "paket": "ego-werkzeuge/paket_tool.py",
    "recherche": "docs/recherche_generierung.md",
    "umgebung": "docs/zwischenstand/umgebung_vertrag.md",
    "modelle": "docs/eigene_modelle_m1.md",
    "fahrbahn": "ego-werkzeuge/strecke/asphalt_vorlagen.py",
}


@dataclass(frozen=True)
class Regel:
    id: str
    kurz: str          # Kürzel des UX-Regelkatalogs (docs/mapeditor/ux_konzept.md §9)
    schwere: str
    stufe: str
    titel: str
    quelle: str
    beleg: str         # was die Regel belegt (Spieltest, Originalvergleich, Formatbefund)


_R = [
    # ---------------------------------------------------------------- Eingabe / Generator
    Regel("DEF_UNGUELTIG", "IN-01", FEHLER, "eingabe", "Definition cannot be loaded",
          QUELLEN["definition"], "Ladeprüfung der Definition"),
    Regel("DEF_WARNUNG", "IN-02", WARNUNG, "eingabe", ("Note from the definition loader/centreline (e.g. closing "
                                                       "error distributed)"),
          QUELLEN["definition"], "Ladeprüfung der Definition"),
    Regel("GEO_RAND_FALTUNG", "GE-01", FEHLER, "eingabe", "Track edge folds over (radius smaller than half-width)",
          QUELLEN["mittellinie"], "Generator lehnt gefaltete Ränder ab (erzeugung.berechnen)"),
    Regel("GEO_RAENDER_SCHNITT", "GE-01", FEHLER, "eingabe", "Track edges intersect in plan view",
          QUELLEN["mittellinie"], "Generator lehnt geschnittene Ränder ab (Kreuzungen der Mittellinie: Regeln BR-*)"),
    # Brücken (B1, 4.12.2026, docs/bruecken.md): Kreuzung der Mittellinie mit Höhenabstand
    Regel("BRUECKE_ZU_NIEDRIG", "BR-01", FEHLER, "eingabe",
          "Crossing: the upper track is not high enough above the lower one for a bridge",
          "ego-werkzeuge/strecke/kreuzung.py",
          "Suzuka: Platte 1,78 m, lichte Höhe 4,41 m (ergebnisse/suzuka_bruecke.md); bruecke.dicke_m + lichte_hoehe_m"),
    Regel("BRUECKE_FLACH", "BR-02", WARNUNG, "eingabe", "Crossing at a shallow angle: very long bridge",
          "ego-werkzeuge/strecke/kreuzung.py", "Suzuka kreuzt mit 59°; unter 30° wird die Brücke mehr als doppelt so lang"),
    Regel("BRUECKE_KONFLIKT", "BR-03", FEHLER, "generator",
          "Crossing in the pit lane or the starting grid", "ego-werkzeuge/strecke/kreuzung.py",
          "Boxengasse und Startaufstellung liegen neben bzw. auf einer Ebene"),
    Regel("BRUECKE_ZEITNAHME", "BR-05", WARNUNG, "generator",
          "Sector boundary between the two passes of a crossing: lap timing jumps", "ego-werkzeuge/strecke/kreuzung.py",
          ("UDP-Messung Pentagramm 5.12.2026: auf dem später befahrenen Ast kurz die Rundendistanz des früheren; Sprung "
           "über eine Sektorgrenze zählt eine Runde oder verstellt die Rundenzeit (docs/bruecken.md §17)")),
    Regel("BRUECKE_UEBERLAPPT", "BR-04", FEHLER, "eingabe",
          "Two crossings overlap with more than two levels", "ego-werkzeuge/strecke/kreuzung.py",
          ("Ein Ast wäre an derselben Stelle Brücke und Unterführung oder drei Äste lägen übereinander; zwei Brücken "
           "nebeneinander mit gleicher Rolle sind erlaubt (Zonen werden zusammengefasst)")),
    # Warnung statt Fehler (27.10.2026, Test der maximalen Ausdehnung im Spiel). Harte Grenze bleibt das Loch des
    # Außenterrains (x -920…1128, z -1008…1040): dort brechen spiel_geometrie/gelaende den Bau ab.
    Regel("LAGE_AUSSERHALB_AO", "KO-01", WARNUNG, "eingabe", ("Track partly outside the play area (±1024 m): no baked "
                                                              "light there"),
          QUELLEN["platzierung"], "AO-Atlas des Portimão-Trägers; trägerbezogen (Baku, Monza … liegen weiter außen)"),
    Regel("LAGE_AUSSERHALB_LOCH", "KO-02", FEHLER, "generator", ("Track does not lie completely inside the hole of "
                                                                 "the outer terrain"),
          QUELLEN["schritt2"], "spiel_geometrie.geometrie_einsetzen bricht sonst ab"),
    Regel("DRS_ANZAHL", "DR-01", WARNUNG, "generator", "Fewer DRS zones than requested",
          "ego-werkzeuge/strecke/erzeugung.py", "Generatorbericht"),
    Regel("DRS_ZONE_UNGUELTIG", "DR-02", FEHLER, "eingabe",
          "Custom DRS zone unusable (too short, longer than half a lap, or detection not before activation)",
          "ego-werkzeuge/strecke/zonen.py", "Originale: Aktivierung 300–1000 m, Erkennung 50–600 m davor"),
    Regel("DRS_ZONEN_UEBERLAPPEN", "DR-03", WARNUNG, "eingabe", "Custom DRS activation zones overlap",
          "ego-werkzeuge/strecke/zonen.py", "Originale: Aktivierungszonen verschiedener IDs überlappen nie"),
    Regel("XMODE_ZONE_UNGUELTIG", "XM-01", FEHLER, "eingabe",
          "Straight Mode zone unusable (shorter than 50 m or longer than half a lap)",
          "ego-werkzeuge/strecke/zonen.py", "Originale: 180–1750 m je Zone"),
    Regel("XMODE_ZONEN_UEBERLAPPEN", "XM-02", WARNUNG, "eingabe", "Straight Mode zones overlap",
          "ego-werkzeuge/strecke/zonen.py", "Originale: Full-Zonen überlappen nie"),
    Regel("XMODE_IN_KURVE", "XM-03", WARNUNG, "eingabe",
          "Straight Mode zone reaches into a tight corner (radius < 250 m)",
          "ego-werkzeuge/strecke/zonen.py", "Straight Mode gehört auf Geraden; Originale enden vor dem Bremspunkt"),
    Regel("XMODE_EIGENE_UNGETESTET", "XM-04", HINWEIS, "eingabe",
          "Custom Straight Mode zones replace the base package zones – check them in a test drive",
          QUELLEN["absturz"], "Bisher wurden x_mode_1/2 auf Portimãos Meterabstände gesetzt (Spieltest v8)"),
    Regel("GEO_RADIUS_KLEIN", "GE-02", WARNUNG, "eingabe",
          "Corner radius smaller than on any original track (7.5 m, Bahrain)", QUELLEN["recherche"],
          "Messung aller 28 Spielstrecken 24.10.2026"),
    Regel("GEO_KRUEMMUNG_SPRUNG", "GE-03", WARNUNG, "eingabe",
          "Curvature changes more abruptly than on any original track (kink) – use approximation/clothoids",
          QUELLEN["recherche"], "Messung aller 28 Spielstrecken: max. 1,05e-2 /m² (Monaco)"),
    Regel("LAENGE_UEBER_ORIGINALEN", "GE-04", WARNUNG, "eingabe",
          "Track longer than any original track (7,007 m, Spa)", QUELLEN["schritt2"],
          "8-km-Editor-Bau stürzte beim Laden ab (16.10.2026, Ursache nicht eindeutig)"),
    Regel("GEO_HOEHE_UEBERSCHWINGT", "GE-05", HINWEIS, "eingabe",
          "Height overshoots between control points (curve through the points swings above/below them) – tick "
          "Height without overshoot", QUELLEN["mittellinie"],
          "Issue #8 (I8-7, 28.11.2026): kubischer Spline schwang zwischen gleich hohen Punkten bis 0,5 m"),
    Regel("ZONE_SC_AUSFAHRT", "ZO-05", WARNUNG, "logik",
          "Safety car zone (safety_car_main) does not end just after the pit exit (originals: −44 … +355 m)",
          "docs/issue8_arbeitspakete.md", "Messung 30 Spielstrecken 28.11.2026 (I8-5); vorher fest 474 m nach der Ziellinie"),
    Regel("FIA_KENNWERT", "FI-01", HINWEIS, "eingabe",
          "Deviation from FIA Grade 1 values (width, grid width, length, straight, banking, start gradient)",
          QUELLEN["recherche"], "Fachpresse; für das Spiel nicht nötig, nur Realismus"),
    Regel("GRID_IN_KURVE", "SA-01", WARNUNG, "eingabe",
          "Starting grid is longer than the straight: grid slots lie in a corner or on banking",
          "docs/issue5_bristol.md", "Issue #5 (Bristol, 8.11.2026): Plätze 19–24 in der 17°-Steilkurve, Start kam nie"),
    Regel("BOX_BEGRENZT", "BO-06", HINWEIS, "eingabe",
          "Pit lane shortened to stay on the straight",
          "docs/issue5_bristol.md", "Gasse endet 20 m vor Querneigung > 4°, höchstens 45 % der Runde"),
    Regel("BOX_ANZAHL_ANGEHOBEN", "BO-07", WARNUNG, "eingabe",
          "Fewer pit boxes than the base package's teams – the build places 11 boxes",
          "ego-werkzeuge/ergebnisse/ph01_pitgarage23.md",
          "PH-01 (17.11.2026): Box 12 (MyTeam) lag bei 10 Boxen hinter dem Garagengebäude im Gras"),
    Regel("EINGABE_PUNKTLUECKE", "IN-03", WARNUNG, "eingabe",
          "Large gap between two control points (the spline bridges it freely, e.g. after box deletion)",
          QUELLEN["definition"], "Editor-Bau 16.10.2026: 392 m / 693 m Lücken zwischen sonst 5 m Abstand"),
    Regel("KI_GATES_VIELE", "KI-05", WARNUNG, "generator",
          "More AI gates than any original track (max. 571, Madrid)", QUELLEN["schritt2"],
          "Abfrage aller 28 Spielstrecken 16.10.2026; Editor-Bau mit 598 Gates stürzte beim Laden ab"),
    Regel("KI_KURVEN_ZUSAMMENGELEGT", "KI-06", HINWEIS, "generator",
          "More main corners than the base package has braking lines (15) – the build merges the closest corners",
          QUELLEN["schritt2"], "Alle 28 Originale: Bremslinien ≥ Kurven; Editor-Strecke mit 16 Kurven stürzte ab, "
          "testedit5_kurven15 (zusammengelegt) läuft (25.10.2026)"),
    Regel("WULST_AUF_IDEALLINIE", "WU-01", WARNUNG, "generator",
          "Sausage kerb within reach of the racing line: cars that use the edge of the track hit it",
          "docs/wurstrandsteine.md", "Portimão setzt Wülste nur hinter Randsteine, abseits der Ideallinie (25.11.2026)"),
    Regel("KI_OHNE_BREMSZONE", "KI-08", FEHLER, "generator",
          "No braking zone on the lap: the AI drives flat out all the way round", "docs/issue5_bristol.md",
          "Issue #5 (15.11.2026): alle Bristol-Varianten mit 0–4 km/h Tempospanne hängen 15 s nach dem Rennstart "
          "(KI-Schleife F1_25.exe+0x64c070); Bristol mit Schikane (71 km/h) läuft, kurz_links 72, Speedway GP 166"),
    Regel("PVS_ZELLEN_VIELE", "PV-01", WARNUNG, "generator",
          "Long track: more visibility cells than any original track (max. 36,409, Losail)", QUELLEN["schritt2"],
          "Editor-Bau mit 59.557 Zellen stürzte beim Laden ab; v20 lief mit 37.917"),
    Regel("BOX_LINIE_KURVE", "BO-08", WARNUNG, "generator",
          "White pit entry line starts in a corner or the white pit exit line ends close before the next corner",
          "docs/pr9_vergleich.md", "PR #9 (29.11.2026): Linienlängen frei; Spieltest 3.11.2026 („Kurz Links“): KI mit "
          "Ausfahrtstempo durch T1 in den Kies, Ausfahrtsspur endet seitdem ≥ 120 m vor der Kurve"),
    Regel("BOX_FALTET", "BO-09", WARNUNG, "generator",
          "Pit lane lies further out than the corner radius on its side: the side band folds",
          "docs/boxengasse_frei.md", "I8-4 Stufe 1 (29.11.2026): die Gasse folgt den Normalen der Hauptstrecke; Grenze "
          "85 % des Radius wie bei der Barriere"),
    Regel("BOX_LIMITER_VERSCHOBEN", "BO-10", HINWEIS, "generator",
          "Pit speed limit moved: it starts after the white entry line and covers all pit boxes and garages",
          "docs/boxengasse_frei.md",
          "29.11.2026: Anker der Boxenzonen (spiel_welt._box_abbildung) und drei Kurven der Boxenroute"),
    Regel("BOX_FEHLT", "BO-00", FEHLER, "generator", "The track has no pit lane",
          "ego-werkzeuge/strecke/spiel_welt.py", "Träger verlangt Boxenlinie, Boxenzonen und Box-Bremslinien"),
    Regel("KI_KURVEN_FUER_BREMSLINIEN", "KI-04", FEHLER, "generator",
          "Too few corner gates for all main braking lines of the base package",
          QUELLEN["bremslinien"], "spiel_welt._bremslinien_in_kurven bricht sonst ab"),
    Regel("BOX_MAUER_AUF_BOXENLINIE", "BO-02", HINWEIS, "generator",
          "Wall triangles on the pit line (removed during the build)",
          QUELLEN["absturz"], "Spieltest v6: Mauer an der Boxenausfahrt; Korrektur spiel_geometrie"),
    # ---------------------------------------------------------------- Profil
    Regel("STRECKENCODE_UNZULAESSIG", "CO-01", FEHLER, "profil", "Track code not allowed",
          QUELLEN["streckencode"], "Installer-/Spielregeln (AP16)"),
    Regel("STRECKENCODE_NICHT_IN_DB", "CO-02", WARNUNG, "profil",
          "Track code not in the game database – track cannot be selected in game",
          QUELLEN["streckencode"], "Installer: „Track not found in database“"),
    Regel("STRECKENCODE_TRAEGER", "CO-03", HINWEIS, "profil",
          "Package keeps the code portimao of the base package (collides with an installed Portimão mod)",
          QUELLEN["streckencode"], "Empfohlen: sochi (Spieltest v18 ✔)"),
    Regel("PVS_PROFIL", "PL-01", WARNUNG, "profil",
          "PVS not along the track (original PVS or “everything visible”)",
          QUELLEN["schritt2"], "v20: eigene PVS-Zellen beheben unsichtbare Welt neben der Box"),
    Regel("GEOMETRIE_ABGESCHALTET", "PK-03", WARNUNG, "profil",
          "Build without new geometry or minimap – not a complete driving package", "ego-werkzeuge/neue_strecke_tool.py",
          "Diagnoseoption"),
    # ---------------------------------------------------------------- Logik
    Regel("KI_BREMSLINIE_AUSSERHALB_KURVE", "KI-01", FEHLER, "logik",
          "Main braking line is not inside a corner (corner_start … next corner_end)",
          QUELLEN["bremslinien"], "Alle 30 Originalstrecken; Absturzursache bis v16, behoben in v17"),
    Regel("KI_BREMSLINIEN_ABSTAND", "KI-02", FEHLER, "logik",
          "Main braking lines too close (same gate or < 3 gates apart)",
          QUELLEN["absturz"], "Spieltest 15.10.2026 (Doppelkurve)"),
    Regel("KI_BREMSLINIEN_ID_SATZ", "KI-02", FEHLER, "logik",
          "Braking-line IDs duplicated or not equal to the ID set of the .brakelinesettings",
          "ego-werkzeuge/strecke/spielformat.py", "Schreiber prüft gegen alle .brakelinesettings"),
    Regel("KI_VERWEIS_UNGUELTIG", "KI-05", FEHLER, "logik", "AI line refers to a gate that does not exist",
          "docs/formate/", "Formatkonsistenz"),
    Regel("KI_BOX_KURVEN_FEHLEN", "KI-03", WARNUNG, "logik", "AI pit route without corner lines (R4)",
          QUELLEN["ap21"], "30/30 Originale haben 1–5 Kurven auf der Boxenroute; v17 lief ohne"),
    Regel("KI_BOX_BREMSLINIE_AUSSERHALB_KURVE", "KI-03", WARNUNG, "logik",
          "Pit braking line not inside a corner of the pit route (R4)", QUELLEN["ap21"], "30/30 Originale"),
    Regel("KI_BOX_PAIR_ID_FEHLT", "KI-03", HINWEIS, "logik",
          "No pair_id between pit exit corner and track corner (R5)", QUELLEN["ap21"], "25/30 Originale"),
    Regel("KI_ROUTE_OHNE_RAUMWECHSEL", "KI-07", WARNUNG, "logik",
          "AI route without a change of passing space", QUELLEN["swofty"],
          "Swofty Launcher: Absturz, sobald ein KI-Auto eine solche Route fährt, oft die Boxengasse"),
    Regel("ZONE_ZEITFAHR_TRIGGER_AUSSERHALB", "ZO-01", WARNUNG, "logik",
          "ai_flying_lap_trigger does not overlap rollingstart_tt", QUELLEN["absturz"],
          "Portimão: Trigger in rollingstart_tt; Absturz v1/v2 ohne Überlappung (mit Vorlagen-Fortschritt), "
          "aber 8/30 Originale ohne Überlappung → keine Engine-Pflicht; Pflicht ist ZONE_ZEITFAHR_ABSTAND"),
    Regel("ZONE_ZEITFAHR_ABSTAND", "ZO-01", FEHLER, "logik",
          "Time trial/ERS/X-mode zone not at the template's distance from the finish line", QUELLEN["absturz"],
          "Absturz v3 (Vorlagen-Fortschritt) und beim ERS-Wechsel (v8)"),
    Regel("ZONE_BEREICH_UNGUELTIG", "ZO-03", FEHLER, "logik",
          "Zone with progress outside 0…1 or unknown spline", QUELLEN["ux"], "Formatkonsistenz"),
    Regel("ZONE_NAME_MEHRDEUTIG", "ZO-02", FEHLER, "logik", "Same zone name with different ranges",
          "ego-werkzeuge/strecke/spielformat.py", "Schreiber verlangt eindeutige Bereiche je Name"),
    Regel("ZONE_DRS_PAARE", "ZO-02", FEHLER, "logik", "DRS detection/activation without a unique ID pair",
          QUELLEN["absturz"], "AP13: DRS-IDs wie Vorlage"),
    Regel("ZONE_DRL_UEBERLAPPUNG", "ZO-04", WARNUNG, "logik", "drl zones of the main line overlap",
          QUELLEN["schritt2"], "Absturz beim Start der fliegenden Runde (15.10.2026, zusammen mit neuer aispline); "
          "29/30 Originale berühren sich höchstens (Ausnahme Singapur)"),
    Regel("TRACKSPACE_FORM", "ZO-03", FEHLER, "logik",
          "TrackSpace needs exactly one closed main line (without duplicate point) and one open pit line",
          "docs/formate/", "Formatkonsistenz"),
    Regel("TRACKSPACE_AUSSERHALB_TS", "ZO-06", FEHLER, "logik",
          "Points of the TrackSpace or AI line lie outside all TS volumes",
          "ego-werkzeuge/ergebnisse/monaco_verlauf_test.md",
          "Absturz beim Laden (F1_25.exe+0x45f661a, Monaco-Verlauf 4.12.2026): Volumenkanten schnitten enge Kurven ab"),
    Regel("BOX_SPLINE_NICHT_VERLAENGERT", "BO-01", FEHLER, "logik",
          "Pit spline does not reach far enough before the entry/after the exit, or starts/ends beside the main line",
          QUELLEN["absturz"], "Absturz bei Übergabe am Boxenende (v8: 300 m/200 m verlängert); Originale ≥ 35 m/40 m"),
    Regel("BOX_SPLINE_SPRUNG", "BO-03", WARNUNG, "logik", "Pit spline jumps sideways (not continuous, R3)",
          QUELLEN["ap21"], "30/30 Originale stetig; v17 Sprung 5,3 m"),
    Regel("BOX_TS_ABDECKUNG", "BO-04", WARNUNG, "logik", "TS pit volumes do not fully cover the pit spline (R1)",
          QUELLEN["ap21"], "30/30 Originale"),
    Regel("BOX_IN_HAUPT_TS", "BO-05", WARNUNG, "logik",
          "Pit lane (limiter area) lies inside the main TS volumes (R2)", QUELLEN["ap21"],
          "25/30 Originale 0 %, max. 20,5 %; vermutete Ursache der Limiter-Anzeige auf der Strecke"),
    Regel("LOGIK_HOEHE_KONVENTION", "PH-02", HINWEIS, "logik",
          "Logic lies on the driving physics (Portimão: +0.20 m, grid slots +0.03 m)", QUELLEN["absturz"],
          "Originalunterschied, keine bewiesene Absturzursache"),
    # ---------------------------------------------------------------- Bau / Paket
    Regel("PLATZ_NICHT_AUF_FLAECHE", "PH-01", FEHLER, "bau",
          "Car slot does not lie on a matching surface of the new mesh", "ego-werkzeuge/neue_strecke_tool.py",
          "logik_pruefen (Startplätze auf Asphalt, Boxen/Garagen in der Boxengasse)"),
    Regel("TRN_HOEHE_ABWEICHEND", "PH-03", WARNUNG, "bau",
          "Driving physics deviates > 1 m from the generator mesh on the track surface", "ego-werkzeuge/neue_strecke_tool.py",
          "trn_pruefen"),
    Regel("PHYSIK_VERBLIEBEN", "PH-04", WARNUNG, "bau", "Remaining objects of the base package with collision",
          "ego-werkzeuge/strecke/spiel_welt.py", "verbliebene_physik"),
    Regel("ERP_PARSE_FEHLER", "PK-01", FEHLER, "bau", "Changed resource cannot be read back",
          "ego-werkzeuge/neue_strecke_tool.py", "ressourcen_neu_parsen"),
    Regel("ERP_MD5_FALSCH", "PK-02", FEHLER, "bau", "Resource with wrong MD5", "ego-werkzeuge/ego/erp.py",
          "Neue Hashfehler sind nie erlaubt"),
    Regel("ERP_MD5_TRAEGER_ALTLAST", "PK-02", WARNUNG, "bau",
          "Known wrong MD5 of the unchanged Portimão base package (“checked with a deviation from the base package”)",
          "CLAUDE.md", "2 WEP-Ressourcen der Original-Mod"),
    Regel("MINIMAP_ECKEN_UNGERUNDET", "MM-01", FEHLER, "paket", "Minimap corner points not rounded to mm",
          QUELLEN["absturz"], "Installer-Fehler „Ordered PKG roundtrip failed“ (v1)"),
    Regel("ZONE_MANIFEST_ERS", "ZO-02", FEHLER, "paket", "Manifest ERS values do not match the ERS zones",
          "ego-werkzeuge/neue_strecke_tool.py", "Manifest wird aus den TM-Zonen gesetzt"),
    Regel("PAKET_PRUEFUNG", "PK-01", FEHLER, "paket", "Deep package check reports an error", QUELLEN["paket"],
          "paket_tool.py pruefen --tief"),
    # ---------------------------------------------------------------- Umgebung (AP-U1, strecke/umgebung.py)
    Regel("UMG_DATEI", "UM-01", FEHLER, "eingabe", "umgebung.json unreadable or invalid", QUELLEN["umgebung"],
          "Vertrag Abschnitt 1 (Schema 1, Pflichtfelder, Maßstab 0,2–5)"),
    Regel("UMG_MODELL_UNBEKANNT", "UM-02", FEHLER, "eingabe", "Umgebungsmodell nicht im Katalog der Spielinstallation",
          QUELLEN["umgebung"], "Katalog aus den Strecken-ERPs (umgebung.katalog); Bau kopiert nur Katalogmodelle"),
    Regel("UMG_AUSSERHALB", "UM-03", FEHLER, "eingabe",
          "Umgebungsobjekt außerhalb des Streckenbereichs (Loch des Außenterrains, Welt x −920…1128, z −1008…1040)",
          QUELLEN["umgebung"], "Außerhalb des Lochs gibt es keine eigene Fahrphysik/Grundfläche für die Höhe"),
    Regel("UMG_AUF_FAHRBAHN", "UM-04", WARNUNG, "generator",
          "Umgebungsobjekt auf Asphalt, Randstein, Linie, Kies, Boxengasse oder näher als 2 m an einer Mauer",
          QUELLEN["umgebung"], "Objekte sind reine Kulisse ohne Kollision; auf der Fahrbahn fährt man hindurch"),
    Regel("UMG_VIELE", "UM-05", HINWEIS, "eingabe", "Mehr als 3.000 Umgebungsobjekte (Leistung)", QUELLEN["umgebung"],
          "Portimão-Träger: 1.274 Bäume, 16.642 Instanzen insgesamt"),
    Regel("UMG_HUEGEL_LAGE", "UM-06", FEHLER, "eingabe", "Hill/hollow with its centre outside the track area",
          QUELLEN["umgebung"], "Hügel verformen nur die Grundfläche im Loch des Außenterrains (Spieltest T4 ✔)"),
    Regel("UMG_BERG_LAGE", "UM-07", FEHLER, "eingabe",
          "Mountain with its centre inside the track area or more than 12 km from the centre", QUELLEN["umgebung"],
          "Berge verformen nur das Außenterrain (Spieltest T5 ✔); außen ist es grob aufgelöst"),
    Regel("UMG_BERG_RAND", "UM-08", HINWEIS, "eingabe",
          "Mountain reaches the edge of the track area and is cut off there", QUELLEN["umgebung"],
          "Lochrand bleibt fest (10 m + 150 m Übergang), sonst Lücke zur Grundfläche"),
    Regel("UMG_SCHIEF", "UM-09", WARNUNG, "bau",
          "Environment object on a slope: the ground under its footprint varies by more than 1 m", QUELLEN["umgebung"],
          "Bau setzt den Grundriss auf den tiefsten Bodenpunkt (nichts schwebt), die Hangseite versinkt "
          "(docs/mapeditor/objekte_ausrichtung.md)"),
    Regel("UMG_OHNE_BODEN", "UM-10", WARNUNG, "bau", "Environment object left out: no ground under it",
          QUELLEN["umgebung"], "Höhe nur aus den sichtbaren Flächen im Streckenbereich (umgebung.bodenlage)"),
    Regel("UMG_KOLLISION_FAHRBAHN", "UM-11", WARNUNG, "generator",
          "Collision box of an own model overlaps the road or the pit lane", "docs/eigene_modelle_m5b.md",
          "M5b: Quader als SCON-Mauerflächen in der TRN~; auf Asphalt, Randstein, Linie, Boxengasse oder Startbox "
          "prallen Autos und KI dagegen (strecke/kollision.py)"),
    Regel("UMG_STRECKENOBJEKTE", "UM-12", HINWEIS, "eingabe",
          "Many models of game tracks: their textures make the track add-on bigger", QUELLEN["umgebung"],
          "A2 (8.12.2026): streckeneigene Objekte werden samt Texturen ins Paket kopiert, gemessen grob 8 MB je Modell "
          "(docs/forum_wuensche_gelaende_assets.md)"),
    # ---------------------------------------------------------------- Eigene 3D-Modelle (M3, strecke/eigene_modelle.py)
    Regel("MOD_DATEI", "MO-01", FEHLER, "eingabe", "Own model cannot be used: file missing, unreadable or too large",
          QUELLEN["modelle"], "eigene_modelle.untersuchen: unlesbar, komprimiert, ohne Dreiecke, > 250.000 Dreiecke "
          "(größtes Spielmodell 254.000), LOD-Lücke; der Bau lässt solche Modelle aus"),
    Regel("MOD_DREIECKE", "MO-02", WARNUNG, "eingabe", "Own model has many triangles (more than 50,000 in LOD 0)",
          QUELLEN["modelle"], "Bestand des Spiels (analyse/modell_formate.py): LOD 0 Median 1.100, p90 10.900, "
          "p99 41.800 Dreiecke"),
    Regel("MOD_GROESSE", "MO-03", WARNUNG, "eingabe", "Own model is implausibly small or large (check the unit)",
          QUELLEN["modelle"], "Größte Ausdehnung unter 5 cm oder über 500 m: meist cm statt m beim Export"),
    Regel("MOD_URSPRUNG", "MO-04", WARNUNG, "eingabe", "Origin of an own model lies far beside the model",
          QUELLEN["modelle"], "Drehen, Platzieren und Bodenlage beziehen sich auf den Ursprung"),
    Regel("MOD_HINWEIS", "MO-05", HINWEIS, "eingabe", "Note on an own model (adapted or left out by the conversion)",
          QUELLEN["modelle"], "Texturen umgerechnet, Träger ohne object_alpha/object_mask (Transparenz dann deckend, M5a), "
          "Normalen/UV fehlen, über dem Ursprung"),
    Regel("MOD_SPEICHER", "MO-06", WARNUNG, "eingabe", "Own models need a lot of memory (more than 256 MB)",
          QUELLEN["modelle"], "Texturen und Geometrie eigener Modelle liegen vollständig im ERP und ständig im Speicher"),
    Regel("MOD_UNBENUTZT", "MO-07", HINWEIS, "eingabe", "Own model is not placed anywhere",
          QUELLEN["modelle"], "Nur platzierte Modelle kommen ins Paket"),
    Regel("MOD_ANIM_KOLLISION", "MO-08", WARNUNG, "eingabe",
          "Own model moves, but its collision box stays at the rest pose", "docs/animationen.md",
          "A2: SCON-Quader in TRN~ sind fest; bewegte Teile (AnimModel) haben keine Kollision, der Quader liegt um "
          "die Ruhelage"),
    # ---------------------------------------------------------------- Fahrbahn / Reifenspuren (PR #7)
    Regel("FAHRBAHN_UNBEKANNT", "FB-01", FEHLER, "profil",
          "Unknown track surface or tyre-mark template", QUELLEN["fahrbahn"],
          "fahrbahn.json; Build-Dialog und --asphalt-vorlage / --skid-vorlage"),
    Regel("FAHRBAHN_SPIELORDNER", "FB-02", FEHLER, "profil",
          "Track surface/tyre marks need the F1 25 game folder", QUELLEN["fahrbahn"],
          "Texturen werden beim Bau aus den Strecken-ERPs kopiert (wie biom_wueste)"),
]
REGELN: Dict[str, Regel] = {r.id: r for r in _R}
assert len(REGELN) == len(_R), "doppelte Regel-ID"


def katalog() -> List[dict]:
    """Regelkatalog als JSON-fähige Liste (für Editor und Doku)."""
    return [dict(r.__dict__) for r in _R]


def katalog_markdown() -> str:
    z = ["| ID | UX | Schwere | Stufe | Regel | Beleg / Quelle |", "|---|---|---|---|---|---|"]
    for r in _R:
        z.append("| `%s` | %s | %s | %s | %s | %s (`%s`) |" % (r.id, r.kurz, r.schwere, r.stufe, r.titel, r.beleg,
                                                               r.quelle))
    return "\n".join(z)


# =============================================================================== Meldungen
def _r(v, n=2):
    return None if v is None else round(float(v), n)


def ort(spline=None, station_m=None, welt=None, objekt=None) -> Optional[dict]:
    o = {}
    if spline is not None:
        o["spline"] = spline
    if station_m is not None:
        o["station_m"] = _r(station_m)
    if welt is not None:
        o["welt"] = [_r(x, 3) for x in list(welt)[:3]]
    if objekt is not None:
        o["objekt"] = objekt
    return o or None


def meldung(regel_id: str, text: str, ort_=None, ist=None, soll=None, schwere=None, stufe=None) -> dict:
    r = REGELN[regel_id]
    m = {"schema": SCHEMA_MELDUNG, "id": r.id, "kurz": r.kurz, "schwere": schwere or r.schwere,
         "stufe": stufe or r.stufe, "text": text, "ort": ort_, "quelle": r.quelle}
    if ist is not None:
        m["ist"] = ist
    if soll is not None:
        m["soll"] = soll
    return m


def zusammenfassen(meldungen: Iterable[dict]) -> dict:
    zahl = {s: 0 for s in SCHWEREN}
    for m in meldungen:
        zahl[m["schwere"]] = zahl.get(m["schwere"], 0) + 1
    zahl["ok"] = zahl[FEHLER] == 0
    return zahl


def bericht(meldungen: List[dict], geprueft: Iterable[str], stufen: Iterable[str]) -> dict:
    """Prüfbericht: Meldungen + welche Regeln geprüft/nicht geprüft wurden (UX: „Nicht geprüft“)."""
    geprueft = sorted(set(geprueft))
    return {"schema": "ego-pruefbericht/1", "stufen": list(stufen), "meldungen": meldungen,
            "geprueft": geprueft, "nicht_geprueft": sorted(set(REGELN) - set(geprueft)),
            "zusammenfassung": zusammenfassen(meldungen)}


# =============================================================================== Geometriehilfen
def _polylinie(P, geschlossen):
    P = np.asarray(P, float)
    Q = np.vstack([P, P[:1]]) if geschlossen else P
    cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))])
    return Q, cum


def _projektion(Q, cum, q):
    """(Station s auf der Polylinie Q, Abstand in der Draufsicht) des Punktes q."""
    A, B = Q[:-1], Q[1:]
    ab = (B - A)[:, [0, 2]]
    aq = (np.asarray(q, float)[[0, 2]] - A[:, [0, 2]])
    t = np.clip((aq * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    d = np.linalg.norm(aq - t[:, None] * ab, axis=1)
    i = int(np.argmin(d))
    return float(cum[i] + t[i] * (cum[i + 1] - cum[i])), float(d[i])


def _punkt_bei(Q, cum, s):
    i = min(max(int(np.searchsorted(cum, s, side="right")) - 1, 0), len(cum) - 2)
    t = (s - cum[i]) / max(cum[i + 1] - cum[i], 1e-12)
    return Q[i] + t * (Q[i + 1] - Q[i])


def _im_viereck(q, poly):
    inn = False
    for i in range(4):
        x1, z1 = poly[i]
        x2, z2 = poly[(i + 1) % 4]
        if (z1 > q[1]) != (z2 > q[1]) and q[0] < x1 + (q[1] - z1) * (x2 - x1) / (z2 - z1):
            inn = not inn
    return inn


def _ueberlappen(a0, a1, b0, b1):
    """Zyklische Intervalle [a0, a1], [b0, b1] auf [0, 1) überlappen sich (mehr als ein Berührpunkt)."""
    def teile(s, e):
        s, e = s % 1.0 if s != 1.0 else 1.0, e % 1.0 if e != 1.0 else 1.0
        return [(s, e)] if s <= e else [(s, 1.0), (0.0, e)]
    return any(min(x1, y1) - max(x0, y0) > 1e-9 for x0, x1 in teile(a0, a1) for y0, y1 in teile(b0, b1))


def _in_zyklisch(x, a, b):
    """x im zyklischen Intervall [a, b] auf [0, 1)."""
    x, a, b = x % 1.0, a % 1.0, b % 1.0
    return a <= x <= b if a <= b else (x >= a or x <= b)


# =============================================================================== Logikmodell
class _Logik:
    """Leseansicht auf ``spielformate`` (aus logik_platziert.json oder ``neutral_aus_strecke``)."""

    def __init__(self, lg):
        self.lg = lg
        sp = lg["spielformate"] if "spielformate" in lg else lg
        self.sp = sp
        ts = sp["TrackSpace"]["splines"]
        self.haupt_splines = [s for s in ts if s.get("closed")]
        self.box_splines = [s for s in ts if not s.get("closed")]
        self.haupt = self.haupt_splines[0] if self.haupt_splines else None
        self.box = self.box_splines[0] if self.box_splines else None
        self.HQ, self.Hcum = _polylinie(self.haupt["position"], True) if self.haupt else (None, None)
        self.L = float(self.Hcum[-1]) if self.haupt else 0.0
        self.BQ, self.Bcum = _polylinie(self.box["position"], False) if self.box else (None, None)
        self.Lb = float(self.Bcum[-1]) if self.box else 0.0
        ai = sp.get("AISplineData", {})
        self.ai = ai
        self.gates = {int(g["id"]): g for g in ai.get("gates", [])}
        self.links = {int(l["id"]): (int(l["from_gate"]), int(l["to_gate"])) for l in ai.get("links", [])}
        self.route_haupt, self.route_box = self._routen()
        self._fort = {}

    def _routen(self):
        haupt, box = None, None
        for r in self.ai.get("routes", []):
            try:
                von, bis = int(r["from_link"]), int(r["to_link"])
                folge = [self.links[von][0]] if r.get("type") == "pit" else []
                folge += [self.links[i][1] for i in range(von, bis + 1)]
            except (KeyError, ValueError):
                continue
            if r.get("type") == "track" and haupt is None:
                haupt = folge
            elif r.get("type") == "pit" and box is None:
                box = folge
        if haupt is None:  # Fallback: Nicht-Box-Gates nach Fortschritt
            haupt = sorted((i for i, g in self.gates.items() if "pit" not in g.get("name", "")), key=self.fortschritt)
        if box is None:
            box = sorted((i for i, g in self.gates.items() if "pit" in g.get("name", "")), key=self.fortschritt)
        return haupt, box

    def ist_box_gate(self, gid):
        return "pit" in self.gates[gid].get("name", "")

    def fortschritt(self, gid):
        """Fortschritt eines Gates auf seiner Spline (Hauptlinie bzw. Boxenlinie)."""
        if gid in self._fort:
            return self._fort[gid]
        g = self.gates[gid]
        box = self.ist_box_gate(gid)
        if "progress" in g:
            f = float(g["progress"])
        elif box and self.box is not None:
            f = _projektion(self.BQ, self.Bcum, g["position"])[0] / max(self.Lb, 1e-9)
        else:
            f = _projektion(self.HQ, self.Hcum, g["position"])[0] / max(self.L, 1e-9)
        self._fort[gid] = f
        return f

    def gate_ort(self, gid, objekt):
        g = self.gates[gid]
        box = self.ist_box_gate(gid)
        spline = (self.box if box else self.haupt) or {}
        laenge = self.Lb if box else self.L
        return ort(spline.get("name"), self.fortschritt(gid) * laenge, g.get("position"), objekt)

    def zonen(self):
        return self.sp.get("TM", {}).get("markup", [])


def _linien(ai, name):
    return [dict(l, id=int(l["id"]), gate_id=int(l["gate_id"])) for l in ai.get(name, [])]


def _kurven_auf_route(route, cs, ce, zyklisch):
    """Kurven als Indexpaare (Anfang, Ende) auf ``route`` (Gate-Folge)."""
    idx = {g: i for i, g in enumerate(route)}
    n = len(route)
    starts = sorted(idx[l["gate_id"]] for l in cs if l["gate_id"] in idx)
    ends = sorted(idx[l["gate_id"]] for l in ce if l["gate_id"] in idx)
    kurven = []
    for s in starts:
        if zyklisch:
            e = next((x for x in ends if x > s), (ends[0] + n) if ends else None)
        else:
            e = next((x for x in ends if x >= s), None)
        if e is not None:
            kurven.append((s, e))
    return kurven, idx


def _in_kurve(i, kurven, n, zyklisch):
    """(in Kurve?, Abstand in Gates zum nächsten Kurvenanfang danach) für Routenindex i."""
    for s, e in kurven:
        if zyklisch:
            if (i - s) % n <= (e - s):
                return True, 0
        elif s <= i <= e:
            return True, 0
    naechst = [((s - i) % n if zyklisch else s - i) for s, _ in kurven]
    naechst = [x for x in naechst if x > 0]
    return False, (min(naechst) if naechst else None)


# =============================================================================== Stufe b: Logik
def logik_pruefen(lg, vorlage_zeitfahr_m=None, bremslinien_ids=None, manifest=None, minimap=None,
                  pruefe_box=True) -> dict:
    """Prüft platzierte Logik (``logik_platziert.json`` bzw. ``neutral_aus_strecke``).

    ``vorlage_zeitfahr_m``: Meterabstände der Zeitfahrzonen der Vorlage (Standard Portimão;
    ``zeitfahr_vorlage(strecke)`` für einen anderen Träger, ``False`` = nicht prüfen).
    ``bremslinien_ids``: erwarteter ID-Satz (Standard: nur Eindeutigkeit prüfen).
    ``manifest``/``minimap``: Paketdaten für ZONE_MANIFEST_ERS/MINIMAP_ECKEN_UNGERUNDET (optional)."""
    m: List[dict] = []
    gp = set()
    lo = _Logik(lg)
    gp |= _trackspace_form(lo, m)
    if lo.haupt is None:
        return bericht(m, gp, ["logik"])
    gp |= _lage(lo, m)
    gp |= _ts_abdeckung(lo, m)
    gp |= _ki_haupt(lo, m, bremslinien_ids)
    vorlage = PORTIMAO_ZEITFAHR_M if vorlage_zeitfahr_m is None else vorlage_zeitfahr_m
    vorlage = dict(vorlage) if vorlage else {}
    if any(z.get("quelle") == "eingabe" for z in lg.get("x_mode") or []):
        # eigene Straight-Mode-Zonen (Definition x_mode.zonen) behalten ihre Lage (strecke/zonen.py)
        vorlage = {k: v for k, v in vorlage.items() if not k.startswith("x_mode")}
    gp |= _zonen(lo, m, vorlage)
    if pruefe_box and lo.box is not None:
        gp |= _box(lo, m)
    plz = lg.get("platzierung") if isinstance(lg, dict) else None
    if plz is not None:
        gp.add("LOGIK_HOEHE_KONVENTION")
        if float(plz.get("logik_dy", 0.0)) < 0.1:
            m.append(meldung("LOGIK_HOEHE_KONVENTION",
                             "TrackSpace/AI gates/TS lie %+.2f m above the driving physics (Portimão +0.20 m); "
                             "drivable up to v20, effect of +0.20 m not tested in game." % float(plz.get("logik_dy", 0.0)),
                             ist=float(plz.get("logik_dy", 0.0)), soll=0.2))
    stufen = ["logik"]
    if manifest is not None:
        gp |= manifest_ers_pruefen(lo.zonen(), manifest, m)
        stufen.append("paket")
    if minimap is not None:
        gp |= minimap_pruefen(minimap, m)
        if "paket" not in stufen:
            stufen.append("paket")
    return bericht(m, gp, stufen)


def _trackspace_form(lo, m):
    if len(lo.haupt_splines) != 1 or len(lo.box_splines) > 1:
        m.append(meldung("TRACKSPACE_FORM", "TrackSpace has %d closed and %d open splines (expected 1 and 1)"
                         % (len(lo.haupt_splines), len(lo.box_splines))))
    if lo.haupt is not None:
        P = np.asarray(lo.haupt["position"], float)
        if len(P) < 4:
            m.append(meldung("TRACKSPACE_FORM", "Main line has only %d nodes" % len(P)))
        elif np.linalg.norm(P[0] - P[-1]) < 0.01:
            m.append(meldung("TRACKSPACE_FORM", "Closed main line repeats the first node at the end",
                             ort(lo.haupt["name"], 0.0, P[0], "Knoten %d" % (len(P) - 1))))
    return {"TRACKSPACE_FORM"}


def _ts_abdeckung(lo, m):
    """TrackSpace-Linien und KI-Tore müssen in einem TS-Volumen liegen (sonst Nullzeiger beim Laden)."""
    from .logik import im_viereck_xz, ts_viereck
    vierecke = []
    for liste in (lo.sp.get("TS") or {}).get("volume_lists", []):
        for v in liste.get("volumes", []):
            g = v.get("gates") or []
            vierecke += [ts_viereck(a, b) for a, b in zip(g[:-1], g[1:])]
    if not vierecke:
        return set()
    punkte = [("TrackSpace %s Knoten %d" % (s["name"], k), s["name"], p)
              for s in lo.haupt_splines + lo.box_splines for k, p in enumerate(s["position"])]
    punkte += [("KI-Gate %d" % i, None, g["position"]) for i, g in sorted(lo.gates.items()) if "position" in g]
    P = np.array([p for _n, _s, p in punkte], float)
    innen = np.zeros(len(P), bool)
    for q in vierecke:
        offen = ~innen
        if offen.any():        # 5 cm: Endknoten der Boxenlinie liegt genau auf einer Torlinie der Haupt-TS
            innen[offen] |= im_viereck_xz(q, P[offen], toleranz=0.05)
    aussen = [punkte[i] for i in np.flatnonzero(~innen)]
    if aussen:
        name, spline, p = aussen[0]
        m.append(meldung("TRACKSPACE_AUSSERHALB_TS",
                         "%d points of the TrackSpace or AI line lie outside all TS volumes (the game crashes while "
                         "loading); first: %s" % (len(aussen), name),
                         ort(spline or lo.haupt["name"], None, p, name), ist=len(aussen), soll=0))
    return {"TRACKSPACE_AUSSERHALB_TS"}


def _lage(lo, m):
    punkte = [("TrackSpace " + s["name"], p) for s in lo.haupt_splines + lo.box_splines for p in s["position"]]
    punkte += [("KI-Gate %d" % i, g["position"]) for i, g in lo.gates.items()]
    punkte += [(p.get("name", "Platz"), p["position"]) for p in lo.sp.get("vehicles_layer", {}).get("placements", [])
               if "position" in p]
    aussen = [(n, p) for n, p in punkte if max(abs(float(p[0])), abs(float(p[2]))) > AO_HALBBREITE_M]
    if aussen:
        n, p = max(aussen, key=lambda t: max(abs(float(t[1][0])), abs(float(t[1][2]))))
        m.append(meldung("LAGE_AUSSERHALB_AO", "%d logic points outside X/Z ±%d m; outermost: %s"
                         % (len(aussen), AO_HALBBREITE_M, n), ort(welt=p, objekt=n), ist=len(aussen), soll=0,
                         stufe="logik"))
    return {"LAGE_AUSSERHALB_AO"}


def _ki_haupt(lo, m, erwartete_ids):
    ai = lo.ai
    gp = {"KI_VERWEIS_UNGUELTIG", "KI_BREMSLINIEN_ID_SATZ", "KI_BREMSLINIE_AUSSERHALB_KURVE", "KI_BREMSLINIEN_ABSTAND"}
    bl, cs, ce = _linien(ai, "brake_lines"), _linien(ai, "corner_start_lines"), _linien(ai, "corner_end_lines")
    for name, liste in (("brake_lines", bl), ("corner_start_lines", cs), ("corner_end_lines", ce),
                        ("retire_lines", _linien(ai, "retire_lines"))):
        for l in liste:
            if l["gate_id"] not in lo.gates:
                m.append(meldung("KI_VERWEIS_UNGUELTIG", "%s id %d refers to missing gate %d"
                                 % (name, l["id"], l["gate_id"]), ort(objekt="%s %d" % (name, l["id"]))))
            if "pair_id" in l and int(l["pair_id"]) not in lo.gates:
                m.append(meldung("KI_VERWEIS_UNGUELTIG", "%s id %d: pair_id %s is not a gate"
                                 % (name, l["id"], l["pair_id"]), ort(objekt="%s %d" % (name, l["id"]))))
    for i, (a, b) in lo.links.items():
        if a not in lo.gates or b not in lo.gates:
            m.append(meldung("KI_VERWEIS_UNGUELTIG", "Link %d connects a missing gate (%d → %d)" % (i, a, b),
                             ort(objekt="link %d" % i)))
    ids = [l["id"] for l in bl]
    doppelt = sorted({i for i in ids if ids.count(i) > 1})
    if doppelt:
        m.append(meldung("KI_BREMSLINIEN_ID_SATZ", "Duplicate braking line IDs: %s" % doppelt, ist=doppelt))
    if erwartete_ids is not None and set(ids) != set(int(x) for x in erwartete_ids):
        fehlt = sorted(set(int(x) for x in erwartete_ids) - set(ids))
        zuviel = sorted(set(ids) - set(int(x) for x in erwartete_ids))
        m.append(meldung("KI_BREMSLINIEN_ID_SATZ", "Braking line IDs ≠ ID set of .brakelinesettings (missing %s, "
                                                   "surplus %s)" % (fehlt, zuviel), ist=sorted(ids), soll=sorted(int(x) for x in erwartete_ids)))
    route = [g for g in lo.route_haupt if g in lo.gates]
    n = len(route)
    if not n:
        return gp
    kurven, idx = _kurven_auf_route(route, cs, ce, True)
    haupt_bl = [l for l in bl if l["gate_id"] in idx and not lo.ist_box_gate(l["gate_id"])]
    for l in haupt_bl:
        i = idx[l["gate_id"]]
        drin, vor = _in_kurve(i, kurven, n, True)
        if not drin:
            text = ("Main braking line %d (gate %d) is outside every corner. F1 25 expects main braking lines inside "
                    "corner_start … corner_end." % (l["id"], l["gate_id"]))
            if vor is not None:
                g_k = route[(i + vor) % n]
                meter = ((lo.fortschritt(g_k) - lo.fortschritt(l["gate_id"])) % 1.0) * lo.L
                text = ("Main braking line %d (gate %d) is outside every corner, %.0f m before the next corner start "
                        "(gate %d). F1 25 expects main braking lines inside corner_start … corner_end."
                        % (l["id"], l["gate_id"], meter, g_k))
            m.append(meldung("KI_BREMSLINIE_AUSSERHALB_KURVE", text,
                             lo.gate_ort(l["gate_id"], "brake_line %d" % l["id"])))
    belegt = sorted((idx[l["gate_id"]], l["id"]) for l in haupt_bl)
    for k, (i, bid) in enumerate(belegt):
        j, bid2 = belegt[(k + 1) % len(belegt)]
        if len(belegt) < 2:
            break
        d = (j - i) % n
        if d < BREMSLINIEN_MIN_ABSTAND_GATES:
            m.append(meldung("KI_BREMSLINIEN_ABSTAND", "Braking lines %d and %d are only %d gates apart (at least %d)"
                             % (bid, bid2, d, BREMSLINIEN_MIN_ABSTAND_GATES),
                             lo.gate_ort(route[j], "brake_line %d" % bid2), ist=d, soll=BREMSLINIEN_MIN_ABSTAND_GATES))
    return gp


def _zone_meter(b, L):
    if b in (0.0, 1.0):
        return b
    return -(1.0 - b) * L if b > 0.5 else b * L


def zeitfahr_vorlage(strecke_oder_lg) -> dict:
    """Meterabstände der ``ZEITFAHR_ZONEN`` zur Ziellinie aus einer Vorlage (Strecke aus ``streckenlogik.lade``
    oder Logik-dict); Werte wie ``spiel_welt._vorlagenabstaende`` sie überträgt."""
    if hasattr(strecke_oder_lg, "zonen") and hasattr(strecke_oder_lg, "hauptlinie"):
        L, hl = strecke_oder_lg.hauptlinie.laenge, strecke_oder_lg.hauptlinie.name
        zonen = [(z.name, z.spline, z.start, z.ende) for z in strecke_oder_lg.zonen]
    else:
        lo = _Logik(strecke_oder_lg)
        L, hl = lo.L, lo.haupt["name"]
        zonen = [(z["Name"], z["SplineName"], float(z["Start"]), float(z["End"])) for z in lo.zonen()]
    out = {}
    for name, spline, s, e in zonen:
        if name in ZEITFAHR_ZONEN and spline == hl and name not in out:
            out[name] = (round(_zone_meter(float(s), L), 2), round(_zone_meter(float(e), L), 2))
    return out


def _zonen(lo, m, vorlage_m):
    gp = {"ZONE_BEREICH_UNGUELTIG", "ZONE_NAME_MEHRDEUTIG", "ZONE_DRS_PAARE", "ZONE_DRL_UEBERLAPPUNG",
          "ZONE_ZEITFAHR_TRIGGER_AUSSERHALB"}
    zonen = lo.zonen()
    splines = {s["name"]: s for s in lo.haupt_splines + lo.box_splines}
    hl = lo.haupt["name"]
    bereiche = {}
    for z in zonen:
        s, e = float(z["Start"]), float(z["End"])
        sp = z.get("SplineName")
        laenge = lo.L if sp == hl else lo.Lb
        if sp not in splines or not (math.isfinite(s) and math.isfinite(e) and 0 <= s <= 1 and 0 <= e <= 1):
            m.append(meldung("ZONE_BEREICH_UNGUELTIG", "Zone %s (%s): spline %s, range %.4f…%.4f"
                             % (z["Name"], z["Type"], sp, s, e), ort(sp, None, None, "Zone " + z["Name"])))
            continue
        key = (sp, round(s, 9), round(e, 9))
        if bereiche.setdefault(z["Name"], key) != key:
            m.append(meldung("ZONE_NAME_MEHRDEUTIG", "Zone name %s with different ranges" % z["Name"],
                             ort(sp, s * laenge, None, "Zone " + z["Name"])))
    # DRS
    det = [z for z in zonen if z["Type"] == "drs_det"]
    act = [z for z in zonen if z["Type"] == "drs_act"]
    di = [str(z.get("Properties", {}).get("ID")) for z in det]
    ai_ = [str(z.get("Properties", {}).get("ID")) for z in act]
    # Originale: je Erkennung genau eine ID, aber teils mehrere Aktivierungszonen je ID (Ungarn, Mexiko …)
    if len(set(di)) != len(di) or any(i not in ai_ for i in di):
        m.append(meldung("ZONE_DRS_PAARE", "DRS IDs detection %s / activation %s: detection ID duplicated or without "
                                           "activation" % (di, ai_), ist={"erkennung": di, "aktivierung": ai_}))
    # drl (Hauptlinie)
    drl = sorted(((float(z["Start"]), float(z["End"]), z["Name"]) for z in zonen
                  if z["Type"] == "drl" and z["SplineName"] == hl), key=lambda t: t[0])
    for k in range(len(drl)):
        for j in range(k + 1, len(drl)):
            a, b = drl[k], drl[j]
            if _ueberlappen(a[0], a[1], b[0], b[1]):  # Berühren (Ende = Anfang) ist erlaubt (Originale)
                m.append(meldung("ZONE_DRL_UEBERLAPPUNG", "drl zones %s and %s overlap" % (a[2], b[2]),
                                 ort(hl, b[0] * lo.L, None, "Zone " + b[2])))
    # Zeitfahren
    nach_name = {z["Name"]: z for z in zonen if z["SplineName"] == hl}
    tt, trig = nach_name.get("rollingstart_tt"), nach_name.get("ai_flying_lap_trigger")
    if tt is not None and trig is not None:
        a, b = float(tt["Start"]), float(tt["End"])
        # Originale: Trigger überlappt rollingstart_tt (Mexiko beginnt 0,001 davor, viele enden dahinter);
        # Absturz v1/v2: Trigger (Vorlage, −1130…−939 m) und Generatorzone (−300…−20 m) ohne Überlappung.
        if not _ueberlappen(float(trig["Start"]), float(trig["End"]), a, b):
            m.append(meldung("ZONE_ZEITFAHR_TRIGGER_AUSSERHALB",
                             "ai_flying_lap_trigger (%.4f…%.4f) does not overlap rollingstart_tt (%.4f…%.4f)"
                             % (float(trig["Start"]), float(trig["End"]), a, b),
                             ort(hl, float(trig["Start"]) * lo.L, _punkt_bei(lo.HQ, lo.Hcum, float(trig["Start"]) * lo.L),
                                 "Zone ai_flying_lap_trigger")))
    _bx = (lo.lg.get("boxengasse") or {}) if isinstance(lo.lg, dict) else {}
    aus = _bx.get("pit_exit_boundary_end_main_progress", _bx.get("ausfahrt_main_progress"))
    sc = nach_name.get("safety_car_main")
    if aus is not None and sc is not None and lo.L > 0:
        gp.add("ZONE_SC_AUSFAHRT")
        vorlage_m = {k: v for k, v in (vorlage_m or {}).items() if k != "safety_car_main"}
        abstand = ((float(sc["End"]) - float(aus)) * lo.L + lo.L / 2) % lo.L - lo.L / 2
        lo_m, hi_m = SC_MAIN_AUSFAHRT_SPANNE_M
        if not lo_m <= abstand <= hi_m:
            m.append(meldung("ZONE_SC_AUSFAHRT", "safety_car_main ends %.0f m after the pit exit (originals %.0f … %.0f m)"
                             % (abstand, lo_m, hi_m), ort(hl, float(sc["End"]) * lo.L, None, "Zone safety_car_main"),
                             ist=_r(abstand), soll="%.0f … %.0f m" % (lo_m, hi_m)))
    if vorlage_m:
        gp.add("ZONE_ZEITFAHR_ABSTAND")
        for name, (vs, ve) in vorlage_m.items():
            z = nach_name.get(name)
            if z is None:
                continue
            for feld, soll in (("Start", vs), ("End", ve)):
                ist_b = float(z[feld])
                if soll in (0.0, 1.0):
                    ok = ist_b == soll or (soll == 0.0 and ist_b == 1.0) or (soll == 1.0 and ist_b == 0.0)
                    ist_m = ist_b
                else:
                    ist_m = _zone_meter(ist_b, lo.L)
                    if ist_b in (0.0, 1.0):
                        ok = False
                    else:
                        ok = abs(ist_m - soll) <= ZEITFAHR_TOLERANZ_M or \
                            abs(abs(ist_m - soll) - lo.L) <= ZEITFAHR_TOLERANZ_M
                if not ok:
                    m.append(meldung("ZONE_ZEITFAHR_ABSTAND",
                                     "Zone %s.%s: %.1f m to the finish line, template %.1f m" % (name, feld, ist_m, soll),
                                     ort(hl, ist_b * lo.L, _punkt_bei(lo.HQ, lo.Hcum, ist_b * lo.L), "Zone " + name),
                                     ist=_r(ist_m), soll=soll))
    return gp


#: ``ai_track_config.space_lines`` aller Strecken laut Swofty Launcher (activation/ailine.rs), eigene Umsetzung
RAUM_ABSOLUT_M, RAUM_MITTE_ANTEIL, RAUM_SEITE_ANTEIL = 2.2, 0.35, 0.15
RAUM_ENG_LINKS, RAUM_ENG_RECHTS, RAUM_BEIDE, RAUM_GEMISCHT = "eng_links", "eng_rechts", "beide", "gemischt"


def raumklasse(links, rechts):
    """Überholraum eines Tors aus den Abständen seiner weißen Linien."""
    l, r = abs(links), abs(rechts)
    summe = l + r
    if not summe:
        return RAUM_GEMISCHT
    al, ar = l / summe, r / summe
    if (l <= RAUM_ABSOLUT_M < r) or al < RAUM_SEITE_ANTEIL:
        return RAUM_ENG_LINKS
    if (r <= RAUM_ABSOLUT_M < l) or ar < RAUM_SEITE_ANTEIL:
        return RAUM_ENG_RECHTS
    return RAUM_GEMISCHT if min(al, ar) < RAUM_MITTE_ANTEIL else RAUM_BEIDE


def raum_wechselt(klassen):
    """Mindestens ein Wechsel; gemischte Tore zählen nur als Anfang einer Route."""
    return len({k for k in klassen if k != RAUM_GEMISCHT} | set(klassen[:1])) > 1


def _raumklassen(lo, route):
    klassen = []
    for g in route:
        weg = {w.get("type"): float(w.get("length", 0)) for w in lo.gates[g].get("waypoints", [])}
        links = weg.get("left_white_line", weg.get("left_track_limit"))
        rechts = weg.get("right_white_line", weg.get("right_track_limit"))
        if links is None or rechts is None:
            return None
        klassen.append(raumklasse(links, rechts))
    return klassen


def _raumwechsel(lo, m):
    for name, route in (("track", lo.route_haupt), ("pit", lo.route_box)):
        klassen = _raumklassen(lo, [g for g in route if g in lo.gates])
        if klassen and not raum_wechselt(klassen):
            m.append(meldung("KI_ROUTE_OHNE_RAUMWECHSEL",
                             "AI route %s: the passing space does not change at any of its %d gates. The game crashes "
                             "as soon as an AI car drives it (Swofty Launcher fixes this when it builds)" % (name, len(klassen)),
                             ort(lo.box["name"] if name == "pit" and lo.box else None, None, None, "route " + name),
                             ist=0, soll="≥ 1"))


def _box(lo, m):
    gp = {"BOX_SPLINE_NICHT_VERLAENGERT", "BOX_SPLINE_SPRUNG", "BOX_TS_ABDECKUNG", "BOX_IN_HAUPT_TS",
          "KI_BOX_KURVEN_FEHLEN", "KI_BOX_BREMSLINIE_AUSSERHALB_KURVE", "KI_BOX_PAIR_ID_FEHLT", "KI_ROUTE_OHNE_RAUMWECHSEL"}
    _raumwechsel(lo, m)
    pit = lo.box
    pn = pit["name"]
    P = np.asarray(pit["position"], float)
    # BO-01: Anfang/Ende auf der Hauptlinie, Vorlauf/Nachlauf um die Boxenzonen
    for k, wo in ((0, "Anfang"), (len(P) - 1, "Ende")):
        _, d = _projektion(lo.HQ, lo.Hcum, P[k])
        if d > BOXEN_ENDE_ABSTAND_MAX_M:
            m.append(meldung("BOX_SPLINE_NICHT_VERLAENGERT", "Pit spline %s lies %.1f m beside the main line" % (wo, d),
                             ort(pn, lo.Bcum[k], P[k], "Knoten %d" % k), ist=_r(d),
                             soll="≤ %.0f m" % BOXEN_ENDE_ABSTAND_MAX_M))
    zonen = [z for z in lo.zonen() if z["SplineName"] == pn]
    ein = [float(z["Start"]) for z in zonen if z["Type"] == "pit_lane_entry_zone"]
    aus = [float(z["End"]) for z in zonen if z["Type"] == "pitlane_exit_zone"]
    if ein and min(ein) * lo.Lb < BOXEN_VORLAUF_MIN_M:
        m.append(meldung("BOX_SPLINE_NICHT_VERLAENGERT", "Pit spline starts only %.0f m before the entry zone (at "
                                                         "least %.0f m; build %.0f m)" % (min(ein) * lo.Lb, BOXEN_VORLAUF_MIN_M, BOXEN_VERLAENGERUNG_VOR_M),
                         ort(pn, 0.0, P[0], "pit_lane_entry_zone"), ist=_r(min(ein) * lo.Lb), soll=BOXEN_VORLAUF_MIN_M))
    if aus and (1 - max(aus)) * lo.Lb < BOXEN_NACHLAUF_MIN_M:
        m.append(meldung("BOX_SPLINE_NICHT_VERLAENGERT", "Pit spline ends only %.0f m after the exit zone (at least "
                                                         "%.0f m; build %.0f m)" % ((1 - max(aus)) * lo.Lb, BOXEN_NACHLAUF_MIN_M, BOXEN_VERLAENGERUNG_NACH_M),
                         ort(pn, lo.Lb, P[-1], "pitlane_exit_zone"), ist=_r((1 - max(aus)) * lo.Lb), soll=BOXEN_NACHLAUF_MIN_M))
    # R3: Querversatz zur Hauptlinie springt
    quer = np.array([_projektion(lo.HQ, lo.Hcum, p)[1] for p in P])
    dq = np.abs(np.diff(quer))
    ds = np.diff(lo.Bcum)
    spr = np.where((dq > BOX_SPRUNG_MAX_M) & (np.minimum(quer[:-1], quer[1:]) < BOX_SPRUNG_NAH_M))[0]
    if len(spr):
        k = int(spr[np.argmax(dq[spr])])
        m.append(meldung("BOX_SPLINE_SPRUNG", "Pit spline jumps sideways from the main line at %d point(s), up to %.1f "
                                              "m over %.1f m" % (len(spr), dq[k], ds[k]), ort(pn, lo.Bcum[k + 1], P[k + 1], "Knoten %d" % (k + 1)),
                         ist=_r(dq[k]), soll="stetig (≤ %.0f m je Knoten)" % BOX_SPRUNG_MAX_M))
    # R1/R2: TS
    listen = lo.sp.get("TS", {}).get("volume_lists", [])
    box_vl = next((v for v in listen if v.get("type") == "pit"), None)
    haupt_vl = next((v for v in listen if v.get("type") == "main"), None)
    if box_vl and box_vl["volumes"]:
        def mitte(t):
            return (np.asarray(t["point2"], float) + np.asarray(t["point3"], float)) / 2
        s0 = _projektion(lo.BQ, lo.Bcum, mitte(box_vl["volumes"][0]["gates"][0]))[0]
        s1 = _projektion(lo.BQ, lo.Bcum, mitte(box_vl["volumes"][-1]["gates"][-1]))[0]
        if s0 > 5.0 or lo.Lb - s1 > 5.0:
            m.append(meldung("BOX_TS_ABDECKUNG", "TS pit volumes only cover %.0f…%.0f m of the %.0f m long pit spline"
                             % (s0, s1, lo.Lb), ort(pn, s0 if s0 > 5.0 else s1, None, "TS " + box_vl.get("name", "pit")),
                             ist=[_r(s0, 1), _r(s1, 1)], soll=[0, _r(lo.Lb, 1)]))
    lim = next((z for z in zonen if z["Type"] == "pit_lim_on"), None)
    if haupt_vl and lim is not None:
        polys = [np.array([np.asarray(a[k], float)[[0, 2]] for a, k in
                           ((v["gates"][0], "point1"), (v["gates"][0], "point4"), (v["gates"][1], "point4"),
                            (v["gates"][1], "point1"))]) for v in haupt_vl["volumes"]]
        mitten = np.array([p.mean(0) for p in polys])
        f = lo.Bcum / max(lo.Lb, 1e-9)
        sel = np.where((f >= float(lim["Start"])) & (f <= float(lim["End"])))[0]
        drin = 0
        for k in sel:
            q = P[k][[0, 2]]
            nah = np.where(np.linalg.norm(mitten - q, axis=1) < 150)[0]
            drin += any(_im_viereck(q, polys[j]) for j in nah)
        if len(sel) and drin / len(sel) > BOX_IN_HAUPT_TS_MAX_ANTEIL:
            m.append(meldung("BOX_IN_HAUPT_TS", "%.0f %% of the pit spline in the limiter area lies in main TS volumes "
                                                "(originals mostly 0 %%, at most 20.5 %%)" % (100 * drin / len(sel)),
                             ort(pn, lo.Bcum[sel[0]], P[sel[0]], "pit_lim_on"), ist=_r(drin / len(sel), 3),
                             soll="≤ %.2f" % BOX_IN_HAUPT_TS_MAX_ANTEIL))
    # R4/R5: KI-Boxenroute
    ai = lo.ai
    route = [g for g in lo.route_box if g in lo.gates]
    cs, ce, bl = _linien(ai, "corner_start_lines"), _linien(ai, "corner_end_lines"), _linien(ai, "brake_lines")
    box_gates = {g for g in route if lo.ist_box_gate(g)}
    cs_b = [l for l in cs if l["gate_id"] in box_gates]
    kurven, idx = _kurven_auf_route(route, cs_b, [l for l in ce if l["gate_id"] in box_gates], False)
    if not kurven:
        m.append(meldung("KI_BOX_KURVEN_FEHLEN", "AI pit route has no corner lines (originals: 1–5 corners)",
                         ort(pn, None, None, "route pit"), ist=0, soll="1–5"))
    for l in bl:
        if l["gate_id"] in box_gates:
            drin, _ = _in_kurve(idx[l["gate_id"]], kurven, len(route), False) if l["gate_id"] in idx else (False, None)
            if not drin:
                m.append(meldung("KI_BOX_BREMSLINIE_AUSSERHALB_KURVE",
                                 "Pit braking line %d (gate %d) is not in any corner of the pit route" % (l["id"], l["gate_id"]),
                                 lo.gate_ort(l["gate_id"], "brake_line %d" % l["id"])))
    if not any("pair_id" in l for l in cs_b):
        m.append(meldung("KI_BOX_PAIR_ID_FEHLT", "No corner of the pit route has a pair_id to a track corner (25 of 30 "
                                                 "originals have one)", ort(pn, None, None, "corner_start_lines")))
    return gp


# =============================================================================== Paket
def minimap_pruefen(minimap: dict, m: list) -> set:
    for gruppe in ("textures", "textures_om_xm"):
        ecken = (minimap.get(gruppe) or {}).get("corners") or {}
        for name, wert in ecken.items():
            for v in wert:
                if round(float(v), MINIMAP_NACHKOMMA) != float(v):
                    m.append(meldung("MINIMAP_ECKEN_UNGERUNDET", "Minimap %s.%s = %r not rounded to mm"
                                     % (gruppe, name, wert), ort(objekt="ui/minimap.json %s.%s" % (gruppe, name)),
                                     ist=wert))
                    break
    return {"MINIMAP_ECKEN_UNGERUNDET"}


def manifest_ers_pruefen(zonen, manifest, m) -> set:
    ers = (manifest or {}).get("ers", {})
    tm = {z["Type"]: z for z in zonen}
    for feld, typ in (("OverrideDetectionLapProgress", "ers_over_det"), ("OverrideActivationLapProgress", "ers_over_act")):
        if feld in ers and typ in tm:
            soll = round(float(tm[typ]["Start"]), 4)
            if abs(float(ers[feld]) - soll) > 1e-4:
                m.append(meldung("ZONE_MANIFEST_ERS", "manifest.ers.%s = %s, zone %s starts at %s"
                                 % (feld, ers[feld], typ, soll), ort(objekt="manifest.json ers." + feld),
                                 ist=ers[feld], soll=soll))
    return {"ZONE_MANIFEST_ERS"}


#: Paketprüfungen, die bei einer Spielstrecke als Träger (``traegerprofil``) entfallen: die Texturen bleiben im
#: Spielordner, das Paket hat weder ``mipmaps/`` noch ``copy_directories``
SPIELTRAEGER_OHNE_MIPS = ("Manifest-Pflichtfelder", "mipmaps vorhanden")


def paket_pruefung_bewerten(pruefung: Sequence, m: list, spieltraeger: bool = False) -> set:
    """Zeilen (name, ok, text) aus ``paket_tool.py pruefen --tief`` → Meldungen; bekannte Träger-MD5 als Warnung.
    ``spieltraeger``: fehlende Mip-Dateien und ``copy_directories`` sind dann richtig (``SPIELTRAEGER_OHNE_MIPS``)."""
    for name, ok, text in pruefung:
        if ok:
            continue
        if spieltraeger and name.startswith(SPIELTRAEGER_OHNE_MIPS) and (
                "mipmaps" in name or "copy_directories" in text and "[" in text and text.count("'") == 2):
            continue
        if "MD5" in name:
            falsch = [t.strip() for t in text.split(":", 1)[-1].split(";") if t.strip()]
            fremd = [f for f in falsch if not f.endswith(TRAEGER_MD5_ALTLAST)]
            if falsch and not fremd:
                m.append(meldung("ERP_MD5_TRAEGER_ALTLAST", "Package: %d known wrong MD5 of the Portimão base package" % len(falsch),
                                 ort(objekt="; ".join(falsch)), stufe="paket"))
                continue
        m.append(meldung("PAKET_PRUEFUNG", "Package check “%s”: %s" % (name, text[:300]), ort(objekt=name)))
    return {"PAKET_PRUEFUNG", "ERP_MD5_TRAEGER_ALTLAST"}


def bau_pruefungen_bewerten(pr: dict, m: list) -> set:
    """Ergebnisse von ``neue_strecke_tool.cmd_bauen`` (bericht['pruefungen']) → Meldungen."""
    gp = set()
    for variante in ("haupt", "original_pvs"):
        p = pr.get(variante)
        if not p:
            continue
        gp |= {"ERP_MD5_FALSCH", "ERP_MD5_TRAEGER_ALTLAST", "ERP_PARSE_FEHLER"}
        alt = [k for k in p.get("md5_falsch", []) if k.endswith(TRAEGER_MD5_ALTLAST)]
        neu = [k for k in p.get("md5_falsch", []) if k not in alt]
        for k in neu:
            m.append(meldung("ERP_MD5_FALSCH", "ERP %s: wrong MD5 %s" % (variante, k), ort(objekt=k)))
        if alt:
            m.append(meldung("ERP_MD5_TRAEGER_ALTLAST", "ERP %s: %d known wrong MD5 of the base package" % (variante, len(alt)),
                             ort(objekt="; ".join(alt))))
        for f in p.get("parse_fehler", [])[:50]:
            m.append(meldung("ERP_PARSE_FEHLER", "ERP %s: %s" % (variante, f), ort(objekt=f.split(" ", 1)[0])))
    lg = pr.get("logik")
    if lg:
        gp.add("PLATZ_NICHT_AUF_FLAECHE")
        for p in lg.get("plaetze", []):
            if not p.get("ok"):
                m.append(meldung("PLATZ_NICHT_AUF_FLAECHE", "%s (%s) lies on %s, %.2f m from the centreline"
                                 % (p["name"].split("$")[-1], p["layer"], p.get("flaeche"), p["abstand_mittellinie_m"]),
                                 ort(None, None, p["position"], p["name"]), ist=p.get("flaeche")))
    t = pr.get("trn")
    if t and "auf_fahrbahn_hoehe_abweichend_gt_1m" in t:
        gp.add("TRN_HOEHE_ABWEICHEND")
        if t["auf_fahrbahn_hoehe_abweichend_gt_1m"]:
            m.append(meldung("TRN_HOEHE_ABWEICHEND", ("%d driving physics triangles on the road are > 1 m away from "
                                                      "the mesh")
                             % t["auf_fahrbahn_hoehe_abweichend_gt_1m"], ist=t["auf_fahrbahn_hoehe_abweichend_gt_1m"],
                             soll=0))
    return gp


# =============================================================================== Profil
def fahrbahn_pruefen(asphalt_vorlage=None, skid_vorlage=None, m=None) -> set:
    """Unbekannte Fahrbahn-/Skid-Vorlage oder fehlender Spielordner (vor dem Generator)."""
    from . import asphalt_vorlagen, umgebung
    m = m if m is not None else []
    gp = {"FAHRBAHN_UNBEKANNT", "FAHRBAHN_SPIELORDNER"}
    braucht_spiel = False
    for text, wert, katalog in (
            ("Unknown track surface %r", asphalt_vorlage, asphalt_vorlagen.asphalt_katalog),
            ("Unknown tyre marks %r", skid_vorlage, asphalt_vorlagen.skid_katalog)):
        if not wert or wert == "traeger":       # Träger: nichts zu kopieren, Katalog nicht nötig
            continue
        try:
            _key, ein = asphalt_vorlagen._aufloesen(katalog(), wert)
        except (asphalt_vorlagen.VorlagenFehler, OSError, ValueError):
            m.append(meldung("FAHRBAHN_UNBEKANNT", text % wert, ist=wert))
            continue
        if not ein.get("traeger"):
            braucht_spiel = True
    if braucht_spiel and umgebung.spielordner_finden() is None:
        m.append(meldung(
            "FAHRBAHN_SPIELORDNER",
            "Track surface/tyre marks need the F1 25 game folder (Tools → Set F1 25 game folder)",
            soll="F1 25 game folder"))
    return gp


def profil_pruefen(streckencode=None, pvs_variante=None, nur_original_pvs=False, ohne_geometrie=False,
                   ohne_minimap=False, asphalt_vorlage=None, skid_vorlage=None, m=None, ziel="ego") -> set:
    from . import streckencode as sc
    m = m if m is not None else []
    gp = set()
    if streckencode is not None:
        gp |= {"STRECKENCODE_UNZULAESSIG", "STRECKENCODE_NICHT_IN_DB", "STRECKENCODE_TRAEGER"}
        if streckencode == sc.STANDARD_ALT:
            m.append(meldung("STRECKENCODE_TRAEGER", "Code %s is kept; an installed Portimão mod will be replaced. "
                                                     "Recommended: --streckencode sochi" % streckencode, ist=streckencode, soll="sochi"))
        else:
            ok, hinweis = sc.code_bewerten(streckencode, ziel)
            if not ok:
                m.append(meldung("STRECKENCODE_UNZULAESSIG", "Track code %s: %s" % (streckencode, hinweis),
                                 ist=streckencode))
            elif hinweis.startswith("WARNUNG"):
                m.append(meldung("STRECKENCODE_NICHT_IN_DB", "Track code %s: %s" % (streckencode, hinweis),
                                 ist=streckencode))
    if pvs_variante is not None:
        gp.add("PVS_PROFIL")
        if nur_original_pvs or pvs_variante != "strecke":
            m.append(meldung("PVS_PROFIL", "PVS variant %s: new objects in the old Portimão area may be invisible or "
                                           "flicker; recommended --pvs-variante strecke (v20)"
                             % ("Original" if nur_original_pvs else pvs_variante), ist=pvs_variante, soll="strecke"))
    gp.add("GEOMETRIE_ABGESCHALTET")
    if ohne_geometrie or ohne_minimap:
        m.append(meldung("GEOMETRIE_ABGESCHALTET", "Build %s: diagnostics only, not a complete driving package"
                         % " und ".join(t for t, an in (("ohne Geometrie", ohne_geometrie),
                                                       ("ohne Minimap", ohne_minimap)) if an)))
    gp |= fahrbahn_pruefen(asphalt_vorlage, skid_vorlage, m)
    return gp


# =============================================================================== Mauer auf Boxenlinie
#: Mauern, deren tiefster Punkt mehr als so viel über der Boxen-Spline liegt, stehen nicht auf der Gasse (Brückenkörper
#: und Mauern einer oberen Fahrbahn über der Boxeneinfahrt, Pentagramm 5.12.2026: sonst fehlte ein Stück Brücke)
MAUER_UEBER_BOXE_M = 3.0


def mauer_auf_boxenlogik(vertices, dreiecke, oberflaeche, namen, logik, boxengasse):
    pit = next((s for s in logik["spielformate"]["TrackSpace"]["splines"] if not s["closed"]), None)
    if pit is None:
        return np.zeros(0, dtype=np.int64)
    box = logik.get("boxengasse") or {}
    mitte = np.asarray(box.get("mitte_position") or pit["position"], dtype=np.float64)
    linie = np.asarray(box.get("position") or pit["position"], dtype=np.float64)
    breite = float(boxengasse.get("breite", 12.0) or 12.0)
    return mauer_auf_boxenlinie(vertices, dreiecke, oberflaeche, namen, mitte[:, [0, 2]], breite,
                               linie[:, [0, 2]], pit_hoehe=mitte[:, 1])


def mauer_auf_boxenlinie(vertices, dreiecke, oberflaeche, namen, pit_xz, breite, fahrlinie_xz=None,
                         pit_hoehe=None) -> np.ndarray:
    """Indizes der Mauerdreiecke, deren Mittelpunkt (Draufsicht) näher als ``breite/2 − 0,5 m`` an der
    Boxen-Spline liegt (Spieltest v6) oder deren Projektion die tatsächliche Fahrlinie schneidet.
    ``spiel_geometrie`` entfernt genau diese Dreiecke. Mit ``pit_hoehe`` (Höhe je Punkt von ``pit_xz``) bleiben
    Mauern, deren tiefster Punkt mehr als ``MAUER_UEBER_BOXE_M`` über der nächsten Boxenhöhe liegt (Brücken)."""
    if "mauer" not in namen:
        return np.zeros(0, np.int64)
    P = np.asarray(pit_xz, np.float64)
    grenze = breite / 2 - 0.5
    km = namen.index("mauer")
    idx = np.where(oberflaeche == km)[0]
    if pit_hoehe is not None and len(idx):
        ph = np.asarray(pit_hoehe, np.float64)
        dreieck = np.asarray(vertices, np.float64)[dreiecke[idx]]
        mitte_xz = dreieck[:, :, [0, 2]].mean(1)
        naechst = np.empty(len(idx), np.int64)
        for s in range(0, len(idx), 4096):
            d = ((mitte_xz[s:s + 4096, None, :] - P[None, :, :]) ** 2).sum(2)
            naechst[s:s + 4096] = d.argmin(1)
        idx = idx[dreieck[:, :, 1].min(1) <= ph[naechst] + MAUER_UEBER_BOXE_M]
    flaechen = vertices[dreiecke[idx]][:, :, [0, 2]]
    mitte = flaechen.mean(1)
    a, ab = P[:-1], P[1:] - P[:-1]
    laenge2 = np.maximum((ab * ab).sum(1), 1e-12)
    weg = np.zeros(len(idx), dtype=bool)
    for k, q in enumerate(mitte):
        t = np.clip(((q - a) * ab).sum(1) / laenge2, 0, 1)
        if np.min(np.linalg.norm(a + ab * t[:, None] - q, axis=1)) < grenze:
            weg[k] = True
    if fahrlinie_xz is not None:
        linie = np.asarray(fahrlinie_xz, np.float64)
        start, ende = linie[:-1], linie[1:]
        lo, hi = np.minimum(start, ende), np.maximum(start, ende)

        def kreuz(u, v):
            return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]

        for k in np.flatnonzero(~weg):
            dreieck = flaechen[k]
            nah = np.all(hi >= dreieck.min(0), axis=1) & np.all(lo <= dreieck.max(0), axis=1)
            if not nah.any():
                continue
            s, e = start[nah, None, :], ende[nah, None, :]
            p, q = dreieck, np.roll(dreieck, -1, axis=0)
            rand = q - p
            links_s, links_e = kreuz(rand, s - p), kreuz(rand, e - p)
            kreuzt = (
                (links_s * links_e <= 0)
                & (kreuz(e - s, p - s) * kreuz(e - s, q - s) <= 0)
                & np.all(np.maximum(s, e) >= np.minimum(p, q), axis=2)
                & np.all(np.minimum(s, e) <= np.maximum(p, q), axis=2)
            )
            # Vertikale Wände können in der Draufsicht zu einer Linie entarten.
            innen = abs(kreuz(rand[0], rand[1])) > 1e-12 and (
                np.all(links_s >= 0, axis=1).any() or np.all(links_s <= 0, axis=1).any()
            )
            weg[k] = kreuzt.any() or innen
    return idx[weg]


# =============================================================================== Brücken
def _bruecken_pruefen(kreuzungen, ml, m, welt_bei):
    """Regeln BR-01, BR-02, BR-04 an den Kreuzungen der Mittellinie (``kreuzung.kreuzungen``)."""
    from . import kreuzung
    for k in kreuzungen:
        o = ort("mittellinie", k["s_unten"], welt_bei(k["s_unten"]))
        if not k["ok"]:
            m.append(meldung("BRUECKE_ZU_NIEDRIG", "Crossing at %.0f m / %.0f m: the upper track is only %.1f m above "
                             "the lower one, a bridge needs %.1f m" % (k["s_unten"], k["s_oben"], k["hoehenabstand_m"],
                                                                       k["noetig_m"]),
                             o, ist=_r(k["hoehenabstand_m"]), soll=">= %.1f m" % k["noetig_m"]))
        if k["winkel_grad"] < kreuzung.WINKEL_WARNUNG_GRAD:
            m.append(meldung("BRUECKE_FLACH", "Crossing at %.0f m meets at %.0f° (bridge %.0f m long)"
                             % (k["s_unten"], k["winkel_grad"], (k["zone_oben"][1] - k["zone_oben"][0])
                                if k["zone_oben"] else 0.0),
                             o, ist=_r(k["winkel_grad"]), soll=">= %.0f°" % kreuzung.WINKEL_WARNUNG_GRAD))
    for u in kreuzung.zonen_konflikte(kreuzungen, ml.laenge):
        a, b = kreuzungen[u["i"]], kreuzungen[u["j"]]
        text = ("Crossings at %.0f m and %.0f m: three parts of the track would lie on top of each other"
                if u["art"] == "drei" else
                "Crossings at %.0f m and %.0f m: one part of the track would pass over one and under the other at "
                "the same place")
        m.append(meldung("BRUECKE_UEBERLAPPT", text % (a["s_unten"], b["s_unten"]),
                         ort("mittellinie", a["s_unten"], welt_bei(a["s_unten"]))))


def _bruecken_konflikte(logik, v, m):
    """Regel BR-03 aus ``logik['kreuzungen'][].konflikte`` (``kreuzung.konflikte_setzen``), BR-05 aus der Lage der
    Grenze Sektor 1/2 (``logik['sektoren']``) zu den Durchfahrten (``kreuzung.sektor1_verletzt``)."""
    from . import kreuzung
    namen = {"boxengasse": "pit lane", "startaufstellung": "starting grid"}
    kr = logik.get("kreuzungen") or []
    for k in kr:
        for kf in k.get("konflikte") or []:
            pos = np.asarray(k["position"], float) + v
            m.append(meldung("BRUECKE_KONFLIKT", "Crossing at %.0f m lies in the %s" % (k["s_unten"], namen.get(kf, kf)),
                             ort("mittellinie", k["s_unten"], pos)))
    sek = logik.get("sektoren") or []
    if kr and len(sek) == 3:
        for nr in (0, 1):
            grenze = float(sek[nr]["s_ende_m"])
            for k in kreuzung.sektorgrenze_verletzt(kr, grenze):
                frueh, spaet = sorted((k["s_oben"], k["s_unten"]))
                m.append(meldung("BRUECKE_ZEITNAHME",
                                 "Sector %d ends at %.0f m, between the passes at %.0f m and %.0f m of a crossing: the "
                                 "game counts a lap or restarts the lap time there. Put the sector boundary before "
                                 "%.0f m or after %.0f m" % (nr + 1, grenze, frueh, spaet,
                                                             frueh - kreuzung.ZEITNAHME_RAND_M,
                                                             spaet + kreuzung.ZEITNAHME_RAND_M),
                                 ort("mittellinie", spaet, np.asarray(k["position"], float) + v),
                                 ist=_r(grenze), soll="< %.0f or > %.0f m" % (frueh - kreuzung.ZEITNAHME_RAND_M,
                                                                              spaet + kreuzung.ZEITNAHME_RAND_M)))


# =============================================================================== Stufe a: ohne Bau
def vorab_pruefen(definition, basisordner=".", versatz=None, generator=None, mit_generator=False,
                  bauoptionen=None, umgebung=None, umgebung_katalog=None, modelle_projekt=None) -> dict:
    """Schnelle Prüfung ohne Bau.

    ``definition``: Pfad, dict (Rohdefinition wie im Editor) oder ``Streckendefinition``.
    ``versatz``: Generator → Spielwelt (Standard ``platzierung.VERSATZ``).
    ``generator``: Ergebnis von ``erzeugung.berechnen`` oder Ordner mit ``strecke_logik.json``/``strecke.npz``;
    ``mit_generator=True`` berechnet ihn (≈ 2–5 s). ``bauoptionen``: dict für ``profil_pruefen``.
    ``umgebung``: Pfad oder dict einer ``umgebung.json`` (Regeln UMG_*, ``strecke/umgebung.py``); ``UMG_AUF_FAHRBAHN``
    genau mit Generatorausgabe, sonst Näherung über die Mittellinie. ``umgebung_katalog``: Ergebnis von
    ``umgebung.katalog()`` (ohne Angabe der zwischengespeicherte Katalog; ohne Spielordner bleibt UMG_MODELL_UNBEKANNT
    ungeprüft). ``modelle_projekt``: Projektordner für die Regeln MOD_* der eigenen 3D-Modelle (ohne Angabe der
    Ordner einer als Pfad übergebenen ``umgebung.json``)."""
    from . import definition as dfn, mittellinie, platzierung
    m: List[dict] = []
    gp = {"DEF_UNGUELTIG", "DEF_WARNUNG"}
    stufen = ["eingabe"]
    v = np.asarray(platzierung.VERSATZ if versatz is None else versatz, float)
    try:
        if isinstance(definition, dfn.Streckendefinition):
            d = definition
        elif isinstance(definition, dict):
            d = dfn.aus_dict(definition, basisordner=basisordner)
        else:
            d = dfn.laden(definition)
        ml = mittellinie.Mittellinie(d)
    except (ValueError, KeyError, TypeError, OSError) as e:
        m.append(meldung("DEF_UNGUELTIG", str(e)))
        return bericht(m, gp, stufen)
    for w in dict.fromkeys(str(x) for x in list(d.warnungen) + list(ml.warnungen)):  # ohne Doppelte
        # verteilter Schließfehler: gleicht der Generator selbst aus → nur Hinweis (UX M6, 2.12.2026)
        m.append(meldung("DEF_WARNUNG", str(w), schwere=HINWEIS if w.startswith("Closing error") else None))
    st = ml.ref
    hl = "mittellinie"
    pr = mittellinie.raender_pruefen(ml)
    gp |= {"GEO_RAND_FALTUNG", "GEO_RAENDER_SCHNITT", "LAGE_AUSSERHALB_AO", "BRUECKE_ZU_NIEDRIG", "BRUECKE_FLACH",
           "BRUECKE_UEBERLAPPT"}

    def welt_bei(s):
        i = int(np.argmin(np.abs(st.s - s)))
        return st.pos[i] + v
    for s in pr["faltung_s"]:
        m.append(meldung("GEO_RAND_FALTUNG", "Track edge folds over at %.0f m (radius smaller than half width)" % s,
                         ort(hl, s, welt_bei(s))))
    from . import kreuzung
    kreuzungen = kreuzung.kreuzungen(ml, d.param) if pr["schnitte"] else []
    schnitte_rest = kreuzung.schnitte_ohne_kreuzung(pr, kreuzungen, ml.laenge)
    _bruecken_pruefen(kreuzungen, ml, m, welt_bei)
    generator_ok = (not pr["faltung_s"] and not schnitte_rest and all(k["ok"] for k in kreuzungen)
                    and not kreuzung.zonen_konflikte(kreuzungen, ml.laenge))
    for sch in schnitte_rest[:20]:
        m.append(meldung("GEO_RAENDER_SCHNITT", "Edge %s at %.0f m intersects edge %s at %.0f m"
                         % (sch["linie_a"], sch["s_a"], sch["linie_b"], sch["s_b"]), ort(hl, sch["s_a"], welt_bei(sch["s_a"]))))
    # Lage: Ränder inkl. Versatz (Netz mit Auslauf folgt mit Generator)
    rand = np.vstack([st.punkt(st.wl), st.punkt(-st.wr)]) + v
    aussen = np.where(np.max(np.abs(rand[:, [0, 2]]), axis=1) > AO_HALBBREITE_M)[0]
    if len(aussen):
        i = int(aussen[np.argmax(np.max(np.abs(rand[aussen][:, [0, 2]]), axis=1))])
        s = float(st.s[i % len(st.s)])
        m.append(meldung("LAGE_AUSSERHALB_AO", "Track edge outside X/Z ±%d m at %d stations (including offset %s)"
                         % (AO_HALBBREITE_M, len(aussen), [float(x) for x in v]), ort(hl, s, rand[i]),
                         ist=_r(float(np.max(np.abs(rand[:, [0, 2]])))), soll=AO_HALBBREITE_M, stufe="eingabe"))
    gp |= _zonen_eingabe_pruefen(ml, d.param, m, welt_bei)
    gp |= _geometrie_pruefen(ml, d.param, m, welt_bei)
    gp.add("EINGABE_PUNKTLUECKE")
    if len(d.punkte) >= 8 and not d.dicht:
        P = np.asarray(d.punkte, float)[:, [0, 2]]
        abst = np.linalg.norm(np.roll(P, -1, axis=0) - P, axis=1)
        med = float(np.median(abst))
        for i in np.flatnonzero((abst > max(100.0, 10 * med)))[:10]:
            m.append(meldung("EINGABE_PUNKTLUECKE", "Gap of %.0f m between points %d and %d (otherwise ~%.0f m)"
                             % (abst[i], i + 1, (i + 1) % len(P) + 1, med),
                             ort(None, None, np.r_[P[i, 0], 0.0, P[i, 1]] + v, "Punkt %d" % (i + 1)),
                             ist=_r(float(abst[i])), soll="< %.0f m" % max(100.0, 10 * med)))
    if bauoptionen is not None:
        stufen.append("profil")
        gp |= profil_pruefen(m=m, **bauoptionen)
    erg = generator
    if erg is None and mit_generator and generator_ok:
        from . import erzeugung
        try:
            erg = erzeugung.berechnen(d)
        except ValueError as e:
            m.append(meldung("DEF_UNGUELTIG", "Generator: %s" % e))
            return bericht(m, gp, stufen)
    if erg is not None:
        stufen.append("generator")
        gp |= _generator_pruefen(erg, d, v, m)
        if any(x["id"] == "LAGE_AUSSERHALB_LOCH" and x.get("versatz_vorschlag") for x in m):
            # gleiche Ursache, ein Handgriff behebt beide: KO-01 erst wieder nach dem Zentrieren melden (UX M7)
            m[:] = [x for x in m if x["id"] != "LAGE_AUSSERHALB_AO"]
    if umgebung is not None:
        from . import umgebung as umg
        mu, gu = umg.pruefen_mit_geprueft(umgebung, erg if erg is not None else d, v, umgebung_katalog,
                                          projekt=modelle_projekt)
        m += mu
        gp |= gu
    if modelle_projekt is None and isinstance(umgebung, (str, os.PathLike)):
        modelle_projekt = os.path.dirname(os.path.abspath(umgebung))
    if modelle_projekt is not None:
        gp |= modelle_pruefen(modelle_projekt, m, umgebung)
    return bericht(m, gp, stufen)


#: Schwellen der Regeln MOD_* (M3); Fehlergrenze der Dreiecke steht in ego/modell_import.py (DREIECKE_FEHLER)
MOD_SPEICHER_MB = 256.0


def _modell_ort(name):
    return ort(None, None, None, "usr_" + name)


def modelle_pruefen(projekt, m, umgebung=None) -> set:
    """Regeln MOD_* für die eigenen Modelle eines Projekts (``<projekt>/modelle/modelle.json``,
    ``strecke/eigene_modelle.py``). Ohne Tabelle geprüft und ohne Meldung. ``umgebung``: Pfad oder dict der
    ``umgebung.json`` für MOD_UNBENUTZT (ohne Angabe ``<projekt>/umgebung.json``, falls vorhanden)."""
    from . import eigene_modelle as em
    gp = {"MOD_DATEI", "MOD_DREIECKE", "MOD_GROESSE", "MOD_URSPRUNG", "MOD_HINWEIS", "MOD_SPEICHER", "MOD_UNBENUTZT",
          "MOD_ANIM_KOLLISION"}
    if not os.path.exists(em.tabelle_pfad(projekt)):
        return gp
    try:
        daten = em.aktualisieren(projekt)
    except (em.ModellFehler, OSError) as e:
        m.append(meldung("MOD_DATEI", str(e)))
        return gp
    speicher = 0
    for e in daten["modelle"]:
        s = e.get("statistik") or {}
        name, o = e["name"], _modell_ort(e["name"])
        for text in s.get("fehler") or []:
            m.append(meldung("MOD_DATEI", "Model usr_%s: %s" % (name, text), o))
        if s.get("fehler"):
            continue
        n0 = int(s["dreiecke"][0])
        if n0 > 50000:
            m.append(meldung("MOD_DREIECKE", "Model usr_%s has %d triangles in LOD 0 (99 %% of the game's models have "
                                             "fewer than 42,000)" % (name, n0), o, ist=n0, soll="<= 50000"))
        for text in s.get("warnungen") or []:
            regel = "MOD_GROESSE" if "check the unit" in text else "MOD_URSPRUNG" if text.startswith("Origin") else "MOD_HINWEIS"
            m.append(meldung(regel, "Model usr_%s: %s" % (name, text), o))
        for text in s.get("hinweise") or []:
            if "triangles in LOD 0" not in text:
                m.append(meldung("MOD_HINWEIS", "Model usr_%s: %s" % (name, text), o))
        if s.get("animation") and e.get("animation", "an") == "an" and e.get("kollision") == "quader":
            m.append(meldung("MOD_ANIM_KOLLISION", "Model usr_%s moves, but its collision box stays at the rest pose"
                             % name, o))
        speicher += int(s.get("textur_bytes", 0)) + int(s.get("geometrie_bytes", 0))
    if speicher > MOD_SPEICHER_MB * 1e6:
        m.append(meldung("MOD_SPEICHER", "Own models need %.0f MB (textures and geometry stay in memory)"
                         % (speicher / 1e6), ist=_r(speicher / 1e6, 1), soll="<= %.0f MB" % MOD_SPEICHER_MB))
    roh = umgebung
    if roh is None and os.path.exists(os.path.join(projekt, "umgebung.json")):
        roh = os.path.join(projekt, "umgebung.json")
    if isinstance(roh, (str, os.PathLike)):
        try:
            with open(roh, encoding="utf-8-sig") as f:
                roh = json.load(f)
        except (OSError, ValueError):
            roh = None
    if isinstance(roh, dict):
        benutzt = {str(o.get("modell", "")).rsplit("/", 1)[-1] for o in roh.get("objekte", []) if isinstance(o, dict)}
        for e in daten["modelle"]:
            if "usr_" + e["name"] not in benutzt and not (e.get("statistik") or {}).get("fehler"):
                m.append(meldung("MOD_UNBENUTZT", "Model usr_%s is not placed anywhere" % e["name"], _modell_ort(e["name"])))
    return gp


def geometrie_kennwerte(pos_xz, sigma_m=6.0, ds=1.0):
    """Kleinster Radius und größte Krümmungsänderung einer geschlossenen Linie (wie bei der Messung der
    Originale): gleichmäßig abtasten, Gauß-Glättung σ (Messrauschen der Knoten), Krümmung, nochmals 3 m glätten.
    Rückgabe (r_min, dkappa_max, s_rmin, s_dkappa) mit s in Metern ab Anfang der Linie."""
    from .mittellinie import PeriodischerSpline, periodisch_gauss
    P = np.asarray(pos_xz, float)
    sp = PeriodischerSpline(np.column_stack([P[:, 0], np.zeros(len(P)), P[:, 1]]))
    s = np.arange(0, sp.laenge, ds)
    Q = sp.auswerten(sp.param_aus_s(s))[:, [0, 2]]
    Q = periodisch_gauss(Q, sigma_m / ds)
    d1 = (np.roll(Q, -1, 0) - np.roll(Q, 1, 0)) / (2 * ds)
    d2 = (np.roll(Q, -1, 0) - 2 * Q + np.roll(Q, 1, 0)) / ds ** 2
    k = (d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / np.maximum(np.linalg.norm(d1, axis=1) ** 3, 1e-9)
    kg = periodisch_gauss(k, 3.0 / ds)
    dk = np.abs(np.roll(kg, -1) - np.roll(kg, 1)) / (2 * ds)
    i, j = int(np.argmax(np.abs(k))), int(np.argmax(dk))
    return 1.0 / max(abs(k[i]), 1e-9), float(dk[j]), float(s[i]), float(s[j])


#: Startplätze nur auf gerader, nicht überhöhter Fahrbahn (Issue #5)
GRID_MAX_QUERNEIGUNG_GRAD = 2.0
GRID_MIN_RADIUS_M = 200.0


#: Überschwingen der Höhe über die Nachbarpunkte hinaus, ab dem GE-05 hinweist (sichtbar im Profil, spürbar als Kuppe)
HOEHE_UEBERSCHWINGER_M = 0.2


def _geometrie_pruefen(ml, param, m, welt_bei):
    """Radius/Krümmungsänderung gegen die Originale, Länge, FIA-Kennwerte (Hinweise)."""
    from .mittellinie import laeufe
    gp = {"GEO_RADIUS_KLEIN", "GEO_KRUEMMUNG_SPRUNG", "LAENGE_UEBER_ORIGINALEN", "FIA_KENNWERT", "GEO_HOEHE_UEBERSCHWINGT"}
    hl = "mittellinie"
    st = ml.ref
    L = float(ml.laenge)
    ueber, s_u = getattr(ml, "hoehe_ueberschwinger", (0.0, 0.0))
    mp = param.get("mittellinie", {}) or {}
    if ueber > HOEHE_UEBERSCHWINGER_M and not mp.get("hoehe_monoton") and mp.get("art") == "kontrollpunkte":
        m.append(meldung("GEO_HOEHE_UEBERSCHWINGT", "Height swings %.2f m beyond the neighbouring control points at "
                                                    "%.0f m: tick Height without overshoot (mittellinie.hoehe_monoton)"
                         % (ueber, s_u), ort(hl, s_u, welt_bei(s_u)), ist=_r(ueber),
                         soll="<= %.1f m" % HOEHE_UEBERSCHWINGER_M))
    pos = st.pos[:: max(1, int(round(2.0 / ml.ds)))]
    r_min, dk_max, s_r, s_k = geometrie_kennwerte(pos[:, [0, 2]])
    if r_min < ORIGINAL_MIN_RADIUS_M:
        m.append(meldung("GEO_RADIUS_KLEIN", "Smallest radius %.1f m at %.0f m (originals ≥ %.1f m)"
                         % (r_min, s_r, ORIGINAL_MIN_RADIUS_M), ort(hl, s_r, welt_bei(s_r)),
                         ist=_r(r_min), soll=">= %.1f m" % ORIGINAL_MIN_RADIUS_M))
    if dk_max > ORIGINAL_MAX_DKAPPA:
        m.append(meldung("GEO_KRUEMMUNG_SPRUNG", "Curvature change %.1e /m² at %.0f m (originals ≤ %.1e): use "
                                                 "mittellinie.approximation_m (e.g. 6–8) or clothoid transitions"
                         % (dk_max, s_k, ORIGINAL_MAX_DKAPPA), ort(hl, s_k, welt_bei(s_k)),
                         ist=float("%.3g" % dk_max), soll="<= %.2g" % ORIGINAL_MAX_DKAPPA))
    if L > ORIGINAL_MAX_LAENGE_M:
        m.append(meldung("LAENGE_UEBER_ORIGINALEN", "Track length %.0f m (longest original track %.0f m)"
                         % (L, ORIGINAL_MAX_LAENGE_M), ist=_r(L), soll="<= %.0f m" % ORIGINAL_MAX_LAENGE_M))
    # FIA-Kennwerte (Hinweise)
    breite = st.wl + st.wr
    i = int(np.argmin(breite))
    if breite[i] < FIA_MIN_BREITE_M - 1e-6:
        s = float(st.s[i])
        m.append(meldung("FIA_KENNWERT", "Track width %.1f m at %.0f m (FIA ≥ %.0f m)" % (breite[i], s, FIA_MIN_BREITE_M),
                         ort(hl, s, welt_bei(s)), ist=_r(float(breite[i])), soll=FIA_MIN_BREITE_M))
    pg = param.get("startaufstellung", {}) or {}
    grid_m = float(pg.get("abstand_pole_m", 6.0)) + (int(pg.get("anzahl", 22)) - 1) * float(pg.get("abstand_m", 8.0))
    maske = (st.s >= L - grid_m) | (st.s <= 100.0)
    if maske.any() and float(breite[maske].min()) < FIA_MIN_GRID_BREITE_M - 1e-6:
        m.append(meldung("FIA_KENNWERT", "Grid only %.1f m wide (FIA ≥ %.0f m up to the first corner)"
                         % (float(breite[maske].min()), FIA_MIN_GRID_BREITE_M), ort(hl, 0.0, welt_bei(0.0)),
                         ist=_r(float(breite[maske].min())), soll=FIA_MIN_GRID_BREITE_M))
    if not FIA_LAENGE_M[0] <= L <= FIA_LAENGE_M[1]:
        m.append(meldung("FIA_KENNWERT", "Track length %.0f m (FIA %.1f–%.0f km)" % (L, FIA_LAENGE_M[0] / 1000, FIA_LAENGE_M[1] / 1000),
                         ist=_r(L), soll="%.0f–%.0f m" % FIA_LAENGE_M))
    gerade = np.abs(ml.kappa_glatt) <= 1.0 / 700.0
    for a, e in laeufe(gerade):
        if (e - a) * ml.ds > FIA_MAX_GERADE_M:
            s = float(st.s[a % len(st.s)])
            m.append(meldung("FIA_KENNWERT", "Straight of %.0f m from %.0f m (FIA ≤ %.0f m)" % ((e - a) * ml.ds, s, FIA_MAX_GERADE_M),
                             ort(hl, s, welt_bei(s)), ist=_r((e - a) * ml.ds), soll=FIA_MAX_GERADE_M))
    q = float(np.degrees(np.abs(ml.bank)).max())
    if q > FIA_MAX_QUERNEIGUNG_GRAD:
        s = float(st.s[int(np.argmax(np.abs(ml.bank)))])
        m.append(meldung("FIA_KENNWERT", "Banking %.1f° at %.0f m (FIA ≤ %.1f°)" % (q, s, FIA_MAX_QUERNEIGUNG_GRAD),
                         ort(hl, s, welt_bei(s)), ist=_r(q), soll=FIA_MAX_QUERNEIGUNG_GRAD))
    # Startaufstellung: alle Plätze auf der Geraden, ohne Querneigung (Issue #5)
    gp |= {"GRID_IN_KURVE", "BOX_BEGRENZT", "BOX_ANZAHL_ANGEHOBEN"}
    if pg:
        laenge = float(pg.get("fahrzeuglaenge_m", 5.6))
        schlimm = None
        for i in range(int(pg.get("anzahl", 24))):
            s_p = (-float(pg.get("abstand_pole_m", 6.0)) - i * float(pg.get("abstand_m", 8.0))) % L
            fenster = np.abs(((st.s - s_p + L / 2) % L) - L / 2) <= laenge / 2 + 1.0
            if not fenster.any():
                continue
            neig = float(np.degrees(np.abs(ml.bank[fenster])).max())
            kr = float(np.abs(ml.kappa_glatt[fenster]).max())
            if neig > GRID_MAX_QUERNEIGUNG_GRAD or kr > 1.0 / GRID_MIN_RADIUS_M:
                schlimm = (i + 1, s_p, neig, 1.0 / max(kr, 1e-9))
                break
        if schlimm is not None:
            n_ok = schlimm[0] - 1
            m.append(meldung("GRID_IN_KURVE", "Grid slot %d (at %.0f m) lies in a corner (radius %.0f m, banking %.1f°) - "
                                              "only %d slots fit on the straight: fewer slots, smaller spacing or move "
                                              "the finish line" % (schlimm[0], schlimm[1], schlimm[3], schlimm[2], n_ok),
                             ort(hl, schlimm[1], welt_bei(schlimm[1])), ist=schlimm[0], soll="<= %d" % n_ok))
    pbox = param.get("boxengasse") or {}
    if pbox.get("aktiv"):
        from .querprofil import BOXEN_MIN, boxen_anzahl, boxen_begrenzen, boxen_uebergaenge
        if 0 < int(pbox.get("boxen") or 0) < BOXEN_MIN:
            m.append(meldung("BOX_ANZAHL_ANGEHOBEN", "%d pit boxes requested, the build places %d (the base package has %d "
                                                     "teams plus MyTeam)" % (pbox["boxen"], boxen_anzahl(pbox), BOXEN_MIN),
                             ort(hl, 0.0, welt_bei(0.0)), ist=pbox["boxen"], soll=">= %d" % BOXEN_MIN))
        vor, nach, grund = boxen_begrenzen(pbox, st.s, ml.bank, L)
        ue = boxen_uebergaenge(pbox, vor + nach)
        if ue["verkuerzt"]:
            m.append(meldung("BOX_BEGRENZT", "Short pit lane (%.0f m): run-up %.0f m, transition %.0f m and grass strip %.0f m "
                                             "instead of %.0f m, %.0f m and %.0f m"
                                             % (vor + nach, ue["anlauf_m"], ue["uebergang_m"], ue["abstand_fahrbahn"],
                                                pbox["anlauf_m"], pbox["uebergang_m"], pbox.get("abstand_fahrbahn", 0.0)),
                             ort(hl, 0.0, welt_bei(0.0)), ist=[ue["anlauf_m"], ue["uebergang_m"], ue["abstand_fahrbahn"]],
                             soll=[pbox["anlauf_m"], pbox["uebergang_m"], pbox.get("abstand_fahrbahn", 0.0)]))
        if grund:
            m.append(meldung("BOX_BEGRENZT", "Pit lane shortened (%s): entry %.0f m before the line instead of %.0f m, "
                                             "exit %.0f m after instead of %.0f m" % (grund, vor, pbox["einfahrt_vor_start_m"],
                                                                                     nach, pbox["ausfahrt_nach_start_m"]),
                             ort(hl, 0.0, welt_bei(0.0)), ist=[vor, nach],
                             soll=[pbox["einfahrt_vor_start_m"], pbox["ausfahrt_nach_start_m"]]))
    nahe = (st.s <= 150.0) | (st.s >= L - 150.0)
    steig = float(np.abs(ml.steigung[nahe]).max()) if nahe.any() else 0.0
    if steig > FIA_MAX_START_STEIGUNG:
        m.append(meldung("FIA_KENNWERT", "Gradient at start/finish %.1f %% (FIA ≤ %.0f %%)" % (steig * 100, FIA_MAX_START_STEIGUNG * 100),
                         ort(hl, 0.0, welt_bei(0.0)), ist=_r(steig * 100), soll=FIA_MAX_START_STEIGUNG * 100))
    return gp


def _zonen_eingabe_pruefen(ml, param, m, welt_bei):
    """Eigene DRS-/Straight-Mode-Zonen der Definition (Meter ab Ziel)."""
    from . import zonen as zn
    gp = {"DRS_ZONE_UNGUELTIG", "DRS_ZONEN_UEBERLAPPEN", "XMODE_ZONE_UNGUELTIG", "XMODE_ZONEN_UEBERLAPPEN",
          "XMODE_IN_KURVE", "XMODE_EIGENE_UNGETESTET"}
    L = float(ml.laenge)
    hl = "mittellinie"

    def ueber(a0, a1, b0, b1):
        def teile(a, b):
            return [(a, b)] if a <= b else [(a, L), (0.0, b)]
        return any(x0 < y1 and y0 < x1 for x0, x1 in teile(a0, a1) for y0, y1 in teile(b0, b1))
    if param.get("drs", {}).get("zonen"):
        drs = zn.drs_zonen(ml, param)
        for z in drs:
            vor = (z["aktivierung_s_m"] - z["erkennung_s_m"]) % L
            if not zn.MIN_ZONE_M <= z["laenge_m"] <= L / 2 or not 0 < vor <= L / 2:
                m.append(meldung("DRS_ZONE_UNGUELTIG", "DRS zone %d: activation %.0f m long, detection %.0f m before it"
                                 % (z["ID"] + 1, z["laenge_m"], vor),
                                 ort(hl, z["aktivierung_s_m"], welt_bei(z["aktivierung_s_m"]), "DRS-Zone %d" % (z["ID"] + 1)),
                                 ist=_r(z["laenge_m"]), soll=">= %.0f m" % zn.MIN_ZONE_M))
        for i in range(len(drs)):
            for j in range(i + 1, len(drs)):
                a, b = drs[i], drs[j]
                if ueber(a["aktivierung_s_m"], a["ende_s_m"], b["aktivierung_s_m"], b["ende_s_m"]):
                    m.append(meldung("DRS_ZONEN_UEBERLAPPEN", "DRS zones %d and %d overlap" % (a["ID"] + 1, b["ID"] + 1),
                                     ort(hl, b["aktivierung_s_m"], welt_bei(b["aktivierung_s_m"]), "DRS-Zone %d" % (b["ID"] + 1))))
    xm = zn.xmode_zonen(ml, param)
    if xm:
        m.append(meldung("XMODE_EIGENE_UNGETESTET", "%d custom Straight Mode zone(s) instead of the base package zones" % len(xm)))
        kappa = np.abs(ml.kappa_glatt)
        for z in xm:
            name = "Straight Mode %d" % z["ID"]
            if not zn.MIN_ZONE_M <= z["laenge_m"] <= L / 2:
                m.append(meldung("XMODE_ZONE_UNGUELTIG", "%s: %.0f m long" % (name, z["laenge_m"]),
                                 ort(hl, z["von_s_m"], welt_bei(z["von_s_m"]), name), ist=_r(z["laenge_m"]),
                                 soll="%.0f … %.0f m" % (zn.MIN_ZONE_M, L / 2)))
                continue
            innen = ((ml.s - z["von_s_m"]) % L) <= z["laenge_m"]
            if innen.any() and float(kappa[innen].max()) > 1.0 / 250.0:
                k = np.flatnonzero(innen)[int(np.argmax(kappa[innen]))]
                s = float(ml.s[k])
                m.append(meldung("XMODE_IN_KURVE", "%s reaches into a corner with radius %.0f m at %.0f m"
                                 % (name, 1.0 / float(kappa[k]), s), ort(hl, s, welt_bei(s), name),
                                 ist=_r(1.0 / float(kappa[k])), soll=">= 250 m"))
        for i in range(len(xm)):
            for j in range(i + 1, len(xm)):
                a, b = xm[i], xm[j]
                if ueber(a["von_s_m"], a["bis_s_m"], b["von_s_m"], b["bis_s_m"]):
                    m.append(meldung("XMODE_ZONEN_UEBERLAPPEN", "Straight Mode zones %d and %d overlap" % (a["ID"], b["ID"]),
                                     ort(hl, b["von_s_m"], welt_bei(b["von_s_m"]), "Straight Mode %d" % b["ID"])))
    return gp


#: Kleinste Tempospanne der KI auf einer Runde (km/h, KI-08). Hängende Bristol-Varianten 0–4, laufende Strecken ab 71
KI_MIN_TEMPOSPANNE_KMH = 30.0


def ki_tempospanne(logik):
    """(v_min, v_max) in km/h der Ideallinie mit dem an der Spiel-KI kalibrierten Fahrzeugsatz; None ohne Ideallinie."""
    if not (logik.get("ideallinie") or {}).get("position"):
        return None
    try:
        from . import spiel_ki
        p = spiel_ki.geschwindigkeit_neu({"ideallinie": logik["ideallinie"]})["ki_profil"]
    except Exception:  # noqa: BLE001  (nur Prüfung)
        return None
    return p["v_min_kmh"], p["v_max_kmh"]


#: Wulst näher als dies an der Ideallinie (Fahrzeugmitte): halbe Autobreite 1,0 m + 1,0 m Spielraum. Die Ideallinie
#: bleibt ≥ 1,48 m vom Fahrbahnrand (gemessen 25.11.2026): ein Wulst direkt am Rand ohne Randstein wird gemeldet,
#: einer hinter einem 1,5-m-Randstein (≥ 3 m) nicht
WULST_IDEALLINIE_M = 2.0


def _wulst_ideallinie(netz, logik, v, m):
    """WU-01: Punkte der Wulstrandsteine im Umkreis ``WULST_IDEALLINIE_M`` um die Ideallinie (Draufsicht)."""
    from .definition import OBERFLAECHEN
    namen = netz["namen"] if netz is not None and netz["namen"] else OBERFLAECHEN   # Ergebnis im Speicher: ohne Namen
    if netz is None or "wulst" not in namen:
        return
    linie = np.asarray((logik.get("ideallinie") or {}).get("position") or [], float).reshape(-1, 3)
    sel = netz["oberflaeche"] == namen.index("wulst")
    if not len(linie) or not sel.any():
        return
    w = np.asarray(netz["vertices"], float)[np.unique(netz["dreiecke"][sel])]
    nah = np.zeros(len(w), bool)
    for a in range(0, len(w), 2048):
        d2 = ((w[a:a + 2048, None, 0] - linie[None, :, 0]) ** 2 + (w[a:a + 2048, None, 2] - linie[None, :, 2]) ** 2)
        nah[a:a + 2048] = d2.min(1) < WULST_IDEALLINIE_M ** 2
    if nah.any():
        p = w[np.flatnonzero(nah)[0]]
        m.append(meldung("WULST_AUF_IDEALLINIE", "%d points of sausage kerbs lie within %.1f m of the racing line (first "
                                                 "at x %.0f, z %.0f): cars that use the edge of the track hit them. "
                                                 "Move them further out or add a kerb in front"
                         % (int(nah.sum()), WULST_IDEALLINIE_M, p[0] + v[0], p[2] + v[2]),
                         ort(None, None, p + v), ist=int(nah.sum()), soll=0))


def _generator_pruefen(erg, d, v, m):
    import json
    import os
    gp = {"DRS_ANZAHL", "BOX_FEHLT", "KI_KURVEN_FUER_BREMSLINIEN", "BOX_MAUER_AUF_BOXENLINIE", "LAGE_AUSSERHALB_AO",
          "LAGE_AUSSERHALB_LOCH", "KI_OHNE_BREMSZONE", "WULST_AUF_IDEALLINIE", "BOX_LINIE_KURVE", "BOX_FALTET",
          "BOX_LIMITER_VERSCHOBEN", "BRUECKE_KONFLIKT", "BRUECKE_ZEITNAHME"}
    netz = None
    if isinstance(erg, (str, os.PathLike)):
        with open(os.path.join(erg, "strecke_logik.json"), encoding="utf-8") as f:
            logik = json.load(f)
        npz = os.path.join(erg, "strecke.npz")
        if os.path.exists(npz):
            z = np.load(npz)
            netz = {"vertices": z["vertices"], "dreiecke": z["dreiecke"].astype(np.int64),
                    "oberflaeche": z["oberflaeche"].astype(np.int64), "namen": [str(n) for n in z["oberflaechen_namen"]]}
    else:
        logik = erg["logik"]
        n = erg.get("netz")
        if n is not None:
            netz = {"vertices": np.asarray(n["vertices"]), "dreiecke": np.asarray(n["dreiecke"], np.int64),
                    "oberflaeche": np.asarray(n["oberflaeche"], np.int64),
                    "namen": list(n.get("oberflaechen_namen") or n.get("namen") or [])}
    soll = 0 if d.param.get("drs", {}).get("zonen") else int(d.param.get("drs", {}).get("anzahl", 0) or 0)
    if len(logik.get("drs", [])) < soll:
        m.append(meldung("DRS_ANZAHL", "Only %d of %d DRS zones created: no further suitable straight"
                         % (len(logik.get("drs", [])), soll), ist=len(logik.get("drs", [])), soll=soll))
    _wulst_ideallinie(netz, logik, v, m)
    _bruecken_konflikte(logik, v, m)
    bx_l = logik.get("boxengasse") or {}
    if abs(float(bx_l.get("limiter_start_verschoben_m") or 0.0)) > 0.05 and             (d.param.get("boxengasse") or {}).get("limiter_start_m") is not None:
        m.append(meldung("BOX_LIMITER_VERSCHOBEN", "The pit speed limit starts %.0f m after the start of the pit entry "
                                                   "instead of %.0f m: it must not start before the white entry line and "
                                                   "must start before the first pit box"
                         % (bx_l["limiter_start_m"], float(d.param["boxengasse"]["limiter_start_m"])),
                         ist=round(bx_l["limiter_start_m"], 1), soll=float(d.param["boxengasse"]["limiter_start_m"])))
    if float(bx_l.get("limiter_ende_verschoben_m") or 0.0) > 0.05:
        m.append(meldung("BOX_LIMITER_VERSCHOBEN", "The pit speed limit ends %.0f m before the end of the pit lane instead "
                                                   "of %.0f m: all pit boxes and garages must lie inside the limit"
                         % (bx_l["limiter_release_m"], float((d.param.get("boxengasse") or {}).get("limiter_release_m", 0))),
                         ist=round(bx_l["limiter_release_m"], 1)))
    fa = (logik.get("boxengasse") or {}).get("faltung") or {}
    from .querprofil import BOX_FALTUNG_ANTEIL
    if fa.get("anteil", 0.0) > BOX_FALTUNG_ANTEIL:
        m.append(meldung("BOX_FALTET", "The outer edge of the pit lane lies %.0f m from the centre line at %.0f m, the corner "
                                       "radius on the pit side is only %.0f m: the pit lane folds. Reduce \"Distance to "
                                       "track\" or its profile there, or move the pit lane"
                         % (fa["aussenrand_m"], fa["s_m"], fa["radius_m"]),
                         ist=round(fa["anteil"], 2), soll="<= %.2f" % BOX_FALTUNG_ANTEIL))
    lk = (logik.get("boxengasse") or {}).get("linien_kurven") or {}
    if lk.get("einfahrt_in_kurve") is not None:
        m.append(meldung("BOX_LINIE_KURVE", "The open end of the white pit entry line lies in corner %d: shorten "
                                            "\"Pit entry boundary length\" or move the pit entry"
                         % (int(lk["einfahrt_in_kurve"]) + 1)))
    if lk.get("ausfahrt_bis_kurve_m") is not None and lk["ausfahrt_bis_kurve_m"] < BOX_AUSFAHRT_VOR_KURVE_M:
        m.append(meldung("BOX_LINIE_KURVE", "The white pit exit line ends %.0f m before the next corner (at least %.0f m): "
                                            "the AI leaves the pits at pit exit speed into the corner. Shorten \"Pit exit "
                                            "boundary length\" or move the pit exit"
                         % (lk["ausfahrt_bis_kurve_m"], BOX_AUSFAHRT_VOR_KURVE_M),
                         ist=round(lk["ausfahrt_bis_kurve_m"], 1), soll=BOX_AUSFAHRT_VOR_KURVE_M))
    sp = logik["spielformate"]
    gp |= {"KI_GATES_VIELE", "PVS_ZELLEN_VIELE", "KI_KURVEN_ZUSAMMENGELEGT"}
    n_kurven = len(sp["AISplineData"].get("corner_start_lines") or [])
    if n_kurven > TRAEGER_BREMSLINIEN:
        m.append(meldung("KI_KURVEN_ZUSAMMENGELEGT", "%d corners, the base package has %d braking lines: the build merges "
                                                     "%d corner pairs with the shortest straight between them (like "
                                                     "chicanes in the originals)"
                         % (n_kurven, TRAEGER_BREMSLINIEN, n_kurven - TRAEGER_BREMSLINIEN),
                         ist=n_kurven, soll=TRAEGER_BREMSLINIEN))
    spanne = ki_tempospanne(logik)
    if spanne is not None and spanne[1] - spanne[0] < KI_MIN_TEMPOSPANNE_KMH:
        m.append(meldung("KI_OHNE_BREMSZONE", "The AI never has to brake: speed %.0f–%.0f km/h all the way round (range "
                                              "%.0f km/h, at least %.0f). The game hangs about 15 s after the race start. "
                                              "Add a tight corner or a chicane"
                         % (spanne[0], spanne[1], spanne[1] - spanne[0], KI_MIN_TEMPOSPANNE_KMH),
                         ist=_r(spanne[1] - spanne[0], 1), soll="≥ %.0f" % KI_MIN_TEMPOSPANNE_KMH))
    n_gates = len(sp["AISplineData"]["gates"])
    if n_gates > ORIGINAL_MAX_GATES:
        m.append(meldung("KI_GATES_VIELE", "%d AI gates (originals at most %d): make the track shorter or "
                                           "logik.gate_schritt_m larger" % (n_gates, ORIGINAL_MAX_GATES), ist=n_gates, soll=ORIGINAL_MAX_GATES))
    try:
        from . import spiel_pvs
        linien = spiel_pvs.linien_aus_logik(logik)
        zellen = len(spiel_pvs.zellen_berechnen(linien, 60.0))
        auto = spiel_pvs.korridor_auto(linien, ORIGINAL_MAX_PVS_ZELLEN) if zellen > ORIGINAL_MAX_PVS_ZELLEN else None
    except Exception:  # noqa: BLE001  (Schätzung ist nur ein Hinweis)
        zellen, auto = 0, None
    if zellen > ORIGINAL_MAX_PVS_ZELLEN:
        # 20.11.2026: Der Bau verengt den Korridor selbst (--pvs-korridor auto, Editor „Automatic“)
        # UX M6 (2.12.2026): Warnung nur, wenn der Nutzer etwas tun muss; was der Bau selbst ausgleicht, ist ein Hinweis
        if auto and auto[2]:
            text = ("%d PVS cells with a 60 m corridor (originals at most %d): the build narrows the visibility corridor "
                    "automatically to %.0f m (%d cells)" % (zellen, ORIGINAL_MAX_PVS_ZELLEN, auto[0], auto[1]))
            schwere = HINWEIS
        else:
            text = ("%d PVS cells with a 60 m corridor (originals at most %d), even 30 m is too many: make the track "
                    "shorter" % (zellen, ORIGINAL_MAX_PVS_ZELLEN))
            schwere = None
        m.append(meldung("PVS_ZELLEN_VIELE", text, ist=zellen, soll=ORIGINAL_MAX_PVS_ZELLEN, schwere=schwere))
    pit = [s for s in sp["TrackSpace"]["splines"] if not s["closed"]]
    if not pit:
        m.append(meldung("BOX_FEHLT", "The track has no pit lane, but every base package needs one (pit line and pit zones)"))
    else:
        from . import spiel_welt
        try:
            spiel_welt._bremslinien_in_kurven(sp["AISplineData"], PORTIMAO_BREMSLINIEN_HAUPT,
                                              BREMSLINIEN_MIN_ABSTAND_GATES, {})
        except spiel_welt.WeltFehler as e:
            m.append(meldung("KI_KURVEN_FUER_BREMSLINIEN", "%s (Portimão base package: %d main braking lines)"
                             % (e, PORTIMAO_BREMSLINIEN_HAUPT)))
        if netz is not None and netz["namen"]:
            breite = float((d.param.get("boxengasse") or {}).get("breite", 12.0) or 12.0)
            box = logik.get("boxengasse") or {}
            mitte = box.get("mitte_position") or pit[0]["position"]
            fahrlinie = box.get("position") or pit[0]["position"]
            weg = mauer_auf_boxenlinie(netz["vertices"].astype(np.float64), netz["dreiecke"], netz["oberflaeche"],
                                       netz["namen"], np.asarray(mitte, float)[:, [0, 2]], breite,
                                       np.asarray(fahrlinie, float)[:, [0, 2]], np.asarray(mitte, float)[:, 1])
            if len(weg):
                c = netz["vertices"][netz["dreiecke"][weg[0]]].mean(0) + v
                m.append(meldung("BOX_MAUER_AUF_BOXENLINIE", "%d wall triangles lie on the pit line; the build removes "
                                                             "them (playtest v6)" % len(weg), ort(None, None, c, "Boxenmauer"), ist=len(weg)))
    if netz is not None:
        V = netz["vertices"][:, [0, 2]] + v[[0, 2]]
        aussen = np.max(np.abs(V), axis=1) > AO_HALBBREITE_M
        if aussen.any():
            i = int(np.argmax(np.max(np.abs(V), axis=1)))
            m.append(meldung("LAGE_AUSSERHALB_AO", "Generator mesh: %d vertices outside X/Z ±%d m (including offset)"
                             % (int(aussen.sum()), AO_HALBBREITE_M), ort(None, None, netz["vertices"][i] + v, "Netz"),
                             ist=int(aussen.sum()), soll=0, stufe="generator"))
        x0, z0, kante = LOCH_AUSSENTERRAIN
        lo, hi = V.min(axis=0), V.max(axis=0)
        if lo[0] <= x0 or hi[0] >= x0 + kante or lo[1] <= z0 or hi[1] >= z0 + kante:
            groesse = hi - lo
            vorschlag = None
            if max(groesse) >= kante:
                text = ("At %.0f × %.0f m the track is larger than the hole of the outer terrain (edge %.0f m): the "
                        "build will stop, make the track smaller" % (groesse[0], groesse[1], kante))
            else:
                ziel = (x0 + kante / 2 - (lo[0] + hi[0]) / 2 + v[0], z0 + kante / 2 - (lo[1] + hi[1]) / 2 + v[2])
                text = ("Track extends beyond the hole of the outer terrain: the build will stop. Under Tools, set the "
                        "game world offset to [%.0f, %.0f, %.0f]" % (ziel[0], v[1], ziel[1]))
                vorschlag = [float(round(ziel[0])), float(v[1]), float(round(ziel[1]))]
            neu = meldung("LAGE_AUSSERHALB_LOCH", text, ist=_r(float(max(groesse))), soll=kante, stufe="generator")
            if vorschlag is not None:
                neu["versatz_vorschlag"] = vorschlag      # Editor: Knopf „Strecke im Spielbereich zentrieren“ (UX M7)
            m.append(neu)
    return gp


# =============================================================================== ERP
def logik_aus_erp(pfad_oder_archiv, code=None) -> dict:
    """Platzierte Logik einer gebauten ERP im Schema von ``logik_platziert.json`` (nur ``spielformate``)."""
    import re
    from ego import erp, streckenlogik
    from .spielformat import neutral_aus_strecke

    def laden(a):
        c = code
        if c is None:
            ai = next(r for r in a if r.resource_type == "AISplineData")
            c = re.search(r"/tracks/([^/]+)/ai/", ai.identifier).group(1)
        return neutral_aus_strecke(streckenlogik.lade(a, c))
    if isinstance(pfad_oder_archiv, (str, bytes)) or hasattr(pfad_oder_archiv, "__fspath__"):
        with erp.open_erp(pfad_oder_archiv) as a:
            return laden(a)
    return laden(pfad_oder_archiv)


def _main(argv=None):
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(description="Prüfregeln (AP24): Katalog ausgeben oder Logik prüfen")
    ap.add_argument("--katalog", choices=("json", "md"))
    ap.add_argument("--logik", help="logik_platziert.json prüfen")
    ap.add_argument("--erp", help="gebaute ERP prüfen (Logik neu gelesen)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.katalog == "md":
        print(katalog_markdown())
    elif a.katalog == "json":
        print(json.dumps(katalog(), ensure_ascii=False, indent=1))
    elif a.logik or a.erp:
        if a.logik:
            with open(a.logik, encoding="utf-8") as f:
                lg = json.load(f)
        else:
            lg = logik_aus_erp(a.erp)
        print(json.dumps(logik_pruefen(lg), ensure_ascii=False, indent=1))
    else:
        ap.print_help()


if __name__ == "__main__":
    _main()
