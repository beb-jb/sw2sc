"""Why is each dimension the writer skipped still not delivered? Corpus-wide, by shape.

    python tools/dim_gap.py LIST_OR_FOLDER [--jobs N] [--json OUT] [--top N]

Writes one record per skipped dimension: its class, the handles it carries, whether those handles
name anything under the numberings the writer tries, and what the geometry measures against the
file's value. Aggregated by signature, that is the fix list for the remaining dimension gap -
a class whose skips all carry unresolved handles is a numbering problem, one whose handles resolve
but whose measured value disagrees is a meaning problem, and the two need different changes.
"""
import collections
import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sw2sc import features  # noqa: E402  # features first: it imports design back (cycle)
from sw2sc import design  # noqa: E402
from sw2sc.swfile import SwFile  # noqa: E402


def classify(sk, nm, cls, val, handles):
    """One skipped dimension, reduced to the question that decides its fix."""
    P = sk.points
    pts = [h for c, h in handles if c == "sgPointHandle"]
    crv = [("line" if c == "sgLineHandle" else "arc", h)
           for c, h in handles if c in ("sgLineHandle", "sgArcHandle")]
    out = {"cls": cls, "pts": len(pts), "lines": sum(k == "line" for k, _ in crv),
           "arcs": sum(k == "arc" for k, _ in crv), "other": len(handles) - len(pts) - len(crv)}
    # does each handle name something, at the file's own numbering or a shifted one?
    def named(kind, h):
        if sk.curve_of.get((kind, h)):
            return "direct"
        return "shift" if any(sk.curve_of.get((kind, h + d)) for d in design._curve_shifts(sk)) else "none"
    resolved = [bool(sk.curve_of.get((k, h)) or any(sk.curve_of.get((k, h + d)) for d in design._curve_shifts(sk)))
                for k, h in crv]
    if crv:
        out["curve_named"] = "".join(sorted({("d" if sk.curve_of.get((k, h)) else "s") if ok else "n"
                                             for (k, h), ok in zip(crv, resolved)}))
    if pts:
        out["point_named"] = "p" if any(h in P or h + 1 in P for h in pts) else "?"
    # what would the geometry say, for the shapes the writer decodes at all
    if out["lines"] == 2 and all(resolved):
        def cid(kind, h):
            return sk.curve_of.get((kind, h)) or next(
                (sk.curve_of[(kind, h + d)] for d in design._curve_shifts(sk) if sk.curve_of.get((kind, h + d))), None)
        try:
            (a1, b1) = sk.lines[int(cid("line", crv[0][1]) [1:]) - 1]
            (a2, b2) = sk.lines[int(cid("line", crv[1][1])[1:]) - 1]
        except (ValueError, IndexError, TypeError):
            return out
        u = (P[b1][0] - P[a1][0], P[b1][1] - P[a1][1])
        v = (P[b2][0] - P[a2][0], P[b2][1] - P[a2][1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if not lu or not lv:
            return out
        out["parallel"] = round(abs(u[0] * v[1] - u[1] * v[0]) / (lu * lv), 6)
        def perp(p, q, r):
            dx, dy = P[r][0] - P[q][0], P[r][1] - P[q][1]
            m = math.hypot(dx, dy)
            return abs((P[p][0] - P[q][0]) * dy - (P[p][1] - P[q][1]) * dx) / m
        ds = [perp(p, a2, b2) for p in (a1, b1)] + [perp(p, a1, b1) for p in (a2, b2)]
        out["gap_mm"] = round(min(ds) * 1000, 4)
        out["end_mm"] = round(min(math.dist(P[a1], P[a2]), math.dist(P[a1], P[b2]),
                                  math.dist(P[b1], P[a2]), math.dist(P[b1], P[b2])) * 1000, 4)
        out["val_mm"] = round(val * 1000, 4)
    return out


def one(path):
    out = []
    try:
        feats = features.read(SwFile(path))
    except Exception:  # noqa: BLE001  # an unreadable part contributes no dimensions
        return out
    for f in feats or []:
        if f.kind != "sketch" or f.sketch is None:
            continue
        sk = f.sketch
        try:
            design.sketch_feature(sk, 1)
        except Exception:  # noqa: BLE001
            continue
        skipped = {str(x) for x in (sk.dims_skipped or [])}
        for nm, cls, val, handles in sk.dims:
            if f"{nm} ({cls})" in skipped:
                rec = classify(sk, nm, cls, val, handles)
                rec["part"] = os.path.basename(path)
                out.append(rec)
    return out


def paths_of(arg):
    if os.path.isdir(arg):
        return [os.path.join(r, f) for r, _d, fs in os.walk(arg) for f in fs if f.lower().endswith(".sldprt")]
    return [l.strip() for l in open(arg, encoding="utf-8") if l.strip() and os.path.exists(l.strip())]


def main(argv):
    src = argv[1]
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else max(1, (os.cpu_count() or 4) - 4)
    top = int(argv[argv.index("--top") + 1]) if "--top" in argv else 40
    paths = []
    for a in src.split(";") if ";" in src else [src]:
        paths += paths_of(a)
    recs = []
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        for got in ex.map(one, paths, chunksize=1):
            recs += got
    sig = collections.Counter(json.dumps({k: v for k, v in r.items() if k != "part"}, sort_keys=True) for r in recs)
    byclass = collections.Counter(r["cls"] for r in recs)
    print(f"{len(paths)} parts, {len(recs)} dimensions skipped")
    for k, v in byclass.most_common():
        print(f"  {v:5d}  {k}")
    print("--- signatures ---")
    for k, v in sig.most_common(top):
        print(f"  {v:5d} x {k}")
    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w", encoding="utf-8") as fh:
            json.dump(recs, fh)
        print(f"wrote {argv[argv.index('--json') + 1]}")


if __name__ == "__main__":
    main(sys.argv)
