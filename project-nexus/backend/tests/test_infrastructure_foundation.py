import sqlite3
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from app.engines.infrastructure.models import (
    Component, ComponentStatus as S, ComponentType as T, Connection,
    FailureType as F, NetworkType as N,
)
from app.engines.infrastructure.network import (
    InfrastructureNetwork, InvalidStateTransition, NotFoundError, TopologyError,
)
from app.engines.infrastructure.store import SimulationStore


def build():
    """main -> (tx_a, tx_b); zone_a fed by tx_a; zone_b fed by both."""
    net = InfrastructureNetwork()
    for cid, kind in [("main", T.MAIN_SUBSTATION), ("tx_a", T.TRANSFORMER),
                      ("tx_b", T.TRANSFORMER), ("zone_a", T.RESIDENTIAL_ZONE),
                      ("zone_b", T.CRITICAL_ZONE)]:
        net.add_component(Component(id=cid, name=cid, component_type=kind,
                                    network=N.ELECTRICITY))
    for i, (a, b) in enumerate([("main", "tx_a"), ("main", "tx_b"),
                                ("tx_a", "zone_a"), ("tx_a", "zone_b"),
                                ("tx_b", "zone_b")]):
        net.add_connection(Connection(id=f"c{i}", source_id=a, target_id=b))
    return net


class TopologyTests(unittest.TestCase):
    def test_initial_state_and_lookup(self):
        net = build()
        self.assertEqual({c.status for c in net.components()}, {S.OPERATIONAL})
        self.assertEqual(net.unsupplied_zones(N.ELECTRICITY), [])
        self.assertEqual(net.inputs_of("zone_b"), ["tx_a", "tx_b"])
        self.assertEqual(net.outputs_of("main"), ["tx_a", "tx_b"])
        with self.assertRaises(NotFoundError):
            net.get("nope")

    def test_invalid_topology(self):
        net = build()
        with self.assertRaises(TopologyError):
            net.add_component(net.get("main"))
        with self.assertRaises(TopologyError):
            net.add_component(Component(id="p", name="p", network=N.ELECTRICITY,
                                        component_type=T.PIPELINE))
        with self.assertRaises(NotFoundError):
            net.add_connection(Connection(id="x", source_id="main", target_id="?"))
        with self.assertRaises(TopologyError):
            net.add_connection(Connection(id="x", source_id="main", target_id="main"))
        net.add_component(Component(id="res", name="res", network=N.WATER,
                                    component_type=T.RESERVOIR))
        with self.assertRaises(TopologyError):
            net.add_connection(Connection(id="x", source_id="main", target_id="res"))

    def test_queries_return_copies(self):
        net = build()
        net.get("tx_a").isolated = True
        self.assertEqual(net.get("tx_a").status, S.OPERATIONAL)

    def test_loop_terminates(self):
        net = build()
        net.add_connection(Connection(id="ring", source_id="zone_b", target_id="tx_a"))
        self.assertIn("zone_a", net.reachable(N.ELECTRICITY))
        self.assertNotIn("tx_a", net.downstream_of("tx_a"))


