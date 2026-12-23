import tempfile
import unittest
from pathlib import Path

from app.engines.infrastructure import electricity
from app.engines.infrastructure.models import FailureType as F
from app.engines.infrastructure.network import InvalidStateTransition, NotFoundError
from app.engines.infrastructure.simulation import Simulation
from app.engines.infrastructure.store import SimulationStore


class ElectricityTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "sim.db"
        self.sim = Simulation(SimulationStore(self.path))

    def tearDown(self):
        self.dir.cleanup()

    def delivered(self, state):
        return {z["id"][2:]: z["delivered_kw"] for z in state["electricity"]["zones"]}

    def component(self, state, cid):
        return next(c for c in state["electricity"]["components"] if c["id"] == cid)

    def types(self):
        return [e["event_type"] for e in self.sim.store.events()]

    NORMAL = {"zone_a": 1500, "zone_b": 1200, "zone_com": 800, "zone_crit": 500}

    def test_normal_operation(self):
        state = self.sim.state()
        summary = state["electricity"]["summary"]
        self.assertEqual(self.delivered(state), self.NORMAL)
        self.assertEqual((summary["installed_capacity_kw"], summary["demand_kw"],
                          summary["delivered_kw"], summary["unserved_kw"]),
                         (10000, 4000, 4000, 0))
        self.assertEqual(summary["failed_components"], [])
        self.assertEqual(self.component(state, "e_main")["load_kw"], 4000)
        self.assertEqual(self.component(state, "e_cb_tie")["load_kw"], 0)

    def test_transformer_failure_and_alternate_path(self):
        state = self.sim.fail("e_tx_a", F.TRANSFORMER_FAILURE)
        self.assertEqual(self.delivered(state), {
            "zone_a": 0, "zone_b": 1200, "zone_com": 0, "zone_crit": 500})
        self.assertFalse(self.component(state, "e_line_a")["energised"])
        self.assertEqual(self.component(state, "e_line_a")["status"], "OPERATIONAL")
        self.assertEqual(self.component(state, "e_line_b")["load_kw"], 1700)
        self.assertEqual(self.types()[-3:], [
            "FAILURE", "SUPPLY_INTERRUPTED", "SUPPLY_INTERRUPTED"])

    def test_tie_breaker_restores_within_capacity(self):
        self.sim.fail("e_tx_a", F.TRANSFORMER_FAILURE)
        state = self.sim.reconnect("e_cb_tie")
        self.assertEqual(self.delivered(state), {
            "zone_a": 1300, "zone_b": 1200, "zone_com": 0, "zone_crit": 500})
        self.assertTrue(self.component(state, "e_tx_b")["constrained"])
        self.assertEqual(self.types()[-1], "SUPPLY_PARTIALLY_RESTORED")

    def test_repair_recovers_and_keeps_history(self):
        self.sim.fail("e_tx_a", F.TRANSFORMER_FAILURE)
        self.sim.advance(600)
        state = self.sim.repair("e_tx_a")
        self.assertEqual(self.delivered(state), self.NORMAL)
        events = self.sim.store.events()
        failure = next(e for e in events if e["event_type"] == "FAILURE")
        repair = next(e for e in events if e["event_type"] == "REPAIR")
        self.assertEqual(repair["related_event_id"], failure["id"])
        self.assertEqual(repair["details"]["outage_seconds"], 600)
        restored = [e for e in events if e["event_type"] == "SUPPLY_RESTORED"]
        self.assertEqual([(e["component_id"], e["details"]["outage_seconds"],
                           e["related_event_id"]) for e in restored],
                         [("e_zone_a", 600, repair["id"]),
                          ("e_zone_com", 600, repair["id"])])

    def test_degraded_transformer_sheds_lowest_priority(self):
        state = self.sim.fail("e_tx_a", F.OVERLOAD, severity=0.5)
        self.assertEqual(self.delivered(state), {
            "zone_a": 1500, "zone_b": 1200, "zone_com": 0, "zone_crit": 500})
        self.assertEqual(self.component(state, "e_tx_a")["status"], "DEGRADED")

    def test_demand_overload(self):
        state = self.sim.set_demand("e_zone_b", 3200)
        self.assertEqual(self.delivered(state)["zone_b"], 3000)
        self.assertEqual(self.delivered(state)["zone_crit"], 500)
        self.assertEqual(state["electricity"]["summary"]["unserved_kw"], 200)
        self.assertTrue(self.component(state, "e_line_b")["constrained"])

    def test_scarce_supply_serves_critical_first(self):
        state = self.sim.fail("e_main", F.OVERLOAD, severity=0.9)  # 1000 kW
        self.assertEqual(self.delivered(state), {
            "zone_a": 500, "zone_b": 0, "zone_com": 0, "zone_crit": 500})

    def test_multiple_failures_and_staged_repair(self):
        self.sim.fail("e_tx_a", F.TRANSFORMER_FAILURE)
        state = self.sim.fail("e_line_b", F.LINE_FAILURE)
        self.assertEqual(set(self.delivered(state).values()), {0})
        state = self.sim.repair("e_line_b")
        self.assertEqual(self.delivered(state)["zone_b"], 1200)
        self.assertEqual(self.delivered(state)["zone_a"], 0)

    def test_breaker_trip_and_line_isolation(self):
        state = self.sim.fail("e_cb_b", F.BREAKER_TRIP)
        self.assertEqual(self.delivered(state)["zone_b"], 0)
        self.sim.repair("e_cb_b")
        state = self.sim.isolate("e_line_b")
        self.assertEqual(self.delivered(state)["zone_b"], 0)
        self.assertEqual(self.delivered(self.sim.reconnect("e_line_b")), self.NORMAL)

    def test_invalid_operations_change_nothing(self):
        before = (self.sim.state(), self.sim.store.events())
        with self.assertRaises(InvalidStateTransition):
            self.sim.repair("e_tx_a")
        with self.assertRaises(InvalidStateTransition):
            self.sim.fail("e_tx_a", F.PIPE_BURST)
        with self.assertRaises(NotFoundError):
            self.sim.fail("missing", F.EQUIPMENT_FAILURE)
        with self.assertRaises(ValueError):
            self.sim.advance(-5)
        self.assertEqual((self.sim.state(), self.sim.store.events()), before)

    def test_reproducible(self):
        def run():
            self.sim.reset()
            self.sim.fail("e_tx_a", F.OVERLOAD, severity=0.7)
            return self.sim.reconnect("e_cb_tie")
        self.assertEqual(run(), run())

    def test_restart_and_reset(self):
        expected = self.sim.fail("e_tx_a", F.TRANSFORMER_FAILURE)
        restarted = Simulation(SimulationStore(self.path))
        self.assertEqual(restarted.state(), expected)
        history = len(restarted.store.events())
        self.assertEqual(self.delivered(restarted.reset()), self.NORMAL)
        self.assertEqual(len(restarted.store.events()), history + 1)

    def test_calculation_does_not_mutate_network(self):
        network = electricity.build_initial_network()
        before = network.components()
        electricity.calculate(network)
        self.assertEqual(network.components(), before)


if __name__ == "__main__":
    unittest.main()
