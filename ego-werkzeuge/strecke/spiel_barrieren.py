"""Barrierenreihen im Bau (I8-15, 4.12.2026): Modelle aus ``logik["barrieren"]`` (``strecke/barrieren.py``) setzen.

Wie die Kulisse (``umgebung.einsetzen``): statische Klone einer Träger-Instanz der Ebene ``dressing`` mit Modell und
Materialbindung, Lagematrix aus dem Generator (``platzierung.matrix``). Modelle, die der Träger nicht hat, kommen samt
Abhängigkeiten nur lesend aus einer Spielstrecke des Nutzers (``QUELLEN``, Bestand ``analyse/barrieren_bestand.py``);
Mip-Stufen unter ``mipmaps/bar_<Datei>``. Die Kollision bleibt die (unsichtbare) Mauer in ``TRN~``.

Muss wie die Kulisse vor ``spiel_welt.welt_aufraeumen`` laufen (Klone mit neuen IDs bleiben, die Vorlage geht).
"""
import os
import uuid
from collections import Counter

from ego import grafik, pkg

from . import platzierung, umgebung

PRAEFIX = "mapeditor_barriere_"
#: Spielstrecken mit dem Modell (relativ zu …/environment_package/tracks), erste vorhandene gilt
QUELLEN = {
    "core_armco_a": ("abu_dhabi/wep/abu_dhabi_common.erp", "brazil/wep/brazil_common.erp",
                     "catalunya/wep/catalunya_common.erp", "hungaroring/wep/hungaroring_common.erp"),
    "s_tecpro_dynamic_main_a": ("mexico/wep/mexico_common.erp", "montreal/wep/montreal_common.erp",
                                "singapore/wep/singapore_common.erp"),
    "physical_tyres_base_static_a": ("monza/wep/monza_common.erp", "shanghai/wep/shanghai_common.erp",
                                     "spa_francorchamps/wep/spa_francorchamps_common.erp"),
    "core_barr_debris_b": ("austria/wep/austria_common.erp", "bahrain/wep/bahrain_common.erp",
                           "jeddah/wep/jeddah_common.erp"),
}


class BarrierenFehler(RuntimeError):
    pass


def ist_barriere(name) -> bool:
    return str(name).split("$")[-1].startswith(PRAEFIX)


def _quellen(modell):
    name = modell.rsplit("/", 1)[-1]
    for stamm, liste in QUELLEN.items():
        if name.startswith(stamm):
            return liste
    raise BarrierenFehler("No source track known for barrier model %s" % name)


def _kennungen(m):
    return [m + ".idf?model", m + ".idf?render", m + ".emb?context=default"]


def ressourcen_uebernehmen(archiv, modelle, code, spielordner=None, protokoll=None):
    """Fehlende Barrierenmodelle samt Abhängigkeiten aus den Spielstrecken ins Archiv; Rückgabe (neu, mips, offen)."""
    from ego import erp
    log = protokoll or (lambda *_: None)
    so = umgebung.spielordner_finden(spielordner)
    if so is None:
        raise BarrierenFehler("Game folder not found (needed for barrier models)")
    basis = os.path.join(so, "2025_asset_groups", "environment_package", "tracks")
    fehlen = [m for m in modelle if any(archiv.find(k) is None for k in _kennungen(m))]
    je_quelle = {}
    for m in fehlen:
        for rel in _quellen(m):
            pfad = os.path.join(basis, *rel.split("/"))
            if not os.path.exists(pfad):
                continue
            with erp.open_erp(pfad) as a:
                if all(a.find(k) is not None for k in _kennungen(m)):
                    je_quelle.setdefault(pfad, []).append(m)
                    break
        else:
            raise BarrierenFehler("Barrier model %s not found in your game (looked in %s)"
                                  % (m.rsplit("/", 1)[-1], ", ".join(_quellen(m))))
    alle_neu, mips, offen = [], {}, []
    for pfad, liste in sorted(je_quelle.items()):
        log("Barrieren: %d Modell(e) aus %s kopieren …" % (len(liste), os.path.relpath(pfad, so)))
        idx = umgebung._ressourcen_index(pfad)
        try:
            start = [k for m in liste for k in _kennungen(m)]
            start.extend(k for palette in _farbbindungen(idx.alle(), liste).values() for k in palette)
            neu, mp, of = umgebung.ressourcen_kopieren(archiv, idx, start, code, so, praefix="bar_")
        finally:
            idx.schliessen()
        alle_neu += neu
        offen += of
        for name, datei in mp:
            mips.setdefault(name, datei)
    unvollstaendig = [k for m in modelle for k in _kennungen(m) if archiv.find(k) is None]
    if unvollstaendig:
        raise BarrierenFehler("Barrier models copied incompletely, missing: %s" % ", ".join(unvollstaendig[:4]))
    return alle_neu, sorted(mips.items()), offen


