"""Dreiecksnetz der Strecke mit Oberflächenklassen; Export als OBJ, NPZ und JSON.

Bodenfläche: Je Station ein Querschnitt mit 14 seitlichen Stützabständen (von der rechten
Barriere bis zur linken Barriere), dazwischen 13 Bänder:
    rechts: Auslauf, Gras, Randstein, Boxengasse, Grünkeil | Randlinie, Asphalt,
    Randlinie | links: Grünkeil, Boxengasse, Randstein, Gras, Auslauf.
Jedes Band ist ein eigener Dreiecksstreifen (eigene Vertices, damit UVs je Oberfläche
passen). Bänder ohne Breite erzeugen nur entartete Dreiecke, die entfernt werden.
Die erste Station liegt auf der Start-Ziel-Linie, eine zweite bei s = Linienbreite; die
Fahrbahn dazwischen erhält die Oberfläche "linie". Die letzte Station wiederholt die erste
(Naht), damit die V-Koordinate stetig bleibt.

Wände: Barrieren links/rechts als Prisma (Innenseite, Oberseite, Außenseite), Boxenmauer
als Prisma mit Endkappen. Oberfläche "mauer".

UV: Fahrbahn u = 0 (rechter Rand) .. 1 (linker Rand), sonst u = Abstand vom Fahrbahnrand /
Texturlänge; v = s / Texturlänge (Randstein: eigene Länge). Normalen je Vertex
(flächengewichtet) – Dreiecke sind so orientiert, dass Bodenflächen nach oben zeigen.
"""

import json
import os

import numpy as np

from .definition import BARRIERENARTEN, FANGZAUN_AUF_MAUER, OBERFLAECHE, OBERFLAECHEN, achsen_matrix
from .mittellinie import laeufe

FARBEN = {  # nur für OBJ-Material und Vorschau
    "asphalt": (0.33, 0.33, 0.35), "randstein": (0.85, 0.15, 0.15), "gras": (0.35, 0.6, 0.3),
    "kies": (0.82, 0.74, 0.55), "mauer": (0.75, 0.75, 0.75), "boxengasse": (0.45, 0.45, 0.47),
    "linie": (0.95, 0.95, 0.95), "auslauf": (0.40, 0.40, 0.43), "startbox": (0.97, 0.97, 0.97),
    "gebaeude": (0.62, 0.62, 0.66), "wulst": (0.95, 0.80, 0.10), "randstein_anfang": (0.92, 0.92, 0.92),
    "randstein_ende": (0.92, 0.92, 0.92), "randstein_tief": (0.60, 0.15, 0.15), "kunstrasen": (0.25, 0.70, 0.30),
}
#: Wulstrandsteine: Punkte quer über das Profil, Längsschritt, Abstand über dem Boden (kein Z-Fighting)
WULST_QUER = 9
WULST_SCHRITT_M = 0.4
WULST_UEBER_BODEN_M = 0.01

#: Startboxen liegen so weit über dem Asphalt (eigene Klasse, nur sichtbar; kein Z-Fighting)
STARTBOX_HOEHE_M = 0.015


#: Startmarkierung im Rahmen des Startplatzes (x quer, links positiv, z längs, vorne positiv), bei allen Plätzen und
#: Strecken gleich (por_gridbox_a_01/_02, sin_gridbox_*): Rahmen um das Auto, 2,2 m breit, nach hinten dünn auslaufend,
#: dazu ein Querbalken. Der Platz (Gruppe GridWheelMarker) ist nicht die Fahrzeugmitte.
STARTBOX_FORM = ((-1.70, 0.30, -0.10, 0.10), (-0.25, 1.95, 0.40, 0.50), (1.80, 1.95, 0.00, 0.40),
                 (-0.25, -0.10, 0.10, 0.40), (-0.25, -0.20, -3.00, -0.10), (1.90, 1.95, -3.00, 0.00))
#: Mitte des Rahmens links vom Platz; der Platz rückt um diesen Wert nach rechts, damit das Auto mittig in der Reihe steht
STARTPLATZ_QUER_M = 0.85


def startbox_flaechen(param):
    """Rechtecke der Startboxen als (i, s0, s1, vz, d0, d1) – s ab Start-Ziel-Linie (negativ = dahinter), d quer zur
    Reihenmitte (positiv = links). Platzlage wie die Startplätze der Logik (``logik.py``, Startaufstellung)."""
    pg = param["startaufstellung"]
    if not pg.get("startboxen", True):
        return []
    rechtecke = []
    for i in range(int(pg["anzahl"])):
        ss = -pg["abstand_pole_m"] - i * pg["abstand_m"]
        vz = (1 if pg["pole_seite"] == "links" else -1) * (-1 if i % 2 else 1)
        for x0, x1, z0, z1 in STARTBOX_FORM:
            rechtecke.append((i, ss + z0, ss + z1, vz, x0 - STARTPLATZ_QUER_M, x1 - STARTPLATZ_QUER_M))
    return rechtecke


