"""Menübilder einer Strecke selbst erzeugen (1.12.2026): ohne Portimão-Mod als Quelle.

Track Installer und Swofty erwarten elf Texturen unter ``eaid://ui_package/art/textures/track_installer/<code>/`` und
die Liste ``ui/images.json``. Bisher kamen sie aus dem Portimão-Mod (Bildschirmfotos von Portimão, Flagge Portugal,
Umriss). Für einen Träger aus dem eigenen Spiel (``spieltraeger``) zeichnet der Bau sie jetzt selbst:

* ``spline``/``spline_large``: Umriss der Strecke als weiße Doppellinie auf transparentem Grund (Stil des Mods),
* Vorschauen (``preview_*``, ``session_image``): dunkler Verlauf mit großem Umriss,
* Flaggen: Zielflagge (Schachbrett); ``spiel_flagge`` ersetzt sie wie bisher durch ein eigenes Bild.

Größen, Format (70, BC7 sRGB, eine Mip-Stufe, ganz im ERP) und Sichtart (5/6) wie die Texturen des Portimão-Mods
(gemessen 1.12.2026). Der Bau ersetzt Umriss und Flagge später wie gewohnt (``spiel_minimap``, ``spiel_flagge``).
"""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import Dict, Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageOps

#: Name → (Breite, Höhe, Art der Textursicht)
UI_TEXTUREN = {
    "flag_circle": (28, 28, 6), "flag_rectangle": (100, 64, 6), "flag_rectangle_small": (40, 28, 6),
    "preview_background": (1920, 1080, 6), "preview_scene_1": (1920, 1080, 5), "preview_scene_2": (1920, 1080, 5),
    "preview_scene_3": (1920, 1080, 5), "preview_small": (1244, 700, 6), "session_image": (848, 356, 5),
    "spline": (472, 236, 6), "spline_large": (504, 244, 6),
}
UI_FORMAT = 70
#: Letztes Feld der Textursicht (``TexturSicht.feld5``) bei allen elf Menütexturen des Portimão-Mods
UI_SICHT_EBENEN = 1
#: Eintrag ``ui`` im Manifest
UI_MANIFEST = {"images_file": "ui/images.json", "minimap_file": "ui/minimap.json", "schema_version": 1}


def kennung(code: str, name: str) -> str:
    return "eaid://ui_package/art/textures/track_installer/%s/%s.tif" % (code, name)


def images_json(code: str) -> dict:
    return {"resources": {n: kennung(code, n) for n in sorted(UI_TEXTUREN)}, "schema_version": 1}


# ----------------------------------------------------------------------------- Bilder
def _einpassen(punkte: np.ndarray, breite: int, hoehe: int, rand: float) -> np.ndarray:
    """Punkte (x, z) ins Bild: x nach rechts, z nach unten, Seitenverhältnis erhalten, mittig."""
    p = np.asarray(punkte, float)
    lo, hi = p.min(0), p.max(0)
    groesse = np.maximum(hi - lo, 1e-6)
    s = min(breite * (1 - 2 * rand) / groesse[0], hoehe * (1 - 2 * rand) / groesse[1])
    mitte = (lo + hi) / 2
    return (p - mitte) * s + np.array([breite / 2, hoehe / 2])


def _ring(maske_aussen: int, maske_innen: int, pts, groesse) -> np.ndarray:
    """Doppellinie: Linie der Breite ``maske_aussen`` ohne die innere der Breite ``maske_innen``."""
    a = Image.new("L", groesse, 0)
    b = Image.new("L", groesse, 0)
    liste = [tuple(map(float, q)) for q in pts] + [tuple(map(float, pts[0]))]
    ImageDraw.Draw(a).line(liste, fill=255, width=maske_aussen, joint="curve")
    ImageDraw.Draw(b).line(liste, fill=255, width=maske_innen, joint="curve")
    return np.clip(np.asarray(a, np.int16) - np.asarray(b, np.int16), 0, 255).astype(np.uint8)


