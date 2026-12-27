"""Packt Laserteile platzsparend auf gleich grosse Platten (Suchverfahren: Sparrow ueber das Paket spyrrow).

    from packen_a3 import packe
    platten = packe(teile, breite=420, hoehe=297, rand=6, abstand=2, zeit=90, cache="pack_cache.json")

teile   = [dict(name=..., poly=Nx2, holes=[Mx2, ...]), ...]   (mm, fertige Schnittkontur)
platten = [[(nummer, spiegeln, winkel_grad, (dx, dy)), ...], ...]   Lage anwenden mit lage(punkte, spiegeln, winkel, schub)

Ablauf: alles auf einen langen Streifen packen, danach auf Platten aufteilen und jede Platte einzeln nachpacken, Teile bei Bedarf
verschieben. Grosse Loecher werden mitgenutzt (gedachter Spalt vom Loch nach aussen). Am Ende wird jede Platte unabhaengig geprueft:
alle Teile da, innerhalb des Rands, Mindestabstand eingehalten. Gleiche Teile -> Ergebnis kommt sofort aus dem Cache."""
import hashlib
import json
import math
import os

import numpy as np


def lage(p, spiegeln, winkel, schub):
    p = np.asarray(p, float) * ([1, -1] if spiegeln else [1, 1])
    a = math.radians(winkel)
    c, s = math.cos(a), math.sin(a)
    return p @ np.array([[c, s], [-s, c]]) + np.asarray(schub, float)


def flaeche(p):
    p = np.asarray(p, float)
    return 0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))


def _ohne_schnitte(p, weit=0.6):
    """Biegeschnitte am Rand (schmale Schlitze, vier Punkte) fuer die Suche schliessen: weniger Punkte, gleiche Aussenform."""
    p = [tuple(q) for q in p]
    i = 0
    while i + 3 < len(p):
        a, b, c, d = p[i:i + 4]
        if math.dist(a, d) < weit and math.dist(b, c) < weit and math.dist(a, b) > 1.5:
            del p[i:i + 4]
        else:
            i += 1
    return np.array(p)


def _duenner(p, tol=0.05):
    """Fast gerade Punkte weglassen (Douglas-Peucker)."""
    p = np.asarray(p, float)
    k = int(np.argmax(np.hypot(*(p - p[0]).T)))

    def dp(q):
        if len(q) < 3:
            return q
        d = q[-1] - q[0]
        n = max(float(np.hypot(*d)), 1e-9)
        e = np.abs(d[0] * (q[:, 1] - q[0, 1]) - d[1] * (q[:, 0] - q[0, 0])) / n
        j = int(np.argmax(e))
        return np.vstack([dp(q[:j + 1])[:-1], dp(q[j:])]) if e[j] > tol else q[[0, -1]]

    return np.vstack([dp(p[:k + 1])[:-1], dp(np.vstack([p[k:], p[:1]]))[:-1]])


