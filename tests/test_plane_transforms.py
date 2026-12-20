from sw2sc import features
from sw2sc.planes import inverse_rotation_origin


def test_recorded_rotation_retains_inverse_translation_and_transposed_frame():
    frame = ((1., 0., 0.), (0., 0., 1.), (0., -1., 0.))
    translation = (0., 0., -0.42545)
    assert inverse_rotation_origin(frame, translation) == (0., 0.42545, 0.)
    sketch = features.Sketch("Sketch", 0)
    sketch.add_plane((frame, translation), "rotation in the plane reference")
    sketch.add_plane((features.FRONT, (0., 0., 0.)), "face reference")
    original = list(sketch.planes)
    features._rotation_planes(sketch)
    transposed = tuple(zip(*frame))
    assert sketch.planes[:2] == original
    assert (frame, (0., 0.42545, 0.)) in [(f, t) for f, t, _ in sketch.planes]
    assert (transposed, (0., 0.42545, 0.)) in [(f, t) for f, t, _ in sketch.planes]
    assert len(sketch.planes) == 5


def test_zero_translation_does_not_add_inverse_candidates():
    sketch = features.Sketch("Sketch", 0)
    sketch.add_plane((features.FRONT, (0., 0., 0.)), "rotation in the plane reference")
    features._rotation_planes(sketch)
    assert len(sketch.planes) == 1