def umriss(punkte, breite: int, hoehe: int, *, rand: float = 0.08, staerke: float = 1.0,
           hintergrund: Optional[np.ndarray] = None) -> np.ndarray:
    """Umriss der Strecke als weiße Doppellinie (RGBA). Ohne ``hintergrund`` transparent."""
    k = 4                                            # überabgetastet zeichnen, dann verkleinern (glatte Kanten)
    pts = _einpassen(punkte, breite * k, hoehe * k, rand)
    w = max(3, int(round(min(breite, hoehe) * 0.045 * staerke))) * k
    ring = _ring(w, max(1, w - 2 * max(1, int(round(w * 0.22)))), pts, (breite * k, hoehe * k))
    alpha = np.asarray(Image.fromarray(ring).resize((breite, hoehe), Image.Resampling.LANCZOS), np.float64) / 255.0
    if hintergrund is None:
        out = np.zeros((hoehe, breite, 4), np.uint8)
        out[..., :3] = 255
        out[..., 3] = (alpha * 255).astype(np.uint8)
        return out
    bg = np.asarray(hintergrund, np.float64)
    out = bg.copy()
    out[..., :3] = bg[..., :3] * (1 - alpha[..., None]) + 255 * alpha[..., None]
    return np.clip(out, 0, 255).astype(np.uint8)


def verlauf(breite: int, hoehe: int, oben=(36, 42, 52), unten=(12, 14, 18)) -> np.ndarray:
    t = np.linspace(0, 1, hoehe)[:, None, None]
    rgb = np.asarray(oben, float) * (1 - t) + np.asarray(unten, float) * t
    out = np.empty((hoehe, breite, 4), np.uint8)
    out[..., :3] = np.broadcast_to(rgb, (hoehe, breite, 3)).astype(np.uint8)
    out[..., 3] = 255
    return out


