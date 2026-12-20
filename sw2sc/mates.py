"""Read mate records and their saved planes or axes from an assembly stream."""
from __future__ import annotations

import math
import re
import struct
from collections import Counter
from dataclasses import dataclass, field

from . import archive


@dataclass
class Entity:
    kind: str
    component: str | None
    face: str | None
    point: tuple
    dir: tuple
    radius: float | None = None


@dataclass
class Mate:
    kind: str
    name: str
    entities: list[Entity] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)
    instances: list[str] = field(default_factory=list)
    value: float | None = None


def _texts(b):
    out, i = [], 0
    while i + 4 <= len(b):
        if b[i:i + 3] == b"\xff\xfe\xff":
            n, at = b[i + 3], i + 4
            if n == 255 and i + 6 <= len(b):
                n, at = struct.unpack_from("<H", b, i + 4)[0], i + 6
            if n and at + 2 * n <= len(b):
                out.append((i, b[at:at + 2 * n].decode("utf-16le", "replace")))
                i = at + 2 * n
                continue
        i += 1
    return out


_NAMES = {
    "deckungsgleich": "Coincident", "coincident": "Coincident",
    "konzentrisch": "Concentric", "concentric": "Concentric",
    "abstand": "Distance", "distance": "Distance", "parallel": "Parallel",
    "senkrecht": "Perpendicular", "perpendicular": "Perpendicular",
    "winkel": "PlanarAngle", "angle": "PlanarAngle", "langloch": "Slot", "slot": "Slot",
    "symmetrisch": "Symmetric", "symmetric": "Symmetric", "tangential": "Tangent",
    "tangent": "Tangent", "sperren": "Lock", "lock": "Lock", "limitabstand": "LimitDistance",
    "limitdistance": "LimitDistance", "limitwinkel": "LimitPlanarAngle",
    "limitangle": "LimitPlanarAngle", "breite": "Width", "width": "Width",
}


def _kind(cls):
    return cls.removeprefix("moMate").removesuffix("_c").removesuffix("Dim")


def _named_kind(name):
    return _NAMES.get(re.sub(r"[0-9]+$", "", name.strip()).strip().lower())


def _tag_classes(classes, tagged):
    """Assign observed tags to class declarations in stream order."""
    tags = sorted({t for _, t, _ in tagged})
    classes = sorted(classes)
    if len(tags) > 512 or len(classes) > 512:
        return []
    by_tag = {t: [] for t in tags}
    for at, t, name in tagged:
        by_tag[t].append((at, name))
    best = [[0.] * (len(classes) + 1) for _ in range(len(tags) + 1)]
    how = [[0] * (len(classes) + 1) for _ in range(len(tags) + 1)]
    for j, t in enumerate(tags, 1):
        for k, (off, est, cls) in enumerate(classes, 1):
            score, h = best[j - 1][k], 1
            if best[j][k - 1] > score:
                score, h = best[j][k - 1], 2
            if all(at >= off for at, _ in by_tag[t]):
                votes = sum(_named_kind(n) == _kind(cls) for _, n in by_tag[t])
                candidate = best[j - 1][k - 1] + 1 + votes - 1e-7 * abs(t - est)
                if candidate > score:
                    score, h = candidate, 3
            best[j][k], how[j][k] = score, h
    assigned, j, k = {}, len(tags), len(classes)
    while j and k:
        h = how[j][k]
        if h == 1:
            j -= 1
        elif h == 2:
            k -= 1
        else:
            assigned[tags[j - 1]] = classes[k - 1][2]
            j, k = j - 1, k - 1
    return [(at, assigned[t]) for at, t, _ in tagged if t in assigned]


def _f64(b, at):
    if at < 0 or at + 8 > len(b):
        return None
    x = struct.unpack_from("<d", b, at)[0]
    return x if math.isfinite(x) else None


def _point_dir(b, at, cylinder=False):
    if at < 0 or at + (56 if cylinder else 48) > len(b):
        return None
    v = struct.unpack_from("<" + ("7d" if cylinder else "6d"), b, at)
    p, d = v[:3], v[3:6]
    if not all(math.isfinite(x) for x in v) or any(abs(x) >= 100 for x in p):
        return None
    if abs(math.sqrt(sum(x*x for x in d)) - 1) >= 1e-9:
        return None
    if cylinder and not 1e-7 < v[6] < 100:
        return None
    return p, d, v[6] if cylinder else None