class Netz:
    """Sammelt Dreiecksstreifen; ``fertig()`` liefert die Arrays."""

    def __init__(self):
        self._v, self._uv, self._f, self._o, self._u, self._g = [], [], [], [], [], []
        self.nv = 0
        self.anzahl_dreiecke = 0
        self.entfernt = 0

    def streifen(self, A, B, uvA, uvB, oberflaeche, hinweis, maske=None, unsichtbar=None, ohne_grund=False,
                 indizes=False):
        """Quads (A_i, A_i+1, B_i, B_i+1). oberflaeche (m-1,), hinweis (m-1, 3) gewünschte Normale; ``maske`` (m-1,)
        bool: nur diese Abschnitte (None = alle); ``unsichtbar`` (m-1,) bool: nur Fahrphysik, keine Grafik (I8-15:
        Mauer hinter einer Modellreihe); ``ohne_grund``: gehört nicht zum Rand der Grundfläche (Brückenkörper, B3)."""
        A, B = np.asarray(A, float), np.asarray(B, float)
        m = len(A)
        if m < 2:
            return
        verts = np.vstack([A, B])
        ia = np.arange(m)
        ib = m + ia
        t = np.vstack([np.column_stack([ia[:-1], ia[1:], ib[:-1]]),
                       np.column_stack([ib[:-1], ia[1:], ib[1:]])])
        o = np.concatenate([oberflaeche, oberflaeche])
        u = np.zeros(m - 1, bool) if unsichtbar is None else np.asarray(unsichtbar, bool)
        u = np.concatenate([u, u])
        h = np.broadcast_to(np.asarray(hinweis, float), (m - 1, 3))
        h = np.vstack([h, h])
        p0, p1, p2 = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
        nrm = np.cross(p1 - p0, p2 - p0)
        flaeche = 0.5 * np.linalg.norm(nrm, axis=1)
        dreh = np.einsum("ij,ij->i", nrm, h) < 0
        t[dreh] = t[dreh][:, [0, 2, 1]]
        gut = flaeche > 1e-6
        self.entfernt += int((~gut).sum())
        if maske is not None:
            gut &= np.concatenate([maske, maske])
        self._v.append(verts)
        self._uv.append(np.vstack([uvA, uvB]))
        self._f.append(t[gut] + self.nv)
        self._o.append(o[gut])
        self._u.append(u[gut])
        self._g.append(np.full(int(gut.sum()), bool(ohne_grund)))
        self.nv += 2 * m
        index = self.anzahl_dreiecke
        self.anzahl_dreiecke += int(gut.sum())
        if indizes:
            return np.arange(index, self.anzahl_dreiecke), np.flatnonzero(gut) % (m - 1)

    def fertig(self):
        v = np.vstack(self._v)
        uv = np.vstack(self._uv)
        f = np.vstack(self._f).astype(np.int64)
        o = np.concatenate(self._o).astype(np.int16)
        u = np.concatenate(self._u).astype(bool)
        g = np.concatenate(self._g).astype(bool)
        # unbenutzte Vertices entfernen
        benutzt = np.zeros(len(v), bool)
        benutzt[f.ravel()] = True
        neu = np.cumsum(benutzt) - 1
        v, uv, f = v[benutzt], uv[benutzt], neu[f]
        fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        n = np.zeros_like(v)
        for k in range(3):
            np.add.at(n, f[:, k], fn)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        return {"vertices": v, "uv": uv, "normalen": n, "dreiecke": f, "oberflaeche": o, "unsichtbar": u,
                "ohne_grund": g,
                "entfernt_entartet": self.entfernt}


def _boxenmauer_abschnitte(P0, P1, H0, H1, logik, box):
    """Trim complete pit-wall bays and find ends where both cap triangles are clear."""
    if logik is None:
        return [(0, len(P0))]
    from .pruefregeln import mauer_auf_boxenlogik

    n = len(P0)
    v = np.vstack((P0, P1, H0, H1)).astype(np.float32).astype(np.float64)
    i = np.arange(n - 1)
    j = np.arange(n)
    faces = []
    for a, b in ((0, 2 * n), (2 * n, 3 * n), (n, 3 * n)):
        faces.extend((np.column_stack((i + a, i + a + 1, i + b)),
                      np.column_stack((i + b, i + a + 1, i + b + 1))))
    faces.extend((np.column_stack((j, j + n, j + 2 * n)),
                  np.column_stack((j + 2 * n, j + n, j + 3 * n))))
    triangles = np.vstack(faces)
    surfaces = np.full(len(triangles), OBERFLAECHE["mauer"])
    removed = np.zeros(len(triangles), bool)
    removed[mauer_auf_boxenlogik(v, triangles, surfaces, list(OBERFLAECHEN), logik, box)] = True
    clear = ~removed[:6 * (n - 1)].reshape(6, n - 1).any(axis=0)
    caps = ~removed[6 * (n - 1):].reshape(2, n).any(axis=0)
    runs = []
    changes = np.diff(np.r_[False, clear, False].astype(np.int8))
    for start, end in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)):
        ends = np.flatnonzero(caps[start:end + 1])
        if len(ends) > 1:
            runs.append((start + ends[0], start + ends[-1] + 1))
    return runs


