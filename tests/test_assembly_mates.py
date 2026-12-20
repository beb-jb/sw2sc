"""Synthetic assembly mate and component-pattern checks."""
import math
import struct
import unittest

from sw2sc import assembly_mates as joints, assembly_patterns as patterns, mates
from sw2sc.assembly_eval import same_placements
from sw2sc.assembly_math import IDENTITY, compose, local, occurrence_for, world


def transform(x=0., y=0., z=0., angle=0.):
    c, s = math.cos(angle), math.sin(angle)
    return [[c, s, 0., 0.], [-s, c, 0., 0.], [0., 0., 1., 0.], [x, y, z, 1.]]


def occurrence(i, t, parent=0, cid=20):
    return dict(id=i, component=cid, parent=parent, name=f"part:{i}", transform=t, grounded=True)


def entity(part, p=(0., 0., 0.), d=(0., 0., 1.), kind="plane", face=None, radius=None):
    return mates.Entity(kind, part, face, p, d, radius)


def mate(kind, ents, value=None, instances=()):
    return mates.Mate(kind, "Joint", ents, [], list(instances), value)


def design(occs):
    return dict(format="solidcraft/28", next_id=100, occurrences=occs, features=[], params=[])


def keyword(kind="Local Linear Pattern", **dims):
    dims = "".join(f'<Dimension Name="{k}">{v}</Dimension>' for k, v in dims.items())
    return f'<root><Feature Name="Pattern" Type="{kind}">{dims}</Feature></root>'


class Check:
    def __init__(self, reject=None):
        self.reject = reject or (lambda d: False)

    def evaluate(self, d):
        x = 1. if self.reject(d) else 0.
        return dict(errors=[], lo=[x, 0., 0.], hi=[1., 1., 1.], com=[x, 0., 0.],
                    coms=[[x, 0., 0.]], boxes=[[x, 0., 0., 1., 1., 1.]])

    def faces(self, d):
        return []

    def geometry(self, d, kind):
        return []


class MateTests(unittest.TestCase):
    def setUp(self):
        self.occs = [occurrence(1, transform()), occurrence(2, transform())]
        self.a = entity("part-1@root")
        self.b = entity("part-2@root", d=(0., 0., -1.))

    def test_frame_roundtrip_and_nested_resolution(self):
        a, b = transform(2, 3, 4, .6), transform(5, 6, 7, -.2)
        p = (1., 2., 3.)
        for x, y in zip(world(compose(a, b), p, True), world(a, world(b, p, True), True)):
            self.assertAlmostEqual(x, y)
        for x, y in zip(local(a, world(a, p, True), True), p):
            self.assertAlmostEqual(x, y)
        nested = [occurrence(1, a, cid=20), occurrence(2, b, parent=20, cid=30)]
        self.assertEqual([o["id"] for o in occurrence_for(nested, "part-1@root/part-2@sub")], [1, 2])
        self.assertIsNone(occurrence_for(nested, "part-bad@root"))

    def test_supported_joint_kinds_and_rejected_unsolved_sides(self):
        for kind, expected in (("Coincident", "planar"), ("Parallel", "parallel"), ("Distance", "planar")):
            result, why = joints.make_joint(mate(kind, [self.a, self.b], 0.), self.occs, 100, lambda _: [], lambda _: [])
            self.assertIsNone(why)
            self.assertEqual(result[0]["kind"], expected)
        bad = entity("part-2@root", p=(0., 0., 3.))
        result, why = joints.make_joint(mate("Coincident", [self.a, bad]), self.occs, 100, lambda _: [], lambda _: [])
        self.assertIsNone(result)
        self.assertTrue(why)
        axis_a = entity("part-1@root", kind="cylinder", radius=2.)
        axis_b = entity("part-2@root", kind="cylinder", radius=3.)
        result, _ = joints.make_joint(mate("Concentric", [axis_a, axis_b]), self.occs, 100, lambda _: [], lambda _: [])
        self.assertEqual(result[0]["kind"], "cylindrical")
        result, _ = joints.make_joint(mate("Lock", [], instances=["part-1@root", "part-2@root"]),
                                      self.occs, 100, lambda _: [], lambda _: [])
        self.assertEqual(result[0]["kind"], "rigid")

    def test_slot_and_axis_plane(self):
        pin = entity("part-2@root", kind="cylinder", radius=2.)
        wall = entity("part-1@root", d=(1., 0., 0.))
        for kind, expected in (("Slot", "pin_slot"), ("Coincident", "line_on_plane")):
            result, why = joints.make_joint(mate(kind, [pin, wall]), self.occs, 100, lambda _: [], lambda _: [])
            self.assertIsNone(why)
            self.assertEqual(result[0]["kind"], expected)
        result, _ = joints.make_joint(mate("Slot", [pin, self.a]), self.occs, 100, lambda _: [], lambda _: [])
        self.assertIsNone(result)

    def test_checked_joints_do_not_move_parts(self):
        d = design(self.occs)
        m = mate("Coincident", [self.a, self.b])
        count, _ = joints.add_joints([m], d, Check())
        self.assertEqual(count, 1)
        self.assertEqual([o["grounded"] for o in d["occurrences"]], [True, False])
        self.assertEqual(d["assembly"]["joints"][0]["kind"], "planar")
        d = design(self.occs)
        count, skipped = joints.add_joints([m], d, Check(lambda x: bool((x.get("assembly") or {}).get("joints"))))
        self.assertEqual(count, 0)
        self.assertEqual(len(skipped), 1)
        self.assertNotIn("assembly", d)

    def test_outer_boundary_centre_ignores_holes(self):
        face = dict(name="face", plane_normal=[0., 0., 1.], centroid=[2., 2., 0.])
        def edge(a, b):
            return dict(name="face|other", start=a, end=b, mid=[(x+y)/2 for x, y in zip(a, b)])
        outer = [[0, 0, 0], [6, 0, 0], [6, 4, 0], [0, 4, 0]]
        inner = [[1, 1, 0], [2, 1, 0], [2, 2, 0], [1, 2, 0]]
        edges = [edge(p, ring[(i+1) % 4]) for ring in (outer, inner) for i, p in enumerate(ring)]
        for a, b in zip(joints.outer_centre(face, edges), (3., 2., 0.)):
            self.assertAlmostEqual(a, b)

    def test_stream_text_and_class_mapping(self):
        def txt(s):
            return b"\xff\xfe\xff" + bytes([len(s)]) + s.encode("utf-16le")
        def cls(s):
            return b"\xff\xff\x01\x00" + struct.pack("<H", len(s)) + s.encode("ascii")
        stream = cls("moMateCoincident") + b"\x01\x80" + txt("Coincident1")
        stream += txt("part-1@root") + txt("moFromSktEntSurfIdRep_c")
        stream += cls("moAbsoluteRefPlnData_c") + struct.pack("<6d", 0., 0., .02, 0., 0., 1.)
        result = mates.read_stream(stream)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].kind, "Coincident")
        self.assertEqual(result[0].entities[0].point, (0., 0., 20.))
        self.assertEqual(result[0].entities[0].component, "part-1@root")