def _umriss(t, spalt):
    """Aussenkontur fuer die Suche; das groesste Loch wird ueber einen schmalen Spalt nach aussen geoeffnet."""
    roh = np.asarray(t["poly"], float)
    p = _ohne_schnitte(roh)
    p = _duenner(p if len(p) >= 3 else roh)                 # ein schmaler Streifen ist kein Schnitt, sondern das Teil
    if flaeche(p) < 0:
        p = p[::-1]
    gross = [np.asarray(h, float) for h in t.get("holes", []) if abs(flaeche(h)) > 300]
    if not gross:
        return p
    h = _duenner(max(gross, key=lambda q: abs(flaeche(q))))
    if flaeche(h) > 0:
        h = h[::-1]
    m, best = h.mean(0), None
    for w in np.linspace(0, 2 * math.pi, 181)[:-1]:         # Spalt dort, wo der Steg am schmalsten ist
        u, v = np.array([math.cos(w), math.sin(w)]), np.array([-math.sin(w), math.cos(w)])
        sch = []
        for q in (p, h):
            z = []
            for off in (-spalt / 2, spalt / 2):
                a, b = (q - m) @ v - off, (np.roll(q, -1, 0) - m) @ v - off
                for i in np.nonzero(a * b < 0)[0]:
                    f = a[i] / (a[i] - b[i])
                    x = q[i] + f * (np.roll(q, -1, 0)[i] - q[i])
                    if (x - m) @ u > 0:
                        z.append((off, int(i), x))
            sch.append(z)
        if len(sch[0]) == 2 and len(sch[1]) == 2:
            l = float(np.hypot(*(sch[0][0][2] - sch[1][0][2])))
            if best is None or l < best[0]:
                best = (l, sch)
    if best is None or best[0] < 0.5:

        return p
    (_, ia, xa), (_, ib, xb) = best[1][0]
    (_, ja, ya), (_, jb, yb) = best[1][1]
    # aussen gegen den Uhrzeigersinn vom oberen zum unteren Spaltrand, innen im Uhrzeigersinn zurueck
    gang = lambda q, i, j: [q[(i + 1 + k) % len(q)] for k in range((j - i) % len(q) if i != j else len(q))]
    return np.array([xb, *gang(p, ib, ia), xa, ya, *gang(h, ja, jb), yb])


def _innen(pt, q):
    y = q[:, 1] > pt[1]
    y2 = np.roll(y, -1)
    c = y != y2
    a, b = q[c], np.roll(q, -1, 0)[c]
    return int((a[:, 0] + (pt[1] - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1]) > pt[0]).sum()) % 2 == 1


def _dicht(q, s=0.4):
    q = np.asarray(q, float)
    out = []
    for a, b in zip(q, np.roll(q, -1, 0)):
        n = max(1, int(math.dist(a, b) / s))
        out.append(a + (b - a) * (np.arange(n) / n)[:, None])
    return np.vstack(out)


def pruefe(teile, platten, breite, hoehe, rand, abstand):
    """Unabhaengige Kontrolle; gibt den kleinsten Abstand zwischen zwei Teilen zurueck oder bricht mit Fehler ab."""
    assert sorted(i for pl in platten for i, *_ in pl) == list(range(len(teile))), "Teile fehlen oder doppelt"
    kleinster = 1e9
    for nr, pl in enumerate(platten, 1):
        g = []
        for i, *l in pl:
            aus = lage(teile[i]["poly"], *l)
            assert aus.min() >= rand - 0.05 and aus[:, 0].max() <= breite - rand + 0.05 and aus[:, 1].max() <= hoehe - rand + 0.05, f"{teile[i]['name']} ragt ueber den Rand"
            lo = [lage(h, *l) for h in teile[i].get("holes", [])]
            g.append((teile[i]["name"], aus, lo, _dicht(_ohne_schnitte(aus)), [_dicht(h) for h in lo if abs(flaeche(h)) > 300]))
        for a in range(len(g)):
            for b in range(a):
                A, B = g[a], g[b]
                if (A[1].min(0) > B[1].max(0) + abstand).any() or (B[1].min(0) > A[1].max(0) + abstand).any():
                    continue
                for X, Y in ((A, B), (B, A)):
                    drin = _innen(X[1][0], Y[1]) and not any(_innen(X[1][0], h) for h in Y[2])
                    assert not drin, f"Platte {nr}: {X[0]} liegt auf {Y[0]}"
                for P in [A[3]] + A[4]:
                    for Q in [B[3]] + B[4]:
                        for k in range(0, len(P), 500):
                            d = P[k:k + 500, None] - Q[None]
                            kleinster = min(kleinster, float(np.sqrt((d ** 2).sum(-1).min())))
                # am gedachten Spalt (abstand + 0,4 breit) kann ein Nachbar geometrisch um bis zu 0,5 mm naeher ruecken: bei 2 mm also 1,45 mm
                assert kleinster > abstand - 0.55, f"Platte {nr}: {A[0]} und {B[0]} nur {kleinster:.2f} mm auseinander"
    return kleinster


