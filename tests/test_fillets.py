import struct
import unittest

from sw2sc import features, fillets


def box_edges():
    """A 4-sided extrude (feature 2, sketch curves l1..l4, l1 meeting l2, l2 l3, l3 l4, l4 l1):
    its edges as SolidCraft names them."""
    names = []
    for a, b in (("l1", "l2"), ("l2", "l3"), ("l3", "l4"), ("l4", "l1")):
        names.append(f"F2:side:{a}|F2:side:{b}")
    for c in ("l1", "l2", "l3", "l4"):
        names += [f"F2:side:{c}|F2:top", f"F2:side:{c}|F2:start"]
    return [(fillets._faces(n), [0.0, 0.0, 0.0], n) for n in names]


class SolverTests(unittest.TestCase):
    def test_names_parse(self):
        self.assertEqual(fillets._faces("F2:side:l8#[F2:side:l25,F2:side:l7]|F2:start"),
                         (("side", 2, "l8"), ("end", 2, "start")))
        self.assertEqual(fillets._faces("F2:top|F3:blend(F2:side:l1|F2:side:l4)"),
                         (("end", 2, "top"), ("blend", 3, "F2:side:l1|F2:side:l4")))

    def test_corner_and_its_top_edge_share_an_entity(self):
        # SolidWorks: the corner between entities 7 and 8, and the top edge along entity 8
        sw = [(("side", 50, 7), ("side", 50, 8)), (("end", 50, 1), ("side", 50, 8))]
        sols = fillets.solve(sw, box_edges(), {50: 2}, {2: ["l1", "l2", "l3", "l4"]})
        self.assertTrue(sols)
        for edges, amaps in sols:
            corner, top = edges[0][1], edges[1][1]
            side = top.split("|")[0]                 # the top edge's side is one of the corner's
            self.assertIn(side, corner)

    def test_swapped_entities_both_kept(self):
        # one corner: entities 7/8 can be l1/l2 or l2/l1; a later fillet may need either
        sw = [(("side", 50, 7), ("side", 50, 8))]
        sols = fillets.solve(sw, box_edges(), {50: 2}, {2: ["l1", "l2", "l3", "l4"]})
        corner = [s for s in sols if s[0][0][1] == "F2:side:l1|F2:side:l2"][0]
        self.assertEqual(len(corner[1]), 2)

    def test_impossible_selection_finds_nothing(self):
        # three side faces can't all meet the same entity's face on a 4-sided box... twice over
        sw = [(("side", 50, 7), ("side", 50, 8)), (("side", 50, 8), ("side", 50, 9)),
              (("side", 50, 9), ("side", 50, 7))]
        self.assertEqual(fillets.solve(sw, box_edges(), {50: 2}, {2: ["l1", "l2", "l3", "l4"]}), [])

    def test_edge_group_allows_wide_reference_spacing(self):
        b = bytearray(300)
        b[10:18] = features._GROUP_HEAD
        raw = [(1, 2, 3, 4, o) for o in (40, 84, 128, 178)]
        self.assertEqual(features._edge_groups(b, raw, 0, len(b)), raw)

    def test_edge_group_skips_a_header_shaped_reference_prefix(self):
        b = bytearray(300)
        b[10:18] = features._GROUP_HEAD
        b[100:108] = features._GROUP_HEAD
        raw = [(1, 2, 3, 4, o) for o in (130, 174, 218, 262)]
        self.assertEqual(features._edge_groups(b, [(9, 9, 9, 9, 12)] + raw, 0, len(b)), raw)


class FilletWriterTests(unittest.TestCase):
    def test_only_the_file_selected_edges_are_blended(self):
        feats = [features.Feature("fillet", "Fillet1", 0, features.FILLET, radius_mm=0.15)]
        picked = {"Fillet1": [([0, 0, 0], "edge")]}
        design = features.design("Part", feats, {}, None, True, picked)
        self.assertIs(design["features"][-1]["tangent_chain"], False)


class RecordTests(unittest.TestCase):
    @staticmethod
    def ref(feature, value, tail=0):
        return b"\x01\x80\0\0\x02\x80\0\0" + struct.pack("<IIII", feature, 0, value, tail)

    def test_variable_fillet_requires_complete_numbered_face_groups(self):
        ref = self.ref
        data = ref(20, 1) + ref(8, 3) + ref(8, 4) + ref(20, 2) + ref(8, 5) + ref(9, 1)
        groups = features._variable_edge_refs(data, [], 0, len(data), 20, {8, 9, 20}, 2)
        self.assertEqual([(n, a[1:], b[1:]) for n, a, b in groups],
                         [(1, (8, 3), (8, 4)), (2, (8, 5), (9, 1))])
        self.assertEqual(features._variable_edge_refs(data, [], 0, len(data) - 1, 20, {8, 9, 20}, 2), [])
        duplicate = ref(20, 1) + ref(8, 3) + ref(8, 4) + ref(20, 1) + ref(8, 5) + ref(9, 1)
        self.assertEqual(features._variable_edge_refs(duplicate, [], 0, len(duplicate), 20, {8, 9, 20}, 2), [])

    def test_radius_points_require_matching_value_and_repeated_position(self):
        name, radius = "R1", 0.8
        tag = b"\xff\xfe\xff" + bytes([len(name)]) + name.encode("utf-16le")
        record = bytearray(101)
        record[8:12] = b"\xff" * 4
        record[16:22] = b"\xff\xfe\xff\0\0\0"
        struct.pack_into("<d", record, 22, radius / 1000)
        for at in (53, 77):
            struct.pack_into("<3d", record, at, 0.01, 0.02, 0.03)
        data = tag + record
        self.assertEqual(features._variable_radius_points(data, 0, len(data), [(name, radius)]),
                         [(name, (0.01, 0.02, 0.03))])
        record[77] ^= 1
        data = tag + record
        self.assertEqual(features._variable_radius_points(data, 0, len(data), [(name, radius)]), [])

    def test_radius_object_requires_a_saved_fillet_type(self):
        self.assertTrue(features._is_fillet_class(features.FILLET, None))
        self.assertTrue(features._is_fillet_class("edgeRadiusObject_c", "Fillet"))
        self.assertFalse(features._is_fillet_class("edgeRadiusObject_c", "Chamfer"))


if __name__ == "__main__":
    unittest.main()