class PatternTests(unittest.TestCase):
    def test_linear_grid_and_rejection(self):
        occs = [occurrence(i+1, transform(x=10*(i % 3), y=20*(i//3))) for i in range(6)]
        xml = keyword(D1=3, D2=2, D3=10, D4=20)
        d = design(occs)
        taken, skipped = patterns.add_patterns(xml, [], d, Check())
        self.assertEqual(taken, ["Pattern"])
        self.assertFalse(skipped)
        self.assertEqual(d["features"][0]["pattern"]["count2"], "Pattern_D2")
        self.assertEqual(sum(not o["grounded"] for o in d["occurrences"]), 5)
        d = design(occs)
        taken, skipped = patterns.add_patterns(xml, [], d, Check(lambda x: any(f["type"] == "pattern" for f in x["features"])))
        self.assertFalse(taken)
        self.assertEqual(len(skipped), 1)
        self.assertTrue(all(o["grounded"] for o in d["occurrences"]))

    def test_circular_and_no_false_pattern_for_wrong_rotation(self):
        occs = [occurrence(i+1, transform(10*math.cos(i*math.pi/2), 10*math.sin(i*math.pi/2), angle=i*math.pi/2))
                for i in range(4)]
        d = design(occs)
        taken, _ = patterns.add_patterns(keyword("Local Circular Pattern", D1=4, D2=90), [], d, Check())
        self.assertEqual(taken, ["Pattern"])
        self.assertEqual(d["features"][0]["pattern"]["type"], "circular")
        occs[2]["transform"] = transform(-10, 0)
        self.assertIsNone(patterns.find_ring(occs, 4, 90, lambda _: True, lambda _: True))

    def test_missing_measurement_and_excessive_count_are_rejected(self):
        self.assertFalse(same_placements(None, None))
        self.assertIsNone(patterns.find_grid([], 1001, 1, 1, 0, lambda _: True, lambda _: True))
        self.assertIsNone(patterns.find_ring([], 2, 180, lambda _: True, lambda _: True))


if __name__ == "__main__":
    unittest.main()
