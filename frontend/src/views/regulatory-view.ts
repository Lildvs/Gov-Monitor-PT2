import { fetchRegulatoryActions, fetchRegulatoryCount, fetchJurisdictions } from "../api/endpoints.js";
import type { Scope } from "../api/endpoints.js";
import { renderScopeToggle } from "../components/scope-toggle.js";
import { applyEventDate, formatDate, truncate, statusColor } from "../utils/format.js";
import type { Jurisdiction, RegulatoryAction } from "../types/api.js";

const PAGE_SIZE = 100;

function commentProgress(start: string | null, end: string | null): number | null {
  if (!start || !end) return null;
  const s = new Date(start).getTime();
  const e = new Date(end).getTime();
  const now = Date.now();
  if (now < s) return 0;
  if (now > e) return 100;
  return Math.round(((now - s) / (e - s)) * 100);
}

function regDisplayTitle(a: RegulatoryAction): string {
  const abbr = a.jurisdiction_abbreviation;
  const suffix = abbr === "US" ? "US Fed" : (abbr ?? "");

  const prefix = a.docket_id ? `${a.docket_id}: ` : "";
  const label = `${prefix}${truncate(a.title, 110)}`;

  return suffix ? `${label} <span class="timeline__jurisdiction">- ${suffix}</span>` : label;
}

function buildTimelineItem(a: RegulatoryAction): HTMLElement {
  const summaryHtml = a.summary
    ? `<div class="timeline__summary">${truncate(a.summary, 200)}</div>`
    : "";

  const progress = commentProgress(a.comment_start_date, a.comment_end_date);
  const progressHtml = progress !== null
    ? `<div style="margin-top:8px">
         <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--text-muted);font-family:var(--font-mono);margin-bottom:2px">
           <span>Comment Period</span>
           <span>${progress}%</span>
         </div>
         <div style="background:var(--bg-hover);border-radius:3px;height:4px;overflow:hidden">
           <div style="background:${progress >= 100 ? "var(--color-error)" : "var(--color-info)"};height:100%;width:${progress}%;transition:width 0.3s"></div>
         </div>
         <div style="display:flex;justify-content:space-between;font-size:9px;color:var(--text-muted);font-family:var(--font-mono);margin-top:2px">
           <span>${formatDate(a.comment_start_date)}</span>
           <span>${formatDate(a.comment_end_date)}</span>
         </div>
       </div>`
    : "";

  const sourceLink = a.source_url
    ? `<a href="${a.source_url}" target="_blank" rel="noopener noreferrer" style="display:inline-flex;align-items:center;gap:4px;color:var(--color-info);font-size:11px;text-decoration:none;margin-top:6px;font-family:var(--font-mono)">View Full Document \u2197</a>`
    : "";

  const item = document.createElement("div");
  item.className = "timeline__item";
  item.innerHTML = `
    <div class="timeline__marker">
      <div class="timeline__date"></div>
      <div class="timeline__dot"></div>
      <div class="timeline__line"></div>
    </div>
    <div class="timeline__content${a.source_url ? " timeline__content--linked" : ""}">
      <div class="timeline__title">${regDisplayTitle(a)}</div>
      ${summaryHtml}
      <div class="timeline__meta">
        <span class="card__badge" style="background: ${statusColor(a.status)}30; color: ${statusColor(a.status)}">${a.status}</span>
        <span>${a.agency ?? "\u2014"}</span>
        <span>${a.action_type ?? "\u2014"}</span>
      </div>
      ${progressHtml}
      ${sourceLink}
    </div>
  `;

  const dateEl = item.querySelector<HTMLElement>(".timeline__date");
  if (dateEl) applyEventDate(dateEl, a.comment_end_date, a.created_at);

  if (a.source_url) {
    const content = item.querySelector(".timeline__content");
    content?.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).tagName === "A") return;
      window.open(a.source_url!, "_blank", "noopener");
    });
  }

  return item;
}

