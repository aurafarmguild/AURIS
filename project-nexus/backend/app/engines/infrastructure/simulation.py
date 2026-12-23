"""Applies operations, recalculates consequences and records history."""
import threading
from functools import wraps

from . import electricity, water
from .models import NetworkType
from .store import SimulationStore

# network name -> (engine, unit suffix used in its results)
ENGINES = {"electricity": (electricity, "kw"), "water": (water, "m3h")}
MAX_ADVANCE_SECONDS = 86400


def build_initial_network():
    """Both networks in one graph; no links cross between them yet."""
    network = electricity.build_initial_network()
    other = water.build_initial_network()
    for component in other.components():
        network.add_component(component)
    for connection in other.connections():
        network.add_connection(connection)
    return network


def calculate(network):
    return {name: engine.calculate(network)
            for name, (engine, _) in ENGINES.items()}


def _locked(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapper


class Simulation:
    """One per backend process. The lock stops concurrent requests in that
    process from overwriting each other; multiple processes are unsupported."""

    def __init__(self, store: SimulationStore) -> None:
        self.store = store
        self.lock = threading.RLock()
        if not store.has_state():
            self.reset()

    @_locked
    def reset(self, delete_history: bool = False) -> dict:
        self.store.reset(build_initial_network(), delete_history)
        return self.state()

    @_locked
    def state(self) -> dict:
        network, sim_time = self.store.load()
        return {"sim_time": sim_time, **calculate(network)}

    @_locked
    def fail(self, component_id, failure_type, severity=1.0, description=""):
        def apply(network, now):
            c = network.fail(component_id, failure_type, now, severity, description)
            return {"event_type": "FAILURE", "component_id": component_id,
                    "details": {"failure_type": c.fault.failure_type.value,
                                "severity": c.fault.severity,
                                "description": description}}
        return self._operate(apply)

    @_locked
    def repair(self, component_id):
        def apply(network, now):
            fault = network.get(component_id).fault
            component = network.repair(component_id, now)
            return {"event_type": "REPAIR", "component_id": component_id,
                    "related_event_id": self._latest_failure(component_id),
                    "details": {"outage_seconds": now - fault.started_at,
                                "restored_status": component.status.value}}
        return self._operate(apply)

    @_locked
    def isolate(self, component_id):
        return self._switch("isolate", "ISOLATED", component_id)

    @_locked
    def reconnect(self, component_id):
        return self._switch("reconnect", "RECONNECTED", component_id)

    @_locked
    def start_maintenance(self, component_id):
        return self._switch("start_maintenance", "MAINTENANCE_STARTED", component_id)

    @_locked
    def end_maintenance(self, component_id):
        return self._switch("end_maintenance", "MAINTENANCE_ENDED", component_id)

    @_locked
    def set_demand(self, component_id, demand):
        """Demand in kW for electricity zones, m3/h for water zones."""
        def apply(network, now):
            previous = network.get(component_id)
            network.set_demand(component_id, demand, now)
            unit = ENGINES[previous.network.value][1]
            return {"event_type": "DEMAND_CHANGED", "component_id": component_id,
                    "details": {f"from_{unit}": previous.demand,
                                f"to_{unit}": demand}}
        return self._operate(apply)

    @_locked
    def set_reservoir(self, component_id, volume_m3=None, inflow_m3h=None):
        def apply(network, now):
            network.set_reservoir(component_id, now, volume_m3, inflow_m3h)
            return {"event_type": "RESERVOIR_CHANGED", "component_id": component_id,
                    "details": {"volume_m3": volume_m3, "inflow_m3h": inflow_m3h}}
        return self._operate(apply)

    @_locked
    def advance(self, seconds: int, record: bool = True) -> dict:
        """Step water storage forward, recording changes when they happen."""
        if type(seconds) is not int or not 0 < seconds <= MAX_ADVANCE_SECONDS:
            raise ValueError(
                f"seconds must be a whole number from 1 to {MAX_ADVANCE_SECONDS}")
        network, now = self.store.load()
        end = now + seconds
        previous = water.calculate(network)
        events = []
        while now < end:
            # Steps end on whole minutes, so splitting an advance at minute
            # boundaries gives the same result.
            step = min(water.STEP_SECONDS - now % water.STEP_SECONDS, end - now)
            water.step(network, previous, step)
            now += step
            current = water.calculate(network)
            events += self._storage_events(previous, current, now)
            events += self._supply_events(previous, current, "m3h", now, events)
            previous = current
        if record:  # the running clock does not log every tick
            events.append({"event_type": "TIME_ADVANCED",
                           "details": {"seconds": seconds}})
        self.store.save(network, end, events)
        return self.state()

    @_locked
    def components(self):
        """Component records and their links, read from one consistent state."""
        network, _ = self.store.load()
        return network.components(), network.connections()

    @staticmethod
    def _storage_events(before, after, now):
        events = []
        for kind, key in (("TANK", "tanks"), ("RESERVOIR", "reservoirs")):
            for old, new in zip(before[key], after[key]):
                if old["volume_m3"] > 0 and new["volume_m3"] == 0:
                    events.append({"event_type": f"{kind}_EMPTY",
                                   "component_id": new["id"], "sim_time": now})
        return events

    def _switch(self, method, event_type, component_id):
        def apply(network, now):
            getattr(network, method)(component_id, now)
            return {"event_type": event_type, "component_id": component_id}
        return self._operate(apply)

    def _operate(self, apply) -> dict:
        network, now = self.store.load()
        before = calculate(network)
        event = apply(network, now)  # raises before anything is saved
        after = calculate(network)
        consequences = []
        for name, (_, unit) in ENGINES.items():
            consequences += self._supply_events(before[name], after[name],
                                                unit, now)
        self.store.save(network, now, [event], consequences)
        return self.state()

    def _supply_events(self, before, after, unit, now, pending=()):
        previous = {z["id"]: z for z in before["zones"]}
        key = f"delivered_{unit}"
        events = []
        for zone in after["zones"]:
            old = previous[zone["id"]]
            details = {f"from_{unit}": old[key], f"to_{unit}": zone[key],
                       f"unserved_{unit}": zone[f"unserved_{unit}"]}
            if zone["supply"] == "FULL":
                if old["supply"] == "FULL":
                    continue
                kind = "SUPPLY_RESTORED"
                started = self._outage_start(zone["id"], pending)
                if started is not None:
                    details["outage_seconds"] = now - started
            elif zone["supply"] == old["supply"] and zone[key] == old[key]:
                continue
            elif zone["supply"] == "NONE":
                kind = "SUPPLY_INTERRUPTED"
            elif zone[key] > old[key]:
                kind = "SUPPLY_PARTIALLY_RESTORED"
            else:
                kind = "SUPPLY_REDUCED"
            events.append({"event_type": kind, "component_id": zone["id"],
                           "details": details, "sim_time": now})
        return events

    def _run_events(self, component_id):
        run = self.store.run_id()
        return [e for e in self.store.events(component_id) if e["run_id"] == run]

    def _latest_failure(self, component_id):
        failures = [e["id"] for e in self._run_events(component_id)
                    if e["event_type"] == "FAILURE"]
        return failures[-1] if failures else None

    def _outage_start(self, zone_id, pending=()):
        """Time the zone first dropped below full supply in this outage."""
        started = None
        unsaved = [e for e in pending if e.get("component_id") == zone_id]
        for event in self._run_events(zone_id) + unsaved:
            if event["event_type"] == "SUPPLY_RESTORED":
                started = None
            elif event["event_type"].startswith("SUPPLY_") and started is None:
                started = event["sim_time"]
        return started
