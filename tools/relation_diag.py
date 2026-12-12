"""Relation/dim drop diagnosis at corpus scale: why each relation group the writer did not write
failed, and which dim was skipped. (the measurement behind fixing sketch parity systematically)

    python tools/relation_diag.py LIST_OR_FOLDER [LIST_OR_FOLDER...] [--jobs N] [--json OUT]

Reads each part with the Python reader, writes each sketch with the Python writer, and records
per sketch: relations read/delivered/dropped (by kind and reason), every dropped relation group
with its failing operands (sk.relation_failures, recorded by design.py), and every skipped dim.
Aggregates the failures by kind:reason and by signature, so the next systematic fix is visible.
Read only; no kernel, no rebuild.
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
from sw2sc import design  # noqa: E402
from sw2sc.swfile import SwFile  # noqa: E402
from feature_survey import parts as model_parts  # noqa: E402


def part_files(source: str) -> list[str]:
    if os.path.isdir(source):
        return list(model_parts([source]))
    return [ln.strip() for ln in open(source, encoding="utf-8") if ln.strip().lower().endswith(".sldprt")]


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
        s = f.sketch
        n_dims, n_dims_skipped = len(s.dims), len(s.dims_skipped)
        n_rels, n_rels_skipped = len(s.relations), s.relations_skipped
        entry = {"name": s.name, "dims": n_dims, "relations": n_rels,
                 "dims_expected": n_dims - n_dims_skipped, "relations_expected": n_rels - n_rels_skipped}
        try:
            built = design.sketch_feature(s, 1)
        except Exception as e:  # noqa: BLE001
            entry["state"] = "writer error"
            entry["writer_error"] = f"{type(e).__name__}: {e}"
            row["sketches"].append(entry)
            continue
        cons = (built.get("sketch") or {}).get("constraints") or []
        dim_cons = [c for c in cons if isinstance(c, dict) and c.get("param")]
        geo = len(cons) - len(dim_cons)
        entry.update(state="full" if (getattr(s, "relations_skipped", 0) == 0 and not s.dims_skipped) else "partial",
                     geo_delivered=geo, relations_written=getattr(s, "relations_written", 0),
                     relations_dropped={f"{k[0]}:{k[1]}": v for k, v in (getattr(s, "relations_dropped", None) or {}).items()},
                     dims_skipped=[str(x) for x in s.dims_skipped],
                     relation_failures=getattr(s, "relation_failures", []))
        row["sketches"].append(entry)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--json")
    ap.add_argument("--timeout", type=float, default=300.0)
    a = ap.parse_args(argv)
    paths: list[str] = []
    for src in a.sources:
        paths += part_files(src)
    paths = list(dict.fromkeys(paths))
    if not paths:
        print("no parts")
        return 0
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(check, p): p for p in paths}
        for fut in as_completed(futs):
            p = futs[fut]
            try:
                row = fut.result(timeout=a.timeout)
            except Exception as e:  # noqa: BLE001
                row = {"file": p, "error": f"{type(e).__name__}: {e}", "sketches": []}
            rows.append(row)
            print(f"{os.path.basename(p)[:44]:44s} {row.get('error') or len(row['sketches'])} sketches", flush=True)
    # aggregate
    tot = collections.Counter()
    drop = collections.Counter()
    fail_sig = collections.Counter()
    handle_kinds = collections.Counter()
    geom_res = collections.Counter()
    dim_cls = collections.Counter()
    for r in rows:
        for s in r.get("sketches", []):
            if s.get("state") == "writer error":
                continue
            tot["relations"] += s["relations"]
            tot["relations_written"] += s.get("relations_written", 0)
            for k, v in (s.get("relations_dropped") or {}).items():
                tot["dropped"] += v
                drop[k] += v
            sig = tuple(sorted((k, v) for k, v in (s.get("relations_dropped") or {}).items()))
            if any(v for v in (s.get("relations_dropped") or {}).values()) or s.get("dims_skipped"):
                fail_sig[(sig, tuple(s.get("dims_skipped", [])))] += 1
            for f in s.get("relation_failures", []):
                if f["reason"] == "handle":
                    for d in f.get("detail", []):
                        if d[1] == "unresolved":
                            handle_kinds[(f["kind"], d[0][0], tuple(sorted(set(x.split("[")[0] for x in d[2]))))] += 1
                elif f["reason"] == "geometry":
                    res = f.get("residual")
                    bucket = "none" if res is None else ("~0" if res < 1e-6 else ("<1mm" if res < 1 else ("mm" if res < 1000 else "huge")))
                    geom_res[(f["kind"], bucket)] += 1
            for d in s.get("dims_skipped", []):
                dim_cls[d[d.find("("):d.find(")") + 1] if "(" in d else "?"] += 1
    print(f"\nparts: {len(rows)}  errors: {sum(1 for r in rows if r.get('error'))}")
    print(f"relations: {tot['relations']} read, {tot['relations_written']} written, {tot['dropped']} dropped")
    print("drops by kind:reason:", drop.most_common(20))
    print("handle failures (kind, operand kind, tables-with-neighbour):", handle_kinds.most_common(15))
    print("geometry residuals (kind, bucket):", geom_res.most_common(15))
    print("dim classes skipped:", dim_cls.most_common(12))
    print("top loss signatures:")
    for k, v in fail_sig.most_common(15):
        print(" ", v, "x", k)
    if a.json:
        json.dump(rows, open(a.json, "w", encoding="utf-8"), indent=1, default=str)
        print("wrote", a.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
