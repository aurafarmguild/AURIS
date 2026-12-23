"""Electricity engine: demo network and capacity-limited supply calculation.

This is a resource-flow model, NOT an AC power-flow simulation: there is no
voltage, frequency, reactive power, impedance or protection timing.
"""
from .flow import FlowGraph
from .models import Component, ComponentType as T, Connection, NetworkType
from .network import InfrastructureNetwork

SCALE = 1000  # calculate in integer watts
UNLIMITED = 10 ** 15
SOURCE, SINK = ("source",), ("sink",)
DEFAULT_PRIORITY = {T.CRITICAL_ZONE: 1, T.RESIDENTIAL_ZONE: 2,
                    T.COMMERCIAL_ZONE: 3}  # lower is served first


def build_initial_network() -> InfrastructureNetwork:
    """A virtual network. It does not describe any real Kozhikode asset."""
    network = InfrastructureNetwork()
    # id, name, type, capacity kW, demand kW
    for cid, name, kind, capacity, demand in [
        ("e_main", "Main Substation", T.MAIN_SUBSTATION, 10000, 0),
        ("e_feeder", "Primary Feeder", T.DISTRIBUTION_LINE, 8000, 0),
        ("e_sub", "Secondary Substation", T.SECONDARY_SUBSTATION, 8000, 0),
        ("e_cb_a", "Breaker A", T.CIRCUIT_BREAKER, 4000, 0),
        ("e_cb_b", "Breaker B", T.CIRCUIT_BREAKER, 4000, 0),
        ("e_tx_a", "Transformer A", T.TRANSFORMER, 3000, 0),
        ("e_tx_b", "Transformer B", T.TRANSFORMER, 3000, 0),
        ("e_line_a", "Distribution Line A", T.DISTRIBUTION_LINE, 3000, 0),
        ("e_line_b", "Distribution Line B", T.DISTRIBUTION_LINE, 3000, 0),
        ("e_cb_tie", "Tie Breaker (normally open)", T.CIRCUIT_BREAKER, 2000, 0),
        ("e_zone_a", "Zone A Residential", T.RESIDENTIAL_ZONE, None, 1500),
        ("e_zone_b", "Zone B Residential", T.RESIDENTIAL_ZONE, None, 1200),
        ("e_zone_com", "Commercial Zone", T.COMMERCIAL_ZONE, None, 800),
        ("e_zone_crit", "Critical Facility", T.CRITICAL_ZONE, None, 500),
    ]:
        network.add_component(Component(
            id=cid, name=name, component_type=kind, capacity=capacity,
            demand=demand, network=NetworkType.ELECTRICITY))
    for source, target in [
        ("e_main", "e_feeder"), ("e_feeder", "e_sub"),
        ("e_sub", "e_cb_a"), ("e_cb_a", "e_tx_a"), ("e_tx_a", "e_line_a"),
        ("e_sub", "e_cb_b"), ("e_cb_b", "e_tx_b"), ("e_tx_b", "e_line_b"),
        ("e_line_a", "e_zone_a"), ("e_line_a", "e_zone_com"),
        ("e_line_b", "e_zone_b"),
        ("e_line_a", "e_zone_crit"), ("e_line_b", "e_zone_crit"),  # dual fed
        ("e_line_b", "e_cb_tie"), ("e_cb_tie", "e_zone_a"),       # backup
    ]:
        network.add_connection(Connection(
            id=f"{source}__{target}", source_id=source, target_id=target,
            connection_type="power_link"))
    network.isolate("e_cb_tie", 0)
    return network


def _units(capacity, availability: float) -> int:
    if availability <= 0:
        return 0
    if capacity is None:
        return UNLIMITED
    return round(capacity * availability * SCALE)


