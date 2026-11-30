"""The feature tree of a SolidWorks part, read from its feature stream (F-006).

Reads `Contents/Config-0-ResolvedFeatures` with the object numbering of sw2sc.archive and
returns the features in order: sketches (points, lines, arcs, circles and the plane they are
on), extrudes and cut-extrudes (their sketch and depth), and every other feature as a TBD
entry with its name, so it keeps its place in the tree. See docs/clean-room.md for each layout
and logs/working-log.md for how it was found.

Only what has been checked is decoded; a feature is marked `"tbd"` with the reason otherwise.
Lengths come out in millimetres, positions in the part's model space.
"""
from __future__ import annotations

import json
import html
import math
import re
import struct
from dataclasses import dataclass, field

from . import archive

STREAM = "Contents/Config-0-ResolvedFeatures"
SKETCH = "moProfileFeature_c"
BOSS = "moExtrusion_c"
REVOLVE = "moRevolution_c"
REVCUT = "moRevCut_c"
FILLET = "Fillet_c"
CHAMFER = "Chamfer_c"


def _is_fillet_class(cls: str, saved_type: str | None) -> bool:
    """edgeRadiusObject_c is a fillet only where KeyWords identifies the named feature as one."""
    return cls == FILLET or (cls == "edgeRadiusObject_c" and saved_type == "Fillet")
HOLE = "moHoleWzd_c"
MIRRORS = {"moMirrorPattern_c", "moMirrorSolid_c"}
THREAD = "moSweepThread_c"
PATTERNS = {"moLPattern_c": "linear", "moCirPattern_c": "circular", "moCurvePattern_c": "curve"}


def _straight_pattern_path(b: bytes, start: int, end: int, feats: list) -> str | None:
    """The unique unused one-line sketch whose feature id a curve pattern references."""
    found = []
    for f in feats:
        if f.kind != "sketch" or f.sketch.used or len(f.sketch.lines) != 1 or f.sketch.arcs or f.sketch.circles:
            continue
        a, c = f.sketch.lines[0]
        if a not in f.sketch.points or c not in f.sketch.points or not f.fid:
            continue
        p, q = f.sketch.points[a], f.sketch.points[c]
        if math.dist(p, q) < 1e-12:
            continue
        if b.find(struct.pack("<I", f.fid), start, end) >= 0:
            found.append(f.name)
    return found[0] if len(found) == 1 else None


def straight_pattern_directions(sk: Sketch, choice=0) -> list:
    """A straight curve pattern's forward and reverse model-space directions."""
    if len(sk.lines) != 1 or not sk.planes:
        return []
    a, c = sk.lines[0]
    if a not in sk.points or c not in sk.points:
        return []
    x, y, _n = sk.planes[min(choice, len(sk.planes) - 1)][0]
    p, q = sk.points[a], sk.points[c]
    du, dv = q[0] - p[0], q[1] - p[1]
    length = math.hypot(du, dv)
    if length < 1e-12:
        return []
    du, dv = du / length, dv / length
    direction = [du * x[i] + dv * y[i] for i in range(3)]
    return [direction, [-v for v in direction]]


def _fixed_pattern_dims(dims: dict) -> dict:
    """A linear pattern's FIX_n pair: spacing first, then instance count."""
    if len(dims) != 2:
        return {}
    fixed = []
    for name, value in dims.items():
        m = re.fullmatch(r"FIX_(\d+)", name)
        if not m or not re.fullmatch(r"\d+(?:\.\d+)?", value):
            return {}
        fixed.append((int(m.group(1)), value))
    fixed.sort(key=lambda x: x[0])
    if fixed[1][0] != fixed[0][0] + 1:
        return {}
    spacing, count = float(fixed[0][1]), float(fixed[1][1])
    if spacing <= 0 or count < 1 or not count.is_integer():
        return {}
    return {"D1": fixed[1][1], "D3": fixed[0][1]}


# a Hole Wizard hole's named parameters (SolidWorks' own names) -> what they are
_HOLE_PARAMS = {"Hole Dia.": "diameter", "Thru Hole Dia.": "diameter", "Tap Drill Dia.": "diameter",
                "Hole Depth": "depth", "Thru Hole Depth": "depth", "Tap Drill Depth": "depth",
                "C'Sink Dia.": "cs_diameter", "C'Sink Angle": "cs_angle", "C'Bore Dia.": "cb_diameter",
                "C'Bore Depth": "cb_depth", "Drill Angle": "tip_angle",
                "Near C'Sink Dia.": "cs_diameter", "Near C'Sink Angle": "cs_angle",
                "Thru Tap Drill Dia.": "diameter", "Thru Tap Drill Depth": "depth",
                # a tapped hole with no drill diameter of its own lists this (the hole as drilled)
                "Thread Major Dia.": "thread_major",
                # names some files use (older Hole Wizard data, Portuguese files' holes)
                "Diameter": "diameter", "Depth": "depth", "C-Bore Diameter": "cb_diameter", "C-Bore Depth": "cb_depth",
                "C-Sink Diameter": "cs_diameter", "C-Sink Angle": "cs_angle",
                # Polish
                "Średnica otworu gwintowanego na wylot": "diameter", "Głębokość otworu gwintowanego na wylot": "depth",
                # French
                "Diamètre du perçage": "diameter", "Diamètre du perçage jusqu'au prochain": "diameter",
                "Profondeur du perçage": "depth", "Profondeur du perçage jusqu'au prochain": "depth",
                "Diamètre du fraisage entrant": "cs_diameter", "Angle du fraisage entrant": "cs_angle",
                "Diamètre du lamage": "cb_diameter", "Profondeur du lamage": "cb_depth",
                "Angle de pointe": "tip_angle"}
CUT = "moICE_c"
IMPORTED = {"moBaseBody_c", "moRefSurface_c", "moMirrorStock_c", "moMBimport_c", "moSplitBody_c"}  # a body (or surface) imported, or a mirror of another part file: no tree here
# Named records that are not features: folders, parameters, dimensions, handles and helper data.
# Every other named record is a feature, so a feature of a kind not converted yet still keeps its
# place in the tree as TBD instead of being skipped.
NOT_FEATURES = {"moDetailCabinet_c", "moFavoriteHandle_c", "moCompRefPlane_c", "moPointBackedUpData_c",
                "moOriginProfileFeature_c", "moPLine_c", "moVertexRef_c", "moIntegerParameter_c",
                "moScalerParameter_c", "moFoldUpDownSketchFolder_c", "moDimTolerance_c", "moAttributeDef_c",
                "moAttribute_c"}


def is_feature_class(cls: str) -> bool:
    return not (cls in NOT_FEATURES or cls.startswith("pre") or cls.startswith("sg") or
                cls.endswith(("Folder_c", "Parameter_c", "Dim", "Dim_c", "Handle", "Handle_c", "Data_c",
                              "IdRep_c", "Options_c", "Region_c", "ValG", "ValG_c", "ValG2_c", "Radial_c",
                              "Chain_c", "Ref_c", "Ref_w", "Spec_c", "IdRepN_c")))   # (…Spec_c: an extrude's end conditions)


FEATURE_CLASSES = None  # see is_feature_class
FRONT = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
# SolidWorks' Front, Top and Right planes as sketch frames (x, y, normal)
STANDARD_PLANES = (FRONT, ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
                   ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)))
TOL = 1e-9  # metres


@dataclass
class Sketch:
    name: str
    offset: int
    end: int = 0                                     # one past the sketch's records (its feature boundary)
    points: dict = field(default_factory=dict)       # id -> (x, y) in metres, sketch plane
    point_order: list = field(default_factory=list)   # original record order, kept when contours remove points
    lines: list = field(default_factory=list)         # (point id, point id)
    construction: set = field(default_factory=set)    # indices into lines of construction lines
    construction_arcs: set = field(default_factory=set)    # indices into arcs retained as references
    construction_circles: set = field(default_factory=set) # indices into circles retained as references
    alt_centres: dict = field(default_factory=dict)   # arc index -> the other centre it may have (x, y)
    dropped: list = field(default_factory=list)       # curves left out (a line with one end read)
    point_flags: dict = field(default_factory=dict)   # point id -> the byte after its header's `80 BF`
    region: list = field(default_factory=list)        # (kind, curve id) the file's region names
    chain: list = field(default_factory=list)         # the point ids a chain record names, in order
    arcs: list = field(default_factory=list)          # (start id, end id, centre id)
    circles: list = field(default_factory=list)       # (centre id, radius m)
    planes: list = field(default_factory=list)        # candidates: ((x, y, normal), translation, how)
    problems: list = field(default_factory=list)
    curve_of: dict = field(default_factory=dict)      # (line/arc, file curve id) -> SolidCraft curve id
    dims: list = field(default_factory=list)          # (name, SolidWorks class, value m/rad, handles)
    dims_skipped: list = field(default_factory=list)  # dimensions not written (meaning not decoded)
    relations: list = field(default_factory=list)     # (type, entity groups) as stored
    relations_skipped: int = 0                        # relations not written
    relations_written: int = 0                        # relations written as constraints
    raw_point_ids: list = field(default_factory=list)  # point id at each point-record position
    srec_geom: dict = field(default_factory=dict)      # (kind, curve-record id) -> (pa, pc)
    srec_of: dict = field(default_factory=dict)        # (kind, curve-record id) -> emitted curve id
    origin_external: bool = False                   # an external Point1@Origin declaration is present
    diameter_names: set = field(default_factory=set)  # dimension names shown with MOD-DIAM
    params: list = field(default_factory=list)        # model parameters its dimensions drive
    offsets: list = field(default_factory=list)       # offset loops: {loop, sources, param, value} (SolidCraft ids)
    used: bool = False                                # a later feature has taken its plane reference
    choice: int = 0                                   # which candidate plane the design uses

    def add_plane(self, plane, how: str, first: bool = False) -> None:
        if isinstance(plane, list):   # candidates (a face whose axes aren't stored)
            for one in (reversed(plane) if first else plane):
                self.add_plane(one, how, first)
            return
        same = lambda p: all(abs(a - c) < 1e-9 for u, v in zip(p[0], plane[0]) for a, c in zip(u, v)) and \
            all(abs(a - c) < 1e-9 for a, c in zip(p[1], plane[1]))
        if any(same(p) for p in self.planes):
            return
        item = (plane[0], plane[1], how)
        self.planes.insert(0, item) if first else self.planes.append(item)

    @property
    def plane(self):
        return (self.planes[self.choice][0], self.planes[self.choice][1]) if self.planes else None

    @property
    def plane_how(self) -> str:
        return self.planes[self.choice][2] if self.planes else "no plane reference found"


@dataclass
class Feature:
    kind: str           # sketch / boss / cut / import (a body imported into SolidWorks) / tbd
    name: str
    offset: int
    cls: str
    sketch: Sketch | None = None
    depth_mm: float | None = None
    profile: str | None = None   # name of the sketch an extrude uses
    selected_loops: list | None = None  # contours this feature uses, confirmed by its saved faces
    reason: str = ""
    frame: tuple | None = None   # a plane feature's placement
    through_all: bool = False    # an extrude with no distance in the file
    mid_plane: bool = False      # end type 6: the depth is the total distance about the sketch plane
    end_type: int | None = None  # moEndSpec_c type, when read
    angle_deg: float = 360.0     # a revolve's angle
    fid: int = 0                 # SolidWorks' id of the feature (what face references name)
    radius_mm: float | None = None   # a fillet's radius, a chamfer's distance
    chamfer_deg: float | None = None  # a chamfer's angle (None: its second distance is chamfer_mm2)
    chamfer_mm2: float | None = None
    hole: dict = field(default_factory=dict)  # a hole's sizes (mm, degrees) by SolidCraft's names
    points3d: list = field(default_factory=list)  # a hole's placement points (metres) where they aren't on one plane
    hole_axes: list = field(default_factory=list)  # for each placement point, its hole's axis in the solid, oriented into the material
    alt_kind: str | None = None  # an extrude whose name says the other kind (boss / cut): tried too
    from_face: bool = False      # an extrude of a sketch with no curves of its own: a face of the body's outline
    mirror_face: tuple | None = None  # a mirror's face: (side|end, feature id, entity|0/1)
    mirror_planes: list = field(default_factory=list)  # planes its record names: frames
    thread: dict = field(default_factory=dict)  # a thread's diameter, pitch, length (mm)
    pattern: dict = field(default_factory=dict)  # a pattern's kind, counts, spacings (mm) or angle (deg)
    rib: dict = field(default_factory=dict)  # a rib's mid plane (origin, x, y; mm) and free-edge chain (2D points, mm)
    thin_mm: float | None = None  # a thin extrude's wall thickness
    dome_mm: float | None = None  # a dome's height
    path: str | None = None       # a sweep's path sketch (its profile sketch is `profile`)
    scale: tuple | None = None    # a scale's factors (x, y, z)
    translate: tuple | None = None  # a body move's translation (mm)
    rotation: tuple | None = None   # a body move's rotation rows (9 values)
    import_body: bytes | None = field(default=None, repr=False, compare=False)  # an import's body as imported
    import_step: str | None = field(default=None, repr=False, compare=False)    # … as STEP (made when written)
    sheets: list = field(default_factory=list, repr=False, compare=False)  # a surface cut's: (sheet STEP, a point on it mm) per patch
    edges: list = field(default_factory=list)  # a fillet's edges: (face, face), face = (side|end, feature id, entity|0/1)
    edge_ends: list = field(default_factory=list)  # for each edge, the two faces at its ends (they border its faces)
    edge_lines: list = field(default_factory=list)  # for each edge, the line its two flat faces meet on (mm), from the face tags
    round_axes: list = field(default_factory=list)  # a fillet's (chamfer's) own faces in the part's solid, where all are cylinders (cones): [point, axis, radius], mm
    draft_deg: float | None = None   # a draft's angle
    move_mm: float | None = None     # a move face's offset distance
    final_planes: list = field(default_factory=list, repr=False)  # a draft's / move face's: the part's own flat faces, [(normal, point mm)]


# --- the stream ------------------------------------------------------------------------------
def _data_start(b: bytes, r: archive.Record) -> int:
    return r.offset + (6 + struct.unpack_from("<H", b, r.offset + 4)[0] if r.new_class else 2)


def _name(b: bytes, r: archive.Record) -> str | None:
    """The name of a feature record: its node tag, then `FF FE FF`, u8 length, UTF-16."""
    s = _data_start(b, r)
    # (the node tag's high byte is 0x81 and up where class numbers run past 255)
    if s + 5 >= len(b) or not b[s + 1] & 0x80 or b[s + 2:s + 5] != b"\xff\xfe\xff":
        return None
    n = b[s + 5]
    return b[s + 6:s + 6 + 2 * n].decode("utf-16le", "replace") if n else None


def _triads(b: bytes, start: int, end: int):
    """Offsets of 9 doubles forming 3 orthonormal axes (a rotation)."""
    for i in range(start, min(end, len(b) - 96)):
        v = struct.unpack_from("<9d", b, i)
        if not all(abs(x) <= 1.0000001 for x in v):
            continue
        r = (v[0:3], v[3:6], v[6:9])
        if all(abs(sum(c * c for c in a) - 1) < 1e-9 for a in r) and all(
                abs(sum(p * q for p, q in zip(r[a], r[c]))) < 1e-9 for a, c in ((0, 1), (0, 2), (1, 2))):
            yield i


