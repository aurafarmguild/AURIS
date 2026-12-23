"""Directed-graph topology, component state operations and reachability."""
import math
from collections import deque
from typing import Dict, List, Optional, Set

from .models import (
    FAILURE_TARGETS, SOURCE_TYPES, TOTAL_FAILURES, TYPES_BY_NETWORK,
    ZONE_TYPES, Component, ComponentType, Connection, Fault, FailureType,
    NetworkType,
)


class InfrastructureError(Exception):
    pass


class NotFoundError(InfrastructureError):
    pass


class TopologyError(InfrastructureError):
    pass


class InvalidStateTransition(InfrastructureError):
    pass


class InfrastructureNetwork:
    def __init__(self) -> None:
        self._components: Dict[str, Component] = {}
        self._connections: Dict[str, Connection] = {}

    # ---- topology -------------------------------------------------------
    def add_component(self, component: Component) -> None:
        if component.id in self._components:
            raise TopologyError(f"Duplicate component id: {component.id}")
        if component.component_type not in TYPES_BY_NETWORK[component.network]:
            raise TopologyError(
                f"{component.component_type.value} is not a "
                f"{component.network.value} component")
        self._components[component.id] = component.model_copy(deep=True)

    def add_connection(self, connection: Connection) -> None:
        if connection.id in self._connections:
            raise TopologyError(f"Duplicate connection id: {connection.id}")
        source = self._require(connection.source_id)
        target = self._require(connection.target_id)
        if source.id == target.id:
            raise TopologyError("A component cannot connect to itself")
        if source.network != target.network:
            raise TopologyError(
                "Cross-network links are dependencies, not connections")
        self._connections[connection.id] = connection.model_copy(deep=True)

    def remove_connection(self, connection_id: str) -> None:
        if self._connections.pop(connection_id, None) is None:
            raise NotFoundError(f"Unknown connection: {connection_id}")

    # ---- queries (copies, so state only changes through methods) --------
    def _require(self, component_id: str) -> Component:
        try:
            return self._components[component_id]
        except KeyError:
            raise NotFoundError(f"Unknown component: {component_id}") from None

    def get(self, component_id: str) -> Component:
        return self._require(component_id).model_copy(deep=True)

    def components(self, network: Optional[NetworkType] = None) -> List[Component]:
        return [c.model_copy(deep=True)
                for _, c in sorted(self._components.items())
                if network is None or c.network == network]

    def connections(self, network: Optional[NetworkType] = None) -> List[Connection]:
        return [c.model_copy(deep=True)
                for _, c in sorted(self._connections.items())
                if network is None
                or self._components[c.source_id].network == network]

    def inputs_of(self, component_id: str) -> List[str]:
        self._require(component_id)
        return sorted({c.source_id for c in self._connections.values()
                       if c.target_id == component_id})

    def outputs_of(self, component_id: str) -> List[str]:
        self._require(component_id)
        return sorted({c.target_id for c in self._connections.values()
                       if c.source_id == component_id})

    def downstream_of(self, component_id: str) -> List[str]:
        """Everything structurally below a component. These are only
        *candidates* for impact: an alternate path may still supply them."""
        seen: Set[str] = set()
        queue = deque([component_id])
        while queue:
            for child in self.outputs_of(queue.popleft()):
                if child not in seen:
                    seen.add(child)
                    queue.append(child)
        seen.discard(component_id)
        return sorted(seen)

    def set_connection_service(self, connection_id: str, in_service: bool) -> None:
        if connection_id not in self._connections:
            raise NotFoundError(f"Unknown connection: {connection_id}")
        self._connections[connection_id].in_service = in_service

    def set_demand(self, component_id: str, demand: float,
                   sim_time: int) -> Component:
        component = self._require(component_id)
        if component.component_type not in ZONE_TYPES:
            raise InvalidStateTransition("Demand can only be set on service zones")
        component.demand = demand
        return self._touch(component, sim_time)

    def set_attributes(self, component_id: str, **values: float) -> None:
        component = self._require(component_id)
        component.attributes = {**component.attributes, **values}

    def set_reservoir(self, component_id: str, sim_time: int,
                      volume_m3: Optional[float] = None,
                      inflow_m3h: Optional[float] = None) -> Component:
        component = self._require(component_id)
        if component.component_type != ComponentType.RESERVOIR:
            raise InvalidStateTransition(f"{component_id} is not a reservoir")
        changes = {k: v for k, v in (("volume_m3", volume_m3),
                                     ("inflow_m3h", inflow_m3h)) if v is not None}
        if not changes:
            raise ValueError("Give volume_m3, inflow_m3h or both")
        if not all(math.isfinite(v) and v >= 0 for v in changes.values()):
            raise ValueError("Reservoir values must be finite and not negative")
        if changes.get("volume_m3", 0) > component.attributes["storage_m3"]:
            raise ValueError("Volume exceeds reservoir storage")
        self.set_attributes(component_id, **changes)
        return self._touch(component, sim_time)

    # ---- reachability ---------------------------------------------------
    def reachable(self, network: NetworkType) -> Set[str]:
        """Ids with a usable path from a working source. Topology only:
        capacity is applied by the electricity and water engines."""
        outgoing: Dict[str, List[str]] = {}
        for link in self._connections.values():
            if link.in_service and link.capacity != 0:
                outgoing.setdefault(link.source_id, []).append(link.target_id)

        found = {c.id for c in self._components.values()
                 if c.network == network
                 and c.component_type in SOURCE_TYPES and c.availability > 0}
        queue = deque(found)
        while queue:
            for target in outgoing.get(queue.popleft(), []):
                if target not in found and self._components[target].availability > 0:
                    found.add(target)
                    queue.append(target)
        return found

    def unsupplied_zones(self, network: NetworkType) -> List[str]:
        supplied = self.reachable(network)
        return sorted(c.id for c in self._components.values()
                      if c.network == network
                      and c.component_type in ZONE_TYPES
                      and c.id not in supplied)

    # ---- state operations -----------------------------------------------
    def fail(self, component_id: str, failure_type: FailureType, sim_time: int,
             severity: float = 1.0, description: str = "") -> Component:
        component = self._require(component_id)
        failure_type = FailureType(failure_type)
        if component.component_type not in FAILURE_TARGETS[failure_type]:
            raise InvalidStateTransition(
                f"{failure_type.value} cannot apply to "
                f"{component.component_type.value}")
        if component.in_maintenance:
            raise InvalidStateTransition(f"{component_id} is in maintenance")
        fault = Fault(failure_type=failure_type, severity=severity,
                      started_at=sim_time, description=description)
        if failure_type in TOTAL_FAILURES and fault.severity != 1:
            raise InvalidStateTransition(
                f"{failure_type.value} requires severity 1.0")
        if component.fault:
            if fault.severity <= component.fault.severity:
                raise InvalidStateTransition(
                    f"{component_id} already has an equal or worse fault")
            # Escalation: the outage is measured from the first fault.
            fault.started_at = component.fault.started_at
        component.fault = fault
        return self._touch(component, sim_time)

    def repair(self, component_id: str, sim_time: int) -> Component:
        component = self._require(component_id)
        if not component.fault:
            raise InvalidStateTransition(f"{component_id} has no fault to repair")
        if sim_time < component.fault.started_at:
            raise InvalidStateTransition("Repair cannot precede the failure")
        component.fault = None
        component.in_maintenance = False
        return self._touch(component, sim_time)

    def isolate(self, component_id: str, sim_time: int) -> Component:
        """Switch off / open (breakers) / close (valves)."""
        return self._toggle(component_id, "isolated", True, sim_time)

    def reconnect(self, component_id: str, sim_time: int) -> Component:
        return self._toggle(component_id, "isolated", False, sim_time)

    def start_maintenance(self, component_id: str, sim_time: int) -> Component:
        return self._toggle(component_id, "in_maintenance", True, sim_time)

    def end_maintenance(self, component_id: str, sim_time: int) -> Component:
        if self._require(component_id).fault:
            raise InvalidStateTransition(
                f"{component_id} is faulted: use repair")
        return self._toggle(component_id, "in_maintenance", False, sim_time)

    def _toggle(self, component_id: str, field: str, value: bool,
                sim_time: int) -> Component:
        component = self._require(component_id)
        if getattr(component, field) == value:
            raise InvalidStateTransition(
                f"{component_id}: {field} is already {value}")
        setattr(component, field, value)
        return self._touch(component, sim_time)

    def _touch(self, component: Component, sim_time: int) -> Component:
        component.last_updated = sim_time
        return component.model_copy(deep=True)
