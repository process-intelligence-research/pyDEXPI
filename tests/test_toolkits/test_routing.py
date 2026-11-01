"""Pure-geometry tests for the read-only connector geometry: axes and polylines.

No model needed: these helpers work on plain coordinate tuples.
"""

from pydexpi.toolkits import routing


class TestSnapAxis:
    def test_axis_aligned_legs_snap(self):
        assert routing.snap_axis(0.0, 56.0) == (0, 1)
        assert routing.snap_axis(-12.0, 0.0) == (-1, 0)

    def test_float_noise_snaps(self):
        # The reference drawing carries y = 72.640996091 on a nominally
        # vertical leg; that must still read as vertical.
        assert routing.snap_axis(0.0, 11.640996091) == (0, 1)
        assert routing.snap_axis(1e-7, 40.0) == (0, 1)

    def test_a_genuine_diagonal_is_not_coerced(self):
        # The whole point: an arbitrary diagonal has no port axis to infer, and
        # snapping it to the nearest cardinal would invent one.
        assert routing.snap_axis(12.0, -12.0) is None
        assert routing.snap_axis(40.0, 10.0) is None

    def test_degenerate_leg_has_no_axis(self):
        assert routing.snap_axis(0.0, 0.0) is None

    def test_a_tee_branch_offset_still_snaps(self):
        # PipeTee ports sit 0.001 off their symbol origin; an absolute epsilon
        # bigger than that would silently lose them.
        assert routing.snap_axis(0.001, 0.0) == (1, 0)


class TestPortAxis:
    def test_outward_axis_points_away_from_the_symbol(self):
        # BallValve1: port (233, 154), symbol at (231, 154), run out to 241.75.
        # Outward is +x, i.e. port -> adjacent, not adjacent -> port.
        assert routing.port_axis([(233.0, 154.0), (241.75, 154.0)], "source") == (1, 0)
        assert routing.port_axis([(233.0, 154.0), (241.75, 154.0)], "target") == (-1, 0)

    def test_no_axis_from_a_diagonal_run(self):
        assert routing.port_axis([(0.0, 0.0), (10.0, 7.0)], "source") is None

    def test_no_axis_from_a_single_point(self):
        assert routing.port_axis([(0.0, 0.0)], "source") is None


class TestCollapsePolyline:
    def test_drops_a_stranded_collinear_elbow(self):
        assert routing.collapse_polyline([(0.0, 0.0), (5.0, 0.0), (10.0, 0.0)]) == [
            (0.0, 0.0),
            (10.0, 0.0),
        ]

    def test_drops_a_reversal_that_would_draw_a_leg_twice(self):
        # Moving H1007 down 10 splices 202 -> 133 -> 143: ten units drawn twice.
        assert routing.collapse_polyline(
            [(120.0, 202.0), (120.0, 133.0), (120.0, 143.0), (132.0, 143.0)]
        ) == [(120.0, 202.0), (120.0, 143.0), (132.0, 143.0)]

    def test_drops_duplicate_points(self):
        assert routing.collapse_polyline([(0.0, 0.0), (0.0, 0.0), (4.0, 0.0)]) == [
            (0.0, 0.0),
            (4.0, 0.0),
        ]

    def test_never_drops_an_endpoint(self):
        # Both ends are the shared port Points; losing one would detach the pipe.
        collapsed = routing.collapse_polyline([(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)])
        assert collapsed[0] == (0.0, 0.0)
        assert collapsed[-1] == (2.0, 0.0)

    def test_is_idempotent(self):
        once = routing.collapse_polyline([(0.0, 0.0), (5.0, 0.0), (5.0, 9.0), (5.0, 12.0)])
        assert routing.collapse_polyline(once) == once