def netz_erzeugen(ml, qp, param, pit_markierungen=None, *, werbung=False, logik=None):
    """Erzeugt das Netz der ganzen Strecke (interne Koordinaten)."""
    pg = param["geometrie"]
    L = ml.laenge
    m = max(16, int(round(L / pg["schritt_m"])))
    s = list(np.arange(m) * (L / m))
    lb = float(param["start_ziel"]["linienbreite"])
    if 0 < lb < s[1]:
        s.insert(1, lb)
    s_geo = np.array(s + [L])
    st = ml.stationen(s_geo)
    prof, mauer = qp.an(s_geo, L)
    M = len(s_geo)
    wl, wr = st.wl, st.wr
    lw = float(param["fahrbahn"].get("randlinie_breite", 0.0) or 0.0)
    if lw >= np.min(wl+wr)/2:
        raise ValueError("Edge lines are wider than the road")
    eR, eL = prof["rechts"]["e"], prof["links"]["e"]
    D = np.column_stack([-(wr[:, None] + eR[:, ::-1]),              # 6 Spalten: e5..e0 rechts
                         -wr + lw, wl - lw,
                         wl[:, None] + eL])                          # 6 Spalten: e0..e5 links
    # Spalte 5 = -wr, Spalte 8 = wl
    linie, asph = OBERFLAECHE["linie"], OBERFLAECHE["asphalt"]
    bR, bL = prof["rechts"]["band"], prof["links"]["band"]
    baender = [bR[:, 4], bR[:, 3], bR[:, 2], bR[:, 1], bR[:, 0],
               np.full(M, linie), np.full(M, asph), np.full(M, linie),
               bL[:, 0], bL[:, 1], bL[:, 2], bL[:, 3], bL[:, 4]]
    startlinie = s_geo < lb - 1e-9
    tl = float(pg["textur_laenge_m"])
    tk = float(pg["randstein_textur_m"])
    netz = Netz()
    oben = np.array([0.0, 1.0, 0.0])

    def punkte(d):
        p = st.punkt(d)
        p[:, 1] = ml.hoehe_quer(st, d)
        return p

    for j in range(13):
        if j in (2, 10) and prof["links"].get("teile") is not None:
            _randstein_band(netz, ml, st, prof["rechts" if j == 2 else "links"], 1.0 if j == 10 else -1.0,
                            wr if j == 2 else wl, s_geo, tl, tk, oben)
            continue
        A, B = punkte(D[:, j]), punkte(D[:, j + 1])
        o = baender[j][:-1].astype(np.int16).copy()
        if 5 <= j <= 7:
            o[startlinie[:-1]] = linie
        if 5 <= j <= 7:
            uA = (D[:, j] + wr) / (wl + wr)
            uB = (D[:, j + 1] + wr) / (wl + wr)
        else:
            rand = np.where(D[:, j] < 0, -wr, wl)
            uA = np.abs(D[:, j] - rand) / tl
            uB = np.abs(D[:, j + 1] - rand) / tl
        laenge_v = tk if j in (2, 10) else tl
        v = s_geo / laenge_v
        netz.streifen(A, B, np.column_stack([uA, v]), np.column_stack([uB, v]), o, oben)

    # ---- Startboxen: eigene Klasse knapp über dem Asphalt (nur sichtbar)
    pga = param["startaufstellung"]
    for i, s0, s1, vz, q0, q1 in startbox_flaechen(param):
        k = max(2, int(np.ceil((s1 - s0) / 0.5)) + 1)
        ss = np.linspace(s0, s1, k)
        sub = ml.stationen(ss)
        off = pga["seitenversatz_m"]
        # wie die Startplätze (logik.py): um die Mitte des Asphalts, symmetrisch unverändert
        mitte = (sub.wl - sub.wr) / 2 + vz * (np.full(k, float(off)) if off is not None else (sub.wl + sub.wr) / 4)

        def kante(q):
            p = sub.punkt(mitte + q)
            p[:, 1] = ml.hoehe_quer(sub, mitte + q) + STARTBOX_HOEHE_M
            return p
        v = (ss - s0)[:, None]
        netz.streifen(kante(q0), kante(q1), np.column_stack([np.zeros(k), v[:, 0]]),
                      np.column_stack([np.ones(k), v[:, 0]]), np.full(k - 1, OBERFLAECHE["startbox"], np.int16), oben)

    # ---- Boxengasse: Linien (Tempolimit, Ein-/Ausfahrt) und Garagengebäude
    pbox_ = param["boxengasse"]
    if pbox_.get("aktiv") and qp.box is not None:
        _boxengasse_ausstattung(netz, ml, qp, pbox_, oben, tl, pit_markierungen)

    # ---- Wulstrandsteine (Sausage Kerbs): gerundete Stücke über dem Grünstreifen hinter dem Randstein
    _wulst_netz(netz, ml, qp, param, tl, oben)

    # ---- Barrieren
    pb = param["barriere"]
    mauer_o = np.full(M - 1, OBERFLAECHE["mauer"], np.int16)
    from . import kreuzung
    kreuzungen = kreuzung.kreuzungen(ml, param, qp) if getattr(qp, "auf_bruecke", None) is not None else []
    aussenmauern = {}
    for vz, d, seite in ((1.0, D[:, 13], "links"), (-1.0, D[:, 0], "rechts")):
        an = np.asarray(prof[seite].get("barriere", np.ones(M, bool)), bool)
        if not an.any():
            continue
        maske = an[:-1] & an[1:]                     # I8-10: Abschnitte ohne Barriere auslassen
        art = np.asarray(prof[seite].get("barriere_art", np.zeros(M, np.int16)))
        ersetzt = (art > 0) & (art != BARRIERENARTEN.index(FANGZAUN_AUF_MAUER))
        modell = ersetzt[:-1] & ersetzt[1:]
        innen = punkte(d)
        aussen = punkte(d + vz * pb["dicke"])
        hoehe_v = prof[seite].get("barriere_hoehe", np.full(M, float(pb["hoehe"])))
        hoch_i, hoch_a = innen.copy(), aussen.copy()
        hoch_i[:, 1] += hoehe_v
        hoch_a[:, 1] += hoehe_v
        hoehe_a = hoehe_v
        if kreuzungen:
            # Brücken B2: unter einer oberen Strecke Widerlagerwand bis zur Plattenunterseite, daneben Stützmauer des
            # Damms; Außenkante oben (dort schließt die Grundfläche an), immer sichtbar
            ziel, _unter = kreuzung.widerlager(ml, kreuzungen, param, qp, s_geo, d + vz * pb["dicke"] / 2)
            hoch = np.isfinite(ziel) & (ziel > hoch_i[:, 1])
            if hoch.any():
                hoch_i[hoch, 1] = hoch_a[hoch, 1] = ziel[hoch]
                anschluss = np.where(np.isfinite(ziel), np.clip(ziel, aussen[:, 1], hoch_a[:, 1]), aussen[:, 1])
                geaendert = hoch | (anschluss != aussen[:, 1])
                aussen[:, 1] = anschluss
                hoehe_v = np.where(hoch, hoch_i[:, 1] - innen[:, 1], hoehe_v)
                hoehe_a = np.where(geaendert, hoch_a[:, 1] - aussen[:, 1], hoehe_v)
                modell = modell & ~(hoch[:-1] | hoch[1:])
        nach_innen = np.column_stack([-vz * st.nl[:-1, 0], np.zeros(M - 1), -vz * st.nl[:-1, 1]])
        v = s_geo / tl
        wandstreifen = werbung or np.any(art == BARRIERENARTEN.index(FANGZAUN_AUF_MAUER))
        flaechen = (
            netz.streifen(innen, hoch_i, np.column_stack([np.zeros(M), v]),
                          np.column_stack([hoehe_v / tl, v]), mauer_o, nach_innen, maske, modell, indizes=wandstreifen),
            netz.streifen(hoch_i, hoch_a, np.column_stack([np.zeros(M), v]),
                          np.column_stack([np.full(M, pb["dicke"] / tl), v]), mauer_o, oben, maske, modell,
                          indizes=wandstreifen),
            netz.streifen(aussen, hoch_a, np.column_stack([np.zeros(M), v]),
                          np.column_stack([hoehe_a / tl, v]), mauer_o, -nach_innen, maske, modell, indizes=wandstreifen),
        )
        if wandstreifen:
            ids, quads = (np.concatenate(values) for values in zip(*flaechen))
            aussenmauern[seite] = [(s_geo, hoch_i, hoch_a, ids, quads)]
    if kreuzungen:
        _brueckenkoerper(netz, ml, qp, param, kreuzungen, tl, oben)

    # ---- Boxenmauer
    pbox = param["boxengasse"]
    boxenmauer = []
    if pbox.get("aktiv"):
        vz = 1.0 if pbox["seite"] == "links" else -1.0
        w = wl if vz > 0 else wr
        da = np.isfinite(mauer[:-1])
        for a, e in laeufe(da):
            idx = np.arange(a, e + 1) % (M - 1)          # e (exkl.) + 1 Station für das letzte Quad
            if len(idx) < 2:
                continue
            sub = ml.stationen(s_geo[idx])
            mi = mauer[idx]
            # Das letzte Quad endet an der ersten Station ohne Mauer. Den
            # lokalen Abstand fortführen, damit sein Ende nicht quer springt.
            if not np.isfinite(mi[-1]):
                mi[-1] = mi[-2]
            d0 = vz * (sub.wl if vz > 0 else sub.wr) + vz * (mi - pbox["mauer_dicke"] / 2)
            d1 = d0 + vz * pbox["mauer_dicke"]
            P0 = sub.punkt(d0)
            P1 = sub.punkt(d1)
            P0[:, 1] = P1[:, 1] = ml.hoehe_quer(sub, d0)
            hoehe = qp.boxenmauer_hoehe_an(s_geo[idx], ml.laenge, pbox["mauer_hoehe"])
            H0, H1 = P0.copy(), P1.copy()
            H0[:, 1] += hoehe
            H1[:, 1] += hoehe
            for start, end in _boxenmauer_abschnitte(P0, P1, H0, H1, logik, pbox):
                span = slice(start, end)
                lo0, lo1, hi0, hi1 = (reihe[span] for reihe in (P0, P1, H0, H1))
                k = end - start
                o = np.full(k - 1, OBERFLAECHE["mauer"], np.int16)
                quer = sub.nl[start:end - 1]
                zur_bahn = np.column_stack([-vz * quer[:, 0], np.zeros(k - 1), -vz * quer[:, 1]])
                sv = np.arange(start, end) / tl
                uv0 = np.column_stack([np.zeros(k), sv])
                uv1 = np.column_stack([np.ones(k) * 0.1, sv])
                flaechen = (netz.streifen(lo0, hi0, uv0, uv1, o, zur_bahn, indizes=True),
                            netz.streifen(hi0, hi1, uv0, uv1, o, oben, indizes=True),
                            netz.streifen(lo1, hi1, uv0, uv1, o, -zur_bahn, indizes=True))
                ids, quads = (np.concatenate(values) for values in zip(*flaechen))
                boxenmauer.append((s_geo[idx[span]], hi0, hi1, ids, quads))
                for j, richt in ((0, -sub.t3[start]), (k - 1, sub.t3[end - 1])):
                    netz.streifen(np.array([lo0[j], lo1[j]]), np.array([hi0[j], hi1[j]]),
                                  np.zeros((2, 2)), np.ones((2, 2)) * 0.1,
                                  np.array([OBERFLAECHE["mauer"]], np.int16), richt[None, :])
    ergebnis = netz.fertig()
    ergebnis["boxenmauer"] = boxenmauer
    ergebnis["aussenmauern"] = aussenmauern
    return ergebnis


