"""Texturiertes Schrägbild eines Spielmodells für den Umgebungskatalog (I8-14, Issue #8, 28.11.2026).

Ohne Qt und ohne Grafikkarte: Die Teile des 3D-Zwischenspeichers (``adapter._modell_3d``: je Material ``.npz`` mit
pos/nor/uv/idx und Farbtextur ``.png``) werden schräg von vorn oben orthografisch abgebildet. Jedes Dreieck wird mit
Punkten proportional zu seiner Bildfläche abgetastet; ein Tiefenpuffer behält den vordersten Punkt je Pixel. Farbe aus
der Textur (nächster Texel), Licht als einfache Lambert-Schattierung, Blätter über ihre Alpha-Schwelle ausgeschnitten.
Doppelt so groß gerechnet und verkleinert (Kantenglättung). Vorher zeigte der Katalog nur eine einfarbige Silhouette.
"""
import math

import numpy as np
from PIL import Image

#: Blickrichtung: um die Hochachse gedreht, von oben geneigt (Grad)
DREHUNG_GRAD = 35.0
NEIGUNG_GRAD = 25.0
#: Lichtrichtung in Bildkoordinaten (x rechts, y oben, z zum Betrachter)
LICHT = np.array([-0.45, 0.75, 0.5])
#: Höchstzahl Abtastpunkte (große Modelle werden dünner abgetastet)
MAX_PUNKTE = 3_000_000
#: Punkte je Bildpixel (doppelte Auflösung); 6 deckt ≈ 99,7 % der Fläche, Reste füllt ``_loecher_fuellen``
DICHTE = 6.0


def _drehung():
    d, n = math.radians(DREHUNG_GRAD), math.radians(NEIGUNG_GRAD)
    ry = np.array([[math.cos(d), 0, math.sin(d)], [0, 1, 0], [-math.sin(d), 0, math.cos(d)]])
    rx = np.array([[1, 0, 0], [0, math.cos(n), -math.sin(n)], [0, math.sin(n), math.cos(n)]])
    return rx @ ry


def teile_laden(teile, masken=True):
    """[(pos, idx, uv, bild-Array RGBA oder None, Masken-Schwelle oder None)] aus der Beschreibung des Zwischenspeichers."""
    out = []
    for t in teile:
        d = np.load(t["npz"])
        bild = None
        if t.get("png"):
            try:
                bild = np.asarray(Image.open(t["png"]).convert("RGBA"))
            except OSError:
                bild = None
        out.append((d["pos"].astype(np.float64), d["idx"].astype(np.int64).reshape(-1, 3), d["uv"].astype(np.float64),
                    bild, t.get("maske") if masken else None))
    return out


def _loecher_fuellen(bild, mindestens=5):
    """Einzelne leere Pixel, die von mindestens ``mindestens`` der 8 Nachbarn umgeben sind, mit deren Mittel füllen."""
    a = bild[..., 3] > 0
    rgb = bild[..., :3].astype(np.float64)
    summe = np.zeros_like(rgb)
    zahl = np.zeros(a.shape)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                m = np.roll(np.roll(a, dy, 0), dx, 1)
                summe += np.roll(np.roll(rgb, dy, 0), dx, 1) * m[..., None]
                zahl += m
    voll = ~a & (zahl >= mindestens)
    out = bild.copy()
    out[voll, :3] = (summe[voll] / zahl[voll][:, None]).astype(np.uint8)
    out[voll, 3] = 255
    return out