# --- the tree ---------------------------------------------------------------------------------
def read(sw) -> list[Feature] | None:
    """The part's features in order, or None when the stream can't be numbered yet (files saved
    before 2015 carry on the numbering from another section; not settled)."""
    b = sw.streams.get(STREAM)
    if not b:
        return None
    start = archive.start_number(b)
    old_file = start is None
    outside = None
    if start is None:
        # files saved before 2015 carry on Contents/Config-0's numbering
        main = sw.streams.get(STREAM.replace("-ResolvedFeatures", ""))
        if main:
            outside = set(archive.class_numbers(archive.records(main, 0)).values())
        start = archive.old_start_number(b, outside)
        if start is None:
            return None
    recs = archive.records(b, start, outside, resync=True)
    # each sketch's current dimension names and shown values, from KeyWords (stale records aren't listed)
    kw = sw.xml("swXmlContents/KeyWords") or ""
    kw_shown = _kw_sketch_dimensions(kw)
    kw_feature_types = {name: kind for _element, name, kind in _kw_features(kw) if kind}
    kw_dims = {name: {nm for nm, _text in dims} for name, dims in kw_shown.items()}
    kw_sketches = {html.unescape(m.group(1)) for m in re.finditer(r'<Sketch id="\d+" Name="([^"]*)"', kw)}
    tags = _class_tags(recs)
    by_id, by_off = _plane_frames(b, recs)
    named = []
    origin_seen = False
    for k, r in enumerate(recs):
        if r.cls == "moOriginProfileFeature_c":
            origin_seen = True   # the three standard planes come before it; planes after it are features
        if not is_feature_class(r.cls) or (r.cls == "moRefPlane_c" and not origin_seen):
            continue
        nm = _name(b, r)
        if nm:
            named.append((k, r, nm))
    named = _recover(b, named, kw)
    # handle tags the numbering doesn't give, learned sketch by sketch (seeded from the whole file)
    learned: dict = _handle_tags_file(b, tags, recs)
    local = None         # the local bodies (an import's own), read when an import needs them
    out: list[Feature] = []
    last_sketch = None
    unit: list = [None]  # the unit KeyWords shows lengths in (as mm), once a value has shown it
    fids = {_fid(b, r) for _k, r, _nm in named}
    rec_offsets = [x.offset for x in recs]
    for n, (k, r, nm) in enumerate(named):
        end = named[n + 1][1].offset if n + 1 < len(named) else len(b)
        # a Hole Wizard's 3D placement sketch found by name (KeyWords lists it as a sketch)
        hole_3d = r.cls == SKETCH and k is None and bool(re.match(r"3D", nm)) and bool(out) and out[-1].cls == HOLE
        if k is None and r.cls not in (FILLET, CHAMFER):
            # found by name (KeyWords), not by its record: the records nearby stand in for it
            import bisect
            k = max(0, bisect.bisect_right(rec_offsets, r.offset) - 1)
        if r.cls == SKETCH and not hole_3d:
            sk = Sketch(nm, r.offset, end)
            sk.diameter_names = {name for name, text in kw_shown.get(nm, []) if "MOD-DIAM" in text.upper()}
            _read_sketch(b, tags, sk, r.offset, end, learned, old=old_file)
            if nm in kw_sketches:
                keep = kw_dims.get(nm, set())
                sk.dims = [d for d in sk.dims if d[0] in keep]
            _recover_radius_dimensions(b, tags, sk, kw, kw_shown.get(nm, []))
            pl, how = _sketch_plane(b, recs, k, by_id, by_off)
            if pl:
                sk.add_plane(pl, how)
            else:
                prev = named[n - 1][1].offset if n else 0
                refs = _plane_refs(b, recs, prev, r.offset)
                if refs:
                    pl, how = _plane_from_ref(b, recs, refs[-1], by_id, by_off)
                    if pl:
                        sk.add_plane(pl, "plane reference before it: " + how)
                        # some files write a sketch's plane reference after it, among its own
                        # records (the one before is then another's): tried too
                        pl2, how2 = _plane_inside(b, recs, r.offset, end, by_id, by_off)
                        for one in (pl2 if isinstance(pl2, list) else [pl2] if pl2 else []):
                            sk.add_plane(one, "plane reference after it: " + how2)
            if not sk.planes:
                pl, how = _plane_inside(b, recs, r.offset, end, by_id, by_off)
                for one in (pl if isinstance(pl, list) else [pl] if pl else []):
                    sk.add_plane(one, how)
            f = Feature("sketch", nm, r.offset, r.cls, sketch=sk)
            last_sketch = f
            if not unit[0]:
                unit[0] = _sketch_unit(kw, sk)
        elif r.cls in ("moBossThin_c", "moCutThin_c", "moExtruThin_c"):
            # a thin extrude: KeyWords' D1 its depth, D5 its wall's thickness
            f = Feature("cut" if r.cls == "moCutThin_c" else "boss", nm, r.offset, r.cls,
                        profile=last_sketch.name if last_sketch else None)
            m = re.search(r'<(\w+) [^>]*Name="%s"[^>]*>(.*?)</\1>' % re.escape(html.escape(nm)), kw, re.S)
            dims = dict(re.findall(r'<Dimension Name="(D\d+)">([^<]*)</Dimension>', m.group(2))) if m else {}
            f.depth_mm = _kw_length(dims.get("D1"), b, r.offset, end, unit)
            f.thin_mm = _kw_length(dims.get("D5"), b, r.offset, end, unit)
            if not f.depth_mm or not f.thin_mm:
                f.kind, f.reason = "tbd", "thin extrude's depth or thickness not read"
        elif r.cls in (BOSS, CUT, "moCut_c"):   # moCut_c: KeyWords lists it as <Cut>
            f = Feature("boss" if r.cls == BOSS else "cut", nm, r.offset, r.cls,
                        depth_mm=None, profile=last_sketch.name if last_sketch else None)
            f.end_type = _end_type(b, recs, k, end)
            f.mid_plane = f.end_type == 6
            # where the stream's numbering drifts, a boss can read as a cut: a default name that
            # says the other kind is tried too (names can be changed, so it doesn't decide)
            if f.kind == "cut" and re.match(r"(Boss|Бобышка)", nm):
                f.alt_kind = "boss"
            elif f.kind == "boss" and re.match(r"(Cut|Вырез|Enl)", nm):
                f.alt_kind = "cut"

            dep = _depth(b, recs, k, end)
            if dep is None:
                m = re.search(r'<Extrusion [^>]*Name="%s"[^>/]*>(.*?)</Extrusion>' % re.escape(html.escape(nm)), kw, re.S)
                d1 = re.search(r'<Dimension Name="D1">([^<]*)</Dimension>', m.group(1)) if m else None
                mm = _kw_length(d1.group(1), b, r.offset, end, unit) if d1 else None
                dep = mm / 1000 if mm else None
            if dep is None:
                # no distance in the file: an end condition such as through all or up to a face.
                # Through all is tried; the rebuild check rejects it when it's something else.
                f.through_all = True
            else:
                f.depth_mm = dep * 1000
            if f.end_type == 9:      # through all, both ways
                f.through_all = True
                f.mid_plane = True
                f.depth_mm = None
            # a thin extrude kept under the plain class (older files): KeyWords gives its wall as D5
            m = re.search(r'<Extrusion ([^>]*Name="%s"[^>/]*)>(.*?)</Extrusion>' % re.escape(html.escape(nm)), kw, re.S)
            d5 = re.search(r'<Dimension Name="D5">([^<]*)</Dimension>', m.group(2)) if m else None
            if d5 and ("Thin" in nm or "Thin" in m.group(1)):
                f.thin_mm = _kw_length(d5.group(1), b, r.offset, end, unit)
        elif r.cls in (REVOLVE, REVCUT):
            f = Feature("revolve" if r.cls == REVOLVE else "revcut", nm, r.offset, r.cls,
                        profile=last_sketch.name if last_sketch else None)
            ang = None
            for x in recs[k + 1:]:
                if x.offset >= end:
                    break
                if x.cls == "moAngleParameter_c":
                    ang = _param_value(b, _data_start(b, x))
                    break
            f.angle_deg = math.degrees(ang) if ang and 1e-6 < abs(ang) <= 2 * math.pi + 1e-9 else 360.0
        elif r.cls == CHAMFER or _is_fillet_class(r.cls, kw_feature_types.get(nm)):
            f = Feature("chamfer" if r.cls == CHAMFER else "fillet", nm, r.offset, r.cls)
            rad = None
            for x in (recs[k + 1:] if k is not None else []):
                if x.offset >= end:
                    break
                if x.cls == "moLengthParameter_c":
                    rad = _param_value(b, _data_start(b, x))
                    break
            if rad is None:      # found by name: its radius is its parameter D1
                j = b.find(b"\xff\xfe\xff\x02D\x001\x00", r.offset, end)
                rad = _param_value(b, j) if j >= 0 else None
            groups = _edge_refs(b, recs, k, end, fids, _fid(b, r), r.offset)
            f.edges = [g[:2] for g in groups]
            f.edge_ends = [g[2:] for g in groups]
            if f.kind == "chamfer":
                # a chamfer: D1 its distance; D2 its angle (an angle parameter, radians) or a
                # second distance
                j = b.find(b"\xff\xfe\xff\x02D\x001\x00", r.offset, end)
                rad = _param_value(b, j) if j >= 0 else None
                j2 = b.find(b"\xff\xfe\xff\x02D\x002\x00", r.offset, end)
                d2 = _param_value(b, j2) if j2 >= 0 else None
                owner = [x for x in recs if x.offset <= j2][-1:] if j2 >= 0 and recs else []
                if d2 is not None and ((owner and owner[0].cls == "moAngleParameter_c") or 0.1 < d2 < math.pi):
                    f.chamfer_deg = round(math.degrees(d2), 6)
                elif d2 is not None and 1e-7 < d2 < 10:
                    f.chamfer_mm2 = d2 * 1000
                else:
                    f.chamfer_deg = 45.0
            if rad and 1e-7 < rad < 10 and f.edges:
                f.radius_mm = rad * 1000
            else:
                f.kind, f.reason = "tbd", f"{f.kind}'s size or edges not read"
        elif r.cls == HOLE:
            # its placement sketch and profile sketch follow it; its sizes are named parameters
            # after them ("Hole Dia.", "C'Sink Angle" …)
            f = Feature("hole", nm, r.offset, r.cls)
            stop = next((x[1].offset for x in named[n + 1:] if x[1].cls not in (SKETCH, "mo3DProfileFeature_c")), len(b))
            f.hole = _hole_params(b, r.offset, stop)
            if "diameter" not in f.hole and _hole_from_name(nm):
                f.hole["diameter"] = _hole_from_name(nm)
            if "diameter" not in f.hole:
                f.kind, f.reason = "tbd", "hole's size not read"
        elif r.cls == "moShell_c":
            # a shell: KeyWords' D1 its thickness; the face it opens named like a mirror's
            f = Feature("shell", nm, r.offset, r.cls)
            m = re.search(r'<Feature [^>]*Name="%s"[^>]*>(.*?)</Feature>' % re.escape(html.escape(nm)), kw, re.S)
            d1 = re.search(r'<Dimension Name="D1">([^<]*)</Dimension>', m.group(1)) if m else None
            f.thin_mm = _kw_length(d1.group(1), b, r.offset, end, unit) if d1 else None
            for mm in _FACE_REF.finditer(b, r.offset, min(end, r.offset + 2000)):
                fd = struct.unpack("<I", mm.group(3))[0]
                if fd in fids and fd != _fid(b, r):
                    v, nxt = struct.unpack("<I", mm.group(4))[0], struct.unpack("<I", mm.group(5))[0]
                    f.mirror_face = ("end" if v in (0, 1) and (nxt < 16 or nxt == 100000) else "side", fd, v)
                    break
            if not f.thin_mm:
                f.kind, f.reason = "tbd", "shell's thickness not read"
        elif r.cls in ("moDraft_c", "moMoveFace_c"):
            # a draft: KeyWords' D1 its angle; a move face (offset): D1 its distance. Which faces,
            # and a draft's neutral plane and pull, are found from the part's own solid (verify)
            draft = r.cls == "moDraft_c"
            f = Feature("draft" if draft else "moveface", nm, r.offset, r.cls)
            m = re.search(r'<Feature [^>]*Name="%s"[^>]*>(.*?)</Feature>' % re.escape(html.escape(nm)), kw, re.S)
            dims = dict(re.findall(r'<Dimension Name="(D\d+)">([^<]*)</Dimension>', m.group(1))) if m else {}
            if draft:
                f.draft_deg = _kw_angle(dims.get("D1"), b, r.offset, end)
            elif len(dims) == 1:   # an offset; a translate or rotate names more
                f.move_mm = _kw_length(dims.get("D1"), b, r.offset, end, unit)
            if not (f.draft_deg if draft else f.move_mm):
                f.kind, f.reason = "tbd", ("draft's angle" if draft else "move face's distance") + " not read"
        elif r.cls in ("moCosmeticThread_c", "moRefAxis_c", "moRefPoint_c", "moSensor_c", "moHelix_c", "moRefCurve_c",
                       "moSketchBitmap_c", "moExtObject_c", "moDatumTarget_c", "moCoordSys_c", "moFR_c"):
            # no solid: a cosmetic thread is an annotation, an axis, plane or point reference
            # geometry, an equations folder. Kept in the tree (TBD), not written, and doesn't
            # stop the part rebuilding
            f = Feature("absorbed", nm, r.offset, r.cls,
                        reason=f"{r.cls}: reference geometry or annotation, no solid; not converted yet")
        elif r.cls == "moCombineBodies_c":
            # the converter joins each boss into the body as it goes, so a combine that adds the
            # bodies is already done; KeyWords doesn't say which kind it is, and the rebuild's
            # comparison with the part's own solid is what shows a subtracting one
            f = Feature("absorbed", nm, r.offset, r.cls,
                        reason="combine of bodies: the converter joins bodies as it goes")
        elif r.cls in ("moSweep_c", "moSweepCut_c"):
            # a sweep: a profile and a path, the two sketches before it (the profile the one with
            # a closed loop; the search tries them the other way round too)
            f = Feature("sweep" if r.cls == "moSweep_c" else "sweepcut", nm, r.offset, r.cls)
            two = [x for x in out if x.kind == "sketch"][-2:]
            if len(two) == 2:
                a, c = two
                closed = lambda x: bool(profile_loops(x.sketch))  # noqa: E731
                prof, path = (a, c) if closed(a) and not closed(c) else (c, a)
                f.profile, f.path = prof.name, path.name
                prof.sketch.used = path.sketch.used = True
            else:
                f.kind, f.reason = "tbd", "sweep's profile and path not found"
        elif r.cls == "moScale_c":
            # a scale: its factors are the first three doubles in its record that are all sizes
            # (KeyWords lists no dimension for it); what it scales about is chosen in the rebuild
            f = Feature("scale", nm, r.offset, r.cls)
            f.scale = _scale_factors(b, r.offset, end)
            if not f.scale:
                f.kind, f.reason = "tbd", "scale's factors not read"
        elif r.cls == "moMoveCopyBody_c":
            # a body moved: its record keeps a rotation (9 doubles, rows), 8 bytes, then the
            # translation (3 doubles, m). NIST FTC 10: identity, then (0.0625, 0, 0): its first
            # boss, built at x -132.5..7.5 mm, lies at -70.9..70.9 in the saved solid
            f = Feature("move", nm, r.offset, r.cls)
            mv = _body_move(b, r.offset, end)
            if mv is None:
                f.kind, f.reason = "tbd", "body move's transform not read"
            else:
                f.rotation, f.translate = mv[0], tuple(x * 1000 for x in mv[1])
        elif r.cls == "moRib_c":
            # its wall is read from its own faces in the part's solid, after the tree (_ribs)
            f = Feature("rib", nm, r.offset, r.cls)
        elif r.cls == "moDome_c":
            # a dome: its height is KeyWords' D1 for it; the face it sits on is chosen in the rebuild
            f = Feature("dome", nm, r.offset, r.cls)
            m = re.search(r'<Feature [^>]*Name="%s"[^>]*>(.*?)</Feature>' % re.escape(html.escape(nm)), kw, re.S)
            d1 = re.search(r'<Dimension Name="D1">([^<]*)</Dimension>', m.group(1)) if m else None
            mm = _kw_length(d1.group(1), b, r.offset, end, unit) if d1 else None
            if mm:
                f.dome_mm = mm
            else:
                f.kind, f.reason = "tbd", "dome's height not read"
        elif r.cls in PATTERNS:
            # its counts and spacings are KeyWords' dimensions for it: a number alone is a count,
            # a length a spacing, an angle (circular) the angle; in the order D1 count, D3
            # spacing / angle, D2 the second count, D4 the second spacing
            f = Feature("pattern", nm, r.offset, r.cls)
            m = re.search(r'<Feature [^>]*Name="%s"[^>]*>(.*?)</Feature>' % re.escape(html.escape(nm)), kw, re.S)
            dims = dict(re.findall(r'<Dimension Name="(D\d+|FIX_\d+)">([^<]*)</Dimension>', m.group(1))) if m else {}
            kind = PATTERNS[r.cls]
            if kind == "linear":
                dims = {**_fixed_pattern_dims(dims), **dims}
            val = lambda k: (lambda x: float(x.group()) if x else None)(re.search(r"-?\d+(?:\.\d+)?", html.unescape(dims.get(k, ""))))  # noqa: E731
            angle = next((val(k) for k, v in dims.items() if "°" in html.unescape(v)), None)
            f.pattern = {"kind": kind, "count1": val("D1")}
            if kind == "circular":
                f.pattern["angle"] = angle
            else:
                f.pattern.update(spacing1=_kw_length(dims.get("D3"), b, r.offset, end, unit), count2=val("D2"),
                                 spacing2=_kw_length(dims.get("D4"), b, r.offset, end, unit))
            if kind == "curve":
                f.path = _straight_pattern_path(b, r.offset, end, out)
                f.pattern["kind"] = "linear"
            if kind == "curve" and (not f.pattern["count1"] or not f.pattern["spacing1"] or not f.path):
                f.kind, f.reason = "tbd", "curve pattern's straight path, count or spacing not read"
            elif not f.pattern["count1"] or (kind == "circular" and not angle) or (kind == "linear" and not f.pattern["spacing1"]):
                f.kind, f.reason = "tbd", "pattern's counts not read"
        elif r.cls == THREAD:
            # a modelled thread: its sizes are KeyWords' dimensions for it (`<MOD-DIAM>4` the
            # diameter; of the other lengths the smaller is the pitch, the larger the length)
            f = Feature("thread", nm, r.offset, r.cls)
            m = re.search(r'<Feature [^>]*Name="%s"[^>]*>(.*?)</Feature>' % re.escape(html.escape(nm)), kw, re.S)
            dims = re.findall(r'<Dimension Name="D\d+">([^<]*)</Dimension>', m.group(1)) if m else []
            lengths = []
            for v in dims:
                v = html.unescape(v)
                num = re.search(r"-?\d+(?:\.\d+)?", v)
                if not num or "°" in v:
                    continue
                if "MOD-DIAM" in v:
                    f.thread["diameter"] = _kw_length(v.replace("<MOD-DIAM>", ""), b, r.offset, end, unit)
                else:
                    lengths.append(_kw_length(v, b, r.offset, end, unit))
            if len(lengths) >= 2 and "diameter" in f.thread:
                f.thread["pitch"], f.thread["length"] = min(lengths), max(lengths)
            elif len(lengths) == 1 and "diameter" in f.thread:
                f.thread["pitch"] = lengths[0]       # no length: the thread runs the face's length
            else:
                f.kind, f.reason = "tbd", "thread's sizes not read"
        elif r.cls in MIRRORS:
            # the face or plane it mirrors about: the first face reference in its record (a
            # face named by the sketch entity or end face that made it), and any plane reference
            f = Feature("mirror", nm, r.offset, r.cls)
            for m in _FACE_REF.finditer(b, r.offset, min(end, r.offset + 2000)):
                fd = struct.unpack("<I", m.group(3))[0]
                if fd in fids and fd != _fid(b, r):
                    v, nxt = struct.unpack("<I", m.group(4))[0], struct.unpack("<I", m.group(5))[0]
                    f.mirror_face = ("end" if v in (0, 1) and (nxt < 16 or nxt == 100000) else "side", fd, v)
                    break
            for ref in _plane_refs(b, recs, r.offset, end):
                pl, _how = _plane_from_ref(b, recs, ref, by_id, by_off)
                for one in (pl if isinstance(pl, list) else [pl] if pl else []):
                    f.mirror_planes.append(one)
        elif r.cls == "moSplit_c":
            # a split: its tool a plane (a plane reference in its record: a plane feature or a
            # standard plane), else the sketch before it (a line of it, along its normal). Which
            # of the pieces it keeps is chosen in the rebuild (moPerBodyChooserData_c not decoded)
            f = Feature("split", nm, r.offset, r.cls)
            for ref in _plane_refs(b, recs, r.offset, end):
                pl, _how = _plane_from_ref(b, recs, ref, by_id, by_off)
                for one in (pl if isinstance(pl, list) else [pl] if pl else []):
                    f.mirror_planes.append(one)
            if not f.mirror_planes and last_sketch and not last_sketch.sketch.used and last_sketch.sketch.lines:
                f.profile = last_sketch.name
            elif not f.mirror_planes:
                f.kind, f.reason = "tbd", "split's tool (plane or sketch) not read"
        elif r.cls == "moSurfCut_c":
            # a cut with a surface: the surface survives in the saved solid as the cut's own
            # faces (tagged kind 53 with this feature's id) — imported as a sheet and used as
            # the split's tool in the design. The boundary surface it came from is absorbed
            # (its geometry is the sheet); the rebuild chooses which piece is kept.
            f = Feature("surfcut", nm, r.offset, r.cls)
            f.fid = _fid(b, r)
            imp_nm = next((x.name for x in reversed(out) if x.cls == "moNetBlend_c"), None) or nm + " surface"
            f.sheets = _cut_sheet(sw, f.fid, imp_nm)
            if not f.sheets:
                f.kind, f.reason = "tbd", "the cutting surface's faces not found in the solid"
        elif r.cls == "moDeleteBody_c":
            # a body delete: which body is chosen in the rebuild (its data record's id isn't
            # resolved to a body yet)
            f = Feature("deletebody", nm, r.offset, r.cls)
        elif r.cls in IMPORTED:
            # SolidWorks has no history for it either: it converts as SolidCraft's import of the
            # body, as it was imported (kept under the feature's name among the local bodies)
            f = Feature("import", nm, r.offset, r.cls)
            if local is None:
                from . import geometry
                local = geometry.local_bodies(sw)
            f.import_body = local.get(nm)
        elif r.cls == "moRefPlane_c":
            # a plane the user added: written at the place it ends up (its definition, offset or
            # angle from other geometry, is not decoded yet)
            f = Feature("plane", nm, r.offset, r.cls)
            f.frame = by_off.get(r.offset)
            if f.frame is None:
                f.kind, f.reason = "tbd", "plane's placement not read"
        elif (r.cls == "mo3DProfileFeature_c" and out and out[-1].cls == HOLE) or hole_3d:
            # a Hole Wizard hole's 3D placement sketch (holes on a face that isn't a sketch
            # plane): its points become a sketch of points on a plane through them
            pts = _points_3d(b, r.offset, end)
            sk = _placement_from_3d(nm, r.offset, pts) if pts else None
            if sk is None:
                f = Feature("tbd", nm, r.offset, r.cls, reason="3D sketch: its points not read, or not on one plane")
                f.points3d = pts or []
            else:
                sk.end = end
                f = Feature("sketch", nm, r.offset, r.cls, sketch=sk)
        else:
            f = Feature("tbd", nm, r.offset, r.cls, reason=f"{r.cls} not converted yet")
        if r.cls != SKETCH and last_sketch and not last_sketch.sketch.used:
            # every feature is preceded by the plane of the sketch it uses (in files before 2015
            # this is the sketch's real plane; the one before the sketch says Front regardless)
            last_sketch.sketch.used = True
            prev = named[n - 1][1].offset if n else 0
            refs = _plane_refs(b, recs, prev, r.offset)
            if refs:
                pl, how = _plane_from_ref(b, recs, refs[-1], by_id, by_off)
                if pl:
                    last_sketch.sketch.add_plane(pl, "plane of the feature using it: " + how,
                                                 first=old_file)
        f.fid = _fid(b, r)
        out.append(f)
    _correct_repeated_sketches(sw, out)
    _shared_sketches(out)
    # the first sketch with no plane reference at all: the three standard planes, for the
    # rebuild check to choose between (a part's first sketch is nearly always on one)
    first = next((f for f in out if f.kind == "sketch"), None)
    if first and not first.sketch.planes and (first.sketch.lines or first.sketch.arcs or first.sketch.circles):
        for fr in STANDARD_PLANES:
            first.sketch.add_plane((fr, (0.0, 0.0, 0.0)), "no plane reference: a standard plane tried")
    out = _absorb_surface_inputs(out)
    out = _place_holes(out)
    _edge_lines(sw, out)
    _hole_planes(sw, out)
    _hole_point_axes(sw, out)
    _final_planes(sw, out)
    _ribs(sw, out)
    return out


