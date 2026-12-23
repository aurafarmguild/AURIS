
import json
from datetime import date, datetime
import numpy as np
import pandas as pd
import geopandas as gpd
from fastapi import APIRouter, HTTPException, Query

from app.services.city_data_service import city_data


router = APIRouter(
    prefix="/api/v1/city",
    tags=["City Data"],
)


def normalize_value(value):
    """
    Recursively convert Pandas and NumPy values into
    JSON-compatible Python values.
    """

    if value is None or value is pd.NA or value is pd.NaT:
        return None

    # Pandas timestamps and Python dates
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return None if pd.isna(value) else value.isoformat()

    # NumPy arrays
    if isinstance(value, np.ndarray):
        return [normalize_value(item) for item in value.tolist()]

    # NumPy scalar values (int64, float64, bool_, etc.)
    if isinstance(value, np.generic):
        return normalize_value(value.item())

    # Nested collections
    if isinstance(value, (list, tuple)):
        return [normalize_value(item) for item in value]

    if isinstance(value, dict):
        return {
            str(key): normalize_value(item)
            for key, item in value.items()
        }

    # Missing values such as NaN
    try:
        missing = pd.isna(value)
        if isinstance(missing, (bool, np.bool_)) and missing:
            return None
    except (TypeError, ValueError):
        pass

    # JSON-native values
    if isinstance(value, (str, int, float, bool)):
        return value

    # Fallback for other unexpected property types
    return str(value)



def dataframe_to_geojson(gdf):
    gdf = gdf.copy()
    geometry_column = gdf.geometry.name

    # Remove properties that differ only by capitalization.
    # Prefer lowercase names (e.g. "category" over "CATEGORY").
    property_groups = {}

    for column in gdf.columns:
        if column == geometry_column:
            continue

        key = column.casefold()
        property_groups.setdefault(key, []).append(column)

    columns_to_drop = []

    for columns in property_groups.values():
        if len(columns) > 1:
            preferred = min(
                columns,
                key=lambda name: (name != name.lower(), name)
            )
            columns_to_drop.extend(
                name for name in columns if name != preferred
            )

    if columns_to_drop:
        gdf = gdf.drop(columns=columns_to_drop)

    # Normalize values for JSON serialization.
    for column in gdf.columns:
        if column == geometry_column:
            continue

        gdf[column] = gdf[column].map(normalize_value)

    return json.loads(gdf.to_json(drop_id=True))

def load_geojson(loader) -> dict:
    """
    Execute a city data loader and convert its GeoDataFrame
    into a GeoJSON FeatureCollection.
    """
    try:
        gdf = loader()

        return dataframe_to_geojson(gdf)
    

    except FileNotFoundError as error:
        raise HTTPException(
            status_code=503,
            detail=f"City data file unavailable: {error}",
        ) from error

    except (RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve city data: {error}",
        ) from error


def paginate_geojson(
    gdf: gpd.GeoDataFrame,
    offset: int,
    limit: int,
) -> dict:
    """
    Return a paginated GeoJSON FeatureCollection.
    """
    total = len(gdf)

    page = gdf.iloc[offset:offset + limit]

    geojson = dataframe_to_geojson(page)

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "data": geojson,
    }


@router.get("/summary")
def get_city_summary():
    """Get statistics about the available city data."""

    try:
        return city_data.get_summary()

    except (FileNotFoundError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not generate city summary: {error}",
        ) from error


@router.get("/boundary")
def get_city_boundary():
    """Get the Kozhikode city boundary as GeoJSON."""

    return load_geojson(
        city_data.get_boundary
    )


@router.get("/roads/nodes")
def get_road_nodes(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=1000, ge=1, le=5000),
):
    """Get paginated road network nodes."""

    try:
        nodes = city_data.get_road_nodes()

        return paginate_geojson(
            nodes,
            offset,
            limit,
        )

    except (FileNotFoundError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve road nodes: {error}",
        ) from error


@router.get("/roads/edges")
def get_road_edges(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=1000, ge=1, le=5000),
):
    """Get paginated road network edges."""

    try:
        edges = city_data.get_road_edges()

        return paginate_geojson(
            edges,
            offset,
            limit,
        )

    except (FileNotFoundError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve road edges: {error}",
        ) from error


@router.get("/facilities")
def get_facilities(
    category: str | None = Query(default=None, min_length=1),
    name_contains: str | None = Query(default=None, min_length=1),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
):
    """
    Get city facilities.

    Optional filters:
    - category: healthcare, education, emergency, transport
    - name_contains: search by part of a facility name

    Results are paginated.
    """

    try:
        facilities = city_data.get_facilities(
            category=category,
            name_contains=name_contains,
        )

        return paginate_geojson(
            facilities,
            offset,
            limit,
        )

    except (FileNotFoundError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve facilities: {error}",
        ) from error
