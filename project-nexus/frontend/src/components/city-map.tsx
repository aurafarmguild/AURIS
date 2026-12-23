
"use client";

import { useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { setWorkerUrl } from "maplibre-gl";

setWorkerUrl(
  new URL(
    "maplibre-gl/dist/maplibre-gl-worker.mjs",
    import.meta.url
  ).toString()
);

type FeatureCollection = GeoJSON.FeatureCollection;

type PaginatedGeoJSON = {
  total: number;
  offset: number;
  limit: number;
  returned: number;
  data: FeatureCollection;
};

type Category =
  | "healthcare"
  | "education"
  | "emergency"
  | "transport";

type MapVisibility = {
  boundary: boolean;
  roads: boolean;
} & Record<Category, boolean>;

const API_BASE =
  process.env.NEXT_PUBLIC_NEXUS_API_URL ??
  "http://127.0.0.1:8000";

const PAGE_SIZE = 5000;

const categories: {
  id: Category;
  label: string;
  color: string;
}[] = [
  { id: "healthcare", label: "Healthcare", color: "#ef4444" },
  { id: "education", label: "Education", color: "#3b82f6" },
  { id: "emergency", label: "Emergency", color: "#f97316" },
  { id: "transport", label: "Transport", color: "#22c55e" },
];

const initialVisibility: MapVisibility = {
  boundary: true,
  roads: true,
  healthcare: true,
  education: true,
  emergency: true,
  transport: true,
};

async function fetchJSON<T>(url: string): Promise<T> {
  const response = await fetch(url);

  if (!response.ok) {
    throw new Error(
      `API request failed (${response.status}): ${url}`
    );
  }

  return response.json() as Promise<T>;
}

async function fetchAllRoads(): Promise<FeatureCollection> {
  const firstPage = await fetchJSON<PaginatedGeoJSON>(
    `${API_BASE}/api/v1/city/roads/edges?offset=0&limit=${PAGE_SIZE}`
  );

  const features = [...firstPage.data.features];

  const offsets: number[] = [];

  for (
    let offset = PAGE_SIZE;
    offset < firstPage.total;
    offset += PAGE_SIZE
  ) {
    offsets.push(offset);
  }

  const pages = await Promise.all(
    offsets.map((offset) =>
      fetchJSON<PaginatedGeoJSON>(
        `${API_BASE}/api/v1/city/roads/edges?offset=${offset}&limit=${PAGE_SIZE}`
      )
    )
  );

  for (const page of pages) {
    features.push(...page.data.features);
  }

  if (features.length !== firstPage.total) {
    throw new Error(
      `Expected ${firstPage.total} roads, received ${features.length}`
    );
  }

  return {
    type: "FeatureCollection",
    features,
  };
}

function getBounds(
  featureCollection: FeatureCollection
): maplibregl.LngLatBounds | null {
  const bounds = new maplibregl.LngLatBounds();
  let found = false;

  function collect(value: unknown): void {
    if (!Array.isArray(value)) return;

    if (
      value.length >= 2 &&
      typeof value[0] === "number" &&
      typeof value[1] === "number"
    ) {
      bounds.extend([value[0], value[1]]);
      found = true;
      return;
    }

    value.forEach(collect);
  }

  featureCollection.features.forEach((feature) => {
    if (feature.geometry) {
      collect(feature.geometry.coordinates);
    }
  });

  return found ? bounds : null;
}

function showFacilityPopup(
  map: maplibregl.Map,
  event: maplibregl.MapLayerMouseEvent
) {
  const feature = event.features?.[0];

  if (!feature) return;

  const properties = feature.properties ?? {};

  const name =
    properties.nexus_name ||
    properties.name ||
    "Unnamed facility";

  const category =
    properties.nexus_category ||
    properties.category ||
    "Unknown category";

  const content = document.createElement("div");

  const heading = document.createElement("strong");
  heading.textContent = String(name);

  const categoryText = document.createElement("p");
  categoryText.textContent = `Category: ${category}`;

  const sourceText = document.createElement("small");
  sourceText.textContent = "Source: OpenStreetMap";

  content.append(heading, categoryText, sourceText);

  new maplibregl.Popup({ offset: 12 })
    .setLngLat(event.lngLat)
    .setDOMContent(content)
    .addTo(map);
}

function addCategoryLayers(
  map: maplibregl.Map,
  category: Category,
  color: string
) {
  const filter = [
    "all",
    ["==", ["get", "nexus_category"], category],
  ] as maplibregl.FilterSpecification;

  const pointLayer = `${category}-points`;
  const polygonLayer = `${category}-polygons`;
  const polygonOutlineLayer = `${category}-polygon-outline`;
  const lineLayer = `${category}-lines`;

  // Point markers
  map.addLayer({
    id: pointLayer,
    type: "circle",
    source: "city-facilities",
    filter: [
      "all",
      ...filter.slice(1),
      ["==", ["geometry-type"], "Point"],
    ] as maplibregl.FilterSpecification,
    paint: {
      "circle-radius": [
        "interpolate",
        ["linear"],
        ["zoom"],
        9, 4,
        13, 6,
        17, 9,
      ],
      "circle-color": color,
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 1.2,
      "circle-opacity": 0.95,
    },
  });

  // Polygon areas
  map.addLayer({
    id: polygonLayer,
    type: "fill",
    source: "city-facilities",
    filter: [
      "all",
      ...filter.slice(1),
      ["==", ["geometry-type"], "Polygon"],
    ] as maplibregl.FilterSpecification,
    paint: {
      "fill-color": color,
      "fill-opacity": 0.28,
    },
  });

  // Polygon outlines
  map.addLayer({
    id: polygonOutlineLayer,
    type: "line",
    source: "city-facilities",
    filter: [
      "all",
      ...filter.slice(1),
      ["==", ["geometry-type"], "Polygon"],
    ] as maplibregl.FilterSpecification,
    paint: {
      "line-color": color,
      "line-width": 1.2,
    },
  });

  // Line features
  map.addLayer({
    id: lineLayer,
    type: "line",
    source: "city-facilities",
    filter: [
      "all",
      ...filter.slice(1),
      ["==", ["geometry-type"], "LineString"],
    ] as maplibregl.FilterSpecification,
    paint: {
      "line-color": color,
      "line-width": 3,
    },
  });

  // Clickable point markers
  map.on("click", pointLayer, (event) => {
    showFacilityPopup(map, event);
  });

  map.on("mouseenter", pointLayer, () => {
    map.getCanvas().style.cursor = "pointer";
  });

  map.on("mouseleave", pointLayer, () => {
    map.getCanvas().style.cursor = "";
  });
}

export default function CityMap() {
  const mapContainer = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);

  const [loading, setLoading] = useState(true);
  const [mapReady, setMapReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [visibility, setVisibility] =
    useState<MapVisibility>(initialVisibility);

  const [counts, setCounts] = useState({
    roads: 0,
    facilities: 0,
  });

  // Initialize the map and load city data.
  useEffect(() => {
    if (!mapContainer.current) return;

    let cancelled = false;

    const map = new maplibregl.Map({
      container: mapContainer.current,
      style: {
        version: 8,
        sources: {
          osm: {
            type: "raster",
            tiles: [
              "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png",
              "https://b.tile.openstreetmap.org/{z}/{x}/{y}.png",
              "https://c.tile.openstreetmap.org/{z}/{x}/{y}.png",
            ],
            tileSize: 256,
            attribution: "© OpenStreetMap contributors",
          },
        },
        layers: [
          {
            id: "osm-tiles",
            type: "raster",
            source: "osm",
          },
        ],
      },
      center: [75.799, 11.258],
      zoom: 11,
      minZoom: 8,
      maxZoom: 19,
    });

    mapRef.current = map;

    map.addControl(
      new maplibregl.NavigationControl(),
      "top-right"
    );

    map.addControl(
      new maplibregl.ScaleControl(),
      "bottom-right"
    );

    map.on("load", async () => {
      try {
        setLoading(true);
        setError(null);

        const [boundary, roads, facilitiesResponse] =
          await Promise.all([
            fetchJSON<FeatureCollection>(
              `${API_BASE}/api/v1/city/boundary`
            ),
            fetchAllRoads(),
            fetchJSON<PaginatedGeoJSON>(
              `${API_BASE}/api/v1/city/facilities?limit=1000`
            ),
          ]);

        if (cancelled) return;

        const facilities = facilitiesResponse.data;

        // Add the GeoJSON sources.
        map.addSource("city-boundary", {
          type: "geojson",
          data: boundary,
        });

        map.addSource("city-roads", {
          type: "geojson",
          data: roads,
        });

        map.addSource("city-facilities", {
          type: "geojson",
          data: facilities,
        });

        // City boundary
        map.addLayer({
          id: "boundary-fill",
          type: "fill",
          source: "city-boundary",
          paint: {
            "fill-color": "#0ea5e9",
            "fill-opacity": 0.06,
          },
        });

        map.addLayer({
          id: "boundary-outline",
          type: "line",
          source: "city-boundary",
          paint: {
            "line-color": "#38bdf8",
            "line-width": 2.5,
          },
        });

        // Actual road network
        map.addLayer({
          id: "road-network",
          type: "line",
          source: "city-roads",
          paint: {
            "line-color": "#f59e0b",
            "line-width": [
              "interpolate",
              ["linear"],
              ["zoom"],
              9, 0.35,
              13, 1,
              17, 2.5,
            ],
            "line-opacity": 0.85,
          },
        });

        // Independent layers for each facility category.
        for (const category of categories) {
          addCategoryLayers(
            map,
            category.id,
            category.color
          );
        }

        // Fit the map to the actual city boundary.
        const bounds = getBounds(boundary);

        if (bounds) {
          map.fitBounds(bounds, {
            padding: 50,
            maxZoom: 13,
            duration: 1200,
          });
        }

        setCounts({
          roads: roads.features.length,
          facilities: facilities.features.length,
        });

        // Tell React that all map layers now exist.
        setMapReady(true);
        setLoading(false);
      } catch (err) {
        if (cancelled) return;

        console.error("NEXUS map loading error:", err);

        setError(
          err instanceof Error
            ? err.message
            : "Unable to load city data."
        );

        setLoading(false);
      }
    });

    return () => {
      cancelled = true;
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Apply checkbox changes only after map layers exist.
  useEffect(() => {
    const map = mapRef.current;

    if (!map || !mapReady) return;

    // Boundary
    for (const id of ["boundary-fill", "boundary-outline"]) {
      if (map.getLayer(id)) {
        map.setLayoutProperty(
          id,
          "visibility",
          visibility.boundary ? "visible" : "none"
        );
      }
    }

    // Roads
    if (map.getLayer("road-network")) {
      map.setLayoutProperty(
        "road-network",
        "visibility",
        visibility.roads ? "visible" : "none"
      );
    }

    // Each facility category has independent layers.
    for (const category of categories) {
      const visible = visibility[category.id];

      const layerIds = [
        `${category.id}-points`,
        `${category.id}-polygons`,
        `${category.id}-polygon-outline`,
        `${category.id}-lines`,
      ];

      for (const id of layerIds) {
        if (map.getLayer(id)) {
          map.setLayoutProperty(
            id,
            "visibility",
            visible ? "visible" : "none"
          );
        }
      }
    }
  }, [visibility, mapReady]);

  function toggleLayer(layer: keyof MapVisibility) {
    setVisibility((current) => ({
      ...current,
      [layer]: !current[layer],
    }));
  }

  return (
    <div
      className="city-map-wrapper"
      style={{
        position: "relative",
        width: "100%",
        height: "100%",
        minHeight: "420px",
        overflow: "hidden",
        borderRadius: "12px",
      }}
    >
      <div
        ref={mapContainer}
        className="city-map-canvas"
        style={{
          position: "absolute",
          inset: 0,
          width: "100%",
          height: "100%",
        }}
      />

      {/* Map layer controls */}
      <div
        style={{
          position: "absolute",
          top: "12px",
          left: "12px",
          zIndex: 5,
          width: "190px",
          padding: "14px",
          borderRadius: "10px",
          background: "rgba(10, 18, 32, 0.95)",
          border: "1px solid rgba(148, 163, 184, 0.25)",
          color: "#e2e8f0",
          backdropFilter: "blur(10px)",
        }}
      >
        <div
          style={{
            fontSize: "12px",
            fontWeight: 700,
            letterSpacing: "1px",
            marginBottom: "12px",
          }}
        >
          MAP LAYERS
        </div>

        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: "9px",
            fontSize: "12px",
            marginBottom: "12px",
            cursor: "pointer",
          }}
        >
          <input
            type="checkbox"
            checked={visibility.boundary}
            onChange={() => toggleLayer("boundary")}
          />
          <span style={{ color: "#38bdf8" }}>●</span>
          City Boundary
        </label>

        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: "9px",
            fontSize: "12px",
            marginBottom: "12px",
            cursor: "pointer",
          }}
        >
          <input
            type="checkbox"
            checked={visibility.roads}
            onChange={() => toggleLayer("roads")}
          />
          <span style={{ color: "#f59e0b" }}>●</span>
          Road Network
        </label>

        <div
          style={{
            borderTop: "1px solid rgba(148,163,184,0.2)",
            paddingTop: "10px",
            marginTop: "4px",
            fontSize: "10px",
            color: "#94a3b8",
            marginBottom: "10px",
          }}
        >
          INFRASTRUCTURE
        </div>

        {categories.map((category) => (
          <label
            key={category.id}
            style={{
              display: "flex",
              alignItems: "center",
              gap: "9px",
              fontSize: "12px",
              marginBottom: "10px",
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={visibility[category.id]}
              onChange={() => toggleLayer(category.id)}
              style={{
                accentColor: category.color,
                cursor: "pointer",
              }}
            />

            <span style={{ color: category.color }}>●</span>
            {category.label}
          </label>
        ))}
      </div>

      {/* Loading indicator */}
      {loading && (
        <div
          style={{
            position: "absolute",
            bottom: "16px",
            left: "16px",
            zIndex: 5,
            padding: "10px 14px",
            borderRadius: "8px",
            background: "rgba(10,18,32,0.95)",
            color: "#e2e8f0",
            fontSize: "12px",
          }}
        >
          Loading Kozhikode infrastructure...
        </div>
      )}

      {/* Error message */}
      {error && (
        <div
          style={{
            position: "absolute",
            bottom: "16px",
            left: "16px",
            right: "16px",
            zIndex: 6,
            padding: "12px",
            borderRadius: "8px",
            background: "rgba(127,29,29,0.95)",
            color: "#fee2e2",
            fontSize: "12px",
          }}
        >
          Map data error: {error}
        </div>
      )}

      {/* Data statistics */}
      {!loading && !error && (
        <div
          style={{
            position: "absolute",
            bottom: "12px",
            left: "12px",
            zIndex: 5,
            padding: "10px 12px",
            borderRadius: "8px",
            background: "rgba(10,18,32,0.95)",
            border: "1px solid rgba(148,163,184,0.2)",
            color: "#e2e8f0",
            fontSize: "11px",
          }}
        >
          <div style={{ fontWeight: 700 }}>
            KOZHIKODE CITY DATA
          </div>
          <div style={{ marginTop: "5px", color: "#94a3b8" }}>
            Roads: {counts.roads.toLocaleString()}
          </div>
          <div style={{ color: "#94a3b8" }}>
            Facilities: {counts.facilities.toLocaleString()}
          </div>
        </div>
      )}
    </div>
  );
}
