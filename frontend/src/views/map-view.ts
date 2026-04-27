import maplibregl from "maplibre-gl";
import {
  fetchStatePackStatus,
  fetchStatsByJurisdiction,
  type StatePackStatus,
} from "../api/endpoints.js";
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
let cachedGeoJSON: GeoJSON.FeatureCollection | null = null;
let refreshTimer: ReturnType<typeof setTimeout> | null = null;
let highlightedStateName: string | null = null;
let statePackStatus: StatePackStatus | null = null;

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

async function loadStatePackStatus(): Promise<void> {
  try {
    statePackStatus = await fetchStatePackStatus();
  } catch {
    statePackStatus = null;
  }
}

function renderStatePackEmptyBanner(
  container: HTMLElement,
  status: StatePackStatus,
): void {
  const banner = document.createElement("div");
  banner.className = "map-state-pack-banner";
  banner.setAttribute("role", "status");

  const title = document.createElement("div");
  title.className = "map-state-pack-banner__title";
  title.textContent = "State coverage not enabled";

  const body = document.createElement("div");
  body.className = "map-state-pack-banner__body";
  body.textContent =
    "This build is running in federal-only mode. Per-state activity, " +
    "governor scrapers, and 50-state agency monitoring require the " +
    "commercial govmonitor-state-pack add-on.";

  const link = document.createElement("a");
  link.className = "map-state-pack-banner__link";
  link.href = status.install_url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "Learn more / install";

  banner.append(title, body, link);
  container.appendChild(banner);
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

function buildMapShell(): {
  root: HTMLElement;
  federalBar: HTMLElement;
  panel: HTMLElement;
  panelTitle: HTMLElement;
  panelBody: HTMLElement;
} {
  const root = document.createElement("div");
  root.className = "map-container";

  const federalBar = document.createElement("div");
  federalBar.className = "map-federal-bar";
  federalBar.id = "federal-bar";

  const canvas = document.createElement("div");
  canvas.id = "map-canvas";

  // ----- Legend -----
  const legend = document.createElement("div");
  legend.className = "map-legend";

  const zoomWrap = document.createElement("div");
  zoomWrap.className = "map-legend__zoom";

  const zoomMinus = document.createElement("label");
  zoomMinus.className = "map-legend__zoom-label";
  zoomMinus.htmlFor = "map-zoom-slider";
  zoomMinus.textContent = "\u2212";

  const zoomSlider = document.createElement("input");
  zoomSlider.type = "range";
  zoomSlider.id = "map-zoom-slider";
  zoomSlider.className = "map-legend__zoom-slider";
  zoomSlider.min = "2";
  zoomSlider.max = "8";
  zoomSlider.step = "0.25";
  zoomSlider.value = "3.5";

  const zoomPlus = document.createElement("label");
  zoomPlus.className = "map-legend__zoom-label";
  zoomPlus.htmlFor = "map-zoom-slider";
  zoomPlus.textContent = "+";

  zoomWrap.append(zoomMinus, zoomSlider, zoomPlus);

  const legendTitle = document.createElement("div");
  legendTitle.className = "map-legend__title";
  legendTitle.textContent = "Activity Density";

  const legendBuckets: Array<[string, string]> = [
    ["#93c5fd", "100+ actions"],
    ["#3b82f6", "30-99 actions"],
    ["#0f3460", "5-29 actions"],
    ["#1a1a2e", "0-4 actions"],
  ];

  legend.append(zoomWrap, legendTitle);
  for (const [color, label] of legendBuckets) {
    const item = document.createElement("div");
    item.className = "map-legend__item";
    const swatch = document.createElement("div");
    swatch.className = "map-legend__swatch";
    swatch.style.background = color;
    const span = document.createElement("span");
    span.textContent = label;
    item.append(swatch, span);
    legend.appendChild(item);
  }

  // ----- State panel -----
  const panel = document.createElement("div");
  panel.className = "state-panel";
  panel.id = "state-panel";

  const panelHeader = document.createElement("div");
  panelHeader.className = "state-panel__header";

  const panelTitle = document.createElement("div");
  panelTitle.className = "state-panel__title";
  panelTitle.id = "state-panel-title";

  const panelClose = document.createElement("button");
  panelClose.className = "state-panel__close";
  panelClose.id = "state-panel-close";
  panelClose.textContent = "\u00D7";

  panelHeader.append(panelTitle, panelClose);

  const panelBody = document.createElement("div");
  panelBody.className = "state-panel__body";
  panelBody.id = "state-panel-body";

  panel.append(panelHeader, panelBody);

  root.append(federalBar, canvas, legend, panel);

  return { root, federalBar, panel, panelTitle, panelBody };
}

function renderFederalBar(
  federalBar: HTMLElement,
  federalActivity: JurisdictionActivity,
): void {
  federalBar.replaceChildren();

  const label = document.createElement("span");
  label.className = "map-federal-bar__label";
  label.textContent = "Federal Activity";
  federalBar.appendChild(label);

  const stats: Array<[string, number]> = [
    ["Bills", federalActivity.bills],
    ["EOs", federalActivity.executive_orders],
    ["Regulatory", federalActivity.regulatory_actions],
    ["Judicial", federalActivity.judicial_decisions],
    ["Press", federalActivity.press_events],
    ["Testimonies", federalActivity.interviews],
  ];

  for (const [name, value] of stats) {
    const span = document.createElement("span");
    span.className = "map-federal-bar__stat";
    span.append(`${name} `);
    const strong = document.createElement("strong");
    strong.textContent = String(value);
    span.appendChild(strong);
    federalBar.appendChild(span);
  }

  const total = document.createElement("span");
  total.className = "map-federal-bar__total";
  total.append("Total ");
  const totalStrong = document.createElement("strong");
  totalStrong.textContent = String(federalActivity.total);
  total.appendChild(totalStrong);
  federalBar.appendChild(total);
}

export async function renderMapView(
  container: HTMLElement,
  onStateClick: StateClickHandler,
): Promise<void> {
  await Promise.all([loadActivityData(), loadStatePackStatus()]);

  const federalActivity = activityByName.get("Federal") ?? null;

  container.replaceChildren();
  const shell = buildMapShell();
  container.appendChild(shell.root);

  statePanelEl = shell.panel;
  document.getElementById("state-panel-close")?.addEventListener("click", closeStatePanel);

  if (federalActivity) {
    renderFederalBar(shell.federalBar, federalActivity);
    shell.federalBar.addEventListener("click", () => {
      onStateClick("Federal", "US", federalActivity);
    });
  }

  if (statePackStatus && !statePackStatus.available) {
    renderStatePackEmptyBanner(shell.root, statePackStatus);
  }

  const canvas = document.getElementById("map-canvas");
  if (!canvas) return;

  if (!cachedGeoJSON) {
    const geoResponse = await fetch(US_STATES_GEOJSON);
    cachedGeoJSON = (await geoResponse.json()) as GeoJSON.FeatureCollection;
  }
  const enrichedGeoJSON = injectActivityIntoGeoJSON(
    structuredClone(cachedGeoJSON),
  );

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
      [-48, 72],
    ],
  });

  const zoomSlider = document.getElementById("map-zoom-slider") as HTMLInputElement | null;
  if (zoomSlider) {
    zoomSlider.addEventListener("input", () => {
      map?.setZoom(parseFloat(zoomSlider.value));
    });
  }

  map.on("zoomend", () => {
    if (zoomSlider && map) {
      zoomSlider.value = String(map.getZoom());
    }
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

      const name = feature.properties?.["name"] as string;

      if (name !== highlightedStateName) {
        highlightedStateName = name;
        map.setPaintProperty("states-highlight", "line-opacity", [
          "case",
          ["==", ["get", "name"], name ?? ""],
          1,
          0,
        ] as maplibregl.ExpressionSpecification);
      }

      const activity = activityByName.get(name);
      const total = activity?.total ?? 0;

      const popup = document.getElementById("map-tooltip");
      if (popup) {
        popup.style.display = "block";
        popup.style.left = `${e.point.x + 12}px`;
        popup.style.top = `${e.point.y - 12}px`;
        popup.replaceChildren();
        const strong = document.createElement("strong");
        strong.textContent = name;
        popup.appendChild(strong);
        popup.appendChild(document.createElement("br"));
        popup.append(`${total} total actions`);
      }
    });

    map.on("mouseleave", "states-fill", () => {
      highlightedStateName = null;
      if (map) {
        map.setPaintProperty("states-highlight", "line-opacity", 0);
      }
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
  if (!bodyEl) {
    statePanelEl.classList.add("state-panel--open");
    return;
  }

  bodyEl.replaceChildren();

  const total = Object.values(data).reduce((a, b) => a + b, 0);

  const totalRow = document.createElement("div");
  totalRow.className = "state-panel__total";
  const totalLabel = document.createElement("span");
  totalLabel.className = "state-panel__stat-label";
  totalLabel.textContent = "Total Activity";
  const totalValue = document.createElement("span");
  totalValue.className = "state-panel__stat-value state-panel__stat-value--total";
  totalValue.textContent = String(total);
  totalRow.append(totalLabel, totalValue);
  bodyEl.appendChild(totalRow);

  for (const [label, value] of Object.entries(data)) {
    const row = document.createElement("div");
    row.className = "state-panel__stat";
    const lbl = document.createElement("span");
    lbl.className = "state-panel__stat-label";
    lbl.textContent = label;
    const val = document.createElement("span");
    val.className = `state-panel__stat-value${value > 0 ? " state-panel__stat-value--active" : ""}`;
    val.textContent = String(value);
    row.append(lbl, val);
    bodyEl.appendChild(row);
  }

  if (notes?.length) {
    for (const note of notes) {
      const noteEl = document.createElement("div");
      noteEl.className = "state-panel__note";

      const noteText = document.createElement("span");
      noteText.textContent = note.text;
      noteEl.appendChild(noteText);

      if (note.link) {
        noteEl.append(" ");
        const link = document.createElement("a");
        link.href = note.link;
        link.target = "_blank";
        link.rel = "noopener";
        link.className = "state-panel__note-link";
        link.textContent = note.link;
        noteEl.appendChild(link);
      }

      bodyEl.appendChild(noteEl);
    }
  }

  statePanelEl.classList.add("state-panel--open");
}

export function closeStatePanel(): void {
  statePanelEl?.classList.remove("state-panel--open");
}

export function destroyMap(): void {
  if (refreshTimer) {
    clearTimeout(refreshTimer);
    refreshTimer = null;
  }
  highlightedStateName = null;
  map?.remove();
  map = null;
}

export function refreshMapData(): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = setTimeout(_doRefreshMapData, 2000);
}

async function _doRefreshMapData(): Promise<void> {
  refreshTimer = null;
  if (!map) return;

  await loadActivityData();

  if (!cachedGeoJSON) return;
  const enrichedGeoJSON = injectActivityIntoGeoJSON(
    structuredClone(cachedGeoJSON),
  );

  const source = map.getSource("states") as maplibregl.GeoJSONSource | undefined;
  if (source) {
    source.setData(enrichedGeoJSON);
  }
}
