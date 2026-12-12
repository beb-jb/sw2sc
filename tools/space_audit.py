"""Cross-space relation audit: for every relation the writer processes, probe BOTH curve-id
spaces (the point-handle-list cid space `curve_of` and the entity-curve-record space `srec`)
with the writer's own search semantics, and cross-tabulate the two readings against what the
writer actually did. Read only; no kernel; the writer runs once per sketch so srec_of is
materialized exactly as the writer leaves it.

    python tools/space_audit.py LIST_OR_FOLDER [LIST_OR_FOLDER...] [--jobs N] [--json OUT]

Why: the census (out/census-corpus.json, entry 18) measured that the two spaces name different
geometry for the same handle ~42% of the time, and that the writer never probes the second space
once the first validates (it breaks out of the stable loop). This audit measures how many
relations that is: groups where the writer wrote a curve_of reading while the srec space also
validates a DIFFERENT reading are silently choosing a side; groups where the writer called a
reading ambiguous while the other space offers a unique one are delivery opportunities.
"""
from __future__ import annotations

import argparse
import collections
import copy
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sw2sc import features  # noqa: E402  # features first: it back-imports design (circular)
from sw2sc import design  # noqa: E402
from sw2sc.swfile import SwFile  # noqa: E402
from feature_survey import parts as model_parts  # noqa: E402

MODES = ("offset", "direct", "position", "position1", "rawpos")


def part_files(source: str) -> list[str]:
    if os.path.isdir(source):
        return list(model_parts([source]))
    if source.lower().endswith(".sldprt"):
        return [source]
    return [ln.strip() for ln in open(source, encoding="utf-8") if ln.strip().lower().endswith(".sldprt")]


def canon(group) -> str:
    return json.dumps([list(h) for h in group])


def probe(sk, index, curves, kind, group, stable, cdeltas):
    """The writer's own per-group search restricted to one space, in its exact order: first
    (cdelta, tol) with matches decides (unique reading or ambiguity); nothing validating
    anywhere is 'none'. Returns (verdict, cdelta, reading_json)."""
    for cdelta in cdeltas:
        for tol in design._tol_tiers(kind):
            matches = {}
            for mode in MODES:
                trial = copy.copy(sk)
                trial.relations = [(kind, [group])]
                got = design._relation_constraints_mode(trial, index, curves, mode, tol, cdelta, stable)
                if got:
                    matches[json.dumps(got, sort_keys=True)] = got
                    if mode == "offset":
                        break
            if len(matches) == 1:
                return ("unique", cdelta, next(iter(matches)))
            if matches:
                return ("ambiguous", cdelta, None)
    return ("none", None, None)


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
        sk = f.sketch
        entry = {"name": sk.name, "groups": []}
        try:
            built = design.sketch_feature(sk, 1)
        except Exception as e:  # noqa: BLE001
            entry["error"] = f"writer: {type(e).__name__}: {e}"
            row["sketches"].append(entry)
            continue
        pts = built["sketch"]["points"]
        index = {}
        for i, p in enumerate(pts):
            if not p.get("fixed"):
                index[int(p["id"][1:])] = i
        for pid, (u, v) in sk.points.items():   # the file's point 1 at the origin is the fixed origin
            if pid == 1 and abs(u) < 1e-12 and abs(v) < 1e-12:
                index[pid] = 0
        curves = built["sketch"]["curves"]
        shifts = design._curve_shifts(sk)
        # what the writer recorded as dropped, by (kind, subgroup)
        dropped = {}
        for fl in getattr(sk, "relation_failures", None) or []:
            dropped[(fl["kind"], canon(fl["group"]))] = fl
        for kind, groups in sk.relations:
            for g in groups:
                for sub in design._relation_subgroups(kind, g):
                    cv = probe(sk, index, curves, kind, sub, False, shifts)
                    sv = probe(sk, index, curves, kind, sub, True, (0,))
                    fl = dropped.get((kind, canon(sub)))
                    w = "written" if fl is None else fl["reason"]
                    same = None
                    if cv[0] == "unique" and sv[0] == "unique":
                        same = cv[2] == sv[2]
                    entry["groups"].append({"kind": kind, "group": [list(h) for h in sub],
                                             "writer": w, "curve": cv[0], "srec": sv[0],
                                             "same": same, "cdelta": cv[1]})
        row["sketches"].append(entry)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--json")
    ap.add_argument("--timeout", type=float, default=600.0)
    a = ap.parse_args(argv)
    paths: list[str] = []
    for src in a.sources:
        paths += part_files(src)
    paths = list(dict.fromkeys(paths))
    if not paths:
        print("no parts")
        return 0
    rows: list[dict] = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(check, p): p for p in paths}
        for fut in as_completed(futs):
            p = futs[fut]
            try:
                row = fut.result(timeout=a.timeout)
            except Exception as e:  # noqa: BLE001
                row = {"file": p, "error": f"{type(e).__name__}: {e}", "sketches": []}
            rows.append(row)
            print(f"{os.path.basename(p)[:44]:44s} {row.get('error') or str(len(row['sketches'])) + ' sketches'}"
                  f" [{time.time()-t0:.0f}s]", flush=True)
    agg = collections.Counter()
    by_kind = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(list)
    for r in rows:
        for sk in r.get("sketches", []):
            for g in sk.get("groups", []):
                b = (g["writer"], g["curve"], g["srec"], str(g["same"]))
                agg[b] += 1
                by_kind[b][g["kind"]] += 1
                if len(samples[b]) < 4:
                    samples[b].append([os.path.basename(r["file"].replace(chr(92), "/")), sk["name"],
                                       g["kind"], g["group"], g["cdelta"]])
    tot = sum(agg.values())
    print(f"\n== cross-space relation audit: {tot} relation subgroups over {len(rows)} parts ==")
    print("  (writer, curve-space probe, srec-space probe, readings identical?) -> count")
    for b, n in agg.most_common():
        print(f"  {b[0]:9s} curve={b[1]:9s} srec={b[2]:9s} same={b[3]:5s} -> {n:6d}"
              f"   kinds {dict(by_kind[b].most_common(4))}")
    print("\nsamples of the interesting buckets:")
    for b in list(agg):
        if b[0] == "written" and b[1] == "unique" and b[2] == "unique" and b[3] == "False":
            print("  SILENT SIDE-PICK (writer wrote curve_of; srec validates a different reading):")
            for s in samples[b]:
                print("    ", s)
        if b[0] == "ambiguous" and b[2] == "unique":
            print("  DELIVERY (writer called it ambiguous; the other space offers a unique reading):")
            for s in samples[b]:
                print("    ", s)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh)
        print(f"wrote {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
