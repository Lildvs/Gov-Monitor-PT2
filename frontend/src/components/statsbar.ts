import type { StatsResponse, ViewId, WindowCounts } from "../types/api.js";
import { triggerUpdate } from "../api/endpoints.js";

interface StatDef {
  key: keyof StatsResponse;
  label: string;
  color: string;
  view: ViewId;
}

const STAT_DEFS: StatDef[] = [
  { key: "bills", label: "Bills", color: "var(--color-bills)", view: "legislation" },
  { key: "executive_orders", label: "Exec Orders", color: "var(--color-eo)", view: "executive" },
  { key: "regulatory_actions", label: "Regulatory", color: "var(--color-regulatory)", view: "regulatory" },
  { key: "judicial_decisions", label: "Judicial", color: "var(--color-judicial)", view: "judicial" },
  { key: "press_events", label: "Press", color: "var(--color-press)", view: "press" },
  { key: "interviews", label: "Testimonies", color: "var(--color-interviews)", view: "interviews" },
  { key: "guidance_documents", label: "Guidance", color: "var(--color-guidance)", view: "guidance" },
  { key: "organizations", label: "Agencies", color: "var(--color-orgs)", view: "organizations" },
];

export type StatsClickHandler = (view: ViewId) => void;
export type UpdateDoneHandler = () => void;

let _onUpdateDone: UpdateDoneHandler | null = null;

const SVG_NS = "http://www.w3.org/2000/svg";

function buildUpdateIcon(): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "statsbar__update-icon");
  svg.setAttribute("id", "update-icon");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "14");
  svg.setAttribute("height", "14");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2.5");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");

  const polyline1 = document.createElementNS(SVG_NS, "polyline");
  polyline1.setAttribute("points", "23 4 23 10 17 10");

  const polyline2 = document.createElementNS(SVG_NS, "polyline");
  polyline2.setAttribute("points", "1 20 1 14 7 14");

  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", "M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15");

  svg.append(polyline1, polyline2, path);
  return svg;
}

export function renderStatsBar(
  container: HTMLElement,
  stats: StatsResponse | null,
  onClick: StatsClickHandler,
  onUpdateDone?: UpdateDoneHandler,
): void {
  container.replaceChildren();
  _onUpdateDone = onUpdateDone ?? null;

  for (const def of STAT_DEFS) {
    const cell = document.createElement("div");
    cell.className = "stat-cell";
    cell.addEventListener("click", () => onClick(def.view));

    const counts: WindowCounts = stats?.[def.key] ?? { last_7_days: 0, last_30_days: 0, last_90_days: 0 };

    const labelEl = document.createElement("div");
    labelEl.className = "stat-cell__label";
    labelEl.textContent = def.label;

    const valueEl = document.createElement("div");
    valueEl.className = "stat-cell__value";
    valueEl.style.color = def.color;
    valueEl.textContent = String(counts.last_7_days);

    const subEl = document.createElement("div");
    subEl.className = "stat-cell__sub";
    subEl.textContent = `30d: ${counts.last_30_days} | 90d: ${counts.last_90_days}`;

    cell.append(labelEl, valueEl, subEl);
    container.appendChild(cell);
  }

  const btn = document.createElement("button");
  btn.className = "statsbar__update-btn";
  btn.id = "update-btn";
  btn.title = "Pull latest data from all sources";

  btn.appendChild(buildUpdateIcon());

  const labelSpan = document.createElement("span");
  labelSpan.id = "update-label";
  labelSpan.textContent = "UPDATE";
  btn.appendChild(labelSpan);

  btn.addEventListener("click", handleUpdate);
  container.appendChild(btn);
}

async function handleUpdate(): Promise<void> {
  const btn = document.getElementById("update-btn") as HTMLButtonElement | null;
  const label = document.getElementById("update-label");
  if (!btn) return;

  btn.disabled = true;
  btn.classList.add("statsbar__update-btn--running");
  if (label) label.textContent = "UPDATING";

  try {
    await triggerUpdate();
  } catch {
    if (label) label.textContent = "FAILED";
    btn.classList.remove("statsbar__update-btn--running");
    btn.classList.add("statsbar__update-btn--error");

    setTimeout(() => {
      if (label) label.textContent = "UPDATE";
      btn.classList.remove("statsbar__update-btn--error");
      btn.disabled = false;
    }, 3000);
  }
}

export function completeUpdate(): void {
  const btn = document.getElementById("update-btn") as HTMLButtonElement | null;
  const label = document.getElementById("update-label");
  if (!btn) return;

  btn.classList.remove("statsbar__update-btn--running");
  btn.classList.add("statsbar__update-btn--success");
  if (label) label.textContent = "COMPLETE";

  setTimeout(() => {
    if (label) label.textContent = "UPDATE";
    btn.classList.remove("statsbar__update-btn--success");
    btn.disabled = false;
    _onUpdateDone?.();
  }, 3000);
}
