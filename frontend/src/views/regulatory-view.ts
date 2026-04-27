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

function populateDisplayTitle(titleEl: HTMLElement, a: RegulatoryAction): void {
  const abbr = a.jurisdiction_abbreviation;
  const suffix = abbr === "US" ? "US Fed" : (abbr ?? "");

  const prefix = a.docket_id ? `${a.docket_id}: ` : "";
  titleEl.textContent = `${prefix}${truncate(a.title, 110)}`;

  if (suffix) {
    const span = document.createElement("span");
    span.className = "timeline__jurisdiction";
    span.textContent = `- ${suffix}`;
    titleEl.append(" ", span);
  }
}

function buildTimelineItem(a: RegulatoryAction): HTMLElement {
  const item = document.createElement("div");
  item.className = "timeline__item";

  const marker = document.createElement("div");
  marker.className = "timeline__marker";
  const dateEl = document.createElement("div");
  dateEl.className = "timeline__date";
  const dot = document.createElement("div");
  dot.className = "timeline__dot";
  const line = document.createElement("div");
  line.className = "timeline__line";
  marker.append(dateEl, dot, line);

  const content = document.createElement("div");
  content.className = "timeline__content";
  if (a.source_url) content.classList.add("timeline__content--linked");

  const titleDiv = document.createElement("div");
  titleDiv.className = "timeline__title";
  populateDisplayTitle(titleDiv, a);
  content.appendChild(titleDiv);

  if (a.summary) {
    const summaryDiv = document.createElement("div");
    summaryDiv.className = "timeline__summary";
    summaryDiv.textContent = truncate(a.summary, 200);
    content.appendChild(summaryDiv);
  }

  const meta = document.createElement("div");
  meta.className = "timeline__meta";
  const badge = document.createElement("span");
  badge.className = "card__badge";
  badge.style.background = `${statusColor(a.status)}30`;
  badge.style.color = statusColor(a.status);
  badge.textContent = a.status;
  const agencySpan = document.createElement("span");
  agencySpan.textContent = a.agency ?? "\u2014";
  const typeSpan = document.createElement("span");
  typeSpan.textContent = a.action_type ?? "\u2014";
  meta.append(badge, agencySpan, typeSpan);
  content.appendChild(meta);

  const progress = commentProgress(a.comment_start_date, a.comment_end_date);
  if (progress !== null) {
    const progressWrap = document.createElement("div");
    progressWrap.style.marginTop = "8px";

    const labelRow = document.createElement("div");
    labelRow.style.display = "flex";
    labelRow.style.justifyContent = "space-between";
    labelRow.style.fontSize = "10px";
    labelRow.style.color = "var(--text-muted)";
    labelRow.style.fontFamily = "var(--font-mono)";
    labelRow.style.marginBottom = "2px";
    const labelLeft = document.createElement("span");
    labelLeft.textContent = "Comment Period";
    const labelRight = document.createElement("span");
    labelRight.textContent = `${progress}%`;
    labelRow.append(labelLeft, labelRight);

    const barTrack = document.createElement("div");
    barTrack.style.background = "var(--bg-hover)";
    barTrack.style.borderRadius = "3px";
    barTrack.style.height = "4px";
    barTrack.style.overflow = "hidden";
    const barFill = document.createElement("div");
    barFill.style.background = progress >= 100 ? "var(--color-error)" : "var(--color-info)";
    barFill.style.height = "100%";
    barFill.style.width = `${progress}%`;
    barFill.style.transition = "width 0.3s";
    barTrack.appendChild(barFill);

    const dateRow = document.createElement("div");
    dateRow.style.display = "flex";
    dateRow.style.justifyContent = "space-between";
    dateRow.style.fontSize = "9px";
    dateRow.style.color = "var(--text-muted)";
    dateRow.style.fontFamily = "var(--font-mono)";
    dateRow.style.marginTop = "2px";
    const dateLeft = document.createElement("span");
    dateLeft.textContent = formatDate(a.comment_start_date);
    const dateRight = document.createElement("span");
    dateRight.textContent = formatDate(a.comment_end_date);
    dateRow.append(dateLeft, dateRight);

    progressWrap.append(labelRow, barTrack, dateRow);
    content.appendChild(progressWrap);
  }

  if (a.source_url) {
    const link = document.createElement("a");
    link.href = a.source_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.style.display = "inline-flex";
    link.style.alignItems = "center";
    link.style.gap = "4px";
    link.style.color = "var(--color-info)";
    link.style.fontSize = "11px";
    link.style.textDecoration = "none";
    link.style.marginTop = "6px";
    link.style.fontFamily = "var(--font-mono)";
    link.textContent = "View Full Document \u2197";
    content.appendChild(link);
  }

  item.append(marker, content);
  applyEventDate(dateEl, a.comment_end_date, a.created_at);

  if (a.source_url) {
    content.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).tagName === "A") return;
      window.open(a.source_url!, "_blank", "noopener");
    });
  }

  return item;
}

export async function renderRegulatoryView(container: HTMLElement): Promise<void> {
  const initLoading = document.createElement("div");
  initLoading.className = "loading";
  initLoading.textContent = "Loading regulatory actions\u2026";
  container.replaceChildren(initLoading);

  let selectedJurisdiction: number | null = null;
  let selectedScope: Scope = "all";
  let jurisdictions: Jurisdiction[] = [];

  try {
    jurisdictions = await fetchJurisdictions();
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    const reloading = document.createElement("div");
    reloading.className = "loading";
    reloading.textContent = "Loading regulatory actions\u2026";
    container.replaceChildren(reloading);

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
    const defaultOpt = document.createElement("option");
    defaultOpt.value = "";
    defaultOpt.textContent = "All Jurisdictions";
    jSelect.appendChild(defaultOpt);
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
    const headerTitle = document.createElement("div");
    headerTitle.className = "view-header__title";
    headerTitle.textContent = "Regulatory Actions";
    const countEl = document.createElement("span");
    countEl.className = "view-header__count";
    header.append(headerTitle, countEl);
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
      const empty = document.createElement("div");
      empty.className = "empty";
      const emptyIcon = document.createElement("div");
      emptyIcon.className = "empty__icon";
      emptyIcon.textContent = "\u2696";
      const emptyText = document.createElement("div");
      emptyText.className = "empty__text";
      emptyText.textContent = "No regulatory actions found";
      empty.append(emptyIcon, emptyText);
      container.appendChild(empty);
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