def _brueckenkoerper(netz, ml, qp, param, kreuzungen, tl, oben):
    """Brücken B2: Platte unter der oberen Fahrbahn über die Brückenzone (Unterseite ``bruecke.dicke_m`` tiefer,
    Stirnflächen an beiden Außenkanten des Korridors), Klasse Mauer (Beton, Kollision)."""
    from . import kreuzung
    wand = float(param["barriere"]["dicke"])
    o_m = OBERFLAECHE["mauer"]
    for a, b in kreuzung.oben_zonen(kreuzungen, ml.laenge):
        dicke = kreuzung.zonen_param(kreuzungen, a, b, param, ml.laenge)["dicke_m"]   # je Brücke (bruecke.einzeln)
        ss = np.linspace(a - 1.0, b + 1.0, max(2, int(np.ceil((b - a + 2.0) / 1.0)) + 1))
        sq = np.mod(ss, ml.laenge)
        sub = ml.stationen(sq)
        prof, _ = qp.an(sq, ml.laenge)
        al = sub.wl + prof["links"]["e"][:, 5] + wand
        ar = sub.wr + prof["rechts"]["e"][:, 5] + wand
        k = len(ss)
        quer = np.linspace(0.0, 1.0, 9)
        reihen = []
        for q in quer:
            dq = -ar + (al + ar) * q
            p = sub.punkt(dq)
            p[:, 1] = ml.hoehe_quer(sub, dq) - dicke
            reihen.append((p, dq))
        v = (ss - ss[0])[:, None] / tl
        o = np.full(k - 1, o_m, np.int16)
        for (p0, d0), (p1, d1) in zip(reihen[:-1], reihen[1:]):
            netz.streifen(p0, p1, np.column_stack([d0 / tl, v[:, 0]]), np.column_stack([d1 / tl, v[:, 0]]), o, -oben, ohne_grund=True)
        for vz, dq in ((1.0, al), (-1.0, -ar)):           # Stirnflächen
            unten = sub.punkt(dq)
            unten[:, 1] = ml.hoehe_quer(sub, dq) - dicke
            obenp = unten + [0, dicke, 0]
            aus = np.column_stack([vz * sub.nl[:-1, 0], np.zeros(k - 1), vz * sub.nl[:-1, 1]])
            netz.streifen(unten, obenp, np.column_stack([np.zeros(k), v[:, 0]]),
                          np.column_stack([np.full(k, dicke / tl), v[:, 0]]), o, aus, ohne_grund=True)