export async function renderRegulatoryView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading regulatory actions...</div>';

  let selectedJurisdiction: number | null = null;
  let selectedScope: Scope = "all";
  let jurisdictions: Jurisdiction[] = [];

  try {
    jurisdictions = await fetchJurisdictions();
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    container.innerHTML = '<div class="loading">Loading regulatory actions...</div>';

    let actions: RegulatoryAction[] = [];
    let totalCount = 0;
    let offset = 0;
    let hasMore = true;

    const filterParams = {
      jurisdiction_id: selectedJurisdiction ?? undefined,
      scope: selectedScope === "all" ? undefined : selectedScope,
    };

    try {
      const [batch, countResp] = await Promise.all([
        fetchRegulatoryActions({ ...filterParams, limit: PAGE_SIZE, offset: 0 }),
        fetchRegulatoryCount(filterParams),
      ]);
      actions = batch;
      totalCount = countResp.total;
      offset = actions.length;
      hasMore = offset < totalCount;
    } catch {
      /* empty */
    }

    container.innerHTML = "";

    const filterBar = document.createElement("div");
    filterBar.className = "filter-bar";

    renderScopeToggle(filterBar, selectedScope, (next) => {
      selectedScope = next;
      void loadAndRender();
    });

    const jLabel = document.createElement("span");
    jLabel.className = "filter-bar__label";
    jLabel.textContent = "Jurisdiction";
    filterBar.appendChild(jLabel);

    const jSelect = document.createElement("select");
    jSelect.className = "filter-bar__select";
    jSelect.innerHTML = '<option value="">All Jurisdictions</option>';
    for (const j of jurisdictions) {
      const o = document.createElement("option");
      o.value = String(j.id);
      o.textContent = `${j.abbreviation} - ${j.name}`;
      if (selectedJurisdiction === j.id) o.selected = true;
      jSelect.appendChild(o);
    }
    jSelect.addEventListener("change", () => {
      selectedJurisdiction = jSelect.value ? Number(jSelect.value) : null;
      loadAndRender();
    });
    filterBar.appendChild(jSelect);

    container.appendChild(filterBar);

    const header = document.createElement("div");
    header.className = "view-header";
    const countEl = document.createElement("span");
    countEl.className = "view-header__count";
    header.innerHTML = '<div class="view-header__title">Regulatory Actions</div>';
    header.appendChild(countEl);
    container.appendChild(header);

    function updateCountLabel(): void {
      if (totalCount > offset) {
        countEl.textContent = `Showing ${offset} of ${totalCount.toLocaleString()}`;
      } else {
        countEl.textContent = `${offset.toLocaleString()} dockets`;
      }
    }
    updateCountLabel();

    if (actions.length === 0) {
      container.innerHTML += `
        <div class="empty">
          <div class="empty__icon">\u2696</div>
          <div class="empty__text">No regulatory actions found</div>
        </div>
      `;
      return;
    }

    const timeline = document.createElement("div");
    timeline.className = "timeline";

    for (const a of actions) {
      timeline.appendChild(buildTimelineItem(a));
    }

    container.appendChild(timeline);

    if (hasMore) {
      const loadMoreBtn = document.createElement("button");
      loadMoreBtn.className = "jdp-load-more";
      loadMoreBtn.textContent = "Load more regulatory actions";
      container.appendChild(loadMoreBtn);

      loadMoreBtn.addEventListener("click", async () => {
        loadMoreBtn.disabled = true;
        loadMoreBtn.textContent = "Loading\u2026";

        try {
          const batch = await fetchRegulatoryActions({
            ...filterParams,
            limit: PAGE_SIZE,
            offset,
          });
          offset += batch.length;
          hasMore = batch.length >= PAGE_SIZE && offset < totalCount;

          for (const a of batch) {
            timeline.appendChild(buildTimelineItem(a));
          }

          updateCountLabel();

          if (!hasMore) {
            loadMoreBtn.remove();
          } else {
            loadMoreBtn.disabled = false;
            loadMoreBtn.textContent = "Load more regulatory actions";
          }
        } catch {
          loadMoreBtn.disabled = false;
          loadMoreBtn.textContent = "Failed \u2014 tap to retry";
        }
      });
    }
  }

  await loadAndRender();
}
