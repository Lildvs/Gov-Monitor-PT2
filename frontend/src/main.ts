import "./style.css";
import { renderHeader, setWsStatus } from "./components/header.js";
import { renderStatsBar, completeUpdate } from "./components/statsbar.js";
import { renderSidebar } from "./components/sidebar.js";
import { initNotifications, showNotification } from "./components/notifications.js";
import { govWs } from "./utils/websocket.js";
import { fetchStats } from "./api/endpoints.js";
import {
  showScraperAlert,
  showScraperRecovery,
  showGovernorTransitionWarning,
  showGovernorChangeDetected,
  showManualUpdateNeeded,
  showFeedDeadAlert,
} from "./components/scraper-alert.js";
import { renderMapView, showStatePanel, refreshMapData } from "./views/map-view.js";
import type { JurisdictionActivity } from "./types/api.js";
import { renderLegislationView } from "./views/legislation-view.js";
import { renderExecutiveView } from "./views/executive-view.js";
import { renderRegulatoryView } from "./views/regulatory-view.js";
import { renderJudicialView } from "./views/judicial-view.js";
import { renderPressView } from "./views/press-view.js";
import { renderInterviewsView } from "./views/interviews-view.js";
import { renderGuidanceView } from "./views/guidance-view.js";
import { renderMilitaryView } from "./views/military-view.js";
import { renderContractsView } from "./views/contracts-view.js";
import { renderTestimonyView } from "./views/testimony-view.js";
import { renderOrganizationsView } from "./views/organizations-view.js";
import { renderSearchView } from "./views/search-view.js";
import { renderWorkerHealthView } from "./views/worker-health-view.js";
import type { StatsResponse, ViewId } from "./types/api.js";

const app = document.getElementById("app")!;

const headerEl = document.createElement("div");
const statsBarEl = document.createElement("div");
statsBarEl.className = "stats-bar";
const sidebarEl = document.createElement("div");
sidebarEl.className = "sidebar";
const mainEl = document.createElement("div");
mainEl.className = "main";

app.appendChild(headerEl);
app.appendChild(statsBarEl);
app.appendChild(sidebarEl);
app.appendChild(mainEl);

let currentView: ViewId = "map";
let stats: StatsResponse | null = null;

const viewContainers: Map<ViewId, HTMLElement> = new Map();

const VIEW_IDS: ViewId[] = [
  "map", "legislation", "executive", "regulatory", "judicial",
  "press", "interviews", "guidance", "military", "contracts",
  "testimony", "organizations", "search", "worker-health",
];

for (const id of VIEW_IDS) {
  const el = document.createElement("div");
  el.className = "view";
  el.id = `view-${id}`;
  mainEl.appendChild(el);
  viewContainers.set(id, el);
}

function switchView(viewId: ViewId): void {
  currentView = viewId;

  for (const [id, el] of viewContainers) {
    el.classList.toggle("view--active", id === viewId);
  }

  renderSidebar(sidebarEl, currentView, switchView);
  loadView(viewId);
}

const loadedViews = new Set<ViewId>();

async function loadView(viewId: ViewId): Promise<void> {
  const noCacheViews: ViewId[] = ["search", "worker-health", "judicial"];
  if (loadedViews.has(viewId) && !noCacheViews.includes(viewId)) return;
  loadedViews.add(viewId);

  const container = viewContainers.get(viewId);
  if (!container) return;

  const viewLoaders: Record<ViewId, () => Promise<void>> = {
    map: () => renderMapView(container, handleStateClick),
    legislation: () => renderLegislationView(container),
    executive: () => renderExecutiveView(container),
    regulatory: () => renderRegulatoryView(container),
    judicial: () => renderJudicialView(container),
    press: () => renderPressView(container),
    interviews: () => renderInterviewsView(container),
    guidance: () => renderGuidanceView(container),
    military: () => renderMilitaryView(container),
    contracts: () => renderContractsView(container),
    testimony: () => renderTestimonyView(container),
    organizations: () => renderOrganizationsView(container),
    search: () => renderSearchView(container),
    "worker-health": () => renderWorkerHealthView(container),
  };

  try {
    await viewLoaders[viewId]();
  } catch {
    container.replaceChildren();
    const empty = document.createElement("div");
    empty.className = "empty";
    const icon = document.createElement("div");
    icon.className = "empty__icon";
    icon.textContent = "\u26A0";
    const text = document.createElement("div");
    text.className = "empty__text";
    text.textContent = "Failed to load view";
    empty.append(icon, text);
    container.appendChild(empty);
  }
}