def _loese(form, nummern, hoehe, abstand, zeit, seed):
    import spyrrow
    it = [spyrrow.Item(str(i), [tuple(map(float, q)) for q in form[i]], demand=1, allowed_orientations=None, reflection_axis=0.0) for i in nummern]
    cfg = spyrrow.StripPackingConfig(early_termination=True, min_items_separation=abstand, total_computation_time=int(zeit), seed=seed)
    r = spyrrow.StripPackingInstance("a3", strip_height=hoehe, items=it).solve(cfg)
    return r.width, [(int(p.id), bool(p.reflected), float(p.rotation), tuple(map(float, p.translation))) for p in r.placed_items]


def packe(teile, breite=420.0, hoehe=297.0, rand=6.0, abstand=2.0, zeit=90, cache=None, melde=print):
    B, H = breite - 2 * rand, hoehe - 2 * rand
    key = hashlib.sha1(json.dumps([[np.round(t["poly"], 2).tolist(), [np.round(h, 2).tolist() for h in t.get("holes", [])]] for t in teile] + [B, H, rand, abstand]).encode()).hexdigest()
    if cache and os.path.exists(cache):
        c = json.load(open(cache, encoding="utf-8"))
        if c.get("key") == key and c.get("zeit", 0) >= zeit:
            melde(f"Packen: {len(c['platten'])} Platten aus dem Cache")
            return [[(i, s, w, tuple(v)) for i, s, w, v in pl] for pl in c["platten"]]
    form = [_umriss(t, abstand + 0.4) for t in teile]
    fl = [abs(flaeche(t["poly"])) - sum(abs(flaeche(h)) for h in t.get("holes", [])) for t in teile]
    L, lag = _loese(form, range(len(teile)), H, abstand, zeit, 1)
    mitte = {i: float(lage(form[i], s, w, v)[:, 0].mean()) for i, s, w, v in lag}
    melde(f"Packen: Streifen {L:.0f} mm lang = {L / B:.2f} Platten, Ausnutzung {100 * sum(fl) / (L * H):.0f} %")
    n = max(1, math.ceil(L / B - 0.06))                     # knapp darueber: trotzdem mit weniger Platten versuchen
    reihe = sorted(range(len(teile)), key=lambda i: mitte[i])
    while True:
        gr, k, ziel = [], 0, sum(fl) / n
        for g in range(n):
            q, a = [], 0.0
            while k < len(reihe) and (g == n - 1 or a + fl[reihe[k]] / 2 < ziel):
                q.append(reihe[k])
                a += fl[reihe[k]]
                k += 1
            gr.append(q)
        for runde in range(6):
            erg = [_loese(form, q, H, abstand, zeit, 10 * runde + 2) if q else (0.0, []) for q in gr]
            melde("Packen: " + ", ".join(f"Platte {j + 1} {e[0]:.0f}/{B:.0f} mm" for j, e in enumerate(erg)))
            if all(e[0] <= B for e in erg):
                platten = [[(i, s, w, (v[0] + rand, v[1] + rand)) for i, s, w, v in e[1]] for e in erg if e[1]]
                d = pruefe(teile, platten, breite, hoehe, rand, abstand)
                melde(f"Packen: geprueft, {len(teile)} Teile auf {len(platten)} Platten, kleinster Abstand {d:.2f} mm")
                if cache:
                    json.dump(dict(key=key, zeit=zeit, platten=platten), open(cache, "w", encoding="utf-8"))
                return platten
            voll, leer = max(range(n), key=lambda j: erg[j][0]), min(range(n), key=lambda j: erg[j][0])
            if voll == leer or erg[leer][0] > B or sum(e[0] for e in erg) > n * B + 12:
                break
            soll = (erg[voll][0] - B + 2) * H * sum(fl) / (L * H)          # so viel Teileflaeche umziehen
            i = min(gr[voll], key=lambda i: abs(fl[i] - soll))
            gr[voll].remove(i)
            gr[leer].append(i)
        n += 1