def rendern(teile, pfad, groesse=160, rand=6, masken=True):
    """Schreibt ein RGBA-PNG ``groesse``×``groesse`` mit transparentem Hintergrund; Rückgabe Pfad oder None (leer).

    ``masken=False``: Alpha-Schwellen nicht anwenden. Bei vielen Kulissenmaterialien trägt der Alphakanal der
    ``_dh``-Textur die Höhe, nicht die Deckkraft; die Schwelle sprenkelte dann Dächer und Tafeln (nur Pflanzen
    brauchen sie für ausgeschnittene Blätter)."""
    daten = teile_laden(teile, masken)
    if not daten:
        return None
    R = _drehung()
    alle = np.concatenate([p for p, *_ in daten]) @ R.T
    lo, hi = alle.min(0), alle.max(0)
    gross = groesse * 2
    mass = (gross - 4 * rand) / max(hi[0] - lo[0], hi[1] - lo[1], 1e-3)
    ox = (gross - (hi[0] - lo[0]) * mass) / 2
    oy = (gross - (hi[1] - lo[1]) * mass) / 2
    licht = LICHT / np.linalg.norm(LICHT)
    # Fläche aller Dreiecke im Bild, um die Punktdichte zu begrenzen
    flaechen = []
    for pos, idx, *_ in daten:
        q = pos @ R.T * mass
        a, b, c = q[idx[:, 0], :2], q[idx[:, 1], :2], q[idx[:, 2], :2]
        flaechen.append(0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])))
    gesamt = sum(float(f.sum()) for f in flaechen) * 2.0
    dichte = min(DICHTE, MAX_PUNKTE / max(gesamt, 1.0) * 2.0)
    rng = np.random.default_rng(1)
    pix, tiefe, farbe = [], [], []
    for (pos, idx, uv, bild, maske), fl in zip(daten, flaechen):
        if not len(idx):
            continue
        q = pos @ R.T
        a, b, c = q[idx[:, 0]], q[idx[:, 1]], q[idx[:, 2]]
        n = np.cross(b - a, c - a)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        hell = 0.45 + 0.55 * np.abs(n @ licht)                           # beidseitig
        anzahl = np.maximum(np.ceil(fl * dichte), 1).astype(np.int64)        # Summe begrenzt MAX_PUNKTE
        k = np.repeat(np.arange(len(idx)), anzahl)
        u, v = rng.random(len(k)), rng.random(len(k))
        drueber = u + v > 1
        u[drueber], v[drueber] = 1 - u[drueber], 1 - v[drueber]
        p = a[k] + u[:, None] * (b[k] - a[k]) + v[:, None] * (c[k] - a[k])
        if bild is not None:
            # Mip-Stufe je Teil: Texel je Bildpixel aus UV- und Bildfläche; fein gekachelte Detailtexturen rauschten sonst
            # (Dächer, Tafeln). Die Textur wird um diesen Faktor verkleinert (Mittelwert), dann abgetastet.
            ua, ub, uc = uv[idx[:, 0]], uv[idx[:, 1]], uv[idx[:, 2]]
            uv_fl = 0.5 * np.abs((ub[:, 0] - ua[:, 0]) * (uc[:, 1] - ua[:, 1]) - (ub[:, 1] - ua[:, 1]) * (uc[:, 0] - ua[:, 0]))
            texel = float(uv_fl.sum()) * bild.shape[0] * bild.shape[1]
            faktor = math.sqrt(texel / max(float(fl.sum()), 1.0))
            if faktor > 1.5:
                h0, w0 = bild.shape[:2]
                klein = Image.fromarray(bild, "RGBA").resize((max(1, int(w0 / faktor)), max(1, int(h0 / faktor))),
                                                             Image.BOX)
                bild = np.asarray(klein)
            t = (uv[idx[k, 0]] + u[:, None] * (uv[idx[k, 1]] - uv[idx[k, 0]])
                 + v[:, None] * (uv[idx[k, 2]] - uv[idx[k, 0]]))
            h, w = bild.shape[:2]
            spalte = np.mod(np.floor(t[:, 0] * w), w).astype(np.int64)
            zeile = np.mod(np.floor(t[:, 1] * h), h).astype(np.int64)
            texel = bild[zeile, spalte].astype(np.float64)
            if maske is not None:
                drin = texel[:, 3] >= float(maske) * 255.0
                k, p, texel = k[drin], p[drin], texel[drin]
            rgb = texel[:, :3]
        else:
            rgb = np.full((len(k), 3), 170.0)
        rgb = rgb * hell[k][:, None]
        x = np.floor(ox + (p[:, 0] - lo[0]) * mass).astype(np.int64)
        y = np.floor(gross - (oy + (p[:, 1] - lo[1]) * mass)).astype(np.int64)
        gut = (x >= 0) & (x < gross) & (y >= 0) & (y < gross)
        pix.append(y[gut] * gross + x[gut])
        tiefe.append(p[gut, 2])
        farbe.append(rgb[gut])
    if not pix or not sum(len(x) for x in pix):
        return None
    pix, tiefe, farbe = np.concatenate(pix), np.concatenate(tiefe), np.concatenate(farbe)
    o = np.lexsort((-tiefe, pix))                    # je Pixel der vorderste Punkt (größtes z) zuerst
    pix, farbe = pix[o], farbe[o]
    erst = np.r_[True, pix[1:] != pix[:-1]]
    bild = np.zeros((gross * gross, 4), np.uint8)
    bild[pix[erst], :3] = np.clip(farbe[erst], 0, 255).astype(np.uint8)
    bild[pix[erst], 3] = 255
    bild = _loecher_fuellen(bild.reshape(gross, gross, 4))
    im = Image.fromarray(bild, "RGBA").resize((groesse, groesse), Image.LANCZOS)
    im.save(pfad)
    return pfad
