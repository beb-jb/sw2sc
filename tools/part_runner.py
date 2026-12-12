"""Run one function per part in child processes, at least 20 at a time, with a hard timeout.

A ProcessPoolExecutor.map run blocks forever if one part hangs (a wedged CLI call, a search that
misses its deadline), so the whole sample run stops and the night is lost. Here every part runs
as its own child process: the thread pool never waits on a hung part longer than `timeout`,
`process_limit.run` kills the whole process tree on timeout or over the memory ceiling, and the
result is recorded as a timeout instead. Results are printed and appended to a JSONL file as
they finish, so a run that is stopped still leaves every completed part behind.

    from part_runner import run_parts
    run_parts(paths, lambda p: [sys.executable, "tool.py", "--worker", p],
              jobs=20, timeout=900, out="out/run.jsonl")

The child command must print exactly one JSON object as its last stdout line; anything else is
recorded as an error with the tail of the output. Exit code is the number of parts that failed
or timed out, so a harness can tell a wedged part from a failed one.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import process_limit  # noqa: E402


def _run_one(cmd: list[str], timeout: int, memory_mb: int) -> dict:
    t = time.time()
    try:
        r = process_limit.run(cmd, timeout=timeout, memory_mb=memory_mb)
        out = (r.stdout or "").strip()
        start = out.rfind("\n{")
        payload = out[start + 1:] if start >= 0 else (out if out.startswith("{") else "")
        if payload:
            try:
                res = json.loads(payload.strip().splitlines()[-1])
            except json.JSONDecodeError:
                res = {"error": f"worker output not JSON: {payload[-200:]}"}
        else:
            res = {"error": f"worker produced no JSON (exit {r.returncode}): "
                            + ((r.stderr or out)[-300:] or "empty")}
        if r.returncode not in (0, -9) and "error" not in res:
            res["error"] = f"worker exit {r.returncode}: " + (r.stderr or "")[-300:]
    except subprocess.TimeoutExpired:
        res = {"error": f"timeout {timeout} s"}
    except Exception as e:  # noqa: BLE001
        res = {"error": f"{type(e).__name__}: {e}"[:300]}
    res["seconds"] = round(time.time() - t, 1)
    return res


def run_parts(paths: list[str], worker_cmd, jobs: int = 20, timeout: int = 900,
              memory_mb: int = 8192, out: str | None = None, label=None) -> tuple[list[dict], int]:
    """Run `worker_cmd(path)` per part with `jobs` threads (default 20, never fewer unless
    there are fewer parts), each child killed past `timeout` seconds or `memory_mb` MiB.
    Returns the results in input order; each has the child's JSON plus `seconds` and `error`.
    With `out`, each result is appended as a JSON line the moment it finishes."""
    jobs = max(1, min(int(jobs), max(1, len(paths))))
    results: list[dict | None] = [None] * len(paths)
    lock = threading.Lock()
    fh = open(out, "a", encoding="utf-8") if out else None

    def job(i_path):
        i, p = i_path
        res = _run_one(worker_cmd(p), timeout, memory_mb)
        res = {"file": p, **res}
        results[i] = res
        with lock:
            name = label(p) if label else os.path.basename(p)
            state = res.get("error") or ("ok" if res.get("match", res.get("status")) else "no")
            print(f"[{i + 1}/{len(paths)}] {res['seconds']:6.0f}s {name}: {state}", flush=True)
            if fh:
                fh.write(json.dumps(res, default=str) + "\n")
                fh.flush()

    try:
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            list(ex.map(job, list(enumerate(paths))))
    finally:
        if fh:
            fh.close()
    filled = [r or {"file": p, "error": "did not run"} for r, p in zip(results, paths)]
    bad = sum(1 for r in filled if r.get("error"))
    return filled, bad
