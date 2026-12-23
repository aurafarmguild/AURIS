
from pathlib import Path

import networkx as nx
import osmnx as ox

BASE_DIR = Path(__file__).resolve().parents[1]

GRAPH_FILE = (
    BASE_DIR / "data" / "processed" / "kozhikode_roads.graphml"
)

print("\nNEXUS | Road Network Validation")
print("=" * 50)

if not GRAPH_FILE.exists():
    raise FileNotFoundError(GRAPH_FILE)

# Load the saved graph
G = ox.load_graphml(GRAPH_FILE)

# Basic graph information
print("\n1. GRAPH INFORMATION")
print("-" * 40)

print("Graph type:", type(G).__name__)
print("Directed:", G.is_directed())
print("Nodes:", G.number_of_nodes())
print("Directed edges:", G.number_of_edges())

# Convert to an undirected graph to estimate
# unique physical road sections.
undirected_graph = ox.convert.to_undirected(G)

unique_length_km = sum(
    data.get("length", 0)
    for _, _, data in undirected_graph.edges(data=True)
) / 1000

print("\n2. ROAD LENGTH")
print("-" * 40)

print(f"Directed edge length: "
      f"{sum(data.get('length', 0) for _, _, data in G.edges(data=True))/1000:.2f} km")

print(f"Undirected road length: {unique_length_km:.2f} km")

# Connectivity analysis
print("\n3. CONNECTIVITY")
print("-" * 40)

weak_components = list(nx.weakly_connected_components(G))

print("Weakly connected components:", len(weak_components))

largest_component = max(weak_components, key=len)

print("Largest component nodes:", len(largest_component))

largest_percentage = (
    len(largest_component) / G.number_of_nodes()
) * 100

print(f"Largest component coverage: {largest_percentage:.2f}%")

# Road classification
print("\n4. ROAD CLASSIFICATIONS")
print("-" * 40)

road_types = {}

for _, _, data in G.edges(data=True):
    highway = data.get("highway", "unknown")

    if isinstance(highway, list):
        for road_type in highway:
            road_types[road_type] = road_types.get(road_type, 0) + 1
    else:
        road_types[highway] = road_types.get(highway, 0) + 1

for road_type, count in sorted(
    road_types.items(),
    key=lambda item: item[1],
    reverse=True
):
    print(f"{road_type}: {count:,}")

print("\n5. VALIDATION SUMMARY")
print("-" * 40)

print("Graph loaded successfully.")
print("Graph structure inspected successfully.")
print("Connectivity analysis completed.")

print("\nNEXUS road network validation completed!")
