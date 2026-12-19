"""End references are projected in model space and checked as normal rebuilds."""
import struct
import unittest

from sw2sc import archive
from sw2sc.endrefs import read_end_reference, target_spans
from sw2sc.features import Feature, Sketch


XY = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
XZ = ((1., 0., 0.), (0., 0., -1.), (0., 1., 0.))


def sketch_feature(name, fid, axes, origin, points=None):
    s = Sketch(name, 0)
    s.add_plane((axes, origin), "test")
    s.points = points or {}
    f = Feature("sketch", name, 0, "test", sketch=s)
    f.fid = fid
    return f


class EndReferenceTests(unittest.TestCase):
    def test_point_is_projected_from_its_own_sketch(self):
        source = sketch_feature("reference", 12, XY, (0., 0., 0.), {7: (0., .03)})
        profile = sketch_feature("profile", 20, XZ, (0., .01, 0.))
        boss = Feature("boss", "boss", 0, "test", profile="profile", end_type=3, end_point=(12, 7))
        self.assertAlmostEqual(target_spans(boss, [source, profile, boss], {})[0][1], 20.)
        boss.end_point = (12, 8)
        self.assertEqual(target_spans(boss, [source, profile, boss], {}), [])

    def test_parallel_plane_and_offset(self):
        profile = sketch_feature("profile", 20, XZ, (0., .01, 0.))
        # Translation expressed in the reference plane's own axes.
        axes = ((1., 0., 0.), (0., 0., 1.), (0., -1., 0.))
        boss = Feature("boss", "boss", 0, "test", profile="profile", end_type=5,
                       depth_mm=5., end_plane=(axes, (0., 0., -.035)))
        spans = target_spans(boss, [profile, boss], {})
        self.assertTrue(any(d == "positive" and abs(s - 20.) < 1e-8 for d, s in spans))
        self.assertTrue(any(d == "positive" and abs(s - 30.) < 1e-8 for d, s in spans))
        boss.end_plane = (XY, (0., 0., .035))
        self.assertEqual(target_spans(boss, [profile, boss], {}), [])

    def test_point_handle_requires_matching_local_ids(self):
        b = bytearray(260)
        records = [archive.Record(0, 0, "feature", False),
                   archive.Record(10, 1, "moEndSpec_c", False),
                   archive.Record(20, 2, "moPointRef_w", False),
                   archive.Record(30, 3, "moCompSketchEntHandle_c", False),
                   archive.Record(120, 4, "sgPointHandle", False)]
        struct.pack_into("<H", b, 34, 2)
        struct.pack_into("<I", b, 32 + 81, 12)
        b[122:128] = bytes.fromhex("00 00 ff ff ff ff")
        struct.pack_into("<II", b, 132, 7, 7)
        self.assertEqual(read_end_reference(b, records, 0, len(b), {}), (None, (12, 7)))
        struct.pack_into("<I", b, 136, 8)
        self.assertEqual(read_end_reference(b, records, 0, len(b), {}), (None, None))


if __name__ == "__main__":
    unittest.main()