def _final_planes(sw, feats) -> None:
    """A draft's or move face's faces are found by where they end up: the part's own flat faces."""
    want = [f for f in feats if f.kind in ("draft", "moveface")]
    if not want:
        return
    planes = [(tuple(fl["normal"]), tuple(c * 1000 for c in fl["pvec"]))
              for v in _tagged_faces(sw).values() for nm, fl in v if nm == "PLANE"]
    for f in want:
        f.final_planes = planes
        if not planes:
            f.kind, f.reason = "tbd", f"{f.kind}'s faces: the part's own solid not read"


def _plane_line(p1, n1, p2, n2):
    """The line two planes meet on, as (a point, a unit direction), mm; None where they're parallel."""
    d = (n1[1] * n2[2] - n1[2] * n2[1], n1[2] * n2[0] - n1[0] * n2[2], n1[0] * n2[1] - n1[1] * n2[0])
    dd = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
    if dd < 1e-12:
        return None
    h1 = (n1[0] * p1[0] + n1[1] * p1[1] + n1[2] * p1[2]) * 1000
    h2 = (n2[0] * p2[0] + n2[1] * p2[1] + n2[2] * p2[2]) * 1000
    a = (n2[1] * d[2] - n2[2] * d[1], n2[2] * d[0] - n2[0] * d[2], n2[0] * d[1] - n2[1] * d[0])
    b = (d[1] * n1[2] - d[2] * n1[1], d[2] * n1[0] - d[0] * n1[2], d[0] * n1[1] - d[1] * n1[0])
    pt = [(h1 * a[k] + h2 * b[k]) / dd for k in range(3)]
    ln = math.sqrt(dd)
    return [pt, [d[k] / ln for k in range(3)]]


def _edge_lines(sw, feats) -> None:
    """For each fillet and chamfer edge between two flat faces, the line those faces meet on (the
    sharp edge it rounds), found through the faces' tags in the part's own solid: the edge is then
    found by place, whatever the sketch's curve numbering."""
    rounds = [f for f in feats if f.kind in ("fillet", "chamfer") and f.edges]
    if not rounds:
        return
    tagged = _tagged_faces(sw)
    if not tagged:
        return
    planes = {k: [(tuple(fl["pvec"]), tuple(fl["normal"])) for nm, fl in v if nm == "PLANE"] for k, v in tagged.items()}
    planes = {k: v for k, v in planes.items() if v}
    for f in rounds:
        # a fillet's own faces (kind 72): each a cylinder whose axis runs along the edge it rounds
        own = [s for (kind, fid, _l), v in sorted(tagged.items(), key=lambda kv: kv[0]) if kind == 72 and fid == f.fid for s in v]
        # likewise a chamfer of round edges (a hole's rim, FTC 09): its own faces cones, each on
        # the edge's axis, its point at the edge's radius
        if own and ((f.kind == "fillet" and all(nm == "CYLINDER" for nm, _fl in own)) or
                    (f.kind == "chamfer" and all(nm == "CONE" for nm, _fl in own))):
            f.round_axes = [[[c * 1000 for c in fl["pvec"]], list(fl["axis"]), fl["radius"] * 1000] for _nm, fl in own]
    # kind 40 an end; a side is 74 on a boss, 83 on a cut (as read on our own samples)
    kinds = {"end": (40,), "side": (74, 83)}

    def plane_of(ref):
        for k in kinds.get(ref[0], ()):
            got = planes.get((k, ref[1], ref[2]))
            if got:
                return got
        return None
    for f in rounds:
        lines = []
        for a, b in f.edges:
            pa, pb = plane_of(a), plane_of(b)
            lines.append(_plane_line(pa[0][0], pa[0][1], pb[0][0], pb[0][1]) if pa and pb else None)
        f.edge_lines = lines


def _body_move(b: bytes, s: int, e: int):
    """A body move's (rotation rows, translation m): the first rotation in its records, then 8
    bytes, then three doubles."""
    for i in _triads(b, s, e):
        if i + 72 + 8 + 24 > len(b):
            return None
        v = struct.unpack_from("<9d", b, i)
        t = struct.unpack_from("<3d", b, i + 80)
        if all(abs(x) < 100 for x in t):
            return (v[0:3], v[3:6], v[6:9]), t
        return None
    return None


def _scale_factors(b: bytes, s: int, e: int) -> tuple | None:
    """A scale's x, y and z factors: the first three doubles in a row, each a size (between a
    thousandth and a thousand), after its name (a casting pattern's shrinkage scale: 1.06 three
    times)."""
    i = b.find(b"\xff\xfe\xff", s, s + 40)
    start = i + 4 + 2 * b[i + 3] if i >= 0 else s
    for k in range(start, min(e, len(b)) - 24):
        v = struct.unpack_from("<3d", b, k)
        if all(1e-3 < x < 1e3 for x in v):
            return v
    return None


# ISO metric sizes (public standards): the coarse pitch (ISO 261), and the clearance hole of
# ISO 273's medium series, the Hole Wizard's "normal" fit
_ISO_PITCH = {1.6: 0.35, 2.0: 0.4, 2.5: 0.45, 3.0: 0.5, 3.5: 0.6, 4.0: 0.7, 5.0: 0.8, 6.0: 1.0, 8.0: 1.25,
              10.0: 1.5, 12.0: 1.75, 14.0: 2.0, 16.0: 2.0, 20.0: 2.5, 24.0: 3.0}
_ISO_CLEARANCE = {1.6: 1.8, 2.0: 2.4, 2.5: 2.9, 3.0: 3.4, 3.5: 3.9, 4.0: 4.5, 5.0: 5.5, 6.0: 6.6, 8.0: 9.0,
                  10.0: 11.0, 12.0: 13.5, 14.0: 15.5, 16.0: 17.5, 20.0: 22.0, 24.0: 26.0}


def _point_records_3d(b: bytes, s: int, e: int) -> list:
    """A 3D sketch's points (metres) from their own records: the double 1.0 (in files saved from
    2018 then 8 zero bytes), a 2-byte tag, x y z, then the entity's kind, 01 for the first
    point and 08 for each further point (02 and 0D are a line's ends, 00 other entities). In the
    order written, each once."""
    out = []
    one = bytes(6) + bytes([0xF0, 0x3F])
    i = b.find(one, s, e)
    while 0 <= i < e:
        for k in (i + 10, i + 18):
            if k + 27 > len(b) or b[k + 24] not in (1, 8) or b[k + 25] != 0:
                continue
            if k == i + 18 and b[i + 8:i + 16] != bytes(8):
                continue
            p = struct.unpack_from("<3d", b, k)
            if all(math.isfinite(c) and abs(c) < 10 for c in p) and any(abs(c) > 1e-9 for c in p):
                if all(math.dist(p, q) > 1e-9 for q in out):
                    out.append(p)
                break
        i = b.find(one, i + 1, e)
    return out


def _points_3d(b: bytes, s: int, e: int) -> list:
    """A 3D sketch's points (metres): from their records where those are found; else the
    coordinate triples its records write at least twice, in the order first written (each point
    is written twice; stray bytes don't repeat)."""
    recs = _point_records_3d(b, s, e)
    if recs:
        return recs
    count, order = {}, []
    for j in range(s, max(s, e - 24)):
        x, y, z = struct.unpack_from("<3d", b, j)
        if not all(math.isfinite(c) and abs(c) < 10 for c in (x, y, z)) or not any(abs(c) > 1e-7 for c in (x, y, z)) \
                or any(c != 0 and abs(c) < 1e-7 for c in (x, y, z)) or abs(math.sqrt(x * x + y * y + z * z) - 1) < 1e-9:
            continue   # (a unit vector is a direction the records keep, not a point)
        k = b[j:j + 24]
        count[k] = count.get(k, 0) + 1
        if count[k] == 2 and all(math.dist((x, y, z), q) > 1e-9 for q in order):
            order.append((x, y, z))
    return order


_AXES = (((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)), ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)))


def _placement_from_3d(name: str, offset: int, pts: list) -> "Sketch | None":
    """A hole's 3D placement sketch as a sketch of points on a plane through them, all frames
    with the same origin (the first point): their own plane where they span one; where they lie
    in a line, the planes holding it square to each world axis (the line their x); one point, the
    three world planes. None where they aren't on one plane."""
    sub = lambda a, c: tuple(p - q for p, q in zip(a, c))  # noqa: E731
    dot = lambda a, c: sum(p * q for p, q in zip(a, c))  # noqa: E731
    cross = lambda a, c: (a[1] * c[2] - a[2] * c[1], a[2] * c[0] - a[0] * c[2], a[0] * c[1] - a[1] * c[0])  # noqa: E731
    unit = lambda a: tuple(c / math.sqrt(dot(a, a)) for c in a)  # noqa: E731
    o = pts[0]
    far = max(pts, key=lambda p: dot(sub(p, o), sub(p, o)))
    frames = []
    if dot(sub(far, o), sub(far, o)) > 1e-18:
        x = unit(sub(far, o))
        best = max(pts, key=lambda p: dot(cross(x, sub(p, o)), cross(x, sub(p, o))))
        c = cross(x, sub(best, o))
        if dot(c, c) > 1e-18:
            n = unit(c)
            if any(abs(dot(sub(p, o), n)) > 1e-7 for p in pts):
                return None
            frames.append((x, cross(n, x), n))
        else:
            for a, _xa in _AXES:
                if abs(dot(a, x)) < 0.999:
                    n = unit(tuple(a[i] - dot(a, x) * x[i] for i in range(3)))
                    frames.append((x, cross(n, x), n))
    else:
        frames = [(xa, cross(a, xa), a) for a, xa in _AXES]
    sk = Sketch(name, offset)
    x0, y0, _n0 = frames[0]
    for k, p in enumerate(pts, 1):
        sk.points[k] = (dot(sub(p, o), x0), dot(sub(p, o), y0))
    for fr in frames:
        sk.add_plane((fr, o), "a 3D sketch's points, on a plane through them")
    return sk


def _hole_from_name(name: str) -> float | None:
    """A hole's diameter (mm) from the size in the name the Hole Wizard gives it, where the
    record names none: `M3 Clearance Hole1` (ISO 273 normal fit), `M3 Tapped Hole1` and
    `Tap Drill for M3 Tap1` (the tap drill: the major diameter less the coarse pitch, or the pitch
    the name gives, `M3x0.5`). The rebuild check says whether it's right (a name can be changed)."""
    m = re.match(r"M(\d+(?:\.\d+)?)(?:x(\d+(?:\.\d+)?))?\s+Clearance Hole", name)
    if m:
        return _ISO_CLEARANCE.get(float(m.group(1)))
    m = re.match(r"(?:Tap Drill for )?M(\d+(?:\.\d+)?)(?:x(\d+(?:\.\d+)?))?\s+(?:Tapped Hole|Tap)", name)
    if m:
        d = float(m.group(1))
        p = float(m.group(2)) if m.group(2) else _ISO_PITCH.get(d)
        return round(d - p, 9) if p else None
    return None


def _hole_params(b: bytes, s: int, e: int) -> dict:
    """A Hole Wizard hole's sizes: its named parameters (`FF FE FF` length, UTF-16 name, then
    the parameter's value as for D1), lengths in mm, angles in degrees."""
    out = {}
    for m in re.finditer(rb"\xff\xfe\xff([\x04-\x30])", b[s:e]):
        j = s + m.start()
        name = b[j + 4:j + 4 + 2 * m.group(1)[0]].decode("utf-16le", "replace")
        key = _HOLE_PARAMS.get(name)
        if not key or key in out:
            continue
        v = _param_value(b, j)
        if v is None or not 0 < v < 10:
            continue
        out[key] = round(math.degrees(v), 6) if key.endswith("angle") else round(v * 1000, 9)
    # a tapped hole with no drill diameter: its "Thread Major Dia." is the hole as drilled (2.5 for
    # an M3x0.5); the rebuild check says whether it's right
    major = out.pop("thread_major", None)
    if "diameter" not in out and major is not None:
        out["diameter"] = major
    return out


