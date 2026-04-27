import type { ViewId } from "../types/api.js";

interface NavItem {
  id: ViewId;
  icon: string;
  label: string;
  section?: string;
}

const NAV_ITEMS: NavItem[] = [
  { id: "map", icon: "\u{1F5FA}", label: "US Map Overview", section: "Dashboard" },
  { id: "legislation", icon: "\u{1F4DC}", label: "Legislation" },
  { id: "executive", icon: "\u270D", label: "Executive Orders" },
  { id: "regulatory", icon: "\u2696", label: "Regulatory", section: "Federal" },
  { id: "judicial", icon: "\u{1F3DB}", label: "Judicial" },
  { id: "guidance", icon: "\u{1F4CB}", label: "Guidance Docs" },
  { id: "press", icon: "\u{1F4F0}", label: "Press Events", section: "Media" },
  { id: "interviews", icon: "\u{1F3A4}", label: "Testimonies" },
  { id: "military", icon: "\u{1F396}", label: "Military", section: "Defense & Intel" },
  { id: "contracts", icon: "\u{1F4B0}", label: "Contract Awards" },
  { id: "testimony", icon: "\u{1F3DB}", label: "Testimony" },
  { id: "organizations", icon: "\u{1F3E2}", label: "Organizations", section: "Registry" },
  { id: "search", icon: "\u{1F50D}", label: "Search", section: "Tools" },
  { id: "worker-health", icon: "\u{1F527}", label: "Worker Health" },
];

export type NavClickHandler = (view: ViewId) => void;

export function renderSidebar(
  container: HTMLElement,
  activeView: ViewId,
  onClick: NavClickHandler,
): void {
  container.replaceChildren();

  for (const item of NAV_ITEMS) {
    if (item.section) {
      const sec = document.createElement("div");
      sec.className = "sidebar__section";
      sec.textContent = item.section;
      container.appendChild(sec);
    }

    const el = document.createElement("div");
    el.className = `sidebar__item${item.id === activeView ? " sidebar__item--active" : ""}`;

    const iconSpan = document.createElement("span");
    iconSpan.className = "sidebar__icon";
    iconSpan.textContent = item.icon;
    el.appendChild(iconSpan);

    const labelSpan = document.createElement("span");
    labelSpan.textContent = item.label;
    el.appendChild(labelSpan);

    el.addEventListener("click", () => onClick(item.id));
    container.appendChild(el);
  }
}
