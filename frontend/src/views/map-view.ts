import maplibregl from "maplibre-gl";
import { fetchStatsByJurisdiction } from "../api/endpoints.js";
import type { JurisdictionActivity } from "../types/api.js";

const US_STATES_GEOJSON =
  "https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json";

const ACTIVITY_GRADIENT: [number, string][] = [
  [0, "#1a1a2e"],
  [1, "#16213e"],
  [5, "#0f3460"],
  [15, "#1a56db"],
  [30, "#3b82f6"],
  [50, "#60a5fa"],
  [100, "#93c5fd"],
];

let map: maplibregl.Map | null = null;
let statePanelEl: HTMLElement | null = null;
let activityByName: Map<string, JurisdictionActivity> = new Map();

export type StateClickHandler = (
  stateName: string,
  stateAbbr: string,
  activity: JurisdictionActivity | null,
) => void;

async function loadActivityData(): Promise<void> {
  try {
    const data = await fetchStatsByJurisdiction();
    activityByName.clear();
    for (const entry of data) {
      activityByName.set(entry.name, entry);
    }
  } catch {
    activityByName.clear();
  }
}

function injectActivityIntoGeoJSON(
  geojson: GeoJSON.FeatureCollection,
): GeoJSON.FeatureCollection {
  for (const feature of geojson.features) {
    const name = feature.properties?.["name"] as string | undefined;
    if (!name || !feature.properties) continue;

    const activity = activityByName.get(name);
    if (activity) {
      feature.properties["density"] = activity.total;
      feature.properties["abbreviation"] = activity.abbreviation;
      feature.properties["jurisdiction_id"] = activity.jurisdiction_id;
      feature.properties["bills"] = activity.bills;
      feature.properties["executive_orders"] = activity.executive_orders;
      feature.properties["regulatory_actions"] = activity.regulatory_actions;
      feature.properties["judicial_decisions"] = activity.judicial_decisions;
      feature.properties["press_events"] = activity.press_events;
      feature.properties["interviews"] = activity.interviews;
      feature.properties["guidance_documents"] = activity.guidance_documents;
    } else {
      feature.properties["density"] = 0;
    }
  }
  return geojson;
}