def _place_holes(feats: list) -> list:
    """A hole's placement sketch (its points) comes after it in the file; SolidCraft's hole
    drills at a sketch's points, so the sketch goes first. The sketch after that is the
    hole's profile, which SolidCraft's hole makes itself: kept in the tree, not written."""
    out = list(feats)
    for f in [x for x in out if x.kind == "hole"]:
        i = out.index(f)
        after = out[i + 1:i + 3]
        if not after or after[0].kind != "sketch" or not after[0].sketch.points:
            if after and after[0].kind == "tbd" and after[0].points3d:
                # holes on a face that isn't a plane (a cylinder's side): the placement sketch's
                # points stay 3D; the solid's own cylinders give each its axis (_hole_point_axes)
                f.points3d = after[0].points3d
                after[0].kind, after[0].reason = "absorbed", ""
                continue
            f.kind, f.reason = "tbd", "hole's placement sketch not found"
            continue
        place = after[0]
        out.remove(place)
        out.insert(i, place)
        f.profile = place.name
        if len(after) > 1 and after[1].kind == "sketch":
            after[1].kind, after[1].reason = "absorbed", ""
    # a frame read as a rotation from a plane reference: its transpose too, as a later candidate
    # (spring_base_tab: the Right plane comes out mirrored as read and right as transposed;
    # symmetric sketches can't tell them apart, so the rebuild check chooses)
    for f in out:
        if f.kind != "sketch":
            continue
        for (x, y, n), t, how in list(f.sketch.planes):
            if "rotation" in how:
                rows = (tuple(x), tuple(y), tuple(n))
                tr = tuple(tuple(rows[j][i] for j in range(3)) for i in range(3))
                f.sketch.add_plane(((tr[0], tr[1], tr[2]), t), how + " (transposed)")
    # a sketch a second feature uses: SolidWorks records an empty copy, `Sketch3<3>`, for it; the
    # feature uses the sketch itself (Flywheel: a boss and a cut from one sketch)
    names = {f.name: f for f in out if f.kind == "sketch"}
    for f in out:
        m = re.fullmatch(r"(.+)<\d+>", f.name)
        if f.kind == "sketch" and m and m.group(1) in names and not f.sketch.points:
            for g in out:
                if g.profile == f.name:
                    g.profile = m.group(1)
            f.kind, f.reason = "absorbed", f"the same sketch as {m.group(1)}, for a second feature"
    # an extrude or revolve whose sketch wasn't found (none before it, or not a sketch read) can't
    # be built
    sketches = {f.name for f in out if f.kind == "sketch"}
    for f in out:
        if f.kind in ("boss", "cut", "revolve", "revcut") and f.profile not in sketches:
            f.kind, f.reason = "tbd", "the sketch it uses wasn't found"
    # one whose sketch has no curves read has nothing to build from (SolidWorks can't extrude an
    # empty sketch, so its curves were missed): the feature is TBD, the sketch stays in the tree as
    # read, under its own name
    empty = {f.name for f in out if f.kind == "sketch" and not (f.sketch.lines or f.sketch.arcs or f.sketch.circles)}
    for k, f in enumerate(out):
        if f.kind in ("boss", "cut") and f.profile in empty:
            if not any(x.kind in ("boss", "cut", "revolve", "revcut", "sweep", "import") for x in out[:k]):
                # the first solid feature: there is no model for it to select edges of, so its
                # sketch's curves weren't read
                f.kind, f.reason = "tbd", "its sketch's curves weren't read"
            else:
                # SolidWorks extrudes edges of the model the sketch selects: SolidCraft extrudes a
                # face of the body (its outline projected), the face chosen in the rebuild
                f.from_face = True
        elif f.kind in ("revolve", "revcut", "sweep", "sweepcut") and (f.profile in empty or getattr(f, "path", None) in empty):
            f.kind, f.reason = "tbd", "its sketch has no curves of its own (likely model edges it selects)"
    # a sketch no feature uses (SolidWorks allows them) whose plane isn't read doesn't touch the
    # solid: it stays in the tree as TBD, and isn't written
    used = {f.profile for f in out if f.profile}
    for f in out:
        if f.kind == "sketch" and f.name not in used and not f.sketch.planes:
            s = f.sketch
            if not (s.points or s.lines or s.arcs or s.circles):
                # an empty sketch (SolidWorks keeps them): written empty, on the Front plane (with
                # nothing in it, its plane changes nothing), so the tree keeps its names and order
                s.add_plane((FRONT, (0.0, 0.0, 0.0)), "an empty sketch whose plane isn't read: kept for its place in the tree")
            else:
                f.kind, f.reason = "absorbed", "sketch plane not read (no feature uses this sketch)"
    return _after_what_it_rounds(out)


def _after_what_it_rounds(out: list) -> list:
    """Records come in the order features were made; a fillet or chamfer dragged up the tree
    afterwards keeps its place in them but names the faces of features after it (Bucket's first
    fillets). A feature can't round faces not made yet: it goes right after the latest feature
    its edges name."""
    for f in [x for x in out if x.kind in ("fillet", "chamfer") and x.edges]:
        pos = {x.fid: i for i, x in enumerate(out) if x.fid is not None and x.kind != "sketch"}
        here = out.index(f)
        named = {r[1] for e in list(f.edges) + list(f.edge_ends or []) for r in e}
        latest = max((pos[n] for n in named if n in pos and n != f.fid), default=-1)
        if latest > here:
            out.remove(f)
            out.insert(latest, f)        # (latest moved down one when f was taken out)
    return out


# --- SolidCraft features ------------------------------------------------------------------------
def sketch_feature(sk: Sketch, fid: int, constraints: bool = True) -> dict:
    """A SolidCraft sketch feature: the sketch on a custom plane (origin, x and y directions in
    model space, mm), its points and curves."""
    (x, y, _n), t = sk.plane
    pts = [{"fixed": True, "id": "origin", "pos": [0.0, 0.0]}]
    index = {}

    def pt(pid):
        if pid not in index:
            u, v = sk.points[pid]
            if pid == 1 and abs(u) < 1e-12 and abs(v) < 1e-12:
                index[pid] = 0          # SolidWorks' point 1 is the sketch origin: SolidCraft's fixed origin
                return 0
            index[pid] = len(pts)
            pts.append({"fixed": False, "id": f"p{pid}", "pos": [u * 1000, v * 1000]})
        return index[pid]

    curves = []
    for n, (a, c) in enumerate(sk.lines):
        curves.append({"a": pt(a), "b": pt(c), "construction": n in sk.construction, "id": f"l{n + 1}", "type": "line"})
    for n, (a, c, ctr) in enumerate(sk.arcs):
        # SolidCraft runs an arc anticlockwise from a to b; the file's handles don't say which end
        # is the start. Where a line meets the arc smoothly, the arc must carry on in the line's
        # direction (else the outline doubles back); otherwise take the shorter way round.
        a, c = _arc_ends(sk, a, c, ctr)
        curves.append({"a": pt(a), "b": pt(c), "c": pt(ctr), "construction": n in sk.construction_arcs, "id": f"a{n + 1}", "type": "arc"})
    for n, (ctr, r) in enumerate(sk.circles):
        curves.append({"c": pt(ctr), "construction": n in sk.construction_circles, "id": f"c{n + 1}", "r": r * 1000, "type": "circle"})
    for pid in sorted(sk.points):   # the rest (virtual sharps, centres, points on no curve)
        pt(pid)
    plane = {"type": "custom", "plane": {"origin": [c * 1000 for c in t], "x_dir": list(x), "y_dir": list(y)}}
    cons, params = sketch_constraints(sk, index, curves) if constraints else ([], [])
    sk.params = params
    return {"id": fid, "name": sk.name, "plane": plane, "suppressed": False, "type": "sketch",
            "sketch": {"constraints": cons, "curves": curves, "points": pts,
                       "counters": {"a": len(sk.arcs), "c": len(sk.circles), "k": len(cons), "l": len(sk.lines)}}}


def param_name(sketch: str, dim: str) -> str:
    """A SolidCraft parameter name for SolidWorks' `D1@Sketch2`: `Sketch2_D1`. One that would
    start with a digit (a Hole Wizard name, `15/64 (0.23438) Diameter Hole1`) starts with `_`:
    SolidCraft's expressions read a leading digit as a number."""
    n = re.sub(r"\W", "_", f"{sketch}_{dim}")
    return "_" + n if n[:1] in "0123456789" and n else n


