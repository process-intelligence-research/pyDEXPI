"""Tests for query result types."""

from pydexpi.pydexpi_classes.plant.processEquipment import CentrifugalPump, Tank
from pydexpi.query.results import ConnectionResult, PathResult


class TestConnectionResult:
    def test_empty_neighbors(self):
        pump = CentrifugalPump()
        cr = ConnectionResult(source=pump)
        assert len(cr) == 0
        assert not cr
        assert cr.source is pump

    def test_with_neighbors(self):
        pump = CentrifugalPump()
        tank = Tank()
        cr = ConnectionResult(source=pump, neighbors=[tank])
        assert len(cr) == 1
        assert cr
        assert list(cr) == [tank]


class TestPathResult:
    def test_empty_paths(self):
        pump = CentrifugalPump()
        tank = Tank()
        pr = PathResult(source=pump, target=tank)
        assert len(pr) == 0
        assert not pr

    def test_with_paths(self):
        pump = CentrifugalPump()
        tank = Tank()
        valve = CentrifugalPump()
        pr = PathResult(source=pump, target=tank, paths=[[pump, valve, tank]])
        assert len(pr) == 1
        assert pr
        assert pr.paths[0] == [pump, valve, tank]
