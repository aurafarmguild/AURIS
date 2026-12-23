from pathlib import Path
import hashlib
import time

import geopandas as gpd
import osmnx as ox
import pandas as pd
from shapely.geometry import box

# ==================================================
# 1. CONFIGURATION
# ==================================================
BASE_DIR = Path(__file__).resolve().parents[1]
BOUNDARY_FILE = BASE_DIR / "data" / "geojson" / "kozhikode_boundary.geojson"
OUTPUT_DIR = BASE_DIR / "data" / "geojson"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_FILE = OUTPUT_DIR / "kozhikode_facilities.geojson"

TILE_SIZE_DEG = 0.05
MAX_ATTEMPTS = 2
RETRY_DELAYS_SECONDS = [30]
MAX_SUBDIVISION_DEPTH = 2  # 0.05 -> 0.025 -> 0.0125 degrees
PAUSE_BETWEEN_CHILD_QUERIES = 5

# ==================================================
# 2. OPENSTREETMAP CONFIGURATION
# ==================================================
ox.settings.overpass_url = "https://overpass.private.coffee/api"
ox.settings.overpass_rate_limit = False
ox.settings.requests_timeout = 300
ox.settings.use_cache = True

# ==================================================
# 3. FACILITY TAGS
# ==================================================
FACILITY_TAGS = {
    "amenity": [
        "hospital", "clinic", "doctors", "dentist", "police",
        "fire_station", "school", "college", "university", "bus_station",
    ],
    "healthcare": ["hospital", "clinic", "doctor", "health_centre"],
    "railway": ["station", "halt"],
    "public_transport": ["station"],
}

AMENITY_CATEGORIES = {
    "hospital": "healthcare", "clinic": "healthcare",
    "doctors": "healthcare", "dentist": "healthcare",
    "police": "emergency", "fire_station": "emergency",
    "school": "education", "college": "education",
    "university": "education", "bus_station": "transport",
}
HEALTHCARE_CATEGORIES = {
    "hospital": "healthcare", "clinic": "healthcare",
    "doctor": "healthcare", "health_centre": "healthcare",
}


def get_category(row):
    amenity = row.get("amenity")
    healthcare = row.get("healthcare")
    railway = row.get("railway")
    public_transport = row.get("public_transport")
    if isinstance(amenity, str) and amenity in AMENITY_CATEGORIES:
        return AMENITY_CATEGORIES[amenity]
    if isinstance(healthcare, str) and healthcare in HEALTHCARE_CATEGORIES:
        return HEALTHCARE_CATEGORIES[healthcare]
    if railway in ("station", "halt") or public_transport == "station":
        return "transport"
    return "other"


def normalize_values(gdf):
    for column in gdf.columns:
        if column == "geometry":
            continue
        if gdf[column].dtype == "object":
            gdf[column] = gdf[column].apply(
                lambda value: "; ".join(map(str, value))
                if isinstance(value, (list, tuple, set))
                else str(value) if isinstance(value, dict)
                else value
            )
    return gdf


def generate_tiles(polygon):
    minx, miny, maxx, maxy = polygon.bounds
    tiles = []
    x = minx
    while x < maxx:
        next_x = min(x + TILE_SIZE_DEG, maxx)
        y = miny
        while y < maxy:
            next_y = min(y + TILE_SIZE_DEG, maxy)
            tile = box(x, y, next_x, next_y)
            if tile.intersects(polygon):
                tiles.append(tile)
            y = next_y
        x = next_x
    return tiles


def get_checkpoint_dir(polygon):
    signature_source = (
        polygon.wkb + str(TILE_SIZE_DEG).encode("utf-8")
        + repr(FACILITY_TAGS).encode("utf-8")
    )
    signature = hashlib.sha256(signature_source).hexdigest()[:12]
    folder = BASE_DIR / "data" / "checkpoints" / f"facilities_{signature}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def combine_gdfs(frames):
    nonempty = [frame for frame in frames if frame is not None and not frame.empty]
    if not nonempty:
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    combined = gpd.GeoDataFrame(
        pd.concat(nonempty), geometry="geometry", crs="EPSG:4326"
    )
    return combined[~combined.index.duplicated(keep="first")]


def split_into_four(tile):
    minx, miny, maxx, maxy = tile.bounds
    midx = (minx + maxx) / 2
    midy = (miny + maxy) / 2
    return [
        box(minx, miny, midx, midy),
        box(midx, miny, maxx, midy),
        box(minx, midy, midx, maxy),
        box(midx, midy, maxx, maxy),
    ]