#: Querprofil des Randsteins (Anteile der Randsteinbreite) und Höhenfaktoren: Kante 0, nach 20 % volle Profilhöhe,
#: ab 80 % wieder abfallend; abgesenkter Teil: nach 10 % volle Tiefe, ab 90 % wieder hoch
RANDSTEIN_PROFIL = ((0.0, 0.0), (0.2, 1.0), (0.8, 1.0), (1.0, 0.0))
TIEF_PROFIL = ((0.0, 0.0), (0.1, -1.0), (0.9, -1.0), (1.0, 0.0))


def _randstein_band(netz, ml, st, prof, vz, rand, s_geo, tl, tk, oben):
    """Randsteinband in Teilstreifen (25.11.2026, docs/kerbtypen.md): Randstein mit Profil (Klasse je Station:
    Anfangs-/Mittel-/Endstück), dahinter der abgesenkte Randstein (``randstein_tief``). Ohne Profil, ohne abgesenkten
    Teil entstehen dieselbe Fläche und dieselben UV wie bisher (Teilstreifen ohne Breite entfallen als entartet).
    UV des Randsteins: u = Abstand vom Fahrbahnrand / Texturlänge (wie bisher), v = s / Randstein-Texturlänge;
    abgesenkter Teil: u = Anteil seiner Breite (0…1)."""
    e2 = prof["e"][:, 2]
    k, tb, h, tt = (prof["teile"][:, i] for i in range(4))
    # Höhe und Tiefe laufen mit der Breite aus (bis 0,3 m Breite anteilig): keine senkrechten Wände, wo ein Teil endet
    h = h * np.clip(k / 0.3, 0.0, 1.0)
    tt = tt * np.clip(tb / 0.3, 0.0, 1.0)
    v = s_geo / tk
    o_rs = prof["rs_klasse"][:-1].astype(np.int16)
    o_tief = np.full(len(s_geo) - 1, OBERFLAECHE["randstein_tief"], np.int16)

    def linie(rel, dy):
        d = vz * (rand + rel)
        p = st.punkt(d)
        p[:, 1] = ml.hoehe_quer(st, d) + dy
        return p
    for (a, ha), (b, hb) in zip(RANDSTEIN_PROFIL, RANDSTEIN_PROFIL[1:]):
        ra, rb = e2 + a * k, e2 + b * k
        netz.streifen(linie(ra, ha * h), linie(rb, hb * h), np.column_stack([ra / tl, v]), np.column_stack([rb / tl, v]),
                      o_rs, oben)
    for (a, ha), (b, hb) in zip(TIEF_PROFIL, TIEF_PROFIL[1:]):
        ra, rb = e2 + k + a * tb, e2 + k + b * tb
        netz.streifen(linie(ra, ha * tt), linie(rb, hb * tt), np.column_stack([np.full(len(v), a), v]),
                      np.column_stack([np.full(len(v), b), v]), o_tief, oben)


