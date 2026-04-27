import { fetchSearchResults } from "../api/endpoints.js";
import { formatDate, truncate } from "../utils/format.js";
import type { SearchResult } from "../types/api.js";

const TYPE_COLORS: Record<string, string> = {
  bill: "var(--color-bills)",
  executive_order: "var(--color-eo)",
  regulatory_action: "var(--color-regulatory)",
  judicial_decision: "var(--color-judicial)",
  press_event: "var(--color-press)",
  interview: "var(--color-interviews)",
  guidance_document: "var(--color-guidance)",
  military_directive: "var(--color-military)",
  contract_award: "var(--color-contracts)",
  congressional_testimony: "var(--color-testimony)",
};

const TYPE_LABELS: Record<string, string> = {
  bill: "Bill",
  executive_order: "Executive Order",
  regulatory_action: "Regulatory",
  judicial_decision: "Judicial",
  press_event: "Press",
  interview: "Testimonies",
  guidance_document: "Guidance",
  military_directive: "Directive",
  contract_award: "Contract",
  congressional_testimony: "Testimony",
};

export async function renderSearchView(container: HTMLElement): Promise<void> {
  container.innerHTML = "";

  const searchBar = document.createElement("div");
  searchBar.className = "filter-bar";

  const input = document.createElement("input");
  input.type = "text";
  input.placeholder = "Search across all government data...";
  input.className = "filter-bar__select";
  input.style.flex = "1";
  input.style.minWidth = "300px";
  input.style.fontSize = "14px";
  input.style.padding = "8px 12px";

  const btn = document.createElement("button");
  btn.className = "filter-bar__select";
  btn.textContent = "Search";
  btn.style.background = "var(--color-info)";
  btn.style.color = "#fff";
  btn.style.cursor = "pointer";

  searchBar.appendChild(input);
  searchBar.appendChild(btn);
  container.appendChild(searchBar);

  const resultsContainer = document.createElement("div");
  resultsContainer.style.padding = "16px";
  resultsContainer.innerHTML = `
    <div class="empty">
      <div class="empty__icon">🔍</div>
      <div class="empty__text">Enter a search term to search across all data</div>
    </div>
  `;
  container.appendChild(resultsContainer);

  async function doSearch(): Promise<void> {
    const query = input.value.trim();
    if (!query) return;

    resultsContainer.innerHTML = '<div class="loading">Searching...</div>';

    try {
      const results = await fetchSearchResults(query, undefined, 100);
      renderResults(resultsContainer, results, query);
    } catch {
      resultsContainer.innerHTML = `
        <div class="empty">
          <div class="empty__icon">⚠</div>
          <div class="empty__text">Search failed</div>
        </div>
      `;
    }
  }

  btn.addEventListener("click", doSearch);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") doSearch();
  });

  input.focus();
}

function renderResults(container: HTMLElement, results: SearchResult[], query: string): void {
  container.replaceChildren();

  const header = document.createElement("div");
  header.className = "view-header";

  const headerTitle = document.createElement("div");
  headerTitle.className = "view-header__title";
  headerTitle.textContent = `Search Results for \u201c${truncate(query, 40)}\u201d`;

  const headerCount = document.createElement("div");
  headerCount.className = "view-header__count";
  headerCount.textContent = `${results.length} results`;

  header.append(headerTitle, headerCount);
  container.appendChild(header);

  if (results.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";

    const emptyIcon = document.createElement("div");
    emptyIcon.className = "empty__icon";
    emptyIcon.textContent = "\uD83D\uDD0D";

    const emptyText = document.createElement("div");
    emptyText.className = "empty__text";
    emptyText.textContent = "No results found";

    empty.append(emptyIcon, emptyText);
    container.appendChild(empty);
    return;
  }

  const grid = document.createElement("div");
  grid.className = "card-grid";

  for (const r of results) {
    const card = document.createElement("div");
    card.className = "card";

    const color = TYPE_COLORS[r.type] ?? "var(--color-neutral)";
    const typeLabel = TYPE_LABELS[r.type] ?? r.type;

    card.style.borderLeftColor = color;
    card.style.borderLeftWidth = "3px";

    const cardHeader = document.createElement("div");
    cardHeader.className = "card__header";

    const cardTitle = document.createElement("div");
    cardTitle.className = "card__title";
    cardTitle.textContent = truncate(r.title, 120);

    const badge = document.createElement("span");
    badge.className = "card__badge";
    badge.style.background = `${color}30`;
    badge.style.color = color;
    badge.textContent = typeLabel;

    cardHeader.append(cardTitle, badge);

    const meta = document.createElement("div");
    meta.className = "card__meta";

    if (r.detail) {
      const detailItem = document.createElement("span");
      detailItem.className = "card__meta-item";
      detailItem.textContent = r.detail;
      meta.appendChild(detailItem);
    }

    if (r.extra) {
      const extraItem = document.createElement("span");
      extraItem.className = "card__meta-item";
      extraItem.textContent = r.extra;
      meta.appendChild(extraItem);
    }

    const dateItem = document.createElement("span");
    dateItem.className = "card__meta-item";
    dateItem.textContent = formatDate(r.created_at);
    meta.appendChild(dateItem);

    card.append(cardHeader, meta);
    grid.appendChild(card);
  }

  container.appendChild(grid);
}
