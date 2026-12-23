
from pathlib import Path

import osmnx as ox

# Project paths
BASE_DIR = Path(__file__).resolve().parents[1]
OUTPUT_DIR = BASE_DIR / "data" / "geojson"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Verified OpenStreetMap relation
RELATION_ID = "R11312801"

print("NEXUS | Kozhikode Boundary Downloader")
print("-" * 45)

# Retrieve the municipal boundary
boundary = ox.geocode_to_gdf(
    RELATION_ID,
    by_osmid=True,
)

# Basic validation
if boundary.empty:
    raise RuntimeError("No boundary returned by OpenStreetMap.")

geometry = boundary.geometry.iloc[0]

if geometry.geom_type not in ("Polygon", "MultiPolygon"):
    raise RuntimeError(f"Unexpected geometry: {geometry.geom_type}")

# Calculate area using UTM Zone 43N
area_km2 = boundary.to_crs(32643).area.iloc[0] / 1_000_000

# Save GeoJSON in WGS84
output_file = OUTPUT_DIR / "kozhikode_boundary.geojson"
boundary.to_crs(4326).to_file(output_file, driver="GeoJSON")

print(f"Boundary: {boundary.iloc[0]['display_name']}")
print(f"OSM relation: {RELATION_ID}")
print(f"Geometry: {geometry.geom_type}")
print(f"Area: {area_km2:.2f} km²")
print(f"Bounds: {boundary.total_bounds}")
print(f"Saved to: {output_file}")

print("\nBoundary download completed.")