def _wulst_netz(netz, ml, qp, param, tl, oben):
    """Je Stück ein Streifen je Profilschritt quer; UV u = Anteil der Breite (0…1), v = s / Texturlänge (Muster läuft
    über die Stücke weiter). Die Höhe läuft an den Enden über ``rampe_m`` an (keine senkrechten Stirnflächen)."""
    from .querprofil import wulst_profil
    rampe = max(float((param.get("wulst") or {}).get("rampe_m", 0.4)), 0.05)
    o_w = OBERFLAECHE["wulst"]
    t = np.linspace(0.0, 1.0, WULST_QUER)
    for w in getattr(qp, "wulst", None) or []:
        laenge = w["s1"] - w["s0"]
        k = max(3, int(np.ceil(laenge / WULST_SCHRITT_M)) + 1)
        ss = np.linspace(w["s0"], w["s1"], k)
        sub = ml.stationen(ss)
        vz = 1.0 if w["seite"] == "links" else -1.0
        rand = sub.wl if vz > 0 else sub.wr
        an = (ss - w["s0"]) / rampe if w.get("rampe_anfang", True) else np.full(k, 1.0)
        ab = (w["s1"] - ss) / rampe if w.get("rampe_ende", True) else np.full(k, 1.0)
        ende = np.clip(np.minimum(an, ab), 0.0, 1.0)
        ende = ende * ende * (3 - 2 * ende)
        linien = []
        for tj in t:
            d = vz * (rand + w["innen_m"] + tj * w["breite_m"])
            p = sub.punkt(d)
            p[:, 1] = ml.hoehe_quer(sub, d) + WULST_UEBER_BODEN_M + float(wulst_profil(tj, w["hoehe_m"])) * ende
            linien.append(p)
        v = ss / tl
        o = np.full(k - 1, o_w, np.int16)
        for j in range(len(t) - 1):
            netz.streifen(linien[j], linien[j + 1], np.column_stack([np.full(k, t[j]), v]),
                          np.column_stack([np.full(k, t[j + 1]), v]), o, oben)


