"""Triage the parts a rebuild run reported as mismatches (F-006 driver):
reads a rebuild_set results file, keeps the parts that did not match, and runs
rebuild_triage on exactly those paths -- no folder rescan, no name collisions.

    python tools/triage_mismatch.py out/rebuild-full-current.json --jobs 20 --out out/triage-mismatch.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sw2sc import verify  # noqa: E402
from rebuild_triage import run_triages  # noqa: E402


def mismatched(results_path):
    out = []
    for e in json.load(open(results_path, encoding="utf-8")):
        if not e.get("match") and os.path.exists(e["file"]):
            out.append(e["file"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results", help="rebuild_set.py --out json listing match flags")
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--budget", type=float, default=300)
    ap.add_argument("--timeout", type=int, default=1200)
    ap.add_argument("--memory-mb", type=int, default=8192)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    paths = mismatched(a.results)
    print(f"{len(paths)} mismatched parts to triage", flush=True)
    cli = verify.find_cli()
    status = verify.kernel_status(cli)
    print("kernel | " + verify.kernel_line(status), flush=True)
    if status["stale"]:
        print("WARNING: " + verify.kernel_line(status), file=sys.stderr)
    lines = []
    for path, r in run_triages(paths, cli, a.budget, a.jobs, a.timeout, a.memory_mb):
        line = f"{os.path.splitext(os.path.basename(path))[0]} | {r}"
        print(line, flush=True)
        lines.append(line)
    if a.out:
        open(a.out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print(f"wrote {a.out}", flush=True)


if __name__ == "__main__":
    main()
