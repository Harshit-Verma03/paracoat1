"""Replay the reference floor layout independently of the search algorithm."""
import itertools
import json
from pathlib import Path

from paracoat.routing import build_matrix
from paracoat.sample_data import (
    extended_demo_fleet, extended_demo_orders, extended_demo_parcels, sample_depot,
)


def test_extended_demo_reference_manifest():
    path = Path(__file__).resolve().parents[1] / "benchmarks/extended_demo_manifest.json"
    plan = json.loads(path.read_text())
    orders = extended_demo_orders().set_index("Order_ID")
    depot = sample_depot().iloc[0]
    points = [(depot.Latitude, depot.Longitude)] + list(zip(orders.Latitude, orders.Longitude))
    _, travel, _ = build_matrix(points, "Straight-line estimate")
    expected = {
        f"{line.Order_ID}:{line.Parcel_ID}#{i}": line
        for line in extended_demo_parcels().itertuples()
        for i in range(1, line.Quantity + 1)
    }
    placements = plan["placements"]
    assert len(placements) == len(expected) == 147
    assert {p["Parcel_Unit_ID"] for p in placements} == set(expected)
    routes = plan["routes"]
    assert len(routes) == 24 and {r["Order_ID"] for r in routes} == set(orders.index)
    fleet = extended_demo_fleet().set_index("Vehicle_ID")
    assert {r["Vehicle_ID"] for r in routes} == {p["Vehicle_ID"] for p in placements} == set(fleet.index)
    for vehicle_id, vehicle in fleet.iterrows():
        stops = sorted((r for r in routes if r["Vehicle_ID"] == vehicle_id), key=lambda r: r["Stop"])
        ranks = {r["Order_ID"]: i for i, r in enumerate(stops, 1)}
        assert set(ranks) == set(plan["assignments"][vehicle_id])
        clock, previous = 8 * 60, 0
        for r in stops:
            order = orders.loc[r["Order_ID"]]
            assert r["Stop"] == ranks[order.name]
            node = orders.index.get_loc(order.name) + 1
            clock += travel[previous][node]
            if order.Window_Start:
                start, end = (sum(int(n)*f for n, f in zip(t.split(":"), (60, 1)))
                              for t in (order.Window_Start, order.Window_End))
                clock = max(clock, start)
                assert clock <= end
            clock += order.Service_Minutes
            previous = node
        load = sorted((p for p in placements if p["Vehicle_ID"] == vehicle_id),
                      key=lambda p: p["Load_Sequence"])
        assert sum(p["Weight_kg"] for p in load) <= vehicle.Capacity_kg
        assert [p["Delivery_Stop"] for p in load] == sorted((p["Delivery_Stop"] for p in load), reverse=True)
        for i, p in enumerate(load, 1):
            line = expected[p["Parcel_Unit_ID"]]
            assert p["Load_Sequence"] == i
            assert p["Parcel_ID"] == line.Parcel_ID and p["Order_ID"] == line.Order_ID
            assert p["Delivery_Stop"] == ranks[line.Order_ID] and p["Weight_kg"] == line.Weight_kg
            axes = p["Orientation"].split("-")
            assert sorted(axes) == ["H", "L", "W"]
            if line.Rotation == "Upright only":
                assert axes == ["L", "W", "H"]
            if line.Rotation == "No height rotation":
                assert axes[-1] == "H"
            dims = dict(L=line.Length_cm, W=line.Width_cm, H=line.Height_cm)
            l, w, h = (dims[a] for a in axes)
            assert [l,w,h] == [p["Placed_Length_cm"],p["Placed_Width_cm"],p["Placed_Height_cm"]]
            assert p["Z_cm"] == 0 and min(p["X_cm"], p["Y_cm"]) >= 0
            assert p["X_cm"] + l <= vehicle.Interior_Length_cm
            assert p["Y_cm"] + w <= vehicle.Interior_Width_cm
            assert h <= min(vehicle.Interior_Height_cm, vehicle.Door_Height_cm)
            assert w <= vehicle.Door_Width_cm
        for first, second in itertools.combinations(load, 2):
            if (first["Y_cm"] < second["Y_cm"] + second["Placed_Width_cm"] and
                    second["Y_cm"] < first["Y_cm"] + first["Placed_Width_cm"]):
                # Earlier-loaded freight must clear the insertion path of the next unit.
                assert first["X_cm"] + first["Placed_Length_cm"] <= second["X_cm"]
