"""Which feature classes the reader leaves unconverted, and how many parts each one blocks."""
import collections, os, sys
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sw2sc import features
from sw2sc.swfile import SwFile


def one(p):
    try:
        fs = features.read(SwFile(p))
    except Exception:
        return [("ERR", os.path.basename(p))]
    return [(f.cls, os.path.basename(p)) for f in fs or [] if f.kind == "tbd"]


def main():
    paths = [l.strip() for l in open(sys.argv[1], encoding="utf-8") if l.strip() and os.path.exists(l.strip())]
    tally = collections.Counter(); parts = collections.defaultdict(set)
    with ProcessPoolExecutor(max_workers=8) as ex:
        for recs in ex.map(one, paths, chunksize=2):
            for cls, p in recs:
                tally[cls] += 1; parts[cls].add(p)
    print(f"{len(paths)} parts; unconverted feature classes:")
    for c, n in tally.most_common(20):
        print(f"  {n:5d} occurrences in {len(parts[c]):3d} parts  {c}")


if __name__ == "__main__":
    main()
