"""Querprofil neben der Fahrbahn: Randsteine, Grünstreifen, Kiesbett, Barriere, Boxengasse.

Je Seite und Station gibt es sechs Stützabstände e0..e5 (Meter ab Fahrbahnrand, nach
außen) und fünf Bänder dazwischen:

    Band 0  [e0, e1]  Grünkeil zwischen Fahrbahn und Boxengasse (nur Boxenseite)
    Band 1  [e1, e2]  Boxengasse
    Band 2  [e2, e3]  Randstein
    Band 3  [e3, e4]  Grünstreifen
    Band 4  [e4, e5]  Auslauf: Kiesbett, Gras oder Asphalt; bei e5 steht die Barriere

Seitenraum-Abschnitte (``seitenraum.abschnitte``, 27.10.2026) überschreiben je Bereich und Seite Randsteinbreite,
Grünstreifenbreite, Auslauf-Material und Barrierenabstand; ohne Abschnitte rechnet alles wie vorher.
Wulstrandsteine (25.11.2026) setzen Abschnitte mit ``wulst_hoehe`` > 0: erhöhte Stücke hinter dem Randstein, eigene
Klasse ``wulst`` über dem Grünstreifen (``wulst_stuecke``).
Bänder ohne Breite fallen weg. Weil alle Abstände stetig in s verlaufen, ergibt sich ein
lückenloses Netz (siehe geometrie.py). Die Barriere wird durch den freien Platz neben
der Strecke begrenzt (andere Streckenteile, Innenseite enger Kurven).
"""

import math

import numpy as np

from .definition import (BARRIERENARTEN, FANGZAUN_AUF_MAUER, OBERFLAECHE, VORBARRIERE_LUECKE_M,
                         VORBARRIERE_TIEFEN_M)
from .mittellinie import freiraum, periodisch_mittel, periodisch_minimum

SEITEN = (("links", 1.0), ("rechts", -1.0))

PIT_AUSFAHRT_MIN_BREITE_M = 5.0
#: Abschnitte ohne Barriere (Forum 7.12.2026): Fuge zwischen den Ausläufen benachbarter Äste (statt ``barriere.luecke_m``),
#: Anteil des Kurvenradius, bis zu dem der Auslauf auf der Kurveninnenseite reicht (mit Barriere 0,85), Glättung der Kante
LUECKE_OFFEN_M = 0.4
GRENZE_OFFEN = 0.95
GLAETTUNG_OFFEN_M = 3.0
PIT_AUSFAHRT_NACHLAUF_M = 30.0
PIT_ENTRY_INSET_M = 5.0
#: Asphaltstreifen neben der Fahrbahn hinter der weißen Ausfahrtslinie (PR #9: bis zum Ende der KI-Einfädelstrecke). Seit
#: 29.11.2026 höchstens so lang, danach fädelt die KI auf der Fahrbahn ein (Ausfahrtsspur 250 m wie vor PR #9)
PIT_AUSFAHRT_STREIFEN_M = 40.0
#: Tempolimit mindestens so lang (Beginn bis Querlinie am Ende), damit die Boxenroute drei Kurven bekommt
LIMITER_MIN_LAENGE_M = 20.0
#: Tempolimit beginnt mindestens so weit vor der ersten Garage bzw. Box und endet so weit hinter der letzten
LIMITER_BOX_ABSTAND_M = 10.0
#: Die KI-Boxenroute endet so weit vor dem Einlenken der nächsten Kurve (Spieltest 3.11.2026, „Kurz Links“: KI mit
#: Ausfahrtstempo durch T1 in den Kies); logik._boxpfad begrenzt zusätzlich mit dem Bremspunkt
PIT_AUSFAHRT_VOR_KURVE_M = 120.0


def ausfahrt_spur_frei(L, kurven, ds, s0, spur):
    """Ausfahrtsspur ab ``s0`` (Ende der weißen Ausfahrtslinie, Meter der Mittellinie) auf ``spur`` begrenzen, sodass sie
    ``PIT_AUSFAHRT_VOR_KURVE_M`` vor dem Anfang der nächsten Kurve endet; eine Grenze knapp hinter ``s0`` heißt: keine Spur."""
    for kv in kurven or []:
        d = (kv["i_anfang"] * ds - PIT_AUSFAHRT_VOR_KURVE_M - s0) % L
        spur = min(spur, 0.0 if d > L - 300.0 else d)
    return max(0.0, spur)


#: BO-09: Außenrand der Gasse höchstens dieser Anteil des Kurvenradius auf der Boxenseite (wie die Barrierengrenze), sonst
#: faltet das Seitenband in der Kurveninnenseite
BOX_FALTUNG_ANTEIL = 0.85


def _pchip(x, xk, yk):
    """Monoton kubische Interpolation (Fritsch–Carlson), außerhalb der Stützstellen konstant: kein Überschwingen zwischen
    gleich hohen Punkten (I8-4, wie die formtreue Höhe)."""
    x = np.asarray(x, float)
    xk, yk = np.asarray(xk, float), np.asarray(yk, float)
    if len(xk) == 1:
        return np.full_like(x, yk[0])
    h = np.diff(xk)
    d = np.diff(yk) / h
    m = np.zeros_like(yk)
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, len(xk) - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    xc = np.clip(x, xk[0], xk[-1])
    i = np.clip(np.searchsorted(xk, xc, side="right") - 1, 0, len(xk) - 2)
    t = (xc - xk[i]) / h[i]
    h00, h10, h01, h11 = 2*t**3 - 3*t**2 + 1, t**3 - 2*t**2 + t, -2*t**3 + 3*t**2, t**3 - t**2
    return h00*yk[i] + h10*h[i]*m[i] + h01*yk[i + 1] + h11*h[i]*m[i + 1]


def abstand_verlauf(pbox):
    """``boxengasse.verlauf`` als (u, abstand)-Felder oder None: Grünstreifen zwischen Fahrbahn und Gasse frei über die
    Länge (I8-4 Stufe 1). ``u`` in Metern ab dem Beginn der Einfahrt (``einfahrt_vor_start_m``)."""
    v = pbox.get("verlauf")
    if not v:
        return None
    a = np.asarray(v, float).reshape(-1, 2)
    return a[:, 0], a[:, 1]


