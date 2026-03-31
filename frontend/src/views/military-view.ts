import { fetchMilitaryDirectives, fetchPressEvents, fetchOrganizations } from "../api/endpoints.js";
import { formatDate, truncate, statusColor } from "../utils/format.js";
import type { MilitaryDirective, PressEvent, Organization } from "../types/api.js";

const BRANCHES = [
  { label: "All Branches", filter: null },
  { label: "Army", filter: "Army" },
  { label: "Navy", filter: "Navy" },
  { label: "Marines", filter: "Marine" },
  { label: "Air Force", filter: "Air Force" },
  { label: "Space Force", filter: "Space Force" },
  { label: "Coast Guard", filter: "Coast Guard" },
  { label: "DoD", filter: "Defense" },
];

export async function renderMilitaryView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading military data...</div>';

  let selectedBranch: string | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  const milOrgs = orgs.filter(
    (o) => o.org_type === "military_branch" || o.org_type === "department" && o.name.includes("Defense"),
  );

  function findOrgForBranch(branchFilter: string | null): number | undefined {
    if (!branchFilter) return undefined;
    const match = milOrgs.find((o) => o.name.includes(branchFilter));
    return match?.id;
  }

  async function loadAndRender(): Promise<void> {
    const orgId = findOrgForBranch(selectedBranch);
    const params = { limit: 100, organization_id: orgId };

    let directives: MilitaryDirective[] = [];
    let press: PressEvent[] = [];

    try {
      [directives, press] = await Promise.all([
        fetchMilitaryDirectives(params),
        fetchPressEvents(params),
      ]);
    } catch {
      /* empty */
    }

    container.innerHTML = "";

    const tabBar = document.createElement("div");
    tabBar.className = "filter-bar";
    tabBar.style.gap = "4px";

    for (const branch of BRANCHES) {
      const btn = document.createElement("button");
      btn.className = "filter-bar__select";
      btn.textContent = branch.label;
      const isActive = selectedBranch === branch.filter;
      if (isActive) {
        btn.style.background = "var(--color-military)";
        btn.style.color = "#fff";
        btn.style.borderColor = "var(--color-military)";
      }
      btn.addEventListener("click", () => {
        selectedBranch = branch.filter;
        loadAndRender();
      });
      tabBar.appendChild(btn);
    }

    container.appendChild(tabBar);

    const header = document.createElement("div");
    header.className = "view-header";
    header.innerHTML = `
      <div class="view-header__title">Military Dashboard${selectedBranch ? ` — ${selectedBranch}` : ""}</div>
      <div class="view-header__count">${directives.length} directives · ${press.length} press</div>
    `;
    container.appendChild(header);

    if (directives.length === 0 && press.length === 0) {
      container.innerHTML += `
        <div class="empty">
          <div class="empty__icon">🎖</div>
          <div class="empty__text">No military data found</div>
        </div>
      `;
      return;
    }

    const grid = document.createElement("div");
    grid.className = "card-grid";

    for (const d of directives) {
      const card = document.createElement("div");
      card.className = "card";
      card.style.borderLeftColor = "var(--color-military)";
      card.style.borderLeftWidth = "3px";
      card.innerHTML = `
        <div class="card__header">
          <div class="card__title">${d.directive_number ? `${d.directive_number}: ` : ""}${truncate(d.title, 100)}</div>
          <span class="card__badge" style="background: ${statusColor(d.status)}30; color: ${statusColor(d.status)}">${d.status}</span>
        </div>
        ${d.summary ? `<div class="card__summary">${truncate(d.summary, 180)}</div>` : ""}
        <div class="card__meta">
          <span class="card__meta-item">Type: ${d.directive_type}</span>
          <span class="card__meta-item">Effective: ${formatDate(d.effective_date)}</span>
          ${d.supersedes ? `<span class="card__meta-item">Supersedes: ${d.supersedes}</span>` : ""}
        </div>
      `;
      if (d.source_url) {
        card.addEventListener("click", () => window.open(d.source_url!, "_blank"));
      }
      grid.appendChild(card);
    }

    for (const p of press) {
      const card = document.createElement("div");
      card.className = "card";
      card.style.borderLeftColor = "var(--color-press)";
      card.style.borderLeftWidth = "3px";
      card.innerHTML = `
        <div class="card__header">
          <div class="card__title">${truncate(p.title, 100)}</div>
          ${p.event_type ? `<span class="card__badge" style="background: var(--color-press); color: #fff; font-size:9px">${p.event_type}</span>` : ""}
        </div>
        ${p.summary ? `<div class="card__summary">${truncate(p.summary, 180)}</div>` : ""}
        <div class="card__meta">
          <span class="card__meta-item">Source: ${p.source ?? "—"}</span>
          <span class="card__meta-item">Published: ${formatDate(p.published_at)}</span>
        </div>
      `;
      if (p.url) {
        card.addEventListener("click", () => window.open(p.url!, "_blank"));
      }
      grid.appendChild(card);
    }

    container.appendChild(grid);
  }

  await loadAndRender();
}