def _farbbindungen(archiv, modelle):
    """Use stock finishes only when their material slots match the barrier."""
    ersatz = {}
    ressourcen = {r.identifier: r for r in archiv}
    for modell in modelle:
        stamm = modell.rsplit("/", 1)[-1]
        if stamm == "physical_tyres_base_static_a":
            namen = ("physical_tyres_base_a", stamm)
            farben = (("stripe_red", "red"), ("white",))
        elif stamm == "s_tecpro_dynamic_main_a":
            namen = (stamm,)
            farben = (("red",), ("grey", "gray", "charcoal", "white"))
        else:
            continue
        standard = ressourcen.get(modell + ".emb?context=default")
        if standard is None:
            continue
        slots = set(grafik.MaterialBindung.aus_bytes(standard.data()).slots)
        palette = []
        for varianten in farben:
            waehle = None
            for farbe in varianten:
                suffixe = tuple("/" + name + ".emb?context=" + farbe for name in namen)
                for kennung, ressource in ressourcen.items():
                    if not kennung.endswith(suffixe):
                        continue
                    bindung = grafik.MaterialBindung.aus_bytes(ressource.data())
                    if slots <= set(bindung.slots) and all(
                            bindung.material_fuer(slot) in ressourcen for slot in slots):
                        waehle = kennung
                        break
                if waehle:
                    break
            if waehle:
                palette.append(waehle)
        if len(palette) == len(farben):
            ersatz[modell] = palette
    return ersatz


def einsetzen(archiv, zustand, barrieren, spielordner=None, protokoll=None) -> dict:
    """Barrierenreihen (Generatorsystem) als Klone in die Ebene ``dressing`` setzen; Bericht mit ``mipmaps``."""
    bericht = {"gesetzt": 0, "je_art": {}, "ressourcen_neu": 0, "mipmaps": [], "offen": []}
    if not barrieren:
        return bericht
    modelle = sorted({b["modell"] for b in barrieren})
    neu, mips, offen = ressourcen_uebernehmen(archiv, modelle, zustand.code, spielordner, protokoll)
    bericht.update(ressourcen_neu=len(neu), mipmaps=mips, offen=offen)
    r, im_traeger = umgebung._layer(archiv, umgebung.LAYER_KULISSE, zustand.code)
    p = pkg.lesen(r.fragments[0].read())
    vorlage = umgebung._vorlage(p, im_traeger)
    farbbindungen = _farbbindungen(archiv, modelle)
    for nr, b in enumerate(barrieren, 1):
        m = platzierung.matrix(b["matrix"])
        name = "%s$%s%05d" % (im_traeger, PRAEFIX, nr)
        uid = uuid.uuid5(uuid.NAMESPACE_URL, "ego-strecke:barriere:" + name).bytes
        inst = pkg.instanz_hinzufuegen(p, vorlage, [float(v) for v in m[12:15]], name, uid)
        umgebung._text_setzen(p, inst.block, ("overrides", "Model", "model"), b["modell"] + ".idf?context=render")
        palette = farbbindungen.get(b["modell"])
        bindung = palette[((b["nr"] - 1) // 3) % len(palette)] if palette else b["modell"] + ".emb?context=default"
        umgebung._text_setzen(p, inst.block, ("overrides", "Model", "mat binding"), bindung)
        pkg.instanz_matrix_setzen(p, inst, [float(v) for v in m])
        bericht["gesetzt"] += 1
    p.pruefen()
    r.set_fragment_data(0, pkg.schreiben(p))
    bericht["je_art"] = dict(Counter(b["art"] for b in barrieren))
    bericht["modelle"] = dict(Counter(b["modell"].rsplit("/", 1)[-1] for b in barrieren))
    return bericht
