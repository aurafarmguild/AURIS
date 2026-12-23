from pathlib import Path
from typing import Optional

import geopandas as gpd


class CityDataService:
    """
    Provides a shared interface for accessing NEXUS city data.

    All geographic data is loaded from the integrated GeoJSON files.
    Data is cached after the first load to avoid repeatedly reading files.
    """

    def __init__(self, city_name: str = "kozhikode"):
        self.city_name = city_name.lower()

        # Resolve the backend directory from this file's location.
        self.backend_dir = Path(__file__).resolve().parents[2]

        self.data_dir = (
            self.backend_dir / "data" / "processed" / "city"
        )

        # Maps logical layer names to their GeoJSON files.
        self.layer_files = {
            "boundary": f"{self.city_name}_boundary.geojson",
            "road_nodes": f"{self.city_name}_road_nodes.geojson",
            "road_edges": f"{self.city_name}_road_edges.geojson",
            "facilities": f"{self.city_name}_facilities.geojson",
        }

        # Stores already-loaded layers.
        self._cache = {}

    def get_layer(self, layer_name: str) -> gpd.GeoDataFrame:
        """
        Load a geographic layer or return its cached version.
        """

        if layer_name not in self.layer_files:
            available = ", ".join(self.layer_files.keys())
            raise ValueError(
                f"Unknown layer '{layer_name}'. "
                f"Available layers: {available}"
            )

        # Return cached data if already loaded.
        if layer_name in self._cache:
            return self._cache[layer_name].copy()

        file_name = self.layer_files[layer_name]
        file_path = self.data_dir / file_name

        if not file_path.exists():
            raise FileNotFoundError(
                f"City data file not found: {file_path}"
            )

        print(f"Loading city layer: {layer_name}")

        try:
            gdf = gpd.read_file(file_path)
        except Exception as error:
            raise RuntimeError(
                f"Could not load layer '{layer_name}': {error}"
            ) from error

        if gdf.empty:
            raise ValueError(
                f"The '{layer_name}' layer contains no features."
            )

        if gdf.crs is None:
            raise ValueError(
                f"The '{layer_name}' layer has no coordinate reference system."
            )

        # Standardize the coordinate system.
        gdf = gdf.to_crs(epsg=4326)

        # Cache the loaded layer.
        self._cache[layer_name] = gdf

        print(
            f"Loaded {len(gdf):,} features from {layer_name}"
        )

        return gdf.copy()

    def get_boundary(self) -> gpd.GeoDataFrame:
        """Return the Kozhikode city boundary."""
        return self.get_layer("boundary")

    def get_road_nodes(self) -> gpd.GeoDataFrame:
        """Return the city's road network nodes."""
        return self.get_layer("road_nodes")

    def get_road_edges(self) -> gpd.GeoDataFrame:
        """Return the city's road network edges."""
        return self.get_layer("road_edges")

    def get_facilities(
        self,
        category: Optional[str] = None,
        name_contains: Optional[str] = None,
    ) -> gpd.GeoDataFrame:
        """
        Return city facilities.

        Optional filters:
        - category: healthcare, education, emergency, transport
        - name_contains: search for part of a facility name
        """

        facilities = self.get_layer("facilities")

        if category:
            if "nexus_category" not in facilities.columns:
                raise ValueError(
                    "The facilities layer has no nexus_category column."
                )

            facilities = facilities[
                facilities["nexus_category"]
                .astype("string")
                .str.lower()
                == category.lower()
            ]

        if name_contains:
            if "nexus_name" not in facilities.columns:
                raise ValueError(
                    "The facilities layer has no nexus_name column."
                )

            facilities = facilities[
                facilities["nexus_name"]
                .astype("string")
                .str.contains(
                    name_contains,
                    case=False,
                    na=False,
                    regex=False,
                )
            ]

        return facilities.copy()

    def get_summary(self) -> dict:
        """Return a summary of available city data."""

        summary = {
            "city": self.city_name,
            "layers": {},
            "total_features": 0,
        }

        for layer_name in self.layer_files:
            layer = self.get_layer(layer_name)

            feature_count = len(layer)

            summary["layers"][layer_name] = {
                "features": feature_count,
                "crs": str(layer.crs),
            }

            summary["total_features"] += feature_count

        facilities = self.get_facilities()

        if "nexus_category" in facilities.columns:
            summary["facility_categories"] = (
                facilities["nexus_category"]
                .value_counts()
                .to_dict()
            )

        return summary

    def reload(self) -> None:
        """Clear cached data so the next request reads the files again."""
        self._cache.clear()


# Shared service instance for the NEXUS backend.
city_data = CityDataService()