export async function renderMapView(
  container: HTMLElement,
  onStateClick: StateClickHandler,
): Promise<void> {
  await loadActivityData();

  const federalActivity = activityByName.get("Federal") ?? null;

  container.innerHTML = `
    <div class="map-container">
      <div class="map-federal-bar" id="federal-bar"></div>
      <div id="map-canvas"></div>
      <div class="map-legend">
        <div class="map-legend__title">Activity Density</div>
        <div class="map-legend__item">
          <div class="map-legend__swatch" style="background:#93c5fd"></div>
          <span>100+ actions</span>
        </div>
        <div class="map-legend__item">
          <div class="map-legend__swatch" style="background:#3b82f6"></div>
          <span>30-99 actions</span>
        </div>
        <div class="map-legend__item">
          <div class="map-legend__swatch" style="background:#0f3460"></div>
          <span>5-29 actions</span>
        </div>
        <div class="map-legend__item">
          <div class="map-legend__swatch" style="background:#1a1a2e"></div>
          <span>0-4 actions</span>
        </div>
      </div>
      <div class="state-panel" id="state-panel">
        <div class="state-panel__header">
          <div class="state-panel__title" id="state-panel-title"></div>
          <button class="state-panel__close" id="state-panel-close">&times;</button>
        </div>
        <div class="state-panel__body" id="state-panel-body"></div>
      </div>
    </div>
  `;

  statePanelEl = document.getElementById("state-panel");
  document.getElementById("state-panel-close")?.addEventListener("click", closeStatePanel);

  const federalBar = document.getElementById("federal-bar");
  if (federalBar && federalActivity) {
    federalBar.innerHTML = `
      <span class="map-federal-bar__label">Federal Activity</span>
      <span class="map-federal-bar__stat">Bills <strong>${federalActivity.bills}</strong></span>
      <span class="map-federal-bar__stat">EOs <strong>${federalActivity.executive_orders}</strong></span>
      <span class="map-federal-bar__stat">Regulatory <strong>${federalActivity.regulatory_actions}</strong></span>
      <span class="map-federal-bar__stat">Judicial <strong>${federalActivity.judicial_decisions}</strong></span>
      <span class="map-federal-bar__stat">Press <strong>${federalActivity.press_events}</strong></span>
      <span class="map-federal-bar__stat">Interviews <strong>${federalActivity.interviews}</strong></span>
      <span class="map-federal-bar__total">Total <strong>${federalActivity.total}</strong></span>
    `;
    federalBar.addEventListener("click", () => {
      onStateClick("Federal", "US", federalActivity);
    });
  }

  const canvas = document.getElementById("map-canvas");
  if (!canvas) return;

  const geoResponse = await fetch(US_STATES_GEOJSON);
  const rawGeoJSON = (await geoResponse.json()) as GeoJSON.FeatureCollection;
  const enrichedGeoJSON = injectActivityIntoGeoJSON(rawGeoJSON);

  map = new maplibregl.Map({
    container: canvas,
    style: {
      version: 8,
      sources: {},
      layers: [
        {
          id: "background",
          type: "background",
          paint: { "background-color": "#0a0e17" },
        },
      ],
    },
    center: [-98.5, 39.5],
    zoom: 3.5,
    maxBounds: [
      [-180, 17],
      [-60, 72],
    ],
  });

  map.on("load", () => {
    if (!map) return;

    map.addSource("states", {
      type: "geojson",
      data: enrichedGeoJSON,
    });

    const colorStops = ACTIVITY_GRADIENT.flatMap(([val, color]) => [val, color]);

    map.addLayer({
      id: "states-fill",
      type: "fill",
      source: "states",
      paint: {
        "fill-color": [
          "interpolate",
          ["linear"],
          ["coalesce", ["get", "density"], 0],
          ...colorStops,
        ] as maplibregl.ExpressionSpecification,
        "fill-opacity": 0.75,
      },
    });

    map.addLayer({
      id: "states-outline",
      type: "line",
      source: "states",
      paint: {
        "line-color": "#3b82f6",
        "line-width": 0.8,
        "line-opacity": 0.5,
      },
    });

    map.addLayer({
      id: "states-highlight",
      type: "line",
      source: "states",
      paint: {
        "line-color": "#60a5fa",
        "line-width": 2,
        "line-opacity": 0,
      },
    });

    map.addLayer({
      id: "states-labels",
      type: "symbol",
      source: "states",
      layout: {
        "text-field": ["get", "abbreviation"],
        "text-size": 11,
        "text-font": ["Open Sans Regular"],
        "text-allow-overlap": false,
      },
      paint: {
        "text-color": "#cbd5e1",
        "text-halo-color": "#0a0e17",
        "text-halo-width": 1.5,
      },
    });

    map.on("click", "states-fill", (e) => {
      const feature = e.features?.[0];
      if (!feature?.properties) return;
      const name = feature.properties["name"] as string;
      const abbr = (feature.properties["abbreviation"] as string) || name;
      const activity = activityByName.get(name) ?? null;
      onStateClick(name, abbr, activity);
    });

    map.on("mouseenter", "states-fill", () => {
      if (map) map.getCanvas().style.cursor = "pointer";
    });

    map.on("mouseleave", "states-fill", () => {
      if (map) map.getCanvas().style.cursor = "";
    });

    map.on("mousemove", "states-fill", (e) => {
      const feature = e.features?.[0];
      if (!feature || !map) return;

      map.setPaintProperty("states-highlight", "line-opacity", [
        "case",
        ["==", ["get", "name"], feature.properties?.["name"] ?? ""],
        1,
        0,
      ] as maplibregl.ExpressionSpecification);

      const name = feature.properties?.["name"] as string;
      const activity = activityByName.get(name);
      const total = activity?.total ?? 0;

      const popup = document.getElementById("map-tooltip");
      if (popup) {
        popup.style.display = "block";
        popup.style.left = `${e.point.x + 12}px`;
        popup.style.top = `${e.point.y - 12}px`;
        popup.innerHTML = `<strong>${name}</strong><br>${total} total actions`;
      }
    });

    map.on("mouseleave", "states-fill", () => {
      const popup = document.getElementById("map-tooltip");
      if (popup) popup.style.display = "none";
    });
  });

  const tooltip = document.createElement("div");
  tooltip.id = "map-tooltip";
  tooltip.className = "map-tooltip";
  tooltip.style.display = "none";
  container.querySelector(".map-container")?.appendChild(tooltip);
}

export function showStatePanel(
  name: string,
  data: Record<string, number>,
  notes?: Array<{ text: string; link?: string }>,
): void {
  if (!statePanelEl) return;

  const titleEl = document.getElementById("state-panel-title");
  const bodyEl = document.getElementById("state-panel-body");
  if (titleEl) titleEl.textContent = name;
  if (bodyEl) {
    const total = Object.values(data).reduce((a, b) => a + b, 0);
    let html =
      `<div class="state-panel__total">
        <span class="state-panel__stat-label">Total Activity</span>
        <span class="state-panel__stat-value state-panel__stat-value--total">${total}</span>
      </div>` +
      Object.entries(data)
        .map(
          ([label, value]) => `
          <div class="state-panel__stat">
            <span class="state-panel__stat-label">${label}</span>
            <span class="state-panel__stat-value${value > 0 ? " state-panel__stat-value--active" : ""}">${value}</span>
          </div>`,
        )
        .join("");

    if (notes?.length) {
      for (const note of notes) {
        const linkHtml = note.link
          ? ` <a href="${note.link}" target="_blank" rel="noopener" class="state-panel__note-link">${note.link}</a>`
          : "";
        html += `<div class="state-panel__note"><span>${note.text}</span>${linkHtml}</div>`;
      }
    }

    bodyEl.innerHTML = html;
  }

  statePanelEl.classList.add("state-panel--open");
}

export function closeStatePanel(): void {
  statePanelEl?.classList.remove("state-panel--open");
}

export function destroyMap(): void {
  map?.remove();
  map = null;
}

export async function refreshMapData(): Promise<void> {
  if (!map) return;

  await loadActivityData();

  const geoResponse = await fetch(US_STATES_GEOJSON);
  const rawGeoJSON = (await geoResponse.json()) as GeoJSON.FeatureCollection;
  const enrichedGeoJSON = injectActivityIntoGeoJSON(rawGeoJSON);

  const source = map.getSource("states") as maplibregl.GeoJSONSource | undefined;
  if (source) {
    source.setData(enrichedGeoJSON);
  }
}