const STATE_NOTES: Record<string, Array<{ text: string; link?: string }>> = {
  IL: [
    {
      text: "Governor press releases and executive orders are not currently tracked for Illinois.",
      link: "https://www.illinois.gov",
    },
  ],
  LA: [
    {
      text: "Dedicated executive order tracking is not available for Louisiana. Executive orders may appear in press releases when announced.",
    },
  ],
};

function handleStateClick(
  stateName: string,
  stateAbbr: string,
  activity: JurisdictionActivity | null,
): void {
  const data: Record<string, number> = activity
    ? {
        Bills: activity.bills,
        "Executive Orders": activity.executive_orders,
        "Regulatory Actions": activity.regulatory_actions,
        "Judicial Decisions": activity.judicial_decisions,
        "Press Events": activity.press_events,
        Testimonies: activity.interviews,
        "Guidance Documents": activity.guidance_documents,
      }
    : {
        Bills: 0,
        "Executive Orders": 0,
        "Regulatory Actions": 0,
        "Judicial Decisions": 0,
        "Press Events": 0,
        Testimonies: 0,
        "Guidance Documents": 0,
      };

  const notes = STATE_NOTES[stateAbbr];
  showStatePanel(stateName, data, notes);
}

function onUpdateDone(): void {
  const mapWasLoaded = loadedViews.has("map");
  loadedViews.clear();
  if (mapWasLoaded) loadedViews.add("map");

  if (currentView !== "map") {
    loadView(currentView);
  }
  refreshMapData();
  refreshStats();
}

async function refreshStats(): Promise<void> {
  try {
    stats = await fetchStats();
    renderStatsBar(statsBarEl, stats, switchView, onUpdateDone);
  } catch {
    renderStatsBar(statsBarEl, null, switchView, onUpdateDone);
  }
}

function initWebSocket(): void {
  govWs.connect();
  govWs.subscribe((msg) => {
    setWsStatus(true);
    showNotification(msg);

    const raw = msg as unknown as Record<string, unknown>;

    switch (msg.type) {
      case "data_update": {
        const mapWasLoaded = loadedViews.has("map");
        loadedViews.clear();
        if (mapWasLoaded) loadedViews.add("map");

        if (currentView !== "map") {
          loadView(currentView);
        }
        refreshMapData();
        refreshStats();
        break;
      }
      case "scraper_alert":
        showScraperAlert(raw as unknown as Parameters<typeof showScraperAlert>[0]);
        break;
      case "scraper_recovery":
        showScraperRecovery(raw as unknown as Parameters<typeof showScraperRecovery>[0]);
        break;
      case "governor_transition_warning":
        showGovernorTransitionWarning(raw as unknown as Parameters<typeof showGovernorTransitionWarning>[0]);
        break;
      case "governor_change_detected":
        showGovernorChangeDetected(raw as unknown as Parameters<typeof showGovernorChangeDetected>[0]);
        break;
      case "governor_manual_update_needed":
        showManualUpdateNeeded(raw as unknown as Parameters<typeof showManualUpdateNeeded>[0]);
        break;
      case "feed_dead":
        showFeedDeadAlert(raw as unknown as Parameters<typeof showFeedDeadAlert>[0]);
        break;
      case "update_complete":
        completeUpdate();
        break;
    }
  });
}

async function init(): Promise<void> {
  renderHeader(headerEl);
  initNotifications();

  await refreshStats();

  renderSidebar(sidebarEl, currentView, switchView);
  switchView("map");

  initWebSocket();

  setInterval(refreshStats, 60_000);
}

init();
