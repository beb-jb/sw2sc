import struct
import unittest
from types import SimpleNamespace

from sw2sc import features  # initialise the reader modules
from sw2sc.sketchread import _legacy_dimension_lines, _legacy_dimension_points


class LegacyDimensionPoints(unittest.TestCase):
    def setUp(self):
        self.data = (b'prefix' + struct.pack('<HH4sHH4s', 0x8228, 0, b'\xff' * 4,
                                              0x8228, 1, b'\xff' * 4)
                     + bytes.fromhex('01000100010000000000'))
        self.tags = {0x8228: 'sgPointHandle'}
        self.raw = [('P', 7, 0.0, 0.0, True), ('P', 11, 0.003, 0.004, True)]
        self.order = [7, 11]
        self.points = {7: (0.0, 0.0), 11: (0.003, 0.004)}

    def read(self, cls, value, end=None):
        return _legacy_dimension_points(self.data, self.tags, 0, end or len(self.data),
                                        self.raw, self.order, self.points, cls, value)

    def test_point_records_and_measure_must_agree(self):
        self.assertEqual(self.read('sgPntPntDist', 0.005), [('sgPointHandle', 0), ('sgPointHandle', 1)])
        self.assertEqual(self.read('sgPntPntHorDist', 0.003), [('sgPointHandle', 0), ('sgPointHandle', 1)])
        self.assertEqual(self.read('sgPntPntVertDist', 0.004), [('sgPointHandle', 0), ('sgPointHandle', 1)])
        self.assertEqual(self.read('sgPntPntDist', 0.004), [])

    def test_requires_known_tags_located_points_and_complete_trailer(self):
        self.assertEqual(self.read('sgPntPntDist', 0.005, len(self.data) - 1), [])
        self.tags[0x8228] = 'sgLineHandle'
        self.assertEqual(self.read('sgPntPntDist', 0.005), [])
        self.tags[0x8228] = 'sgPointHandle'
        self.raw[1] = ('P', 11, 0.003, 0.004, False)
        self.assertEqual(self.read('sgPntPntDist', 0.005), [])
        self.raw[1] = ('P', 11, 0.003, 0.004, True)
        self.points[11] = (0.003, 0.005)
        self.assertEqual(self.read('sgPntPntDist', 0.005), [])

    def test_line_references_require_one_measured_pair(self):
        tags = {0x8228: 'sgPointHandle', 0x8231: 'sgLineHandle'}
        sk = SimpleNamespace(
            points={1: (0., 0.), 2: (1., 0.), 3: (0., .005), 4: (1., .005)},
            lines=[(1, 2), (3, 4)], curve_of={('line', 1): 'l1', ('line', 3): 'l2'})
        def record(a, b):
            return (struct.pack('<HH4sHH4s', *a, b'\xff'*4, *b, b'\xff'*4)
                    + bytes.fromhex('01000100010000000000'))
        raw = [('P', 1, 0., 0., True)]
        data = record((0x8231, 0), (0x8231, 2))
        self.assertEqual(_legacy_dimension_lines(data, tags, 0, len(data), raw, [1], sk, 'sgLLDist', .005),
                         [('sgLineHandle', 1), ('sgLineHandle', 3)])
        data = record((0x8228, 0), (0x8231, 2))
        self.assertEqual(_legacy_dimension_lines(data, tags, 0, len(data), raw, [1], sk, 'sgPntLineDist', .005),
                         [('sgPointHandle', 0), ('sgLineHandle', 3)])
        self.assertEqual(_legacy_dimension_lines(data, tags, 0, len(data), raw, [1], sk, 'sgPntLineDist', .004), [])
        sk.points.update({5: (0., -.005), 6: (1., -.005)})
        sk.lines.append((5, 6))
        sk.curve_of[('line', 2)] = 'l3'
        self.assertEqual(_legacy_dimension_lines(data, tags, 0, len(data), raw, [1], sk, 'sgPntLineDist', .005), [])
