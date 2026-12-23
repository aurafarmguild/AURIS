"""Water engine: demo network, supply calculation and storage over time.

A volume-balance model, NOT a hydraulic simulation: there is no pressure,
head, friction or pipe velocity, and a burst does not leak water away.
Flows are m3/h and volumes m3.
"""
from .flow import FlowGraph
from .models import Component, ComponentType as T, Connection, NetworkType
from .network import InfrastructureNetwork

STEP_SECONDS = 60
SCALE = 1000  # calculate in integer litres per hour
UNLIMITED = 10 ** 15
SOURCE, SINK = ("source",), ("sink",)
PRIORITY = {T.CRITICAL_ZONE: 1, T.RESIDENTIAL_ZONE: 2, T.COMMERCIAL_ZONE: 3}


def build_initial_network() -> InfrastructureNetwork:
    """A virtual network. It does not describe any real Kozhikode asset."""
    network = InfrastructureNetwork()

    def add(cid, name, kind, capacity=None, demand=0, **attributes):
        network.add_component(Component(
            id=cid, name=name, component_type=kind, capacity=capacity,
            demand=demand, attributes=attributes, network=NetworkType.WATER))

    add("w_res", "Reservoir", T.RESERVOIR, 1200,
        storage_m3=50000, volume_m3=40000, inflow_m3h=800)
    add("w_intake", "Intake Pipeline", T.PIPELINE, 1200)
    add("w_wtp", "Treatment Facility", T.TREATMENT_FACILITY, 1000)
    add("w_pump", "Pumping Station", T.PUMPING_STATION, 900)
    add("w_main", "Rising Main", T.PIPELINE, 900)
    add("w_tank", "Storage Tank", T.STORAGE_TANK, 900,
        storage_m3=1200, volume_m3=1200)
    add("w_trunk", "Distribution Pipe", T.PIPELINE, 900)
    add("w_pipe_a", "Pipeline A", T.PIPELINE, 400)
    add("w_pipe_b", "Pipeline B", T.PIPELINE, 400)
    add("w_valve_a", "Valve A", T.VALVE, 400)
    add("w_valve_b", "Valve B", T.VALVE, 400)
    add("w_zone_a", "Zone A Residential", T.RESIDENTIAL_ZONE, demand=250)
    add("w_zone_b", "Zone B Residential", T.RESIDENTIAL_ZONE, demand=200)
    add("w_zone_com", "Commercial Zone", T.COMMERCIAL_ZONE, demand=100)
    add("w_zone_crit", "Critical Facility", T.CRITICAL_ZONE, demand=50)

    for source, target in [
        ("w_res", "w_intake"), ("w_intake", "w_wtp"), ("w_wtp", "w_pump"),
        ("w_pump", "w_main"), ("w_main", "w_tank"), ("w_tank", "w_trunk"),
        ("w_trunk", "w_pipe_a"), ("w_pipe_a", "w_valve_a"),
        ("w_trunk", "w_pipe_b"), ("w_pipe_b", "w_valve_b"),
        ("w_valve_a", "w_zone_a"), ("w_valve_a", "w_zone_com"),
        ("w_valve_b", "w_zone_b"),
        ("w_valve_a", "w_zone_crit"), ("w_valve_b", "w_zone_crit"),
    ]:
        network.add_connection(Connection(
            id=f"{source}__{target}", source_id=source, target_id=target,
            connection_type="pipe_link"))
    return network


def _units(rate, availability: float = 1.0) -> int:
    if availability <= 0:
        return 0
    return UNLIMITED if rate is None else round(rate * availability * SCALE)


def _per_step(volume_m3: float) -> int:
    """Highest rate that would move this volume in one step."""
    return int(volume_m3 * 3600 / STEP_SECONDS * SCALE)


def _build_graph(components, connections):
    graph = FlowGraph()
    for c in components:
        inlet, outlet = (c.id, "in"), (c.id, "out")
        limit = _units(c.capacity, c.availability)
        if c.component_type == T.STORAGE_TANK:
            # Stored water joins at "mid", so it also obeys the outlet limit.
            graph.add_edge(inlet, (c.id, "mid"), _units(None, c.availability))
            graph.add_edge((c.id, "mid"), outlet, limit)
        else:
            graph.add_edge(inlet, outlet, limit)
        if c.component_type == T.RESERVOIR:
            graph.add_edge(SOURCE, inlet, _per_step(c.attributes["volume_m3"]))
    for link in connections:
        graph.add_edge((link.source_id, "out"), (link.target_id, "in"),
                       _units(link.capacity, 1.0 if link.in_service else 0.0))
    return graph


def _add_storage(graph, tanks):
    for tank in tanks:
        graph.add_edge(SOURCE, (tank.id, "mid"),
                       _per_step(tank.attributes["volume_m3"]))