def sketch_constraints(sk: Sketch, index: dict, curves: list) -> tuple[list, list]:
    """The sketch's dimensions as SolidCraft driving dimensions, each with a model parameter
    named after the SolidWorks one. A dimension whose stored value doesn't match a reading of its
    points or curve is left out (its meaning isn't decoded) and noted in sk.problems_soft."""
    P = dict(sk.points)
    order = sk.point_order or list(sk.points)
    P.setdefault(0, (0.0, 0.0))   # point handle 0 can name the origin directly
    cindex = {c["id"]: n for n, c in enumerate(curves)}
    cons, params = [], []
    sk.dims_skipped = []
    sk.offsets = []
    offset_done: set = set()
    origin = [0] + [pid for pid, (u, v) in P.items() if pid == 1 and abs(u) < 1e-12 and abs(v) < 1e-12]
    origin_horizontal = (sk.origin_external and ("line", 0) not in sk.curve_of and
                         any(pid != 0 and abs(u) < 1e-12 and abs(v) < 1e-12 for pid, (u, v) in P.items()) and
                         any(t == 4 and any(group == [("line", 0)] for group in groups) for t, groups in sk.relations))

    def pidx(pid):
        if pid in origin:
            return 0
        return index.get(pid)

    def point_options(handles, mode):
        out = []
        for c, h in dict.fromkeys((c, h) for c, h in handles if c == "sgPointHandle"):
            if mode == "offset":
                out.append([h + 1] if h + 1 in P else [])
            elif mode == "position":
                out.append([order[h]] if h < len(order) else [])
            elif mode == "position1":
                out.append([0] if h == 0 else [order[h - 1]] if 0 < h <= len(order) else [])
            else:
                out.append(([0] if h == 0 else [h]) if h in P or h == 0 else [])
        return out

    def point_distance(cls, a, b):
        (ax, ay), (bx, by) = P[a], P[b]
        pi, qi = pidx(a), pidx(b)
        if pi is None or qi is None:
            return None
        if cls == "sgPntPntHorDist":
            if abs(abs(bx - ax) - val) < 1e-9:
                p, q = (pi, qi) if bx >= ax else (qi, pi)
                return {"type": "distance_x", "p": p, "q": q}
            return None
        if cls == "sgPntPntVertDist":
            if abs(abs(by - ay) - val) < 1e-9:
                p, q = (pi, qi) if by >= ay else (qi, pi)
                return {"type": "distance_y", "p": p, "q": q}
            return None
        if abs(math.hypot(bx - ax, by - ay) - val) < 1e-9:
            return {"type": "distance", "p": pi, "q": qi}
        return None

    def write_dim(nm, cls, val, handles, phase2=False):
        """One dimension written as constraints and a parameter; False when nothing
        validated. Phase 2 retries a dimension whose curve handles number the curve
        records (the second numbering): the value searches are skipped there — they ran
        in phase 1, and the materialized record curves would only add candidates."""
        pts = point_options(handles, "offset")
        crv = list(dict.fromkeys((("line" if c == "sgLineHandle" else "arc"), h)
                                 for c, h in handles if c in ("sgLineHandle", "sgArcHandle")))
        # a handle whose class wasn't read takes the curve table's, where exactly one fits
        for c, h in handles:
            if c == "" and ((("line", h) in sk.curve_of) != (("arc", h) in sk.curve_of)):
                k = ("line", h) if ("line", h) in sk.curve_of else ("arc", h)
                if k not in crv:
                    crv.append(k)
        mm = val * 1000
        con = None
        if origin_horizontal and cls in ("sgLLDist", "sgPntLineDist") and any(kind == "line" and h == 0 for kind, h in crv):
            factor = 2 if nm in sk.diameter_names else 1
            if cls == "sgLLDist":
                other = [sk.curve_of[(kind, h)] for kind, h in crv if h != 0 and (kind, h) in sk.curve_of]
                if len(other) == 1 and other[0].startswith("l") and other[0] in cindex:
                    a, b = sk.lines[int(other[0][1:]) - 1]
                    if abs(P[a][1] - P[b][1]) < TOL:
                        for pid in (a, b):
                            if abs(abs(P[pid][1]) * factor - abs(val)) < 1e-9 and pidx(pid) is not None:
                                con = {"type": "distance_y", "p": 0 if P[pid][1] >= 0 else pidx(pid), "q": pidx(pid) if P[pid][1] >= 0 else 0}
                                break
            else:
                pts = point_options(handles, "offset")
                if len(pts) == 1 and len(pts[0]) == 1:
                    pid = pts[0][0]
                    if abs(abs(P[pid][1]) * factor - abs(val)) < 1e-9 and pidx(pid) is not None:
                        con = {"type": "distance_y", "p": 0 if P[pid][1] >= 0 else pidx(pid), "q": pidx(pid) if P[pid][1] >= 0 else 0}
            if con is not None and factor == 2:
                pname = param_name(sk.name, nm)
                radial = pname + "_radial"
                con.update({"id": f"k{len(cons) + 1}", "param": radial, "value": round(abs(mm) / 2, 9)})
                cons.append(con)
                params.append({"name": pname, "expr": repr(round(mm, 9)), "model": True, "unit": "mm"})
                params.append({"name": radial, "expr": f"{pname} / 2", "model": True, "unit": "mm"})
                return True
        elif cls == "sgPntPntDist" and len(crv) == 2 and all(kind == "arc" and (kind, h) in sk.curve_of for kind, h in crv):
            centres = []
            for curve in crv:
                cid = sk.curve_of[curve]
                if cid.startswith("a") and 0 < int(cid[1:]) <= len(sk.arcs):
                    centres.append(sk.arcs[int(cid[1:]) - 1][2])
                elif cid.startswith("c") and 0 < int(cid[1:]) <= len(sk.circles):
                    centres.append(sk.circles[int(cid[1:]) - 1][0])
            if len(centres) == 2 and centres[0] != centres[1]:
                con = point_distance(cls, *centres)
        elif cls == "sgPntPntDist" and len(crv) == 2 and all(kind == "line" for kind, _h in crv):
            matches = []
            for curve in crv:
                cid = sk.curve_of.get(curve)
                if cid and cid.startswith("l") and 0 < int(cid[1:]) <= len(sk.lines):
                    a, b = sk.lines[int(cid[1:]) - 1]
                    if abs(math.dist(P[a], P[b]) - val) < 1e-9:
                        matches.append((a, b))
            if len(matches) == 1:
                con = point_distance(cls, *matches[0])
            elif len(crv) == 2 and all(curve in sk.curve_of for curve in crv):
                cids = [sk.curve_of[curve] for curve in crv]
                if cids[0] != cids[1] and all(cid.startswith("l") and cid in cindex for cid in cids):
                    a, b = sk.lines[int(cids[0][1:]) - 1]
                    c, d = sk.lines[int(cids[1][1:]) - 1]
                    pa, pb, pc, pd = P[a], P[b], P[c], P[d]
                    u, v = (pb[0] - pa[0], pb[1] - pa[1]), (pd[0] - pc[0], pd[1] - pc[1])
                    lu, lv = math.hypot(*u), math.hypot(*v)
                    if lu > 0 and lv > 0 and abs(u[0] * v[1] - u[1] * v[0]) <= 1e-9 * lu * lv:
                        for pid in (a, b):
                            distance = abs((P[pid][0] - pc[0]) * v[1] - (P[pid][1] - pc[1]) * v[0]) / lv
                            if abs(distance - abs(val)) < 1e-9:
                                cons.append({"type": "parallel", "a": cindex[cids[0]], "b": cindex[cids[1]], "id": f"k{len(cons) + 1}"})
                                con = {"type": "point_line_distance", "p": pidx(pid), "l": cindex[cids[1]]}
                                break
        elif cls in ("sgPntPntDist", "sgPntPntHorDist", "sgPntPntVertDist") and not (cls == "sgPntPntDist" and len(crv) == 1):
            for mode in ("offset", "direct", "position", "position1"):
                pts = point_options(handles, mode)
                matches = {}
                if len(pts) == 2 and all(pts):
                    for a, b in ((a, b) for a in pts[0] for b in pts[1]):
                        candidate = point_distance(cls, a, b)
                        if candidate is not None:
                            matches[json.dumps(candidate, sort_keys=True)] = candidate
                if len(matches) == 1:
                    con = next(iter(matches.values()))
                if matches:
                    break
        elif cls == "sgCircleDim" and len(crv) == 1 and crv[0][0] == "arc" and crv[0] in sk.curve_of:
            cid = sk.curve_of[crv[0]]
            c = curves[cindex[cid]]
            r = c.get("r")
            if r is None:  # an arc: its radius from its points
                ctr = [k for k, v in index.items() if v == c["c"]]
                st = [k for k, v in index.items() if v == c["a"]]
                r = math.hypot(P[st[0]][0] - P[ctr[0]][0], P[st[0]][1] - P[ctr[0]][1]) * 1000 if ctr and st else None
            if r is not None and abs(r - mm) < 1e-6:
                con = {"type": "radius", "c": cindex[cid]}
            elif r is not None and abs(2 * r - mm) < 1e-6:
                con = {"type": "diameter", "c": cindex[cid]}
        elif cls == "sgPntLineDist" and len(crv) == 2 and {kind for kind, _h in crv} == {"arc", "line"} and all((kind, h) in sk.curve_of for kind, h in crv):
            arc_key = next(key for key in crv if key[0] == "arc")
            line_key = next(key for key in crv if key[0] == "line")
            arc_cid, line_cid = sk.curve_of[arc_key], sk.curve_of[line_key]
            if arc_cid.startswith("a") and 0 < int(arc_cid[1:]) <= len(sk.arcs):
                centre = sk.arcs[int(arc_cid[1:]) - 1][2]
            elif arc_cid.startswith("c") and 0 < int(arc_cid[1:]) <= len(sk.circles):
                centre = sk.circles[int(arc_cid[1:]) - 1][0]
            else:
                centre = None
            if centre is not None and line_cid.startswith("l") and line_cid in cindex:
                a, b = sk.lines[int(line_cid[1:]) - 1]
                pa, pb, p = P[a], P[b], P[centre]
                dx, dy = pb[0] - pa[0], pb[1] - pa[1]
                length = math.hypot(dx, dy)
                distance = abs((p[0] - pa[0]) * dy - (p[1] - pa[1]) * dx) / length if length else -1
                if abs(distance - val) < 1e-9 and pidx(centre) is not None:
                    con = {"type": "point_line_distance", "p": pidx(centre), "l": cindex[line_cid]}
        elif cls in ("sgPntLineDist", "sgPntPntDist") and len(crv) == 1 and crv[0][0] == "line" and sum(c == "sgPointHandle" for c, _h in handles) == 1:
            for mode in ("offset", "direct", "position", "position1"):
                pts = point_options(handles, mode)
                matches = {}
                for options in pts:
                    for pid in options:
                        for kind, hid in crv:
                            if kind != "line" or (kind, hid) not in sk.curve_of:
                                continue
                            cid = sk.curve_of[(kind, hid)]
                            if cid not in cindex:
                                continue
                            a, b = sk.lines[int(cid[1:]) - 1]
                            pa, pb = P[a], P[b]
                            dx, dy = pb[0] - pa[0], pb[1] - pa[1]
                            length = math.hypot(dx, dy)
                            distance = abs((P[pid][0] - pa[0]) * dy - (P[pid][1] - pa[1]) * dx) / length if length else -1
                            pi = pidx(pid)
                            if pi is not None and abs(distance - val) < 1e-9:
                                candidate = {"type": "point_line_distance", "p": pi, "l": cindex[cid]}
                                matches[json.dumps(candidate, sort_keys=True)] = candidate
                if len(matches) == 1:
                    con = next(iter(matches.values()))
                if matches:
                    break
        elif cls == "sgAnglDim" and len(crv) == 2 and all(kind == "line" and (kind, h) in sk.curve_of for kind, h in crv):
            cids = [sk.curve_of[c] for c in crv]
            if cids[0] != cids[1] and all(cid.startswith("l") and cid in cindex for cid in cids):
                directions = []
                for cid in cids:
                    a, b = sk.lines[int(cid[1:]) - 1]
                    pa, pb = P[a], P[b]
                    directions.append(math.atan2(pb[1] - pa[1], pb[0] - pa[0]))
                turn = math.atan2(math.sin(directions[1] - directions[0]), math.cos(directions[1] - directions[0]))
                if abs(turn - val) < 1e-9:
                    con = {"type": "angle", "a": cindex[cids[0]], "b": cindex[cids[1]], "flip": False}
        elif cls == "sgLLDist" and len(crv) == 2 and all(c in sk.curve_of for c in crv):
            cids = [sk.curve_of[c] for c in crv]
            if cids[0] != cids[1] and all(cid.startswith("l") and cid in cindex for cid in cids):
                a, b = sk.lines[int(cids[0][1:]) - 1]
                c, d = sk.lines[int(cids[1][1:]) - 1]
                pa, pb, pc, pd = P[a], P[b], P[c], P[d]
                u = (pb[0] - pa[0], pb[1] - pa[1])
                v = (pd[0] - pc[0], pd[1] - pc[1])
                lu, lv = math.hypot(*u), math.hypot(*v)
                parallel = lu > 0 and lv > 0 and abs(u[0] * v[1] - u[1] * v[0]) <= 1e-9 * lu * lv
                if parallel:
                    for pid in (a, b):
                        distance = abs((P[pid][0] - pc[0]) * v[1] - (P[pid][1] - pc[1]) * v[0]) / lv
                        if abs(distance - abs(val)) < 1e-9:
                            cons.append({"type": "parallel", "a": cindex[cids[0]], "b": cindex[cids[1]],
                                         "id": f"k{len(cons) + 1}"})
                            con = {"type": "point_line_distance", "p": pidx(pid), "l": cindex[cids[1]]}
                            break
        elif cls == "sgSkOffsetDim":
            pname = param_name(sk.name, nm)
            off, loop, sources = _offset_constraints(sk, index, cindex, val, pname, offset_done)
            if off:
                sk.offsets.append({"loop": loop, "sources": sources, "param": pname, "value": round(mm, 9)})
                for c in off:
                    c["id"] = f"k{len(cons) + 1}"
                    cons.append(c)
                params.append({"name": pname, "expr": repr(round(mm, 9)), "model": True, "unit": "mm"})
                return False
        if not phase2 and con is None and cls in ("sgPntPntDist", "sgPntPntHorDist", "sgPntPntVertDist") \
                and sum(c == "sgPointHandle" for c, _h in handles) == 2:
            # the handles resolved to no points that fit: the pair is found by the saved value —
            # two emitted point positions at exactly that measure, and only one such pair
            reps = {}
            for pid in sorted(P):
                if pidx(pid) is not None:
                    reps.setdefault((round(P[pid][0], 9), round(P[pid][1], 9)), pid)
            ids = [reps[k] for k in sorted(reps)]
            matches = []
            for x in range(len(ids)):
                for y in range(x + 1, len(ids)):
                    a, b = ids[x], ids[y]
                    (ax, ay), (bx, by) = P[a], P[b]
                    meas = (math.hypot(bx - ax, by - ay) if cls == "sgPntPntDist"
                            else abs(bx - ax) if cls == "sgPntPntHorDist" else abs(by - ay))
                    if abs(meas - val) < 1e-9:
                        matches.append((a, b))
            if len(matches) == 1:
                con = point_distance(cls, *matches[0])
        if not phase2 and con is None and cls == "sgLLDist" and len(crv) == 2:
            # the handles named no lines read, or lines that don't fit: the pair is found by the
            # saved value instead — two emitted lines exactly parallel at exactly that distance,
            # and only one such pair
            matches = []
            for i in range(len(sk.lines)):
                for j in range(i + 1, len(sk.lines)):
                    if f"l{i + 1}" not in cindex or f"l{j + 1}" not in cindex:
                        continue
                    a, b = sk.lines[i]
                    c, d = sk.lines[j]
                    pa, pb, pc, pd = P[a], P[b], P[c], P[d]
                    u = (pb[0] - pa[0], pb[1] - pa[1])
                    v = (pd[0] - pc[0], pd[1] - pc[1])
                    lu, lv = math.hypot(*u), math.hypot(*v)
                    if not (lu > 0 and lv > 0 and abs(u[0] * v[1] - u[1] * v[0]) <= 1e-9 * lu * lv):
                        continue
                    distances = [abs((P[pid][0] - pc[0]) * v[1] - (P[pid][1] - pc[1]) * v[0]) / lv for pid in (a, b)]
                    if all(abs(distance - abs(val)) < 1e-9 for distance in distances):
                        pid = next((pid for pid in (a, b) if pidx(pid) is not None), None)
                        if pid is not None:
                            matches.append((i, j, pid))
            if len(matches) == 1:
                i, j, pid = matches[0]
                cons.append({"type": "parallel", "a": cindex[f"l{i + 1}"], "b": cindex[f"l{j + 1}"],
                             "id": f"k{len(cons) + 1}"})
                con = {"type": "point_line_distance", "p": pidx(pid), "l": cindex[f"l{j + 1}"]}
        if con is None:
            return False
        pname = param_name(sk.name, nm)
        is_angle = cls == "sgAnglDim"
        con.update({"id": f"k{len(cons) + 1}", "param": pname, "value": val if is_angle else round(mm, 9)})
        cons.append(con)
        params.append({"name": pname, "expr": f"{round(math.degrees(val), 9)} deg" if is_angle else repr(round(mm, 9)),
                       "model": True, "unit": "deg" if is_angle else "mm"})
        return True

    unwritten = []
    for nm, cls, val, handles in sk.dims:
        if not write_dim(nm, cls, val, handles):
            unwritten.append((nm, cls, val, handles))
    # phase 2: the curve records' own numbering, per dimension — the record curves are
    # materialized as construction from the file's own endpoints and overlaid for this
    # dimension's handles only, so no other dimension's reading can change
    for nm, cls, val, handles in unwritten:
        overlay = {}
        for c, h in handles:
            if c not in ("sgLineHandle", "sgArcHandle"):
                continue
            kind = "line" if c == "sgLineHandle" else "arc"
            key = (kind, h)
            if key not in sk.srec_geom:
                continue
            if key not in sk.srec_of:
                geom = sk.srec_geom[key]
                if kind == "line":
                    pa, pc = geom[0], geom[1]
                    if pa not in index or pc not in index:
                        continue
                    sk.lines.append((pa, pc))
                    sk.construction.add(len(sk.lines) - 1)
                    cid = f"l{len(sk.lines)}"
                    curves.append({"a": index[pa], "b": index[pc], "construction": True, "id": cid, "type": "line"})
                else:
                    pa, pc, pk = geom
                    if pa not in index or pc not in index or pk not in index:
                        continue
                    a2, c2 = _arc_ends(sk, pa, pc, pk)
                    sk.arcs.append((pa, pc, pk))
                    sk.construction_arcs.add(len(sk.arcs) - 1)
                    cid = f"a{len(sk.arcs)}"
                    curves.append({"a": index[a2], "b": index[c2], "c": index[pk], "construction": True,
                                   "id": cid, "type": "arc"})
                sk.srec_of[key] = cid
                cindex[cid] = len(curves) - 1
            overlay[key] = sk.srec_of[key]
        written = False
        if overlay:
            saved = {k: sk.curve_of.get(k) for k in overlay}
            had = {k: k in sk.curve_of for k in overlay}
            sk.curve_of.update(overlay)
            written = write_dim(nm, cls, val, handles, phase2=True)
            for k in overlay:
                if had[k]:
                    sk.curve_of[k] = saved[k]
                else:
                    del sk.curve_of[k]
        if not written:
            sk.dims_skipped.append(f"{nm} ({cls})")
    for con in relation_constraints(sk, index, curves):
        con["id"] = f"k{len(cons) + 1}"
        cons.append(con)
    return cons, params


def _offset_constraints(sk: Sketch, index: dict, cindex: dict, val: float, pname: str, done: set) -> list:
    """An offset (`sgSkOffsetDim`, Sketch > Offset Entities) as SolidCraft constraints, which has
    no offset of its own. The offset curves are those no relation or dimension names (the offset
    holds them); each must lie `val` from a named curve: a line parallel to its partner at that
    distance, an arc concentric with its partner, radius `val` larger or smaller. Written as
    parallel + point-line distance (driven by the offset's parameter) and concentric, plus
    tangent where an offset arc meets an offset line smoothly. Nothing if any offset curve has
    no partner."""
    P = sk.points
    named = set()
    for _t, groups in sk.relations:
        for g in groups:
            named.update(sk.curve_of.get(x) for x in g if x[0] != "point")
    for _nm, _cls, _v, hs in sk.dims:
        named.update(sk.curve_of.get(("line" if c == "sgLineHandle" else "arc", h)) for c, h in hs
                     if c in ("sgLineHandle", "sgArcHandle"))
    lines = {f"l{n + 1}": ln for n, ln in enumerate(sk.lines) if n not in sk.construction}
    arcs = {f"a{n + 1}": (P[a3[2]], math.dist(P[a3[0]], P[a3[2]])) for n, a3 in enumerate(sk.arcs)}
    arcs.update({f"c{n + 1}": (P[c], r) for n, (c, r) in enumerate(sk.circles)})
    unnamed = {k for k in list(lines) + list(arcs) if k not in named and k not in done and k in cindex}
    if not unnamed:
        return [], [], []
    # the whole loop an unnamed curve is on is the offset (a relation can still name one of its
    # curves, e.g. equal to another line)
    free = []
    for ids, _poly in _loops(sk):
        if unnamed & set(ids):
            free += [k for k in ids if k not in done and k in cindex]
    free += [k for k in sorted(unnamed) if k not in free]
    named = {k for k in list(lines) + list(arcs)} - set(free)
    T = 1e-7

    def dist_pl(p, ln):
        (ax, ay), (bx, by) = P[ln[0]], P[ln[1]]
        L = math.hypot(bx - ax, by - ay)
        return abs((p[0] - ax) * (by - ay) - (p[1] - ay) * (bx - ax)) / L if L else -1

    out, sources = [], []
    for k in free:
        partner = None
        if k in lines:
            a, b = lines[k]
            for k2, ln2 in lines.items():
                if k2 in named and abs(dist_pl(P[a], ln2) - val) < T and abs(dist_pl(P[b], ln2) - val) < T:
                    partner = k2
                    break
            if partner is None:
                return [], [], []
            sources.append(partner)
            out += [{"type": "parallel", "a": cindex[k], "b": cindex[partner]},
                    {"type": "point_line_distance", "p": index[a], "l": cindex[partner], "param": pname,
                     "value": round(val * 1000, 9)}]
        else:
            c, r = arcs[k]
            for k2, (c2, r2) in arcs.items():
                if k2 in named and math.dist(c, c2) < T and abs(abs(r - r2) - val) < T:
                    partner = k2
                    break
            if partner is None:
                return [], [], []
            sources.append(partner)
            out.append({"type": "concentric", "a": cindex[k], "b": cindex[partner]})
            if k[0] == "a":
                n = int(k[1:]) - 1
                s0, e0, ctr = sk.arcs[n]
                for kl, (la, lb) in lines.items():
                    if kl not in free:
                        continue
                    for end in (s0, e0):
                        if end in (la, lb) and abs(dist_pl(P[ctr], (la, lb)) - r) < T:
                            out.append({"type": "tangent", "a": cindex[k], "b": cindex[kl]})
    done.update(free)
    return out, free, sources


