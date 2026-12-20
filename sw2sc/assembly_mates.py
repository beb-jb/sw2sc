"""Convert supported saved mates to checked SolidCraft joints."""
from __future__ import annotations

import math
from collections import deque

from . import mates as records
from .assembly_math import (IDENTITY, X, Z, ZERO, across, add, compose, cross, dot, local, norm,
                            occurrence_for, scale, side_for, sub, unit, world)
from .assembly_eval import part_design, proxy_design, same_placements


def _offset(a, b):
    return dot(sub(b.point, a.point), a.dir)


def _meets(a, b, kind, value):
    if a.kind != b.kind:
        return False
    c = dot(a.dir, b.dir)
    par = abs(c) > 1.-1e-6
    w = sub(b.point, a.point)
    if kind == "Coincident" and a.kind == "plane":
        return par and abs(dot(w, a.dir)) < 1e-3
    if kind == "Distance" and a.kind == "plane":
        return par and (value is None or abs(abs(dot(w, a.dir))-value) < 1e-3)
    if kind == "Parallel" and a.kind == "plane":
        return par
    if kind == "Perpendicular" and a.kind == "plane":
        return abs(c) < 1e-6
    if kind == "PlanarAngle" and a.kind == "plane" and value is not None:
        g = math.degrees(math.acos(max(-1., min(1., c))))
        return min(abs(g-value), abs(180.-g-value)) < 1e-2
    if kind == "Concentric" and a.kind == "cylinder":
        along = dot(w, a.dir)
        return par and math.sqrt(max(0., dot(w, w)-along*along)) < 1e-3
    return False


def _pair(ents, kind, value):
    pairs = [(i, j) for i in range(len(ents)) for j in range(i+1, len(ents))
             if _meets(ents[i], ents[j], kind, value)]
    return next((p for p in pairs if ents[p[0]].component != ents[p[1]].component), pairs[0] if pairs else None)


def face_for(faces, e, p, d):
    options = []
    for f in faces:
        c = f.get("centroid")
        if not c or len(c) != 3:
            continue
        if e.kind == "plane":
            n = f.get("plane_normal")
            if not n or abs(dot(n, d)) <= 1.-1e-6 or abs(dot(sub(c, p), d)) >= .01:
                continue
        else:
            cy = f.get("cylinder") or {}
            o, a, r = cy.get("origin"), cy.get("axis"), cy.get("radius")
            if o is None or a is None or r is None:
                continue
            w = sub(p, o)
            off = math.sqrt(max(0., dot(w, w)-dot(w, a)**2))
            if abs(dot(a, d)) <= 1.-1e-6 or off >= .01 or abs(r-(e.radius or 0.)) >= .01:
                continue
        options.append((dot(sub(c, p), sub(c, p)), f))
    return min(options, key=lambda x: x[0])[1] if options else None


