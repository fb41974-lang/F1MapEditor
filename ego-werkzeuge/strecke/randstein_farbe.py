"""Randsteinfarbe (Issue #8, I8-13, 28.11.2026): die roten Streifen des Randsteins in einer anderen Farbe.

Der Randstein des Trägers (``por_rumble_triangle_b_02``) ist rot-weiß (37 % rote Texel der Albedo-Textur); Anfangs- und
Endstück (``_b_01``/``_b_03``) sind weiß, der Wulstrandstein ist gelb und bleibt. Der Bau liest die Albedo-Textur aus dem
Trägerpaket (nur lesend), färbt rote Texel in die gewählte Farbe um (Helligkeit und Struktur bleiben, Weiß bleibt weiß)
und ersetzt die Textur im Paket vollständig intern (``grafik_textur_schreiben.textur_ersetzen``). Ohne Farbe (``None``
oder ``rot``) ändert sich nichts.

Definition: ``randstein.farbe`` = Name aus ``FARBEN`` oder ``#rrggbb``.
"""
from __future__ import annotations

import colorsys
import re
import tempfile
from typing import Optional, Tuple

import numpy as np

#: Farbnamen → RGB (Werte der Streifenmitte; die Helligkeit folgt der Textur)
FARBEN = {
    "rot": None,                      # Träger unverändert
    "blau": (30, 75, 190),
    "gruen": (35, 140, 60),
    "gelb": (235, 195, 30),
    "orange": (240, 120, 25),
    "schwarz": (40, 40, 42),
}
#: Randsteinmaterial mit den farbigen Streifen
MATERIAL = "por_rumble_triangle_b_02.material"


class RandsteinFarbeFehler(ValueError):
    pass


def farbe_rgb(farbe) -> Optional[Tuple[int, int, int]]:
    """Farbname oder ``#rrggbb`` → RGB; None = unverändert (rot)."""
    if farbe in (None, "", "rot"):
        return None
    if isinstance(farbe, str) and farbe in FARBEN:
        return FARBEN[farbe]
    if isinstance(farbe, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", farbe):
        return tuple(int(farbe[i:i + 2], 16) for i in (1, 3, 5))
    raise RandsteinFarbeFehler("Unknown kerb colour %r (names: %s or #rrggbb)" % (farbe, ", ".join(sorted(FARBEN))))


def einfaerben(rgba: np.ndarray, ziel) -> Tuple[np.ndarray, float]:
    """Rote Texel (Farbton ±25°, Sättigung > 0,25) in ``ziel`` umfärben; Rückgabe (Bild, Anteil umgefärbter Texel)."""
    a = np.asarray(rgba, np.uint8).copy()
    f = a[..., :3].astype(np.float64) / 255.0
    mx, mn = f.max(2), f.min(2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    hue = (np.degrees(np.arctan2(np.sqrt(3) * (g - b), 2 * r - g - b)) + 360.0) % 360.0
    abstand = np.minimum(hue, 360.0 - hue)                       # Abstand zu Rot (0°)
    gewicht = np.clip((sat - 0.25) / 0.2, 0, 1) * np.clip((25.0 - abstand) / 10.0, 0, 1)
    if not gewicht.any():
        return a, 0.0
    v_ref = float(np.average(mx, weights=gewicht))
    zh, zs, zv = colorsys.rgb_to_hsv(*(np.asarray(ziel, float) / 255.0))
    # Ziel mit der Helligkeit des Texels: gleicher Farbton/Sättigung, Wert relativ zur mittleren Streifenhelligkeit
    v = np.clip(mx / max(v_ref, 1e-6) * zv, 0, 1)
    neu = np.stack(np.vectorize(colorsys.hsv_to_rgb)(np.full_like(v, zh), np.full_like(v, zs), v), axis=-1)
    f = f * (1 - gewicht[..., None]) + neu * gewicht[..., None]
    a[..., :3] = np.clip(f * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return a, float((gewicht > 0.5).mean())


def einsetzen(archiv, traeger_zip: str, farbe, *, max_px: int = 2048) -> dict:
    """Albedo-Textur des Randsteins im Archiv durch die umgefärbte ersetzen. ``traeger_zip``: Trägerpaket (nur lesend,
    für die externen Mip-Stufen). Rückgabe Bericht."""
    ziel = farbe_rgb(farbe)
    if ziel is None:
        return {"farbe": "rot", "geaendert": False}
    from ego import grafik, grafik_textur_schreiben as gts
    from . import ansicht_assets
    mat = next((r for r in archiv.resources if r.identifier.endswith("/terrain/materials/" + MATERIAL)), None)
    if mat is None:
        raise RandsteinFarbeFehler("%s missing in the carrier" % MATERIAL)
    kennung = grafik.Material.aus_bytes(mat.data()).texturen().get("me_albedoMap")
    if not kennung:
        raise RandsteinFarbeFehler("%s has no albedo map" % MATERIAL)
    t = ansicht_assets.Traeger(traeger_zip, tempfile.mkdtemp(prefix="randstein_"))
    bild = t.bild(kennung, max_px)
    if bild is None:
        raise RandsteinFarbeFehler("Kerb texture not readable: %s" % kennung)
    rgba, anteil = einfaerben(np.asarray(bild.convert("RGBA")), ziel)
    gts.textur_ersetzen(archiv, kennung, rgba, mips="voll")
    return {"farbe": farbe, "rgb": list(ziel), "geaendert": True, "textur": kennung, "anteil": round(anteil, 3),
            "groesse": list(bild.size)}
