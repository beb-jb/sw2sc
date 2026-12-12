"""Which id space do a sketch's relation curve handles actually number in? Read only, no kernel.

    python tools/stream_census.py LIST_OR_FOLDER [LIST_OR_FOLDER...] [--jobs N] [--json OUT]

SolidWorks numbers a sketch's curves in more than one space: the point-handle-list cid the
reader keys `curve_of` by, and the entity-curve-record id the reader keeps in `srec_geom` (plus
the region record's). A relation's curve handle is a u16 in one of them. The writer currently
keys relations by `curve_of` and guesses a `cdelta` shift when that misses; this census measures,
over a corpus, how often a relation curve handle is present at delta 0 in each space, so the
file's own canonical numbering is visible rather than guessed.

For every sketch it reports, per relation curve handle (kind, hid): present in srec_geom at 0?
present in curve_of at 0? else the cdeltas that would hit curve_of. Aggregated: the share of
curve handles each space explains at delta 0, and the cdelta distribution curve_of needs.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sw2sc import features  # noqa: E402
from sw2sc.swfile import SwFile  # noqa: E402
from feature_survey import parts as model_parts  # noqa: E402

W = range(-6, 7)


def part_files(source: str) -> list[str]:
    if os.path.isdir(source):
        return list(model_parts([source]))
    if source.lower().endswith(".sldprt"):
        return [source]
    return [ln.strip() for ln in open(source, encoding="utf-8") if ln.strip()]


def _curve_geom(sk, key, space):
    """A canonical geometry signature for the curve a key names in `space` ('curve_of' or
    'srec'), or None when it doesn't resolve. Signatures are type-aware so the two spaces compare
    like with like: a line is its two endpoints, an arc its three points, a circle its centre plus
    radius (srec stores a point on the circle and the centre, curve_of the centre and radius, so
    both reduce to centre+radius). Tells whether the two id spaces name the same curve."""
    import math
    P = sk.points
    kind, hid = key
    if space == "curve_of":
        nm = sk.curve_of.get(key)
        if not nm:
            return None
        n = int(nm[1:]) - 1
        if nm[0] == "l" and 0 <= n < len(sk.lines):
            a, b = sk.lines[n]
            pa, pb = _pt(P, a), _pt(P, b)
            return ("line", frozenset({pa, pb})) if pa and pb else None
        if nm[0] == "a" and 0 <= n < len(sk.arcs):
            a, b, c = sk.arcs[n]
            s = frozenset({_pt(P, a), _pt(P, b), _pt(P, c)})
            return ("arc", s) if None not in s else None
        if nm[0] == "c" and 0 <= n < len(sk.circles):
            c, r = sk.circles[n]
            pc = _pt(P, c)
            return ("circle", pc, round(r, 6)) if pc else None
        return None
    g = sk.srec_geom.get(key)
    if not g:
        return None
    pa, pc = g[0], g[1]
    if pa not in P or pc not in P:
        return None
    if len(g) == 3:
        pk = g[2]
        if pk not in P:
            return None
        if pa == pc:                       # a circle: centre pk, a point pa on it
            r = math.dist(P[pk], P[pa])
            return ("circle", _pt(P, pk), round(r, 6))
        s = frozenset({_pt(P, pa), _pt(P, pc), _pt(P, pk)})
        return ("arc", s) if None not in s else None
    s = frozenset({_pt(P, pa), _pt(P, pc)})
    return ("line", s) if None not in s else None


def _pt(P, pid):
    return (round(P[pid][0], 6), round(P[pid][1], 6)) if pid in P else None


def sketch_census(sk) -> dict:
    srec = set(sk.srec_geom)
    curve = set(sk.curve_of)
    region = set(sk.region)
    tot = collections.Counter()
    cd_needed = collections.Counter()
    neither = []
    disagree = []
    for _t, groups in sk.relations:
        for g in groups:
            for k, h in g:
                if k not in ("line", "arc"):
                    continue
                tot["curve_handles"] += 1
                in_srec = (k, h) in srec
                in_curve = (k, h) in curve
                in_region = (k, h) in region
                tot["in_srec0"] += in_srec
                tot["in_curve0"] += in_curve
                tot["in_region0"] += in_region
                tot["in_both0"] += (in_srec and in_curve)
                if not in_curve:
                    tot["curve0_miss"] += 1
                    ds = [d for d in W if d and (k, h + d) in curve]
                    if ds:
                        tot["curve_needs_shift"] += 1
                        cd_needed[min(ds, key=abs)] += 1
                    elif not in_srec:
                        tot["in_neither"] += 1
                        if len(neither) < 8:
                            neither.append([k, h])
                    # decisive: does the canonical curve-record space explain it at delta 0?
                    if in_srec:
                        tot["curve0_miss_srec0"] += 1
                        if ds:
                            tot["needs_shift_and_srec0"] += 1
                if in_srec and not in_curve:
                    tot["srec_only"] += 1
                # do the two spaces agree on the geometry they both name?
                if in_srec and in_curve:
                    gc = _curve_geom(sk, (k, h), "curve_of")
                    gs = _curve_geom(sk, (k, h), "srec")
                    tot["in_both_checked"] += 1
                    if gc is not None and gs is not None:
                        if gc == gs:
                            tot["both_agree"] += 1
                            tot["agree_" + gc[0]] += 1
                        else:
                            tot["both_disagree"] += 1
                            tag = gc[0] if gc[0] == gs[0] else gc[0] + "/" + gs[0]
                            tot["disagree_" + tag.replace("/", "_")] += 1
                            if len(disagree) < 8:
                                disagree.append([k, h, str(gc), str(gs)])
    return {"name": sk.name, **{k: v for k, v in tot.items()},
            "cdelta_needed": {str(k): v for k, v in cd_needed.items()}, "neither": neither,
            "disagree": disagree}


def check(path: str) -> dict:
    row = {"file": path, "sketches": [], "error": None}
    try:
        feats = features.read(SwFile(path))
    except Exception as e:  # noqa: BLE001
        row["error"] = f"read: {type(e).__name__}: {e}"
        return row
    if feats is None:
        row["error"] = "read: pre-2015, not numbered"
        return row
    for f in feats:
        if f.kind != "sketch":
            continue
        try:
            row["sketches"].append(sketch_census(f.sketch))
        except Exception as e:  # noqa: BLE001
            row["error"] = f"census {f.sketch.name}: {type(e).__name__}: {e}"
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--json", dest="json_out")
    a = ap.parse_args()
    files = sorted({p for s in a.sources for p in part_files(s)})
    print(f"census over {len(files)} parts, {a.jobs} jobs")
    rows = []
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(check, p): p for p in files}
        for fu in as_completed(futs):
            rows.append(fu.result())
    rows.sort(key=lambda r: r["file"])
    agg = collections.Counter()
    cd = collections.Counter()
    for r in rows:
        for sk in r.get("sketches", []):
            for k in ("curve_handles", "in_srec0", "in_curve0", "in_region0", "in_both0",
                      "srec_only", "curve_needs_shift", "in_neither", "curve0_miss",
                      "curve0_miss_srec0", "needs_shift_and_srec0", "in_both_checked",
                      "both_agree", "both_disagree", "agree_line", "agree_arc", "agree_circle",
                      "disagree_line", "disagree_arc", "disagree_circle", "disagree_line_arc",
                      "disagree_arc_line", "disagree_line_circle", "disagree_circle_line",
                      "disagree_arc_circle", "disagree_circle_arc"):
                agg[k] += sk.get(k, 0)
            for kk, v in (sk.get("cdelta_needed") or {}).items():
                cd[kk] += v
    ch = agg["curve_handles"] or 1
    print("\n== relation curve-handle id-space census ==")
    print(f"  curve handles total      : {agg['curve_handles']}")
    print(f"  present in srec_geom @ 0 : {agg['in_srec0']}  ({100*agg['in_srec0']/ch:.1f}%)")
    print(f"  present in curve_of  @ 0 : {agg['in_curve0']}  ({100*agg['in_curve0']/ch:.1f}%)")
    print(f"  present in region   @ 0 : {agg['in_region0']}  ({100*agg['in_region0']/ch:.1f}%)")
    print(f"  in BOTH spaces @ 0       : {agg['in_both0']}")
    print(f"  srec-only (curve_of misses): {agg['srec_only']}")
    print(f"  curve_of misses @ 0       : {agg['curve0_miss']}")
    print(f"  curve_of needs a shift   : {agg['curve_needs_shift']}")
    print(f"  in NEITHER space @ 0     : {agg['in_neither']}")
    cm = agg["curve0_miss"] or 1
    print(f"  -- DECISIVE: of curve_of-miss@0, srec_geom has @0: {agg['curve0_miss_srec0']} ({100*agg['curve0_miss_srec0']/cm:.1f}%)")
    print(f"     ...of which curve_of also hits at some delta!=0: {agg['needs_shift_and_srec0']}")
    bc = agg["in_both_checked"] or 1
    print(f"  -- two spaces agree on geometry where both present: {agg['both_agree']}/{agg['in_both_checked']} "
          f"({100*agg['both_agree']/bc:.1f}%), disagree {agg['both_disagree']}")
    print("     agree by kind :", {k[len('agree_'):]: v for k, v in agg.items() if k.startswith('agree_')})
    print("     disagree by kind:", {k[len('disagree_'):]: v for k, v in agg.items() if k.startswith('disagree_')})
    print("  cdelta curve_of needs (min-abs):", dict(sorted(cd.items(), key=lambda kv: int(kv[0]))))
    if a.json_out:
        json.dump(rows, open(a.json_out, "w", encoding="utf-8"), indent=1)
        print("wrote", a.json_out)


if __name__ == "__main__":
    main()
