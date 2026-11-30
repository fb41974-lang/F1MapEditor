"""Einstellungen je Kurve (``kurven.einzeln``, 30.11.2026).

Seit Kurven nicht mehr unnötig zusammengelegt werden, lässt sich jede Kurve einzeln einstellen. Ein Eintrag gilt für alle
erkannten Kurven (auch die Teile einer geteilten Kurve), deren Scheitel im Bereich ``von_m`` … ``bis_m`` liegt (Meter ab
der Ziellinie in Fahrtrichtung, über die Ziellinie hinweg erlaubt). So bleibt die Zuordnung auch nach kleinen Änderungen
der Strecke erhalten; passt eine Kurve gar nicht mehr, wirkt der Eintrag nicht.

Felder eines Eintrags (alle außer dem Bereich frei):

``name``           eigener Name (nur Anzeige)
``randstein``      ``auto`` (Automatik nach ``randstein.kruemmung_schwelle``) | ``beide`` | ``innen`` | ``aussen`` | ``aus``
``kiesbett``       ``auto`` (nach ``kiesbett``) | ``an`` | ``aus`` (Kiesbett außen)
``bremsmarker``    ``auto`` (nach ``bremsmarker.min_abbau_kmh``) | ``an`` (auch bei wenig Tempoabbau) | ``aus``
``ki_faktor``      Kurventempo-Faktor der KI an den Bremslinien dieser Kurve (``curvature_modifiers``), sonst nach Radius
``poller``         Anzahl umstoßbarer Eckpoller am Scheitel (0 = keine, ``strecke/poller.py``)
``poller_seite``   ``innen`` (Standard) | ``aussen``
"""

RANDSTEIN = ("auto", "aus", "beide", "innen", "aussen")
SCHALTER = ("auto", "an", "aus")
KI_FAKTOR_GRENZEN = (0.8, 1.5)


def pruefen(einzeln):
    """``kurven.einzeln`` prüfen; ValueError mit englischer Meldung."""
    if einzeln is None:
        return
    if not isinstance(einzeln, list):
        raise ValueError("kurven.einzeln must be a list")
    for i, e in enumerate(einzeln):
        ort = "kurven.einzeln[%d]" % i
        if not isinstance(e, dict) or e.get("von_m") is None or e.get("bis_m") is None:
            raise ValueError("%s needs von_m and bis_m" % ort)
        float(e["von_m"]), float(e["bis_m"])
        if e.get("randstein", "auto") not in RANDSTEIN:
            raise ValueError("%s.randstein must be auto, beide, innen, aussen or aus" % ort)
        for feld in ("kiesbett", "bremsmarker"):
            if e.get(feld, "auto") not in SCHALTER:
                raise ValueError("%s.%s must be auto, an or aus" % (ort, feld))
        if e.get("poller") is not None:
            n = float(e["poller"])
            if n != int(n) or not 0 <= n <= 20:
                raise ValueError("%s.poller must be a whole number 0–20" % ort)
        if e.get("poller_seite", "innen") not in ("innen", "aussen"):
            raise ValueError("%s.poller_seite must be innen or aussen" % ort)
        if e.get("ki_faktor") is not None:
            f = float(e["ki_faktor"])
            if not KI_FAKTOR_GRENZEN[0] <= f <= KI_FAKTOR_GRENZEN[1]:
                raise ValueError("%s.ki_faktor must be between 0.8 and 1.5" % ort)


def im_bereich(s, von, bis, laenge):
    """Liegt Station ``s`` im Bereich ``von`` … ``bis`` (Meter, über die Ziellinie hinweg)?"""
    return (s - von) % laenge <= (bis - von) % laenge


def zuordnen(kurven, einzeln, ds, laenge):
    """{Index der Kurve: Eintrag} für die Kurven, deren Scheitel in einem Eintrag liegt (erster passender Eintrag)."""
    out = {}
    for i, kv in enumerate(kurven or []):
        scheitel = (kv["i_scheitel"] * ds) % laenge
        for e in einzeln or []:
            if im_bereich(scheitel, float(e["von_m"]) % laenge, float(e["bis_m"]) % laenge, laenge):
                out[i] = e
                break
    return out
