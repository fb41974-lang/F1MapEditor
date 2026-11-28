"""Neutrale Streckenlogik im Zuschnitt von TrackSpace, AISplineData, TS, TM und pkg.

Alle Fortschrittswerte beziehen sich auf die 3D-Polygonbogenlänge der ausgegebenen TrackSpace-Spline
ab Knoten 0. Die Hauptlinie ist geschlossen, pit_1 offen. Koordinaten: Meter, XYZ, Y oben,
rechtshändig; KI-Normalen zeigen nach rechts. Die Regeln für erzeugte Zonen sind
Entwurfsentscheidungen, keine Spieltestbelege.
"""

import uuid
import numpy as np
from . import zonen
from .mittellinie import laeufe, periodisch_interp
from .geometrie import STARTPLATZ_QUER_M
from .querprofil import (
    boxen_spurversatz,
    boxen_u,
    pit_entry_inset,
)

# Portimão's early exit has about 1.5–2 m between the pit driving limit and
# its outer TrackSpace edge. Keep that lookup strip separate from the paint.
PIT_EXIT_LOOKUP_MARGIN_M = 1.75


def _einheit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _punkt(ml, s, d):
    st = ml.stationen(np.atleast_1d(s))
    d = np.broadcast_to(d, st.s.shape)
    p = st.punkt(d)
    p[:, 1] = ml.hoehe_quer(st, d)
    return p


def _polygon_s(pos, geschlossen):
    p = np.vstack([pos, pos[:1]]) if geschlossen else pos
    return np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]


def _smoothstep5(t):
    """Quintic blend with zero slope and curvature at both ends."""
    t = np.clip(np.asarray(t, float), 0.0, 1.0)
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def _pit_racing_weight(u, boundary_end, racing_join):
    """Blend between the open end of the pit corridor and the racing line."""
    span = racing_join - boundary_end
    if span == 0.0:
        return np.zeros_like(u)
    return _smoothstep5((u - boundary_end) / span)


class Fortschritt:
    """Zuordnung Entwurfsbogenlänge -> Bogenlänge der tatsächlich exportierten Knoten."""

    def __init__(self, s, pos, geschlossen=False, laenge=None):
        self.s = np.r_[s, laenge] if geschlossen else np.asarray(s)
        self.bogen = _polygon_s(pos, geschlossen)
        self.laenge = float(self.bogen[-1])
        self.periode = laenge if geschlossen else None

    def an(self, s):
        s = np.asarray(s, dtype=float)
        if self.periode is not None:
            s = np.mod(s, self.periode)
        return np.interp(s, self.s, self.bogen) / self.laenge


def _matrix(pos, vorwaerts, oben=(0.0, 1.0, 0.0)):
    """pkg-Zeilenvektormatrix; lokale +Z vorwärts, -X rechts, +Y oben.

    Beleg: Bahrain-VehiclePlacement, alle 22 GridSlot-Matrizen mit +Z entlang der Startgeraden
    zur Pole (Skalarprodukt 0,99909…0,99948). Kein Spieltest.
    """
    t = _einheit(np.asarray(vorwaerts, float))
    rechts = _einheit(np.cross(t, oben))
    up = _einheit(np.cross(rechts, t))
    m = np.eye(4)
    m[:3, :3] = [-rechts, up, t]
    m[3, :3] = pos
    return m.ravel().tolist()


def _tor(ml, qp, s, param):
    st = ml.stationen(np.atleast_1d(s))
    p, _ = qp.an(st.s, ml.laenge)
    aussen = param['barriere']['dicke']
    ds = (-(st.wr + p['rechts']['e'][:, 5] + aussen), -st.wr, st.wl, st.wl + p['links']['e'][:, 5] + aussen)
    pkt = [_punkt(ml, st.s, d) for d in ds]
    return [dict(zip(('point1', 'point2', 'point3', 'point4'), [v[i].tolist() for v in pkt])) for i in range(len(st.s))]


def _volumes(tore, geschlossen, name, typ):
    n = len(tore) if geschlossen else len(tore) - 1
    return {
        'name': name,
        'type': typ,
        'closed': geschlossen,
        'numVolumes': n,
        'volumes': [{'id': i, 'gates': [tore[i], tore[(i + 1) % len(tore)]]} for i in range(n)],
    }


def _querabstand(pos, normale, rand, index, erwartet, fenster=70):
    """Schnitt mit benachbarten Randsegmenten statt nur Projektion auf die Normale.

    Findet das Fenster (±``fenster`` Randpunkte) keinen Schnitt, wird einmal mit ±250 gesucht
    (4.11.2026: der Außenrand der sehr breiten ersten Kurve von Austin liegt weiter entfernt);
    sonst bleibt das Ergebnis gleich.
    """
    n = len(rand)
    idx = (index + np.arange(-fenster, fenster + 1)) % n
    a, b = rand[idx], rand[(idx + 1) % n]
    e = b[:, [0, 2]] - a[:, [0, 2]]
    ao = a[:, [0, 2]] - pos[[0, 2]]
    d = normale[[0, 2]]
    den = d[0] * e[:, 1] - d[1] * e[:, 0]
    with np.errstate(divide='ignore', invalid='ignore'):
        ell = (ao[:, 0] * e[:, 1] - ao[:, 1] * e[:, 0]) / den
        u = (ao[:, 0] * d[1] - ao[:, 1] * d[0]) / den
    ok = (np.abs(den) > 1e-12) & (u >= -1e-8) & (u <= 1 + 1e-8)
    if not np.any(ok):
        if fenster < 250 and n > 2 * fenster + 1:
            return _querabstand(pos, normale, rand, index, erwartet, 250)
        raise ValueError('AI gate does not cross a track limit')
    kandidaten = ell[ok]
    return float(kandidaten[np.argmin(np.abs(kandidaten - erwartet))])


