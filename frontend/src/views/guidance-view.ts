import {
  fetchGuidanceDocuments,
  fetchGuidanceCount,
  fetchOrganizations,
  fetchJurisdictions,
} from "../api/endpoints.js";
import type { Scope } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { renderScopeToggle } from "../components/scope-toggle.js";
import { applyEventDate, truncate, statusColor } from "../utils/format.js";
import type {
  GuidanceDocument,
  Jurisdiction,
  Organization,
} from "../types/api.js";

const PAGE_SIZE = 100;

function sortDocsNewestFirst(docs: GuidanceDocument[]): void {
  docs.sort((a, b) => {
    const da = a.effective_date ?? a.created_at;
    const db = b.effective_date ?? b.created_at;
    return new Date(db).getTime() - new Date(da).getTime();
  });
}

function buildTimelineItem(
  doc: GuidanceDocument,
  abbrById: Map<number, string>,
): HTMLElement {
  const jAbbr = abbrById.get(doc.jurisdiction_id) ?? null;

  const item = document.createElement("div");
  item.className = "timeline__item";

  const marker = document.createElement("div");
  marker.className = "timeline__marker";

  const dateDiv = document.createElement("div");
  dateDiv.className = "timeline__date";
  applyEventDate(dateDiv, doc.effective_date, doc.created_at);

  const dot = document.createElement("div");
  dot.className = "timeline__dot";

  const line = document.createElement("div");
  line.className = "timeline__line";

  marker.append(dateDiv, dot, line);

  const content = document.createElement("div");
  content.className = "timeline__content";
  if (doc.source_url) {
    content.classList.add("timeline__content--linked");
  }

  const titleRow = document.createElement("div");
  titleRow.className = "timeline__title";
  const titleMain = document.createElement("span");
  titleMain.textContent = truncate(doc.title, 110);
  titleRow.appendChild(titleMain);
  if (jAbbr) {
    const jSpan = document.createElement("span");
    jSpan.className = "timeline__jurisdiction";
    jSpan.textContent = jAbbr === "US" ? " - US Fed" : ` - ${jAbbr}`;
    titleRow.appendChild(jSpan);
  }
  content.appendChild(titleRow);

  if (doc.summary) {
    const sum = document.createElement("div");
    sum.className = "timeline__summary";
    sum.textContent = truncate(doc.summary, 200);
    content.appendChild(sum);
  }

  const meta = document.createElement("div");
  meta.className = "timeline__meta";

  const statusBadge = document.createElement("span");
  statusBadge.className = "card__badge";
  const sColor = statusColor(doc.status);
  statusBadge.style.background = `${sColor}30`;
  statusBadge.style.color = sColor;
  statusBadge.textContent = doc.status;
  meta.appendChild(statusBadge);

  if (doc.agency) {
    const agencySpan = document.createElement("span");
    agencySpan.textContent = doc.agency;
    meta.appendChild(agencySpan);
  }

  if (doc.category) {
    const catSpan = document.createElement("span");
    catSpan.textContent = doc.category;
    meta.appendChild(catSpan);
  }

  content.appendChild(meta);

  if (doc.source_url) {
    const link = document.createElement("a");
    link.href = doc.source_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "View Document \u2197";
    link.style.cssText =
      "display:inline-flex;align-items:center;gap:4px;color:var(--color-info);font-size:11px;text-decoration:none;margin-top:6px;font-family:var(--font-mono)";
    content.appendChild(link);

    content.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).tagName === "A") return;
      window.open(doc.source_url!, "_blank", "noopener");
    });
  }

  item.append(marker, content);
  return item;
}

