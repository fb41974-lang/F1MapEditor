"""Transfer stock grandstand seating to the exported scenery instances."""
import copy
from pathlib import Path
import re
import struct
import uuid

import numpy as np

from ego import erp, grafik, pkg


def _read(resource):
    return pkg.lesen(resource.fragments[0].read())


def _field(package, block, *keys):
    for key in keys[:-1]:
        block = package.feld(block, key).wert.ziel
    return package.feld(block, keys[-1])


def _list(package, key):
    return _field(package, package.wurzel.ziel, key).wert.ziel


def _set(package, block, keys, value):
    field = _field(package, block, *keys)
    if isinstance(value, str):
        encoded = value.encode("utf-8")
        value = bytes([len(encoded)]) + encoded + b"\0"
    elif isinstance(value, int):
        value = struct.pack("<I", value)
    field.wert = package.neuer_wert(field.wert, value)


def _copy_tree(source, target, block, values):
    def shape(table):
        return table.kennung, table.datentyp, table.elementgroesse

    tables = {shape(ref.ziel): i for i, ref in enumerate(target.tabellen.ziel.werte)
              if ref.ziel and ref.ziel.kennung in (b"!sbi", b"!vbi")}
    blocks = {}

    def reference(ref):
        if ref.typ == 128:
            return pkg.Verweis(128, 0, visit(ref.ziel))
        key = id(source), ref.typ, ref.index
        if key not in values:
            table = source.tabelle(ref)
            if table.kennung == b"!sbi":
                start, size = ref.index, table.daten[ref.index] + 2
            else:
                size = table.elementgroesse
                start = ref.index * size
            template = pkg.Verweis(tables[shape(table)], 0)
            values[key] = target.neuer_wert(template, table.daten[start:start + size])
        return copy.copy(values[key])

    def visit(block):
        if id(block) not in blocks:
            if block.kennung not in (b"!ili", b"!idi"):
                raise pkg.PkgFormatError("Unsupported crowd block: %r" % block.kennung)
            result = blocks[id(block)] = copy.copy(block)
            result.offset, result.davor = 0, b""
            result.felder = [pkg.Feld(reference(f.name), reference(f.wert), f.hash) for f in block.felder]
            result.werte = [reference(ref) for ref in block.werte]
        return blocks[id(block)]

    result = visit(block)
    index = target.bloecke.index(target.tabellen.ziel)
    target.bloecke[index:index] = blocks.values()
    return result


def _model(instance):
    return str(instance.modell).split("?", 1)[0].removesuffix(".idf")


def _instances(archive):
    for resource in archive.find_all("WOInstances"):
        yield from _read(resource).instanzen()


def _zone_id(instance):
    return instance._wert("overrides", "CrowdZone", "id")


def _layouts(donor, archive, code, models):
    prefix = "eaid://environment_package/tracks/" + code
    lr = donor.find(f"{prefix}/wep/{code}-grandstand-crowd.layer")
    cr = donor.find(f"{prefix}/crowd/{code}.crowdplacement")
    if not lr or not cr:
        return {}
    layer, crowd = _read(lr), _read(cr)
    instances = {_zone_id(i): i for i in layer.instanzen() if i._wert("template") == "CrowdZone" and i.matrix}
    blocks = {crowd.wert(_field(crowd, v.ziel, "id").wert): v.ziel for v in _list(crowd, "zones").werte}
    positions = {}
    for seat in pkg.zuschauer(crowd, {k: i.matrix for k, i in instances.items()}):
        if seat["weltposition"] is not None:
            positions.setdefault(seat["zone"], []).append([*seat["weltposition"], 1.0])
    points = {key: np.array(seats) for key, seats in positions.items()}
    layouts = {}
    for stand in _instances(donor):
        model = _model(stand)
        if model not in models or not stand.matrix:
            continue
        try:
            mesh = grafik.modell_laden([archive, donor], stand.modell, lod=0)
        except (KeyError, ValueError):
            continue
        if not mesh.netze:
            continue
        vertices = np.concatenate([n.positionen for n in mesh.netze])
        low, high = vertices.min(axis=0) - 0.35, vertices.max(axis=0) + 0.35
        matrix = np.array(stand.matrix).reshape(4, 4)
        inverse = np.linalg.inv(matrix)
        selected = []
        for key, seats in points.items():
            local = (seats @ inverse)[:, :3]
            if np.all((local >= low) & (local <= high)):
                selected.append(key)
        count = sum(len(points[key]) for key in selected)
        if count and (model not in layouts or count > layouts[model][0]):
            layouts[model] = count, matrix, layer, crowd, [(instances[k], blocks[k]) for k in selected]
    return layouts