def _geometry(b, recs):
    found = []
    for cls, cylinder in (("moAbsoluteRefPlnData_c", False), ("moRefCylinder_c", True)):
        decl = next((r for r in recs if r.new_class and r.cls == cls), None)
        if not decl:
            continue
        at = decl.offset + 6 + len(cls)
        delta = next((d for d in range(1000 if cylinder else 1) if _point_dir(b, at + d, cylinder)), None)
        if delta is None:
            continue
        p, d, r = _point_dir(b, at + delta, cylinder)
        found.append((decl.offset, "cylinder" if cylinder else "plane", p, d, r))
        hits = []
        for i in range(decl.offset + 1, max(decl.offset + 1, len(b) - 2 - delta)):
            if b[i + 1] < 128:
                continue
            tag = int.from_bytes(b[i:i + 2], "little")
            if tag == 0xffff or not -1000 <= (tag & 0x7fff) - (decl.number - 1) <= 150:
                continue
            geo = _point_dir(b, i + 2 + delta, cylinder)
            if geo:
                hits.append((tag, i, geo))
        counts = Counter(t for t, _, _ in hits)
        most = max(counts.values(), default=0)
        for t, i, (p, d, r) in hits:
            if counts[t] == most:
                found.append((i, "cylinder" if cylinder else "plane", p, d, r))
    return sorted(found, key=lambda x: x[0])


def read_stream(b: bytes) -> list[Mate]:
    if not b:
        return []
    recs = archive.records(b, resync=True)
    classes = [(r.offset, r.number - 1, r.cls) for r in recs
               if r.new_class and r.cls.startswith("moMate") and "Analysis" not in r.cls]
    first = next((at + 6 + len(cls) for at, _, cls in classes
                  if b[at + 8 + len(cls):at + 11 + len(cls)] == b"\xff\xfe\xff"), None)
    if first is None:
        return []
    part = b[first:first + 2]
    found = [(at, cls) for at, _, cls in classes if b[at + 6 + len(cls):at + 11 + len(cls)] == part + b"\xff\xfe\xff"]
    class_offsets = {at for at, _, _ in classes}
    tagged = []
    cursor = 2
    while True:
        j = b.find(part + b"\xff\xfe\xff", cursor)
        if j < 0:
            break
        i, cursor = j - 2, j + 1
        if i in class_offsets or b[i + 1] < 128:
            continue
        ts = _texts(b[i + 4:min(i + 400, len(b))])
        if ts and ts[0][0] == 0 and re.fullmatch(r"D[0-9]*", ts[0][1]):
            continue
        tagged.append((i, int.from_bytes(b[i:i + 2], "little") & 0x7fff, ts[0][1] if ts else ""))
    found = sorted(found + _tag_classes(classes, tagged))
    geos = _geometry(b, recs)
    out = []
    for n, (start, cls) in enumerate(found):
        stop = found[n + 1][0] if n + 1 < len(found) else len(b)
        span, kind = b[start:stop], _kind(cls)
        ts = _texts(span)
        entities = []
        for at, gkind, p, d, radius in geos:
            if not start <= at < stop:
                continue
            def named(test):
                return next((t.strip().rstrip(",").strip() for i, t in reversed(ts) if i < at - start and test(t)), None)
            face = named(lambda t: t.startswith("mo") and "SurfIdRep" in t)
            comp = named(lambda t: "@" in t and "\\" not in t)
            entities.append(Entity(gkind, comp, face, tuple(x * 1000 for x in p), d,
                                   radius * 1000 if radius is not None else None))
        want = "cylinder" if kind == "Concentric" else "plane"
        entities = [e for e in entities if not any(o.face and o.component and o.face == e.face
                    and o.component == e.component and o.kind != e.kind and o.kind == want for o in entities)]
        instances = list(dict.fromkeys(t.strip() for _, t in ts if "@" in t and "\\" not in t))
        v = next((_f64(span, i + 30) for i, t in ts if t == "D1"), None)
        if v is not None:
            v = (math.degrees(v) if "Angle" in kind else v * 1000) if abs(v) < 100 else None
        out.append(Mate(kind, ts[0][1] if ts else "", entities,
                        [r.cls for r in recs if start <= r.offset < stop], instances, v))
    return out


def read(sw):
    key = next((k for k in sw.streams if k.startswith("Contents/Config-0") and k.endswith("-MatesList")), None)
    return read_stream(sw.streams[key]) if key else []
