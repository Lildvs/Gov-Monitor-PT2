import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderSidebar } from "../components/sidebar.js";

describe("renderSidebar", () => {
  let container: HTMLElement;

  beforeEach(() => {
    container = document.createElement("div");
  });

  it("renders all navigation items", () => {
    renderSidebar(container, "map", vi.fn());

    const items = container.querySelectorAll(".sidebar__item");
    expect(items.length).toBe(14);
  });

  it("highlights active view", () => {
    renderSidebar(container, "legislation", vi.fn());

    const active = container.querySelector(".sidebar__item--active");
    expect(active).not.toBeNull();
    expect(active?.textContent).toContain("Legislation");
  });

  it("renders section headers", () => {
    renderSidebar(container, "map", vi.fn());

    const sections = container.querySelectorAll(".sidebar__section");
    expect(sections.length).toBeGreaterThanOrEqual(3);
  });

  it("calls onClick when item clicked", () => {
    const onClick = vi.fn();
    renderSidebar(container, "map", onClick);

    const items = container.querySelectorAll(".sidebar__item");
    (items[1] as HTMLElement).click();

    expect(onClick).toHaveBeenCalled();
  });
});
