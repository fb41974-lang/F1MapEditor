"""Poller je Kurve (``kurven.einzeln[].poller``, I8-12, 30.11.2026): Lage im Generator.

Die Spielstrecken (Miami, Abu Dhabi, Bahrain, Mexico, Las Vegas, Catalunya, Imola, Silverstone …) setzen umstoßbare
Eckpoller ``core_assets/objects/idf/dynamic/dynamic_corner_bollard_a`` als ``PhysicsEntity`` (eigener Physikkörper
``PYRB``, Bruchstücke ``chunk_01``/``chunk_02``), z. B. Miami 4 Stück im Maßstab 0,521 (``analyse/poller_spielstrecken.py``).

Hier entstehen nur die Lagen: je Kurve mit ``poller`` > 0 so viele Poller am Scheitel, ``POLLER_ABSTAND_M`` auseinander,
auf der Innen- (Standard) oder Außenseite ``POLLER_HINTER_RANDSTEIN_M`` hinter dem Randstein (ohne Randstein hinter dem
Fahrbahnrand), höchstens bis 0,8 m vor die Barriere. Der Bau setzt sie mit ``spiel_poller.poller_setzen``.
"""
import numpy as np

from . import kurven_einzeln

POLLER_MODELL = "eaid://environment_package/core_assets/objects/idf/dynamic/dynamic_corner_bollard_a"
POLLER_ABSTAND_M = 2.5
POLLER_HINTER_RANDSTEIN_M = 0.8
POLLER_SKALA = 0.521            # wie die Eckpoller in Miami
POLLER_MAX = 20


def berechnen(ml, qp, kurven, param) -> list:
    """Poller der ungeteilten Kurven (wie Randsteine und Kiesbett): [{kurve, nr, seite, s_m, position, matrix}]
    im Generatorsystem (``platzierung`` macht im Bau Weltkoordinaten daraus)."""
    einzeln = (param.get("kurven") or {}).get("einzeln")
    if not einzeln:
        return []
    L, ds = ml.laenge, ml.ds
    je_kurve = kurven_einzeln.zuordnen(kurven, einzeln, ds, L)
    out = []
    for i, kv in enumerate(kurven):
        e = je_kurve.get(i) or {}
        n = min(int(e.get("poller") or 0), POLLER_MAX)
        if n <= 0:
            continue
        innen = "links" if kv["richtung"] == "links" else "rechts"
        aussen = "rechts" if innen == "links" else "links"
        seite = aussen if e.get("poller_seite", "innen") == "aussen" else innen
        vz = 1.0 if seite == "links" else -1.0
        s_sch = kv["i_scheitel"] * ds
        # Schritt entlang der Mittellinie so, dass die Poller auf ihrer eigenen Linie POLLER_ABSTAND_M auseinander stehen:
        # innen ist der Bogen um (1 − κ·q) kürzer, außen länger (κ Krümmung am Scheitel, q Querabstand der Reihe)
        sub0 = ml.stationen(np.array([s_sch]))
        prof0, _ = qp.an(sub0.s, L)
        q0 = float(sub0.wl[0] if vz > 0 else sub0.wr[0]) + float(prof0[seite]["e"][0][3]) + POLLER_HINTER_RANDSTEIN_M
        kappa = abs(float(ml.kappa[int(kv["i_scheitel"]) % len(ml.kappa)]))
        faktor = 1.0 - kappa * q0 if seite == innen else 1.0 + kappa * q0
        schritt = POLLER_ABSTAND_M / max(faktor, 0.2)
        for k in range(n):
            s = (s_sch + (k - (n - 1) / 2.0) * schritt) % L
            sub = ml.stationen(np.array([s]))
            prof, _ = qp.an(sub.s, L)
            e_seite = prof[seite]["e"][0]                  # e0 … e5 ab Fahrbahnrand: e3 = Außenkante Randstein
            w = float(sub.wl[0] if vz > 0 else sub.wr[0])
            if float(e_seite[2]) - float(e_seite[1]) > 0.5:
                # Boxengasse auf dieser Seite: e3 läge hinter der Gasse; Poller mitten in den Grünstreifen davor
                if float(e_seite[1]) < 2 * POLLER_HINTER_RANDSTEIN_M:
                    continue                              # zu schmal: kein Poller (Bericht zählt sie nicht)
                quer = float(e_seite[1]) / 2.0
            else:
                quer = min(float(e_seite[3]) + POLLER_HINTER_RANDSTEIN_M, max(float(e_seite[5]) - 0.8, 0.5))
            d = np.array([vz * (w + quer)])
            p = sub.punkt(d)[0]
            p[1] = float(ml.hoehe_quer(sub, d)[0])
            t = np.array([sub.t3[0][0], 0.0, sub.t3[0][2]])
            t /= max(np.linalg.norm(t), 1e-9)
            x = t * POLLER_SKALA
            y = np.array([0.0, POLLER_SKALA, 0.0])
            z = np.cross(x, y)
            z = z / max(np.linalg.norm(z), 1e-9) * POLLER_SKALA
            out.append({"kurve": i, "nr": k + 1, "seite": seite, "s_m": round(float(s), 2),
                        "position": [float(v) for v in p],
                        "matrix": x.tolist() + [0.0] + y.tolist() + [0.0] + z.tolist() + [0.0] + [float(v) for v in p]
                        + [1.0]})
    return out
