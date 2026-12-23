from pathlib import Path
import hashlib
import json
from datetime import datetime, timezone

import geopandas as gpd
import pandas as pd

BASE = Path(__file__).resolve().parents[1]
INPUTS = {
    "boundary": BASE / "data/geojson/kozhikode_boundary.geojson",
    "road_nodes": BASE / "data/geojson/kozhikode_road_nodes.geojson",
    "road_edges": BASE / "data/geojson/kozhikode_road_edges.geojson",
    "facilities": BASE / "data/geojson/kozhikode_facilities.geojson",
}
OUT = BASE / "data/processed/city"
OUT.mkdir(parents=True, exist_ok=True)
CITY = "Kozhikode"


def clean(value):
    if value is None:
        return None
    if isinstance(value, (list, tuple, set)):
        return "; ".join(map(str, value))
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


def make_id(layer, row):
    if layer == "road_nodes" and row.get("osmid") is not None:
        return f"road_node_{clean(row.get('osmid'))}"
    if layer == "road_edges" and row.get("u") is not None and row.get("v") is not None:
        return f"road_edge_{clean(row.get('u'))}_{clean(row.get('v'))}_{clean(row.get('key'))}"
    if row.get("element") is not None and row.get("osmid") is not None:
        return f"{layer}_{clean(row.get('element'))}_{clean(row.get('osmid'))}"
    geom = row.geometry.wkb if row.geometry is not None else b""
    extra = "|".join(str(row.get(k, "")) for k in ("name", "category", "amenity", "highway"))
    return f"{layer}_{hashlib.sha1(geom + extra.encode()).hexdigest()[:16]}"


def main():
    print("\nPROJECT NEXUS | KOZHIKODE CITY DATA INTEGRATION")
    print("=" * 55)

    layers = {}
    for name, path in INPUTS.items():
        if not path.exists():
            raise FileNotFoundError(f"Missing {name} file: {path}")
        gdf = gpd.read_file(path)
        if gdf.empty:
            raise RuntimeError(f"{name} dataset is empty: {path}")
        if gdf.crs is None:
            raise RuntimeError(f"{name} dataset has no CRS: {path}")
        layers[name] = gdf.to_crs("EPSG:4326")
        print(f"Loaded {name}: {len(gdf):,} features")

    city_boundary = layers["boundary"].geometry.union_all()
    summaries = {}
    coverage = {}

    for name, original in layers.items():
        gdf = original.copy()

        if name == "boundary":
            gdf["nexus_category"] = "administrative_boundary"
            gdf["nexus_name"] = CITY
        elif name == "road_nodes":
            gdf["nexus_category"] = "road_network_node"
            gdf["nexus_name"] = gdf["name"] if "name" in gdf.columns else None
        elif name == "road_edges":
            gdf["nexus_category"] = (
                gdf["highway"].apply(clean) if "highway" in gdf.columns else "road"
            )
            gdf["nexus_name"] = gdf["name"] if "name" in gdf.columns else None
        else:
            gdf["nexus_category"] = (
                gdf["category"].fillna("other").astype(str)
                if "category" in gdf.columns else "other"
            )
            gdf["nexus_name"] = (
                gdf["name"].fillna("Unnamed facility").astype(str)
                if "name" in gdf.columns else "Unnamed facility"
            )

        gdf["nexus_layer"] = name
        gdf["nexus_city"] = CITY
        gdf["nexus_source"] = "OpenStreetMap"
        gdf["nexus_id"] = [make_id(name, row) for _, row in gdf.iterrows()]

        for col in gdf.columns:
            if col != gdf.geometry.name and gdf[col].dtype == "object":
                gdf[col] = gdf[col].apply(clean)

        usable = gdf.geometry.notna() & ~gdf.geometry.is_empty
        outside = 0 if name == "boundary" else int(
            (~gdf.loc[usable].geometry.intersects(city_boundary)).sum()
        )
        coverage[name] = {"features_not_intersecting_boundary": outside}

        output = OUT / f"kozhikode_{name}.geojson"
        gdf.to_file(output, driver="GeoJSON")

        summaries[name] = {
            "features": int(len(gdf)),
            "geometry_types": {
                str(k): int(v)
                for k, v in gdf.geometry.geom_type.value_counts().items()
            },
            "null_geometries": int(gdf.geometry.isna().sum()),
            "empty_geometries": int(gdf.geometry.is_empty.sum()),
            "invalid_geometries": int(
                (~gdf.geometry.is_valid & gdf.geometry.notna()).sum()
            ),
            "crs": str(gdf.crs),
            "file": output.name,
        }
        layers[name] = gdf
        print(f"Prepared and exported {name}: {len(gdf):,}")

    facility_counts = {
        str(k): int(v)
        for k, v in layers["facilities"]["nexus_category"].value_counts().items()
    }
    road_classes = {
        str(k): int(v)
        for k, v in layers["road_edges"]["nexus_category"].value_counts().items()
    }

    manifest = {
        "project": "PROJECT NEXUS",
        "city": CITY,
        "source": "OpenStreetMap",
        "attribution": "© OpenStreetMap contributors",
        "license": "Open Database License (ODbL)",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "crs": "EPSG:4326",
        "schema_version": "1.0",
        "common_fields": [
            "nexus_id", "nexus_layer", "nexus_category",
            "nexus_name", "nexus_city", "nexus_source"
        ],
        "layers": summaries,
        "boundary_coverage": coverage,
        "facility_category_counts": facility_counts,
        "road_edge_class_counts": road_classes,
        "notes": [
            "Road edges retain their directed-network representation.",
            "Directed edge counts and lengths are not unique physical-road counts or lengths.",
            "OpenStreetMap is community-maintained and may be incomplete.",
            "Common NEXUS fields are added while source attributes are preserved."
        ]
    }

    (OUT / "kozhikode_city_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (OUT / "README.txt").write_text(
        "PROJECT NEXUS - KOZHIKODE CITY DATA LAYER\n"
        "Layers: boundary, road_nodes, road_edges, facilities (GeoJSON).\n"
        "Common fields: nexus_id, nexus_layer, nexus_category, nexus_name, "
        "nexus_city, nexus_source.\n"
        "Source attribution: © OpenStreetMap contributors. ODbL applies.\n"
        "OpenStreetMap is community-maintained; data may be incomplete.\n",
        encoding="utf-8"
    )

    print("\nINTEGRATION SUMMARY")
    print("-" * 40)
    print("Total features:", f"{sum(x['features'] for x in summaries.values()):,}")
    for name, info in summaries.items():
        print(f"{name}: {info['features']:,}")
    print("\nOutput folder:", OUT)
    print("Manifest: kozhikode_city_manifest.json")
    print("City data integration completed.")


if __name__ == "__main__":
    main()