def _relation_constraints_mode(sk: Sketch, index: dict, curves: list, point_mode: str, tol: float = 1e-9,
                               cdelta: int = 0, stable: bool = False, stable_map: dict | None = None) -> list:
    """The sketch's relations as SolidCraft constraints. Types decoded (checked on the sample
    sets): 4 horizontal, 5 vertical, 6 tangent, 7 parallel, 8 perpendicular, 9 coincident / point
    on a curve, 12 midpoint, 13 a point at two lines' intersection, 14 and 57 equal, 27 collinear,
    28 concentric, 11 symmetric about a line, 25 / 26 two points level or plumb. A relation is
    written only when everything it names was read and it holds in the sketch as read; the rest
    are counted in sk.relations_skipped."""
    P = sk.points
    order = sk.point_order or list(sk.points)
    cindex = {c["id"]: n for n, c in enumerate(curves)}
    T = tol
    out = []
    sk.relations_skipped = 0

    def ent(kind, hid, mode="offset"):
        if kind == "point":
            pid = (hid + 1 if mode == "offset" else hid if mode == "direct" else
                   order[hid] if mode == "position" and hid < len(order) else
                   order[hid - 1] if mode == "position1" and 0 < hid <= len(order) else
                   sk.raw_point_ids[hid] if mode == "rawpos" and hid < len(sk.raw_point_ids) else None)
            if pid not in P or pid not in index:
                return None
            return ("point", index[pid], P[pid])
        use_rec = stable_map.get((kind, hid), stable) if stable_map is not None else stable
        key = (sk.srec_of.get((kind, hid)) if use_rec else sk.curve_of.get((kind, hid + cdelta)))
        if not key or key not in cindex:
            return None
        n = int(key[1:]) - 1
        if key[0] == "l":
            a, b = sk.lines[n]
            return ("line", cindex[key], (P[a], P[b]))
        if key[0] == "a":
            a, b, c = sk.arcs[n]
            return ("arc", cindex[key], (P[c], math.dist(P[a], P[c])))
        c, r = sk.circles[n]
        return ("arc", cindex[key], (P[c], r))

    def dv(l):
        return (l[1][0] - l[0][0], l[1][1] - l[0][1])

    def on_line(p, l):
        d = dv(l)
        n = math.hypot(*d)
        return n > T and abs((p[0] - l[0][0]) * d[1] - (p[1] - l[0][1]) * d[0]) <= T * n

    def cross_dot(l1, l2):
        u, v = dv(l1), dv(l2)
        n = math.hypot(*u) * math.hypot(*v)
        return (abs(u[0] * v[1] - u[1] * v[0]) / n, abs(u[0] * v[0] + u[1] * v[1]) / n) if n else (1, 1)

    for t, groups in sk.relations:
        for g in groups:
            es = [ent(k, h, point_mode) for k, h in g]
            if not es or any(e is None for e in es):
                sk.relations_skipped += 1
                continue
            kinds = [e[0] for e in es]
            L = [e for e in es if e[0] == "line"]
            A = [e for e in es if e[0] == "arc"]
            Pp = [e for e in es if e[0] == "point"]
            con = None
            if t == 4 and kinds == ["line"] and abs(dv(L[0][2])[1]) < T:
                con = [{"type": "horizontal", "l": L[0][1]}]
            elif t == 5 and kinds == ["line"] and abs(dv(L[0][2])[0]) < T:
                con = [{"type": "vertical", "l": L[0][1]}]
            elif t == 6 and len(es) == 2 and not Pp:
                if len(A) == 1 and len(L) == 1:
                    (c, r), l = A[0][2], L[0][2]
                    d = dv(l); n = math.hypot(*d)
                    if n and abs(abs((c[0] - l[0][0]) * d[1] - (c[1] - l[0][1]) * d[0]) / n - r) < T:
                        con = [{"type": "tangent", "a": es[0][1], "b": es[1][1]}]
                elif len(A) == 2:
                    dist = math.dist(A[0][2][0], A[1][2][0])
                    if abs(dist - (A[0][2][1] + A[1][2][1])) < T or abs(dist - abs(A[0][2][1] - A[1][2][1])) < T:
                        con = [{"type": "tangent", "a": es[0][1], "b": es[1][1]}]
            elif t in (7, 8, 27) and len(L) == 2 and len(es) == 2:
                c_, d_ = cross_dot(L[0][2], L[1][2])
                if t == 7 and c_ < T:
                    con = [{"type": "parallel", "a": L[0][1], "b": L[1][1]}]
                elif t == 8 and d_ < T:
                    con = [{"type": "perpendicular", "a": L[0][1], "b": L[1][1]}]
                elif t == 27 and c_ < T and on_line(L[1][2][0], L[0][2]):
                    con = [{"type": "collinear", "a": L[0][1], "b": L[1][1]}]
            elif t in (14, 56, 57) and len(es) == 2 and not Pp:
                if len(L) == 2:
                    if abs(math.hypot(*dv(L[0][2])) - math.hypot(*dv(L[1][2]))) < T:
                        con = [{"type": "equal", "a": L[0][1], "b": L[1][1]}]
                elif len(A) == 2 and abs(A[0][2][1] - A[1][2][1]) < T:
                    con = [{"type": "equal", "a": A[0][1], "b": A[1][1]}]
            elif t == 28 and len(A) == 2 and len(es) == 2 and math.dist(A[0][2][0], A[1][2][0]) < T:
                con = [{"type": "concentric", "a": A[0][1], "b": A[1][1]}]
            elif t in (9, 12) and len(es) == 2:
                if len(Pp) == 2 and math.dist(Pp[0][2], Pp[1][2]) < T and Pp[0][1] != Pp[1][1]:
                    con = [{"type": "coincident", "p": Pp[0][1], "q": Pp[1][1]}]
                elif len(Pp) == 1 and len(L) == 1 and on_line(Pp[0][2], L[0][2]):
                    m = ((L[0][2][0][0] + L[0][2][1][0]) / 2, (L[0][2][0][1] + L[0][2][1][1]) / 2)
                    if t == 12 and math.dist(Pp[0][2], m) < T:
                        con = [{"type": "midpoint", "p": Pp[0][1], "l": L[0][1]}]
                    else:
                        con = [{"type": "point_on_curve", "p": Pp[0][1], "c": L[0][1]}]
                elif len(Pp) == 1 and len(A) == 1 and abs(math.dist(Pp[0][2], A[0][2][0]) - A[0][2][1]) < T:
                    con = [{"type": "point_on_curve", "p": Pp[0][1], "c": A[0][1]}]
            elif t == 13 and len(Pp) == 1 and len(L) + len(A) == 2 and len(es) == 3 \
                    and all(on_line(Pp[0][2], l[2]) for l in L) \
                    and all(abs(math.dist(Pp[0][2], a[2][0]) - a[2][1]) < T for a in A):
                # a point at two curves' intersection: on both lines and/or arcs
                con = [{"type": "point_on_curve", "p": Pp[0][1], "c": x[1]} for x in L + A]
            elif t == 11 and len(Pp) == 2 and len(L) == 1:
                a, b = Pp[0][2], Pp[1][2]
                m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                ab = (b[0] - a[0], b[1] - a[1]); d = dv(L[0][2])
                if on_line(m, L[0][2]) and abs(ab[0] * d[0] + ab[1] * d[1]) < T * max(math.hypot(*ab), T) * math.hypot(*d):
                    con = [{"type": "symmetric", "p": Pp[0][1], "q": Pp[1][1], "l": L[0][1]}]
            elif t == 11 and len(A) == 2 and len(L) == 1 and len(es) == 3:
                # arcs symmetric about a line: their centres mirror in it and their radii are
                # equal. The centres are written as the sketch points they are.
                (c1, r1), (c2, r2) = A[0][2], A[1][2]
                m = ((c1[0] + c2[0]) / 2, (c1[1] + c2[1]) / 2)
                ab = (c2[0] - c1[0], c2[1] - c1[1]); d = dv(L[0][2])
                p1 = next((k for k, v in P.items() if v == c1 and k in index), None)
                p2 = next((k for k, v in P.items() if v == c2 and k in index), None)
                if (p1 is not None and p2 is not None and abs(r1 - r2) < T
                        and on_line(m, L[0][2])
                        and abs(ab[0] * d[0] + ab[1] * d[1]) < T * max(math.hypot(*ab), T) * math.hypot(*d)):
                    con = [{"type": "symmetric", "p": index[p1], "q": index[p2], "l": L[0][1]},
                           {"type": "equal", "a": A[0][1], "b": A[1][1]}]
            elif t in (25, 26) and len(Pp) == 2 and len(es) == 2:
                if abs(Pp[0][2][1] - Pp[1][2][1]) < T:
                    con = [{"type": "horizontal_points", "p": Pp[0][1], "q": Pp[1][1]}]
                elif abs(Pp[0][2][0] - Pp[1][2][0]) < T:
                    con = [{"type": "vertical_points", "p": Pp[0][1], "q": Pp[1][1]}]
            if con is None:
                sk.relations_skipped += 1
                continue
            out.extend(con)
    # one constraint once (a relation can be stored twice)
    seen, uniq = set(), []
    for c in out:
        key = tuple(sorted(c.items()))
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return uniq


def relation_constraints(sk: Sketch, index: dict, curves: list) -> list:
    import copy
    out = []
    skipped = 0
    sk.relations_written = 0
    # curve records a relation references, materialized as construction lines from the file's
    # own endpoints (after the dimensions are written, so they cannot disturb them); the
    # relation's own geometry check then decides whether its handle means such a record
    want = set()
    for _t, groups in sk.relations:
        for g in groups:
            for kind, hid in g:
                if kind in ("line", "arc"):
                    want.add((kind, hid))
    for key in sorted(want):
        if key in sk.srec_geom and key not in sk.srec_of:
            geom = sk.srec_geom[key]
            if key[0] == "line":
                pa, pc = geom
                if pa in index and pc in index:
                    sk.lines.append((pa, pc))
                    sk.construction.add(len(sk.lines) - 1)
                    cid = f"l{len(sk.lines)}"
                    curves.append({"a": index[pa], "b": index[pc], "construction": True, "id": cid, "type": "line"})
                    sk.srec_of[key] = cid
            else:
                pa, pc, pk = geom
                if pa in index and pc in index and pk in index:
                    a2, c2 = _arc_ends(sk, pa, pc, pk)
                    sk.arcs.append((pa, pc, pk))
                    sk.construction_arcs.add(len(sk.arcs) - 1)
                    cid = f"a{len(sk.arcs)}"
                    curves.append({"a": index[a2], "b": index[c2], "c": index[pk], "construction": True,
                                   "id": cid, "type": "arc"})
                    sk.srec_of[key] = cid
    for kind, groups in sk.relations:
        for group in groups:
            cons = None
            for stable in (False, True):
                # the point handles' curve ids first; the curve records' own ids only when
                # nothing validates (a relation's handle can use either numbering)
                if stable and not sk.srec_of:
                    break
                for cdelta in ((0,) if stable else (0, 1, -1)):
                    # the curve handles' numbering can be shifted like the points'; the file's own
                    # numbering (0) is tried first and a shifted reading only when nothing validates
                    for tol in (1e-9, 5e-5):
                        # exact first; the 0.05 mm pass only when no reading holds exactly. Relations
                        # are the file's own — the residual only corroborates the operand resolution
                        # (wrong operands miss by millimetres); the rebuild check gates the solid.
                        matches = {}
                        for mode in ("offset", "direct", "position", "position1", "rawpos"):
                            trial = copy.copy(sk)
                            trial.relations = [(kind, [group])]
                            got = _relation_constraints_mode(trial, index, curves, mode, tol, cdelta, stable)
                            if got:
                                matches[json.dumps(got, sort_keys=True)] = got
                                if mode == "offset":
                                    break
                        if len(matches) == 1:
                            cons = next(iter(matches.values()))
                            break
                        if matches:
                            break   # ambiguous at this tolerance: more tolerance won't disambiguate
                    if cons is not None or matches:
                        break       # written, or ambiguous: another reading must not override either
                if cons is not None or matches:
                    break
            # a relation can number one curve by the point handles and another by the curve
            # records (measured on the samples): every mixed assignment is tried, and only one
            # may validate across all of them
            if cons is None and not matches:
                cvs = [(k2, h2) for k2, h2 in group if k2 in ("line", "arc")]
                if len(cvs) >= 2:
                    import itertools
                    avail = [[u for u in (False, True)
                              if (sk.srec_of.get(kh) if u else sk.curve_of.get((kh[0], kh[1])))]
                             for kh in cvs]
                    if all(avail):
                        mixed = []
                        for combo in itertools.product(*avail):
                            if all(combo) or not any(combo):
                                continue    # the uniform readings already ran
                            smap = {kh: u for kh, u in zip(cvs, combo)}
                            for tol in (1e-9, 5e-5):
                                mm = {}
                                for mode in ("offset", "direct", "position", "position1", "rawpos"):
                                    trial = copy.copy(sk)
                                    trial.relations = [(kind, [group])]
                                    got = _relation_constraints_mode(trial, index, curves, mode, tol, 0, False, smap)
                                    if got:
                                        mm[json.dumps(got, sort_keys=True)] = got
                                        if mode == "offset":
                                            break
                                if mm:
                                    mixed.extend(mm.values())
                                    break
                        uniq = {json.dumps(c2, sort_keys=True): c2 for c2 in mixed}
                        if len(uniq) == 1:
                            cons = next(iter(uniq.values()))
            if cons is not None:
                out.extend(cons)
                sk.relations_written += 1
            else:
                skipped += 1
    sk.relations_skipped = skipped
    seen, uniq = set(), []
    for con in out:
        key = tuple(sorted(con.items()))
        if key not in seen:
            seen.add(key)
            uniq.append(con)
    return uniq


def _arc_ends(sk: Sketch, a: int, c: int, ctr: int) -> tuple[int, int]:
    """(start, end) so that the arc runs anticlockwise from start to end as drawn."""
    P = sk.points
    key = lambda pid: (round(P[pid][0], 9), round(P[pid][1], 9))
    cx, cy = P[ctr]
    for e, other_end in ((a, c), (c, a)):
        for l1, l2 in sk.lines:
            if key(e) not in (key(l1), key(l2)):
                continue
            o = l2 if key(e) == key(l1) else l1
            dx, dy = P[e][0] - P[o][0], P[e][1] - P[o][1]          # the line arriving at e
            rx, ry = P[e][0] - cx, P[e][1] - cy
            L = math.hypot(dx, dy) * math.hypot(rx, ry)
            if L == 0 or abs(dx * rx + dy * ry) > 1e-6 * L:
                continue                                         # not a smooth joint
            ccw_leaves = -ry * dx + rx * dy > 0                  # anticlockwise from e carries on
            return (e, other_end) if ccw_leaves else (other_end, e)
    (ax, ay), (bx, by) = P[a], P[c]
    sweep = (math.atan2(by - cy, bx - cx) - math.atan2(ay - cy, ax - cx)) % (2 * math.pi)
    return (c, a) if sweep > math.pi + 1e-12 else (a, c)


def _loops(sk: Sketch) -> list[tuple[list[str], list[tuple[float, float]]]]:
    """Closed loops of the sketch's curves: (curve ids as sketch_feature names them, a polygon
    through the loop for nesting tests)."""
    P = sk.points
    edges = []  # (curve id, a, b, sample points)
    for n, (a, c) in enumerate(sk.lines):
        if n not in sk.construction:      # construction lines bound no profile
            edges.append((f"l{n + 1}", a, c, [P[a], P[c]]))
    for n, (a, c, ctr) in enumerate(sk.arcs):
        if n in sk.construction_arcs:     # construction arcs bound no profile, as construction lines
            continue
        cx, cy = P[ctr]
        r = math.hypot(P[a][0] - cx, P[a][1] - cy)
        a2, c2 = _arc_ends(sk, a, c, ctr)      # anticlockwise from start to end, as the design writes it
        t0 = math.atan2(P[a2][1] - cy, P[a2][0] - cx); t1 = math.atan2(P[c2][1] - cy, P[c2][0] - cx)
        if t1 <= t0:
            t1 += 2 * math.pi
        # the whole arc, not its chord: whether a loop lies inside another is decided by these
        # points, and an arc bulging outward can put a hole outside its outline's chord
        # (Boom's fourth pin hole, inside a 2.275 mm round end, read as an island)
        k = max(2, int(math.ceil((t1 - t0) / (math.pi / 8))))
        poly = [(cx + r * math.cos(t0 + (t1 - t0) * i / k), cy + r * math.sin(t0 + (t1 - t0) * i / k))
                for i in range(k + 1)]
        edges.append((f"a{n + 1}", a, c, poly))
    loops = []
    for n, (ctr, r) in enumerate(sk.circles):
        if n in sk.construction_circles:  # construction circles bound no profile either
            continue
        cx, cy = P[ctr]
        loops.append(([f"c{n + 1}"], [(cx + r * math.cos(2 * math.pi * k / 16), cy + r * math.sin(2 * math.pi * k / 16)) for k in range(16)]))
    # join points at the same place (a junction can be two point records)
    key = lambda pid: (round(P[pid][0], 9), round(P[pid][1], 9))
    at = {}
    for e in edges:
        at.setdefault(key(e[1]), []).append(e); at.setdefault(key(e[2]), []).append(e)
    used = set()
    for e in edges:
        if e[0] in used:
            continue
        ids, poly, cur, here = [e[0]], list(e[3]), e, key(e[2])
        used.add(e[0])
        start = key(e[1])
        ok = False
        for _ in range(len(edges)):
            if here == start:
                ok = True
                break
            nxt = [x for x in at.get(here, []) if x[0] not in used]
            if len(nxt) != 1:
                break
            x = nxt[0]; used.add(x[0]); ids.append(x[0])
            fwd = key(x[1]) == here
            poly += x[3] if fwd else x[3][::-1]
            here = key(x[2]) if fwd else key(x[1])
        if ok:
            loops.append((ids, poly))
    return loops


def _inside(pt, poly) -> bool:
    x, y = pt
    c = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-30) + x1:
            c = not c
    return c


def revolve_axes(sk: Sketch) -> list[str]:
    """Lines a revolve can turn about: the sketch's lines on no closed loop (a centreline)."""
    in_loops = {c for ids, _ in _loops(sk) for c in ids}
    free = [n for n in range(len(sk.lines)) if f"l{n + 1}" not in in_loops]
    return [f"l{n + 1}" for n in sorted(free, key=lambda n: n not in sk.construction)]  # centrelines first


def revolve_axis_options(sk: Sketch) -> list[dict]:
    """What a revolve may turn about, most likely first: a line on no loop (a centreline), the
    sketch's own x and y axes (an axis through the origin, often drawn as nothing), then a line
    of the profile itself (the profile sitting on its axis)."""
    free = revolve_axes(sk)
    in_loops = {c for ids, _ in _loops(sk) for c in ids if c.startswith("l")}
    return ([{"type": "sketch_line", "curve": c} for c in free] +
            [{"type": "sketch_axis", "axis": "x"}, {"type": "sketch_axis", "axis": "y"}] +
            [{"type": "sketch_line", "curve": c} for c in sorted(in_loops)])


