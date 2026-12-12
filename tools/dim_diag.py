"""Scratch: why are sgPntPntDist dimensions skipped? Reads one part and, for every point-to-point
dimension the writer did not deliver, reports which point numberings resolve and how far the
measured distance is from the file's value. Diagnostic only; not part of the converter.

    python tools/dim_diag.py PATH [--cls sgPntPntDist] [--limit 12]
"""
import collections
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sw2sc import features  # noqa: E402  # features first: it imports design back (cycle)
from sw2sc import design  # noqa: E402
from sw2sc.swfile import SwFile  # noqa: E402


def shape(sk, nm, cls, val, handles):
    """What a skipped dimension actually names, and whether the file's value is the distance
    between what it names (so a class the writer does not decode for that shape is visible)."""
    pts = [h for c, h in handles if c == "sgPointHandle"]
    crv = [("line" if c == "sgLineHandle" else "arc", h) for c, h in handles if c != "sgPointHandle"]
    P = sk.points
    out = {"points": len(pts), "curves": len(crv), "kind": "+".join(sorted({k for k, _ in crv})) or "-"}
    if not crv:
        return out
    keys = []
    for k, h in crv:
        cid = sk.curve_of.get((k, h))
        keys.append(cid)
        if cid is None:
            for d in (1, -1, 2, -2):
                if sk.curve_of.get((k, h + d)):
                    keys[-1] = sk.curve_of[(k, h + d)]
                    break
    if len(keys) == 2 and all(keys) and keys[0][0] == keys[1][0] == "l":
        (a1, b1), (a2, b2) = sk.lines[int(keys[0][1:]) - 1], sk.lines[int(keys[1][1:]) - 1]
        u = (P[b1][0] - P[a1][0], P[b1][1] - P[a1][1])
        v = (P[b2][0] - P[a2][0], P[b2][1] - P[a2][1])
        n = math.hypot(*u) * math.hypot(*v)
        out["parallel"] = None if not n else round(abs(u[0] * v[1] - u[1] * v[0]) / n, 6)
        d = min(math.dist(P[p], (P[q], P[r])) if False else 0.0 for p in ()) if False else None
        # distance from each end of line 1 to line 2, the perpendicular distance between parallels
        def dp(p, l):
            q, r = l
            dx, dy = P[r][0] - P[q][0], P[r][1] - P[q][1]
            m = math.hypot(dx, dy)
            return None if not m else abs((P[p][0] - P[q][0]) * dy - (P[p][1] - P[q][1]) * dx) / m
        ds = [dp(p, (q, r)) for p in (a1, b1) for q, r in ((a2, b2),)] + \
             [dp(p, (a1, b1)) for p in (a2, b2)]
        ds = [x for x in ds if x is not None]
        out["gap_mm"] = None if not ds else round(min(ds) * 1000, 4)
        out["val_mm"] = round(val * 1000, 4)
    return out


def main(argv):
    path = argv[1]
    want = argv[argv.index("--cls") + 1] if "--cls" in argv else "sgPntPntDist"
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 12
    feats = features.read(SwFile(path))
    shown = 0
    import collections
    tally = collections.Counter()
    for f in feats or []:
        if f.kind != "sketch" or f.sketch is None:
            continue
        sk = f.sketch
        design.sketch_feature(sk, 1)
        skipped = {str(x) for x in (sk.dims_skipped or [])}
        for nm, cls, val, handles in sk.dims:
            if cls != want or f"{nm} ({cls})" not in skipped:
                continue
            sh = shape(sk, nm, cls, val, handles)
            tally[json.dumps(sh, sort_keys=True)] += 1
            if shown >= limit:
                continue
            shown += 1
            print(f"{sk.name} {nm} {cls} {json.dumps(sh, sort_keys=True)}")
    for k, v in tally.most_common(6):
        print(f"  {v:4d} x {k}")


if __name__ == "__main__":
    main(sys.argv)