def outer_centre(face, edges):
    """Centre of the largest closed boundary, ignoring internal holes."""
    n, c0, name = face.get("plane_normal"), face.get("centroid"), face.get("name")
    if not n or not c0 or not name:
        return None
    u = across(n)
    if u is None:
        return None
    v = cross(n, u)
    def flat(p):
        w = sub(p, c0)
        return dot(w, u), dot(w, v)
    def near(a, b):
        return math.hypot(a[0]-b[0], a[1]-b[1]) < 1e-4
    pieces = []
    for edge in edges:
        if name not in (edge.get("name") or "").split("|"):
            continue
        if not all(edge.get(k) is not None for k in ("start", "mid", "end")):
            return None
        s, m, e = (flat(edge[k]) for k in ("start", "mid", "end"))
        full = near(s, e)
        chord = sub(e, s)
        off = float("inf") if full else abs((m[0]-s[0])*chord[1]-(m[1]-s[1])*chord[0])/math.hypot(*chord)
        if off < 1e-6:
            pieces.append([s, e])
            continue
        if full:
            c = ((s[0]+m[0])/2, (s[1]+m[1])/2)
        else:
            ax, ay = s
            bx, by = m
            cx, cy = e
            d = 2*(ax*(by-cy)+bx*(cy-ay)+cx*(ay-by))
            if abs(d) < 1e-12:
                return None
            a2, b2, c2 = ax*ax+ay*ay, bx*bx+by*by, cx*cx+cy*cy
            c = ((a2*(by-cy)+b2*(cy-ay)+c2*(ay-by))/d,
                 (a2*(cx-bx)+b2*(ax-cx)+c2*(bx-ax))/d)
        r = math.hypot(s[0]-c[0], s[1]-c[1])
        def angle(p):
            return math.atan2(p[1]-c[1], p[0]-c[0])
        a0, am = angle(s), angle(m)
        if full:
            sweep = math.tau if (am-a0) % math.tau < math.pi else -math.tau
        else:
            tm, te = (am-a0) % math.tau, (angle(e)-a0) % math.tau
            sweep = te if tm < te else te-math.tau
        pieces.append([(c[0]+r*math.cos(a0+sweep*i/256), c[1]+r*math.sin(a0+sweep*i/256)) for i in range(257)])
    best, most = None, 0.
    while pieces:
        lp = pieces.pop()
        while not near(lp[0], lp[-1]):
            k = next((i for i, p in enumerate(pieces) if near(p[0], lp[-1]) or near(p[-1], lp[-1])), None)
            if k is None:
                return None
            p = pieces.pop(k)
            if not near(p[0], lp[-1]):
                p.reverse()
            lp.extend(p[1:])
        a = cx = cy = 0.
        for p, q in zip(lp, lp[1:]):
            cr = p[0]*q[1]-q[0]*p[1]
            a += cr
            cx += (p[0]+q[0])*cr
            cy += (p[1]+q[1])*cr
        if abs(a) > most:
            most = abs(a)
            best = (cx/(3*a), cy/(3*a))
    return add(add(c0, scale(u, best[0])), scale(v, best[1])) if best else None


def _frame(occ, origin, z, x):
    t = occ["transform"]
    snap = dict(type="frame", origin=local(t, origin, True), z=local(t, z), x=local(t, x))
    return dict(occurrence=occ["id"], snap=snap)


def _side(occ, snap):
    result = dict(occurrence=occ["id"], snap=snap)
    if len(occ.get("path", [])) > 1:
        result["path"] = occ["path"]
    return result


def _base_joint(mid, name, kind, a, b, values, limits, **kw):
    return dict(id=mid, name=name, kind=kind, a=a, b=b, values=values, limits=limits,
                offset=0., offset_xy=[0., 0.], angle=0., **kw)