export async function renderGuidanceView(container: HTMLElement): Promise<void> {
  container.replaceChildren();
  const initialLoading = document.createElement("div");
  initialLoading.className = "loading";
  initialLoading.textContent = "Loading guidance documents…";
  container.appendChild(initialLoading);

  let selectedJurisdiction: number | null = null;
  let selectedOrg: number | null = null;
  let selectedScope: Scope = "all";
  let jurisdictions: Jurisdiction[] = [];
  let orgs: Organization[] = [];

  try {
    [jurisdictions, orgs] = await Promise.all([
      fetchJurisdictions(),
      fetchOrganizations({ limit: 500 }),
    ]);
  } catch {
    /* empty */
  }

  const abbrById = new Map<number, string>(
    jurisdictions.map((j) => [j.id, j.abbreviation]),
  );

  async function loadAndRender(): Promise<void> {
    container.replaceChildren();
    const loadMsg = document.createElement("div");
    loadMsg.className = "loading";
    loadMsg.textContent = "Loading guidance documents…";
    container.appendChild(loadMsg);

    const filterParams = {
      jurisdiction_id: selectedJurisdiction ?? undefined,
      organization_id: selectedOrg ?? undefined,
      scope: selectedScope === "all" ? undefined : selectedScope,
    };

    let docs: GuidanceDocument[] = [];
    let totalCount = 0;
    let offset = 0;
    let hasMore = true;

    try {
      const [batch, countResp] = await Promise.all([
        fetchGuidanceDocuments({ ...filterParams, limit: PAGE_SIZE, offset: 0 }),
        fetchGuidanceCount(filterParams),
      ]);
      docs = batch;
      totalCount = countResp.total;
      offset = docs.length;
      hasMore = offset < totalCount;
    } catch {
      /* empty */
    }

    sortDocsNewestFirst(docs);

    container.replaceChildren();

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
    const optAll = document.createElement("option");
    optAll.value = "";
    optAll.textContent = "All Jurisdictions";
    jSelect.appendChild(optAll);
    for (const j of jurisdictions) {
      const o = document.createElement("option");
      o.value = String(j.id);
      o.textContent = `${j.abbreviation} - ${j.name}`;
      if (selectedJurisdiction === j.id) o.selected = true;
      jSelect.appendChild(o);
    }
    jSelect.addEventListener("change", () => {
      selectedJurisdiction = jSelect.value ? Number(jSelect.value) : null;
      void loadAndRender();
    });
    filterBar.appendChild(jSelect);

    const aLabel = document.createElement("span");
    aLabel.className = "filter-bar__label";
    aLabel.textContent = "Agency";
    filterBar.appendChild(aLabel);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      void loadAndRender();
    });

    container.appendChild(filterBar);

    const header = document.createElement("div");
    header.className = "view-header";
    const titleEl = document.createElement("div");
    titleEl.className = "view-header__title";
    titleEl.textContent = "Guidance Documents Timeline";
    const countEl = document.createElement("span");
    countEl.className = "view-header__count";
    header.append(titleEl, countEl);
    container.appendChild(header);

    function updateCountLabel(): void {
      if (totalCount > offset) {
        countEl.textContent = `Showing ${offset} of ${totalCount.toLocaleString()}`;
      } else {
        countEl.textContent = `${offset.toLocaleString()} documents`;
      }
    }
    updateCountLabel();

    if (docs.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      const icon = document.createElement("div");
      icon.className = "empty__icon";
      icon.textContent = "\u{1F4CB}";
      const text = document.createElement("div");
      text.className = "empty__text";
      text.textContent = "No guidance documents found";
      empty.append(icon, text);
      container.appendChild(empty);
      return;
    }

    const timeline = document.createElement("div");
    timeline.className = "timeline timeline--guidance";

    for (const d of docs) {
      timeline.appendChild(buildTimelineItem(d, abbrById));
    }

    container.appendChild(timeline);

    if (hasMore) {
      const loadMoreBtn = document.createElement("button");
      loadMoreBtn.className = "jdp-load-more";
      loadMoreBtn.textContent = "Load more guidance documents";
      container.appendChild(loadMoreBtn);

      loadMoreBtn.addEventListener("click", async () => {
        loadMoreBtn.disabled = true;
        loadMoreBtn.textContent = "Loading…";

        try {
          const batch = await fetchGuidanceDocuments({
            ...filterParams,
            limit: PAGE_SIZE,
            offset,
          });
          sortDocsNewestFirst(batch);
          offset += batch.length;
          hasMore = batch.length >= PAGE_SIZE && offset < totalCount;

          for (const d of batch) {
            timeline.appendChild(buildTimelineItem(d, abbrById));
          }

          updateCountLabel();

          if (!hasMore) {
            loadMoreBtn.remove();
          } else {
            loadMoreBtn.disabled = false;
            loadMoreBtn.textContent = "Load more guidance documents";
          }
        } catch {
          loadMoreBtn.disabled = false;
          loadMoreBtn.textContent = "Failed — tap to retry";
        }
      });
    }
  }

  await loadAndRender();
}