class FailureTests(unittest.TestCase):
    def test_failure_propagates_but_alternate_path_holds(self):
        net = build()
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 10)
        self.assertEqual(net.get("tx_a").status, S.FAILED)
        self.assertEqual(net.downstream_of("tx_a"), ["zone_a", "zone_b"])
        self.assertEqual(net.unsupplied_zones(N.ELECTRICITY), ["zone_a"])
        # Nothing downstream had its own state switched off.
        self.assertEqual(net.get("zone_a").status, S.OPERATIONAL)

    def test_multiple_failures_and_partial_recovery(self):
        net = build()
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 10)
        net.fail("tx_b", F.TRANSFORMER_FAILURE, 20)
        self.assertEqual(net.unsupplied_zones(N.ELECTRICITY), ["zone_a", "zone_b"])
        net.repair("tx_b", 30)
        self.assertEqual(net.unsupplied_zones(N.ELECTRICITY), ["zone_a"])

    def test_source_failure_and_dead_link(self):
        net = build()
        net.set_connection_service("c2", False)
        self.assertEqual(net.unsupplied_zones(N.ELECTRICITY), ["zone_a"])
        net.fail("main", F.EQUIPMENT_FAILURE, 1)
        self.assertEqual(net.reachable(N.ELECTRICITY), set())

    def test_degraded_still_conducts(self):
        net = build()
        c = net.fail("tx_a", F.OVERLOAD, 5, severity=0.4)
        self.assertEqual(c.status, S.DEGRADED)
        self.assertAlmostEqual(c.availability, 0.6)
        self.assertEqual(net.unsupplied_zones(N.ELECTRICITY), [])

    def test_escalation_keeps_first_start_time(self):
        net = build()
        net.fail("tx_a", F.OVERLOAD, 5, severity=0.4)
        c = net.fail("tx_a", F.TRANSFORMER_FAILURE, 50)
        self.assertEqual((c.status, c.fault.started_at, c.last_updated),
                         (S.FAILED, 5, 50))

    def test_invalid_failures(self):
        net = build()
        for args in [("tx_a", F.PIPE_BURST), ("zone_a", F.EQUIPMENT_FAILURE)]:
            with self.assertRaises(InvalidStateTransition):
                net.fail(*args, 1)
        for bad in (0, 1.5, float("nan")):
            with self.assertRaises(ValidationError):
                net.fail("tx_a", F.OVERLOAD, 1, severity=bad)
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 1)
        with self.assertRaises(InvalidStateTransition):
            net.fail("tx_a", F.TRANSFORMER_FAILURE, 2)

    def test_invalid_repair(self):
        net = build()
        with self.assertRaises(InvalidStateTransition):
            net.repair("tx_a", 1)
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 100)
        with self.assertRaises(InvalidStateTransition):
            net.repair("tx_a", 99)

    def test_repair_does_not_reclose_an_isolated_component(self):
        net = build()
        net.fail("tx_a", F.OVERLOAD, 1, severity=0.5)
        self.assertEqual(net.isolate("tx_a", 2).status, S.ISOLATED)
        self.assertEqual(net.repair("tx_a", 3).status, S.ISOLATED)
        self.assertEqual(net.reconnect("tx_a", 4).status, S.OPERATIONAL)

    def test_maintenance(self):
        net = build()
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 1)
        self.assertEqual(net.start_maintenance("tx_a", 2).status, S.MAINTENANCE)
        with self.assertRaises(InvalidStateTransition):
            net.end_maintenance("tx_a", 3)
        self.assertEqual(net.repair("tx_a", 4).status, S.OPERATIONAL)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "sim.db"
        self.store = SimulationStore(self.path)

    def tearDown(self):
        self.dir.cleanup()

    def test_state_survives_restart(self):
        net = build()
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 60)
        self.store.save(net, 60, [{"event_type": "FAILURE", "component_id": "tx_a"}])
        restarted = SimulationStore(self.path)
        loaded, sim_time = restarted.load()
        self.assertEqual(sim_time, 60)
        self.assertEqual(loaded.components(), net.components())
        self.assertEqual(loaded.connections(), net.connections())
        self.assertEqual(len(restarted.events("tx_a")), 1)

    def test_empty_database(self):
        self.assertFalse(self.store.has_state())
        with self.assertRaises(LookupError):
            self.store.load()

    def test_reset_keeps_history_unless_asked(self):
        net = build()
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 60)
        first = self.store.save(net, 60, [{"event_type": "FAILURE",
                                           "component_id": "tx_a"}])
        self.store.reset(build())
        loaded, sim_time = self.store.load()
        self.assertEqual((sim_time, loaded.get("tx_a").status), (0, S.OPERATIONAL))
        events = self.store.events()
        self.assertEqual([e["event_type"] for e in events], ["FAILURE", "RESET"])
        self.assertEqual(events[0]["id"], first[0])
        self.assertLess(events[0]["run_id"], events[1]["run_id"])
        self.store.reset(build(), delete_history=True)
        self.assertEqual([e["event_type"] for e in self.store.events()], ["RESET"])

    def test_events_cannot_be_edited(self):
        self.store.reset(build())
        db = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("UPDATE events SET event_type = 'X'")
        db.close()

    def test_failed_save_rolls_back(self):
        self.store.reset(build())
        net = build()
        net.fail("tx_a", F.TRANSFORMER_FAILURE, 9)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(net, 9, [{"event_type": "REPAIR",
                                      "related_event_id": 999}])
        loaded, sim_time = self.store.load()
        self.assertEqual((sim_time, loaded.get("tx_a").status), (0, S.OPERATIONAL))


if __name__ == "__main__":
    unittest.main()
