import sys
from pathlib import Path

# Make the backend directory available for imports.
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.services.city_data_service import city_data


def main():
    print("\nPROJECT NEXUS | CITY DATA ACCESS TEST")
    print("=" * 50)

    # 1. Test city boundary
    print("\n1. CITY BOUNDARY")
    boundary = city_data.get_boundary()
    print(f"Features: {len(boundary)}")
    print(f"Geometry: {boundary.geometry.iloc[0].geom_type}")

    # 2. Test road nodes
    print("\n2. ROAD NODES")
    nodes = city_data.get_road_nodes()
    print(f"Total nodes: {len(nodes):,}")

    # 3. Test road edges
    print("\n3. ROAD EDGES")
    edges = city_data.get_road_edges()
    print(f"Total edges: {len(edges):,}")

    # 4. Test all facilities
    print("\n4. FACILITIES")
    facilities = city_data.get_facilities()
    print(f"Total facilities: {len(facilities):,}")

    # 5. Test category filtering
    print("\n5. HEALTHCARE FACILITIES")
    healthcare = city_data.get_facilities(
        category="healthcare"
    )
    print(f"Healthcare facilities: {len(healthcare)}")

    # 6. Test name search
    print("\n6. FACILITY NAME SEARCH")
    hospitals = city_data.get_facilities(
        category="healthcare",
        name_contains="hospital",
    )
    print(f"Matching facilities: {len(hospitals)}")

    if not hospitals.empty:
        print(
            hospitals["nexus_name"]
            .head(5)
            .to_string(index=False)
        )

    # 7. Test complete summary
    print("\n7. CITY DATA SUMMARY")
    summary = city_data.get_summary()

    print(f"City: {summary['city']}")
    print(f"Total features: {summary['total_features']:,}")

    for layer, details in summary["layers"].items():
        print(
            f"{layer}: {details['features']:,} "
            f"features | CRS: {details['crs']}"
        )

    print("\nFacility categories:")
    for category, count in summary.get(
        "facility_categories", {}
    ).items():
        print(f"  {category}: {count}")

    print("\n" + "=" * 50)
    print("CITY DATA ACCESS TEST COMPLETED")


if __name__ == "__main__":
    main()