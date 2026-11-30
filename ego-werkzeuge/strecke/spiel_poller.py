"""Umstoßbare Eckpoller im Bau (I8-12, 30.11.2026): Klone einer Träger-``PhysicsEntity`` mit dem Spielpoller.

Lagen kommen aus dem Generator (``strecke/poller.py``, Logik ``poller``). Vorlage ist eine ``PhysicsEntity`` der Ebene
``objects_sponsors`` des Trägers mit den Komponenten Render, PhysicsSystem, Model, WorldObject (Portimão:
``dynamic_sponsor_block_a``, gleicher Aufbau wie die Poller der Spielstrecken). Der Klon bekommt Modell, Materialbindung,
Physikkörper und Physik-Materialbindung des Pollers ``dynamic_corner_bollard_a``.

Die Ressourcen (Modell samt LOD-Netzen und Puffern, Bruchstücke ``chunk_01``/``chunk_02``, Material, Texturen,
``PYRB``) übernimmt der Bau nur lesend aus einer Spielstrecke des Nutzers (``QUELLEN``) in sein lokales Paket, wie die
Katalogmodelle der Umgebung (``umgebung.ressourcen_kopieren``); Mip-Stufen landen unter ``mipmaps/pol_<Datei>``.

Muss vor ``spiel_welt.welt_aufraeumen`` laufen: Die Vorlage wird dort entfernt, die Klone (neue IDs, Name
``objects_sponsors$mapeditor_poller_NNN``) bleiben wie die Startampel-Klone.
"""
import os
import uuid

from ego import pkg

from . import platzierung, spiel_welt, umgebung
from .poller import POLLER_MODELL

EBENE = "objects_sponsors"
PRAEFIX = "mapeditor_poller_"
VORLAGE_KOMPONENTEN = {"Render", "PhysicsSystem", "Model", "WorldObject"}
#: Spielstrecken mit dem Poller (analyse/poller_spielstrecken.py), relativ zu …/environment_package/tracks
QUELLEN = ("miami/wep/miami_f1.erp", "bahrain/wep/bahrain_f1.erp", "mexico/wep/mexico_f1.erp",
           "las_vegas/wep/las_vegas_f1.erp", "catalunya/wep/catalunya_f1.erp", "abu_dhabi/abu_dhabi_common.erp")
MATERIAL = "orange"


class PollerFehler(RuntimeError):
    pass


def ist_poller(name) -> bool:
    return str(name).split("$")[-1].startswith(PRAEFIX)


def _kennungen(m=POLLER_MODELL):
    return {"model": m + ".idf?context=render", "mat": m + ".emb?context=" + MATERIAL,
            "physik": m + ".idf?context=physics_objects"}


def quelle_finden(spielordner) -> str:
    """Erste Spieldatei aus ``QUELLEN``, die den Poller enthält (nur lesend)."""
    from ego import erp
    basis = os.path.join(spielordner, "2025_asset_groups", "environment_package", "tracks")
    for rel in QUELLEN:
        pfad = os.path.join(basis, *rel.split("/"))
        if not os.path.exists(pfad):
            continue
        with erp.open_erp(pfad) as a:
            if a.find(POLLER_MODELL + ".idf?model") is not None:
                return pfad
    raise PollerFehler("No game track with the corner bollard found (looked in %s)" % ", ".join(QUELLEN))


def _vorlage(p):
    for i in p.instanzen():
        if i._wert("template") != "PhysicsEntity" or str(i.name).split("$")[-1].startswith("mapeditor_"):
            continue
        if set(spiel_welt.komponenten(p, i)) == VORLAGE_KOMPONENTEN and i.modell:
            return i
    raise PollerFehler("Carrier layer %s has no PhysicsEntity to clone" % EBENE)


def ressourcen_uebernehmen(archiv, code, spielordner=None, protokoll=None):
    """Poller-Ressourcen aus der Spielstrecke ins Archiv; Rückgabe (neue Ressourcen, Mips [(Name im ZIP, Spieldatei)])."""
    log = protokoll or (lambda *_: None)
    so = umgebung.spielordner_finden(spielordner)
    quelle = quelle_finden(so)
    log("Poller: Ressourcen aus %s übernehmen …" % os.path.relpath(quelle, so))
    idx = umgebung._ressourcen_index(quelle)
    try:
        m = POLLER_MODELL
        start = [m + ".idf?model", m + ".idf?render", m + ".emb?context=" + MATERIAL, m + ".idf?context=physics_objects"]
        for teil in ("chunk_01", "chunk_02"):
            c = "%s.idf-%s_%s" % (m, m.rsplit("/", 1)[-1], teil)
            start += [k for k in (c + "?model", c + "?render") if idx.get(k) is not None]
        neu, mips, offen = umgebung.ressourcen_kopieren(archiv, idx, start, code, so, praefix="pol_")
    finally:
        idx.schliessen()
    fehlt = [k for k in (POLLER_MODELL + ".idf?model", POLLER_MODELL + ".idf?render",
                         POLLER_MODELL + ".emb?context=" + MATERIAL, POLLER_MODELL + ".idf?context=physics_objects")
             if archiv.find(k) is None]
    if fehlt:
        raise PollerFehler("Bollard copied incompletely, missing: %s" % ", ".join(fehlt))
    return neu, mips, offen, quelle


def poller_setzen(archiv, zustand, poller, spielordner=None, protokoll=None) -> dict:
    """Poller aus der Generatorlogik (Generatorsystem) als Klone in ``objects_sponsors`` setzen."""
    bericht = {"gesetzt": 0, "ressourcen_neu": 0, "mipmaps": [], "offen": [], "quelle": None}
    if not poller:
        return bericht
    neu, mips, offen, quelle = ressourcen_uebernehmen(archiv, zustand.code, spielordner, protokoll)
    bericht.update(ressourcen_neu=len(neu), mipmaps=sorted(set(mips)), offen=offen, quelle=os.path.basename(quelle))
    r = spiel_welt.layer_ressourcen(archiv, zustand.code).get(EBENE)
    if r is None:
        raise PollerFehler("Carrier has no layer %s" % EBENE)
    p = pkg.lesen(r.fragments[0].read())
    vorlage = _vorlage(p)
    k = _kennungen()
    for nr, pl in enumerate(poller, 1):
        welt = [float(v) for v in platzierung.punkte(pl["position"])]
        name = "%s$%s%03d" % (EBENE, PRAEFIX, nr)
        uid = uuid.uuid5(uuid.NAMESPACE_URL, "ego-strecke:poller:" + name).bytes
        inst = pkg.instanz_hinzufuegen(p, vorlage.index, welt, name, uid)
        umgebung._text_setzen(p, inst.block, ("overrides", "Model", "model"), k["model"])
        umgebung._text_setzen(p, inst.block, ("overrides", "Model", "mat binding"), k["mat"])
        umgebung._text_setzen(p, inst.block, ("overrides", "PhysicsSystem", "System Asset"), k["physik"])
        umgebung._text_setzen(p, inst.block, ("overrides", "PhysicsSystem", "Material Binding"), k["mat"])
        pkg.instanz_matrix_setzen(p, inst, platzierung.matrix(pl["matrix"]))
        bericht["gesetzt"] += 1
    p.pruefen()
    r.set_fragment_data(0, pkg.schreiben(p))
    bericht["vorlage"] = vorlage.name
    return bericht