def _boxpfad(ml, qp, rl, param):
    if qp.box is None:
        return None
    pb = param['boxengasse']
    L, U = ml.laenge, qp.box['laenge_entlang_strecke']
    start = qp.box['s_einfahrt']
    release_m = float(pb.get('limiter_release_m', pb['anlauf_m']))
    # Continue smoothly from the racing line before the entry boundary through
    # the exit merge point, including both editable AI merge spans.
    anlauf = qp.box['pit_entry_boundary_end_u']
    entry_start_u = qp.box['pit_entry_boundary_start_u']
    entry_length = anlauf - entry_start_u
    entry_merge_length = max(float(pb.get('einfahrt_spur_m', 40.0)), 0.0)
    entry_merge_start_u = entry_start_u - entry_merge_length
    u_start = min(-anlauf, entry_merge_start_u)
    exit_start_u = float(qp.box.get('pit_exit_boundary_start_u', U - release_m))
    exit_end_u = float(qp.box.get(
        'pit_exit_boundary_end_u',
        exit_start_u + float(pb.get('pit_exit_boundary_m', release_m + anlauf + 40.0)),
    ))
    route_end_u = float(qp.box.get(
        'pit_exit_merge_end_u',
        max(U, exit_end_u + max(float(pb.get('ausfahrt_spur_m', 0.0)), 0.0)),
    ))
    u_end = min(route_end_u, L - 0.25)
    landmarks = [entry_merge_start_u, entry_start_u, 0.0, anlauf, U, exit_start_u, exit_end_u, route_end_u]
    u = np.unique(np.r_[
        np.linspace(u_start, u_end, int(np.ceil(u_end - u_start)) + 1),
        [mark for mark in landmarks if u_start <= mark <= u_end],
    ])
    s = start + u
    st = ml.stationen(s)
    prof, _ = qp.an(s, L)
    e = prof[pb['seite']]['e']
    vz = 1 if pb['seite'] == 'links' else -1
    w = st.wl if vz > 0 else st.wr
    lane_width = e[:, 2] - e[:, 1]
    lane_edge = vz * (w + e[:, 1] - pit_entry_inset(u, w, qp.box))
    lane_center = lane_edge + vz * lane_width / 2
    alpha = periodisch_interp(st.s, ml.s, rl.alpha_ml, L)

    # Mirror the exit merge: reach the lane centre at the open end of the
    # white line. A zero lead-in uses the marked length to complete the blend.
    entry_blend_end_u = entry_start_u if entry_merge_length > 0 else anlauf
    entry_blend = _pit_racing_weight(u, entry_blend_end_u, entry_merge_start_u)

    # Boxenlinie auf der schnellen Spur: im vollbreiten Abschnitt zur Strecke hin versetzt, mit schmaler Fahrspur.
    r = np.clip(np.minimum(u - pb['anlauf_m'], U - pb['anlauf_m'] - u) / pb['uebergang_m'], 0, 1)
    r = r * r * (3 - 2 * r)
    v_spur = boxen_spurversatz(pb) * r
    # The AI path runs on the centre of the configured pit road. ``v_spur`` is
    # still used for pit box placement and markings, but must not pull the
    # driving route into the fast-lane edge of the road.
    d = (1 - entry_blend) * lane_center + entry_blend * alpha
    # Stay centred in the pit corridor through the white exit boundary. Begin
    # the AI merge only after its end, over the separately editable AI span.
    # Blending from the limiter release made the route leave the lane while it
    # was still inside the marked boundary and pulled the exit curve sideways.
    boundary_blend = _pit_racing_weight(u, exit_end_u, route_end_u)
    d = d * (1.0 - boundary_blend) + alpha * boundary_blend
    pos = _punkt(ml, s, d)
    mitte = _punkt(ml, s, d)

    # Querschnitt der offenen Spline bleibt an den Anschlussknoten nicht entartet.
    breite = lane_width.copy()
    ueber = np.minimum(np.clip(u / pb['anlauf_m'], 0, 1), np.clip((U - u) / pb['anlauf_m'], 0, 1))
    active_pit_corridor = (((u >= entry_start_u) & (u <= anlauf))
                           | ((u >= U) & (u <= route_end_u)))
    outside_pit_corridor = ~active_pit_corridor
    breite[outside_pit_corridor] = np.maximum(
        breite[outside_pit_corridor],
        (1 - ueber[outside_pit_corridor])
        * (st.wl[outside_pit_corridor] + st.wr[outside_pit_corridor]),
    )
    spur_halb = breite / 2
    if v_spur.max() > 0:
        spur_halb = (1 - r) * spur_halb + r * np.minimum(spur_halb, float(pb['spur_halbbreite_m']))
    # An Ein- und Ausfahrtstrichter Korridor auf volle Gassenbreite öffnen, um Zonenstrafen zu vermeiden.
    entry_mask = np.clip((anlauf - u) / anlauf, 0, 1)
    exit_mask = np.clip((u - (U - anlauf)) / anlauf, 0, 1)
    taper_mask = np.maximum(entry_mask, exit_mask)
    spur_halb = np.maximum(spur_halb, taper_mask * (breite / 2))

    entry_u = np.linspace(
        entry_start_u,
        anlauf,
        max(2, int(np.ceil(entry_length / 2.0)) + 1),
    )
    # Both painted lines follow the track-side edge of the paved corridor.
    # The AI gate width can be wider and can change abruptly at the pit markers.
    entry_boundary_d = np.interp(entry_u, u, lane_edge)
    markierungen = {'entry': {'u': entry_u.tolist(), 'd': entry_boundary_d.tolist()}}

    exit_start_u = float(qp.box.get('pit_exit_boundary_start_u', U - release_m))
    exit_end_u = float(qp.box.get('pit_exit_boundary_end_u', exit_start_u))
    exit_u = np.unique(np.r_[
        np.linspace(exit_start_u, exit_end_u, max(2, int(np.ceil((exit_end_u - exit_start_u) / 2.0)) + 1)),
        U if exit_start_u <= U <= exit_end_u else [],
    ])
    exit_boundary_d = np.interp(exit_u, u, lane_edge)
    markierungen['exit'] = {'u': exit_u.tolist(), 'd': exit_boundary_d.tolist()}

    entry_merge_idx = int(np.argmin(np.abs(u - entry_merge_start_u)))
    exit_merge_idx = int(np.argmin(np.abs(u - route_end_u)))
    ai_merge_markers = {
        'entry': pos[entry_merge_idx].tolist(),
        'exit': pos[exit_merge_idx].tolist(),
    }

    spur_v = vz * v_spur
    sb = _polygon_s(pos, False)
    t = _einheit(np.gradient(pos, axis=0))
    normal = _einheit(np.cross(t, [0, 1, 0]))
    exit_idx = int(np.argmin(np.abs(u - U)))
    return {'position': pos, 'mitte': mitte, 's': sb, 'main_s': s, 'u': u, 'breite': breite,
            'lane_width': lane_width, 'lane_edge': lane_edge,
            'spur_halb': spur_halb, 'spur_v': spur_v, 't': t, 'normal': normal, 'laenge': float(sb[-1]),
            'einfahrt_s': float(np.interp(0, u, sb)), 'ausfahrt_s': float(np.interp(U, u, sb)), 'offset': d,
            'markierungen': markierungen, 'ai_merge_markers': ai_merge_markers,
            'ausfahrt_position': pos[exit_idx].tolist()}


