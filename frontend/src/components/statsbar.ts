import type { StatsResponse, ViewId, WindowCounts } from "../types/api.js";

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
  { key: "interviews", label: "Interviews", color: "var(--color-interviews)", view: "interviews" },
  { key: "guidance_documents", label: "Guidance", color: "var(--color-guidance)", view: "guidance" },
  { key: "organizations", label: "Agencies", color: "var(--color-orgs)", view: "organizations" },
];

export type StatsClickHandler = (view: ViewId) => void;

export function renderStatsBar(
  container: HTMLElement,
  stats: StatsResponse | null,
  onClick: StatsClickHandler,
): void {
  container.innerHTML = "";

  for (const def of STAT_DEFS) {
    const cell = document.createElement("div");
    cell.className = "stat-cell";
    cell.addEventListener("click", () => onClick(def.view));

    const counts: WindowCounts = stats?.[def.key] ?? { last_7_days: 0, last_30_days: 0, last_90_days: 0 };

    cell.innerHTML = `
      <div class="stat-cell__label">${def.label}</div>
      <div class="stat-cell__value" style="color: ${def.color}">${counts.last_7_days}</div>
      <div class="stat-cell__sub">30d: ${counts.last_30_days} | 90d: ${counts.last_90_days}</div>
    `;

    container.appendChild(cell);
  }
}
