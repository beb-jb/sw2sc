import struct
import unittest
from sw2sc import features


def ref(tag, fid, value, next_value=0):
    return struct.pack("<HHHHIIII", tag, 0, 0x8020, 0, fid, 0, value, next_value)


class VariableEdges(unittest.TestCase):
    def test_radius_points_require_matching_value_and_repeated_point(self):
        name = b"\xff\xfe\xff\x02" + "D0".encode("utf-16le")
        payload = bytearray(101)
        payload[8:12] = b"\xff" * 4
        payload[16:22] = b"\xff\xfe\xff\0\0\0"
        struct.pack_into("<d", payload, 22, 0.0125)
        struct.pack_into("<3d", payload, 53, 0.1, -0.2, 0.3)
        struct.pack_into("<3d", payload, 77, 0.1, -0.2, 0.3)
        data = name + payload
        self.assertEqual(features._variable_radius_points(data, 0, len(data), [("D0", 12.5)]),
                         [("D0", (0.1, -0.2, 0.3))])
        self.assertEqual(features._variable_radius_points(data, 0, len(data), [("D0", 13)]), [])
        self.assertEqual(features._variable_radius_points(data, 0, len(data) - 1, [("D0", 12.5)]), [])
        self.assertEqual(features._variable_radius_points(data + data, 0, 2 * len(data), [("D0", 12.5)]), [])

    def test_requires_each_own_face_and_two_selected_faces(self):
        data = (ref(0x8012, 10, 2) + ref(0x8010, 11, 4, 100) + ref(0x8011, 12, 0)
                + ref(0x8012, 10, 1) + ref(0x8010, 11, 5, 100) + ref(0x8011, 12, 1))
        refs = features._variable_edge_refs(data, [], 0, len(data), 10, {10, 11, 12}, 2)
        self.assertEqual(refs, [(2, ("side", 11, 4), ("end", 12, 0)),
                                (1, ("side", 11, 5), ("end", 12, 1))])
        self.assertEqual(features._variable_edge_refs(data, [], 0, len(data) - 24, 10, {10, 11, 12}, 2), [])
        self.assertEqual(features._variable_edge_refs(data, [], 0, len(data), 10, {10, 11}, 2), [])
        self.assertEqual(features._variable_edge_refs(data, [], 0, len(data), 10, {10, 11, 12}, 3), [])


if __name__ == "__main__":
    unittest.main()