def _boxengasse_ausstattung(netz, ml, qp, pbox, oben, tl, markierungen=None):
    """Linien der Boxengasse (eigene Klasse ``startbox`` 1,5 cm über dem Boden, nur sichtbar) und ein einfaches
    Garagengebäude hinter den Boxen (Klasse ``gebaeude``): Rückwand, Trennwände je Box, Dach; vorne offen.

    Lagen wie in der Logik: Tempolimit ab ``limiter_start_u`` (Standard ``anlauf_m``) bis ``limiter_release_m`` vor dem Ende
    (``logik.py``, Zonen ``pit_lim_on``), Boxen nach ``querprofil.boxen_u``."""
    L = ml.laenge
    seite = pbox["seite"]
    vz = 1.0 if seite == "links" else -1.0
    s_ein, U = qp.box["s_einfahrt"], qp.box["laenge_entlang_strecke"]
    an, ue = pbox["anlauf_m"], pbox["uebergang_m"]

    def profil(u):
        ss = s_ein + np.asarray(u, float)
        sub = ml.stationen(ss)
        prof, _ = qp.an(sub.s, L)
        w = sub.wl if vz > 0 else sub.wr
        e = prof[seite]["e"]
        return sub, w, e

    def flaeche(sub, d0, d1, hoehe, klasse, normale, v=None):
        k = len(sub.s)
        A, B = sub.punkt(d0), sub.punkt(d1)
        A[:, 1] = ml.hoehe_quer(sub, d0) + hoehe
        B[:, 1] = ml.hoehe_quer(sub, d1) + hoehe
        v = np.arange(k, dtype=float) if v is None else v
        netz.streifen(A, B, np.column_stack([np.zeros(k), v]), np.column_stack([np.ones(k), v]),
                      np.full(k - 1, OBERFLAECHE[klasse], np.int16), normale)

    if pbox.get("linien", True):
        lw = float(pbox.get("linie_breite_m", 0.3))
        # Querlinien über die ganze Boxengasse an Beginn und Ende des Tempolimits
        release = float(pbox.get("limiter_release_m", an))
        for u0 in (float(qp.box.get("limiter_start_u", an)), float(qp.box.get("pit_exit_boundary_start_u", U - release))):
            sub, w, e = profil(np.linspace(u0 - lw / 2, u0 + lw / 2, 2))
            flaeche(sub, vz * (w + e[:, 1]), vz * (w + e[:, 2]), STARTBOX_HOEHE_M, "startbox", oben, v=np.array([0, lw]))
        if markierungen:
            # Track-side white boundaries stop at their own editable endpoints.
            for mark in markierungen.values():
                uu = np.asarray(mark["u"], float)
                sub, _, _ = profil(uu)
                d = np.asarray(mark["d"], float)
                flaeche(sub, d - vz * lw / 2, d + vz * lw / 2,
                        STARTBOX_HOEHE_M, "startbox", oben, v=uu - uu[0])
        else:
            # Compatibility for geometry-only imports without racing-line data.
            for ua, ub in ((0.0, an + ue), (U - an - ue, U)):
                uu = np.linspace(ua, ub, max(2, int(np.ceil((ub - ua) / 1.0)) + 1))
                sub, w, e = profil(uu)
                d = w + e[:, 1]
                flaeche(sub, vz * d, vz * (d + lw), STARTBOX_HOEHE_M, "startbox", oben, v=uu - ua)

    gu = qp.box.get("garagen_u")
    if gu is None or pbox.get("gebaeude_modell", "generiert") == "traeger":
        return                               # "traeger": echte Garagenmodule setzt der Bau (spiel_welt)
    tiefe, H, dw = (float(pbox[k]) for k in ("gebaeude_tiefe_m", "gebaeude_hoehe_m", "gebaeude_wand_m"))
    uu = np.linspace(gu[0], gu[1], max(2, int(np.ceil((gu[1] - gu[0]) / 2.0)) + 1))
    sub, w, e = profil(uu)
    vorn = w + e[:, 2]                       # Außenrand der Boxengasse = Garagentor
    hinten = vorn + tiefe
    zur_gasse = np.column_stack([-vz * sub.nl[:-1, 0], np.zeros(len(uu) - 1), -vz * sub.nl[:-1, 1]])
    unten = -oben
    v = (uu - uu[0]) / tl

    def senkrecht(sub_, d, h0, h1, normale, v_):
        k = len(sub_.s)
        A = sub_.punkt(d)
        A[:, 1] = ml.hoehe_quer(sub_, d) + h0
        B = A + [0, h1 - h0, 0]
        netz.streifen(A, B, np.column_stack([np.zeros(k), v_]), np.column_stack([np.full(k, (h1 - h0) / tl), v_]),
                      np.full(k - 1, OBERFLAECHE["gebaeude"], np.int16), normale)

    # Rückwand (innen, oben, außen)
    senkrecht(sub, vz * hinten, 0, H, zur_gasse, v)
    senkrecht(sub, vz * (hinten + dw), 0, H, -zur_gasse, v)
    flaeche(sub, vz * hinten, vz * (hinten + dw), H, "gebaeude", oben, v=v)
    # Dach: Unter- und Oberseite, Vorderkante
    flaeche(sub, vz * vorn, vz * (hinten + dw), H, "gebaeude", unten, v=v)
    flaeche(sub, vz * vorn, vz * (hinten + dw), H + dw, "gebaeude", oben, v=v)
    senkrecht(sub, vz * vorn, H, H + dw, zur_gasse, v)
    # Trennwände zwischen den Garagen (inkl. Stirnwände an beiden Enden)
    grenzen = np.arange(gu[0], gu[1] - 1.0, float(pbox["box_abstand_m"]))
    grenzen = np.append(grenzen, gu[1])                 # Stirnwand am Ende (auch bei gekürzter letzter Garage)
    for ug in grenzen:
        for seite_s, richt in ((-dw / 2, -1.0), (dw / 2, 1.0)):
            st1, w1, e1 = profil([ug + seite_s])
            q = np.linspace(w1[0] + e1[0, 2], w1[0] + e1[0, 2] + tiefe, 2)
            A = np.array([st1.punkt(np.array([vz * qq]))[0] for qq in q])
            A[:, 1] = [ml.hoehe_quer(st1, np.array([vz * qq]))[0] for qq in q]
            B = A + [0, H, 0]
            nrm = richt * np.array([st1.t3[0, 0], 0.0, st1.t3[0, 2]])
            netz.streifen(A, B, np.array([[0, 0], [tiefe / tl, 0]]), np.array([[0, H / tl], [tiefe / tl, H / tl]]),
                          np.array([OBERFLAECHE["gebaeude"]], np.int16), nrm[None, :])
        sw, ww, ew = profil(np.array([ug - dw / 2, ug + dw / 2]))
        senkrecht(sw, vz * (ww + ew[:, 2]), 0, H, zur_gasse[:1], np.array([0, dw / tl]))