def einsetzen(archive, code, tracks):
    """Set the crowd layer after world cleanup, using the donor track of each model."""
    prefix = "eaid://environment_package/tracks/" + code
    layer_resource = archive.find(f"{prefix}/wep/{code}-grandstand-crowd.layer")
    crowd_resource = archive.find(f"{prefix}/crowd/{code}.crowdplacement")
    targets = [i for i in _instances(archive)
               if i.matrix and str(i.name).startswith("dressing$umg_")
               and "grandstand" in _model(i).rsplit("/", 1)[-1].lower()]
    layouts, unmatched = {}, []
    donors = {}
    for target in targets:
        match = re.match(r"eaid://environment_package/tracks/([^/]+)/", _model(target))
        if match:
            donors.setdefault(match[1], set()).add(_model(target))
    for donor, models in donors.items():
        for path in (Path(tracks) / donor / "wep" / f"{donor}_common.erp",
                     Path(tracks) / donor / f"{donor}.erp"):
            if path.is_file():
                with erp.open_erp(path) as source:
                    layouts.update(_layouts(source, archive, donor, models - layouts.keys()))
    matched = [i for i in targets if _model(i) in layouts]
    unmatched = sorted({_model(i) for i in targets if _model(i) not in layouts})
    if not matched:
        return {"stands": 0, "spectators": 0, "unmatched": unmatched}
    if layer_resource is None or crowd_resource is None:
        raise ValueError("The selected carrier has no grandstand crowd layer or placement resource.")
    _, _, origin_layer, origin_crowd, _ = layouts[_model(matched[0])]
    layer = copy.deepcopy(origin_layer)
    crowd = copy.deepcopy(origin_crowd)
    placements = [i for i in layer.instanzen() if i._wert("template") == "CrowdPlacement"]
    placement, = placements
    _set(layer, placement.block, ("overrides", "CrowdPlacement", "placement"), crowd_resource.identifier)
    layer_list, crowd_list = _list(layer, "instances"), _list(crowd, "zones")
    layer_list.werte = [pkg.Verweis(128, 0, placement.block)]
    crowd_list.werte = []
    _list(crowd, "fin_zones").werte = []
    layer_values, crowd_values = {}, {}
    zone_id, total = 1000000, 0
    for target in matched:
        count, stock, source_layer, source_crowd, zones = layouts[_model(target)]
        transform = np.linalg.inv(stock) @ np.array(target.matrix).reshape(4, 4)
        for source_zone, members in zones:
            zone = _copy_tree(source_layer, layer, source_zone.block, layer_values)
            matrix = np.array(source_zone.matrix).reshape(4, 4) @ transform
            pkg.instanz_matrix_setzen(layer, pkg.Instanz(layer, zone, len(layer_list.werte)), matrix.ravel())
            _set(layer, zone, ("overrides", "CrowdZone", "id"), zone_id)
            _set(layer, zone, ("name",), f"crowd_grandstand$CrowdZone_{zone_id}")
            _set(layer, zone, ("uniqueid",), uuid.uuid5(uuid.NAMESPACE_URL, f"{code}/crowd/{zone_id}").bytes)
            layer_list.werte.append(pkg.Verweis(128, 0, zone))
            data = _copy_tree(source_crowd, crowd, members, crowd_values)
            _set(crowd, data, ("id",), zone_id)
            crowd_list.werte.append(pkg.Verweis(128, 0, data))
            zone_id += 1
        total += count
    _set(crowd, crowd.wurzel.ziel, ("num_zone_members",), total)
    for resource, package in ((layer_resource, layer), (crowd_resource, crowd)):
        raw = pkg.schreiben(package)
        if pkg.lesen(raw).pruefen()["hashabweichungen"]:
            raise pkg.PkgFormatError("Invalid generated crowd resource")
        resource.fragments[0].set_data(raw)
        resource.update_hash()
    return {"stands": len(matched), "spectators": total, "unmatched": unmatched}