def _feed_length(network, connections) -> dict:
    """Fewest links from a working source to each energised component."""
    energised = network.reachable(NetworkType.ELECTRICITY)
    lengths = {c.id: 0 for c in network.components(NetworkType.ELECTRICITY)
               if c.component_type == T.MAIN_SUBSTATION and c.id in energised}
    frontier = sorted(lengths)
    while frontier:
        following = []
        for link in connections:
            if (link.source_id in frontier and link.in_service
                    and link.capacity != 0 and link.target_id in energised
                    and link.target_id not in lengths):
                lengths[link.target_id] = lengths[link.source_id] + 1
                following.append(link.target_id)
        frontier = following
    return lengths


def calculate(network: InfrastructureNetwork) -> dict:
    """Pure function of the network state: same input, same output."""
    components = network.components(NetworkType.ELECTRICITY)
    connections = network.connections(NetworkType.ELECTRICITY)
    graph = FlowGraph()
    for c in components:
        graph.add_edge((c.id, "in"), (c.id, "out"),
                       _units(c.capacity, c.availability))
        if c.component_type == T.MAIN_SUBSTATION:
            graph.add_edge(SOURCE, (c.id, "in"), UNLIMITED)
    for link in connections:
        graph.add_edge((link.source_id, "out"), (link.target_id, "in"),
                       _units(link.capacity, 1.0 if link.in_service else 0.0))

    # Serve zones one at a time: highest priority first, then shortest feed
    # (so a backup route never takes supply from a normally fed zone), then id.
    lengths = _feed_length(network, connections)
    zones = [c for c in components if c.component_type in DEFAULT_PRIORITY]
    zones.sort(key=lambda z: (
        z.attributes.get("priority", DEFAULT_PRIORITY[z.component_type]),
        lengths.get(z.id, UNLIMITED), z.id))
    for zone in zones:
        graph.add_edge((zone.id, "out"), SINK, round(zone.demand * SCALE))
        graph.augment(SOURCE, SINK)

    zone_results = []
    for zone in sorted(zones, key=lambda z: z.id):
        delivered = graph.flow((zone.id, "out"), SINK) / SCALE
        unserved = round(zone.demand - delivered, 3)
        supply = ("FULL" if unserved <= 0 else
                  "PARTIAL" if delivered > 0 else "NONE")
        zone_results.append({
            "id": zone.id, "name": zone.name, "demand_kw": zone.demand,
            "delivered_kw": delivered, "unserved_kw": max(0.0, unserved),
            "supply": supply})

    short = {z["id"] for z in zone_results if z["supply"] != "FULL"}
    energised = network.reachable(NetworkType.ELECTRICITY)
    component_results = []
    for c in components:
        load = graph.flow((c.id, "in"), (c.id, "out")) / SCALE
        limit = (None if c.capacity is None
                 else round(c.capacity * c.availability, 3))
        component_results.append({
            "id": c.id, "name": c.name, "type": c.component_type.value,
            "status": c.status.value, "availability": c.availability,
            "energised": c.id in energised, "capacity_kw": c.capacity,
            "effective_capacity_kw": limit, "load_kw": load,
            "utilisation": round(load / limit, 4) if limit else None,
            # Running at its limit while something below it goes short.
            "constrained": bool(limit and load >= limit
                                and short & set(network.downstream_of(c.id))),
        })

    sources = [c for c in components if c.component_type == T.MAIN_SUBSTATION]
    demand = sum(z["demand_kw"] for z in zone_results)
    delivered = sum(z["delivered_kw"] for z in zone_results)
    return {
        "summary": {
            "installed_capacity_kw": sum(c.capacity or 0 for c in sources),
            "available_supply_kw": sum((c.capacity or 0) * c.availability
                                       for c in sources),
            "demand_kw": demand,
            "delivered_kw": delivered,
            "unserved_kw": round(demand - delivered, 3),
            "failed_components": [c.id for c in components
                                  if c.status.value == "FAILED"],
            "affected_zones": sorted(short),
        },
        "components": component_results,
        "connections": [{
            "id": x.id, "source_id": x.source_id, "target_id": x.target_id,
            "in_service": x.in_service,
            "flow_kw": graph.flow((x.source_id, "out"),
                                  (x.target_id, "in")) / SCALE,
        } for x in connections],
        "zones": zone_results,
    }