def calculate(network: InfrastructureNetwork) -> dict:
    """Flow rates for the current state. Does not change the network."""
    components = network.components(NetworkType.WATER)
    connections = network.connections(NetworkType.WATER)
    tanks = [c for c in components if c.component_type == T.STORAGE_TANK]
    reservoirs = [c for c in components if c.component_type == T.RESERVOIR]
    zones = sorted(
        (c for c in components if c.component_type in PRIORITY),
        key=lambda z: (z.attributes.get("priority", PRIORITY[z.component_type]),
                       z.id))

    # 1. Decide what each zone gets, by priority, using every water source.
    graph = _build_graph(components, connections)
    _add_storage(graph, tanks)
    for zone in zones:
        graph.add_edge((zone.id, "out"), SINK, _units(zone.demand))
        graph.augment(SOURCE, SINK)
    allocated = {z.id: graph.flow((z.id, "out"), SINK) for z in zones}

    # 2. Route it again using pumped water first, storage only for the rest.
    graph = _build_graph(components, connections)
    for zone in zones:
        graph.add_edge((zone.id, "out"), SINK, allocated[zone.id])
    graph.augment(SOURCE, SINK)
    _add_storage(graph, tanks)
    graph.augment(SOURCE, SINK)
    drawn = {t.id: graph.flow(SOURCE, (t.id, "mid")) for t in tanks}

    # 3. Refill tanks from whatever pumped supply is left.
    for tank in tanks:
        graph.block(SOURCE, (tank.id, "mid"))
    for tank in tanks:
        space = tank.attributes["storage_m3"] - tank.attributes["volume_m3"]
        graph.add_edge((tank.id, "mid"), SINK, _per_step(max(0, space)))
        graph.augment(SOURCE, SINK)

    zone_results = []
    for zone in sorted(zones, key=lambda z: z.id):
        delivered = allocated[zone.id] / SCALE
        unserved = round(zone.demand - delivered, 3)
        zone_results.append({
            "id": zone.id, "name": zone.name, "demand_m3h": zone.demand,
            "delivered_m3h": delivered, "unserved_m3h": max(0.0, unserved),
            "supply": ("FULL" if unserved <= 0 else
                       "PARTIAL" if delivered > 0 else "NONE"),
            # Share of demand met. A stand-in indicator, not a pressure.
            "pressure_proxy": (round(delivered / zone.demand, 4)
                               if zone.demand else 1.0),
            "unmet_volume_m3": zone.attributes.get("unmet_m3", 0.0)})

    tank_results = []
    for tank in tanks:
        volume = tank.attributes["volume_m3"]
        storage = tank.attributes["storage_m3"]
        inflow = graph.flow((tank.id, "mid"), SINK) / SCALE
        outflow = drawn[tank.id] / SCALE
        net = round(inflow - outflow, 3)  # relative to water passing through
        tank_results.append({
            "id": tank.id, "name": tank.name, "volume_m3": volume,
            "storage_m3": storage,
            "level": round(volume / storage, 4) if storage else 0.0,
            "net_flow_m3h": net,
            "hours_to_empty": round(volume / -net, 3) if net < 0 else None})

    reservoir_results = []
    for r in reservoirs:
        reservoir_results.append({
            "id": r.id, "name": r.name,
            "volume_m3": r.attributes["volume_m3"],
            "storage_m3": r.attributes["storage_m3"],
            "inflow_m3h": r.attributes["inflow_m3h"],
            "outflow_m3h": graph.flow(SOURCE, (r.id, "in")) / SCALE})

    component_results = []
    for c in components:
        outlet_from = (c.id, "mid") if c.component_type == T.STORAGE_TANK else (c.id, "in")
        load = graph.flow(outlet_from, (c.id, "out")) / SCALE
        limit = None if c.capacity is None else round(c.capacity * c.availability, 3)
        component_results.append({
            "id": c.id, "name": c.name, "type": c.component_type.value,
            "status": c.status.value, "availability": c.availability,
            "capacity_m3h": c.capacity, "effective_capacity_m3h": limit,
            "load_m3h": load,
            "utilisation": round(load / limit, 4) if limit else None})

    demand = sum(z["demand_m3h"] for z in zone_results)
    delivered = sum(z["delivered_m3h"] for z in zone_results)
    return {
        "summary": {
            "demand_m3h": demand,
            "delivered_m3h": delivered,
            "unserved_m3h": round(demand - delivered, 3),
            "pumping_capacity_m3h": sum(
                c.capacity * c.availability for c in components
                if c.component_type == T.PUMPING_STATION),
            "stored_volume_m3": sum(
                x["volume_m3"] for x in tank_results + reservoir_results),
            "failed_components": [c.id for c in components
                                  if c.status.value == "FAILED"],
            "affected_zones": [z["id"] for z in zone_results
                               if z["supply"] != "FULL"],
        },
        "components": component_results,
        "connections": [{
            "id": x.id, "source_id": x.source_id, "target_id": x.target_id,
            "in_service": x.in_service,
            "flow_m3h": graph.flow((x.source_id, "out"),
                                   (x.target_id, "in")) / SCALE,
        } for x in connections],
        "zones": zone_results,
        "tanks": tank_results,
        "reservoirs": reservoir_results,
    }


def step(network: InfrastructureNetwork, result: dict, seconds: int) -> None:
    """Move stored water forward using rates from calculate()."""
    hours = seconds / 3600

    def clamp(volume, storage):
        volume = round(min(max(volume, 0.0), storage), 6)
        return 0.0 if volume < 0.001 else volume

    for r in result["reservoirs"]:
        net = r["inflow_m3h"] - r["outflow_m3h"]
        network.set_attributes(r["id"], volume_m3=clamp(
            r["volume_m3"] + net * hours, r["storage_m3"]))
    for t in result["tanks"]:
        network.set_attributes(t["id"], volume_m3=clamp(
            t["volume_m3"] + t["net_flow_m3h"] * hours, t["storage_m3"]))
    for z in result["zones"]:
        if z["unserved_m3h"]:
            network.set_attributes(z["id"], unmet_m3=round(
                z["unmet_volume_m3"] + z["unserved_m3h"] * hours, 6))
