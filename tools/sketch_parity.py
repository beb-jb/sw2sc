"""Sketch parity: is every dimension and relation SolidWorks drives a sketch with delivered by the
converter, in the same condition?  (the measurement behind F-006's sketch aim)

    python tools/sketch_parity.py LIST_OR_FOLDER [LIST_OR_FOLDER...] [--jobs N] [--json OUT]

LIST_OR_FOLDER is a text file with one path per line or a folder searched recursively (.sldprt).
Each part is read with the Python reader and every sketch is written with the Python writer
(`design.sketch_feature` — the reference implementation the Rust plugin is parity-checked against
by tools/checks.py), then compared per sketch:

  dims read        len(Sketch.dims) - every dimension the reader decoded from the file
  dims delivered   distinct parameters the written sketch carries: constraint `param` references
                   plus the model parameters the writer set for them (a dim may drive a feature
                   depth instead of a sketch constraint)
  dims skipped     len(Sketch.dims_skipped) - read but meaning not decoded, so not written
  relations read   len(Sketch.relations) as stored; relations_skipped the reader left out
  geo delivered    written constraints without a `param` (geometric relations as SolidCraft constraints)

A sketch is *full* when nothing was skipped and nothing is missing; *partial* when the writer
delivered some but lost some; *missing* when the writer delivered none of what drove the sketch;
*writer error* when writing the sketch raised. Skipped dimensions are aggregated by SolidWorks
class and skipped relations by stored kind, so the next class to decode is visible.

This measures the writing pipeline, not a finished document: `solidcraft.convert` only emits a
feature tree when its kernel rebuild matches the part's solid, so artifact-level checks would
call every non-matching part "no feature" and hide exactly the sketches still to fix. The tree
Rust delivers for matching parts is covered by the parity: designs check. Read only.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sw2sc import features  # noqa: E402  (features first: it imports design at its module end)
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
        # capture what must be delivered BEFORE the writer runs: it consumes dims into
        # constraints and sets s.params (a list of {name, expr, model, unit} dicts)
        n_dims, n_dims_skipped = len(s.dims), len(s.dims_skipped)
        n_rels, n_rels_skipped = len(s.relations), s.relations_skipped
        exp_dims, exp_rels = n_dims - n_dims_skipped, n_rels - n_rels_skipped
        entry = {
            "name": s.name,
            "dims": n_dims,
            "dims_skipped": n_dims_skipped,
            "relations": n_rels,
            "relations_skipped": n_rels_skipped,
            "dims_expected": exp_dims,
            "relations_expected": exp_rels,
            "state": "missing",
        }
        try:
            built = design.sketch_feature(s, 1)
            cons = (built.get("sketch") or {}).get("constraints") or []
            dim_cons = [c for c in cons if isinstance(c, dict) and c.get("param")]
            dim_params = {c["param"] for c in dim_cons}
            param_names = {(p.get("name") if isinstance(p, dict) else p) for p in (s.params or [])}
            delivered_dims = len((dim_params | param_names) - {None})
            geo = len(cons) - len(dim_cons)
        except Exception as e:  # noqa: BLE001
            entry["state"] = "writer error"
            entry["writer_error"] = f"{type(e).__name__}: {e}"
            row["sketches"].append(entry)
            continue
        entry.update(dims_delivered=delivered_dims, geo_delivered=geo)
        # what the writer itself gave up on, with its reasons: dims by SolidWorks class, relations
        # by stored kind and why (handle unresolved / geometry not holding / kind undecoded)
        post_dims_skipped = [str(x) for x in (s.dims_skipped or [])]
        entry["post_dims_skipped"] = len(post_dims_skipped)
        for x in post_dims_skipped:
            clsx = x[x.find("("):x.find(")") + 1] if "(" in x else "?"
            row.setdefault("writer_dim_cls", collections.Counter())[clsx] += 1
        dropped = getattr(s, "relations_dropped", None) or {}
        entry["relations_dropped"] = {f"{k[0]}:{k[1]}" if isinstance(k, tuple) else str(k): v for k, v in dropped.items()}
        lost = max(0, exp_dims - delivered_dims) + max(0, exp_rels - geo) \
            + n_dims_skipped + n_rels_skipped
        if not n_dims and not n_rels:
            entry["state"] = "full"  # nothing drove it: geometry only
        elif lost == 0:
            entry["state"] = "full"
        elif delivered_dims or geo:
            entry["state"] = "partial"
        row["sketches"].append(entry)
        for d in s.dims_skipped:
            row.setdefault("dims_skipped_cls", collections.Counter())[str(d[1] if isinstance(d, tuple) and len(d) > 1 else d)] += 1
        if n_rels_skipped:
            row["relations_skipped_n"] = row.get("relations_skipped_n", 0) + n_rels_skipped
    row["dims_skipped_cls"] = dict(row.get("dims_skipped_cls", {}))
    row["writer_dim_cls"] = dict(row.get("writer_dim_cls", {}))
    row["states"] = dict(collections.Counter(e["state"] for e in row["sketches"]))
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--json")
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
        for row in ex.map(check, paths):
            rows.append(row)
            st = row.get("states", {})
            print(f"{os.path.basename(row['file'])[:44]:44s} {row.get('error') or st}", flush=True)
    tot = collections.Counter()
    cls = collections.Counter()
    wcls = collections.Counter()
    rel_drop = collections.Counter()
    for r in rows:
        tot.update(r.get("states", {}))
        cls.update(r.get("dims_skipped_cls", {}))
        wcls.update(r.get("writer_dim_cls", {}))
        for e in r.get("sketches", []):
            for k, v in (e.get("relations_dropped") or {}).items():
                rel_drop[k] += v
        for e in r.get("sketches", []):
            tot["dims"] += e["dims"]
            tot["dims_skipped"] += e["dims_skipped"]
            tot["relations"] += e["relations"]
            tot["relations_skipped"] += e["relations_skipped"]
            tot["dims_delivered"] += e.get("dims_delivered", 0)
            tot["geo_delivered"] += e.get("geo_delivered", 0)
            tot["dims_lost"] += max(0, e.get("dims_expected", 0) - e.get("dims_delivered", 0))
            tot["rels_lost"] += max(0, e.get("relations_expected", 0) - e.get("geo_delivered", 0))
    print(f"\nparts: {len(rows)}  errors: {sum(1 for r in rows if r.get('error'))}")
    states = {k: v for k, v in tot.items() if k in ("full", "partial", "missing", "no feature", "writer error")}
    print(f"sketch states: {states}")
    print(f"dims: {tot['dims']} read, {tot['dims_delivered']} delivered, {tot['dims_skipped']} skipped, "
          f"{tot['dims_lost']} short of expectation")
    print(f"relations: {tot['relations']} read, {tot['geo_delivered']} delivered as geometric constraints, "
          f"{tot['relations_skipped']} skipped, {tot['rels_lost']} short of expectation")
    if cls:
        print("reader-skipped dimension classes:", cls.most_common(12))
    if wcls:
        print("writer-skipped dimension classes:", wcls.most_common(12))
    if rel_drop:
        print("relations dropped (kind:reason):", rel_drop.most_common(15))
    if a.json:
        json.dump(rows, open(a.json, "w", encoding="utf-8"), indent=1, default=str)
        print("wrote", a.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
