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

  const headerTitle = document.createElement("div");
  headerTitle.className = "view-header__title";
  headerTitle.textContent = title;

  const headerCount = document.createElement("div");
  headerCount.className = "view-header__count";
  headerCount.textContent = `${cards.length} items`;

  header.append(headerTitle, headerCount);
  container.appendChild(header);

  if (cards.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";

    const icon = document.createElement("div");
    icon.className = "empty__icon";
    icon.textContent = emptyIcon;

    const text = document.createElement("div");
    text.className = "empty__text";
    text.textContent = "No items found";

    empty.append(icon, text);
    container.appendChild(empty);
    return;
  }

  const grid = document.createElement("div");
  grid.className = "card-grid";

  for (const data of cards) {
    const card = document.createElement("div");
    card.className = "card";

    const cardHeader = document.createElement("div");
    cardHeader.className = "card__header";

    const cardTitle = document.createElement("div");
    cardTitle.className = "card__title";
    cardTitle.textContent = truncate(data.title, 120);

    if (data.url) {
      const extLink = document.createElement("span");
      extLink.className = "card__ext-link";
      extLink.title = "Opens in new tab";
      extLink.textContent = "↗";
      cardTitle.appendChild(extLink);
    }

    cardHeader.appendChild(cardTitle);

    if (data.badge) {
      const badge = document.createElement("span");
      badge.className = "card__badge";
      const badgeColor = statusColor(data.badge);
      badge.style.background = `${badgeColor}30`;
      badge.style.color = badgeColor;
      badge.textContent = data.badge;
      cardHeader.appendChild(badge);
    }

    card.appendChild(cardHeader);

    if (data.summary) {
      const summary = document.createElement("div");
      summary.className = "card__summary";
      summary.textContent = truncate(data.summary, 200);
      card.appendChild(summary);
    }

    const meta = document.createElement("div");
    meta.className = "card__meta";
    for (const m of data.meta) {
      const metaItem = document.createElement("span");
      metaItem.className = "card__meta-item";
      metaItem.textContent = `${m.label}: ${m.value}`;
      meta.appendChild(metaItem);
    }
    card.appendChild(meta);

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