def _glatt01(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _pit_boundary_profile(u, open_end, limiter):
    """Pit-lane separation from the open end of either boundary to its limiter."""
    return _glatt01((u - open_end) / (limiter - open_end))


def pit_entry_inset(u, track_half_width, box):
    """Move the track-side edge onto the track at the open end of the entry."""
    start = box["pit_entry_boundary_start_u"]
    end = box["pit_entry_boundary_end_u"]
    progress = _pit_boundary_profile(u, start, end)
    return np.minimum(track_half_width, PIT_ENTRY_INSET_M) * (1.0 - progress)


def _maske_bereich(n, a, e):
    """Maske für Indizes a..e (einschließlich, periodisch, a/e beliebig ganzzahlig)."""
    m = np.zeros(n, dtype=bool)
    if e - a + 1 >= n:
        m[:] = True
    else:
        m[np.arange(a, e + 1) % n] = True
    return m


class Querprofil:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def boxenmauer_hoehe_an(self, s, laenge, standard):
        hoehe = getattr(self, "boxenmauer_hoehe", None)
        if hoehe is None:
            return np.full_like(s, standard, dtype=float)
        return np.interp(np.mod(s, laenge), np.r_[self.s, laenge], np.r_[hoehe, hoehe[0]])

    def an(self, sq, laenge):
        """Profil an beliebigen Bogenlängen: Abstände linear, Bänder nach nächster Station."""
        sq = np.mod(np.asarray(sq, dtype=float), laenge)
        s_ext = np.concatenate([self.s, [laenge]])
        erg = {}
        for name, _ in SEITEN:
            e = self.seiten[name]["e"]
            e_ext = np.vstack([e, e[:1]])
            ei = np.column_stack([np.interp(sq, s_ext, e_ext[:, k]) for k in range(e.shape[1])])
            idx = np.clip(np.floor(sq / self.ds).astype(int), 0, len(self.s) - 1)
            erg[name] = {"e": ei, "band": self.seiten[name]["band"][idx]}
            bar = self.seiten[name].get("barriere")
            erg[name]["barriere"] = np.ones(len(idx), bool) if bar is None else bar[idx]
            art = self.seiten[name].get("barriere_art")
            erg[name]["barriere_art"] = np.zeros(len(idx), np.int16) if art is None else art[idx]
            hoehe = self.seiten[name].get("barriere_hoehe")
            if hoehe is not None:
                erg[name]["barriere_hoehe"] = np.interp(sq, s_ext, np.r_[hoehe, hoehe[0]])
            for feld in ("vorbarriere_art", "vorbarriere_abstand"):
                werte = self.seiten[name].get(feld)
                if werte is not None:
                    erg[name][feld] = werte[idx]
            teile = self.seiten[name].get("teile")
            if teile is not None:                    # Randsteinarten: Breiten/Höhen linear, Klasse nach Station
                t_ext = np.vstack([teile, teile[:1]])
                erg[name]["teile"] = np.column_stack([np.interp(sq, s_ext, t_ext[:, k]) for k in range(teile.shape[1])])
                erg[name]["rs_klasse"] = self.seiten[name]["rs_klasse"][idx]
        mauer = np.interp(sq, s_ext, np.concatenate([self.boxenmauer, self.boxenmauer[:1]]))
        return erg, mauer


def _abschnitte(ml, param):
    """Seitenraum-Abschnitte je Seite: [(Maske über die Stationen, Eintrag), …]."""
    st, L = ml.ref, ml.laenge
    s_e = np.mod(st.s + getattr(ml, "s_start", 0.0), L)
    erg = {name: [] for name, _ in SEITEN}
    for ab in (param.get("seitenraum") or {}).get("abschnitte") or []:
        von_roh, bis_roh = float(ab["von_s"]), float(ab["bis_s"])
        von, bis = von_roh % L, bis_roh % L
        if bis_roh - von_roh >= L - 1e-6:
            maske = np.ones(len(s_e), bool)          # ganze Runde (bis_s = Rundenlänge ergab sonst bis = 0)
        else:
            if bis == 0.0 and bis_roh > von_roh:     # endet genau am Rundenende (9.12.2026, Monaco aus BlenderGIS)
                bis = L
            maske = (s_e >= von) & (s_e <= bis) if von <= bis else (s_e >= von) | (s_e <= bis)
        seite = ab.get("seite", "beide")
        for name, _ in SEITEN:
            if seite in ("beide", name):
                erg[name].append((maske, ab))
    return erg


def _ueberschreiben(werte, abschnitte, feld):
    """Kopie von ``werte`` mit den Feldwerten der Abschnitte (späterer Abschnitt gewinnt); None = unverändert."""
    neu, gesetzt = np.array(werte, dtype=float), False
    for maske, ab in abschnitte:
        if ab.get(feld) is not None:
            neu[maske] = float(ab[feld])
            gesetzt = True
    return neu if gesetzt else None


def boxen_spurversatz(pbox):
    """Versatz der Boxenlinie von der Gassenmitte Richtung Strecke (m), begrenzt, damit die Spur in der Gasse bleibt."""
    breite = float(pbox.get("breite", 12.0) or 12.0)
    return max(0.0, min(float(pbox.get("spur_versatz_m", 0.0)), breite / 2 - float(pbox.get("spur_halbbreite_m", 2.5))))


#: Boxen, die der Träger mindestens belegt (Portimão-Mod 1.0.0/1.0.2: 11 Teams in Box 1–11; Box 12 = MyTeam, für sie
#: hält ``garagen_u`` eine Garage mehr frei). Fehlende Boxen rechnet ``spiel_welt.plaetze_berechnen`` geradlinig hinter
#: der letzten weiter; mehr als eine läge hinter dem Garagengebäude im Gras (PH-01, 17.11.2026,
#: ``ego-werkzeuge/ergebnisse/ph01_pitgarage23.md``)
BOXEN_MIN = 11


def boxen_anzahl(pbox):
    """Wirksame Boxenzahl: Eingabe ``boxen``, mindestens ``BOXEN_MIN``; 0 oder fehlend bleibt 0 (keine Boxen)."""
    n = int(pbox.get("boxen") or 0)
    return max(n, BOXEN_MIN) if n > 0 else 0


def boxen_u(pbox, U):
    """Lage der Boxen längs der Boxengasse (m ab Einfahrtsbeginn): mittig im vollbreiten Abschnitt."""
    a = pbox["anlauf_m"] + pbox["uebergang_m"]
    b = U - a
    n = boxen_anzahl(pbox)
    span = (n - 1) * pbox["box_abstand_m"]
    if span > b - a:
        raise ValueError("Pit boxes do not fit into the full-width section")
    return (a + b) / 2 + (np.arange(n) - (n - 1) / 2) * pbox["box_abstand_m"]


def garagen_u(pbox, U):
    """(Anfang, Ende) des Garagengebäudes längs der Boxengasse oder None (kein Gebäude)."""
    if not pbox.get("gebaeude", True):
        return None
    us = boxen_u(pbox, U)
    # eine Garage mehr am Ende: der Träger braucht Box 12 (MyTeam), spiel_welt setzt sie hinter die letzte Box
    ende = min(us[-1] + 1.5 * pbox["box_abstand_m"], U - pbox["anlauf_m"] - pbox["uebergang_m"])
    return float(us[0] - pbox["box_abstand_m"] / 2), float(ende)


#: Boxengasse höchstens bis hierher in überhöhte Kurven und höchstens dieser Anteil der Runde (Issue #5, Bristol:
#: Oval 1.668 m, Gasse ±400 m reichte in beide 17°-Steilkurven und über 84 % der Runde; Spiel hing beim Start)
BOX_MAX_QUERNEIGUNG_GRAD = 4.0
BOX_ABSTAND_STEILKURVE_M = 20.0
BOX_MAX_ANTEIL_RUNDE = 0.45
#: Untergrenzen, auf die Anlauf, Übergang und Grünstreifen bei zu kurzer Gasse schrumpfen (10.11.2026, Möglichkeit A/B
#: in docs/boxengasse_mindestlaenge.md): Monaco hat etwa 300 m Boxengasse
BOX_MIN_ANLAUF_M = 25.0
BOX_MIN_UEBERGANG_M = 40.0
BOX_MIN_ABSTAND_FAHRBAHN_M = 10.0


def _boxen_spanne(pbox):
    """Länge der Boxenreihe samt MyTeam-Garage und je einer Box Luft (``garagen_u``, spiel_welt)."""
    n = boxen_anzahl(pbox)
    return (n + 2) * pbox.get("box_abstand_m", 0.0) if n else 0.0


def boxen_mindestlaenge(pbox, verkuerzt=True):
    """Kürzeste Gasse (m): mit ``verkuerzt`` bei den Untergrenzen von Anlauf und Übergang, sonst mit den Eingaben."""
    an, ue = float(pbox.get("anlauf_m", 0.0)), float(pbox.get("uebergang_m", 0.0))
    if verkuerzt:
        an, ue = min(an, BOX_MIN_ANLAUF_M), min(ue, BOX_MIN_UEBERGANG_M)
    return max(2 * (an + ue) + 20, 2 * (an + ue) + _boxen_spanne(pbox) + 10)


def boxen_uebergaenge(pbox, U):
    """Anlauf, Übergang und Grünstreifen für eine Gasse der Länge ``U``.

    Reicht ``U`` für die Eingaben, bleiben sie. Sonst schrumpfen Anlauf und Übergang anteilig bis auf
    ``BOX_MIN_ANLAUF_M``/``BOX_MIN_UEBERGANG_M`` (A) und der Grünstreifen im selben Verhältnis wie der Übergang, nicht
    unter ``BOX_MIN_ABSTAND_FAHRBAHN_M`` (B: gleicher Winkel beim seitlichen Abwandern).
    Rückgabe {"anlauf_m", "uebergang_m", "abstand_fahrbahn", "verkuerzt"}."""
    an, ue = float(pbox["anlauf_m"]), float(pbox["uebergang_m"])
    abstand = float(pbox.get("abstand_fahrbahn", 0.0))
    aus = {"anlauf_m": an, "uebergang_m": ue, "abstand_fahrbahn": abstand, "verkuerzt": False}
    rest = U - (_boxen_spanne(pbox) + 10 if pbox.get("boxen") else 20)
    platz = rest / 2                                   # je Ende für Anlauf + Übergang
    if platz >= an + ue:
        return aus
    an_neu = max(min(an, BOX_MIN_ANLAUF_M), an * platz / (an + ue))
    ue_neu = max(min(ue, BOX_MIN_UEBERGANG_M), platz - an_neu)
    abstand_neu = max(min(abstand, BOX_MIN_ABSTAND_FAHRBAHN_M), abstand * ue_neu / ue) if ue > 0 else abstand
    return {"anlauf_m": round(an_neu, 1), "uebergang_m": round(ue_neu, 1), "abstand_fahrbahn": round(abstand_neu, 1),
            "verkuerzt": True}


def boxen_begrenzen(pbox, s, bank, L, eng=None):
    """Einfahrt vor und Ausfahrt nach der Startlinie (m), auf die Gerade begrenzt.

    Kürzt beide Seiten so, dass die Gasse ``BOX_ABSTAND_STEILKURVE_M`` vor der ersten Station mit mehr als
    ``BOX_MAX_QUERNEIGUNG_GRAD`` Querneigung bzw. vor der ersten Engstelle ``eng`` (Stationen, an denen die Gasse in einer
    Kurve auf ihrer Seite faltet, aus einem ersten Durchlauf von ``querprofil_berechnen``) endet und zusammen höchstens
    ``BOX_MAX_ANTEIL_RUNDE`` der Runde lang ist.
    Nie kürzer als ``boxen_mindestlaenge`` (Anlauf und Übergang bei ihren Untergrenzen, alle Boxen); reicht auch das
    nicht, bleibt es bei den Eingaben (dann meldet die Prüfung den Konflikt). Kürzere Übergänge setzt danach
    ``boxen_uebergaenge``. Rückgabe ``(vor, nach, grund)``, ``grund`` None = unverändert."""
    vor0, nach0 = float(pbox["einfahrt_vor_start_m"]), float(pbox["ausfahrt_nach_start_m"])
    vor, nach, gruende = vor0, nach0, []
    s = np.mod(np.asarray(s, float), L)
    steil = np.abs(np.asarray(bank, float)) > math.radians(BOX_MAX_QUERNEIGUNG_GRAD)
    if steil.any():
        rueck = float(np.min(np.mod(L - s[steil], L))) - BOX_ABSTAND_STEILKURVE_M
        vorw = float(np.min(s[steil])) - BOX_ABSTAND_STEILKURVE_M
        if rueck < vor or vorw < nach:
            vor, nach = min(vor, max(rueck, 0.0)), min(nach, max(vorw, 0.0))
            gruende.append("banking")
    if eng is not None and np.any(eng):
        eng = np.asarray(eng, bool)
        rueck = float(np.min(np.mod(L - s[eng], L))) - BOX_ABSTAND_STEILKURVE_M
        vorw = float(np.min(s[eng])) - BOX_ABSTAND_STEILKURVE_M
        if rueck < vor or vorw < nach:
            vor, nach = min(vor, max(rueck, 0.0)), min(nach, max(vorw, 0.0))
            gruende.append("tight corner on the pit side")
    grenze = BOX_MAX_ANTEIL_RUNDE * L
    if vor + nach > grenze:
        f = grenze / (vor + nach)
        vor, nach = vor * f, nach * f
        gruende.append("lap share")
    if not gruende:
        return vor0, nach0, None
    # nie kürzer, als Anlauf, Übergänge (bei ihren Untergrenzen) und alle Boxen brauchen: fehlende Meter verteilen
    minimum = boxen_mindestlaenge(pbox)
    if vor + nach < minimum:
        fehlt = minimum - (vor + nach)
        dazu = min(fehlt / 2, vor0 - vor)
        vor += dazu
        nach = min(nach0, nach + fehlt - dazu)
        vor = min(vor0, vor + max(0.0, minimum - vor - nach))
        if vor + nach < minimum - 1e-6:
            return vor0, nach0, None
        gruende.append("room for the pit boxes")
    return round(vor, 1), round(nach, 1), ", ".join(gruende)


#: Höchstens so viele zusätzliche Durchläufe, um die Boxengasse vor faltenden Kurven enden zu lassen
BOX_FALTUNG_DURCHLAEUFE = 3


def querprofil_berechnen(ml, param, kurven):
    """Querprofil der Strecke. Faltet die Boxengasse in einer Kurve auf ihrer Seite (Außenrand über
    ``BOX_FALTUNG_ANTEIL`` des Radius, Spa: Ausfahrt hinter La Source), wird mit Ein-/Ausfahrt vor dieser Stelle
    (``boxen_begrenzen``, Grund „tight corner on the pit side“) neu gerechnet, bis sie nicht mehr faltet."""
    import copy
    pbox0 = copy.deepcopy(param.get("boxengasse"))
    eng = None
    for _ in range(BOX_FALTUNG_DURCHLAEUFE + 1):
        qp = _querprofil_einmal(ml, param, kurven, eng)
        faltet = (qp.box or {}).pop("faltet", None) if qp.box else None
        if faltet is None or not np.any(faltet):
            if eng is not None and "tight corner" in str(qp.box.get("begrenzt") or ""):
                qp.warnungen.append("Pit lane shortened before a tight corner on the pit side, where it would fold: entry "
                                    "%.0f m before the line instead of %.0f m, exit %.0f m after instead of %.0f m"
                                    % (qp.box["einfahrt_vor_start_m"], pbox0["einfahrt_vor_start_m"],
                                       qp.box["ausfahrt_nach_start_m"], pbox0["ausfahrt_nach_start_m"]))
            return qp
        neu = faltet if eng is None else (eng | faltet)
        if eng is not None and np.array_equal(neu, eng):
            return qp
        eng = neu
        param["boxengasse"] = copy.deepcopy(pbox0)        # Kürzungen des Durchlaufs (Übergänge) neu ableiten
    return qp


def _querprofil_einmal(ml, param, kurven, _eng=None):
    st = ml.ref
    n = st.anzahl
    ds = ml.ds
    L = ml.laenge
    warnungen = []
    pr, pg, pk, pb, pbox = (param["randstein"], param["gruenstreifen"], param["kiesbett"],
                           param["barriere"], param["boxengasse"])

    # ---- freier Platz je Seite
    # Brücken (docs/bruecken.md): der Ast über bzw. unter einer Kreuzung begrenzt den Seitenraum nicht
    from . import kreuzung
    rand = kreuzung.RAND_M
    kreuzungen = kreuzung.kreuzungen(ml, param)
    ueber = [((kr["zone_oben"][0] - rand, kr["zone_oben"][1] + rand), (kr["zone_unten"][0] - rand, kr["zone_unten"][1] + rand))
             for kr in kreuzungen if kr["ok"] and kr["zone_oben"] and kr["zone_unten"]]
    # B2: auf der Brücke schmaler Querschnitt (Barriere bei schulter_m, davor/danach mit verjuengung auslaufend)
    bruecke_kappe, auf_bruecke = kreuzung.kappe_oben(ml, kreuzungen, param)
    fl, fr, gl, gr = freiraum(ml, max_abstand=2 * (pb["abstand"] + 40.0), ignorieren=ueber)
    frei, frei_offen = {}, {}
    for (name, vz), D, wg in ((SEITEN[0], fl, gl), (SEITEN[1], fr, gr)):
        w = st.wl if vz > 0 else st.wr
        e = np.where(np.isfinite(D), (D - w - wg) / 2.0 - pb["luecke_m"] / 2.0, np.inf)
        innen = vz * st.kappa > 0
        with np.errstate(divide="ignore"):
            grenze = np.where(innen, 0.85 / np.abs(st.kappa) - w, np.inf)
        e = np.minimum(e, grenze)
        frei[name] = e
        # ohne Barriere (Forum 7.12.2026, Haarnadel): Ausläufe benachbarter Äste stoßen fast aneinander (schmale Fuge
        # für die Grundfläche, falls die Äste verschieden hoch liegen), Innenseite enger Kurven bis nah an den Mittelpunkt
        e_offen = np.where(np.isfinite(D), (D - w - wg) / 2.0 - LUECKE_OFFEN_M / 2.0, np.inf)
        with np.errstate(divide="ignore"):
            grenze_offen = np.where(innen, GRENZE_OFFEN / np.abs(st.kappa) - w, np.inf)
        frei_offen[name] = np.minimum(e_offen, grenze_offen)

    # ---- Randsteine und Kiesbetten aus den Kurven
    kerb = {name: np.zeros(n) for name, _ in SEITEN}
    kies = {name: np.zeros(n, dtype=bool) for name, _ in SEITEN}
    vor, nach, anach = (int(round(pr[k] / ds)) for k in ("vorlauf_m", "nachlauf_m", "aussen_nachlauf_m"))
    from . import kurven_einzeln
    je_kurve = kurven_einzeln.zuordnen(kurven, (param.get("kurven") or {}).get("einzeln"), ds, ml.laenge)
    for i_kv, kv in enumerate(kurven):
        eigen = je_kurve.get(i_kv) or {}
        a, e, sch = kv["i_anfang"], kv["i_ende"], kv["i_scheitel"]
        if e < a:
            e += n
        if sch < a:
            sch += n
        kmax = 1.0 / kv["min_radius_m"]
        innen = "links" if kv["richtung"] == "links" else "rechts"
        aussen = "rechts" if innen == "links" else "links"
        rs = eigen.get("randstein", "auto")              # kurven.einzeln: Randsteine dieser Kurve
        if rs in ("beide", "innen") or (rs == "auto" and kmax > pr["kruemmung_schwelle"]):
            kerb[innen] = np.maximum(kerb[innen], _maske_bereich(n, a - vor, e + nach))
        if rs in ("beide", "aussen") or (rs == "auto" and kmax > pr["kruemmung_schwelle"]):
            kerb[aussen] = np.maximum(kerb[aussen], _maske_bereich(n, sch, e + anach))
        kb = eigen.get("kiesbett", "auto")
        if kb == "an" or (kb == "auto" and pk.get("aktiv", True) and kmax > pk["kruemmung_schwelle"]):
            kies[aussen] |= _maske_bereich(n, sch - int(round(pk["vorlauf_m"] / ds)),
                                           e + int(round(pk["nachlauf_m"] / ds)))
    rampe = max(1, int(round(pr["rampe_m"] / ds)))
    abschnitte = _abschnitte(ml, param)
    for name in kerb:
        eigene = _ueberschreiben(kerb[name] * pr["breite"], abschnitte[name], "randstein_breite")
        if eigene is None:
            kerb[name] = pr["breite"] * np.clip(periodisch_mittel(kerb[name], rampe), 0, 1)
        else:                                   # eigene Randsteinbreite (0 = keiner), Übergang wie die Automatik
            kerb[name] = np.maximum(periodisch_mittel(eigene, rampe), 0)
        for maske, ab in abschnitte[name]:
            if ab.get("auslauf") is not None:
                kies[name][maske] = ab["auslauf"] == "kies"
    asphalt = {name: np.zeros(n, dtype=bool) for name, _ in SEITEN}
    kunstrasen = {name: np.zeros(n, dtype=bool) for name, _ in SEITEN}
    for name in asphalt:
        for maske, ab in abschnitte[name]:
            if ab.get("auslauf") is not None:
                asphalt[name][maske] = ab["auslauf"] == "asphalt"
                kunstrasen[name][maske] = ab["auslauf"] == "kunstrasen"

    # ---- Boxengasse (Lage relativ zur Start-Ziel-Linie s = 0)
    keil = {name: np.zeros(n) for name, _ in SEITEN}
    boxb = {name: np.zeros(n) for name, _ in SEITEN}
    box_bereich = np.zeros(n, dtype=bool)
    pit_exit_surface_mask = np.zeros(n, dtype=bool)
    pit_entry_surface_mask = np.zeros(n, dtype=bool)
    garage = np.zeros(n, dtype=bool)          # Stationen neben dem Garagengebäude
    garage_gewicht = np.zeros(n)              # 1 am Gebäude, über 20 m auf 0 (Barriere dahinter)
    box_info = None
    if pbox.get("aktiv"):
        seite = pbox["seite"]
        vz_box = 1.0 if seite == "links" else -1.0
        vor, nach, _grund = boxen_begrenzen(pbox, st.s, ml.bank, L, _eng)
        s_ein = (L - vor) % L
        U = vor + nach
        if not 0 < U < L:
            raise ValueError("Pit lane must be shorter than one lap")
        abstand_vorgabe = float(pbox.get("abstand_fahrbahn", 0.0))
        uebergaenge = boxen_uebergaenge(pbox, U)
        if uebergaenge["verkuerzt"]:
            # kurze Gasse: kürzere Übergänge und schmalerer Grünstreifen (A/B); in die Parameter zurückschreiben, damit
            # Geometrie, Logik und Boxenplätze dieselben Werte nehmen
            for key in ("anlauf_m", "uebergang_m", "abstand_fahrbahn"):
                pbox[key] = uebergaenge[key]
        an, ue = pbox["anlauf_m"], pbox["uebergang_m"]
        if U < 2 * (an + ue) + 20:
            raise ValueError("Pit lane too short: entry and exit (%.0f m) need at least %.0f m"
                             % (U, boxen_mindestlaenge(pbox)))
        verlauf = abstand_verlauf(pbox)
        if verlauf is not None:
            # kurze Gasse: den Verlauf im selben Verhältnis verkleinern wie den festen Grünstreifen
            skala = pbox["abstand_fahrbahn"] / abstand_vorgabe if abstand_vorgabe > 0 else 1.0

        def luecke(uu):
            """Grünstreifen an den Stationen ``uu``: fest (bitgleich wie vorher) oder aus ``boxengasse.verlauf``."""
            if verlauf is None:
                return pbox["abstand_fahrbahn"]
            return _pchip(uu, verlauf[0], verlauf[1] * skala)
        u = np.mod(st.s - s_ein, L)
        box_bereich = u < U
        v = U - u                                      # Restweg bis zum Ende
        width = float(pbox["breite"])
        breite = width * np.where(box_bereich, np.minimum(_glatt01(u / an), _glatt01(v / an)), 0)
        entry_boundary_length = max(float(pbox.get("pit_entry_boundary_m", 120.0)), 0.0)
        entry_start_u = an - entry_boundary_length
        entry_surface_start_u = entry_start_u - PIT_AUSFAHRT_NACHLAUF_M
        entry_u = np.where(u >= L + min(0.0, entry_surface_start_u), u - L, u)
        # Reverse the exit's paved approach and give it a continuous width
        # through both the white line start and the nominal pit entry.
        entry_surface = (entry_u >= min(0.0, entry_surface_start_u)) & (entry_u <= an)
        entry_stations = entry_u[entry_surface]
        entry_fade = _glatt01((entry_stations - entry_surface_start_u) / PIT_AUSFAHRT_NACHLAUF_M)
        breite[entry_surface] = (
            PIT_AUSFAHRT_MIN_BREITE_M * entry_fade
            + (width - PIT_AUSFAHRT_MIN_BREITE_M) * _glatt01(entry_stations / an)
        )
        pit_entry_surface_mask = entry_surface
        k_ein = _pit_boundary_profile(entry_u, entry_start_u, an)
        k_aus = _glatt01((v - an) / ue)
        keil[seite] = np.where(box_bereich, luecke(u) * np.minimum(k_ein, k_aus), 0)
        keil[seite][entry_surface] = luecke(entry_u[entry_surface]) * k_ein[entry_surface]

        release = float(pbox.get("limiter_release_m", an))
        boundary_start_u = max(0.0, U - release)
        # Tempolimit frei (29.11.2026), aber sinnvoll begrenzt (Nutzer: „Grenzen viel zu weit“): Alle Boxen und Garagen
        # liegen im Limit (Boxenstopp-Zone show_pitstop_zone = Limit), je LIMITER_BOX_ABSTAND_M Luft. Beginn außerdem nie
        # vor der weißen Einfahrtslinie (Anker spiel_welt._box_abbildung), Ende höchstens am Ende der Gasse.
        us_box, gu_box = boxen_u(pbox, U), garagen_u(pbox, U)
        box_anfang_u = gu_box[0] if gu_box else float(us_box[0] - pbox["box_abstand_m"] / 2)
        box_ende_u = gu_box[1] if gu_box else float(us_box[-1] + pbox["box_abstand_m"] / 2)
        ende_min_u = min(U, box_ende_u + LIMITER_BOX_ABSTAND_M)
        limiter_ende_verschoben = max(0.0, ende_min_u - boundary_start_u)
        boundary_start_u = max(boundary_start_u, ende_min_u)
        start_max_u = max(entry_start_u, min(box_anfang_u - LIMITER_BOX_ABSTAND_M,
                                             boundary_start_u - LIMITER_MIN_LAENGE_M))
        limiter_soll = float(pbox["limiter_start_m"]) if pbox.get("limiter_start_m") is not None else float(an)
        limiter_start_u = max(entry_start_u, min(limiter_soll, start_max_u))
        boundary_length = float(pbox.get("pit_exit_boundary_m", release + an + 40.0))
        boundary_end_u = min(boundary_start_u + boundary_length, L - 1.0)
        # Ausfahrtslinie endet wie die Spur ≥ PIT_AUSFAHRT_VOR_KURVE_M vor der nächsten Kurve, aber nie vor dem Ende der Gasse
        # (29.11.2026: PR #9 verlängerte die Mündung um 90 m, auf kurzen Geraden bis in den Bremsbereich)
        boundary_soll_u = boundary_end_u
        boundary_end_u = max(min(U, boundary_end_u), min(boundary_end_u, U + ausfahrt_spur_frei(L, kurven, ds, s_ein + U, L)))
        merge_length = ausfahrt_spur_frei(L, kurven, ds, s_ein + boundary_end_u,
                                          max(float(pbox.get("ausfahrt_spur_m", 0.0)), 0.0))
        merge_end_u = min(max(U, boundary_end_u + merge_length), L - 0.25)
        strip_end_u = min(merge_end_u, boundary_end_u + PIT_AUSFAHRT_STREIFEN_M)
        surface_end_u = min(strip_end_u + PIT_AUSFAHRT_NACHLAUF_M, L - 0.1)
        pit_exit_surface_mask = (u >= boundary_start_u) & (u <= surface_end_u)
        if boundary_end_u > boundary_start_u:
            exit_gap_start_u = min(boundary_start_u, U - an - ue)
            exit_gap_approach = (u >= exit_gap_start_u) & (u < boundary_start_u)
            keil[seite][exit_gap_approach] = luecke(u[exit_gap_approach])
            boundary_zone = (u >= boundary_start_u) & (u <= boundary_end_u)
            keil[seite][boundary_zone] = luecke(u[boundary_zone]) * _pit_boundary_profile(
                u[boundary_zone], boundary_end_u, boundary_start_u
            )
            after_boundary = (u > boundary_end_u) & (u <= max(U, merge_end_u))
            keil[seite][after_boundary] = 0.0

        # Keep at least a 5 m pit surface through the boundary and taper the
        # extra asphalt strip after the AI has reached the racing line.
        exit_ramp = box_bereich & (u >= U - an)
        breite[exit_ramp] = (
            PIT_AUSFAHRT_MIN_BREITE_M
            + max(0.0, width - PIT_AUSFAHRT_MIN_BREITE_M)
            * _glatt01((U - u[exit_ramp]) / max(an, 1e-9))
        )
        exit_surface = (u >= U) & (u <= surface_end_u)
        if np.any(exit_surface):
            exit_fade = _glatt01(
                (u[exit_surface] - strip_end_u) / max(surface_end_u - strip_end_u, 1e-9)
            )
            breite[exit_surface] = PIT_AUSFAHRT_MIN_BREITE_M * (1.0 - exit_fade)
        boxb[seite] = breite
        # BO-09: Außenrand der Gasse gegen den Kurvenradius auf der Boxenseite (Seitenband faltet sonst)
        w_box = st.wl if vz_box > 0 else st.wr
        innen_box = (vz_box * st.kappa > 0) & ((breite > 0) | (keil[seite] > 0))
        anteil = np.where(innen_box, (w_box + keil[seite] + breite) * np.abs(st.kappa), 0.0)
        i_f = int(np.argmax(anteil))
        faltung = {"anteil": float(anteil[i_f]), "s_m": float(st.s[i_f]),
                   "radius_m": float(1.0 / max(abs(float(st.kappa[i_f])), 1e-9)),
                   "aussenrand_m": float(w_box[i_f] + keil[seite][i_f] + breite[i_f])}
        # Spa 8.12.2026: faltet die Gasse selbst (u < U, mit Breite), verdrehen sich ihre TrackSpace-Volumen, ein KI-Tor
        # liegt außerhalb (ZO-06) und das Spiel stürzt beim Laden ab → querprofil_berechnen kürzt davor
        box_faltet = box_bereich & (breite > 0) & (anteil > BOX_FALTUNG_ANTEIL)
        kerb[seite] = np.where(box_bereich, 0.0, kerb[seite])
        kerb[seite][entry_surface] = 0.0
        kerb[seite][exit_surface] = 0.0
        kies[seite] &= ~box_bereich
        kies[seite][entry_surface] = False
        kies[seite][exit_surface] = False
        asphalt[seite] &= ~box_bereich
        kunstrasen[seite] &= ~box_bereich
        asphalt[seite][entry_surface] = False
        asphalt[seite][exit_surface] = False
        gu = garagen_u(pbox, U)
        if gu is not None:
            garage = box_bereich & (u >= gu[0]) & (u <= gu[1])
            ausserhalb = np.maximum(gu[0] - u, u - gu[1])
            garage_gewicht = np.where(box_bereich, np.clip(1 - ausserhalb / 20.0, 0, 1), 0)
        box_info = {"faltet": box_faltet, "seite": seite, "s_einfahrt": float(s_ein), "laenge_entlang_strecke": float(U), "begrenzt": _grund, "einfahrt_vor_start_m": vor, "ausfahrt_nach_start_m": nach,
                    "uebergaenge_verkuerzt": uebergaenge["verkuerzt"],
                    "pit_entry_boundary_start_u": float(entry_start_u),
                    "pit_entry_boundary_end_u": float(an),
                    "pit_exit_boundary_start_u": float(boundary_start_u),
                    "pit_exit_boundary_end_u": float(boundary_end_u),
                    "pit_exit_boundary_gekuerzt_m": float(max(0.0, boundary_soll_u - boundary_end_u)),
                    "faltung": faltung, "verlauf": verlauf is not None,
                    "limiter_start_u": float(limiter_start_u),
                    "limiter_start_verschoben_m": float(limiter_start_u - limiter_soll),
                    "limiter_ende_verschoben_m": float(limiter_ende_verschoben),
                    # Spielraum der beiden Linien (u ab Beginn der Einfahrt) für die Anzeige im Editor
                    "limit_start_bereich": [float(entry_start_u), float(start_max_u)],
                    "limit_ende_bereich": [float(ende_min_u), float(U)],
                    "pit_exit_merge_end_u": float(merge_end_u),
                    "pit_exit_surface_end_u": float(surface_end_u),
                    "u": u, "bereich": box_bereich, "garagen_u": gu}

    # ---- Randwinkel: Höhenänderung je Meter nach außen, je Seite; ohne Eintrag bleibt der Rand waagerecht
    rand = {}
    for name, vz in SEITEN:
        werte = np.zeros(n)
        for maske, ab in abschnitte[name]:
            w = ab.get("rand_neigung")
            if w == "strecke":
                werte[maske] = (vz * np.tan(ml.bank))[maske]     # gleiche Ebene wie die Fahrbahn
            elif w is not None:
                werte[maske] = math.tan(math.radians(float(w)))
        if np.any(werte):
            rand[name] = periodisch_mittel(werte, rampe)
    if rand:
        ml.rand_setzen(rand.get("links", np.zeros(n)), rand.get("rechts", np.zeros(n)),
                       float((param.get("seitenraum") or {}).get("rand_breite_m", 12.0)))

    # ---- Abstände und Bänder
    seiten = {}
    for name, vz in SEITEN:
        e_bar = np.full(n, float(pb["abstand"]))
        eigene = _ueberschreiben(e_bar, abschnitte[name], "barriere_abstand")
        if eigene is not None:
            e_bar = eigene
        verfuegbar = frei[name]
        eng = verfuegbar < pb["mindestabstand"]
        if np.any(eng):
            warnungen.append("%s: less than %.1f m of space to the next part of the track at %d "
                             "stations (barrier set to minimum distance)"
                             % (name, pb["mindestabstand"], int(eng.sum())))
        # Keine Barriere je Abschnitt (I8-10, Issue #8): offener Innenraum, Auslauf bis zum Gelände; Kollision entfällt mit
        ohne = np.zeros(n, dtype=bool)
        for maske, ab in abschnitte[name]:
            if ab.get("barriere") is False:
                ohne |= maske
            elif ab.get("barriere_art") == FANGZAUN_AUF_MAUER or _vorbarriere(ab)[0] in VORBARRIERE_TIEFEN_M:
                ohne &= ~maske
        if auf_bruecke is not None:
            ohne &= bruecke_kappe > float(pb["abstand"])      # auf der Brücke und im Übergang immer eine Barriere
        art = np.zeros(n, dtype=np.int16)            # I8-15: Barrierenart je Station (Index in BARRIERENARTEN)
        for maske, ab in abschnitte[name]:
            if ab.get("barriere_art"):
                art[maske] = BARRIERENARTEN.index(ab["barriere_art"])
        vor_art = np.zeros(n, np.int16)
        vor_abstand = np.full(n, np.nan)
        tiefe = np.zeros(n)
        luecke = np.full(n, VORBARRIERE_LUECKE_M)
        for maske, ab in abschnitte[name]:
            kind, abstand = _vorbarriere(ab)
            if kind == "keine":
                vor_art[maske] = 0
            elif kind is not None:
                vor_art[maske] = BARRIERENARTEN.index(kind)
                vor_abstand[maske] = abstand
                tiefe[maske] = VORBARRIERE_TIEFEN_M[kind]
                luecke[maske] = ab.get("vorbarriere_luecke") if ab.get("vorbarriere_luecke") is not None else VORBARRIERE_LUECKE_M
        wandabstand = tiefe + luecke
        alleinstehend = [BARRIERENARTEN.index(kind) for kind in VORBARRIERE_TIEFEN_M]
        vorwand = (vor_art > 0) & ~ohne & ~np.isin(art, alleinstehend)
        fangzaun_auf_mauer = BARRIERENARTEN.index(FANGZAUN_AUF_MAUER)
        art = np.where(vorwand & (art == BARRIERENARTEN.index("fangzaun")), fangzaun_auf_mauer, art)
        mauerhoehe = _werte(n, pb["hoehe"], abschnitte[name], "barriere_hoehe")
        mauerhoehe = np.where(art == fangzaun_auf_mauer, mauerhoehe, pb["hoehe"])
        e_bar = np.where(vorwand, vor_abstand + wandabstand, e_bar)
        gewuenscht = e_bar.copy()
        e_bar = np.minimum(e_bar, np.maximum(verfuegbar, pb["mindestabstand"]))
        gekappt = (gewuenscht - e_bar > 5.0) & ~ohne & (eigene is not None)
        if np.any(gekappt):
            # z. B. Innenseite enger Kurven: die Freiraumprüfung trifft die Gegenseite derselben Kurve
            warnungen.append("%s: barrier distance reduced at %d stations (down to %.1f m instead of %.0f m) because the "
                             "next part of the track is closer – set no barrier there for an open area"
                             % (name, int(gekappt.sum()), float(e_bar[gekappt].min()), float(gewuenscht[gekappt].max())))
        h = int(round(15.0 / ds))
        e_glatt = periodisch_mittel(periodisch_minimum(e_bar, h), h)
        if np.any(ohne):
            # offener Auslauf: bis an den Auslauf des Nachbarasts, nur leicht geglättet (das Minimum über 15 m ließ in
            # Haarnadeln eine Zunge frei); Barrierenabstand als Wunschbreite bleibt die Obergrenze
            h_o = max(1, int(round(GLAETTUNG_OFFEN_M / ds)))
            e_off = np.minimum(gewuenscht, np.maximum(frei_offen[name], pb["mindestabstand"]))
            e_off = np.minimum(periodisch_mittel(periodisch_minimum(e_off, h_o), h_o), np.maximum(frei_offen[name], 0.0))
            e_glatt = np.where(ohne, e_off, e_glatt)
        e_bar = e_glatt
        e_bar = np.where(vorwand, np.maximum(e_bar, np.minimum(gewuenscht, verfuegbar)), e_bar)
        if bruecke_kappe is not None:
            e_bar = np.minimum(e_bar, bruecke_kappe)
        e1 = keil[name]
        e2 = e1 + boxb[name]
        if pbox.get("aktiv") and name == pbox["seite"]:
            noetig = np.where(box_bereich, e2 + pbox["hinter_box_m"]
                              + garage_gewicht * pbox.get("gebaeude_tiefe_m", 0.0), 0)
            if np.any(noetig > verfuegbar + 1e-6):
                warnungen.append("Pit lane: not enough space beside the track at %d stations (may overlap another part "
                                 "of the track)"
                                 % int(np.sum(noetig > verfuegbar + 1e-6)))
            e_bar = np.maximum(e_bar, noetig)
        k = np.minimum(kerb[name], np.maximum(e_bar - e2, 0))
        # Randsteinarten (25.11.2026): abgesenkter Randstein als äußerer Teil des Randsteinbands, Profilhöhe je Station
        rs_param = param["randstein"]
        tief_b = _werte(n, rs_param.get("tief_breite_m", 0.0), abschnitte[name], "tief_breite")
        tief_t = _werte(n, rs_param.get("tief_m", 0.05), abschnitte[name], "tief_tiefe")
        hoehe = _werte(n, rs_param.get("profil_hoehe_m", 0.0), abschnitte[name], "randstein_hoehe")
        if pbox.get("aktiv") and name == pbox["seite"]:
            tief_b = np.where(box_bereich, 0.0, tief_b)
        tief_b = periodisch_mittel(tief_b, rampe)
        tief_b = np.minimum(tief_b, np.maximum(e_bar - e2 - k, 0))
        # Reste der Glättung unter 5 mm weg: sonst hauchdünne Teilstreifen, deren Zwischenpunkte beim Verschweißen
        # zusammenfallen (nichtmannigfaltige Kanten)
        k = np.where(k < 0.005, 0.0, k)
        tief_b = np.where(tief_b < 0.005, 0.0, tief_b)
        e3 = e2 + k + tief_b
        gruen = _ueberschreiben(np.full(n, float(pg["breite"])), abschnitte[name], "gruenstreifen_breite")
        if gruen is not None:
            gruen = periodisch_mittel(gruen, rampe)
        g = np.minimum(pg["breite"] if gruen is None else gruen, np.maximum(e_bar - e3, 0))
        boden = garage if (pbox.get("aktiv") and name == pbox["seite"]) else np.zeros(n, dtype=bool)
        if boden.any():                         # Garagenboden hinter der Boxengasse (Boxenasphalt)
            g = np.where(boden, pbox["gebaeude_tiefe_m"], g)
        e4 = e3 + g
        e5 = np.maximum(e_bar, e4)
        front_limit = e5 - wandabstand
        verschoben = vorwand & (vor_abstand > front_limit + 0.05)
        vor_abstand = np.minimum(vor_abstand, front_limit)
        mindestabstand = e2
        if pbox.get("aktiv") and name == pbox["seite"]:
            mindestabstand = mindestabstand + garage_gewicht * pbox.get("gebaeude_tiefe_m", 0.0)
        passt = vorwand & (vor_abstand >= mindestabstand)
        if np.any(verschoben) or np.any(vorwand & ~passt):
            warnungen.append("%s: front barrier moved inward at %d stations and omitted at %d stations "
                             "to fit between the road or pit lane and the backing barrier"
                             % (name, int((verschoben & passt).sum()), int((vorwand & ~passt).sum())))
        e = np.column_stack([np.zeros(n), e1, e2, e3, e4, e5])
        band = np.zeros((n, 5), dtype=np.int16)
        band[:, 0] = OBERFLAECHE["gras"]
        band[:, 1] = OBERFLAECHE["boxengasse"]
        band[:, 2] = OBERFLAECHE["randstein"]
        band[:, 3] = np.where(boden, OBERFLAECHE["boxengasse"], OBERFLAECHE["gras"])
        band[:, 4] = np.where(asphalt[name], OBERFLAECHE["auslauf"],
                              np.where(kies[name], OBERFLAECHE["kies"], OBERFLAECHE["gras"]))
        band[:, 4] = np.where(kunstrasen[name], OBERFLAECHE["kunstrasen"], band[:, 4])
        if auf_bruecke is not None:                    # auf der Brücke Asphalt bis zur Barriere
            band[auf_bruecke, 3] = OBERFLAECHE["auslauf"]
            band[auf_bruecke, 4] = OBERFLAECHE["auslauf"]
        rs_klasse = _randstein_klassen(k, ds, rs_param)
        band[:, 2] = rs_klasse
        if pbox.get("aktiv") and name == pbox["seite"]:
            # Pave the separator through the entry and exit transitions so
            # the pit-lane asphalt remains connected to the main track.
            band[pit_entry_surface_mask, 0] = OBERFLAECHE["boxengasse"]
            band[pit_exit_surface_mask, 0] = OBERFLAECHE["boxengasse"]
        seiten[name] = {"e": e, "band": band, "frei": verfuegbar, "kies": kies[name], "barriere": ~ohne,
                        "barriere_art": np.where(ohne, 0, art).astype(np.int16),
                        "barriere_hoehe": mauerhoehe,
                        "vorbarriere_art": np.where(passt, vor_art, 0),
                        "vorbarriere_abstand": np.where(passt, vor_abstand, np.nan),
                        "teile": np.column_stack([k, tief_b, hoehe, tief_t]), "rs_klasse": rs_klasse,
                        "randstein": k, "wulst": _wulst_werte(param, abschnitte[name], n,
                                                              box_bereich if (pbox.get("aktiv") and name == pbox["seite"])
                                                              else None)}

    mauer = np.full(n, np.nan)
    if pbox.get("aktiv"):
        e1 = seiten[pbox["seite"]]["e"][:, 1]
        abst = e1 - pbox["mauer_abstand_m"]
        mauer = np.where(box_bereich & (abst > pg["breite"] * 0.5 + 1.0), abst, np.nan)
    pit_height = None
    if pbox.get("aktiv"):
        side = pbox["seite"]
        height = _werte(n, pbox["mauer_hoehe"], abschnitte[side], "barriere_hoehe")
        pit_height = np.where(seiten[side]["barriere_art"] == BARRIERENARTEN.index(FANGZAUN_AUF_MAUER),
                              height, pbox["mauer_hoehe"])
    qp = Querprofil(s=st.s, ds=ds, seiten=seiten, boxenmauer=mauer, box=box_info, warnungen=warnungen,
                    boxenmauer_hoehe=pit_height,
                    auf_bruecke=auf_bruecke)
    qp.wulst = wulst_stuecke(qp, param, L)
    weg = sum(1 for w in qp.wulst if w.get("kein_platz"))
    if weg:
        warnungen.append("Sausage kerbs: %d pieces left out (no room before the barrier)" % weg)
    qp.wulst = [w for w in qp.wulst if not w.get("kein_platz")]
    return qp


# ------------------------------------------------------------------ Randsteinarten (25.11.2026, docs/kerbtypen.md)
#: Länge der Anfangs- und Endstücke (eine Musterlänge des Randsteins, Portimão 3,4 m)
RANDSTEIN_ENDE_M = 3.4


def _vorbarriere(abschnitt):
    art = abschnitt.get("vorbarriere_art")
    if art is not None:
        return art, abschnitt.get("vorbarriere_abstand")
    abstand = abschnitt.get("tecpro_abstand")
    return ("tecpro", abstand) if abstand is not None else (None, None)


def _werte(n, standard, abschnitte, feld):
    """Je Station der Wert aus den Seitenraum-Abschnitten (späterer gewinnt), sonst ``standard``."""
    werte = np.full(n, float(standard or 0.0))
    for maske, ab in abschnitte:
        if ab.get(feld) is not None:
            werte[maske] = float(ab[feld])
    return werte


def _randstein_klassen(k, ds, rs_param):
    """Oberflächenklasse des Randsteins je Station: Anfangs- und Endstück an den Enden jedes Randsteins (weiß,
    abgerundet), dazwischen das rot-weiße Mittelstück. Ohne ``enden`` überall das Mittelstück."""
    from .mittellinie import laeufe
    n = len(k)
    klasse = np.full(n, OBERFLAECHE["randstein"], np.int16)
    if not rs_param.get("enden", True):
        return klasse
    laenge = max(1, int(round(RANDSTEIN_ENDE_M / ds)))
    for a, e in laeufe(k > 0.05):
        if e - a >= n:                    # Randstein rundum: keine Enden
            continue
        stueck = min(laenge, max(1, (e - a) // 2))
        klasse[np.arange(a, a + stueck) % n] = OBERFLAECHE["randstein_anfang"]
        klasse[np.arange(e - stueck, e) % n] = OBERFLAECHE["randstein_ende"]
    return klasse


# ------------------------------------------------------------------ Wulstrandsteine (Sausage Kerbs)
def _wulst_werte(param, abschnitte, n, box_bereich):
    """Je Station Höhe (0 = keiner), Breite und Abstand hinter dem Randstein aus den Seitenraum-Abschnitten."""
    pw = param.get("wulst") or {}
    hoehe = np.zeros(n)
    breite = np.full(n, float(pw.get("breite_m", 0.6)))
    abstand = np.full(n, float(pw.get("abstand_m", 0.1)))
    stueck = np.full(n, float(pw.get("stueck_m", 4.0)))
    luecke = np.full(n, float(pw.get("luecke_m", 0.0)))
    for maske, ab in abschnitte:
        for feld, ziel in (("wulst_hoehe", hoehe), ("wulst_breite", breite), ("wulst_abstand", abstand),
                           ("wulst_stueck", stueck), ("wulst_luecke", luecke)):
            if ab.get(feld) is not None:
                ziel[maske] = float(ab[feld])
    if box_bereich is not None:
        hoehe[box_bereich] = 0.0
    return {"hoehe": hoehe, "breite": breite, "abstand": abstand, "stueck": stueck, "luecke": luecke}


def wulst_stuecke(qp, param, laenge):
    """Stücke der Wulstrandsteine: je zusammenhängendem Bereich mit Höhe > 0 Stücke von ``stueck_m`` mit
    ``luecke_m`` dazwischen (je Abschnitt ``wulst_stueck``/``wulst_luecke``). Rückgabe [{"seite", "s0", "s1",
    "innen_m" (ab Fahrbahnrand), "breite_m", "hoehe_m", "rampe_anfang", "rampe_ende"}]. Ohne Lücke stoßen die Stücke
    aneinander und laufen nur am Anfang und Ende des Bereichs schräg aus (durchgehender Wulst, Standard seit
    25.11.2026). Stücke ohne Platz vor der Barriere sind mit ``kein_platz`` markiert."""
    from .mittellinie import laeufe
    n, ds = len(qp.s), qp.ds
    erg = []
    for name, _ in SEITEN:
        seite = qp.seiten[name]
        w = seite["wulst"]
        for a, e in laeufe(w["hoehe"] > 1e-6):
            s_a, s_e = a * ds, e * ds
            s0 = s_a
            while s0 < s_e - 0.5:
                j = int(round(s0 / ds)) % n
                stueck = max(float(w["stueck"][j]), 0.5)
                luecke = max(float(w["luecke"][j]), 0.0)
                s1 = min(s0 + stueck, s_e)
                if s_e - s1 < 0.5:                      # kein Reststück unter 0,5 m
                    s1 = s_e
                i = int(round((s0 + s1) / 2 / ds)) % n
                innen = float(seite["e"][i, 3] + w["abstand"][i])
                breite, hoehe = float(w["breite"][i]), float(w["hoehe"][i])
                stueck_info = {"seite": name, "s0": float(s0), "s1": float(s1), "innen_m": innen, "breite_m": breite,
                               "hoehe_m": hoehe, "rampe_anfang": luecke > 0 or s0 <= s_a + 1e-9,
                               "rampe_ende": luecke > 0 or s1 >= s_e - 1e-9}
                if innen + breite > float(seite["e"][i, 5]) - 0.3 or innen < 0:
                    stueck_info["kein_platz"] = True
                erg.append(stueck_info)
                s0 = s1 + luecke
    return erg


def wulst_profil(t, hoehe):
    """Querprofil eines Wulsts: gerundet (sin^0,7), 0 an beiden Kanten; ``t`` 0…1 über die Breite."""
    return hoehe * np.sin(np.pi * np.clip(t, 0.0, 1.0)) ** 0.7
