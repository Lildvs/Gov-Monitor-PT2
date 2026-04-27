import { formatDate, truncate, statusColor } from "../utils/format.js";

export interface CardData {
  title: string;
  badge?: string;
  summary?: string | null;
  meta: Array<{ label: string; value: string }>;
  url?: string | null;
}

export function renderCardList(
  container: HTMLElement,
  title: string,
  emptyIcon: string,
  cards: CardData[],
): void {
  const header = document.createElement("div");
  header.className = "view-header";
  header.innerHTML = `
    <div class="view-header__title">${title}</div>
    <div class="view-header__count">${cards.length} items</div>
  `;
  container.appendChild(header);

  if (cards.length === 0) {
    container.innerHTML += `
      <div class="empty">
        <div class="empty__icon">${emptyIcon}</div>
        <div class="empty__text">No items found</div>
      </div>
    `;
    return;
  }

  const grid = document.createElement("div");
  grid.className = "card-grid";

  for (const data of cards) {
    const card = document.createElement("div");
    card.className = "card";

    const badgeHtml = data.badge
      ? `<span class="card__badge" style="background: ${statusColor(data.badge)}30; color: ${statusColor(data.badge)}">${data.badge}</span>`
      : "";

    const linkIcon = data.url
      ? '<span class="card__ext-link" title="Opens in new tab">↗</span>'
      : "";

    card.innerHTML = `
      <div class="card__header">
        <div class="card__title">${truncate(data.title, 120)}${linkIcon}</div>
        ${badgeHtml}
      </div>
      ${data.summary ? `<div class="card__summary">${truncate(data.summary, 200)}</div>` : ""}
      <div class="card__meta">
        ${data.meta.map((m) => `<span class="card__meta-item">${m.label}: ${m.value}</span>`).join("")}
      </div>
    `;

    if (data.url) {
      card.classList.add("card--linked");
      card.addEventListener("click", () =>
        window.open(data.url!, "_blank", "noopener,noreferrer"),
      );
    }

    grid.appendChild(card);
  }

  container.appendChild(grid);
}

export function toCardData<T>(
  items: T[],
  mapper: (item: T) => CardData,
): CardData[] {
  return items.map(mapper);
}

export { formatDate, truncate, statusColor };