# =========================================================================== Export
def _transformieren(netz, achsen):
    Mx = achsen_matrix(achsen)
    v = netz["vertices"] @ Mx.T
    n = netz["normalen"] @ Mx.T
    f = netz["dreiecke"].copy()
    if np.linalg.det(Mx) < 0:
        f = f[:, [0, 2, 1]]
    return v, n, f


def statistik(netz, codes):
    v, f, o = netz["vertices"], netz["dreiecke"], netz["oberflaeche"]
    fl = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    erg = []
    for i, name in enumerate(OBERFLAECHEN):
        m = o == i
        c = codes.get(name, {})
        erg.append({"id": i, "name": name, "code": c.get("code"), "code_status": c.get("status"),
                    "dreiecke": int(m.sum()), "flaeche_m2": round(float(fl[m].sum()), 1)})
    return erg


def obj_schreiben(pfad, netz, achsen):
    v, n, f = _transformieren(netz, achsen)
    uv, o = netz["uv"], netz["oberflaeche"]
    mtl = os.path.splitext(os.path.basename(pfad))[0] + ".mtl"
    with open(pfad, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Streckengenerator AP6, Achsen %s, Einheit m\nmtllib %s\no strecke\n" % (achsen, mtl))
        fh.write("".join("v %.4f %.4f %.4f\n" % tuple(p) for p in v))
        fh.write("".join("vt %.5f %.5f\n" % tuple(t) for t in uv))
        fh.write("".join("vn %.4f %.4f %.4f\n" % tuple(q) for q in n))
        for i, name in enumerate(OBERFLAECHEN):
            ff = f[o == i] + 1
            if not len(ff):
                continue
            fh.write("g %s\nusemtl %s\n" % (name, name))
            fh.write("".join("f %d/%d/%d %d/%d/%d %d/%d/%d\n" % (a, a, a, b, b, b, c, c, c) for a, b, c in ff))
    with open(os.path.join(os.path.dirname(pfad), mtl), "w", encoding="utf-8", newline="\n") as fh:
        for name in OBERFLAECHEN:
            fh.write("newmtl %s\nKd %.3f %.3f %.3f\n\n" % ((name,) + FARBEN[name]))


def npz_schreiben(pfad, netz, achsen, codes):
    v, n, f = _transformieren(netz, achsen)
    np.savez_compressed(pfad, vertices=v.astype(np.float32), normalen=n.astype(np.float32),
                        uv=netz["uv"].astype(np.float32), dreiecke=f.astype(np.uint32),
                        oberflaeche=netz["oberflaeche"].astype(np.uint8),
                        # Kennzeichen je Dreieck: Bit 0 unsichtbar (I8-15), Bit 1 nicht Rand der Grundfläche (Brücken B3)
                        unsichtbar=(np.asarray(netz.get("unsichtbar", np.zeros(len(f), bool)), np.uint8)
                                    | (np.asarray(netz.get("ohne_grund", np.zeros(len(f), bool)), np.uint8) << 1)),
                        oberflaechen_namen=np.array(OBERFLAECHEN),
                        oberflaechen_codes=np.array([codes.get(o, {}).get("code") or "" for o in OBERFLAECHEN]))


def json_schreiben(pfad, netz, achsen, codes, voll=True, dateien=None):
    v, n, f = _transformieren(netz, achsen)
    daten = {
        "format": "ego-strecke-netz", "version": 1,
        "koordinatensystem": {"achsen": achsen, "einheit": "m",
                              "hinweis": "Dreiecke gegen den Uhrzeigersinn von der Normalenseite gesehen "
                                         "(bei rechtshändigen Achsen); Bodenflächen zeigen nach oben"},
        "anzahl_vertices": int(len(v)), "anzahl_dreiecke": int(len(f)),
        "oberflaechen": statistik(netz, codes),
        "dateien": dateien or {},
        "felder": {"vertices": "[x, y, z] je Vertex", "normalen": "[x, y, z] je Vertex",
                   "uv": "[u, v] je Vertex", "dreiecke": "[i0, i1, i2] je Dreieck (0-basiert)",
                   "oberflaeche": "Oberflächen-Index je Dreieck (siehe oberflaechen)"},
    }
    if voll:
        daten["vertices"] = np.round(v, 4).tolist()
        daten["normalen"] = np.round(n, 4).tolist()
        daten["uv"] = np.round(netz["uv"], 5).tolist()
        daten["dreiecke"] = f.tolist()
        daten["oberflaeche"] = netz["oberflaeche"].tolist()
    with open(pfad, "w", encoding="utf-8") as fh:
        json.dump(daten, fh, ensure_ascii=False, separators=(",", ":") if voll else (",", ": "),
                  indent=None if voll else 1)