def _offen_an(box, s, feld):
    v = np.asarray(box[feld])
    if v.ndim == 1:
        return np.interp(s, box['s'], v)
    return np.array([np.interp(s, box['s'], v[:, i]) for i in range(v.shape[1])]).T


def _pit_gate_limits(ml, box, side, s, normals, release, boundary_end):
    """Left/right offsets and track-side paint weight for the AI pit gates."""
    st = ml.stationen(_offen_an(box, s, 'main_s'))
    d = _offen_an(box, s, 'offset')
    inner = _offen_an(box, s, 'lane_edge')
    outer = inner + side * _offen_an(box, s, 'lane_width')
    left, right = (outer, inner) if side > 0 else (inner, outer)
    join = _pit_racing_weight(s, boundary_end, s[-1])
    left = (1 - join) * left + join * st.wl
    right = (1 - join) * right - join * st.wr

    # Express both limits in the gate's right-pointing normal, with zero at
    # the route centre. Use the same widths for the track, white and racing
    # limits so none of the waypoints can sit outside its own track limit.
    normal_factor = np.clip(-np.einsum('ij,ij->i', st.nl, normals[:, [0, 2]]), 0.0, 1.0)
    left = np.minimum((d - left) * normal_factor, 0.0)
    right = np.maximum((d - right) * normal_factor, 0.0)
    legacy_half_width = _offen_an(box, s, 'spur_halb')
    approach = _smoothstep5((s - release + 20.0) / 20.0)
    left = approach * left - (1 - approach) * legacy_half_width
    right = approach * right + (1 - approach) * legacy_half_width
    return left, right, approach * (1 - join)


#: Ausdehnung der Träger-Tafel quer zur Fläche (lokal −Z, Modell por_dressing_brake_marker_a: Z −0,88 … 0,06 m)
BREMSMARKER_TIEFE_M = 0.9


def bremsmarker_berechnen(ml, qp, rl, kurven, param):
    """Entfernungstafeln vor Kurven mit starker Bremsung (25.10.2026).

    Je Kurve: Geschwindigkeitsabbau = höchste Geschwindigkeit auf der Geraden davor minus kleinste in der Kurve
    (Generatorprofil der Ideallinie). Tafeln in ``abstaende_m`` vor dem Kurvenanfang (Mittellinie):
    100 m ab ``min_abbau_kmh`` Abbau, je 50 m mehr Tafel 50 km/h mehr Abbau (250 m ab 200 km/h);
    die 50-m-Tafel steht wie die 100-m-Tafel an jeder Kurve ab ``min_abbau_kmh``; jeweils soweit die
    Gerade (−20 m) reicht. Seite der Ideallinie (außen), ``rand_m`` neben dem Fahrbahnrand, höchstens bis
    1,2 m vor die Barriere; Boxenseite im Boxenbereich wird gemieden; Tafeln näher als 4 m an einem anderen
    Streckenteil entfallen. Matrix im pkg-Layout (Zeilenvektor, Translation 12–14): lokales X gegen die
    Fahrtrichtung (Tafelfläche zu den Fahrern wie in Portimão), Y oben.
    """
    pb = param.get('bremsmarker') or {}
    if not pb.get('aktiv', True) or not kurven:
        return []
    L, ds = ml.laenge, ml.ds
    s_rl = np.asarray(rl.s_ml, float)
    v, a_l = np.asarray(rl.v, float), np.asarray(rl.a_laengs, float)
    alpha = rl.alpha_ml
    box = getattr(qp, 'box', None) or {}
    mitte = ml.ref.pos[:, [0, 2]]
    ordnung = sorted(kurven, key=lambda k: k['i_anfang'])
    out = []
    for n, kv in enumerate(ordnung):
        s_k = kv['i_anfang'] * ds
        vorher = ordnung[n - 1]
        gerade = ((s_k - vorher['i_ende'] * ds) % L) if len(ordnung) > 1 else L
        d = np.mod(s_k - s_rl, L)
        auf_gerade = d <= gerade
        in_kurve = np.mod(s_rl - s_k, L) <= max(10.0, (kv['i_ende'] - kv['i_anfang']) * ds)
        if not auf_gerade.any() or not in_kurve.any():
            continue
        abbau = (float(v[auf_gerade].max()) - float(v[in_kurve].min())) * 3.6
        if abbau < float(pb.get('min_abbau_kmh', 50.0)):
            continue
        bremst = auf_gerade & (a_l < -1.5)
        bremsweg = float(d[bremst].max()) if bremst.any() else 0.0
        for meter in sorted(int(m) for m in pb.get('abstaende_m', [50, 100, 150, 200, 250])):
            if abbau < float(pb.get('min_abbau_kmh', 50.0)) + max(0, meter - 100) or meter > gerade - 20.0:
                continue
            s_b = (s_k - meter) % L
            st = ml.stationen([s_b])
            seite = 1 if float(periodisch_interp([s_b], ml.s, alpha, L)[0]) >= 0 else -1
            name = 'links' if seite > 0 else 'rechts'
            if box and box.get('seite') == name:
                a0 = float(box['s_einfahrt']) - 50.0
                if (s_b - a0) % L <= float(box['laenge_entlang_strecke']) + 100.0:
                    seite, name = -seite, ('rechts' if seite > 0 else 'links')
            prof, _ = qp.an([s_b], L)
            breite = float(st.wl[0] if seite > 0 else st.wr[0])
            barriere = float(prof[name]['e'][0][5])
            rand = max(1.5, min(float(pb.get('rand_m', 6.0)), barriere - 1.2))
            pos = _punkt(ml, s_b, seite * (breite + rand + (BREMSMARKER_TIEFE_M if seite > 0 else 0.0)))[0]
            fern = np.abs((ml.ref.s - s_b + L / 2) % L - L / 2) > meter + 150.0
            if (
                fern.any()
                and float(np.min(np.linalg.norm(mitte[fern] - pos[[0, 2]], axis=1)))
                < max(float(np.max(ml.wl)), float(np.max(ml.wr))) + 4.0
            ):
                continue
            t = np.array([st.t3[0][0], 0.0, st.t3[0][2]])
            x = -t / np.linalg.norm(t)
            y = np.array([0.0, 1.0, 0.0])
            z = np.cross(x, y)
            out.append({
                'kurve': int(kurven.index(kv)),
                'meter': meter,
                'seite': name,
                's_m': float(s_b),
                'abbau_kmh': round(abbau, 1),
                'bremsweg_m': round(bremsweg, 1),
                'position': pos.tolist(),
                'matrix': x.tolist() + [0.0] + y.tolist() + [0.0] + z.tolist() + [0.0] + pos.tolist() + [1.0],
            })
    return out