def download_tile_with_subdivision(tile, checkpoint_file, label, depth=0):
    # Reuse a completed tile/subtile checkpoint.
    if checkpoint_file.exists():
        try:
            cached = pd.read_pickle(checkpoint_file)
            print(f"  Reusing checkpoint {checkpoint_file.name} ({len(cached)} features)")
            return cached
        except Exception as error:
            print(f"  Invalid checkpoint {checkpoint_file.name}: {error}; redownloading")
            checkpoint_file.unlink(missing_ok=True)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            print(f"  Query {label}, attempt {attempt}/{MAX_ATTEMPTS}...")
            result = ox.features.features_from_polygon(tile, tags=FACILITY_TAGS)
            result.to_pickle(checkpoint_file)  # Empty results are checkpointed too.
            print(f"  Saved {checkpoint_file.name}: {len(result)} features")
            return result
        except Exception as error:
            print(f"  Query {label} failed: {error}")
            if attempt < MAX_ATTEMPTS:
                delay = RETRY_DELAYS_SECONDS[attempt - 1]
                print(f"  Waiting {delay} seconds...")
                time.sleep(delay)

    if depth >= MAX_SUBDIVISION_DEPTH:
        print(f"  Subdivision limit reached for {label}; this area remains incomplete.")
        return None

    print(f"  Splitting {label} into 4 smaller areas (level {depth + 1})...")
    child_results = []
    for child_number, child_tile in enumerate(split_into_four(tile), start=1):
        child_checkpoint = checkpoint_file.with_name(
            f"{checkpoint_file.stem}_s{depth + 1}_{child_number}{checkpoint_file.suffix}"
        )
        child_label = f"{label}.{child_number}"
        child_result = download_tile_with_subdivision(
            child_tile, child_checkpoint, child_label, depth + 1
        )
        if child_result is None:
            return None
        child_results.append(child_result)
        time.sleep(PAUSE_BETWEEN_CHILD_QUERIES)

    combined_children = combine_gdfs(child_results)
    combined_children.to_pickle(checkpoint_file)
    print(f"  Combined subtile checkpoint saved: {checkpoint_file.name}")
    return combined_children


def download_facilities(polygon):
    tiles = generate_tiles(polygon)
    checkpoint_dir = get_checkpoint_dir(polygon)
    print(f"\nTotal geographic tiles: {len(tiles)}")
    print(f"Checkpoint folder: {checkpoint_dir}")

    results = []
    failed_tiles = []
    for index, tile in enumerate(tiles, start=1):
        print(f"\nProcessing tile {index}/{len(tiles)}...")
        checkpoint = checkpoint_dir / f"tile_{index:02d}.pkl"
        tile_result = download_tile_with_subdivision(
            tile, checkpoint, f"tile {index}"
        )
        if tile_result is None:
            failed_tiles.append(index)
        else:
            results.append(tile_result)

    print("\nTile download summary")
    print("-" * 40)
    print("Total tiles:", len(tiles))
    print("Failed tiles:", len(failed_tiles))
    if failed_tiles:
        print("Incomplete tile numbers:", failed_tiles)
        raise RuntimeError(
            "Some areas remain incomplete. Successful tile/subtile checkpoints were preserved. "
            "Run again to resume; completed checkpoints will be reused."
        )

    combined = combine_gdfs(results)
    return combined.loc[combined.geometry.intersects(polygon)].copy()


def main():
    print("\nNEXUS | Kozhikode Infrastructure Extractor")
    print("=" * 55)
    if not BOUNDARY_FILE.exists():
        raise FileNotFoundError(f"Boundary file not found: {BOUNDARY_FILE}")

    boundary = gpd.read_file(BOUNDARY_FILE)
    if boundary.empty:
        raise RuntimeError("Boundary file is empty.")
    polygon = boundary.to_crs(4326).geometry.iloc[0]

    print("\n1. CITY BOUNDARY")
    print("-" * 40)
    print("Boundary loaded successfully.")
    print("Geometry:", polygon.geom_type)
    print("\n2. DOWNLOADING INFRASTRUCTURE DATA")
    print("-" * 40)
    print("Source: OpenStreetMap")
    print("Method: Geographic tiles with checkpoints and recursive subdivision")

    facilities = download_facilities(polygon)

    print("\n3. CLASSIFYING FACILITIES")
    print("-" * 40)
    facilities = facilities.reset_index()
    facilities["category"] = facilities.apply(get_category, axis=1)
    if "name" not in facilities.columns:
        facilities["name"] = None
    facilities["name"] = facilities["name"].fillna("Unnamed facility")
    facilities = normalize_values(facilities).to_crs(4326)

    print("\n4. EXPORTING DATA")
    print("-" * 40)
    facilities.to_file(OUTPUT_FILE, driver="GeoJSON")
    print("Saved to:", OUTPUT_FILE)

    print("\n5. FACILITY STATISTICS")
    print("-" * 40)
    print("Total facilities:", f"{len(facilities):,}")
    if not facilities.empty:
        print("\nFacilities by category:")
        for category, count in facilities["category"].value_counts().items():
            print(f"{category}: {count:,}")
        display_columns = [c for c in ["name", "category", "amenity", "healthcare", "railway", "public_transport"] if c in facilities.columns]
        print("\nSample facilities:")
        print(facilities[display_columns].head(15).to_string(index=False))
    print("\nNEXUS infrastructure extraction completed!")


if __name__ == "__main__":
    main()
