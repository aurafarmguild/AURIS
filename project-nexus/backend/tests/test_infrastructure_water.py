import tempfile
import unittest
from pathlib import Path

from app.engines.infrastructure.models import FailureType as F
from app.engines.infrastructure.network import InvalidStateTransition
from app.engines.infrastructure.simulation import Simulation
from app.engines.infrastructure.store import SimulationStore

NORMAL = {"zone_a": 250, "zone_b": 200, "zone_com": 100, "zone_crit": 50}


class WaterTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "sim.db"
        self.sim = Simulation(SimulationStore(self.path))

    def tearDown(self):
        self.dir.cleanup()

    def delivered(self, state):
        return {z["id"][2:]: z["delivered_m3h"] for z in state["water"]["zones"]}

    def tank(self, state=None):
        return (state or self.sim.state())["water"]["tanks"][0]

    def reservoir(self, state=None):
        return (state or self.sim.state())["water"]["reservoirs"][0]

    def of_type(self, kind):
        return [e for e in self.sim.store.events() if e["event_type"] == kind]

    def test_normal_operation(self):
        state = self.sim.state()
        self.assertEqual(self.delivered(state), NORMAL)
        self.assertEqual(self.tank(state)["net_flow_m3h"], 0)
        later = self.sim.advance(3600)
        self.assertEqual(self.tank(later)["volume_m3"], 1200)
        # 800 in, 600 out
        self.assertAlmostEqual(self.reservoir(later)["volume_m3"], 40200, 2)
        self.assertEqual(self.of_type("SUPPLY_INTERRUPTED"), [])

    def test_pump_failure_is_buffered_by_the_tank(self):
        state = self.sim.fail("w_pump", F.PUMP_FAILURE)
        self.assertEqual(self.delivered(state), NORMAL)
        self.assertEqual(self.tank(state)["hours_to_empty"], 2)
        state = self.sim.advance(3600)
        self.assertAlmostEqual(self.tank(state)["volume_m3"], 600, 2)
        self.assertEqual(self.delivered(state), NORMAL)
        state = self.sim.advance(7200)
        self.assertEqual(self.tank(state)["volume_m3"], 0)
        self.assertEqual(set(self.delivered(state).values()), {0})
        self.assertEqual([e["sim_time"] for e in self.of_type("TANK_EMPTY")], [7200])
        self.assertEqual({e["sim_time"] for e in
                          self.of_type("SUPPLY_INTERRUPTED")}, {7200})
        # One full hour without 600 m3/h of demand.
        unmet = sum(z["unmet_volume_m3"] for z in state["water"]["zones"])
        self.assertAlmostEqual(unmet, 600, 1)

    def test_repair_restores_supply_and_refills(self):
        self.sim.fail("w_pump", F.PUMP_FAILURE)
        self.sim.advance(10800)
        state = self.sim.repair("w_pump")
        self.assertEqual(self.delivered(state), NORMAL)
        self.assertEqual(self.tank(state)["net_flow_m3h"], 300)
        restored = self.of_type("SUPPLY_RESTORED")
        self.assertEqual({e["details"]["outage_seconds"] for e in restored}, {3600})
        self.assertAlmostEqual(self.tank(self.sim.advance(3600))["volume_m3"], 300, 2)
        self.assertEqual(self.tank(self.sim.advance(21600))["volume_m3"], 1200)

    def test_pipeline_burst_isolates_one_branch(self):
        state = self.sim.fail("w_pipe_a", F.PIPE_BURST)
        self.assertEqual(self.delivered(state), {
            "zone_a": 0, "zone_b": 200, "zone_com": 0, "zone_crit": 50})

    def test_partial_burst_serves_by_priority(self):
        state = self.sim.fail("w_pipe_a", F.PIPE_BURST, severity=0.5)
        self.assertEqual(self.delivered(state), {
            "zone_a": 200, "zone_b": 200, "zone_com": 0, "zone_crit": 50})

    def test_valve_close_and_open(self):
        state = self.sim.isolate("w_valve_b")
        self.assertEqual(self.delivered(state)["zone_b"], 0)
        self.assertEqual(self.delivered(state)["zone_crit"], 50)
        self.assertEqual(self.delivered(self.sim.reconnect("w_valve_b")), NORMAL)

    def test_tank_outlet_limit_and_demand_change(self):
        state = self.sim.set_demand("w_zone_b", 700)
        self.assertEqual(self.delivered(state)["zone_b"], 400)  # pipe limit

    def test_empty_reservoir_and_inflow_recovery(self):
        self.sim.set_reservoir("w_res", volume_m3=0, inflow_m3h=0)
        self.sim.advance(14400)
        self.assertEqual(set(self.delivered(self.sim.state()).values()), {0})
        state = self.sim.set_reservoir("w_res", inflow_m3h=800)
        self.assertEqual(set(self.delivered(state).values()), {0})
        self.assertEqual(self.delivered(self.sim.advance(120)), NORMAL)
        self.assertTrue(self.of_type("SUPPLY_RESTORED")[0]["details"]["outage_seconds"])

    def test_water_is_conserved(self):
        def total(state):
            return state["water"]["summary"]["stored_volume_m3"]
        self.sim.fail("w_pipe_a", F.PIPE_BURST)
        start = total(self.sim.state())
        end = total(self.sim.advance(7200))
        self.assertAlmostEqual(end - start, (800 - 250) * 2, 1)

    def test_reproducible_however_time_is_split(self):
        def run(steps):
            self.sim.reset()
            self.sim.fail("w_pump", F.PUMP_FAILURE)
            for seconds in steps:
                state = self.sim.advance(seconds)
            return state
        self.assertEqual(run([10800]), run([1800] * 6))

    def test_networks_are_independent(self):
        before = self.sim.state()
        after = self.sim.fail("e_main", F.EQUIPMENT_FAILURE)
        self.assertEqual(after["water"], before["water"])

    def test_simultaneous_failures_and_persistence(self):
        self.sim.fail("w_pipe_a", F.PIPE_BURST)
        self.sim.fail("w_pipe_b", F.PIPE_BURST)
        expected = self.sim.advance(600)
        self.assertEqual(Simulation(SimulationStore(self.path)).state(), expected)
        self.assertEqual(set(self.delivered(expected).values()), {0})
        state = self.sim.repair("w_pipe_b")
        self.assertEqual(self.delivered(state)["zone_b"], 200)
        self.assertEqual(self.delivered(state)["zone_a"], 0)

    def test_invalid_operations(self):
        for call in (lambda: self.sim.set_reservoir("w_res", volume_m3=-1),
                     lambda: self.sim.set_reservoir("w_res", volume_m3=10 ** 9),
                     lambda: self.sim.set_reservoir("w_res"),
                     lambda: self.sim.advance(10 ** 7)):
            with self.assertRaises(ValueError):
                call()
        with self.assertRaises(InvalidStateTransition):
            self.sim.set_reservoir("w_tank", volume_m3=1)
        with self.assertRaises(InvalidStateTransition):
            self.sim.fail("w_pump", F.PIPE_BURST)


if __name__ == "__main__":
    unittest.main()