def _sweep_perp_profile(prof: Sketch, path: Sketch) -> tuple | None:
    """A sweep cut of one round profile along a path that lies in the profile's own plane, which
    SolidCraft's sweep refuses ("the profile lies along the path"). The fix: sweep a synthetic
    profile on a plane SQUARE to the path at its start instead — the native sweep then computes
    the mitre exactly. Returns (origin mm, x_dir, y_dir, [cx, cy] mm, radius mm, ordered path
    curve ids) for that perpendicular profile and the full path, or None when it isn't this case.
    Both planes come from the sketches' chosen planes, so they follow the rebuild's plane choices."""
    if len(prof.circles) != 1 or any(n not in prof.construction for n in range(len(prof.lines))) or prof.arcs:
        return None
    if prof.plane is None or path.plane is None or path.arcs:
        return None
    (px, py, pn), pt = prof.plane
    (qx, qy, qn), qt = path.plane
    lines = [(n, path.points[a], path.points[b]) for n, (a, b) in enumerate(path.lines) if n not in path.construction]
    if not lines:
        return None
    dot = lambda a, c: sum(p * q for p, q in zip(a, c))  # noqa: E731
    sub = lambda a, c: tuple(p - q for p, q in zip(a, c))  # noqa: E731
    cross = lambda a, c: (a[1] * c[2] - a[2] * c[1], a[2] * c[0] - a[0] * c[2], a[0] * c[1] - a[1] * c[0])  # noqa: E731
    pworld = lambda p: tuple(qt[k] + p[0] * qx[k] + p[1] * qy[k] for k in range(3))  # noqa: E731
    segs3d = [(n, pworld(a), pworld(b)) for n, a, b in lines]
    # the path must lie in the profile's plane: every segment square to the profile's normal
    for _n, a, b in segs3d:
        d = sub(b, a)
        L = math.sqrt(dot(d, d))
        if L < 1e-12 or abs(dot(d, pn)) > 1e-6 * L:
            return None
    # chain the segments end to end (each keeps its curve id)
    chain = [segs3d[0]]
    rest = segs3d[1:]
    while rest:
        end = chain[-1][2]
        nxt = next((s for s in rest if math.dist(s[1], end) < 1e-9 or math.dist(s[2], end) < 1e-9), None)
        if nxt is None:
            return None
        if math.dist(nxt[2], end) < 1e-9:
            nxt = (nxt[0], nxt[2], nxt[1])
        chain.append(nxt)
        rest.remove(nxt)
    ctr, radius = prof.circles[0]
    c3d = tuple(pt[k] + prof.points[ctr][0] * px[k] + prof.points[ctr][1] * py[k] for k in range(3))
    # the sweep starts at the chain end nearest the profile's circle
    if math.dist(chain[-1][2], c3d) < math.dist(chain[0][1], c3d):
        chain = [(n, b, a) for n, a, b in reversed(chain)]
    start, nxt = chain[0][1], chain[0][2]
    d = sub(nxt, start)
    L = math.sqrt(dot(d, d))
    dirv = tuple(c / L for c in d)
    ref = (0.0, 0.0, 1.0) if abs(dirv[2]) < 0.9 else (1.0, 0.0, 0.0)
    x_dir = cross(dirv, ref)
    xn = math.sqrt(dot(x_dir, x_dir))
    x_dir = tuple(c / xn for c in x_dir)
    y_dir = cross(dirv, x_dir)
    off = sub(c3d, start)
    cx, cy = dot(off, x_dir) * 1000, dot(off, y_dir) * 1000
    path_ids = [f"l{n + 1}" for n, _a, _b in chain]
    return ([c * 1000 for c in start], [round(c, 12) for c in x_dir], [round(c, 12) for c in y_dir],
            [round(cx, 9), round(cy, 9)], round(radius * 1000, 9), path_ids)


def profile_loops(sk: Sketch, skip=frozenset()) -> list[list[str]]:
    """The loops to extrude: those nested inside an even number of others (outlines and islands);
    the loops inside them are holes, as SolidWorks extrudes a sketch. Loops using a curve in
    `skip` are left out before the nesting is worked out."""
    loops = [lp for lp in _loops(sk) if not skip.intersection(lp[0])]
    out = []
    for ids, poly in loops:
        # test a point just inside the loop next to one of its edges: a corner can lie on another
        # loop's edge, and the loop's middle can lie in a hole of its own
        probe = poly[0]
        for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
            L = math.hypot(x2 - x1, y2 - y1)
            if L < 1e-9:
                continue
            mx, my, nx, ny = (x1 + x2) / 2, (y1 + y2) / 2, -(y2 - y1) / L, (x2 - x1) / L
            for sgn in (1, -1):
                q = (mx + sgn * nx * 1e-6, my + sgn * ny * 1e-6)
                if _inside(q, poly):
                    probe = q
                    break
            else:
                continue
            break
        depth = sum(1 for ids2, poly2 in loops if ids2 is not ids and _inside(probe, poly2))
        if depth % 2 == 0:
            out.append(ids)
    return out


FLIP_SQUARE = 10000.0   # mm: half the side of the square a flipped cut takes from (past any part)


def extrude_feature(f: Feature, fid: int, sketch_id: int, direction: str, operation: str,
                    loops: list | None = None, to: list | None = None) -> dict:
    direction = "symmetric" if f.mid_plane else direction
    prof = {"type": "curves", "loops": loops} if loops else {"type": "all"}
    if to is not None:    # up to a face (SolidWorks' up to next / up to surface): a point on it
        distance = repr(round(f.depth_mm, 9)) if f.end_type == 5 and f.depth_mm is not None else "0"
        return {"id": fid, "name": f.name, "type": "extrude", "sketch": sketch_id, "suppressed": False,
                "operation": operation, "profiles": prof,
                "extent": {"convention": "total_distance", "direction": direction, "distance": distance, "to": list(to)},
                **({"body_names": [f.name]} if operation == "new_body" else {})}
    return {"id": fid, "name": f.name, "type": "extrude", "sketch": sketch_id, "suppressed": False,
            "operation": operation, "profiles": prof,
            "extent": ({"convention": "total_distance", "direction": direction, "distance": "0", "through_all": True}
                       if f.through_all else
                       {"convention": "total_distance", "direction": direction, "distance": repr(round(f.depth_mm, 9))}),
            **({"body_names": [f.name]} if operation == "new_body" else {})}


def face_sketch(name: str, fid: int, at, body: str) -> dict:
    """A sketch on a flat face of the body, its outline projected from the face (SolidCraft keeps
    the projection and finds it again on every rebuild): an extrude of model edges a SolidWorks
    sketch selects. `at` is (a point on the face, its normal), mm."""
    p, n = at
    a = (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)
    x = (a[1] * n[2] - a[2] * n[1], a[2] * n[0] - a[0] * n[2], a[0] * n[1] - a[1] * n[0])
    ln = math.sqrt(sum(c * c for c in x))
    x = tuple(c / ln for c in x)
    y = (n[1] * x[2] - n[2] * x[1], n[2] * x[0] - n[0] * x[2], n[0] * x[1] - n[1] * x[0])
    return {"id": fid, "name": name, "type": "sketch", "suppressed": False,
            "plane": {"type": "custom", "plane": {"origin": list(p), "x_dir": list(x), "y_dir": list(y)}},
            "sketch": {"points": [{"id": "origin", "pos": [0.0, 0.0], "fixed": True}], "curves": [], "constraints": [],
                       "links": [{"id": "j1", "kind": "project", "source": {"type": "face", "body": body, "at": list(p)}}],
                       "counters": {"j": 1, "l": 0, "p": 0}}}


