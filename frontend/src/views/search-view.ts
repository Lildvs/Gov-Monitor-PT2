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
  container.innerHTML = "";

  const header = document.createElement("div");
  header.className = "view-header";
  header.innerHTML = `
    <div class="view-header__title">Search Results for "${truncate(query, 40)}"</div>
    <div class="view-header__count">${results.length} results</div>
  `;
  container.appendChild(header);

  if (results.length === 0) {
    container.innerHTML += `
      <div class="empty">
        <div class="empty__icon">🔍</div>
        <div class="empty__text">No results found</div>
      </div>
    `;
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

    card.innerHTML = `
      <div class="card__header">
        <div class="card__title">${truncate(r.title, 120)}</div>
        <span class="card__badge" style="background: ${color}30; color: ${color}">${typeLabel}</span>
      </div>
      <div class="card__meta">
        ${r.detail ? `<span class="card__meta-item">${r.detail}</span>` : ""}
        ${r.extra ? `<span class="card__meta-item">${r.extra}</span>` : ""}
        <span class="card__meta-item">${formatDate(r.created_at)}</span>
      </div>
    `;

    grid.appendChild(card);
  }

  container.appendChild(grid);
}