def make_joint(m, occs, next_id, faces_of, edges_of, renamed=None):
    """Return a face joint, a frame joint for checking, and its parameters."""
    ents = list(m.entities)
    if len(ents) > 64:
        return None, "too many saved sides to identify a unique pair"
    kind = m.kind
    if len(ents) > 2:
        pair = _pair(ents, kind, m.value)
        if pair:
            ents = [ents[i] for i in pair]
        else:
            unique = []
            for e in ents:
                if not any((u.component, u.face) == (e.component, e.face) for u in unique):
                    unique.append(e)
            ents = unique
    alt = []
    if len(ents) == 1 and kind == "Distance" and ents[0].kind == "plane" and m.value is not None:
        others = [i for i in m.instances if i != ents[0].component]
        if len(others) <= 1:
            e = ents[0]
            alt = [records.Entity(e.kind, others[0] if others else None, "(distance)",
                                  add(e.point, scale(e.dir, s*m.value)), e.dir, e.radius) for s in (1., -1.)]
            ents.append(alt[0])
    if len(ents) == 1 and (kind, ents[0].kind) in (("Coincident", "plane"), ("Parallel", "plane"), ("Concentric", "cylinder")):
        e = ents[0]
        others = [i for i in m.instances if i != e.component]
        if len(others) <= 1:
            ents.append(records.Entity(e.kind, others[0] if others else None, None, e.point, e.dir, e.radius))
    if kind == "Lock":
        sides = []
        for name in m.instances:
            o = side_for(occs, name, renamed)
            if o and not any(s["top"] == o["top"] for s in sides):
                sides.append(o)
        if len(sides) != 2:
            return None, "its two sides are not found in different placements"
        a, b = sides
        o, z, x = world(b["transform"], ZERO, True), world(b["transform"], Z), world(b["transform"], X)
        j = _base_joint(next_id, m.name, "rigid", _frame(a, o, z, x), _frame(b, o, z, x), [], [], flip=True)
        return (j, j, [], [a["top"], b["top"]]), None
    if kind == "Slot":
        if len(ents) != 2:
            return None, "its sides are not read"
        pin, wall = ents
        if pin.kind == "plane":
            pin, wall = wall, pin
        if pin.kind != "cylinder":
            return None, "its sides are not a pin and a wall or end"
        if wall.kind == "plane":
            x = cross(pin.dir, wall.dir)
            if abs(dot(pin.dir, wall.dir)) > 1e-3:
                return None, "its saved sides do not meet"
        elif wall.kind == "cylinder" and abs(dot(pin.dir, wall.dir)) > 1.-1e-6:
            w = sub(wall.point, pin.point)
            x = sub(w, scale(pin.dir, dot(w, pin.dir)))
        else:
            return None, "its sides are not a pin and a wall or end"
        if norm(x) < 1e-2:
            return None, "the slot direction is not saved"
        x = unit(x)
        a, b = side_for(occs, wall.component, renamed), side_for(occs, pin.component, renamed)
        if not a or not b or a["top"] == b["top"]:
            return None, "its sides are not in different placements"
        j = _base_joint(next_id, m.name, "pin_slot", _frame(a, pin.point, pin.dir, x),
                        _frame(b, pin.point, pin.dir, x), [0., 0.], [None, [0., 0.] if m.value is not None else None], flip=True)
        return (j, j, [], [a["top"], b["top"]]), None

    axis_plane = (len(ents) == 2 and kind in ("Distance", "Coincident", "Tangent")
                  and {e.kind for e in ents} == {"plane", "cylinder"})
    if axis_plane and ents[0].kind == "cylinder":
        ents.reverse()
    mapping = {("Coincident", "plane"): ("", "planar", 3), ("Distance", "plane"): ("distance", "planar", 3),
               ("Parallel", "plane"): ("parallel", "parallel", 4), ("Concentric", "cylinder"): ("concentric", "cylindrical", 2),
               ("PlanarAngle", "plane"): ("angle", "angle", 5), ("Perpendicular", "plane"): ("perpendicular", "perpendicular", 5)}
    spec = (("distance" if kind == "Distance" else ""), "line_on_plane", 4) if axis_plane else mapping.get((kind, ents[0].kind if ents else ""))
    if not spec:
        return None, f"{kind} mates are not supported"
    if len(ents) != 2 or (not axis_plane and ents[0].kind != ents[1].kind):
        return None, "its sides are not read"
    constraint, jk, count = spec
    a, b = ents
    c = dot(a.dir, b.dir)
    par = abs(c) > 1.-1e-6
    if axis_plane:
        off = abs(_offset(a, b))
        holds = abs(c) < 1e-6 and (kind != "Coincident" or off < 1e-3) and (
            kind != "Tangent" or b.radius is not None and abs(off-b.radius) < 1e-3)
    elif kind == "Coincident":
        holds = par and abs(_offset(a, b)) < 1e-3
    elif kind == "Concentric":
        holds = _meets(a, b, kind, m.value)
    elif kind == "Perpendicular":
        holds = abs(c) < 1e-6
    elif kind == "PlanarAngle":
        holds = m.value is None or _meets(a, b, kind, m.value)
    else:
        holds = par
    if not holds:
        return None, "its saved sides do not meet as the mate says"

    sides = []
    for index, e in enumerate(ents):
        chain = (occurrence_for(occs, e.component) or (renamed or {}).get(e.component)) if e.component is not None else []
        if chain is None:
            return None, "it names an instance the assembly no longer holds"
        if len(chain) > 1:
            top = chain[0]
            occ = dict(top, path=[top["id"]], top=top["id"])
            sides.append((occ, None, local(top["transform"], e.point, True), local(top["transform"], e.dir), None))
            continue
        occ = side_for(occs, e.component, renamed)
        cid = occ["component"]
        t = occ["transform"]
        p, d = local(t, e.point, True), local(t, e.dir)
        faces = faces_of(cid) if cid else []
        if index == 1 and alt and cid:
            e = next((candidate for candidate in alt if face_for(faces, candidate, local(t, candidate.point, True), d)), e)
            p = local(t, e.point, True)
        f = face_for(faces, e, p, d) if e.face and cid else None
        if f is None:
            sides.append((occ, None, p, d, None))
        elif e.kind == "plane":
            center = outer_centre(f, edges_of(cid)) or f.get("centroid")
            z = f.get("plane_normal")
            if not center or not z:
                return None, "no face found for a side"
            sides.append((occ, f, center, z, None))
        else:
            cy = f["cylinder"]
            o, axis, r = cy["origin"], cy["axis"], cy["radius"]
            ends = []
            for g in faces:
                center, normal = g.get("centroid"), g.get("plane_normal")
                if center and normal and abs(dot(normal, axis)) > 1.-1e-6 and abs(dot(sub(center, o), axis)) < 1e-3:
                    ends.append((dot(sub(center, o), sub(center, o)), g.get("name")))
            end = min(ends, key=lambda item: item[0])[1] if ends else None
            pick = add(add(o, scale(across(axis), r)), scale(axis, .01))
            sides.append((occ, f, o, scale(axis, -1.), dict(end=end, pick=pick)))
    if sides[0][0]["top"] == sides[1][0]["top"]:
        return None, "both sides are in one rigid subassembly"
    (oa, _, ap, az, _), (ob, _, bp, bz, _) = sides
    ta, tb = oa["transform"], ob["transform"]
    o1, z1, o2, z2 = world(ta, ap, True), world(ta, az), world(tb, bp, True), world(tb, bz)
    xa = across(z1)
    if xa is None:
        return None, "its frame has no direction"
    ya, dd = cross(z1, xa), sub(o2, o1)
    flip = dot(z1, z2) > 0
    xb, tilt, turn = xa, 0., 0.
    if jk in ("angle", "perpendicular"):
        c = dot(z1, z2)
        flip = jk == "angle" and c > 0
        tilt = math.acos(max(0., min(1., abs(c))))
        if tilt > 1e-9:
            sign = -1. if flip else 1.
            turn = math.atan2(-sign*dot(z2, xa), sign*dot(z2, ya))
        xb = add(scale(xa, math.cos(turn)), scale(ya, math.sin(turn)))
    if jk == "line_on_plane":
        flip, turn, xb = False, math.atan2(dot(z2, ya), dot(z2, xa)), z1
    xa_l, xb_l = local(ta, xa), local(tb, xb)
    if not constraint:
        constraint = "flush" if dot(a.dir, b.dir) > 0 else "mate"
    def snap(s, x):
        occ, face, o, z, end = s
        if face is None:
            sn = dict(type="frame", origin=o, z=z, x=x)
        else:
            sn = dict(face=face["name"], pick=face["point"], type="face_center", x=x)
            if end is not None:
                sn.update(type="circle_center", pick=end["pick"])
                if end["end"] is not None:
                    sn["end"] = end["end"]
        return _side(occ, sn)
    along = 0.
    if jk == "planar":
        along, values = dot(dd, z1), [dot(dd, xa), dot(dd, ya), 0.]
    elif jk == "parallel":
        values = [dot(dd, xa), dot(dd, ya), dot(dd, z1), 0.]
    elif jk in ("angle", "perpendicular"):
        values = [dot(dd, xa), dot(dd, ya), dot(dd, z1), turn, 0.]
    elif jk == "line_on_plane":
        along, values = dot(dd, z1), [dot(dd, xa), dot(dd, ya), turn, 0.]
    else:
        values = [0., dot(dd, z1)]
    j = dict(id=next_id, name=m.name, kind=jk, a=snap(sides[0], xa_l), b=snap(sides[1], xb_l),
             angle=tilt if jk == "angle" else 0., offset=along, offset_xy=[0., 0.], limits=[None]*count, values=values)
    if jk != "line_on_plane":
        j["constraint"] = constraint
    if flip:
        j["flip"] = True
    params = []
    pname = "".join(c if c.isalnum() else "_" for c in m.name)+"_D1"
    if constraint == "distance":
        params.append(dict(name=pname, expr=f"{round(abs(along), 6)} mm", unit="mm", model=False))
        j["exprs"] = dict(offset=("-" if along < 0 else "") + pname)
    if jk == "angle":
        params.append(dict(name=pname, expr=f"{round(math.degrees(tilt), 6)} deg", unit="deg", model=False))
        j["exprs"] = dict(angle=pname)
    pj = dict(j)
    for key, s, x in (("a", sides[0], xa_l), ("b", sides[1], xb_l)):
        pj[key] = _side(s[0], dict(type="frame", origin=s[2], z=s[3], x=x))
    return (j, pj, params, [oa["top"], ob["top"]]), None