def logik_berechnen(ml, qp, rl, param, kurven):
    """Liefert vollständig JSON-fähige Felder für spätere Binärformat-Adapter."""
    L = ml.laenge
    pl = param['logik']
    schritt = float(pl['trackspace_schritt_m'])
    if not 7 <= schritt <= 11:
        raise ValueError('TrackSpace step must be 7–11 m')
    ns = max(3, int(round(L / schritt)))
    s_ts = np.arange(ns) * L / ns
    pos_ts = ml.stationen(s_ts).pos
    fort = Fortschritt(s_ts, pos_ts, True, L)
    splines = [
        {
            'name': 'maintrack',
            'closed': True,
            'position': pos_ts.tolist(),
            'progress': fort.an(s_ts).tolist(),
            'laenge_m': fort.laenge,
        }
    ]
    box = _boxpfad(ml, qp, rl, param)
    pitfort = None
    if box is not None:
        exit_paint = box['markierungen']['exit']
        exit_u = np.asarray(exit_paint['u'], float)
        exit_s = np.interp(exit_u, box['u'], box['s'])
        exit_d = np.asarray(exit_paint['d'], float)
        exit_main_s = qp.box['s_einfahrt'] + exit_u
        exit_paint_pos = _punkt(ml, exit_main_s, exit_d)
        nb = max(1, int(round(box['laenge'] / schritt)))
        s_pit = np.linspace(0, box['laenge'], nb + 1)
        pitpos = _offen_an(box, s_pit, 'position')
        pitfort = Fortschritt(s_pit, pitpos)
        splines.append({
            'name': 'pit_1',
            'closed': False,
            'position': pitpos.tolist(),
            'progress': pitfort.an(s_pit).tolist(),
            'laenge_m': pitfort.laenge,
        })

    if param['sektoren']['anzahl'] != 3:
        raise ValueError('The game formats expect three sectors')
    grenzen = [0.0]
    feste = param['sektoren'].get('grenzen_m')
    for frac in (1 / 3, 2 / 3) if not feste else ():
        radius = min(float(param['sektoren']['suchbereich_anteil']), 0.12) * L
        kand = np.flatnonzero(np.abs(ml.s - frac * L) <= radius)
        wert = np.abs(ml.kappa_glatt[kand]) + 1e-7 * np.abs(ml.s[kand] - frac * L)
        grenzen.append(float(ml.s[kand[np.argmin(wert)]]))
    if feste:
        if len(feste) != 2 or not 0 < float(feste[0]) < float(feste[1]) < L:
            raise ValueError('sektoren.grenzen_m needs two values 0 < a < b < length (metres from the finish)')
        grenzen += [float(feste[0]), float(feste[1])]
    grenzen.append(L)
    sektoren = [
        {
            'nummer': i + 1,
            's_start_m': grenzen[i],
            's_ende_m': grenzen[i + 1],
            'Start': float(fort.an(grenzen[i])),
            'End': 1.0 if i == 2 else float(fort.an(grenzen[i + 1])),
        }
        for i in range(3)
    ]

    st = ml.ref
    sicher = param['ideallinie']['sicherheitsabstand_m']
    weiss = param['fahrbahn']['randlinie_breite'] / 2
    grenzen_d = {
        'left_racing_limit': np.maximum(st.wl - sicher, rl.alpha_ml),
        'right_racing_limit': np.minimum(-st.wr + sicher, rl.alpha_ml),
        'left_track_limit': st.wl,
        'right_track_limit': -st.wr,
        'left_white_line': st.wl - weiss,
        'right_white_line': -st.wr + weiss,
        'left_run_off': st.wl + np.maximum(qp.seiten['links']['e'][:, 5] - 1, 0),
        'right_run_off': -st.wr - np.maximum(qp.seiten['rechts']['e'][:, 5] - 1, 0),
    }
    raender = {name: _punkt(ml, ml.s, d) for name, d in grenzen_d.items()}
    ng = max(16, int(round(L / pl['gate_schritt_m'])))
    sg = np.arange(ng) * L / ng
    alpha = periodisch_interp(sg, ml.s, rl.alpha_ml, L)
    gpos = _punkt(ml, sg, alpha)
    gt = periodisch_interp(sg, rl.s_ml, rl.t, L)
    normal = _einheit(np.column_stack([-gt[:, 1], np.zeros(ng), gt[:, 0]]))
    typen = (
        'left_racing_limit',
        'right_racing_limit',
        'left_track_limit',
        'right_track_limit',
        'racing_line',
        'left_white_line',
        'right_white_line',
        'left_run_off',
        'right_run_off',
    )
    gates = []
    for i, (p, norm, ss, aa) in enumerate(zip(gpos, normal, sg, alpha)):
        idx = int(round(ss / ml.ds)) % ml.anzahl
        weg = []
        for j, typ in enumerate(typen):
            erwartet = 0 if typ == 'racing_line' else aa - grenzen_d[typ][idx]
            ell = 0.0 if typ == 'racing_line' else _querabstand(p, norm, raender[typ], idx, erwartet)
            if typ == 'left_racing_limit' and 0 < ell < 0.01:
                ell = 0.0
            if typ == 'right_racing_limit' and -0.01 < ell < 0:
                ell = 0.0
            weg.append({'id': j, 'type': typ, 'length': ell})
        gates.append({
            'id': i,
            'name': 'ai_gate_track_%03d' % i,
            'position': p.tolist(),
            'normal': norm.tolist(),
            'progress': float(fort.an(ss)),
            'waypoints': weg,
        })
    links = [{'id': 0, 'from_gate': ng - 1, 'to_gate': 0}]
    links += [{'id': i, 'from_gate': i - 1, 'to_gate': i} for i in range(1, ng)]
    routes = [{'id': 0, 'type': 'track', 'from_link': 0, 'to_link': ng - 1, 'from_route': 'track', 'to_route': 'track'}]

    if box is not None:
        # Pit approach/merge gates need finer spacing than the main spline so
        # the quintic joins are represented by a smooth sequence in the game.
        pit_gate_step = min(float(pl['gate_schritt_m']), 3.0)
        pb = param['boxengasse']
        pit_route_end_s = float(box['s'][-1])
        count = max(4, int(np.ceil(pit_route_end_s / pit_gate_step)) + 1)
        sbg = np.linspace(0, pit_route_end_s, count)
        # Represent the limiter and the paint end exactly, omitting any
        # regular samples that would leave nearly coincident gates.
        anchors = exit_s[[0, -1]]
        anchors = anchors[(anchors >= 0.5) & (anchors <= pit_route_end_s - 0.5)]
        near_anchor = np.any(np.abs(sbg[:, None] - anchors) < 0.5, axis=1)
        sbg = np.unique(np.r_[sbg[~near_anchor], anchors])
        seite = 1.0 if pb['seite'] == 'links' else -1.0
        bpos = _offen_an(box, sbg, 'position')
        bnorm = _einheit(_offen_an(box, sbg, 'normal'))
        left, right, paint_weight = _pit_gate_limits(ml, box, seite, sbg, bnorm, exit_s[0], exit_s[-1])
        track_side = 'right' if seite > 0 else 'left'
        for i, (l_limit, r_limit) in enumerate(zip(left, right)):
            weg = []
            for j, typ in enumerate(typen[:7]):
                if typ == 'racing_line':
                    val = 0.0
                else:
                    limit = l_limit if typ.startswith('left') else r_limit
                    width = abs(limit)
                    if 'racing_limit' in typ:
                        inset = min(sicher, width * 0.4)
                    elif 'white_line' in typ:
                        paint = paint_weight[i] if typ.startswith(track_side) else 0.0
                        inset = min(weiss * (1 - paint), width * 0.4, sicher)
                    else:
                        inset = 0.0
                    val = np.copysign(width - inset, limit)
                weg.append({'id': j, 'type': typ, 'length': float(val)})
            gates.append({
                'id': ng + i,
                'name': 'ai_gate_track_pit_%03d' % i,
                'position': bpos[i].tolist(),
                'normal': bnorm[i].tolist(),
                'progress': float(pitfort.an(sbg[i])),
                'waypoints': weg,
            })

        ein = int(round((box['main_s'][0] % L) / L * ng)) % ng
        # The nearest racing gate can be behind the pit route's merge point.
        # Leave at least a metre before the first forward gate to avoid a short
        # or reversed link at the handover.
        exit_join_gate = int(np.searchsorted(sg, (box['main_s'][-1] + 1.0) % L, side='right')) % ng
        nb = len(sbg)
        kanten = [(ein, ng)] + [(ng + i, ng + i + 1) for i in range(nb - 1)] + [(ng + nb - 1, exit_join_gate)]
        links += [{'id': ng + i, 'from_gate': a, 'to_gate': b} for i, (a, b) in enumerate(kanten)]
        routes.append({'id': 1, 'type': 'pit', 'from_link': ng, 'to_link': len(links) - 1, 'from_route': 'track', 'to_route': 'track'})

    def gate_id(ss):
        return int(round((ss % L) / L * ng)) % ng

    kurvenlinien = []
    bremslinien = []
    for i, kv in enumerate(kurven):
        a = kv['i_anfang'] * ml.ds
        e = kv['i_ende'] * ml.ds
        kurvenlinien.append({
            'id': i,
            'start_gate': gate_id(a),
            'end_gate': gate_id(e),
            'apex_gate': gate_id(kv['i_scheitel'] * ml.ds),
        })
        dist = np.mod(a - rl.s_ml, L)
        kand = np.flatnonzero((dist < 250) & (rl.a_laengs < -0.5))
        ss = rl.s_ml[kand[np.argmax(dist[kand])]] if len(kand) else a
        bremslinien.append({
            'id': i * 10,
            'gate_id': gate_id(ss),
            'max_speed_m_s': float(periodisch_interp([a], rl.s_ml, rl.v, L)[0]),
        })

    retired = []
    for i, kv in enumerate(kurven):
        ss = kv['i_ende'] * ml.ds
        seite = 'right' if kv['richtung'] == 'links' else 'left'
        d = grenzen_d['right_run_off' if seite == 'right' else 'left_run_off'][kv['i_ende']]
        retired.append({
            'id': i,
            'gate_id': gate_id(ss),
            'side': seite,
            'position': _punkt(ml, ss, d)[0].tolist(),
        })

    vs = np.arange(max(16, int(round(L / pl['volume_schritt_m']))))
    vs = vs * L / len(vs)
    if box is not None:
        # On a protected exit, main and pit lookup volumes share the painted
        # divider. Leaving the main volume at full runoff width would let it
        # claim a car that is still wholly on the pit side of the white line.
        main_exit_s = np.mod(exit_main_s, L)
        rel_vs = np.mod(vs - qp.box['s_einfahrt'], L)
        keep = (rel_vs < exit_u[0] - 1e-8) | (rel_vs > exit_u[-1] + 1e-8)
        vs = np.sort(np.r_[vs[keep], main_exit_s])
        main_gates = _tor(ml, qp, vs, param)
        outer = 'point4' if param['boxengasse']['seite'] == 'links' else 'point1'
        for i, point in zip(np.searchsorted(vs, main_exit_s), exit_paint_pos):
            main_gates[i][outer] = point.tolist()
    else:
        main_gates = _tor(ml, qp, vs, param)
    volumes = [_volumes(main_gates, True, 'trackspace_0', 'main')]
    if box is not None:
        s_vol_start = float(box['einfahrt_s'])
        s_vol_end = float(box['s'][-1])
        bs = np.linspace(
            s_vol_start,
            s_vol_end,
            max(2, int(round(max(s_vol_end - s_vol_start, 1.0) / pl['volume_schritt_m'])) + 1),
        )
        # Sample the protected stretch at the painted boundary's own stations.
        # Coarser gates can cut across the paint on a curved exit.
        bs = np.unique(np.r_[bs[(bs < exit_s[0]) | (bs > exit_s[-1])], exit_s])
        exit_width = np.interp(exit_u, box['u'], box['lane_width'])
        pos = _offen_an(box, bs, 'position')
        norm = _einheit(_offen_an(box, bs, 'normal'))
        hw = _offen_an(box, bs, 'breite') / 2
        spur = _offen_an(box, bs, 'spur_halb')
        versatz = _offen_an(box, bs, 'spur_v')
        pbg = param['boxengasse']
        seite_sign = 1.0 if pbg['seite'] == 'links' else -1.0
        entry_shift_m = 4.0
        extra = pbg.get('gebaeude_tiefe_m', 0.0) + 2 if (qp.box.get('garagen_u') is not None) else 0.0
        ext_r, ext_l = (extra, 0.0) if pbg['seite'] == 'rechts' else (0.0, extra)
        vz_g = 1.0 if pbg['seite'] == 'rechts' else -1.0
        tore = []
        exit_indices = {s: i for i, s in enumerate(exit_s)}
        for s, p, n, w, sp, v in zip(bs, pos, norm, hw, spur, versatz):
            if s in exit_indices:
                i = exit_indices[s]
                outside_d = exit_d[i] + seite_sign * exit_width[i]
                flank = outside_d + seite_sign * (4 + extra)
                trackside_lookup = exit_d[i] - seite_sign * PIT_EXIT_LOOKUP_MARGIN_M
                outside, edge_of_runoff, lookup = _punkt(
                    ml, [exit_main_s[i]] * 3, [outside_d, flank, trackside_lookup]
                )
                inside = exit_paint_pos[i]
                points = (lookup, inside, outside, edge_of_runoff) if seite_sign > 0 else (
                    edge_of_runoff, outside, inside, lookup
                )
                tore.append(dict(zip(('point1', 'point2', 'point3', 'point4'), [q.tolist() for q in points])))
                continue
            # The entry offset must not shift the exit corridor under a car
            # driving out along the middle of the pit lane.
            p_eff = p + n * (seite_sign * entry_shift_m) if s < exit_s[0] else p
            lookup_margin = PIT_EXIT_LOOKUP_MARGIN_M if s > exit_s[-1] else 0.0
            if pbg['seite'] == 'links':
                d_vals = (sp + lookup_margin, sp, -sp, -w - 4 - ext_l + vz_g * v)
            else:
                d_vals = (w + 4 + ext_r + vz_g * v, sp, -sp, -sp - lookup_margin)
            tore.append(dict(zip(('point1', 'point2', 'point3', 'point4'), [(p_eff + n * d).tolist() for d in d_vals])))
        volumes.append(_volumes(tore, False, 'trackspace_pit_0', 'pit'))

    pg = param['startaufstellung']
    if pg['abstand_pole_m'] + (pg['anzahl'] - 1) * pg['abstand_m'] + pg['fahrzeuglaenge_m'] / 2 >= L:
        raise ValueError('Grid is longer than the track')
    plaetze = []
    for i in range(pg['anzahl']):
        ss = -pg['abstand_pole_m'] - i * pg['abstand_m']
        stp = ml.stationen([ss])
        vz = (1 if pg['pole_seite'] == 'links' else -1) * (-1 if i % 2 else 1)
        off = pg['seitenversatz_m']
        off = float(off) if off is not None else float((stp.wl[0] + stp.wr[0]) / 4)
        d = vz * off - STARTPLATZ_QUER_M
        if not -stp.wr[0] + 1 <= d <= stp.wl[0] - 1:
            raise ValueError('Grid slot lies outside the road')
        pos = _punkt(ml, ss, d)[0]
        links3 = np.array([stp.nl[0, 0], np.tan(stp.bank[0]), stp.nl[0, 1]])
        oben = _einheit(np.cross(stp.t3[0], links3))
        plaetze.append({
            'name': 'VehiclePlacement$GridSlot%d' % (i + 1),
            'template': 'VehiclePlacement',
            'VehPlacement': {'Group': 'GridWheelMarker', 'Id': i + 1},
            's_hinter_linie_m': ss,
            'progress': float(fort.an(ss)),
            'position': pos.tolist(),
            'matrix': _matrix(pos, stp.t3[0], oben),
        })

    boxen = []
    if box is not None:
        pb = param['boxengasse']
        us = boxen_u(pb, qp.box['laenge_entlang_strecke'])
        for i, u in enumerate(us):
            ss = qp.box['s_einfahrt'] + u
            stp = ml.stationen([ss])
            prof, _ = qp.an([ss], L)
            e = prof[pb['seite']]['e'][0]
            vz = 1 if pb['seite'] == 'links' else -1
            w = stp.wl[0] if vz > 0 else stp.wr[0]
            d = vz * (w + e[1] + 0.75 * (e[2] - e[1]))
            pos = _punkt(ml, ss, d)[0]
            bs = float(np.interp(u, box['u'], box['s']))
            t = _offen_an(box, np.array([bs]), 't')[0]
            boxen.append({
                'name': 'VehiclePlacement$PitBox%d' % (i + 1),
                'template': 'VehiclePlacement',
                'VehPlacement': {'Group': 'Pit'},
                'progress': float(pitfort.an(bs)),
                'main_progress': float(fort.an(ss)),
                'position': pos.tolist(),
                'matrix': _matrix(pos, t),
            })

    drs = []
    for z in zonen.drs_zonen(ml, param):
        drs.append(dict(z, erkennung=float(fort.an(z['erkennung_s_m'])), aktivierung=float(fort.an(z['aktivierung_s_m'])), ende=float(fort.an(z['ende_s_m']))))
    xmode = zonen.xmode_zonen(ml, param)
    markup = []

    def zone(name, typ, start, end, spline='maintrack', props=None):
        markup.append({'Name': name, 'Start': float(start), 'End': float(end), 'SplineName': spline, 'Type': typ, 'Properties': props or {}})

    for sec in sektoren:
        zone('sector%d' % sec['nummer'], 'sector_%d' % sec['nummer'], sec['Start'], sec['End'])
    for d in drs:
        zone('drs_det_%d' % d['ID'], 'drs_det', d['erkennung'], (d['erkennung'] + .003) % 1, props={'ID': d['ID']})
        zone('drs_act_%d' % d['ID'], 'drs_act', d['aktivierung'], d['ende'], props={'ID': d['ID']})
    markup.extend(zonen.xmode_markup(xmode, fort))
    zone('grid_park_osd', 'grid_park_osd', fort.an(-pg['abstand_pole_m'] - (pg['anzahl'] - 1) * pg['abstand_m'] - 10), fort.an(-pg['abstand_pole_m']))
    zone('rolling_start_zone', 'rolling_start_zone', fort.an(-300), fort.an(-20), props={'ID': 0})
    zone('tt_invalidate_lap', 'tt_invalidate_lap', 0, 1)
    zone('safety_car_main', 'safety_car_main', 0, 1)
    zone('safety_car_player_control_countdown', 'safety_car_player_control_countdown', fort.an(-300), 0)

    pitinfo = None
    if box is not None:
        ein, aus = pitfort.an(box['einfahrt_s']), pitfort.an(box['ausfahrt_s'])
        anlauf_m = float(param['boxengasse']['anlauf_m'])
        lim_a = pitfort.an(float(np.interp(anlauf_m, box['u'], box['s'])))
        # Limiter release is the painted speed-limit line. The exit-zone boundary
        # is later, at the white pit-exit line, so crossing the former is not itself
        # treated as crossing the pit-exit boundary.
        release_m = float(param['boxengasse'].get('limiter_release_m', anlauf_m))
        lim_b = pitfort.an(exit_s[0])
        entry_boundary_start_u = float(box['markierungen']['entry']['u'][0])
        entry_boundary_start_progress = pitfort.an(float(np.interp(entry_boundary_start_u, box['u'], box['s'])))
        entry_boundary_end_u = float(box['markierungen']['entry']['u'][-1])
        entry_boundary_end_progress = pitfort.an(float(np.interp(entry_boundary_end_u, box['u'], box['s'])))
        exit_boundary_end_u = float(exit_u[-1])
        exit_boundary_end_progress = pitfort.an(exit_s[-1])
        exit_merge_end_u = float(qp.box.get('pit_exit_merge_end_u', exit_boundary_end_u))
        exit_merge_end_s = float(np.interp(exit_merge_end_u, box['u'], box['s']))
        exit_merge_end_progress = pitfort.an(exit_merge_end_s)
        entry_merge_position = box['ai_merge_markers']['entry']
        exit_merge_position = box['ai_merge_markers']['exit']
        for name, a, b in [
            ('pit_lane_entry_zone', entry_boundary_start_progress, entry_boundary_end_progress),
            ('pit_ent_osd', entry_boundary_start_progress, entry_boundary_end_progress),
            ('pit_lim_on', lim_a, lim_b),
            ('pit_sc_exempt', 0, 1),
            ('pitlane_exit_zone', lim_b, exit_boundary_end_progress),
            ('show_pitstop_zone', lim_a, lim_b),
            ('plr_pit_trgr', lim_a, exit_boundary_end_progress),
            ('ai_pit_trigger', 0, 1),
            ('drl', 0, 1),
            ('safety_car_pit', 0, 1),
        ]:
            zone('drl_pit' if name == 'drl' else name, name, a, b, 'pit_1')
        zone('pit_ai_yield', 'pit_ai_yield', fort.an(qp.box['s_einfahrt'] - 30), fort.an(qp.box['s_einfahrt']))
        pitinfo = {
            'einfahrt_main_progress': float(fort.an(qp.box['s_einfahrt'])),
            'ausfahrt_main_progress': float(fort.an(qp.box['s_einfahrt'] + qp.box['laenge_entlang_strecke'])),
            'einfahrt_pit_progress': float(ein),
            'ausfahrt_pit_progress': float(aus),
            'tempolimit_ende_pit_progress': float(lim_b),
            'pit_entry_boundary_end_progress': float(entry_boundary_end_progress),
            'pit_entry_boundary_start_progress': float(entry_boundary_start_progress),
            'pit_exit_boundary_end_progress': float(exit_boundary_end_progress),
            'pit_exit_merge_end_progress': float(exit_merge_end_progress),
            'pit_exit_join_main_progress': gates[exit_join_gate]['progress'],
            'limiter_release_m': float(release_m),
            'pit_entry_boundary_m': float(entry_boundary_end_u - entry_boundary_start_u),
            'pit_exit_boundary_m': float(exit_u[-1] - exit_u[0]),
            'tempolimit_ende_pit_position': _punkt(
                ml,
                float(exit_main_s[0]),
                float(np.interp(exit_u[0], box['u'], box['offset']))
            ).tolist(),
            'pit_exit_position': box['position'][-1].tolist(),
            'pit_exit_boundary_position': exit_paint_pos[-1:].tolist(),
            'ai_merge_markers': {
                'entry': entry_merge_position,
                'exit': exit_merge_position,
            },
            'tempolimit_kmh': param['boxengasse']['tempolimit_kmh'],
            'laenge_m': box['laenge'],
            'position': box['position'].tolist(),
            'mitte_position': box['mitte'].tolist(),
            'seite': param['boxengasse']['seite'],
            'einfahrt_spur_m': float(param['boxengasse'].get('einfahrt_spur_m', 0.0)),
            'ausfahrt_spur_m': float(param['boxengasse'].get('ausfahrt_spur_m', 0.0)),
            'gebaeude': qp.box.get('garagen_u') is not None,
            'tor_abstand_m': 0.25 * param['boxengasse']['breite'],
            'gebaeude_tiefe_m': float(param['boxengasse'].get('gebaeude_tiefe_m', 0.0)),
            'gebaeude_modell': param['boxengasse'].get('gebaeude_modell', 'generiert'),
            'breite': float(param['boxengasse']['breite']),
            'markierungen': box['markierungen'],
            'mauer_abstand_m': float(param['boxengasse'].get('mauer_abstand_m', 0.6)),
            'mauer_dicke': float(param['boxengasse'].get('mauer_dicke', 0.4)),
            'progress': pitfort.an(box['s']).tolist(),
            'main_progress': fort.an(box['main_s']).tolist(),
        }

    for platz in plaetze + boxen:
        platz['uniqueid'] = uuid.uuid5(uuid.NAMESPACE_URL, 'ego-strecke:' + param['name'] + ':' + platz['name']).hex

    return {
        'format': 'ego-strecke-logik',
        'version': 1,
        'name': param['name'],
        'koordinatensystem': {'achsen': 'y_oben_rechtshaendig', 'einheit': 'm'},
        'fortschritt': '3D-Polygonbogenlänge der genannten TrackSpace-Spline ab Knoten 0, normiert 0…1',
        'laenge_m': L,
        'ideallinie_laenge_m': rl.laenge,
        'rundenzeit_s': rl.rundenzeit,
        'fahrzeug': param['fahrzeug'],
        'optimierung': rl.optimierung['info'],
        'sektoren': sektoren,
        'drs': drs,
        'x_mode': xmode,
        'start_ziel': {
            'progress': 0.0,
            'punkte': [_punkt(ml, 0, -ml.ref.wr[0])[0].tolist(), _punkt(ml, 0, ml.ref.wl[0])[0].tolist()],
        },
        'startplaetze': plaetze,
        'boxenplaetze': boxen,
        'boxengasse': pitinfo,
        'bremsmarker': bremsmarker_berechnen(ml, qp, rl, kurven, param),
        'kurven': kurven,
        'streckengrenzen': {
            'progress': fort.an(ml.s).tolist(),
            'links': raender['left_track_limit'].tolist(),
            'rechts': raender['right_track_limit'].tolist(),
        },
        'ideallinie': {
            'position': rl.pos.tolist(),
            'progress': fort.an(rl.s_ml).tolist(),
            'geschwindigkeit_m_s': rl.v.tolist(),
            'kruemmung_1_m': rl.kappa_roh.tolist(),
        },
        'spielformate': {
            'TrackSpace': {'splines': splines},
            'AISplineData': {
                'name': 'default',
                'gates': gates,
                'links': links,
                'routes': routes,
                'brake_lines': bremslinien,
                'corner_start_lines': [{'id': k['id'], 'gate_id': k['start_gate']} for k in kurvenlinien],
                'corner_end_lines': [{'id': k['id'], 'gate_id': k['end_gate']} for k in kurvenlinien],
                'retire_lines': retired,
            },
            'TS': {'Version': 'ts_data_v3.002', 'volume_lists': volumes},
            'TM': {'Version': 'ts_data_v3.002', 'markup': markup},
            'vehicles_layer': {
                'matrixkonvention': 'Zeilenvektor; Position m[12:15]; lokale +Z vorwärts',
                'placements': plaetze + boxen,
            },
        },
        'annahmen': [
            'TM-Zonenbereiche sind Generatorregeln; Pflichtumfang und Wirkung nicht im Spiel geprüft',
            'VehiclePlacement-Template und VehPlacement-Gruppen aus passendem Träger übernehmen',
            'Garagen und corner_start_lines/pair_id brauchen Template-/Adapterregeln',
            'Tempolimit ist Metadatum; kein unbekanntes TM-Property dafür erfunden',
        ],
    }
