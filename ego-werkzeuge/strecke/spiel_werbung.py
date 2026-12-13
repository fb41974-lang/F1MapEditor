"""Place stock advertising panels along exported concrete walls, guardrails and catch fences."""
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import hashlib
import uuid

import numpy as np

from ego import erp, grafik, pkg
from . import platzierung, spiel_barrieren, streckencode, umgebung

PANEL = "eaid://environment_package/tracks/silverstone/objects/idf/sil_sponsor_multi.sponsor_174.idf"
BINDING = "eaid://environment_package/tracks/silverstone/objects/idf/sil_sponsor_multi.emb?context=default"
DONORS = {
    "silverstone": ("msc", "dhl", "pirelli", "aramco_blue", "qatar_airways"),
    "baku": ("pirelli", "qatar_airways", "msc", "liqui_moli"),
    "monaco": ("aramco_blue", "salesforce", "pirelli", "qatar_airways"),
}


def _index(tracks, code, stack):
    folder = Path(tracks) / code
    paths = [folder / "wep" / f"{code}_f1.erp", folder / f"{code}_common.erp",
             folder / "wep" / f"{code}_common.erp", folder / f"{code}.erp"]
    index = grafik.RessourcenIndex()
    for path in paths:
        if path.is_file():
            index.hinzufuegen(stack.enter_context(erp.open_erp(path)))
    return index


def _copy_resources(archive, index, keys):
    """Keep the original game mipmap paths, as used in the sponsor placement test."""
    known = {r.identifier for r in archive}
    pending = list(keys)
    while pending:
        key = pending.pop()
        if key in known:
            continue
        source = index.get(key)
        if source is None:
            raise umgebung.UmgebungFehler("Missing sponsor asset: " + key)
        resource = archive.add_resource(key, source.resource_type,
                                        [(f.name, f.read()) for f in source.fragments], unknown=source.unknown)
        for fragment, original in zip(resource.fragments, source.fragments):
            fragment.flags = original.flags
        known.add(key)
        dependencies, _ = streckencode._verweise_ressource(source)
        pending.extend(dependencies)


def _brand(brands, side, station):
    # Trackside sponsors are repeated in runs. Leave the same breaks and brand
    # choices when rebuilding an unchanged circuit.
    block = int(station // 52)
    if station % 52 >= 36:
        return None
    value = hashlib.blake2s(f"{side}/{block}".encode(), digest_size=2).digest()
    return brands[int.from_bytes(value, "little") % len(brands)]


def einsetzen(archive, code, barriers, tracks, donor, *, mauern=()):
    eligible = {"fangzaun_auf_mauer", "leitplanke", "fangzaun"}
    guides = [(index, b) for index, b in enumerate(barriers, 1)
              if b["art"] in eligible and not b.get("boxenmauer")]
    guides.extend((index, wall) for index, wall in enumerate(mauern, len(barriers) + 1))
    if not guides:
        return {"panels": 0, "brands": {}}
    with ExitStack() as stack:
        geometry = _index(tracks, "silverstone", stack)
        artwork = geometry if donor == "silverstone" else _index(tracks, donor, stack)
        if geometry.get(PANEL + "?model") is None:
            raise umgebung.UmgebungFehler("Silverstone's stock F1 archive is required for the wall panel model.")
        mesh = grafik.modell_laden(geometry, PANEL + "?context=render", lod=0)
        slots = {part.material for part in mesh.netze}
        if slots != {"15"}:
            raise umgebung.UmgebungFehler("The stock sponsor panel material slots have changed.")
        _copy_resources(archive, geometry, [PANEL + "?model", PANEL + "?render"])
        vertices = np.concatenate([part.positionen for part in mesh.netze])
        low, high = vertices.min(axis=0), vertices.max(axis=0)
        pivot = np.array([(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2])
        source_binding = geometry[BINDING]
        materials = {r.identifier.rsplit("/", 1)[-1]: r.identifier
                     for r in artwork.alle("GfxMaterialRes")}
        available = {brand: materials[f"sp_panel_{brand}.material"] for brand in DONORS[donor]
                     if f"sp_panel_{brand}.material" in materials}
        if not available:
            raise umgebung.UmgebungFehler("No stock wall sponsor materials found for " + donor)
        _copy_resources(archive, artwork, available.values())
        bindings = {}
        for brand, material in available.items():
            key = f"eaid://environment_package/tracks/{code}/objects/idf/mapeditor_sponsor_{brand}.emb?context=default"
            binding = grafik.MaterialBindung(["15"], [material], [0]).to_bytes()
            resource = archive.add_resource(key, source_binding.resource_type,
                                            [(source_binding.fragments[0].name, binding)],
                                            unknown=source_binding.unknown)
            resource.fragments[0].flags = source_binding.fragments[0].flags
            bindings[brand] = key

    layer_resource, layer = umgebung._layer(archive, umgebung.LAYER_KULISSE, code)
    package = pkg.lesen(layer_resource.data())
    instances = package.instanzen()
    existing = {i.name: i for i in instances}
    register = instances, set(existing), {i.uniqueid for i in instances}
    template = umgebung._vorlage(package, layer)
    brands = tuple(bindings)
    counts = Counter()
    for index, piece in guides:
        brand = _brand(brands, piece["seite"], piece["s_m"])
        if brand is None:
            continue
        art = piece["art"]
        if art == "mauer":
            matrix = platzierung.matrix(piece["matrix"])
        else:
            parent = existing.get(f"{layer}${spiel_barrieren.PRAEFIX}{index:05d}")
            if parent is None or not parent.matrix:
                continue
            matrix = parent.matrix
        frame = np.asarray(matrix).reshape(4, 4)
        tangent, up, normal = frame[:3, :3]
        length = np.linalg.norm(tangent) * piece["kasten"][0]
        if length < 0.6:
            continue
        if art in ("mauer", "fangzaun_auf_mauer"):
            height = min(0.74, piece.get("mauerhoehe", 1.0) - 0.2)
            bottom = -height - 0.14
            offset = 0.16 if art == "fangzaun_auf_mauer" else 0.14
        elif art == "leitplanke":
            height, bottom, offset = 0.40, 0.36, 0.09
        else:
            height, bottom, offset = 0.67, 0.23, 0.14
        if height < 0.15:
            continue
        pose = np.eye(4)
        pose[0, :3] = -tangent / np.linalg.norm(tangent) * (length - 0.13) / (high[0] - low[0])
        pose[1, :3] = up * height / (high[1] - low[1])
        pose[2, :3] = -normal
        anchor = frame[3, :3] + tangent * piece["kasten"][0] / 2 + up * bottom - normal * offset
        pose[3, :3] = anchor - pivot @ pose[:3, :3]
        name = f"{layer}$mapeditor_sponsor_{index:05d}"
        uid = uuid.uuid5(uuid.NAMESPACE_URL, name).bytes
        instance = pkg.instanz_hinzufuegen(package, template, pose[3, :3], name, uid, register=register)
        umgebung._text_setzen(package, instance.block, ("overrides", "Model", "model"), PANEL + "?context=render")
        umgebung._text_setzen(package, instance.block, ("overrides", "Model", "mat binding"), bindings[brand])
        pkg.instanz_matrix_setzen(package, instance, pose.ravel())
        counts[brand] += 1
    layer_resource.set_fragment_data(0, pkg.schreiben(package))
    return {"panels": sum(counts.values()), "brands": dict(counts)}
