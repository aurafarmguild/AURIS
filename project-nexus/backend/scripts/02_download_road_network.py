
from pathlib import Path

import osmnx as ox
import geopandas as gpd

# --------------------------------------------------
# PROJECT PATHS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[1]

BOUNDARY_FILE = (
    BASE_DIR / "data" / "geojson" / "kozhikode_boundary.geojson"
)

OUTPUT_DIR = BASE_DIR / "data" / "geojson"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

GRAPH_FILE = BASE_DIR / "data" / "processed" / "kozhikode_roads.graphml"

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

ox.settings.log_console = True
ox.settings.use_cache = True
ox.settings.timeout = 300

print("\nNEXUS | Kozhikode Road Network Extraction")
print("=" * 50)

# --------------------------------------------------
# LOAD BOUNDARY
# --------------------------------------------------

if not BOUNDARY_FILE.exists():
    raise FileNotFoundError(
        f"Boundary file not found: {BOUNDARY_FILE}"
    )

boundary = gpd.read_file(BOUNDARY_FILE)

if boundary.empty:
    raise ValueError("Boundary GeoJSON is empty.")

boundary = boundary.to_crs("EPSG:4326")
polygon = boundary.geometry.iloc[0]

print(f"Boundary loaded: {BOUNDARY_FILE.name}")

# --------------------------------------------------
# DOWNLOAD ROAD NETWORK
# --------------------------------------------------

print("\nDownloading road network from OpenStreetMap...")
print("This may take several minutes.")

G = ox.graph.graph_from_polygon(
    polygon,
    network_type="drive",
    simplify=True,
    retain_all=True,
    truncate_by_edge=True,
)

if G.number_of_nodes() == 0:
    raise RuntimeError("No road network nodes were downloaded.")

# --------------------------------------------------
# NETWORK STATISTICS
# --------------------------------------------------

nodes, edges = ox.convert.graph_to_gdfs(G)

total_road_length_km = edges["length"].sum() / 1000

print("\nROAD NETWORK STATISTICS")
print("-" * 50)

print(f"Nodes / junction points: {len(nodes):,}")
print(f"Road segments: {len(edges):,}")
print(f"Total road length: {total_road_length_km:,.2f} km")

# Road classifications
print("\nROAD CLASSIFICATIONS")

if "highway" in edges.columns:
    classifications = edges["highway"].explode().value_counts()

    for road_type, count in classifications.items():
        print(f"{road_type}: {count:,}")

# --------------------------------------------------
# SAVE NETWORK
# --------------------------------------------------

GRAPH_FILE.parent.mkdir(parents=True, exist_ok=True)

ox.io.save_graphml(G, GRAPH_FILE)

# Export nodes and edges as GeoJSON
nodes_file = OUTPUT_DIR / "kozhikode_road_nodes.geojson"
edges_file = OUTPUT_DIR / "kozhikode_road_edges.geojson"

nodes.to_file(nodes_file, driver="GeoJSON")
edges.to_file(edges_file, driver="GeoJSON")

print("\nFILES SAVED")
print("-" * 50)
print(f"Graph: {GRAPH_FILE}")
print(f"Nodes: {nodes_file}")
print(f"Edges: {edges_file}")

print("\nRoad network extraction completed!")
