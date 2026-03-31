import { describe, it, expect, beforeEach } from "vitest";
import { renderCardList } from "../views/card-list-view.js";
import type { CardData } from "../views/card-list-view.js";

describe("renderCardList", () => {
  let container: HTMLElement;

  beforeEach(() => {
    container = document.createElement("div");
  });

  it("renders header with title and count", () => {
    const cards: CardData[] = [
      { title: "Test Card", meta: [{ label: "Date", value: "Jan 1" }] },
    ];

    renderCardList(container, "Test View", "📋", cards);

    const header = container.querySelector(".view-header__title");
    expect(header?.textContent).toBe("Test View");

    const count = container.querySelector(".view-header__count");
    expect(count?.textContent).toBe("1 items");
  });

  it("renders empty state when no cards", () => {
    renderCardList(container, "Empty View", "📋", []);

    const empty = container.querySelector(".empty");
    expect(empty).not.toBeNull();
    expect(empty?.textContent).toContain("No items found");
  });

  it("renders card grid with cards", () => {
    const cards: CardData[] = [
      { title: "Card One", badge: "active", summary: "Summary text", meta: [] },
      { title: "Card Two", meta: [{ label: "Key", value: "Val" }] },
    ];

    renderCardList(container, "Test", "📋", cards);

    const grid = container.querySelector(".card-grid");
    expect(grid).not.toBeNull();
    expect(grid?.querySelectorAll(".card").length).toBe(2);
  });

  it("renders badge when provided", () => {
    const cards: CardData[] = [
      { title: "Card", badge: "Active", meta: [] },
    ];

    renderCardList(container, "Test", "📋", cards);

    const badge = container.querySelector(".card__badge");
    expect(badge).not.toBeNull();
    expect(badge?.textContent).toBe("Active");
  });

  it("renders meta items", () => {
    const cards: CardData[] = [
      {
        title: "Card",
        meta: [
          { label: "Agency", value: "DOD" },
          { label: "Date", value: "Jan 1" },
        ],
      },
    ];

    renderCardList(container, "Test", "📋", cards);

    const metaItems = container.querySelectorAll(".card__meta-item");
    expect(metaItems.length).toBe(2);
  });
});