def renamed_instances(mates, occs, faces_of):
    """Resolve an old instance name only when its geometry uniquely identifies it."""
    unknown = {}
    for m in mates:
        for e in m.entities:
            if e.component and not occurrence_for(occs, e.component):
                unknown.setdefault(e.component, []).append(e)
    picks = []
    for name, entities in list(unknown.items())[:200]:
        prefix = []
        if "/" in name:
            prefix = occurrence_for(occs, name.rsplit("/", 1)[0])
            if not prefix:
                continue
        parent = prefix[-1]["component"] if prefix else 0
        scored = []
        for o in occs:
            if o.get("parent") != parent:
                continue
            chain = [*prefix, o]
            placed = chain[0]["transform"]
            for part in chain[1:]:
                placed = compose(placed, part["transform"])
            faces = faces_of(o["component"])
            if not faces:
                continue
            hits = sum(face_for(faces, e, local(placed, e.point, True), local(placed, e.dir)) is not None for e in entities)
            scored.append((hits, chain))
        scored.sort(key=lambda item: -item[0])
        needed = max(1, (len(entities)*4 + 4)//5)
        if scored and scored[0][0] >= needed and (len(scored) == 1 or scored[1][0] < scored[0][0]):
            hits, chain = scored[0]
            picks.append((hits/len(entities), hits, name, chain))
    taken, result = set(), {}
    for _, _, name, chain in sorted(picks, key=lambda item: (-item[0], -item[1])):
        oid = chain[-1]["id"]
        if oid not in taken:
            taken.add(oid)
            result[name] = chain
    return result


def _culprits(indices, cap, stays):
    """Find jointly compatible candidates using bounded checks of successive halves."""
    good, moving, unchecked = [], [], []
    mid = len(indices)//2
    queue = deque([indices[:mid], indices[mid:]])
    checks = 0
    while queue:
        chunk = queue.popleft()
        if not chunk:
            continue
        checks += 1
        if checks > cap:
            unchecked.extend(chunk)
            continue
        ok = stays(good + chunk)
        if ok is None:
            unchecked.extend(chunk)
        elif ok:
            good.extend(chunk)
        elif len(chunk) == 1:
            moving.extend(chunk)
        else:
            mid = len(chunk)//2
            queue.appendleft(chunk[mid:])
            queue.appendleft(chunk[:mid])
    return good, moving, unchecked


def add_joints(mates, design, ev):
    """Add joints only when their evaluated placements remain where they were saved."""
    if not mates:
        return 0, []
    occs = design.get("occurrences", [])
    features = design.get("features", [])
    face_cache, edge_cache = {}, {}
    def geometry(cid, kind, cache):
        if cid not in cache:
            size = sum(len(f.get("step") or "") for f in features if f.get("component") == cid)
            if not cid or size > 8*1024*1024:
                cache[cid] = []
            else:
                part = part_design(design, cid)
                cache[cid] = ev.faces(part) if kind == "faces" else ev.geometry(part, "edges")
        return cache[cid]
    def faces(cid):
        return geometry(cid, "faces", face_cache)
    def edges(cid):
        return geometry(cid, "edges", edge_cache)
    renamed = renamed_instances(mates, occs, faces)
    candidates, skipped = [], []
    next_id = design.get("next_id", 1)
    for m in mates:
        candidate, why = make_joint(m, occs, next_id, faces, edges, renamed)
        if candidate is None:
            skipped.append((m.name, why))
        else:
            candidates.append(candidate)
            next_id += 1
    if not candidates:
        return 0, skipped
    first = next((o["id"] for o in occs if o.get("parent") == 0), None)
    def build(base, indices, frames=False):
        joints = [candidates[i][1 if frames else 0] for i in indices]
        held = {oid for i in indices for oid in candidates[i][3]} - {first, 0}
        params = [p for i in indices for p in candidates[i][2]]
        fmt = base.get("format", "solidcraft/74")
        try:
            if fmt.startswith("solidcraft/") and int(fmt.split("/")[1]) < 74:
                fmt = "solidcraft/74"
        except (ValueError, IndexError):
            pass
        return dict(base, format=fmt, assembly=dict(joints=joints), next_id=next_id,
                    params=base.get("params", []) + params,
                    occurrences=[dict(o, grounded=False) if o["id"] in held else o for o in base.get("occurrences", [])])

    all_indices = list(range(len(candidates)))
    large = sum(len(f.get("step") or "") for f in features) > 232*1024*1024
    before = None if large else ev.evaluate(design)
    if not large and before is None:
        return 0, skipped + [(c[0]["name"], "the assembly could not be checked") for c in candidates]
    if not large and same_placements(ev.evaluate(build(design, all_indices)), before):
        good, moving, unchecked = all_indices, [], []
        final = build(design, good)
    else:
        proxy = proxy_design(design, next_id)
        pbefore = ev.evaluate(proxy)
        if same_placements(pbefore, pbefore):
            good, moving, unchecked = _culprits(all_indices, 60, lambda ids: same_placements(ev.evaluate(build(proxy, ids, True)), pbefore))
            final = build(design, good, frames=large)
            if good and not large and not same_placements(ev.evaluate(final), before):
                framed = build(design, good, True)
                if same_placements(ev.evaluate(framed), before):
                    final = framed
                else:
                    good, moving, unchecked = _culprits(all_indices, 60, lambda ids: same_placements(ev.evaluate(build(design, ids)), before))
                    final = build(design, good)
        else:
            good, moving, unchecked = _culprits(all_indices, 60, lambda ids: (
                same_placements(ev.evaluate(build(design, ids)), before) if before else None))
            final = build(design, good)
    for i in moving:
        skipped.append((candidates[i][0]["name"], "the joint would move a placement or could not be checked"))
    for i in unchecked:
        skipped.append((candidates[i][0]["name"], "the joint was not checked within the available budget"))
    if good:
        design.update(final)
    return len(good), skipped
