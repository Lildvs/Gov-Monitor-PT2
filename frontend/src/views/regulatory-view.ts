import { fetchRegulatoryActions, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { formatDate, truncate, statusColor } from "../utils/format.js";
import type { Organization, RegulatoryAction } from "../types/api.js";

function commentProgress(start: string | null, end: string | null): number | null {
  if (!start || !end) return null;
  const s = new Date(start).getTime();
  const e = new Date(end).getTime();
  const now = Date.now();
  if (now < s) return 0;
  if (now > e) return 100;
  return Math.round(((now - s) / (e - s)) * 100);
}

export async function renderRegulatoryView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading regulatory actions...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let actions: RegulatoryAction[] = [];
    try {
      actions = await fetchRegulatoryActions({
        limit: 200,
        organization_id: selectedOrg ?? undefined,
      });
    } catch {
      /* empty */
    }

    container.innerHTML = "";

    const filterBar = document.createElement("div");
    filterBar.className = "filter-bar";

    const label = document.createElement("span");
    label.className = "filter-bar__label";
    label.textContent = "Agency";
    filterBar.appendChild(label);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      loadAndRender();
    });

    container.appendChild(filterBar);

    const header = document.createElement("div");
    header.className = "view-header";
    header.innerHTML = `
      <div class="view-header__title">Regulatory Actions</div>
      <div class="view-header__count">${actions.length} dockets</div>
    `;
    container.appendChild(header);

    if (actions.length === 0) {
      container.innerHTML += `
        <div class="empty">
          <div class="empty__icon">⚖</div>
          <div class="empty__text">No regulatory actions found</div>
        </div>
      `;
      return;
    }

    const grid = document.createElement("div");
    grid.className = "card-grid";

    for (const a of actions) {
      const card = document.createElement("div");
      card.className = "card";

      const progress = commentProgress(a.comment_start_date, a.comment_end_date);
      const progressHtml = progress !== null
        ? `<div style="margin-top:8px">
             <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--text-muted);font-family:var(--font-mono);margin-bottom:2px">
               <span>Comment Period</span>
               <span>${progress}%</span>
             </div>
             <div style="background:var(--bg-hover);border-radius:3px;height:4px;overflow:hidden">
               <div style="background:${progress >= 100 ? 'var(--color-error)' : 'var(--color-info)'};height:100%;width:${progress}%;transition:width 0.3s"></div>
             </div>
             <div style="display:flex;justify-content:space-between;font-size:9px;color:var(--text-muted);font-family:var(--font-mono);margin-top:2px">
               <span>${formatDate(a.comment_start_date)}</span>
               <span>${formatDate(a.comment_end_date)}</span>
             </div>
           </div>`
        : "";

      const sourceLink = a.source_url
        ? `<a href="${a.source_url}" target="_blank" rel="noopener noreferrer" style="display:inline-flex;align-items:center;gap:4px;color:var(--color-info);font-size:11px;text-decoration:none;margin-top:6px;font-family:var(--font-mono)">View Full Document ↗</a>`
        : "";

      card.innerHTML = `
        <div class="card__header">
          <div class="card__title">${truncate(a.title, 120)}</div>
          <span class="card__badge" style="background: ${statusColor(a.status)}30; color: ${statusColor(a.status)}">${a.status}</span>
        </div>
        ${a.summary ? `<div class="card__summary">${truncate(a.summary, 200)}</div>` : ""}
        <div class="card__meta">
          ${a.docket_id ? `<span class="card__meta-item">Docket: ${a.docket_id}</span>` : ""}
          <span class="card__meta-item">Agency: ${a.agency ?? "—"}</span>
          <span class="card__meta-item">Type: ${a.action_type ?? "—"}</span>
        </div>
        ${progressHtml}
        ${sourceLink}
      `;

      if (a.source_url) {
        card.style.cursor = "pointer";
        card.addEventListener("click", (e) => {
          if ((e.target as HTMLElement).tagName === "A") return;
          window.open(a.source_url!, "_blank", "noopener,noreferrer");
        });
      }

      grid.appendChild(card);
    }

    container.appendChild(grid);
  }

  await loadAndRender();
}