def zielflagge(breite: int, hoehe: int, felder: int = 6) -> np.ndarray:
    y, x = np.mgrid[0:hoehe, 0:breite]
    f = max(1.0, min(breite, hoehe) / felder)
    weiss = ((x // f).astype(int) + (y // f).astype(int)) % 2 == 0
    out = np.empty((hoehe, breite, 4), np.uint8)
    out[..., :3] = np.where(weiss[..., None], 235, 25)
    out[..., 3] = 255
    return out


def bilder(punkte: Optional[Sequence] = None) -> Dict[str, np.ndarray]:
    """Alle elf Bilder (RGBA) aus dem Umriss ``punkte`` ((x, z) der Hauptlinie); ohne Umriss nur Verlauf/Flagge."""
    erg = {}
    for name, (w, h, _art) in UI_TEXTUREN.items():
        if name.startswith("flag"):
            erg[name] = zielflagge(w, h, 4 if w < 50 else 6)
        elif name.startswith("spline"):
            erg[name] = umriss(punkte, w, h) if punkte is not None else np.zeros((h, w, 4), np.uint8)
        else:
            bg = verlauf(w, h)
            erg[name] = umriss(punkte, w, h, rand=0.14, staerke=0.35, hintergrund=bg) if punkte is not None else bg
    return erg


# ----------------------------------------------------------------------------- Ressourcen
def ressourcen(code: str, bilder_: Dict[str, np.ndarray], namen: Optional[Sequence[str]] = None):
    """GfxSurfaceRes + GfxSRVResource je Bild (``modell_import.Ressource``), Aufbau wie im Portimão-Mod. ``namen``:
    nur diese Bilder (Standard alle)."""
    from ego import grafik, grafik_textur_schreiben as gts, modell_import as mi
    erg = []
    for name, (w, h, art) in UI_TEXTUREN.items():
        if namen is not None and name not in namen:
            continue
        a = np.asarray(bilder_[name], np.uint8)
        if a.shape != (h, w, 4):
            raise ValueError("Menu image %s must be %d×%d RGBA, not %s" % (name, w, h, a.shape))
        k = kennung(code, name)
        kopf = grafik.TEXTUR_KOPF.pack(2, mi.TEXTUR_FLAGS, UI_FORMAT, w, h, 1, 1, 1, 0, 0)
        daten = gts.bild_kodieren(a, UI_FORMAT)
        erg.append(mi.Ressource(k + ".image", "GfxSurfaceRes",
                                [(b"temp", kopf, mi.FRAGMENT_FLAGS, True), (b"temp", daten, mi.FRAGMENT_FLAGS, True)],
                                grafik.TYP_UNBEKANNT["GfxSurfaceRes"]))
        # letztes Feld = 1 wie bei allen Menütexturen des Mods (Sichtart 6 ist eine Array-Ansicht; 0 Ebenen ließen das
        # Spiel beim Laden die Grafikkarte verlieren: „GPU was removed“, 1.12.2026)
        sicht = grafik.TexturSicht(art, UI_FORMAT, 0, 1, 0, UI_SICHT_EBENEN, k + ".image")
        erg.append(mi._res(k, "GfxSRVResource", sicht.to_bytes()))
    return erg


def einsetzen(archiv, code: str, punkte=None, protokoll=None) -> dict:
    """Menübilder unter ``code`` ins Archiv (vorhandene Kennungen werden ersetzt). Rückgabe: ``images.json``-Inhalt."""
    from ego import modell_import as mi
    b = bilder(punkte)
    mi.in_archiv(archiv, ressourcen(code, b), ersetzen=True)
    if protokoll:
        protokoll("Menübilder selbst gezeichnet: %d Texturen" % len(b))
    return images_json(code)


#: Bilder, die ein Bau mit Spielträger aus der eigenen Strecke neu zeichnet (Umriss: ``spiel_minimap``, Flagge:
#: ``spiel_flagge`` oder die Zielflagge des Trägers)
VORSCHAUEN = ("preview_background", "preview_scene_1", "preview_scene_2", "preview_scene_3", "preview_small",
              "session_image")

def ladebilder_quellen(projekt, custom=None):
    project = Path(projekt)
    paths = {role: str((project / value).resolve())
             for role, value in (custom or {}).items() if role in VORSCHAUEN and value}
    for name in set(paths.values()):
        path = Path(name)
        try:
            with Image.open(path) as photo:
                photo.verify()
        except (OSError, ValueError) as error:
            raise ValueError(f"Cannot read loading image {path}: {error}") from error
    credits = project / "loading_images" / "Photo credits.txt"
    if paths and credits.is_file():
        paths["credits"] = str(credits.resolve())
    return paths


def ladebilder_schnappschuss(paths, input_folder):
    folder = Path(input_folder) / "loading_images"
    folder.mkdir(exist_ok=True)
    return {name: shutil.copy2(path, folder / (name + Path(path).suffix)) for name, path in paths.items()}


def ladebilder_einsetzen(archiv, code: str, paths) -> list:
    from ego import modell_import as mi

    images = {}
    for role in VORSCHAUEN:
        if role not in paths:
            continue
        width, height, _ = UI_TEXTUREN[role]
        with Image.open(paths[role]) as source:
            photo = ImageOps.exif_transpose(source).convert("RGBA")
            images[role] = np.asarray(ImageOps.fit(photo, (width, height), Image.Resampling.LANCZOS))
    mi.in_archiv(archiv, ressourcen(code, images, list(images)), ersetzen=True)
    return list(images)


def vorschauen_ersetzen(archiv, code: str, punkte) -> list:
    """Vorschaubilder des Trägers durch den Umriss der eigenen Strecke ersetzen (Kennungen bleiben)."""
    from ego import modell_import as mi
    b = bilder(punkte)
    mi.in_archiv(archiv, ressourcen(code, b, VORSCHAUEN), ersetzen=True)
    return list(VORSCHAUEN)