def design(name: str, feats: list[Feature], choices: dict, planes: dict | None = None,
           constraints: bool = True, fillets: dict | None = None, upto: str | None = None) -> dict:
    """A single-body SolidCraft design from fully decoded features. `choices` gives each extrude's
    (direction, operation) by name; defaults: positive, new body first then join (cut for cuts).
    `upto`: stop after that feature."""
    out, ids, sk_of = [], {}, {}
    nid = 1
    first = True
    selected = {f.profile: f.selected_loops for f in feats if f.profile and f.selected_loops is not None}
    # the face each extrude of model edges is of (chosen in the rebuild), by its sketch
    face_of = {f.profile: (fillets or {}).get("face:" + f.name) for f in feats if f.from_face and f.kind in ("boss", "cut")}

    def pend_tail(out, nid):
        """The design at a feature whose pick the rebuild check makes, plus the sketches after
        it: a sketch makes no solid, so the design still evaluates the same, and the sketches'
        dimensions are delivered rather than counted missing behind the pending feature."""
        have = {g["name"] for g in out}
        for g in feats:
            if g.kind != "sketch" or g.name in have:
                continue
            g.sketch.choice = (planes or {}).get(g.name, 0)
            sk2 = with_centres(g.sketch, choices.get("arcs:" + g.name))
            if g.name in selected:
                sk2 = select_sketch_loops(sk2, selected[g.name])
            if sk2.plane is None:
                continue
            at = face_of.get(g.name)
            body = next((x["body_names"][0] for x in out if x.get("body_names")), None)
            out.append(face_sketch(g.name, nid, at, body) if at and body else sketch_feature(sk2, nid, constraints))
            g.sketch.params = sk2.params
            g.sketch.relations_written = max(g.sketch.relations_written, sk2.relations_written)
            g.sketch.relations_skipped = sk2.relations_skipped
            nid += 1
        return design_tail(name, feats, out, nid)

    for f in feats:
        if f.kind == "sketch":
            f.sketch.choice = (planes or {}).get(f.name, 0)
            sk = with_centres(f.sketch, choices.get("arcs:" + f.name))
            if f.name in selected:
                sk = select_sketch_loops(sk, selected[f.name])
            if sk.plane is None:
                d = pend_tail(out, nid)
                d["pending"] = f.name + " (no sketch plane)"
                return d
            at = face_of.get(f.name)
            body = next((g["body_names"][0] for g in out if g.get("body_names")), None)
            out.append(face_sketch(f.name, nid, at, body) if at and body else sketch_feature(sk, nid, constraints))
            ids[f.name] = nid; sk_of[f.name] = sk
            f.sketch.params = sk.params   # (a copy with an arc turned holds them)
            f.sketch.relations_written = max(f.sketch.relations_written, sk.relations_written)
            f.sketch.relations_skipped = sk.relations_skipped
        elif f.kind in ("boss", "cut"):
            d, op = choices.get(f.name, ("positive", None))
            if op is None:
                op = "new_body" if first else ("cut" if f.kind == "cut" else "join")
            if f.end_type == 5 and "to:" + f.name not in (fillets or {}):
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            # loops the search leaves out (a stray curve reaching past the part)
            skip = frozenset((fillets or {}).get("drop:" + f.name) or ())
            g = extrude_feature(f, nid, ids[f.profile], d, op, profile_loops(sk_of[f.profile], skip),
                                (fillets or {}).get("to:" + f.name))
            if f.kind == "cut" and (fillets or {}).get("flipside:" + f.name):
                # flip side to cut: the profile kept, the rest taken. A square far round the
                # sketch's loops makes them holes in one region, cut instead (SolidCraft has no flip)
                sk_g = next(x for x in out if x["id"] == ids[f.profile])
                sk_g = json.loads(json.dumps(sk_g))
                sk_g["id"], sk_g["name"] = nid, f.name + " outside"
                S = FLIP_SQUARE
                k0 = len(sk_g["sketch"]["points"])
                sk_g["sketch"]["points"] += [{"fixed": True, "id": f"q{n}", "pos": [a * S, b * S]}
                                             for n, (a, b) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1)))]
                nl = sk_g["sketch"]["counters"]["l"]
                sk_g["sketch"]["curves"] += [{"a": k0 + n, "b": k0 + (n + 1) % 4, "construction": False,
                                              "id": f"l{nl + n + 1}", "type": "line"} for n in range(4)]
                sk_g["sketch"]["counters"]["l"] = nl + 4
                out.append(sk_g)
                nid += 1
                # the square's region: its outer loop the square, the sketch's loops its holes
                g["id"], g["sketch"] = nid, sk_g["id"]
                g["profiles"] = {"type": "curves", "loops": [[f"l{nl + n + 1}" for n in range(4)]]}
            span = (fillets or {}).get("span:" + f.name)
            if span is not None:   # a boss through all: as far as the body reaches (verify)
                g["extent"] = {"convention": "total_distance", "direction": d, "distance": repr(round(span, 9))}
            start = (fillets or {}).get("start:" + f.name)
            if start is not None:   # starting at a face of the body so far (verify)
                g["extent"]["start_offset"] = repr(round(start, 9))
            if f.thin_mm:   # a wall along all its sketch's curves, on the side the search chooses
                sk = sk_of[f.profile]
                cur = [f"l{n + 1}" for n in range(len(sk.lines)) if n not in sk.construction] + \
                      [f"a{n + 1}" for n in range(len(sk.arcs))] + [f"c{n + 1}" for n in range(len(sk.circles))]
                g["thin"] = {"curves": cur, "thickness": repr(f.thin_mm),
                             "side": (fillets or {}).get("thin:" + f.name, "center")}
                g["profiles"] = {"type": "all"}
            out.append(g)
            first = False
        elif f.kind in ("revolve", "revcut"):
            sk = sk_of[f.profile]
            axes = revolve_axis_options(sk)
            ai, sign = choices.get(f.name, (0, 1))
            op = "new_body" if first else ("cut" if f.kind == "revcut" else "join")
            out.append({"id": nid, "name": f.name, "type": "revolve", "sketch": ids[f.profile], "suppressed": False,
                        "operation": op, "profiles": {"type": "curves", "loops": profile_loops(sk)},
                        "axis": axes[ai % len(axes)],
                        "angle": repr(round(sign * f.angle_deg, 9)), "convention": "sketch_normal",
                        **({"body_names": [f.name]} if op == "new_body" else {})})
            first = False
        elif f.kind in ("fillet", "chamfer"):
            picked = (fillets or {}).get(f.name)
            if picked is None:      # its edges are found in the design up to here (sw2sc.fillets)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            picked = list({n: (m, n) for m, n in picked}.values())   # an edge two SolidWorks faces share: once
            g = {"id": nid, "name": f.name, "type": f.kind, "suppressed": False,
                 "edges": [list(m) for m, _n in picked], "edge_names": [n for _m, n in picked]}
            if f.kind == "fillet":
                g["tangent_chain"] = False
                g["radius"] = param_name(f.name, "D1")
            else:
                # which face the distance runs along: SolidCraft's `flip`, tried both ways
                g["distance"] = param_name(f.name, "D1")
                if f.chamfer_mm2 is not None:
                    g["distance2"] = param_name(f.name, "D2")
                elif abs(f.chamfer_deg - 45) > 1e-9:
                    g["angle"] = f"{round(f.chamfer_deg, 9)} deg"
                if (fillets or {}).get("flip:" + f.name):
                    g["flip"] = True
            out.append(g)
        elif f.kind == "shell":
            got = (fillets or {}).get("shell:" + f.name)
            if got is None:
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            out.append({"id": nid, "name": f.name, "type": "shell", "suppressed": False,
                        "faces": [list(p) for p in got], "thickness": repr(f.thin_mm)})
        elif f.kind in ("sweep", "sweepcut"):
            swap = (fillets or {}).get("swap:" + f.name, False)
            prof, path = (f.path, f.profile) if swap else (f.profile, f.path)
            psk = sk_of[path]
            path_curves = [f"l{n + 1}" for n in range(len(psk.lines)) if n not in psk.construction] + \
                          [f"a{n + 1}" for n in range(len(psk.arcs))]
            op = "new_body" if first else ("cut" if f.kind == "sweepcut" else "join")
            perp = None
            if f.kind == "sweepcut" and not first:
                try:
                    perp = _sweep_perp_profile(sk_of[prof], psk)
                except Exception:  # noqa: BLE001
                    perp = None
            if perp:
                # the path lies in the profile's plane, which SolidCraft's sweep refuses: sweep a
                # synthetic profile square to the path at its start instead, and the native sweep
                # computes the mitre exactly
                origin, x_dir, y_dir, (cx, cy), rad, path_ids = perp
                on_origin = abs(cx) < 1e-9 and abs(cy) < 1e-9
                pts = [{"fixed": True, "id": "origin", "pos": [0.0, 0.0]}]
                if not on_origin:
                    pts.append({"fixed": False, "id": "p1", "pos": [cx, cy]})
                out.append({"id": nid, "name": f.name + " profile", "type": "sketch", "suppressed": False,
                            "plane": {"type": "custom", "plane": {"origin": origin, "x_dir": x_dir, "y_dir": y_dir}},
                            "sketch": {"constraints": [], "points": pts,
                                       "curves": [{"c": 0 if on_origin else 1, "construction": False, "id": "c1", "r": rad, "type": "circle"}]}})
                prof_id = nid
                nid += 1
                out.append({"id": nid, "name": f.name, "type": "sweep", "suppressed": False, "sketch": prof_id,
                            "profiles": {"type": "curves", "loops": [["c1"]]},
                            "path_sketch": ids[path], "path": path_ids, "operation": op})
            else:
                out.append({"id": nid, "name": f.name, "type": "sweep", "suppressed": False, "sketch": ids[prof],
                            "profiles": {"type": "curves", "loops": profile_loops(sk_of[prof])} if profile_loops(sk_of[prof]) else {"type": "all"},
                            "path_sketch": ids[path], "path": path_curves, "operation": op,
                            **({"body_names": [f.name]} if op == "new_body" else {})})
            first = False
        elif f.kind == "move":
            # the part's body moved as SolidWorks moved it (rotation, then translation)
            body = next((x["body_names"][0] for x in out if x.get("body_names")), None)
            rotation = f.rotation or ((1, 0, 0), (0, 1, 0), (0, 0, 1))
            t = f.translate or (0, 0, 0)
            if any(abs(rotation[k][c] - (k == c)) > 1e-9 for k in range(3) for c in range(3)):
                out.append({"id": nid, "name": f.name, "type": "move", "suppressed": False,
                            "bodies": [body] if body else [],
                            "matrix": [[float(x) for x in rotation[0]] + [float(t[0])],
                                       [float(x) for x in rotation[1]] + [float(t[1])],
                                       [float(x) for x in rotation[2]] + [float(t[2])], [0.0, 0.0, 0.0, 1.0]]})
            else:
                out.append({"id": nid, "name": f.name, "type": "move", "suppressed": False,
                            "bodies": [body] if body else [], "translate": [repr(round(x, 9)) for x in t]})
        elif f.kind == "scale":
            got = (fillets or {}).get("scale:" + f.name)
            if got is None:        # the point it scales about is chosen in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            body = next((x["body_names"][0] for x in out if x.get("body_names")), None)
            sx, sy, sz = f.scale
            g = {"id": nid, "name": f.name, "type": "scale", "suppressed": False,
                 "bodies": [body] if body else [], "origin": list(got)}
            if abs(sx - sy) < 1e-12 and abs(sx - sz) < 1e-12:
                g["factor"] = repr(sx)
            else:
                g["factors"] = [repr(sx), repr(sy), repr(sz)]
            out.append(g)
        elif f.kind == "dome":
            got = (fillets or {}).get("dome:" + f.name)
            if got is None:        # the circular face it sits on is chosen in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            # SolidCraft has no dome feature; it makes domes as a revolve of an arc (its button
            # heads do): a quarter profile on a plane through the face's axis, turned about it
            c, n, r = got
            h = f.dome_mm
            u = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
            dot = sum(p * q for p, q in zip(u, n))
            u = [p - dot * q for p, q in zip(u, n)]
            ln = sum(x * x for x in u) ** 0.5
            u = [x / ln for x in u]
            big = (r * r + h * h) / (2 * h)
            pts = [{"fixed": True, "id": "origin", "pos": [0.0, 0.0]}, {"fixed": False, "id": "rim", "pos": [r, 0.0]},
                   {"fixed": False, "id": "apex", "pos": [0.0, h]}, {"fixed": False, "id": "ctr", "pos": [0.0, h - big]}]
            curves = [{"a": 0, "b": 1, "construction": False, "id": "l1", "type": "line"},
                      {"a": 1, "b": 2, "c": 3, "construction": False, "id": "a1", "type": "arc"},
                      {"a": 2, "b": 0, "construction": False, "id": "l2", "type": "line"}]
            out.append({"id": nid, "name": f.name + " profile", "type": "sketch", "suppressed": False,
                        "plane": {"type": "custom", "plane": {"origin": list(c), "x_dir": u, "y_dir": list(n)}},
                        "sketch": {"constraints": [], "curves": curves, "points": pts,
                                   "counters": {"a": 1, "c": 0, "k": 0, "l": 2}}})
            nid += 1
            out.append({"id": nid, "name": f.name, "type": "revolve", "sketch": nid - 1, "suppressed": False,
                        "operation": "join", "profiles": {"type": "curves", "loops": [["l1", "a1", "l2"]]},
                        "axis": {"type": "sketch_line", "curve": "l2"}, "angle": "360", "convention": "sketch_normal"})
        elif f.kind == "rib":
            # its free-edge chain on its mid plane, then SolidCraft's rib (ported from cadkit-kernel
            # crates/ck-swedit/src/rib.rs, MIT OR Apache-2.0): the wall fills from the chain to the
            # body; which side, and whether the ends run on, is chosen in the rebuild (verify)
            flip, extend = (fillets or {}).get("rib:" + f.name, (False, True))
            ch = f.rib["chain"]
            pts = [{"fixed": False, "id": f"p{k}", "pos": [round(u, 9), round(v, 9)]} for k, (u, v) in enumerate(ch)]
            curves = [{"a": k, "b": k + 1, "construction": False, "id": f"l{k + 1}", "type": "line"} for k in range(len(ch) - 1)]
            out.append({"id": nid, "name": f.name + " profile", "type": "sketch", "suppressed": False,
                        "plane": {"type": "custom", "plane": {"origin": f.rib["origin"], "x_dir": f.rib["x"], "y_dir": f.rib["y"]}},
                        "sketch": {"constraints": [], "curves": curves, "points": pts,
                                   "counters": {"a": 0, "c": 0, "k": 0, "l": len(curves)}}})
            nid += 1
            g = {"id": nid, "name": f.name, "type": "rib", "sketch": nid - 1, "suppressed": False,
                 "curves": [c["id"] for c in curves], "thickness": repr(round(f.thin_mm, 9))}
            if flip:
                g["flip"] = True
            if extend:
                g["extend"] = True
            out.append(g)
        elif f.kind == "pattern":
            got = (fillets or {}).get("pattern:" + f.name)
            if got is None:        # its direction or axis and what it repeats are chosen (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            pat, what = got
            by_name = {x["name"]: x["id"] for x in out}
            out.append({"id": nid, "name": f.name, "type": "pattern", "suppressed": False,
                        "features": [by_name[n] for n in what if n in by_name], "pattern": pat})
        elif f.kind == "thread":
            got = (fillets or {}).get("thread:" + f.name)
            if got is None:        # its face and start are chosen in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            face, start = got
            t = f.thread
            out.append({"id": nid, "name": f.name, "type": "thread", "suppressed": False, "face": list(face),
                        "from": list(start), "designation": f"M{t['diameter']:g}x{t['pitch']:g}",
                        **({"length": repr(t["length"])} if "length" in t else {}),
                        "modeled": True, "continuous_flanks": True})
        elif f.kind == "mirror":
            got = (fillets or {}).get("mirror:" + f.name)
            if got is None:        # its plane and what it mirrors are chosen in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            plane, what = got
            g = {"id": nid, "name": f.name, "type": "mirror", "suppressed": False, "plane": {"type": "custom", "plane": plane}}
            if what == "body":     # the body so far, mirrored and joined
                body = next((x["body_names"][0] for x in out if x.get("body_names")), None)
                g.update({"features": [], "bodies": [body] if body else [], "combine": True})
            else:                  # these features replayed on the other side
                by_name = {x["name"]: x["id"] for x in out}
                g["features"] = [by_name[n] for n in what if n in by_name]
            out.append(g)
        elif f.kind == "split":
            got = (fillets or {}).get("split:" + f.name)
            if got is None:        # its tool and the piece it keeps are chosen in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            tool, keep = got
            body = next((x["body_names"][0] for x in out if x.get("body_names")), None)
            g = {"id": nid, "name": f.name, "type": "split", "suppressed": False, "body": body,
                 "plane": {"type": "origin", "name": "XY"}}
            if "line" in tool:     # a straight line of the sketch before it
                g.update({"sketch": ids[f.profile], "line": tool["line"]})
            else:
                g["plane"] = {"type": "custom", "plane": tool["plane"]}
            out.append(g)
            if keep is not None:   # the other piece removed (SolidCraft names it "<body> (1)")
                nid += 1
                gone = body + " (1)" if keep == 0 else body
                out.append({"id": nid, "name": f.name + " (removed)", "type": "remove", "suppressed": False,
                            "bodies": [gone]})
        elif f.kind == "surfcut":
            # the cutting sheets imported (the first under the boundary surface's name where it
            # made it), the solid split by each in turn; the pieces all stay — the delete body
            # feature after it removes what SolidWorks removed
            at = next(i for i, y in enumerate(feats) if y is f)
            imp_nm = next((x.name for x in reversed(feats[:at]) if x.cls == "moNetBlend_c"),
                          None) or f.name + " surface"
            body = next((x["body_names"][0] for x in out if x.get("body_names")), None)
            for k, (txt, pt) in enumerate(f.sheets):
                nm_k = imp_nm if k == 0 else f"{imp_nm} ({k + 1})"
                out.append({"id": nid, "name": nm_k, "type": "import", "suppressed": False,
                            "file": nm_k + ".step", "step": txt})
                nid += 1
                out.append({"id": nid, "name": f.name if k == 0 else f"{f.name} ({k + 1})",
                            "type": "split", "suppressed": False, "body": body,
                            "plane": {"type": "origin", "name": "XY"},
                            "tool": {"body": nm_k, "point": list(pt)}})
                nid += 1
            nid -= 1   # the shared increment below counts the last one
        elif f.kind == "deletebody":
            gone = (fillets or {}).get("deletebody:" + f.name)
            if gone is None:       # the body it removed is chosen in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            out.append({"id": nid, "name": f.name, "type": "remove", "suppressed": False,
                        "bodies": gone if isinstance(gone, list) else [gone]})
        elif f.kind == "hole":
            through, flip = (fillets or {}).get("hole:" + f.name, (False, False))
            h = f.hole
            if f.points3d:
                # one SolidCraft hole per 3D placement point (the face isn't a sketch plane),
                # each on the axis the part's own solid gives it (_hole_point_axes)
                for k, (pt, a) in enumerate(f.hole_axes):
                    g = {"id": nid, "name": f.name if not k else f"{f.name} ({k + 1})", "type": "hole",
                         "suppressed": False, "diameter": param_name(f.name, "diameter"),
                         "direction": [-c for c in a] if flip else list(a),
                         "position": [c * 1000 for c in pt]}
                    if "depth" in h and not through:
                        g["depth"] = param_name(f.name, "depth")
                    if "cs_diameter" in h:
                        g["hole"] = {"type": "countersink", "cs_diameter": param_name(f.name, "cs_diameter"),
                                     "cs_angle": f"{h.get('cs_angle', 90)} deg"}
                    elif "cb_diameter" in h:
                        g["hole"] = {"type": "counterbore", "cb_diameter": param_name(f.name, "cb_diameter"),
                                     "cb_depth": param_name(f.name, "cb_depth")}
                    elif "tip_angle" in h and "depth" in g:
                        g["hole"] = {"type": "drilled", "tip_angle": f"{h['tip_angle']} deg"}
                    out.append(g)
                    nid += 1
                nid -= 1   # the shared increment below counts the last one
            else:
                sk = sk_of[f.profile]
                (_x, _y, nrm), t = sk.plane
                pids = [p for p in sorted(sk.points) if not (p == 1 and max(map(abs, sk.points[p])) < 1e-12)]
                # the hole points are the sketch's own points, not the ends or centres of curves
                # drawn in it (construction to place them)
                on_curve = {q for ln in sk.lines for q in ln} | {q for a in sk.arcs for q in a} | {c for c, _r in sk.circles}
                pids = [p for p in pids if p not in on_curve] or pids
                chosen = (fillets or {}).get("holepts:" + f.name)
                if chosen:
                    pids = [p for p in pids if p in chosen] or pids
                # its only point the sketch's origin (a hole on a part's axis): SolidCraft's fixed origin point
                origin_only = not pids and 1 in sk.points
                g = {"id": nid, "name": f.name, "type": "hole", "suppressed": False,
                     "diameter": param_name(f.name, "diameter"),
                     "direction": [-c for c in nrm],
                     "position": [t[k] * 1000 + sk.points[pids[0]][0] * 1000 * sk.plane[0][0][k] +
                                  sk.points[pids[0]][1] * 1000 * sk.plane[0][1][k] for k in range(3)] if pids else
                     ([t[k] * 1000 for k in range(3)] if origin_only else [0, 0, 0]),
                     "points": {"sketch": ids[f.profile], "ids": [f"p{p}" for p in pids] or (["origin"] if origin_only else []),
                                **({"flip": True} if flip else {})}}
                if "depth" in h and not through:
                    g["depth"] = param_name(f.name, "depth")
                if "cs_diameter" in h:
                    g["hole"] = {"type": "countersink", "cs_diameter": param_name(f.name, "cs_diameter"),
                                 "cs_angle": f"{h.get('cs_angle', 90)} deg"}
                elif "cb_diameter" in h:
                    g["hole"] = {"type": "counterbore", "cb_diameter": param_name(f.name, "cb_diameter"),
                                 "cb_depth": param_name(f.name, "cb_depth")}
                elif "tip_angle" in h and "depth" in g:
                    g["hole"] = {"type": "drilled", "tip_angle": f"{h['tip_angle']} deg"}
                out.append(g)
        elif f.kind == "import":
            # the body as it was imported, the features after it built on it
            if f.import_step is None and f.import_body:
                from . import geometry
                f.import_step = geometry.body_step(f.import_body, f.name) or ""
            out.append({"id": nid, "name": f.name, "type": "import", "suppressed": False,
                        "file": f.name + ".step", "step": f.import_step or ""})
            first = False
        elif f.kind in ("draft", "moveface"):
            got = (fillets or {}).get(f.kind + ":" + f.name)
            if got is None:        # its faces (a draft's neutral plane and pull) are found in the design so far (verify)
                d = pend_tail(out, nid)
                d["pending"] = f.name
                return d
            if f.kind == "draft":
                faces, origin, pull = got
                a = [1.0, 0.0, 0.0] if abs(pull[0]) < 0.9 else [0.0, 1.0, 0.0]
                dot = sum(p * q for p, q in zip(a, pull))
                x = [p - dot * q for p, q in zip(a, pull)]
                ln = sum(c * c for c in x) ** 0.5
                x = [c / ln for c in x]
                y = [pull[1] * x[2] - pull[2] * x[1], pull[2] * x[0] - pull[0] * x[2], pull[0] * x[1] - pull[1] * x[0]]
                out.append({"id": nid, "name": f.name, "type": "draft", "suppressed": False,
                            "faces": [list(p) for p in faces], "angle": param_name(f.name, "D1"),
                            "neutral": {"type": "custom", "plane": {"origin": list(origin), "x_dir": x, "y_dir": y}},
                            "pull": list(pull)})
            else:
                faces, sign = got
                out.append({"id": nid, "name": f.name, "type": "offset_face", "suppressed": False,
                            "faces": [list(p) for p in faces],
                            "distance": param_name(f.name, "D1") if sign > 0 else "-" + param_name(f.name, "D1")})
        elif f.kind == "plane":
            (x, y, _n), t = f.frame
            base = {"type": "custom", "plane": {"origin": [c * 1000 for c in t], "x_dir": list(x), "y_dir": list(y)}}
            out.append({"id": nid, "name": f.name, "type": "construction_plane", "suppressed": False,
                        "plane": {"type": "offset", "base": base, "distance": "0"}})
        nid += 1
        if f.name == upto:
            break
    return design_tail(name, feats, out, nid)


def design_tail(name: str, feats: list[Feature], out: list, nid: int) -> dict:
    """The design from its features: the model parameters the sketches' dimensions, the
    extrudes' depths and the fillets' radii drive."""
    written = {g["name"] for g in out}
    params = [p for f in feats if f.kind == "sketch" and f.name in written for p in f.sketch.params]
    params += [{"name": param_name(f.name, "D1"), "expr": repr(round(f.radius_mm, 9)), "model": True, "unit": "mm"}
               for f in feats if f.kind in ("fillet", "chamfer") and f.name in written]
    params += [{"name": param_name(f.name, "D1"), "expr": f"{round(f.draft_deg, 9)} deg", "model": True, "unit": "deg"}
               for f in feats if f.kind == "draft" and f.name in written]
    params += [{"name": param_name(f.name, "D1"), "expr": repr(round(f.move_mm, 9)), "model": True, "unit": "mm"}
               for f in feats if f.kind == "moveface" and f.name in written]
    params += [{"name": param_name(f.name, "D2"), "expr": repr(round(f.chamfer_mm2, 9)), "model": True, "unit": "mm"}
               for f in feats if f.kind == "chamfer" and f.chamfer_mm2 is not None and f.name in written]
    params += [{"name": param_name(f.name, k), "expr": repr(v), "model": True, "unit": "mm"}
               for f in feats if f.kind == "hole" and f.name in written for k, v in f.hole.items()
               if k in ("diameter", "depth", "cs_diameter", "cb_diameter", "cb_depth")]
    for g in out:  # each extrude's depth as a model parameter, named after SolidWorks' D1@<feature>
        ext = g.get("extent") if g.get("type") == "extrude" else None
        if ext and not ext.get("through_all"):
            pname = param_name(g["name"], "D1")
            params.append({"name": pname, "expr": ext["distance"], "model": True, "unit": "mm"})
            ext["distance"] = pname
    return {"format": "solidcraft/55", "name": name, "units": "mm", "params": params, "features": out, "next_id": nid}


# the plane readers live in planes.py; imported here, after this module is defined, so
# planes.py can import the stream helpers above without a cycle
from .planes import (_plane_record, _plane_frames, _standard_planes_by_name, _face_frame_at, _face_candidates, _face_plane, _plane_before, _plane_from_ref, _Ref, _plane_refs, _origin_normal_plane, _plane_inside, _sketch_plane)  # noqa: E402


# the saved-solid evidence pass lives in solidevidence.py; imported here, after this module
# is defined, so solidevidence.py can import the helpers above without a cycle
from .solidevidence import (_absorb_surface_inputs, _cut_sheet, _ribs, _rib_from_faces, _face_points, _hole_planes, _hole_point_axes, _saved_circular_edges, _correct_sketch_from_saved, _select_boss_loops, _correct_repeated_sketches, _shared_sketches, _face_edge_points, _tagged_faces)  # noqa: E402


# the sketch readers live in sketchread.py; imported here, after this module is defined, so
# sketchread.py can import the classes and helpers above without a cycle
from .sketchread import (_BOSS_TYPES, _CUT_TYPES, _DIM_CLASSES, _FACE_REF, _GROUP_HEAD, _HANDLE, _KW_TYPES, _ORIGIN_NAMES, _REL_HEAD, _RESULT, _SEGMENT, _UNITS, _alternative_centres, _attachment_lines, _centres_from_relations, _chain_points, _class_tags, _curves_from_records, _depth, _dimension_handles, _dimensioned_circles, _edge_groups, _edge_refs, _end_type, _entities, _fid, _handle_tags_file, _kw_angle, _kw_features, _kw_length, _kw_sketch_dimensions, _param_value, _parameter_records, _read_dimensions, _read_relations, _read_segments, _read_sketch, _read_sketch_once, _recover, _recover_attachment_lines, _recover_axis_operands, _recover_dimension_circles, _recover_dimension_lines, _recover_radius_dimensions, _recover_relation_lines, _region_curves, _sketch_unit, _tangent_centres, select_sketch_loops, with_centres)  # noqa: E402,F401
