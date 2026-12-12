"""Dimension-value ground truth: which id space do the file's handle references canonically mean?

The file stores each dimension's value as SolidWorks computed it, and every dimension names
curve handles. Resolve each dim's handles in BOTH writer spaces -- curve_of (the writer's
segment-reading numbering) and srec_geom (the file's own S-record numbering, with the file's
own endpoint data) -- measure the quantity the writer's dim code measures, and compare with
the stored value. Whichever space reproduces the file's own numbers is the space its handle
references mean; the other is a decoy. Read-only: pure parse state, no writer run, no kernel.

    python tools/dim_groundtruth.py LIST_OR_FOLDER [LIST_OR_FOLDER...] [--jobs N] [--json OUT]
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sw2sc import features  # noqa: E402  # features first: it back-imports design (circular)
from sw2sc.swfile import SwFile  # noqa: E402
from feature_survey import parts as model_parts  # noqa: E402

MM_TOL = 1e-6      # the writer's circle-dim check
ANG_TOL = 1e-6     # folded angle check (writer uses 1e-9 signed; folding is order-robust)
LEN_TOL = 1e-9     # the writer's length/distance checks
PAR_X = 1e-9       # the writer's parallel cross-product gate


def part_files(source: str) -> list[str]:
    if os.path.isdir(source):
        return list(model_parts([source]))
    if source.lower().endswith(".sldprt"):
        return [source]
    return [ln.strip() for ln in open(source, encoding="utf-8") if ln.strip().lower().endswith(".sldprt")]


def _wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def _fold(a: float) -> float:
    a = abs(_wrap(a))
    return math.pi - a if a > math.pi / 2 else a


def geom_curve(sk, key):
    """Resolve one (kind, hid) handle through the writer's curve_of space to file geometry.
    Lines/arcs as point-id tuples (sk's own), circles as (centre_id, radius_m). None if absent."""
    cid = sk.curve_of.get(key)
    if not cid:
        return None
    i = int(cid[1:]) - 1
    if cid[0] == "l" and 0 <= i < len(sk.lines):
        return ("line", sk.lines[i])
    if cid[0] == "a" and 0 <= i < len(sk.arcs):
        return ("arc", sk.arcs[i])
    if cid[0] == "c" and 0 <= i < len(sk.circles):
        return ("circle", sk.circles[i])
    return None


def geom_srec(sk, key):
    """Resolve one (kind, hid) handle through the file's own S-record space. None if absent."""
    g = sk.srec_geom.get(key)
    if g is None:
        return None
    return (key[0], g)


def norm(kind, g):
    """Order-robust identity of a resolved geometry, from point ids (or a rounded radius)."""
    if kind == "line":
        return ("line", frozenset(g))
    if kind == "arc":
        return ("arc", frozenset((g[0], g[1])), g[2])
    return ("circle", g[0], round(g[1], 12))


def measure(cls, val, geoms, P):
    """The writer's own per-class measurement, one space's resolved geometries. None if the
    class/shape is not measurable this way."""
    keys = sorted(k for k in geoms if k != "_pts")
    def pts_of(entry):
        kind, g = entry
        return (P[g[0]], P[g[1]]) if kind == "line" else ((P[g[0]], P[g[1]], P[g[2]]) if kind == "arc" else (P[g[0]], None))
    if cls == "sgCircleDim" and len(keys) == 1 and keys[0][0] == "arc":
        kind, g = geoms[keys[0]]
        mm = val * 1000.0                      # the writer: val is in metres, mm = val * 1000
        if kind == "circle":
            r_mm = g[1] * 1000.0
        else:
            r_mm = math.dist(P[g[2]], P[g[0]]) * 1000.0
        return abs(r_mm - mm) < MM_TOL or abs(2.0 * r_mm - mm) < MM_TOL
    if cls == "sgAnglDim" and len(keys) == 2 and all(k[0] == "line" for k in keys):
        dirs = []
        for k in keys:
            pa, pb = pts_of(geoms[k])
            dirs.append(math.atan2(pb[1] - pa[1], pb[0] - pa[0]))
        return abs(_fold(dirs[1] - dirs[0]) - _fold(val)) < ANG_TOL
    if cls in ("sgLLDist", "sgPntLineDist"):
        lines = [k for k in keys if k[0] == "line"]
        arcs = [k for k in keys if k[0] == "arc"]
        if cls == "sgLLDist" and len(lines) == 2:
            (a1, b1), (a2, b2) = pts_of(geoms[lines[0]]), pts_of(geoms[lines[1]])
            u = (b1[0] - a1[0], b1[1] - a1[1])
            v = (b2[0] - a2[0], b2[1] - a2[1])
            lu, lv = math.hypot(*u), math.hypot(*v)
            if not (lu > 0 and lv > 0 and abs(u[0] * v[1] - u[1] * v[0]) <= PAR_X * lu * lv):
                return False
            d = abs((a1[0] - a2[0]) * v[1] - (a1[1] - a2[1]) * v[0]) / lv
            return abs(d - abs(val)) < LEN_TOL
        if cls == "sgPntLineDist":
            if len(lines) == 1 and len(arcs) == 1:   # arc centre to line
                pa, pb = pts_of(geoms[lines[0]])
                kind, g = geoms[arcs[0]]
                p = P[g[2]] if kind == "arc" else P[g[0]]   # centre
                dx, dy = pb[0] - pa[0], pb[1] - pa[1]
                ln = math.hypot(dx, dy)
                if ln <= 0:
                    return False
                d = abs((p[0] - pa[0]) * dy - (p[1] - pa[1]) * dx) / ln
                return abs(d - val) < LEN_TOL
            if len(lines) == 1 and geoms.get("_pts") is not None:   # point to line
                pa, pb = pts_of(geoms[lines[0]])
                p = P[geoms["_pts"]]
                dx, dy = pb[0] - pa[0], pb[1] - pa[1]
                ln = math.hypot(dx, dy)
                if ln <= 0:
                    return False
                d = abs((p[0] - pa[0]) * dy - (p[1] - pa[1]) * dx) / ln
                return abs(d - val) < LEN_TOL
    return None


def check_dim(sk, P, nm, cls, val, handles):
    """Returns a result dict, or None when the dim carries no signal for this test."""
    ckeys, pids, blanks = [], [], []
    for c, h in dict.fromkeys(handles):
        if c == "sgPointHandle":
            pids.append(h)
        elif c in ("sgLineHandle", "sgArcHandle"):
            ckeys.append(("line" if c == "sgLineHandle" else "arc", h))
        elif c == "":
            blanks.append(h)      # class not read: resolved per space like the writer does
        else:
            return None
    if not ckeys or any(h == 0 for _k, h in ckeys):   # origin-line special cases: not decidable
        return None
    if val is None:
        return None
    row = {"dim": nm, "cls": cls, "val": val}
    spaces = {}
    for side, fn in (("curve", lambda k: geom_curve(sk, k)), ("srec", lambda k: geom_srec(sk, k))):
        geoms = {}
        ok = True
        for k in ckeys:
            g = fn(k)
            if g is None:
                ok = False
                break
            geoms[k] = g
        for h in blanks:
            got = [(kind, fn((kind, h))) for kind in ("line", "arc")]
            got = [x for x in got if x[1] is not None]
            if len(got) == 1:      # exactly one table fits, as the writer's does
                geoms[(got[0][0], h)] = got[0][1]
            else:
                ok = False
                break
        if ok:
            for pid in pids:
                if pid not in P:
                    ok = False
                    break
            if ok and len(pids) == 1:
                geoms["_pts"] = pids[0]
        spaces[side] = geoms if ok else None
    if spaces["curve"] is None or spaces["srec"] is None:
        row["bucket"] = "partial"
        return row
    same = (set(spaces["curve"]) == set(spaces["srec"])
            and all(norm(*spaces["curve"][k]) == norm(*spaces["srec"][k])
                    for k in spaces["curve"] if k != "_pts")
            and spaces["curve"].get("_pts") == spaces["srec"].get("_pts"))
    if same:
        row["bucket"] = "identical"
        return row
    mc = measure(cls, val, spaces["curve"], P)
    ms = measure(cls, val, spaces["srec"], P)
    if mc is None or ms is None:
        row["bucket"] = "unmeasurable"
        return row
    row["bucket"] = {(True, False): "curve_wins", (False, True): "srec_wins",
                     (True, True): "both", (False, False): "neither"}[bool(mc), bool(ms)]
    return row


def check(path: str) -> dict:
    row = {"file": path, "sketches": [], "error": None}
    try:
        feats = features.read(SwFile(path))
    except Exception as e:  # noqa: BLE001
        row["error"] = "read: %s: %s" % (type(e).__name__, e)
        return row
    if feats is None:
        row["error"] = "read: pre-2015, not numbered"
        return row
    for f in feats:
        if f.kind != "sketch":
            continue
        sk = f.sketch
        P = sk.points
        entry = {"name": sk.name, "dims": []}
        for nm, cls, val, handles in sk.dims:
            try:
                r = check_dim(sk, P, nm, cls, val, handles)
            except Exception as e:  # noqa: BLE001
                import traceback
                r = {"dim": nm, "cls": cls, "bucket": "error:%s: %s" % (type(e).__name__, e),
                     "tb": traceback.format_exc(limit=3)}
            if r is not None:
                entry["dims"].append(r)
        row["sketches"].append(entry)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    paths = []
    for s in args.sources:
        paths += part_files(s)
    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(check, p): p for p in paths}
        for fu in as_completed(futs):
            results.append(fu.result())
    results.sort(key=lambda r: r["file"])

    tally = collections.Counter()
    per_cls = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(list)
    errs = 0
    for r in results:
        if r["error"]:
            errs += 1
            continue
        for sk in r["sketches"]:
            for d in sk["dims"]:
                b = d["bucket"]
                tally[b] += 1
                per_cls[d.get("cls", "?")][b] += 1
                if b in ("curve_wins", "srec_wins", "neither") and len(samples[b]) < 8:
                    samples[b].append([r["file"], sk["name"], d.get("dim"), d.get("cls"), d.get("val")])
    print("== dim-value ground truth: %d dims over %d parts (%d unreadable) ==" % (sum(tally.values()), len(results), errs))
    for b, n in tally.most_common():
        print("  %-14s -> %d" % (b, n))
    dec = tally["curve_wins"] + tally["srec_wins"]
    if dec:
        print("  deciding dims (geometry differs, one space only): %d -> curve_of %d (%.1f%%), srec %d (%.1f%%)"
              % (dec, tally["curve_wins"], 100.0 * tally["curve_wins"] / dec, tally["srec_wins"], 100.0 * tally["srec_wins"] / dec))
    print("  per class:")
    for cls, c in sorted(per_cls.items(), key=lambda kv: -sum(kv[1].values())):
        print("    %-18s %s" % (cls, dict(c.most_common())))
    for b in ("curve_wins", "srec_wins", "neither"):
        if samples[b]:
            print("  samples %s:" % b)
            for s in samples[b]:
                print("    ", s)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(results, fh)
        print("wrote %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
