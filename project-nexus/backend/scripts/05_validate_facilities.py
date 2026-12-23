from pathlib import Path
import pandas as pd
import geopandas as gpd
import folium
from folium.plugins import MarkerCluster, MeasureControl

BASE_DIR = Path(__file__).resolve().parents[1]
BOUNDARY_FILE = BASE_DIR / "data" / "geojson" / "kozhikode_boundary.geojson"
FACILITIES_FILE = BASE_DIR / "data" / "geojson" / "kozhikode_facilities.geojson"
REPORT_DIR = BASE_DIR / "data" / "reports"
MAP_DIR = BASE_DIR / "data" / "maps"
REPORT_DIR.mkdir(parents=True, exist_ok=True)
MAP_DIR.mkdir(parents=True, exist_ok=True)
REPORT_FILE = REPORT_DIR / "facilities_validation.txt"
MAP_FILE = MAP_DIR / "kozhikode_facilities_map.html"

COLORS = {"healthcare": "red", "education": "blue", "emergency": "orange", "transport": "green", "other": "gray"}


def main():
    print("\nNEXUS | Facility Data Validation")
    print("=" * 55)
    for path in (BOUNDARY_FILE, FACILITIES_FILE):
        if not path.exists():
            raise FileNotFoundError(f"Required file not found: {path}")

    boundary = gpd.read_file(BOUNDARY_FILE).to_crs("EPSG:4326")
    facilities = gpd.read_file(FACILITIES_FILE).to_crs("EPSG:4326")
    if boundary.empty or facilities.empty:
        raise RuntimeError("Boundary or facilities dataset is empty.")
    city = boundary.geometry.union_all()

    null_geom = int(facilities.geometry.isna().sum())
    empty_geom = int(facilities.geometry.is_empty.sum())
    valid_geom = facilities.geometry.notna() & ~facilities.geometry.is_empty
    invalid_geom = int((~facilities.loc[valid_geom].geometry.is_valid).sum())
    usable = facilities.loc[valid_geom].copy()
    outside = int((~usable.geometry.intersects(city)).sum())

    if "name" in facilities:
        names = facilities["name"].fillna("").astype(str).str.strip().str.lower()
        missing_names = int(names.isin(["", "nan", "none", "unnamed facility"]).sum())
    else:
        missing_names = len(facilities)
    missing_categories = int(facilities["category"].isna().sum()) if "category" in facilities else len(facilities)

    identity_cols = [c for c in ("element", "osmid") if c in facilities.columns]
    duplicate_ids = int(facilities.duplicated(subset=identity_cols).sum()) if len(identity_cols) == 2 else None
    bounds = facilities.total_bounds
    minx, miny, maxx, maxy = bounds
    coordinate_ranges_valid = (-180 <= minx <= 180 and -180 <= maxx <= 180 and -90 <= miny <= 90 and -90 <= maxy <= 90)
    category_counts = facilities["category"].fillna("missing").value_counts().to_dict() if "category" in facilities else {}

    print("\nDATASET OVERVIEW")
    print(f"Facilities: {len(facilities):,}")
    print(f"CRS: {facilities.crs}")
    print(f"Geometry types: {facilities.geometry.geom_type.value_counts().to_dict()}")
    print("\nGEOMETRY CHECKS")
    print(f"Null geometries: {null_geom}")
    print(f"Empty geometries: {empty_geom}")
    print(f"Invalid geometries: {invalid_geom}")
    print(f"Not intersecting city boundary: {outside}")
    print("\nATTRIBUTE CHECKS")
    print(f"Missing/placeholder names: {missing_names}")
    print(f"Missing categories: {missing_categories}")
    print(f"Duplicate OSM IDs: {duplicate_ids if duplicate_ids is not None else 'not checked (identity columns unavailable)'}")
    print(f"Category counts: {category_counts}")
    print("\nCOORDINATE CHECK")
    print(f"Bounds [min_lon, min_lat, max_lon, max_lat]: {bounds.tolist()}")
    print(f"Valid longitude/latitude ranges: {coordinate_ranges_valid}")

    report = [
        "PROJECT NEXUS - KOZHIKODE FACILITY VALIDATION", "=" * 55,
        f"Total facilities: {len(facilities)}", f"CRS: {facilities.crs}",
        f"Geometry types: {facilities.geometry.geom_type.value_counts().to_dict()}",
        f"Null geometries: {null_geom}", f"Empty geometries: {empty_geom}",
        f"Invalid geometries: {invalid_geom}", f"Outside city boundary: {outside}",
        f"Missing/placeholder names: {missing_names}", f"Missing categories: {missing_categories}",
        f"Duplicate OSM IDs: {duplicate_ids}", f"Category counts: {category_counts}",
        f"Bounds: {bounds.tolist()}", f"Coordinate ranges valid: {coordinate_ranges_valid}",
        "Note: OSM is community-maintained; these checks assess data consistency, not completeness."
    ]
    REPORT_FILE.write_text("\n".join(report), encoding="utf-8")

    print("\nBUILDING INTERACTIVE MAP")
    center = city.representative_point()
    m = folium.Map(location=[center.y, center.x], zoom_start=12, tiles="OpenStreetMap", control_scale=True)
    folium.GeoJson(boundary, name="Kozhikode boundary", style_function=lambda _: {"color": "white", "weight": 2, "fill": False}).add_to(m)
    layers = {cat: MarkerCluster(name=cat.title()).add_to(m) for cat in COLORS}
    inside = usable.loc[usable.geometry.intersects(city)]

    for _, row in inside.iterrows():
        category = str(row.get("category", "other") or "other").lower()
        if category not in layers:
            category = "other"
        name = str(row.get("name", "Unnamed facility") or "Unnamed facility")
        if name.strip().lower() in ("", "nan", "none"):
            name = "Unnamed facility"
        point = row.geometry.representative_point()
        details = [f"<b>{name}</b>", f"Category: {category.title()}"]
        for field in ("amenity", "healthcare", "railway", "public_transport"):
            value = row.get(field)
            if pd.notna(value):
                details.append(f"{field}: {value}")
        folium.Marker([point.y, point.x], tooltip=name, popup=folium.Popup("<br>".join(details), max_width=300), icon=folium.Icon(color=COLORS[category], icon="info-sign")).add_to(layers[category])

    folium.LayerControl(collapsed=False).add_to(m)
    MeasureControl(position="topleft").add_to(m)
    m.save(str(MAP_FILE))

    print("\nOUTPUTS")
    print(f"Validation report: {REPORT_FILE}")
    print(f"Interactive map: {MAP_FILE}")
    print("Validation and map generation completed.")


if __name__ == "__main__":
    main()
